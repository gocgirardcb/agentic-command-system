"""``acs install`` / ``acs uninstall`` - wire the ACS engine into a project for Claude Code.

What ``install`` writes (all idempotent, tracked in ``.acs/install.json`` so ``uninstall`` removes only what it
added and leaves user edits alone):

* ``.mcp.json``                 - merges an ``acs`` stdio server (``acs mcp serve --project``), other servers kept
* ``.claude/settings.json``     - merges ``enabledMcpjsonServers: ["acs"]`` and deny rules that stop the agent
                                  from editing the human-owned opt-in policy (R-6.3)
* ``.claude/commands/acs-*.md`` - ``/acs-run``, ``/acs-status``, ``/acs-resume``, ``/acs-doctor``
* ``CLAUDE.md``                 - a managed ``<!-- acs:begin -->`` block (existing content preserved)
* ``.acs/policy.json``          - blast-radius opt-in, all ``false`` (only created if missing)
* ``.acs/config.json``          - project settings, defaults (only created if missing)
* sandbox image                 - ``acs sandbox build-image`` when Docker is available (``--skip-image`` to skip)
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from acs import PROTOCOL_VERSION, __version__

BEGIN = "<!-- acs:begin (managed by `acs install`; edit outside this block) -->"
END = "<!-- acs:end -->"
SERVER_NAME = "acs"
POLICY_DENY = [
    "Edit(.acs/policy.json)",
    "Write(.acs/policy.json)",
    "Edit(.acs/runs/**)",
    "Write(.acs/runs/**)",
]

CLAUDE_BLOCK = f"""{BEGIN}
## ACS - Artifact Command System (engine {__version__}, protocol v{PROTOCOL_VERSION})

This project has the autonomous ACS engine installed. ACS runs a five-stage reasoning loop (decompose, branch & score,
act & verify in a sandbox, reflect & backtrack, adversarial critique) with no approval gates, in isolated git
worktrees.

- Start a run with `/acs-run <goal>` (MCP tool `acs_start_run`); check progress with `/acs-status`.
- A finished run leaves one reviewable branch `acs/<run_id>/result`; it never touches the current branch and never
  pushes. Review with `git diff <your-branch>...acs/<run_id>/result` before merging.
- An `ESCALATED` run leaves a diagnostic bundle in `.acs/runs/<run_id>/bundle/` (tried hypotheses, falsified
  assumptions, best partial diff).
- `.acs/policy.json` (destructive/external opt-in) is owned by the human operator. Never edit it or `.acs/runs/`.
{END}
"""

COMMANDS: dict[str, str] = {
    "acs-run.md": """---
description: Start an autonomous ACS run on a goal
argument-hint: <goal>
allowed-tools: mcp__acs__acs_start_run, mcp__acs__acs_run_status
---
Start an autonomous ACS (Artifact Command System) run for this goal:

$ARGUMENTS

Call the `acs_start_run` MCP tool with the goal text exactly as given. Report the returned run id and console log
path, then call `acs_run_status` once and summarise the state. Do not edit files yourself while the run is active;
ACS works in its own git worktrees and will produce the branch `acs/<run_id>/result`.
""",
    "acs-status.md": """---
description: Show the status of ACS runs
argument-hint: [run_id]
allowed-tools: mcp__acs__acs_run_status, mcp__acs__acs_list_runs
---
If a run id is given ($ARGUMENTS), call `acs_run_status` for it; otherwise call `acs_list_runs` and then
`acs_run_status` for the most recent run. Summarise per-node progress. For `DONE`, show the review command from
`review_hint`; for `ESCALATED`, summarise the bundle (breaker, falsified assumptions); for `interrupted`, suggest
`/acs-resume <run_id>`.
""",
    "acs-resume.md": """---
description: Resume an interrupted ACS run from its last checkpoint
argument-hint: <run_id>
allowed-tools: mcp__acs__acs_resume_run, mcp__acs__acs_run_status
---
Call `acs_resume_run` with run id $ARGUMENTS, then `acs_run_status`, and report the result.
""",
    "acs-doctor.md": """---
