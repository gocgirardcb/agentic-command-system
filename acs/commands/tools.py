"""The seven ACS command handlers (R-4.1 - R-4.7).

Each takes a validated envelope, performs the grounded action over plain files / git / sandbox, logs the
envelope + observation (``envelopes.jsonl`` + tracer, R-3.3) and returns a typed result. Deterministic policy
(breakers, caps, blast radius) is enforced here in code, never delegated to the LLM.
"""

from __future__ import annotations

import fnmatch
from pathlib import Path

from acs.cognition.error_hash import error_hash
from acs.cognition.search import apply_aggregation, keep_best_n, lookahead_values
from acs.cognition.untrusted import frame
from acs.commands.services import Services
from acs.runtime.blast_radius import decide
from acs.runtime.patch import PatchError, apply_edits, safe_path
from acs.runtime.rubric.base import ADVERSARIAL_RUBRIC, build_subject
from acs.runtime.worktree import GitError, run_git
from acs.schemas.dag import Dag
from acs.schemas.envelope import (
    BaseEnvelope,
    BranchEnvelope,
    CheckpointEnvelope,
    DecomposeEnvelope,
    InspectEnvelope,
    ReflectEnvelope,
    SynthEnvelope,
    VerifyEnvelope,
)
from acs.schemas.results import (
    BranchResult,
    CheckpointResult,
    CommandRun,
    DecomposeResult,
    FileView,
    InspectResult,
    ReflectResult,
    SynthResult,
    VerifyResult,
)
from acs.schemas.state import ArtifactRef, EpisodicFailure, HypothesisNode

MAX_FILE_CHARS = 8_000
MAX_INSPECT_FILES = 40


def _record(svc: Services, env: BaseEnvelope, result, dag_node_id: str | None) -> None:
    env_d = env.model_dump(mode="json")
    res_d = result.model_dump(mode="json")
    svc.store.append_jsonl("envelopes.jsonl", {"envelope": env_d, "result": res_d})
    svc.tracer.event(env.cmd, dag_node_id, env.branch_id if env.branch_id != "root" else None, env_d, res_d)


def _read_text(path: Path, limit: int = MAX_FILE_CHARS) -> tuple[str, bool]:
    try:
        data = path.read_bytes()
    except OSError as exc:
        return f"<unreadable: {exc}>", False
    if b"\x00" in data[:2048]:
        return "<binary file>", False
    text = data.decode("utf-8", "replace")
    return (text[:limit], True) if len(text) > limit else (text, False)


# ============================================================================== INSPECT (R-4.1)
async def inspect(svc: Services, env: InspectEnvelope) -> InspectResult:
    root = svc.read_root()
    args = env.args
    tracked = [p for p in run_git(root, ["ls-files"]).splitlines() if p.strip()]
    wanted: list[str] = []
    patterns = (args.paths if args else []) or [env.target]
    for pat in patterns:
        if pat in (".", "./"):
            continue
        hits = [p for p in tracked if fnmatch.fnmatch(p, pat) or p == pat or p.startswith(pat.rstrip("/") + "/")]
        wanted.extend(h for h in hits if h not in wanted)
    files: list[FileView] = []
    for rel in wanted[:MAX_INSPECT_FILES]:
        try:
            path = safe_path(root, rel)
        except PatchError:
            continue
        if path.is_file():
            text, trunc = _read_text(path)
            files.append(FileView(path=rel, content=text, truncated=trunc))
    matches: list[str] = []
    if args and args.query:
        out = run_git(root, ["grep", "-n", "-F", "-I", "--", args.query], check=False)
        matches = out.splitlines()[:60]
    n = args.git_log_n if args else 5
    git_log = run_git(root, ["log", f"-n{n}", "--stat", "--format=%h %s"], check=False)[:6000]
    has_parent = run_git(root, ["rev-parse", "--verify", "-q", "HEAD~1"], check=False).strip()
    git_diff = run_git(root, ["diff", "HEAD~1", "HEAD"], check=False)[:8000] if has_parent else ""
    result = InspectResult(files=files, matches=matches, git_log=git_log, git_diff=git_diff, tracked_files=tracked[:500])
    ctx = svc.store.load_context()
    ctx_files = {f["path"]: f for f in ctx.get("files", [])}
    for f in files:
        ctx_files[f.path] = f.model_dump()
    svc.store.save_context({**result.model_dump(), "files": list(ctx_files.values())})
    _record(svc, env, result, None)
    return result


