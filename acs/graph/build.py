"""Cyclic LangGraph orchestration of the five-stage protocol (R-1, R-4.0, R-6, R-7.1, D-2).

Outer graph::

    START -> inspect -> decompose -> schedule --Send(per ready DAG node)--> solve_node --> schedule ... -> finalize

``solve_node`` is a compiled cyclic subgraph (one per DAG node, fanned out in parallel when owned files are
disjoint)::

    branch -> synth (ReAct self-loop) -> verify --pass--> checkpoint --pass--> END
                ^   ^                       |fail              |critic fail
                |   |refine / backtrack     v                  v
                |   +------------------- reflect <-------------+
                +---- expand (LATS) --------+  \\--breaker--> escalate -> END

Reasoning (LLM) happens in graph nodes; every grounded action goes through the MCP command tools.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send

from acs.cognition.search import keep_best_n, lookahead_values
from acs.commands.services import Services
from acs.graph import context as C
from acs.reasoning.reasoner import Reasoner
from acs.schemas.envelope import (
    BranchArgs,
    BranchEnvelope,
    CheckpointArgs,
    CheckpointEnvelope,
    DecomposeArgs,
    DecomposeEnvelope,
    InspectArgs,
    InspectEnvelope,
    ReflectArgs,
    ReflectEnvelope,
    SynthArgs,
    SynthEnvelope,
    VerifyArgs,
    VerifyEnvelope,
)
from acs.schemas.state import DiagnosticBundle, TriedHypothesis


def merge_dict(a: dict | None, b: dict | None) -> dict:
    return {**(a or {}), **(b or {})}


class RunState(TypedDict, total=False):
    done: Annotated[dict[str, str], merge_dict]
    log: Annotated[list[str], operator.add]
    status: str


class NodeState(TypedDict, total=False):
    dag_node_id: str
    branch_id: str | None
    expand_from: str | None
    react_steps: int
    observations: list[str]
    last_failure: str
    route: str
    breaker: str
    breaker_reason: str
    done: Annotated[dict[str, str], merge_dict]
    log: Annotated[list[str], operator.add]


class NodeOutput(TypedDict, total=False):
    done: Annotated[dict[str, str], merge_dict]
    log: Annotated[list[str], operator.add]


@dataclass
class Engine:
    svc: Services
    reasoner: Reasoner
    router: Any  # McpRouter | DirectRouter


def _verify_cmds(node, hyp) -> list[str]:
    return list(dict.fromkeys([*(hyp.verify if hyp else []), *node.verify]))


def build_graph(engine: Engine, checkpointer=None):
    svc, rs, router = engine.svc, engine.reasoner, engine.router
    cfg = svc.config

    def node_ctx(nid: str):
        dag = svc.store.load_dag()
        node = dag.by_id()[nid]
        return node, C.node_block(node, svc.store.artifacts())

    def memory(nid: str) -> list[str]:
        return svc.store.memory_window(nid, cfg.memory_window)

    # ------------------------------------------------------------------ outer graph
    async def inspect_node(state: RunState) -> dict:
        if svc.store.load_context():
            return {}
        from acs.runtime.worktree import run_git

        tracked = [p for p in run_git(svc.read_root(), ["ls-files"]).splitlines() if p.strip()]
        paths = C.choose_inspect_paths(svc.goal, tracked)
        env = InspectEnvelope(
            branch_id="root", parent_branch="root", cmd="INSPECT", target=".",
            hypothesis="The files most related to the goal contain the code and tests the plan must ground on",
            falsifiable_check="The selected paths are tracked and readable at the base commit",
            args=InspectArgs(paths=paths),
        )  # fmt: skip
        res = await router.call(env)
        return {"log": [f"INSPECT read {len(res.files)} files"]}

    async def decompose_node(state: RunState) -> dict:
        if svc.store.has_dag():
            return {}
        out = await rs.decompose(C.decompose_prompt(svc.goal, svc.store.load_context()))
        env = DecomposeEnvelope(
            branch_id="root", parent_branch="root", cmd="DECOMPOSE", target=".",
            hypothesis=out.hypothesis, falsifiable_check=out.falsifiable_check,
            verify=list(dict.fromkeys(c for n in out.nodes for c in n.verify)),
            args=DecomposeArgs(nodes=out.nodes),
        )  # fmt: skip
        res = await router.call(env)
        return {"log": [f"DECOMPOSE {res.node_count} nodes: {' -> '.join(res.order)}"]}

    async def schedule_node(state: RunState) -> Command:
        dag = svc.store.load_dag()
        done = dict(state.get("done") or {})
        escalated = {k for k, v in done.items() if v in ("escalated", "blocked")}
        blocked: dict[str, str] = {}
        for e in list(escalated):
            for d in dag.downstream_of(e):
                if d not in done:
                    blocked[d] = "blocked"
        passed = {k for k, v in done.items() if v == "passed"}
        if svc.over_budget():
            return Command(goto="finalize", update={"done": blocked, "status": "budget"})
        batch = dag.parallel_batch(passed, set(done) | set(blocked))
        if not batch:
            return Command(goto="finalize", update={"done": blocked})
        sends = [
            Send("solve_node", {"dag_node_id": nid, "expand_from": "root", "react_steps": 0, "observations": []})
            for nid in batch
        ]
        return Command(goto=sends, update={"done": blocked, "log": [f"SCHEDULE {batch}"]})

    async def finalize_node(state: RunState) -> dict:
        from acs.runtime.worktree import run_git

        done = state.get("done") or {}
        dag = svc.store.load_dag() if svc.store.has_dag() else None
        all_ids = [n.id for n in dag.nodes] if dag else []
        status = "DONE" if all_ids and all(done.get(i) == "passed" for i in all_ids) else "ESCALATED"
        if state.get("status") == "budget" and status != "DONE":
            status = "ESCALATED"
        info = svc.store.load_run()
        stat = run_git(svc.repo, ["diff", "--stat", info.base_sha, svc.worktrees.result_branch], check=False)
        svc.worktrees.remove_result_worktree()
        from acs.schemas.state import now_iso

        svc.store.update_run(status=status, finished=now_iso(), final_diff_stat=stat.strip(),
                             escalations=[k for k, v in done.items() if v != "passed"])  # fmt: skip
        svc.tracer.end_run(status, {"nodes": done, "result_branch": svc.worktrees.result_branch})
        return {"status": status, "log": [f"FINALIZE {status}"]}

    # ------------------------------------------------------------------ per-node subgraph
    def guard(fn):
        async def wrapped(state: NodeState) -> dict:
            try:
                if svc.over_budget():
                    return {"route": "escalate", "breaker": "budget",
                            "breaker_reason": f"wall-clock budget of {cfg.max_wall_seconds}s exhausted"}  # fmt: skip
                return await fn(state)
            except Exception as exc:  # noqa: BLE001 - surfaced as an escalation bundle, never swallowed silently
                return {"route": "escalate", "breaker": "internal_error",
                        "breaker_reason": f"{type(exc).__name__}: {exc}"}  # fmt: skip

        wrapped.__name__ = fn.__name__
        return wrapped

    async def branch(state: NodeState) -> dict:
        nid = state["dag_node_id"]
        node, node_txt = node_ctx(nid)
        tree = svc.store.load_tree(nid)
        if not tree.nodes:
            svc.tracer.start_node(nid, node.goal)
            svc.store.set_node_status(nid, "running")
        parent_id = state.get("expand_from") or "root"
        parent = tree.nodes.get(parent_id)
        k = cfg.k_for(node.ambiguity)
        refl = memory(nid)
        ctx = svc.store.load_context()
        out = await rs.propose(C.branch_prompt(svc.goal, node_txt, ctx, refl, k, parent))
        merged = None
        if k > 1 and len(out.candidates) > 1:
            ranked = keep_best_n(out.candidates, lookahead_values(out.candidates, cfg.value_lambda), k)
            agg = await rs.aggregate(C.aggregate_prompt(svc.goal, node_txt, ranked))
            merged = agg.merged_plan
        env = BranchEnvelope(
            branch_id=parent_id, parent_branch=parent.parent_branch if parent else "root", cmd="BRANCH",
            target=(node.targets or ["."])[0], hypothesis=out.hypothesis, falsifiable_check=out.falsifiable_check,
            prior_reflections=refl, verify=node.verify,
            args=BranchArgs(dag_node_id=nid, candidates=out.candidates, merged_plan=merged),
        )  # fmt: skip
        res = await router.call(env)
        if res.selected is None:
            return {"route": "escalate", "breaker": "tree_exhausted",
                    "breaker_reason": "no hypothesis could be created within depth/branch limits"}  # fmt: skip
        return {"route": "synth", "branch_id": res.selected, "expand_from": None, "react_steps": 0,
                "observations": [], "log": [f"{nid} BRANCH +{res.created} -> {res.selected}"]}  # fmt: skip

    async def synth(state: NodeState) -> dict:
        nid, bid = state["dag_node_id"], state["branch_id"]
        node, node_txt = node_ctx(nid)
        hyp = svc.store.load_tree(nid).nodes[bid]
        steps = state.get("react_steps", 0)
        obs = list(state.get("observations") or [])
        refl = memory(nid)
        out = await rs.synth_step(
            C.synth_prompt(svc.goal, node_txt, hyp, refl, obs, svc.store.load_context(), steps, cfg.react_max_steps)
        )
        env = SynthEnvelope(
            branch_id=bid, parent_branch=hyp.parent_branch, cmd="SYNTH",
            target=(out.paths or hyp.targets or node.targets or ["."])[0],
            hypothesis=out.hypothesis, falsifiable_check=out.falsifiable_check, prior_reflections=refl,
            verify=_verify_cmds(node, hyp),
            args=SynthArgs(dag_node_id=nid, thought=out.thought, action=out.action, paths=out.paths, edits=out.edits),
        )  # fmt: skip
        res = await router.call(env)
        observation = "\n".join(res.observations + [f"ERROR: {e}" for e in res.errors]) or "(no output)"
        obs.append(f"Thought {steps + 1}: {out.thought}\nAction {steps + 1}: {out.action} {out.paths or ''}\n"
                   f"Observation {steps + 1}: {observation}")  # fmt: skip
        steps += 1
        nxt = "verify" if out.action == "finish" or steps >= cfg.react_max_steps else "synth"
        return {"route": nxt, "react_steps": steps, "observations": obs}

    async def verify(state: NodeState) -> dict:
        nid, bid = state["dag_node_id"], state["branch_id"]
        node, _ = node_ctx(nid)
        hyp = svc.store.load_tree(nid).nodes[bid]
        env = VerifyEnvelope(
            branch_id=bid, parent_branch=hyp.parent_branch, cmd="VERIFY", target=".",
            hypothesis=hyp.hypothesis, falsifiable_check=hyp.falsifiable_check, prior_reflections=memory(nid),
            verify=_verify_cmds(node, hyp), args=VerifyArgs(dag_node_id=nid, rubric=node.rubric),
        )  # fmt: skip
        res = await router.call(env)
        if res.blocked_reason:
            return {"route": "escalate", "breaker": "blast_radius", "breaker_reason": res.blocked_reason}
        if res.passed:
            return {"route": "checkpoint", "log": [f"{nid} VERIFY {bid} PASS"]}
        return {"route": "reflect", "last_failure": res.failure_output,
                "log": [f"{nid} VERIFY {bid} FAIL reward={res.reward}"]}  # fmt: skip

    async def reflect(state: NodeState) -> dict:
        nid, bid = state["dag_node_id"], state["branch_id"]
        node, node_txt = node_ctx(nid)
        hyp = svc.store.load_tree(nid).nodes[bid]
        refl = memory(nid)
        failure = state.get("last_failure") or "(no failure output)"
        out = await rs.reflect(C.reflect_prompt(svc.goal, node_txt, hyp, refl, failure))
        env = ReflectEnvelope(
            branch_id=bid, parent_branch=hyp.parent_branch, cmd="REFLECT", target=".",
            hypothesis=out.hypothesis, falsifiable_check=out.falsifiable_check, prior_reflections=refl,
            verify=_verify_cmds(node, hyp),
            args=ReflectArgs(dag_node_id=nid, failure_output=failure, root_cause=out.root_cause,
                             falsified_assumption=out.falsified_assumption, suggested=out.suggested),
        )  # fmt: skip
        res = await router.call(env)
        log = [f"{nid} REFLECT {bid} -> {res.decision} ({res.reason})"]
        if res.decision == "escalate":
            return {"route": "escalate", "breaker": res.breaker or "tree_exhausted", "breaker_reason": res.reason,
                    "log": log}  # fmt: skip
        if res.needs_expansion_from:
            return {"route": "branch", "expand_from": res.needs_expansion_from, "log": log}
        carry = [f"Previous attempt on {bid} failed verification:\n{failure[-2500:]}\n"
                 f"Reflection: {out.root_cause} (falsified: {out.falsified_assumption})"]  # fmt: skip
        return {"route": "synth", "branch_id": res.next_branch, "react_steps": 0,
                "observations": carry if res.decision == "refine" else [], "log": log}  # fmt: skip

    async def checkpoint(state: NodeState) -> dict:
        nid, bid = state["dag_node_id"], state["branch_id"]
        node, _ = node_ctx(nid)
        hyp = svc.store.load_tree(nid).nodes[bid]
        env = CheckpointEnvelope(
            branch_id=bid, parent_branch=hyp.parent_branch, cmd="CHECKPOINT", target=".",
            hypothesis=hyp.hypothesis, falsifiable_check=hyp.falsifiable_check, prior_reflections=memory(nid),
            verify=_verify_cmds(node, hyp), args=CheckpointArgs(dag_node_id=nid, summary=hyp.title),
        )  # fmt: skip
        res = await router.call(env)
        if res.passed:
            svc.store.set_node_status(nid, "passed")
            svc.tracer.end_node(nid, "passed")
            return {"route": "end", "done": {nid: "passed"},
                    "log": [f"{nid} CHECKPOINT {bid} commit {(res.commit_sha or '')[:10]}"]}  # fmt: skip
        return {"route": "reflect",
                "last_failure": "Independent adversarial critic rejected the change:\n" + res.failure_output,
                "log": [f"{nid} CHECKPOINT {bid} critic FAIL"]}  # fmt: skip

    async def escalate(state: NodeState) -> dict:
        from pathlib import Path

        nid = state["dag_node_id"]
        tree = svc.store.load_tree(nid)
        failures = svc.store.failures(nid)
        best = max(tree.nodes.values(), key=lambda n: (n.best_reward, -tree._seq(n.branch_id)), default=None)
        bundle = DiagnosticBundle(
            run_id=svc.run_id, dag_node_id=nid, breaker=state.get("breaker", "internal_error"),  # type: ignore[arg-type]
            reason=state.get("breaker_reason", ""),
            tried=[TriedHypothesis(branch_id=n.branch_id, parent_branch=n.parent_branch, depth=n.depth, title=n.title,
                                   hypothesis=n.hypothesis, falsifiable_check=n.falsifiable_check, status=n.status,
                                   best_reward=n.best_reward, prior_value=n.prior_value)
                   for n in tree.nodes.values()],
            falsified_assumptions=list(dict.fromkeys(f.falsified_assumption for f in failures)),
            best_branch=best.branch_id if best else None, best_reward=best.best_reward if best else 0.0,
            best_partial_diff=svc.store.load_diff(nid, best.branch_id) if best else "",
            trace_url=svc.tracer.trace_url(),
            resume_hint=("Address the breaker (e.g. opt in via .acs/policy.json, adjust limits with ACS_* settings, "
                         "or refine the goal), then start a new `acs run`; the best partial diff is attached."),
        )  # fmt: skip
        svc.store.save_bundle(bundle)
        for n in tree.nodes.values():  # keep only the best worktree for inspection
            if best is not None and n.branch_id == best.branch_id:
                continue
            svc.worktrees.remove(Path(n.worktree_path) if n.worktree_path else None, n.git_branch)
            n.worktree_path, n.git_branch = None, None
        svc.store.save_tree(tree)
        svc.store.set_node_status(nid, "escalated")
        svc.tracer.end_node(nid, f"escalated:{bundle.breaker}")
        return {"done": {nid: "escalated"}, "log": [f"{nid} ESCALATE {bundle.breaker}: {bundle.reason}"]}

    def route(state: NodeState) -> str:
        return state.get("route", "escalate")

    sub = StateGraph(NodeState, output_schema=NodeOutput)
    for name, fn in [("branch", branch), ("synth", synth), ("verify", verify), ("reflect", reflect),
                     ("checkpoint", checkpoint)]:  # fmt: skip
        sub.add_node(name, guard(fn))
    sub.add_node("escalate", escalate)
    sub.add_edge(START, "branch")
    sub.add_conditional_edges("branch", route, {"synth": "synth", "escalate": "escalate"})
    sub.add_conditional_edges("synth", route, {"synth": "synth", "verify": "verify", "escalate": "escalate"})
    sub.add_conditional_edges(
        "verify", route, {"checkpoint": "checkpoint", "reflect": "reflect", "escalate": "escalate"}
    )
    sub.add_conditional_edges(
        "reflect", route, {"synth": "synth", "branch": "branch", "escalate": "escalate"}
    )
    sub.add_conditional_edges("checkpoint", route, {"end": END, "reflect": "reflect", "escalate": "escalate"})
    sub.add_edge("escalate", END)
    solve = sub.compile()

    g = StateGraph(RunState)
    g.add_node("inspect", inspect_node)
    g.add_node("decompose", decompose_node)
    g.add_node("schedule", schedule_node, destinations=("solve_node", "finalize"))
    g.add_node("solve_node", solve)
    g.add_node("finalize", finalize_node)
    g.add_edge(START, "inspect")
    g.add_edge("inspect", "decompose")
    g.add_edge("decompose", "schedule")
    g.add_edge("solve_node", "schedule")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)
