"""End-to-end scenarios over real git + the local sandbox test double, driven by scripted Pydantic AI models.

Every R-4 transition and every R-6 breaker is exercised. Commands are routed through the MCP tool layer
(``route_via_mcp=True``, the default).
"""

from __future__ import annotations

import json

import pytest
from helpers import (
    PYTEST,
    Script,
    acs_config,
    aggregate_out,
    branch_out,
    cand,
    critic_verdict,
    dag_out,
    edit_block,
    git,
    make_rubric,
    node,
    reflect_out,
    step,
)

from acs import engine
from acs.config import OptInPolicy
from acs.runtime.sandbox.local import LocalTestDoubleSandbox

FIX = edit_block("calc.py", "    return a - b", "    return a + b")
WRONG = edit_block("calc.py", "    return a - b", "    return abs(a) + abs(b)")


async def _run(repo, script: Script, cfg=None, policy=None, goal="Fix add() so the tests pass"):
    cfg = cfg or acs_config()
    reasoner = script.reasoner(cfg)
    return await engine.run(
        goal, repo, config=cfg, policy=policy or OptInPolicy(), reasoner=reasoner, rubric=make_rubric(reasoner),
        sandbox=LocalTestDoubleSandbox(), skip_preflight=True,
    )  # fmt: skip


def _envelopes(out) -> list[dict]:
    return [json.loads(ln) for ln in (out.run_dir / "envelopes.jsonl").read_text().splitlines()]


@pytest.mark.req("R-0.4", "R-1.1", "R-1.3", "R-1.5", "R-3.2", "R-4.1", "R-4.2", "R-4.3", "R-4.4", "R-4.5", "R-4.7",
                 "R-5.2", "R-3.5.2")  # fmt: skip
async def test_happy_path_single_hypothesis(calc_repo):
    script = Script(
        planner=[dag_out(node("E1", "Fix add()", [PYTEST], targets=["calc.py"]))],
        brancher=[branch_out(cand("Use plus", "plus", 0.9))],
        builder=[step("read", ["calc.py"]), step("edit", edits=FIX), step("finish")],
        critic=[critic_verdict(True)],
    )
    main_before = git(calc_repo, "rev-parse", "main")
    out = await _run(calc_repo, script)
    assert out.status == "DONE", out.log
    assert script.remaining() == {}
    # Winner is one clean commit on the result branch; the user's branch is untouched (R-5.2).
    assert git(calc_repo, "rev-parse", "main") == main_before
    assert "return a + b" in git(calc_repo, "show", f"{out.result_branch}:calc.py")
    log = git(calc_repo, "log", "--format=%s", f"main..{out.result_branch}").splitlines()
    assert log == ["acs(E1): Fix add()"]
    # Pruned/merged hypothesis branches and worktrees vanish (R-3.5.2).
    branches = git(calc_repo, "branch", "--list", "acs/*", "--format=%(refname:short)").split()
    assert branches == [out.result_branch]
    assert len(git(calc_repo, "worktree", "list").splitlines()) == 1
    # Every turn emitted a validated envelope; all seven-command types except REFLECT appear (R-3.2).
    cmds = [e["envelope"]["cmd"] for e in _envelopes(out)]
    assert cmds[:3] == ["INSPECT", "DECOMPOSE", "BRANCH"]
    assert cmds.count("SYNTH") == 3 and "VERIFY" in cmds and cmds[-1] == "CHECKPOINT"
    assert all(e["envelope"]["hypothesis"] and e["envelope"]["falsifiable_check"] for e in _envelopes(out))
    # Trace mirror has the hypothesis tree (R-2.5)
    kinds = [json.loads(ln)["kind"] for ln in (out.run_dir / "trace.jsonl").read_text().splitlines()]
    assert {"run_start", "node_start", "hypothesis_start", "command", "score", "run_end"} <= set(kinds)


def by_node(plan: dict[str, list[dict]]):
    """Callable script item dispatching on the DAG node named in the prompt (parallel-safe)."""
    queues = {k: list(v) for k, v in plan.items()}

    def fn(prompt: str) -> dict:
        for nid, q in queues.items():
            if f"DAG NODE {nid}:" in prompt and q:
                return q.pop(0)
        raise AssertionError(f"no scripted output left for prompt:\n{prompt[:600]}")

    fn.queues = queues  # type: ignore[attr-defined]
    return fn