# ============================================================================== DECOMPOSE (R-4.2)
async def decompose(svc: Services, env: DecomposeEnvelope) -> DecomposeResult:
    if env.args is None:
        raise ValueError("DECOMPOSE requires args.nodes")
    dag = Dag(nodes=env.args.nodes)
    svc.store.save_dag(dag)
    result = DecomposeResult(order=dag.topological_order(), node_count=len(dag.nodes))
    _record(svc, env, result, None)
    return result


# ============================================================================== BRANCH (R-4.3)
async def branch(svc: Services, env: BranchEnvelope) -> BranchResult:
    if env.args is None:
        raise ValueError("BRANCH requires args")
    a = env.args
    node = svc.store.load_dag().by_id()[a.dag_node_id]
    tree = svc.store.load_tree(a.dag_node_id)
    k = svc.config.k_for(node.ambiguity)
    capacity = svc.config.max_branches_per_node - len(tree.nodes)
    parent_id = env.branch_id  # the node being expanded ("root" for the first expansion)
    parent = tree.nodes.get(parent_id)
    depth = (parent.depth + 1) if parent else 1
    created: list[str] = []
    values_out: dict[str, float] = {}
    if capacity > 0 and depth <= svc.config.max_depth and a.candidates:
        values = lookahead_values(a.candidates, svc.config.value_lambda)
        ranked = keep_best_n(a.candidates, values, min(k, capacity))
        if ranked:
            top, top_val = ranked[0]
            ranked[0] = (apply_aggregation(top, a.merged_plan), top_val)
        base_ref = parent.git_branch if parent and parent.git_branch else svc.worktrees.result_head()
        for cand, val in ranked:
            bid = tree.new_id()
            tree.add(
                HypothesisNode(
                    branch_id=bid, parent_branch=parent_id if parent else "root", dag_node_id=a.dag_node_id,
                    depth=depth, title=cand.title, approach_key=cand.approach_key, plan=cand.plan,
                    hypothesis=cand.hypothesis, falsifiable_check=cand.falsifiable_check, verify=cand.verify,
                    targets=cand.targets, prior_value=val, base_ref=base_ref,
                )
            )  # fmt: skip
            created.append(bid)
            values_out[bid] = val
            svc.tracer.start_hypothesis(
                a.dag_node_id, bid, parent_id if parent else "root",
                {"title": cand.title, "hypothesis": cand.hypothesis, "prior_value": val},
            )  # fmt: skip
            svc.tracer.score("lookahead_value", val, a.dag_node_id, bid)
    selected = tree.select(svc.config.uct_w)
    if selected is not None:
        selected.status = "active"
    svc.store.save_tree(tree)
    result = BranchResult(created=created, selected=selected.branch_id if selected else None, values=values_out)
    _record(svc, env, result, a.dag_node_id)
    return result


def _hyp(svc: Services, dag_node_id: str, branch_id: str):
    tree = svc.store.load_tree(dag_node_id)
    if branch_id not in tree.nodes:
        raise ValueError(f"unknown branch {branch_id} for node {dag_node_id}")
    return tree, tree.nodes[branch_id]


def _ensure_worktree(svc: Services, dag_node_id: str, branch_id: str) -> Path:
    tree, hyp = _hyp(svc, dag_node_id, branch_id)
    if hyp.worktree_path and Path(hyp.worktree_path).exists():
        return Path(hyp.worktree_path)
    base = hyp.base_ref or svc.worktrees.result_head()
    path, git_branch = svc.worktrees.create(dag_node_id, branch_id, base)
    hyp.worktree_path, hyp.git_branch, hyp.base_ref = str(path), git_branch, base
    svc.store.save_tree(tree)
    return path


