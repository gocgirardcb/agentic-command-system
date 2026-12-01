"""Contract tests against the real libraries: Pydantic AI retries, Langfuse span tree, MCP server/client."""

from __future__ import annotations

import json
import os
import sys

import pytest
from helpers import Script, acs_config, dag_out, git, node

from acs.reasoning.reasoner import Reasoner


@pytest.mark.req("R-3.2", "R-7.1")
async def test_invalid_llm_output_is_retried_until_valid():
    bad = dag_out({"id": "E1", "goal": "x", "deps": ["E1"], "verify": []})  # self-dependency -> invalid
    good = dag_out(node("E1", "x", ["pytest"]))
    script = Script(planner=[bad, good])
    out = await script.reasoner(acs_config()).decompose("plan it")
    assert out.nodes[0].id == "E1" and len(script.prompts["planner"]) == 2


async def test_testmodel_contract_for_every_role():
    from pydantic_ai.models.test import TestModel

    r = Reasoner(acs_config(), models={role: TestModel() for role in
                                       ("planner", "brancher", "aggregator", "builder", "reflector", "critic")})
    assert (await r.aggregate("x")).merged_plan is not None
    assert (await r.reflect("x")).suggested in ("refine", "backtrack")
    assert (await r.critique("x")).items is not None


class _FakeObservation:
    def __init__(self, store, oid, **kw):
        self.id = oid
        self.kw = kw
        self.ended = False
        store.append(self)

    def update(self, **kw):
        self.kw.setdefault("updates", []).append(kw)

    def end(self):
        self.ended = True


class _FakeLangfuse:
    """Records the calls ACS makes against the Langfuse v5 client surface (no credentials involved)."""

    def __init__(self):
        self.observations: list[_FakeObservation] = []
        self.scores: list[dict] = []

    def create_trace_id(self, seed=None):
        return f"trace-{seed}"

    def start_observation(self, **kw):
        return _FakeObservation(self.observations, f"obs-{len(self.observations) + 1}", **kw)

    def create_score(self, **kw):
        self.scores.append(kw)

    def get_trace_url(self, trace_id=None):
        return f"https://langfuse.example/trace/{trace_id}"

    def flush(self):
        pass


@pytest.mark.req("R-2.5", "R-3.3", "R-7.3")
def test_langfuse_tracer_mirrors_hypothesis_tree():
    from acs.observability.tracer import LangfuseTracer

    fake = _FakeLangfuse()
    t = LangfuseTracer(client=fake)
    t.start_run("run-1", "goal", {})
    t.start_node("E1", "fix")
    t.start_hypothesis("E1", "E1-hyp-1", "root", {"title": "a"})
    t.start_hypothesis("E1", "E1-hyp-2", "E1-hyp-1", {"title": "child"})
    t.event("VERIFY", "E1", "E1-hyp-2", {"cmd": "VERIFY", "session_token": "do-not-leak-this"}, {"passed": True})
    t.score("verify_reward", 1.0, "E1", "E1-hyp-2")
    t.end_hypothesis("E1-hyp-2", "passed")
    t.end_hypothesis("E1-hyp-1", "failed")
    t.end_node("E1", "passed")
    t.end_run("DONE", {})
    obs = {o.kw["name"]: o for o in fake.observations}
    parent = lambda name: obs[name].kw["trace_context"].get("parent_span_id")  # noqa: E731
    assert all(o.kw["trace_context"]["trace_id"] == "trace-run-1" for o in fake.observations)
    assert parent("acs-run run-1") is None
    assert parent("node E1") == obs["acs-run run-1"].id
    assert parent("E1-hyp-1") == obs["node E1"].id
    assert parent("E1-hyp-2") == obs["E1-hyp-1"].id
    assert parent("VERIFY") == obs["E1-hyp-2"].id and obs["VERIFY"].kw["as_type"] == "tool"
    assert obs["VERIFY"].kw["input"]["session_token"] == "[REDACTED]"
    assert fake.scores[0]["observation_id"] == obs["E1-hyp-2"].id
    assert all(o.ended for o in fake.observations)
    assert t.trace_url() == "https://langfuse.example/trace/trace-run-1"