@pytest.mark.req("R-1.2", "R-1.4", "R-2.2", "R-3.5.3", "R-4.3", "R-4.6", "R-5.3", "R-5.4")
async def test_backtrack_to_next_best_hypothesis(calc_repo):
    script = Script(
        planner=[dag_out(node("E1", "Fix add()", [PYTEST], targets=["calc.py"], ambiguity="ambiguous"))],
        brancher=[branch_out(cand("Absolute sum", "abs", 0.9), cand("Plain plus", "plus", 0.6),
                             cand("Use sum()", "builtin", 0.3))],
        aggregator=[aggregate_out("Absolute sum, guarding negatives")],
        builder=[step("edit", edits=WRONG), step("finish"), step("edit", edits=FIX), step("finish")],
        reflector=[reflect_out("abs() breaks negative operands", "operands are never negative")],
        critic=[critic_verdict(True)],
    )
    out = await _run(calc_repo, script)
    assert out.status == "DONE", out.log
    from acs.store import RunStore

    store = RunStore(calc_repo, out.run_id)
    tree = store.load_tree("E1")
    statuses = {b: n.status for b, n in tree.nodes.items()}
    assert statuses == {"E1-hyp-1": "failed", "E1-hyp-2": "passed", "E1-hyp-3": "open"}  # k=3 (R-5.3)
    assert tree.nodes["E1-hyp-1"].plan == "Absolute sum, guarding negatives"  # GoT aggregation folded in
    failures = store.failures("E1")
    assert len(failures) == 1 and failures[0].falsified_assumption == "operands are never negative"
    # Cross-branch learning: the sibling's SYNTH prompt and envelope carry the reflection (R-3.5.3)
    assert "operands are never negative" in script.prompts["builder"][2]
    synth_envs = [e["envelope"] for e in _envelopes(out) if e["envelope"]["cmd"] == "SYNTH"]
    assert synth_envs[-1]["branch_id"] == "E1-hyp-2" and synth_envs[-1]["prior_reflections"]
    assert "return a + b" in git(calc_repo, "show", f"{out.result_branch}:calc.py")


@pytest.mark.req("R-4.6", "R-1.4")
async def test_refine_active_branch(calc_repo):
    script = Script(
        planner=[dag_out(node("E1", "Fix add()", [PYTEST], targets=["calc.py"]))],
        brancher=[branch_out(cand("Fix operator", "op", 0.8))],
        builder=[step("edit", edits=WRONG), step("finish"),
                 step("edit", edits=edit_block("calc.py", "    return abs(a) + abs(b)", "    return a + b")),
                 step("finish")],
        reflector=[reflect_out("abs() was unnecessary", "abs is harmless", suggested="refine")],
        critic=[critic_verdict(True)],
    )
    out = await _run(calc_repo, script)
    assert out.status == "DONE", out.log
    from acs.store import RunStore

    tree = RunStore(calc_repo, out.run_id).load_tree("E1")
    assert list(tree.nodes) == ["E1-hyp-1"] and tree.nodes["E1-hyp-1"].refines == 1
    assert "Previous attempt on E1-hyp-1 failed" in script.prompts["builder"][2]


@pytest.mark.req("R-6.1", "R-6.0")
async def test_error_hash_cycle_prunes_and_escalates(calc_repo):
    script = Script(
        planner=[dag_out(node("E1", "Fix add()", [PYTEST], targets=["calc.py"]))],
        brancher=[branch_out(cand("Absolute sum", "abs", 0.9))],
        builder=[step("edit", edits=WRONG), step("finish"), step("finish")],
        reflector=[reflect_out("abs breaks negatives", "abs is fine", suggested="refine"),
                   reflect_out("same failure again", "retrying helps", suggested="refine")],
    )
    out = await _run(calc_repo, script)
    assert out.status == "ESCALATED"
    assert script.remaining() == {}
    (bundle,) = out.bundles
    assert bundle.breaker == "error_hash_cycle"
    assert [t.status for t in bundle.tried] == ["pruned"]
    assert "abs(a) + abs(b)" in bundle.best_partial_diff  # best partial diff returned (R-6.0)
    assert set(bundle.falsified_assumptions) == {"abs is fine", "retrying helps"}
    assert (out.run_dir / "bundle" / "E1.md").exists()
    branches = git(calc_repo, "branch", "--list", "acs/*", "--format=%(refname:short)").split()
    assert branches == [out.result_branch]  # pruned branch vanished
    assert git(calc_repo, "log", "--format=%s", f"main..{out.result_branch}").strip() == ""