# ============================================================================== SYNTH (R-4.4)
async def synth(svc: Services, env: SynthEnvelope) -> SynthResult:
    if env.args is None:
        raise ValueError("SYNTH requires args")
    a = env.args
    wt = _ensure_worktree(svc, a.dag_node_id, env.branch_id)
    result = SynthResult(action=a.action, worktree=str(wt))
    if a.action == "read":
        for rel in a.paths[:20]:
            try:
                p = safe_path(wt, rel)
            except PatchError as exc:
                result.errors.append(str(exc))
                continue
            if p.is_file():
                text, _ = _read_text(p, 16_000)
                result.observations.append(frame(rel, text))
            elif p.is_dir():
                listing = "\n".join(sorted(x.name + ("/" if x.is_dir() else "") for x in p.iterdir())[:200])
                result.observations.append(frame(rel + "/", listing))
            else:
                result.errors.append(f"{rel} does not exist")
    elif a.action == "edit":
        report = apply_edits(wt, a.edits)
        result.applied = report.applied
        result.errors = report.errors
        if report.applied:
            result.observations.append(f"applied edits to: {', '.join(report.applied)}")
    else:
        changed = svc.worktrees.changed_paths(wt, _hyp(svc, a.dag_node_id, env.branch_id)[1].base_ref or "HEAD")
        result.observations.append(f"finished; changed files: {', '.join(changed) or 'none'}")
    _record(svc, env, result, a.dag_node_id)
    return result


# ============================================================================== VERIFY (R-4.5)
async def verify(svc: Services, env: VerifyEnvelope) -> VerifyResult:
    if env.args is None:
        raise ValueError("VERIFY requires args")
    a = env.args
    wt = _ensure_worktree(svc, a.dag_node_id, env.branch_id)
    commands = list(dict.fromkeys(c.strip() for c in env.verify if c.strip()))
    runs: list[CommandRun] = []
    result: VerifyResult
    if not commands:
        result = VerifyResult(
            passed=False, reward=0.0,
            failure_output="no deterministic verification commands declared - the hypothesis is not falsifiable",
        )  # fmt: skip
    else:
        blocked = None
        for cmd in commands:
            d = decide(cmd, svc.policy)
            if not d.allowed:
                blocked = f"{cmd!r}: {d.reason}"
                runs.append(CommandRun(command=cmd, exit_code=-1, output=d.reason, blocked=True,
                                       classification=d.classification.render()))  # fmt: skip
                break
        if blocked:
            result = VerifyResult(passed=False, reward=0.0, runs=runs, blocked_reason=blocked, failure_output=blocked)
        else:
            sandbox = await svc.ensure_sandbox()
            for cmd in commands:
                d = decide(cmd, svc.policy)
                res = await sandbox.run(cmd, wt, svc.config.command_timeout, network=d.needs_network)
                runs.append(CommandRun(command=cmd, exit_code=res.exit_code, output=res.output,
                                       classification=d.classification.render()))  # fmt: skip
            passed_n = sum(1 for r in runs if r.exit_code == 0)
            det_pass = passed_n == len(runs)
            reward = passed_n / len(runs)
            failure = "\n\n".join(f"$ {r.command}\n(exit {r.exit_code})\n{r.output}" for r in runs if r.exit_code != 0)
            rubric = None
            if det_pass and a.rubric:
                diff = svc.worktrees.diff(wt, _hyp(svc, a.dag_node_id, env.branch_id)[1].base_ref or "HEAD")
                node = svc.store.load_dag().by_id()[a.dag_node_id]
                evidence = "\n".join(f"$ {r.command} -> exit {r.exit_code}" for r in runs)
                subject = build_subject(svc.goal, node.goal, node.verification_criteria, diff, evidence)
                rubric = await svc.rubric.evaluate(subject, a.rubric, "verify")
                reward = (reward + rubric.pass_fraction) / 2
                if not rubric.passed:
                    failure = rubric.failure_text()
            passed = det_pass and (rubric is None or rubric.passed)
            result = VerifyResult(passed=passed, reward=1.0 if passed else round(reward, 4), runs=runs,
                                  rubric=rubric, failure_output="" if passed else failure)  # fmt: skip
    tree, hyp = _hyp(svc, a.dag_node_id, env.branch_id)
    hyp.best_reward = max(hyp.best_reward, result.reward)
    svc.store.save_tree(tree)
    try:
        svc.store.save_diff(a.dag_node_id, env.branch_id, svc.worktrees.diff(wt, hyp.base_ref or "HEAD"))
    except GitError:
        pass
    svc.store._write_json(svc.store.node_dir(a.dag_node_id) / f"verify-{env.branch_id}.json", result)
    svc.tracer.score("verify_reward", result.reward, a.dag_node_id, env.branch_id)
    _record(svc, env, result, a.dag_node_id)
    return result