def test_tracer_defaults_to_jsonl_and_masks(tmp_path):
    from acs.observability.tracer import JsonlTracer, LangfuseTracer, make_tracer, mask_secrets

    t = make_tracer(tmp_path)
    assert [type(x) for x in t.tracers] == [JsonlTracer]
    t.event("SYNTH", "E1", "E1-hyp-1", {"password": "do-not-leak-this"}, {"note": "token=abcdefgh12345"})
    rec = json.loads((tmp_path / "trace.jsonl").read_text().splitlines()[-1])
    assert "do-not-leak-this" not in json.dumps(rec) and "abcdefgh12345" not in json.dumps(rec)
    sha = "3f2a9c41d0b7e8f6a5c4b3a291807f6e5d4c3b2a"
    assert mask_secrets(f"commit {sha} by author") == f"commit {sha} by author"  # audit trail kept
    assert "[REDACTED]" in mask_secrets("value " + "Ab3" * 10)
    assert any(isinstance(x, LangfuseTracer) for x in make_tracer(tmp_path, langfuse_enabled=True).tracers)


def _services(repo, run_id="mcp-run"):
    from acs.commands.services import Services
    from acs.config import OptInPolicy
    from acs.observability.tracer import make_tracer
    from acs.reasoning.reasoner import ReasonerRubricRunner
    from acs.runtime.sandbox.local import LocalTestDoubleSandbox
    from acs.runtime.worktree import WorktreeManager
    from acs.store import RunInfo, RunStore

    cfg = acs_config()
    wm = WorktreeManager(repo, run_id)
    wm.ensure_excluded()
    base = wm.head_sha()
    wm.init_result(base)
    store = RunStore(wm.repo, run_id)
    store.save_run(RunInfo(run_id=run_id, goal="Fix add()", repo=str(wm.repo), base_sha=base, base_branch="main",
                           result_branch=wm.result_branch))  # fmt: skip
    return Services(repo=wm.repo, run_id=run_id, goal="Fix add()", config=cfg, policy=OptInPolicy(), store=store,
                    worktrees=wm, sandbox=LocalTestDoubleSandbox(), rubric=ReasonerRubricRunner(Reasoner(cfg)),
                    tracer=make_tracer(store.dir))  # fmt: skip


@pytest.mark.req("R-4.0", "R-6.3", "R-7.3")
async def test_mcp_server_exposes_seven_annotated_tools(calc_repo):
    from mcp import Client

    from acs.mcp_server import TOOL_NAMES, build_mcp_server

    server = build_mcp_server(_services(calc_repo))
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == set(TOOL_NAMES.values())
        assert tools["acs_inspect"].annotations.read_only_hint is True
        for t in tools.values():
            assert t.annotations.destructive_hint in (None, False)
            assert t.annotations.open_world_hint is False
            assert t.output_schema is not None  # typed results -> structured content
        res = await client.call_tool("acs_decompose", {"envelope": {
            "branch_id": "root", "parent_branch": "root", "cmd": "DECOMPOSE", "target": ".",
            "hypothesis": "one node suffices", "falsifiable_check": "verify fails",
            "args": {"nodes": [node("E1", "Fix add()", ["pytest"], targets=["calc.py"])]}}})  # fmt: skip
        assert not res.is_error and res.structured_content["order"] == ["E1"]
        bad = await client.call_tool("acs_decompose", {"envelope": {
            "branch_id": "root", "parent_branch": "root", "cmd": "DECOMPOSE", "target": "/etc",
            "hypothesis": "x", "falsifiable_check": "y"}})  # fmt: skip
        assert bad.is_error


@pytest.mark.req("R-4.0")
async def test_mcp_stdio_transport_serves_tools(calc_repo):
    from mcp import Client, StdioServerParameters

    _services(calc_repo, "stdio-run")
    env = {**os.environ, "ACS_SANDBOX": "local", "ACS_ALLOW_UNSAFE_LOCAL_SANDBOX": "1",
           "ACS_RUBRIC_RUNNER": "reasoner", "PYDANTIC_AI_NO_BANNER": "1"}  # fmt: skip
    params = StdioServerParameters(command=sys.executable, args=["-m", "acs.cli", "mcp", "serve", "--run",
                                                                 "stdio-run", "--repo", str(calc_repo)], env=env)
    async with Client(params) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert len(names) == 7
        res = await client.call_tool("acs_inspect", {"envelope": {
            "branch_id": "root", "parent_branch": "root", "cmd": "INSPECT", "target": "calc.py",
            "hypothesis": "calc.py holds add()", "falsifiable_check": "file missing"}})  # fmt: skip
        assert not res.is_error
        assert res.structured_content["files"][0]["path"] == "calc.py"
    assert git(calc_repo, "status", "--porcelain").strip() == ""