@pytest.mark.req("R-6.2", "R-6.0", "R-1.4", "R-5.4")
async def test_tree_exhaustion_after_lats_expansion(calc_repo):
    cfg = acs_config(max_branches_per_node=2, max_depth=2)
    script = Script(
        planner=[dag_out(node("E1", "Fix add()", [PYTEST], targets=["calc.py"]))],
        brancher=[branch_out(cand("Absolute sum", "abs", 0.9)), branch_out(cand("Multiply", "mul", 0.4))],
        builder=[step("edit", edits=WRONG), step("finish"),
                 step("edit", edits=edit_block("calc.py", "    return abs(a) + abs(b)", "    return a * b")),
                 step("finish")],
        reflector=[reflect_out("abs breaks negatives", "abs is fine"),
                   reflect_out("multiplication is not addition", "a*b equals a+b for the tests")],
    )
    out = await _run(calc_repo, script, cfg=cfg)
    assert out.status == "ESCALATED"
    (bundle,) = out.bundles
    assert bundle.breaker == "tree_exhausted"
    assert [(t.branch_id, t.parent_branch, t.depth) for t in bundle.tried] == [
        ("E1-hyp-1", "root", 1), ("E1-hyp-2", "E1-hyp-1", 2)]
    assert bundle.falsified_assumptions == ["abs is fine", "a*b equals a+b for the tests"]
    assert "EXPANDING FROM FAILED HYPOTHESIS E1-hyp-1" in script.prompts["brancher"][1]
    # the child started from the parent's code (LATS revertible state via git)
    assert "a * b" in bundle.best_partial_diff or "abs" in bundle.best_partial_diff


@pytest.mark.req("R-6.3")
async def test_blast_radius_blocks_unopted_external_command(calc_repo):
    script = Script(
        planner=[dag_out(node("E1", "Fix add() and publish", [PYTEST, "git push origin main"], targets=["calc.py"]))],
        brancher=[branch_out(cand("Use plus", "plus", 0.9))],
        builder=[step("edit", edits=FIX), step("finish")],
    )
    out = await _run(calc_repo, script)
    assert out.status == "ESCALATED"
    (bundle,) = out.bundles
    assert bundle.breaker == "blast_radius" and "git push" in bundle.reason
    verify = [e for e in _envelopes(out) if e["envelope"]["cmd"] == "VERIFY"][0]["result"]
    assert verify["runs"][-1]["blocked"] is True


@pytest.mark.req("R-1.5", "R-5.1", "R-4.7")
async def test_adversarial_critic_rejection_loops_back(calc_repo):
    script = Script(
        planner=[dag_out(node("E1", "Fix add()", [PYTEST], targets=["calc.py"]))],
        brancher=[branch_out(cand("Use plus", "plus", 0.9))],
        builder=[step("edit", edits=FIX), step("finish"), step("finish")],
        reflector=[reflect_out("critic says edge cases missing", "tests cover everything", suggested="refine")],
        critic=[critic_verdict(False, "negative inputs untested"), critic_verdict(True)],
    )
    out = await _run(calc_repo, script)
    assert out.status == "DONE", out.log
    assert "adversarial critic rejected" in script.prompts["reflector"][0].lower()
    cps = [e for e in _envelopes(out) if e["envelope"]["cmd"] == "CHECKPOINT"]
    assert [c["result"]["passed"] for c in cps] == [False, True]
    assert "negative inputs untested" in cps[0]["result"]["failure_output"]


