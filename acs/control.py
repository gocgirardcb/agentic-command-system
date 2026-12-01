"""Project-level control plane: launch, track and resume ACS runs; exposed to Claude Code as an MCP server.

``acs mcp serve --project <dir>`` serves these tools (registered by ``acs install``):

* ``acs_start_run(goal)``   - start an autonomous run as a detached background process, return its run id
* ``acs_run_status(run_id)``- status, per-node progress, escalation bundles, result branch, log tail
* ``acs_list_runs()``       - recent runs
* ``acs_resume_run(run_id)``- resume a crashed run from its LangGraph checkpoint
* ``acs_doctor()``          - readiness checks

Blast-radius opt-ins are deliberately **not** tool parameters: they come only from ``.acs/policy.json`` written by
a human before the run (R-6.3), so the calling agent can never widen them.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, Field

from acs.doctor import Check, run_checks
from acs.store import RunStore, new_run_id

RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_GOAL_CHARS = 4000


class RunHandle(BaseModel):
    run_id: str
    pid: int
    run_dir: str
    console_log: str


class NodeProgress(BaseModel):
    dag_node_id: str
    goal: str
    status: str
    hypotheses: int = 0


class RunStatus(BaseModel):
    run_id: str
    goal: str
    status: str
    process: str
    result_branch: str
    created: str = ""
    finished: str | None = None
    nodes: list[NodeProgress] = Field(default_factory=list)
    escalations: list[str] = Field(default_factory=list)
    diff_stat: str = ""
    console_tail: str = ""
    review_hint: str = ""


class RunSummary(BaseModel):
    run_id: str
    status: str
    goal: str
    created: str = ""


class RunList(BaseModel):
    runs: list[RunSummary]


class DoctorReport(BaseModel):
    ready: bool
    checks: list[Check]


def _validate_run_id(run_id: str) -> str:
    if not RUN_ID_RE.match(run_id or ""):
        raise ValueError(f"invalid run id {run_id!r}")
    return run_id


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # reap if it is our own finished child (avoids zombies reporting as alive)
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        return True


def default_spawn(args: list[str], cwd: Path, log_path: Path) -> int:
    log = log_path.open("ab")
    kwargs: dict = {"cwd": str(cwd), "stdout": log, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
    if os.name == "nt":  # pragma: no cover
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen([sys.executable, "-m", "acs.cli", *args], **kwargs)
    log.close()
    return proc.pid


class Controller:
    def __init__(self, project: Path, spawn: Callable[[list[str], Path, Path], int] = default_spawn):
        from acs.runtime.worktree import run_git

        self.project = Path(run_git(Path(project), ["rev-parse", "--show-toplevel"]).strip())
        self.spawn = spawn
        self.runs_dir = self.project / ".acs" / "runs"

    def _launch(self, run_id: str, args: list[str]) -> RunHandle:
        run_dir = self.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        log_path = run_dir / "console.log"
        pid = self.spawn(args, self.project, log_path)
        (run_dir / "pid").write_text(str(pid), encoding="utf-8")
        return RunHandle(run_id=run_id, pid=pid, run_dir=str(run_dir), console_log=str(log_path))

    def start_run(self, goal: str) -> RunHandle:
        goal = (goal or "").strip()
        if not goal:
            raise ValueError("goal must not be empty")
        if len(goal) > MAX_GOAL_CHARS:
            raise ValueError(f"goal too long (> {MAX_GOAL_CHARS} chars)")
        run_id = new_run_id()
        return self._launch(run_id, ["run", "--goal", goal, "--repo", str(self.project), "--run-id", run_id])

    def resume_run(self, run_id: str) -> RunHandle:
        _validate_run_id(run_id)
        status = self.status(run_id)
        if status.process == "running":
            raise ValueError(f"run {run_id} is still running (pid alive)")
        if status.status not in ("running", "interrupted"):
            raise ValueError(f"run {run_id} already finished with status {status.status}")
        return self._launch(run_id, ["resume", run_id, "--repo", str(self.project)])

    def status(self, run_id: str) -> RunStatus:
        _validate_run_id(run_id)
        run_dir = self.runs_dir / run_id
        if not run_dir.is_dir():
            raise ValueError(f"unknown run {run_id}")
        pid_file = run_dir / "pid"
        pid = int(pid_file.read_text()) if pid_file.is_file() else -1
        alive = _pid_alive(pid)
        console = run_dir / "console.log"
        tail = console.read_text(encoding="utf-8", errors="replace")[-3000:] if console.is_file() else ""
        store = RunStore(self.project, run_id)
        if not store.run_path.is_file():
            return RunStatus(run_id=run_id, goal="", status="starting" if alive else "failed",
                             process="running" if alive else "exited", result_branch=f"acs/{run_id}/result",
                             console_tail=tail)  # fmt: skip
        info = store.load_run()
        nodes: list[NodeProgress] = []
        if store.has_dag():
            for n in store.load_dag().nodes:
                nodes.append(NodeProgress(dag_node_id=n.id, goal=n.goal, status=store.node_status(n.id) or "pending",
                                          hypotheses=len(store.load_tree(n.id).nodes)))  # fmt: skip
        process = "running" if alive else "exited"
        status = info.status
        if status == "running" and not alive and pid > 0:
            status = "interrupted"
        hint = ""
        if info.status == "DONE":
            hint = f"git diff {info.base_branch}...{info.result_branch}"
        elif info.status == "ESCALATED":
            hint = f"see {run_dir / 'bundle'}"
        elif status == "interrupted":
            hint = f"acs resume {run_id}"
        return RunStatus(
            run_id=run_id, goal=info.goal, status=status, process=process, result_branch=info.result_branch,
            created=info.created, finished=info.finished, nodes=nodes, escalations=info.escalations,
            diff_stat=info.final_diff_stat, console_tail=tail, review_hint=hint,
        )  # fmt: skip

    def list_runs(self, limit: int = 20) -> RunList:
        out: list[RunSummary] = []
        if self.runs_dir.is_dir():
            for d in sorted(self.runs_dir.iterdir(), reverse=True):
                if not d.is_dir() or not RUN_ID_RE.match(d.name):
                    continue
                rj = d / "run.json"
                if rj.is_file():
                    info = json.loads(rj.read_text(encoding="utf-8"))
                    out.append(RunSummary(run_id=d.name, status=info.get("status", "?"), goal=info.get("goal", ""),
                                          created=info.get("created", "")))  # fmt: skip
                else:
                    out.append(RunSummary(run_id=d.name, status="starting", goal=""))
                if len(out) >= limit:
                    break
        return RunList(runs=out)

    def doctor(self) -> DoctorReport:
        from acs.doctor import ready

        checks = run_checks(self.project)
        return DoctorReport(ready=ready(checks), checks=checks)


def build_control_server(controller: Controller):
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer(
        name="acs",
        title="ACS - Artifact Command System",
        instructions=(
            "Start and monitor autonomous ACS runs. A run works only in isolated git worktrees and ends with a "
            "reviewable branch acs/<run_id>/result (status DONE) or an escalation bundle (status ESCALATED). "
            "Blast-radius opt-ins are set by a human in .acs/policy.json, never through these tools."
        ),
        version="0.1.0",
    )
    ro = ToolAnnotations(read_only_hint=True, open_world_hint=False)
    launch = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)

    @server.tool(name="acs_start_run", annotations=launch,
                 description="Start an autonomous ACS run on a goal in the background; returns the run id.")
    def acs_start_run(goal: str) -> RunHandle:
        return controller.start_run(goal)

    @server.tool(name="acs_run_status", annotations=ro,
                 description="Status of a run: per-node progress, escalations, result branch and log tail.")
    def acs_run_status(run_id: str) -> RunStatus:
        return controller.status(run_id)

    @server.tool(name="acs_list_runs", annotations=ro, description="List recent ACS runs in this project.")
    def acs_list_runs() -> RunList:
        return controller.list_runs()

    @server.tool(name="acs_resume_run", annotations=launch,
                 description="Resume an interrupted run from its last checkpoint.")
    def acs_resume_run(run_id: str) -> RunHandle:
        return controller.resume_run(run_id)

    @server.tool(name="acs_doctor", annotations=ro, description="Check whether this machine is ready to run ACS.")
    def acs_doctor() -> DoctorReport:
        return controller.doctor()

    return server
