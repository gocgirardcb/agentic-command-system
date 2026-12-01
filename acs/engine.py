"""Run / resume entry points: wires config, git worktrees, sandbox, rubric runner, tracer, MCP router and the
LangGraph state machine (SQLite checkpointer for crash-resume)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from acs.commands.services import Services
from acs.config import AcsConfig, OptInPolicy
from acs.graph.build import Engine, build_graph
from acs.mcp_server import make_router
from acs.observability.tracer import make_tracer
from acs.reasoning.reasoner import Reasoner, ReasonerRubricRunner
from acs.runtime.rubric.base import RubricRunner
from acs.runtime.sandbox import Sandbox, make_sandbox
from acs.runtime.worktree import WorktreeManager, run_git
from acs.schemas.state import DiagnosticBundle, now_iso
from acs.store import RunInfo, RunStore, new_run_id

log = logging.getLogger("acs")


class PreflightError(RuntimeError):
    pass


@dataclass
class RunOutcome:
    run_id: str
    status: str
    result_branch: str
    run_dir: Path
    bundles: list[DiagnosticBundle] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    diff_stat: str = ""


def _make_rubric(config: AcsConfig, reasoner: Reasoner) -> RubricRunner:
    if config.rubric_runner == "reasoner":
        return ReasonerRubricRunner(reasoner)
    from acs.runtime.rubric.promptfoo import PromptfooRubricRunner, node_available

    if not node_available():
        raise PreflightError(
            "the CHECKPOINT critic uses promptfoo, which needs Node >= 22 and npx on PATH; install Node or set "
            "ACS_RUBRIC_RUNNER=reasoner to run the critic through Pydantic AI instead"
        )
    return PromptfooRubricRunner(config.critic_model, config.promptfoo_version)


def preflight(repo: Path, config: AcsConfig) -> None:
    try:
        run_git(repo, ["rev-parse", "--verify", "HEAD"])
    except Exception as exc:  # noqa: BLE001
        raise PreflightError(f"{repo} is not a git repository with at least one commit") from exc
    if config.sandbox == "swerex":
        from acs.runtime.sandbox.swerex import docker_available, image_exists

        if not docker_available():
            raise PreflightError("sandbox 'swerex' needs a running Docker daemon (or set ACS_SANDBOX=e2b)")
        if not image_exists(config.sandbox_image):
            raise PreflightError(f"sandbox image {config.sandbox_image!r} is missing: run `acs sandbox build-image`")


async def _execute(svc: Services, reasoner: Reasoner, initial: dict | None) -> dict:
    db = svc.store.dir / "checkpoints.sqlite"
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver, make_router(svc) as router:
        graph = build_graph(Engine(svc=svc, reasoner=reasoner, router=router), checkpointer=saver)
        cfg = {"configurable": {"thread_id": svc.run_id}, "recursion_limit": svc.config.recursion_limit}
        return await graph.ainvoke(initial, config=cfg)


async def run(
    goal: str,
    repo: Path,
    config: AcsConfig | None = None,
    policy: OptInPolicy | None = None,
    reasoner: Reasoner | None = None,
    rubric: RubricRunner | None = None,
    sandbox: Sandbox | None = None,
    run_id: str | None = None,
    skip_preflight: bool = False,
) -> RunOutcome:
    config = config or AcsConfig()
    repo = Path(repo).resolve()
    if not skip_preflight:
        preflight(repo, config)
    policy = policy or OptInPolicy.load(repo)
    reasoner = reasoner or Reasoner(config)
    rubric = rubric or _make_rubric(config, reasoner)
    sandbox = sandbox or make_sandbox(config)
    run_id = run_id or new_run_id()
    wm = WorktreeManager(repo, run_id)
    wm.ensure_excluded()
    wm.reconcile()
    base_sha, base_branch = wm.head_sha(), wm.current_branch()
    wm.init_result(base_sha)
    store = RunStore(wm.repo, run_id)
    store.save_run(
        RunInfo(run_id=run_id, goal=goal, repo=str(wm.repo), base_sha=base_sha, base_branch=base_branch,
                result_branch=wm.result_branch, created=now_iso())
    )  # fmt: skip
    tracer = make_tracer(store.dir, config.langfuse_enabled, config.require_langfuse)
    tracer.start_run(run_id, goal, {"base_sha": base_sha, "base_branch": base_branch, "protocol": "ACS v0.4"})
    svc = Services(repo=wm.repo, run_id=run_id, goal=goal, config=config, policy=policy, store=store,
                   worktrees=wm, sandbox=sandbox, rubric=rubric, tracer=tracer)  # fmt: skip
    return await _finish(svc, reasoner, {"done": {}, "log": []})


async def resume(
    run_id: str,
    repo: Path,
    config: AcsConfig | None = None,
    reasoner: Reasoner | None = None,
    rubric: RubricRunner | None = None,
    sandbox: Sandbox | None = None,
) -> RunOutcome:
    config = config or AcsConfig()
    repo = Path(repo).resolve()
    store = RunStore(Path(run_git(repo, ["rev-parse", "--show-toplevel"]).strip()), run_id)
    info = store.load_run()
    if info.status != "running":
        raise PreflightError(f"run {run_id} already finished with status {info.status}")
    reasoner = reasoner or Reasoner(config)
    rubric = rubric or _make_rubric(config, reasoner)
    sandbox = sandbox or make_sandbox(config)
    wm = WorktreeManager(repo, run_id)
    wm.reconcile()
    wm.init_result(info.base_sha)
    tracer = make_tracer(store.dir, config.langfuse_enabled, config.require_langfuse)
    svc = Services(repo=wm.repo, run_id=run_id, goal=info.goal, config=config, policy=OptInPolicy.load(wm.repo),
                   store=store, worktrees=wm, sandbox=sandbox, rubric=rubric, tracer=tracer)  # fmt: skip
    return await _finish(svc, reasoner, None)


async def _finish(svc: Services, reasoner: Reasoner, initial: dict | None) -> RunOutcome:
    try:
        final = await _execute(svc, reasoner, initial)
    except BaseException:
        svc.tracer.flush()
        raise
    finally:
        await svc.close()
    info = svc.store.load_run()
    return RunOutcome(
        run_id=svc.run_id, status=final.get("status", info.status), result_branch=svc.worktrees.result_branch,
        run_dir=svc.store.dir, bundles=svc.store.bundles(), log=final.get("log", []), diff_stat=info.final_diff_stat,
    )  # fmt: skip