@pytest.mark.req("R-1.1", "R-4.2", "R-4.7")
async def test_parallel_dag_with_placeholders(tmp_path):
    from helpers import make_repo

    repo = make_repo(tmp_path / "multi", {
        "calc.py": "def add(a, b):\n    return a - b\n",
        "strutil.py": "def shout(s):\n    return s.lower()\n",
        "tests/test_calc.py": "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        "tests/test_str.py": "from strutil import shout\n\n\ndef test_shout():\n    assert shout('hi') == 'HI'\n",
        "README.md": "# demo\n",
    })  # fmt: skip
    readme_check = "python -c \"import sys; t=open('README.md').read(); sys.exit(0 if 'add' in t and 'shout' in t else 1)\""
    dag = dag_out(
        node("E1", "Fix add()", ["python -m pytest -q -p no:cacheprovider tests/test_calc.py"], targets=["calc.py"]),
        node("E2", "Fix shout()", ["python -m pytest -q -p no:cacheprovider tests/test_str.py"], targets=["strutil.py"]),
        node("E3", "Document usage of #E1 and #E2 in README", [readme_check], targets=["README.md"],
             deps=["E1", "E2"], inputs=["#E1", "#E2"]),
    )
    builder = by_node({
        "E1": [step("edit", edits=FIX), step("finish")],
        "E2": [step("edit", edits=edit_block("strutil.py", "    return s.lower()", "    return s.upper()")),
               step("finish")],
        "E3": [step("edit", edits=edit_block("README.md", "# demo", "# demo\n\nUse add(a, b) and shout(s).")),
               step("finish")],
    })  # fmt: skip
    brancher = by_node({"E1": [branch_out(cand("plus", "plus", 0.9))], "E2": [branch_out(cand("upper", "up", 0.9))],
                        "E3": [branch_out(cand("docs", "docs", 0.9))]})  # fmt: skip
    script = Script(planner=[dag], brancher=[brancher] * 3, builder=[builder] * 6, critic=[critic_verdict(True)] * 3)
    out = await _run(repo, script, goal="Fix add and shout, then document them")
    assert out.status == "DONE", out.log
    assert "SCHEDULE ['E1', 'E2']" in out.log and "SCHEDULE ['E3']" in out.log
    e3_prompt = next(p for p in script.prompts["brancher"] if "DAG NODE E3:" in p)
    assert "[E1: commit" in e3_prompt and "[E2: commit" in e3_prompt  # #E<n> placeholders resolved
    subjects = git(repo, "log", "--format=%s", f"main..{out.result_branch}").splitlines()
    assert len(subjects) == 3 and subjects[0].startswith("acs(E3)")
    readme = git(repo, "show", f"{out.result_branch}:README.md")
    assert "shout" in readme


def _contains(exc: BaseException, kind: type) -> bool:
    if isinstance(exc, kind):
        return True
    return any(_contains(e, kind) for e in getattr(exc, "exceptions", ()))


class Crash(BaseException):
    """Simulates the process dying mid-run (not an Exception, so no node guard swallows it)."""


@pytest.mark.req("R-2.4", "R-7.1")
async def test_resume_from_langgraph_checkpoint(calc_repo):
    cfg = acs_config()

    def crash(_prompt: str) -> dict:
        raise Crash()

    first = Script(
        planner=[dag_out(node("E1", "Fix add()", [PYTEST], targets=["calc.py"]))],
        brancher=[branch_out(cand("Use plus", "plus", 0.9))],
        builder=[step("read", ["calc.py"]), crash],
    )
    reasoner = first.reasoner(cfg)
    with pytest.raises(BaseException) as excinfo:
        await engine.run("Fix add()", calc_repo, config=cfg, policy=OptInPolicy(), reasoner=reasoner,
                         rubric=make_rubric(reasoner), sandbox=LocalTestDoubleSandbox(), skip_preflight=True,
                         run_id="resume-test")  # fmt: skip
    assert _contains(excinfo.value, Crash)
    second = Script(builder=[step("edit", edits=FIX), step("finish")], critic=[critic_verdict(True)])
    r2 = second.reasoner(cfg)
    out = await engine.resume("resume-test", calc_repo, config=cfg, reasoner=r2, rubric=make_rubric(r2),
                              sandbox=LocalTestDoubleSandbox())  # fmt: skip
    assert out.status == "DONE", out.log
    assert second.remaining() == {}
    assert "planner" not in second.prompts and "brancher" not in second.prompts  # no re-planning after resume


@pytest.mark.req("R-4.0")
async def test_direct_router_equivalent(calc_repo):
    script = Script(
        planner=[dag_out(node("E1", "Fix add()", [PYTEST], targets=["calc.py"]))],
        brancher=[branch_out(cand("Use plus", "plus", 0.9))],
        builder=[step("edit", edits=FIX), step("finish")],
        critic=[critic_verdict(True)],
    )
    out = await _run(calc_repo, script, cfg=acs_config(route_via_mcp=False))
    assert out.status == "DONE"