# ============================================================================== REFLECT (R-4.6, R-6.1, R-6.2)
async def reflect(svc: Services, env: ReflectEnvelope) -> ReflectResult:
    if env.args is None:
        raise ValueError("REFLECT requires args")
    a = env.args
    cfg = svc.config
    tree, hyp = _hyp(svc, a.dag_node_id, env.branch_id)
    h = error_hash(a.failure_output)
    svc.store.append_failure(
        EpisodicFailure(
            error_hash=h, root_cause=a.root_cause, falsified_assumption=a.falsified_assumption,
            branch_id=env.branch_id, dag_node_id=a.dag_node_id,
            verify_cmd="; ".join(env.verify), excerpt=a.failure_output[-1500:],
        )
    )  # fmt: skip
    hyp.hash_streak = hyp.hash_streak + 1 if hyp.last_error_hash == h else 1
    hyp.last_error_hash = h
    last_reward = hyp.best_reward if hyp.best_reward < 1.0 else 0.0
    tree.backprop(env.branch_id, last_reward - 1.0)  # LATS: failed terminal contributes negatively
    pruned = False
    reason = ""
    decision: str
    if hyp.hash_streak >= cfg.hash_stop_repeats:
        # R-6.1 cycle & error-hash stop: prune immediately instead of repeating a circular fix
        hyp.status = "pruned"
        pruned = True
        reason = f"identical error hash {h} on {hyp.hash_streak} consecutive reflections - branch pruned"
        decision = "backtrack"
    elif a.suggested == "refine" and hyp.refines < cfg.max_refines_per_branch:
        hyp.refines += 1
        decision = "refine"
        reason = f"refining {env.branch_id} (attempt {hyp.refines}/{cfg.max_refines_per_branch})"
    else:
        hyp.status = "failed"
        decision = "backtrack"
        reason = "approach falsified" if a.suggested == "backtrack" else "refine budget exhausted"
    result = ReflectResult(decision=decision, error_hash=h, pruned=pruned, reason=reason)  # type: ignore[arg-type]
    if decision == "refine":
        result.next_branch = env.branch_id
    else:
        if hyp.worktree_path and Path(hyp.worktree_path).exists():
            try:
                svc.worktrees.snapshot(Path(hyp.worktree_path), f"acs snapshot {env.branch_id} ({hyp.status})")
            except GitError:
                pass
        if pruned:
            svc.worktrees.remove(Path(hyp.worktree_path) if hyp.worktree_path else None, hyp.git_branch)
            hyp.worktree_path, hyp.git_branch = None, None
        svc.tracer.end_hypothesis(env.branch_id, hyp.status)
        nxt = tree.select(cfg.uct_w)
        if nxt is not None:
            nxt.status = "active"
            result.next_branch = nxt.branch_id
            result.reason += f"; backtracking to {nxt.branch_id} (UCT)"
        else:
            expanded = tree.expanded_parents()
            parent = None
            candidates = sorted(
                (n for n in tree.nodes.values()
                 if n.status == "failed" and n.depth < cfg.max_depth and n.branch_id not in expanded),
                key=lambda n: (-n.best_reward, -n.mean_value, tree._seq(n.branch_id)),
            )  # fmt: skip
            if candidates:
                parent = candidates[0].branch_id
            if parent and len(tree.nodes) < cfg.max_branches_per_node:
                result.needs_expansion_from = parent
                result.reason += f"; frontier empty - expanding children of {parent}"
            else:
                result.decision = "escalate"
                all_pruned = all(n.status == "pruned" for n in tree.nodes.values())
                result.breaker = "error_hash_cycle" if all_pruned else "tree_exhausted"
                result.reason += (
                    f"; search tree exhausted ({len(tree.nodes)}/{cfg.max_branches_per_node} branches, "
                    f"max depth {cfg.max_depth})"
                )
    svc.store.save_tree(tree)
    _record(svc, env, result, a.dag_node_id)
    return result


