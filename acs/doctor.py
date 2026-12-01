"""``acs doctor`` - environment readiness checks for the ACS engine."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel

from acs.config import AcsConfig


class Check(BaseModel):
    name: str
    ok: bool
    detail: str
    required: bool = True


def _cmd(args: list[str]) -> str | None:
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (out.stdout or out.stderr).strip() if out.returncode == 0 else None


def run_checks(project: Path, config: AcsConfig | None = None) -> list[Check]:
    project = Path(project).resolve()
    try:
        cfg = config or AcsConfig.for_repo(project)
    except ValueError as exc:
        return [Check(name="config", ok=False, detail=str(exc))]
    checks: list[Check] = []
    py_ok = sys.version_info >= (3, 11)
    checks.append(Check(name="python", ok=py_ok, detail=f"{sys.version.split()[0]} (need >= 3.11)"))
    git_v = _cmd(["git", "--version"])
    checks.append(Check(name="git", ok=bool(git_v), detail=git_v or "git not found on PATH"))
    head = _cmd(["git", "-C", str(project), "rev-parse", "--verify", "HEAD"])
    checks.append(Check(name="project repo", ok=bool(head),
                        detail=f"{project} @ {head[:10]}" if head else f"{project} is not a git repo with a commit"))  # fmt: skip

    if cfg.sandbox == "swerex":
        from acs.runtime.sandbox.swerex import docker_available, image_exists

        dock = docker_available()
        checks.append(Check(name="docker", ok=dock, detail="daemon reachable" if dock else "Docker daemon not reachable"))
        img = dock and image_exists(cfg.sandbox_image)
        checks.append(Check(name="sandbox image", ok=bool(img),
                            detail=cfg.sandbox_image if img else f"{cfg.sandbox_image} missing - run `acs sandbox build-image`"))  # fmt: skip
        try:
            import swerex  # noqa: F401

            checks.append(Check(name="swe-rex", ok=True, detail="installed"))
        except ImportError:
            checks.append(Check(name="swe-rex", ok=False, detail="pip install 'acs-artifact[swerex]'"))
    elif cfg.sandbox == "e2b":
        has = bool(os.environ.get("E2B_API_KEY"))
        checks.append(Check(name="e2b key", ok=has, detail="E2B_API_KEY set" if has else "E2B_API_KEY not set"))
    else:
        checks.append(Check(name="sandbox", ok=cfg.allow_unsafe_local_sandbox,
                            detail="local test double (UNISOLATED) - test use only"))  # fmt: skip

    if cfg.rubric_runner == "promptfoo":
        node_v = _cmd(["node", "--version"])
        major = int(node_v.lstrip("v").split(".")[0]) if node_v and node_v.lstrip("v").split(".")[0].isdigit() else 0
        ok = major >= 22 and shutil.which("npx") is not None
        checks.append(Check(name="node/promptfoo", ok=ok,
                            detail=f"node {node_v or 'missing'} (need >= 22 + npx for promptfoo {cfg.promptfoo_version})"))  # fmt: skip

    models = {cfg.planner_model, cfg.builder_model, cfg.critic_model}
    if any(m.startswith("anthropic:") for m in models):
        has = bool(os.environ.get("ANTHROPIC_API_KEY"))
        checks.append(Check(name="anthropic key", ok=has,
                            detail="ANTHROPIC_API_KEY set" if has else "ANTHROPIC_API_KEY not set (needed for live runs)"))  # fmt: skip
    lf = bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))
    checks.append(Check(name="langfuse", ok=lf or not cfg.require_langfuse, required=cfg.require_langfuse,
                        detail="keys set" if lf else "keys not set - tracing to trace.jsonl only"))  # fmt: skip
    installed = (project / ".acs" / "install.json").is_file()
    checks.append(Check(name="project install", ok=installed, required=False,
                        detail="installed" if installed else "not installed - run `acs install`"))  # fmt: skip
    return checks


def render(checks: list[Check]) -> str:
    lines = []
    for c in checks:
        mark = "ok  " if c.ok else ("FAIL" if c.required else "warn")
        lines.append(f"[{mark}] {c.name:<16} {c.detail}")
    return "\n".join(lines)


def ready(checks: list[Check]) -> bool:
    return all(c.ok for c in checks if c.required)