description: Check whether this machine is ready to run ACS
allowed-tools: mcp__acs__acs_doctor
---
Call `acs_doctor` and present the checks as a short table. For each failed required check, give the fix it names.
""",
}

DEFAULT_CONFIG = {
    "_comment": "ACS project settings; ACS_* environment variables override these. See ACS README.",
    "sandbox": "swerex",
    "rubric_runner": "promptfoo",
    "planner_model": "anthropic:claude-opus-5-5",
    "builder_model": "anthropic:claude-sonnet-5-5",
    "critic_model": "anthropic:claude-opus-5-5",
    "k_ambiguous": 3,
    "max_depth": 3,
    "max_branches_per_node": 9,
}
DEFAULT_POLICY = {"allow_destructive": False, "allow_external": False}


@dataclass
class InstallReport:
    project: Path
    written: list[str] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8") or "{}")
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _dump(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def server_entry() -> dict:
    return {
        "type": "stdio",
        "command": sys.executable,
        "args": ["-m", "acs.cli", "mcp", "serve", "--project", "${CLAUDE_PROJECT_DIR:-.}"],
    }


def _project_root(project: Path) -> Path:
    from acs.runtime.worktree import run_git

    return Path(run_git(Path(project), ["rev-parse", "--show-toplevel"]).strip())


def install(project: Path, build_image: bool = True, force: bool = False) -> InstallReport:
    root = _project_root(project)
    rep = InstallReport(project=root)
    manifest_path = root / ".acs" / "install.json"
    manifest = _load_json(manifest_path)
    files: dict[str, str] = manifest.get("files", {})

    # .mcp.json - merge our server, keep others
    mcp_path = root / ".mcp.json"
    mcp = _load_json(mcp_path)
    servers = mcp.setdefault("mcpServers", {})
    if SERVER_NAME in servers and servers[SERVER_NAME] != server_entry() and not manifest and not force:
        rep.skipped.append(".mcp.json (an unrelated 'acs' server exists; use --force)")
    else:
        servers[SERVER_NAME] = server_entry()
        _dump(mcp_path, mcp)
        rep.merged.append(".mcp.json")

    # .claude/settings.json - enable server + protect policy
    settings_path = root / ".claude" / "settings.json"
    settings = _load_json(settings_path)
    enabled = settings.setdefault("enabledMcpjsonServers", [])
    if SERVER_NAME not in enabled:
        enabled.append(SERVER_NAME)
    deny = settings.setdefault("permissions", {}).setdefault("deny", [])
    for rule in POLICY_DENY:
        if rule not in deny:
            deny.append(rule)
    _dump(settings_path, settings)
    rep.merged.append(".claude/settings.json")

    # slash commands
    for name, body in COMMANDS.items():
        rel = f".claude/commands/{name}"
        path = root / rel
        if path.exists() and not force and files.get(rel) != _sha(path.read_text(encoding="utf-8")):
            rep.skipped.append(f"{rel} (modified or not ACS-managed; use --force)")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        files[rel] = _sha(body)
        rep.written.append(rel)

    # CLAUDE.md managed block
    claude_md = root / "CLAUDE.md"
    text = claude_md.read_text(encoding="utf-8") if claude_md.exists() else ""
    if BEGIN in text and END in text:
        pre, rest = text.split(BEGIN, 1)
        post = rest.split(END, 1)[1]
        text = pre + CLAUDE_BLOCK.rstrip("\n") + post
    else:
        text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + CLAUDE_BLOCK
    claude_md.write_text(text, encoding="utf-8")
    rep.merged.append("CLAUDE.md")

    # .acs/ policy + config (never overwrite human choices)
    for rel, default in ((".acs/policy.json", DEFAULT_POLICY), (".acs/config.json", DEFAULT_CONFIG)):
        path = root / rel
        if path.exists():
            rep.skipped.append(f"{rel} (exists, kept)")
        else:
            _dump(path, default)
            rep.written.append(rel)

    from acs.runtime.worktree import WorktreeManager

    WorktreeManager(root, "install").ensure_excluded()

    manifest = {"engine": __version__, "protocol": PROTOCOL_VERSION, "files": files, "python": sys.executable}
    _dump(manifest_path, manifest)

    if build_image:
        from acs.config import AcsConfig
        from acs.runtime.sandbox.swerex import build_image as _build
        from acs.runtime.sandbox.swerex import docker_available, image_exists

        cfg = AcsConfig.for_repo(root)
        if cfg.sandbox != "swerex":
            rep.notes.append(f"sandbox={cfg.sandbox}: no image needed")
        elif not docker_available():
            rep.notes.append("Docker not reachable: sandbox image not built (run `acs sandbox build-image` later)")
        elif image_exists(cfg.sandbox_image):
            rep.notes.append(f"sandbox image {cfg.sandbox_image} already present")
        else:
            _build(cfg.sandbox_image, cfg.sandbox_base_image, cfg.sandbox_packages)
            rep.notes.append(f"built sandbox image {cfg.sandbox_image}")
    return rep


def uninstall(project: Path) -> InstallReport:
    root = _project_root(project)
    rep = InstallReport(project=root)
    manifest_path = root / ".acs" / "install.json"
    manifest = _load_json(manifest_path)
    for rel, sha in manifest.get("files", {}).items():
        path = root / rel
        if path.is_file() and _sha(path.read_text(encoding="utf-8")) == sha:
            path.unlink()
            rep.written.append(f"removed {rel}")
        elif path.exists():
            rep.skipped.append(f"{rel} (modified, kept)")
    mcp_path = root / ".mcp.json"
    mcp = _load_json(mcp_path)
    if mcp.get("mcpServers", {}).pop(SERVER_NAME, None) is not None:
        if mcp["mcpServers"] or len(mcp) > 1:
            _dump(mcp_path, mcp)
        else:
            mcp_path.unlink()
        rep.merged.append(".mcp.json")
    settings_path = root / ".claude" / "settings.json"
    if settings_path.is_file():
        s = _load_json(settings_path)
        if SERVER_NAME in s.get("enabledMcpjsonServers", []):
            s["enabledMcpjsonServers"].remove(SERVER_NAME)
            if not s["enabledMcpjsonServers"]:
                del s["enabledMcpjsonServers"]
        deny = s.get("permissions", {}).get("deny", [])
        s.get("permissions", {})["deny"] = [r for r in deny if r not in POLICY_DENY] if deny else deny
        if "permissions" in s and not s["permissions"].get("deny"):
            s["permissions"].pop("deny", None)
            if not s["permissions"]:
                del s["permissions"]
        if s:
            _dump(settings_path, s)
        else:
            settings_path.unlink()
        rep.merged.append(".claude/settings.json")
    claude_md = root / "CLAUDE.md"
    if claude_md.is_file():
        text = claude_md.read_text(encoding="utf-8")
        if BEGIN in text and END in text:
            pre, rest = text.split(BEGIN, 1)
            post = rest.split(END, 1)[1]
            new = (pre.rstrip("\n") + "\n" + post.lstrip("\n")).strip("\n")
            if new.strip():
                claude_md.write_text(new + "\n", encoding="utf-8")
            else:
                claude_md.unlink()
            rep.merged.append("CLAUDE.md")
    if manifest_path.exists():
        manifest_path.unlink()
    rep.notes.append(".acs/policy.json, .acs/config.json and .acs/runs/ were kept")
    return rep