# ============================================================================== CHECKPOINT (R-4.7, R-1.5)
async def checkpoint(svc: Services, env: CheckpointEnvelope) -> CheckpointResult:
    if env.args is None:
        raise ValueError("CHECKPOINT requires args")
    a = env.args
    node = svc.store.load_dag().by_id()[a.dag_node_id]
    tree, hyp = _hyp(svc, a.dag_node_id, env.branch_id)
    wt = Path(hyp.worktree_path) if hyp.worktree_path else _ensure_worktree(svc, a.dag_node_id, env.branch_id)
    base = hyp.base_ref or "HEAD"
    diff = svc.worktrees.diff(wt, base)
    vpath = svc.store.node_dir(a.dag_node_id) / f"verify-{env.branch_id}.json"
    evidence = ""
    if vpath.exists():
        import json

        v = json.loads(vpath.read_text(encoding="utf-8"))
        evidence = "\n".join(f"$ {r['command']} -> exit {r['exit_code']}\n{r['output'][-1500:]}" for r in v.get("runs", []))
    criteria = [*ADVERSARIAL_RUBRIC, *(f"Node criterion holds: {c}" for c in node.verification_criteria)]
    subject = build_subject(svc.goal, node.goal, node.verification_criteria, diff, evidence)
    critique = await svc.rubric.evaluate(subject, criteria, "critic")
    svc.tracer.score("critic_pass_fraction", critique.pass_fraction, a.dag_node_id, env.branch_id)
    if not critique.passed:
        result = CheckpointResult(passed=False, critique=critique, failure_output=critique.failure_text())
        _record(svc, env, result, a.dag_node_id)
        return result
    changed = svc.worktrees.changed_paths(wt, base)
    msg = f"acs({a.dag_node_id}): {node.goal[:72]}\n\nhypothesis: {hyp.hypothesis}\ncheck: {hyp.falsifiable_check}\nbranch: {env.branch_id}\nrun: {svc.run_id}"
    try:
        sha = _squash_promote(svc, wt, hyp.git_branch or "", msg)
    except GitError as exc:
        result = CheckpointResult(passed=False, critique=critique, failure_output=f"promotion failed: {exc}")
        _record(svc, env, result, a.dag_node_id)
        return result
    hyp.status = "passed"
    tree.backprop(env.branch_id, 1.0)
    svc.store.save_tree(tree)
    svc.store.save_artifact(
        ArtifactRef(dag_node_id=a.dag_node_id, branch_id=env.branch_id, commit_sha=sha, changed_paths=changed,
                    summary=a.summary or hyp.title or node.goal)
    )  # fmt: skip
    # Full reasoning tree logged with the checkpoint (R-4.7); then losers and the merged winner vanish (R-3.5.2).
    result = CheckpointResult(passed=True, commit_sha=sha, critique=critique, changed_paths=changed)
    svc.tracer.event("CHECKPOINT", a.dag_node_id, None, {"tree": tree.model_dump(mode="json")}, {"commit": sha})
    for other in tree.nodes.values():
        svc.worktrees.remove(Path(other.worktree_path) if other.worktree_path else None, other.git_branch)
        if other.status not in ("passed",):
            svc.tracer.end_hypothesis(other.branch_id, other.status)
        other.worktree_path, other.git_branch = None, None
    svc.tracer.end_hypothesis(env.branch_id, "passed")
    svc.store.save_tree(tree)
    _record(svc, env, result, a.dag_node_id)
    return result


def _squash_promote(svc: Services, wt: Path, branch: str, message: str) -> str:
    """One clean commit per DAG node on the result branch (no WIP snapshots from failed parents)."""
    wm = svc.worktrees
    with wm.lock:
        run_git(wt, ["add", "-A"])
        if run_git(wt, ["diff", "--cached", "--name-only"]).strip():
            run_git(wt, ["commit", "-q", "--no-verify", "-m", f"acs wip {branch}"])
        try:
            run_git(wm.result_worktree, ["merge", "--squash", "-q", branch])
        except GitError:
            run_git(wm.result_worktree, ["reset", "-q", "--merge"], check=False)
            raise
        if run_git(wm.result_worktree, ["diff", "--cached", "--name-only"]).strip():
            run_git(wm.result_worktree, ["commit", "-q", "--no-verify", "-m", message])
        return wm.result_head()


HANDLERS = {
    "INSPECT": inspect,
    "DECOMPOSE": decompose,
    "BRANCH": branch,
    "SYNTH": synth,
    "VERIFY": verify,
    "REFLECT": reflect,
    "CHECKPOINT": checkpoint,
}
