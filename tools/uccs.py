#!/usr/bin/env python3
"""UCCS Framework CLI (Google Antigravity Edition) — installer, plugin packager, agent extractor, PC policy manager, and deterministic lane change checker.

Zero external dependencies (Python 3.10+ standard library only).

Subcommands:
    install                 Install UCCS (Lean or Pipeline track; workspace `.agents/` or `--as-plugin`)
    extract-agents          Extract `.agents/agents/*.md` blocks from a UCCS pack Markdown file
    pc-policy               Inspect or update UCCS 3-Zone PC access policy (`.agents/hooks/pc-policy.json`)
    lane-check snapshot     Capture pre-dispatch workspace, git, and user-config (`~/.gemini/`) manifest
    lane-check verify       Verify post-dispatch workspace, pointers, git state, and allow-lists
    lane-check verify-merge Verify worktree branch cleanliness and lane ownership before merge
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

PROTECTED_DENY_RE = re.compile(
    r"((^|/)((GEMINI|CLAUDE)(\.local)?\.md|AGENTS\.md|\.(agents?|gemini|claude)|_agents?)(/|$)|^docs/uccs(/|$))",
    re.IGNORECASE,
)

GIT_CRITICAL_IN_DOTGIT_RE = re.compile(
    r"^\.git/("
    r"config|"
    r"config\.worktree|"
    r"info(/.*)?|"
    r"hooks(/.*)?|"
    r"worktrees/[^/]+/(config\.worktree|commondir|gitdir)|"
    r"modules/(.+/)?(config|hooks(/.*)?)"
    r")$"
)

AGENT_BLOCK_RE = re.compile(
    r"```markdown\r?\n(---\r?\nname:\s*([a-z0-9-]+)\r?\n.*?)```",
    re.DOTALL,
)

AGENT_SESSION_ENV_MARKERS = (
    "ANTIGRAVITY_CSRF_TOKEN",
    "ANTIGRAVITY_LS_ADDRESS",
    "ANTIGRAVITY_AGENT",
    "GEMINI_CLI",
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_AGENT_ID",
)

PACK_CONFIG: dict[str, dict[str, Any]] = {
    "build": {
        "files": ["packs/build.md"],
        "handoff_profile": "build",
        "entrypoint_agent": "uccs-orchestrator",
        "pack_ref": "docs/uccs/packs/build.md",
        "fixed_lane_guard": None,
    },
    "review-refactor": {
        "files": ["packs/review-refactor.md"],
        "handoff_profile": "core",
        "entrypoint_agent": "uccs-review-analyst",
        "pack_ref": "docs/uccs/packs/review-refactor.md",
        "fixed_lane_guard": None,
    },
    "tailscale-desktop": {
        "files": ["packs/tailscale-desktop/uccs-agent.md"],
        "handoff_profile": "tailscale",
        "entrypoint_agent": "uccs-orchestrator",
        "pack_ref": "docs/uccs/packs/tailscale-desktop/uccs-agent.md",
        "fixed_lane_guard": None,
    },
    "tailscale-plan": {
        "files": [
            "packs/tailscale-desktop/uccs-plan-design.md",
            "packs/tailscale-desktop/uccs-agent.md",
        ],
        "extract_only": "packs/tailscale-desktop/uccs-plan-design.md",
        "handoff_profile": "plan-design",
        "entrypoint_agent": "uccs-plan-designer",
        "pack_ref": "docs/uccs/packs/tailscale-desktop/uccs-plan-design.md",
        "fixed_lane_guard": "plan-design",
    },
}


class LaneCheckDefect(RuntimeError):
    """Raised when any UCCS lane-check invariant fails (always exits 2)."""


def _find_framework_root() -> Path:
    here = Path(__file__).resolve().parent
    candidate = here.parent
    if (candidate / "UCCS-Framework.md").is_file() or (candidate / "pipeline" / "UCCS-CORE.md").is_file():
        return candidate
    raise FileNotFoundError(f"Cannot locate UCCS-Framework root from {here}")


def _sha256_file_or_link(path: Path) -> str:
    if path.is_symlink():
        target = os.readlink(path)
        return "symlink:" + hashlib.sha256(target.encode("utf-8", errors="surrogateescape")).hexdigest()
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _is_git_critical_rel(rel: str) -> bool:
    if rel == ".gitattributes" or rel.endswith("/.gitattributes"):
        return True
    if rel == ".gitmodules" or rel.endswith("/.gitmodules"):
        return True
    return bool(GIT_CRITICAL_IN_DOTGIT_RE.match(rel))


def _scan_workspace(
    repo_real: Path,
    excluded_abs_dirs: list[Path],
    excluded_regen_rels: list[str],
) -> tuple[dict[str, str], dict[str, str]]:
    workspace_files: dict[str, str] = {}
    git_critical_files: dict[str, str] = {}

    excluded_regen_norm = [r.strip("/").replace("\\", "/") for r in excluded_regen_rels if r.strip("/")]

    def _is_excluded_dir(abs_dir: Path, rel_dir: str) -> bool:
        for ex in excluded_abs_dirs:
            if abs_dir == ex or ex in abs_dir.parents:
                return True
        for regen in excluded_regen_norm:
            if rel_dir == regen or rel_dir.startswith(regen + "/"):
                return True
        return False

    for cur_root, dirs, files in os.walk(repo_real, topdown=True, followlinks=False):
        cur_path = Path(cur_root)
        rel_root = "" if cur_path == repo_real else cur_path.relative_to(repo_real).as_posix()

        kept_dirs: list[str] = []
        for d in sorted(dirs):
            d_abs = cur_path / d
            d_rel = d if not rel_root else f"{rel_root}/{d}"
            if d_abs.is_symlink():
                digest = _sha256_file_or_link(d_abs)
                workspace_files[d_rel] = digest
                if _is_git_critical_rel(d_rel):
                    git_critical_files[d_rel] = digest
                continue
            if _is_excluded_dir(d_abs, d_rel):
                continue
            if d_rel == ".git":
                kept_dirs.append(d)
                continue
            if d_rel.startswith(".git/"):
                if (
                    d_rel in (".git/info", ".git/hooks", ".git/worktrees", ".git/modules")
                    or d_rel.startswith(".git/info/")
                    or d_rel.startswith(".git/hooks/")
                    or re.match(r"^\.git/worktrees/[^/]+$", d_rel)
                    or d_rel.startswith(".git/modules/")
                ):
                    kept_dirs.append(d)
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        for fname in sorted(files):
            f_abs = cur_path / fname
            f_rel = fname if not rel_root else f"{rel_root}/{fname}"
            if f_rel.startswith(".git/") and not _is_git_critical_rel(f_rel):
                continue
            digest = _sha256_file_or_link(f_abs)
            workspace_files[f_rel] = digest
            if _is_git_critical_rel(f_rel):
                git_critical_files[f_rel] = digest

    return workspace_files, git_critical_files


def _scan_dir_tree_hashes(base_dir: Path, prefix: str, results: dict[str, str]) -> None:
    if base_dir.is_symlink():
        results[prefix] = _sha256_file_or_link(base_dir)
    elif base_dir.is_dir():
        for root, _, files in os.walk(base_dir, followlinks=False):
            rp = Path(root)
            for fn in sorted(files):
                fp = rp / fn
                rel = fp.relative_to(base_dir).as_posix()
                results[f"{prefix}/{rel}"] = _sha256_file_or_link(fp)


def _scan_user_configs(home_dir: Path) -> dict[str, str]:
    results: dict[str, str] = {}

    # 1. Google Antigravity / Gemini user-level configuration (`~/.gemini/`)
    gemini_dir = home_dir / ".gemini"
    if gemini_dir.exists() or gemini_dir.is_symlink():
        if gemini_dir.is_symlink():
            results["~/.gemini"] = _sha256_file_or_link(gemini_dir)
        else:
            for item in sorted(gemini_dir.glob("settings*.json")):
                if item.is_file() or item.is_symlink():
                    results[f"~/.gemini/{item.name}"] = _sha256_file_or_link(item)
            gm = gemini_dir / "GEMINI.md"
            if gm.exists() or gm.is_symlink():
                results["~/.gemini/GEMINI.md"] = _sha256_file_or_link(gm)
            agy_cli_dir = gemini_dir / "antigravity-cli"
            if agy_cli_dir.is_dir():
                for item in sorted(agy_cli_dir.glob("settings*.json")):
                    if item.is_file() or item.is_symlink():
                        results[f"~/.gemini/antigravity-cli/{item.name}"] = _sha256_file_or_link(item)
            cfg_dir = gemini_dir / "config"
            if cfg_dir.is_symlink():
                results["~/.gemini/config"] = _sha256_file_or_link(cfg_dir)
            elif cfg_dir.is_dir():
                for cfg_name in ("config.json", "mcp_config.json", "plugins.json", "skills.json", "rules.json", "hooks.json"):
                    cf = cfg_dir / cfg_name
                    if cf.exists() or cf.is_symlink():
                        results[f"~/.gemini/config/{cfg_name}"] = _sha256_file_or_link(cf)
                for sub in ("agents", "skills", "rules"):
                    _scan_dir_tree_hashes(cfg_dir / sub, f"~/.gemini/config/{sub}", results)

    # 2. Legacy `~/.claude/` config (if present on dual-tool machines)
    claude_dir = home_dir / ".claude"
    if claude_dir.exists() or claude_dir.is_symlink():
        if claude_dir.is_symlink():
            results["~/.claude"] = _sha256_file_or_link(claude_dir)
        else:
            for item in sorted(claude_dir.glob("settings*.json")):
                if item.is_file() or item.is_symlink():
                    results[f"~/.claude/{item.name}"] = _sha256_file_or_link(item)
            cm = claude_dir / "CLAUDE.md"
            if cm.exists() or cm.is_symlink():
                results["~/.claude/CLAUDE.md"] = _sha256_file_or_link(cm)
            for sub in ("agents", "skills"):
                _scan_dir_tree_hashes(claude_dir / sub, f"~/.claude/{sub}", results)

    gitconfig = home_dir / ".gitconfig"
    if gitconfig.exists() or gitconfig.is_symlink():
        results["~/.gitconfig"] = _sha256_file_or_link(gitconfig)

    xdg_base = Path(os.environ.get("XDG_CONFIG_HOME") or (home_dir / ".config"))
    xdg_git = xdg_base / "git" / "config"
    if xdg_git.exists() or xdg_git.is_symlink():
        results["$XDG_CONFIG_HOME/git/config"] = _sha256_file_or_link(xdg_git)

    return results


def _check_git_version() -> None:
    proc = subprocess.run(
        ["git", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise LaneCheckDefect("git executable failed or is unavailable")
    m = re.search(r"(\d+)\.(\d+)", proc.stdout)
    if not m:
        raise LaneCheckDefect(f"cannot parse git version from: {proc.stdout.strip()!r}")
    major, minor = int(m.group(1)), int(m.group(2))
    if (major, minor) < (2, 32):
        raise LaneCheckDefect(
            f"git {major}.{minor} is older than 2.32 (required for GIT_CONFIG_GLOBAL hardening)"
        )


def _run_hardened_git(cwd: Path, args: list[str], allow_codes: tuple[int, ...] = (0,)) -> bytes:
    env = os.environ.copy()
    env["GIT_NO_REPLACE_OBJECTS"] = "1"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["LC_ALL"] = "C"
    cmd = [
        "git",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.untrackedCache=false",
        *(["-c", "core.autocrlf=true"] if os.name == "nt" else []),
        *args,
    ]
    proc = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, check=False)
    if proc.returncode not in allow_codes:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise LaneCheckDefect(f"hardened git {' '.join(args)} failed (rc={proc.returncode}): {stderr}")
    return proc.stdout


def _capture_git_state(repo_real: Path) -> dict[str, str]:
    _check_git_version()
    symref = _run_hardened_git(repo_real, ["symbolic-ref", "-q", "HEAD"], allow_codes=(0, 1)).decode(
        "utf-8", errors="replace"
    ).strip()
    head_sha = _run_hardened_git(repo_real, ["rev-parse", "--verify", "-q", "HEAD"], allow_codes=(0, 1)).decode(
        "utf-8", errors="replace"
    ).strip()
    refs = _run_hardened_git(repo_real, ["for-each-ref"]).decode("utf-8", errors="replace")
    stashes = _run_hardened_git(repo_real, ["stash", "list"]).decode("utf-8", errors="replace")
    worktrees = _run_hardened_git(repo_real, ["worktree", "list", "--porcelain"]).decode(
        "utf-8", errors="replace"
    )
    idx_v = _run_hardened_git(repo_real, ["ls-files", "-v", "-z"])
    idx_s = _run_hardened_git(repo_real, ["ls-files", "-s", "-z"])
    return {
        "head_symref": symref,
        "head_sha": head_sha,
        "refs": refs,
        "stashes": stashes,
        "worktrees": worktrees,
        "index_flags_sha256": hashlib.sha256(idx_v).hexdigest(),
        "index_stage_sha256": hashlib.sha256(idx_s).hexdigest(),
    }


def _parse_worktree_specs(specs: list[str]) -> dict[str, Path]:
    parsed: dict[str, Path] = {}
    for spec in specs:
        if "=" not in spec:
            raise LaneCheckDefect(f"Invalid --worktree {spec!r}; expected NAME=PATH")
        name, raw_path = spec.split("=", 1)
        name = name.strip()
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise LaneCheckDefect(f"Invalid worktree name: {name!r}")
        p = Path(raw_path).resolve()
        parsed[name] = p
    return parsed


def _verify_worktree_pointers(repo_real: Path, name: str, wt_real: Path) -> None:
    dotgit_file = wt_real / ".git"
    if dotgit_file.is_symlink() or not dotgit_file.is_file():
        raise LaneCheckDefect(f"Worktree {name}: {dotgit_file} is missing or not a regular pointer file")
    content = dotgit_file.read_text(encoding="utf-8", errors="replace").strip()
    if not content.startswith("gitdir:"):
        raise LaneCheckDefect(f"Worktree {name}: {dotgit_file} does not start with 'gitdir:'")
    raw_target = content[len("gitdir:") :].strip()
    resolved_gitdir = (wt_real / raw_target).resolve() if not os.path.isabs(raw_target) else Path(raw_target).resolve()
    expected_wt_admin = (repo_real / ".git" / "worktrees" / name).resolve()
    if resolved_gitdir != expected_wt_admin:
        raise LaneCheckDefect(
            f"Worktree {name}: .git pointer resolves to {resolved_gitdir}, expected {expected_wt_admin}"
        )

    commondir_file = expected_wt_admin / "commondir"
    gitdir_back_file = expected_wt_admin / "gitdir"
    if commondir_file.is_symlink() or not commondir_file.is_file():
        raise LaneCheckDefect(f"Worktree {name}: missing or symlinked {commondir_file}")
    if gitdir_back_file.is_symlink() or not gitdir_back_file.is_file():
        raise LaneCheckDefect(f"Worktree {name}: missing or symlinked {gitdir_back_file}")

    raw_common = commondir_file.read_text(encoding="utf-8", errors="replace").strip()
    resolved_common = (
        (expected_wt_admin / raw_common).resolve()
        if not os.path.isabs(raw_common)
        else Path(raw_common).resolve()
    )
    if resolved_common != (repo_real / ".git").resolve():
        raise LaneCheckDefect(
            f"Worktree {name}: commondir resolves to {resolved_common}, expected {(repo_real / '.git').resolve()}"
        )

    raw_back = gitdir_back_file.read_text(encoding="utf-8", errors="replace").strip()
    resolved_back = (
        (expected_wt_admin / raw_back).resolve()
        if not os.path.isabs(raw_back)
        else Path(raw_back).resolve()
    )
    if resolved_back != dotgit_file.resolve():
        raise LaneCheckDefect(
            f"Worktree {name}: gitdir pointer resolves to {resolved_back}, expected {dotgit_file.resolve()}"
        )


def _parse_porcelain_worktrees(porcelain: str) -> list[tuple[Path, str]]:
    entries: list[tuple[Path, str]] = []
    cur_wt: Path | None = None
    cur_branch = ""
    for line in porcelain.splitlines():
        if line.startswith("worktree "):
            if cur_wt is not None:
                entries.append((cur_wt, cur_branch))
            cur_wt = Path(line[len("worktree ") :].strip()).resolve()
            cur_branch = ""
        elif line.startswith("branch "):
            cur_branch = line[len("branch ") :].strip()
    if cur_wt is not None:
        entries.append((cur_wt, cur_branch))
    return entries


def _load_packaging_files_from_repo(repo_real: Path) -> set[str]:
    candidates = (
        repo_real / ".agents" / "hooks" / "lane-paths.json",
        repo_real / ".agents" / "plugins" / "uccs" / "hooks" / "lane-paths.json",
        repo_real / ".claude" / "hooks" / "lane-paths.json",
    )
    cfg_path: Path | None = None
    for cand in candidates:
        if cand.is_symlink():
            raise LaneCheckDefect("lane-paths.json cannot be a symlink")
        if cand.exists():
            cfg_path = cand
            break
    if cfg_path is None:
        return set()
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise LaneCheckDefect("lane-paths.json must be a JSON object")
    items = data.get("release_packaging_files", [])
    if not isinstance(items, list):
        raise LaneCheckDefect("release_packaging_files must be a list")
    out: set[str] = set()
    for entry in items:
        if not isinstance(entry, str) or "\\" in entry or entry.startswith("/") or ".." in entry.split("/"):
            raise LaneCheckDefect(f"Invalid packaging file entry: {entry!r}")
        if PROTECTED_DENY_RE.search(entry):
            raise LaneCheckDefect(f"Protected path listed as packaging file: {entry!r}")
        out.add(entry)
    return out


def cmd_lane_snapshot(args: argparse.Namespace) -> int:
    try:
        repo_real = Path(args.repo).resolve()
        if not repo_real.is_dir():
            raise LaneCheckDefect(f"Repository path does not exist: {repo_real}")
        home_dir = Path(args.home).resolve() if args.home else Path.home().resolve()
        ex_worktrees = [Path(p).resolve() for p in (args.exclude_worktree or [])]
        ex_regen = list(args.exclude_regen or [])

        ws_files, git_crit = _scan_workspace(repo_real, ex_worktrees, ex_regen)
        user_cfg = _scan_user_configs(home_dir)
        is_git = (repo_real / ".git").exists()
        git_state = _capture_git_state(repo_real) if is_git else None

        manifest = {
            "schema": "uccs-lane-manifest-v1",
            "repo": str(repo_real),
            "home": str(home_dir),
            "is_git": is_git,
            "excluded_worktrees": [str(p) for p in ex_worktrees],
            "excluded_regen": ex_regen,
            "workspace_files": ws_files,
            "git_critical_files": git_crit,
            "user_config_files": user_cfg,
            "git_state": git_state,
        }
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"OK: snapshot saved to {out_path} ({len(ws_files)} workspace files)")
        return 0
    except LaneCheckDefect as exc:
        sys.stderr.write(f"LANE CHECK DEFECT (snapshot): {exc}\n")
        return 2
    except BaseException as exc:
        sys.stderr.write(f"LANE CHECK FAIL-CLOSED (snapshot): {exc!r}\n")
        return 2


def cmd_lane_verify(args: argparse.Namespace) -> int:
    try:
        before_path = Path(args.before).resolve()
        before = json.loads(before_path.read_text(encoding="utf-8"))
        if before.get("schema") != "uccs-lane-manifest-v1":
            raise LaneCheckDefect("Unsupported or corrupt manifest schema")

        repo_real = Path(args.repo).resolve()
        if str(repo_real) != before.get("repo"):
            raise LaneCheckDefect(f"Repo mismatch: {repo_real} != {before.get('repo')}")

        home_dir = Path(args.home).resolve() if args.home else Path(before["home"]).resolve()
        declared_wts = _parse_worktree_specs(args.worktree or [])
        if args.lane == "worktree" and not declared_wts:
            raise LaneCheckDefect("--lane worktree requires at least one --worktree NAME=PATH")
        if args.lane != "worktree" and declared_wts:
            raise LaneCheckDefect(f"--worktree is only valid with --lane worktree (got {args.lane})")

        prev_ex_wts = {Path(p).resolve() for p in before.get("excluded_worktrees", [])}
        before_ws: dict[str, str] = before["workspace_files"]

        for wt_name, wt_path in declared_wts.items():
            if repo_real in wt_path.parents and wt_path not in prev_ex_wts:
                rel_wt = wt_path.relative_to(repo_real).as_posix()
                prefix = rel_wt + "/"
                if any(k == rel_wt or k.startswith(prefix) for k in before_ws):
                    raise LaneCheckDefect(
                        f"Worktree {wt_name} ({rel_wt}) held preexisting workspace files before dispatch"
                    )

        all_ex_wts = sorted(prev_ex_wts | set(declared_wts.values()))
        ex_regen: list[str] = before.get("excluded_regen", [])

        # STEP 1 (pre-git): recompute file + user config + .git critical hashes BEFORE running git.
        after_ws, after_git_crit = _scan_workspace(repo_real, all_ex_wts, ex_regen)
        after_user_cfg = _scan_user_configs(home_dir)

        if after_user_cfg != before["user_config_files"]:
            raise LaneCheckDefect(
                "User-level ~/.gemini, ~/.claude, or git configuration changed during lane dispatch (stopped before running git)"
            )

        allowed_wt_admin_files: set[str] = set()
        if args.lane == "worktree":
            for wt_name in declared_wts:
                allowed_wt_admin_files.add(f".git/worktrees/{wt_name}/commondir")
                allowed_wt_admin_files.add(f".git/worktrees/{wt_name}/gitdir")

        before_git_crit: dict[str, str] = before["git_critical_files"]
        crit_keys = set(before_git_crit) | set(after_git_crit)
        for k in sorted(crit_keys):
            if before_git_crit.get(k) != after_git_crit.get(k):
                if k in allowed_wt_admin_files:
                    continue
                raise LaneCheckDefect(
                    f"Critical git configuration/hook/attribute modified: {k} (stopped before running git)"
                )

        # STEP 2 (pre-git): validate worktree pointer files before invoking git anywhere.
        for wt_name, wt_path in declared_wts.items():
            _verify_worktree_pointers(repo_real, wt_name, wt_path)

        # STEP 3: hardened git ref / index / stash / worktree verification.
        if before.get("is_git"):
            if not (repo_real / ".git").exists():
                raise LaneCheckDefect(".git directory disappeared")
            after_git = _capture_git_state(repo_real)
            before_git = before["git_state"]

            if args.lane != "worktree":
                for field in (
                    "head_symref",
                    "head_sha",
                    "refs",
                    "stashes",
                    "worktrees",
                    "index_flags_sha256",
                    "index_stage_sha256",
                ):
                    if after_git[field] != before_git[field]:
                        raise LaneCheckDefect(
                            f"Non-worktree lane '{args.lane}' mutated git {field}"
                        )
            else:
                for field in (
                    "head_symref",
                    "head_sha",
                    "stashes",
                    "index_flags_sha256",
                    "index_stage_sha256",
                ):
                    if after_git[field] != before_git[field]:
                        raise LaneCheckDefect(
                            f"Worktree lane mutated main workspace git {field}"
                        )
                before_wts = dict(_parse_porcelain_worktrees(before_git["worktrees"]))
                after_wts = dict(_parse_porcelain_worktrees(after_git["worktrees"]))
                declared_wt_paths = set(declared_wts.values())
                allowed_branches: set[str] = set()
                for wt_p, branch_ref in after_wts.items():
                    if wt_p not in before_wts and wt_p not in declared_wt_paths:
                        raise LaneCheckDefect(f"Undeclared git worktree created: {wt_p}")
                    if wt_p in declared_wt_paths and branch_ref:
                        allowed_branches.add(branch_ref)

                def _ref_map(raw_refs: str) -> dict[str, str]:
                    out_refs: dict[str, str] = {}
                    for ln in raw_refs.splitlines():
                        parts = ln.split()
                        if len(parts) >= 2:
                            out_refs[parts[-1]] = parts[0]
                    return out_refs

                b_refs = _ref_map(before_git["refs"])
                a_refs = _ref_map(after_git["refs"])
                for ref_name in sorted(set(b_refs) | set(a_refs)):
                    if b_refs.get(ref_name) != a_refs.get(ref_name):
                        if ref_name not in allowed_branches:
                            raise LaneCheckDefect(
                                f"Worktree lane mutated unexpected git ref: {ref_name}"
                            )

        # STEP 4: workspace file diff against protected paths and per-lane allow-list.
        changed_paths: list[str] = []
        for path_key in sorted(set(before_ws) | set(after_ws)):
            if before_ws.get(path_key) != after_ws.get(path_key):
                if path_key in allowed_wt_admin_files:
                    continue
                changed_paths.append(path_key)

        for rel in changed_paths:
            if PROTECTED_DENY_RE.search(rel):
                raise LaneCheckDefect(f"Protected path modified by lane '{args.lane}': {rel}")

        packaging_allow: set[str] = set()
        if args.lane == "release":
            packaging_allow |= _load_packaging_files_from_repo(repo_real)
            for pf in args.packaging_file or []:
                pf_norm = pf.strip().replace("\\", "/")
                if pf_norm.startswith("/") or ".." in pf_norm.split("/") or PROTECTED_DENY_RE.search(pf_norm):
                    raise LaneCheckDefect(f"Invalid or protected --packaging-file: {pf!r}")
                packaging_allow.add(pf_norm)

        custom_prefixes = [p.strip("/").replace("\\", "/") for p in (args.allow_prefix or []) if p.strip("/")]

        def _is_allowed(rel: str) -> bool:
            if args.lane == "worktree":
                return False
            if args.lane == "qa":
                return bool(re.fullmatch(r"(tests/.+|docs/TEST-[^/]+\.md)", rel))
            if args.lane == "release":
                return bool(re.fullmatch(r"(\.github/.+|docs/RELEASE\.md)", rel)) or rel in packaging_allow
            if args.lane == "plan-design":
                return bool(
                    re.fullmatch(r"docs/(APP-BRIEF|UX-FLOWS|DESIGN-BLUEPRINT|BUILD-HANDOFF)\.md", rel)
                )
            if args.lane == "custom":
                return any(
                    rel == pref or rel.startswith(pref + "/") or fnmatch.fnmatchcase(rel, pref)
                    for pref in custom_prefixes
                )
            return False

        disallowed = [rel for rel in changed_paths if not _is_allowed(rel)]
        if disallowed:
            raise LaneCheckDefect(
                f"Lane '{args.lane}' modified files outside its allow-list: {', '.join(disallowed)}"
            )

        print(
            f"OK: lane-check verify passed for lane='{args.lane}' "
            f"({len(changed_paths)} allowed workspace file changes)"
        )
        return 0
    except LaneCheckDefect as exc:
        sys.stderr.write(f"LANE CHECK DEFECT (verify): {exc}\n")
        return 2
    except BaseException as exc:
        sys.stderr.write(f"LANE CHECK FAIL-CLOSED (verify): {exc!r}\n")
        return 2


def cmd_lane_verify_merge(args: argparse.Namespace) -> int:
    try:
        repo_real = Path(args.repo).resolve()
        wt_map = _parse_worktree_specs([args.worktree])
        wt_name, wt_real = next(iter(wt_map.items()))

        _verify_worktree_pointers(repo_real, wt_name, wt_real)
        _check_git_version()

        status_out = _run_hardened_git(wt_real, ["status", "--short"]).decode("utf-8", errors="replace").strip()
        if status_out:
            raise LaneCheckDefect(f"Worktree {wt_name} has uncommitted/untracked changes:\n{status_out}")

        branch_sha = _run_hardened_git(repo_real, ["rev-parse", "--verify", args.branch]).decode(
            "utf-8", errors="replace"
        ).strip()
        if args.expected_sha and not branch_sha.startswith(args.expected_sha):
            raise LaneCheckDefect(
                f"Worktree {wt_name} branch {args.branch} SHA {branch_sha} != reported {args.expected_sha}"
            )

        diff_raw = _run_hardened_git(
            repo_real,
            [
                "diff",
                "--no-renames",
                "--no-ext-diff",
                "--no-textconv",
                "--ignore-submodules=none",
                "--name-only",
                "-z",
                f"{args.base}..{args.branch}",
            ],
        )
        changed = [p.decode("utf-8", errors="replace") for p in diff_raw.split(b"\x00") if p]
        prefixes = [p.strip("/").replace("\\", "/") for p in (args.allow_prefix or []) if p.strip("/")]
        if not prefixes:
            raise LaneCheckDefect("verify-merge requires at least one --allow-prefix from the ownership map")

        for rel in changed:
            if PROTECTED_DENY_RE.search(rel):
                raise LaneCheckDefect(f"Worktree branch {args.branch} touches protected path: {rel}")
            if not any(
                rel == pref or rel.startswith(pref + "/") or fnmatch.fnmatchcase(rel, pref)
                for pref in prefixes
            ):
                raise LaneCheckDefect(
                    f"Worktree branch {args.branch} touches unowned file '{rel}' (allowed: {prefixes})"
                )

        print(
            f"OK: verify-merge passed for worktree='{wt_name}' ({args.branch} @ {branch_sha[:12]}, "
            f"{len(changed)} owned files changed)"
        )
        return 0
    except LaneCheckDefect as exc:
        sys.stderr.write(f"LANE CHECK DEFECT (verify-merge): {exc}\n")
        return 2
    except BaseException as exc:
        sys.stderr.write(f"LANE CHECK FAIL-CLOSED (verify-merge): {exc!r}\n")
        return 2


def extract_agent_blocks(markdown_text: str) -> dict[str, str]:
    agents: dict[str, str] = {}
    for match in AGENT_BLOCK_RE.finditer(markdown_text):
        body, name = match.group(1), match.group(2)
        if not body.endswith("\n"):
            body += "\n"
        agents[name] = body
    return agents


def cmd_extract_agents(args: argparse.Namespace) -> int:
    pack_path = Path(args.pack_md).resolve()
    text = pack_path.read_text(encoding="utf-8")
    agents = extract_agent_blocks(text)
    if not agents:
        sys.stderr.write(f"No agent definitions found in {pack_path}\n")
        return 1

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, content in sorted(agents.items()):
        (out_dir / f"{name}.md").write_text(content, encoding="utf-8", newline="\n")
    print(f"Extracted {len(agents)} agent(s) to {out_dir}: {', '.join(sorted(agents))}")
    return 0


def _load_pc_guard_module() -> Any:
    here = Path(__file__).resolve().parent
    guard_path = here / "hooks" / "pc-guard.py"
    if not guard_path.is_file():
        fw_root = _find_framework_root()
        guard_path = fw_root / "tools" / "hooks" / "pc-guard.py"
    spec = importlib.util.spec_from_file_location("uccs_pc_guard", guard_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load pc-guard module from {guard_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build_antigravity_hooks_json(
    target_os: str,
    *,
    fixed_lane_guard: str | None = None,
    handoff_profile: str | None = None,
) -> dict[str, Any]:
    """Build Google Antigravity `hooks.json` structure (CWD at runtime = directory containing `hooks.json`)."""
    if target_os == "windows":
        ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        pc_cmd = (
            f'"{ps_exe}" -NoProfile -NonInteractive -ExecutionPolicy Bypass '
            '-File "./hooks/pc-guard.ps1" -Protocol antigravity'
        )
        lane_cmd = (
            f'"{ps_exe}" -NoProfile -NonInteractive -ExecutionPolicy Bypass '
            f'-File "./hooks/lane-path-guard.ps1" -Protocol antigravity -Lane {fixed_lane_guard}'
            if fixed_lane_guard
            else ""
        )
        stop_cmd = (
            f'"{ps_exe}" -NoProfile -NonInteractive -ExecutionPolicy Bypass '
            f'-File "./hooks/check-handoff.ps1" -Protocol antigravity -Profile {handoff_profile}'
            if handoff_profile
            else ""
        )
    else:
        pc_cmd = "python3 ./hooks/pc-guard.py --protocol antigravity"
        lane_cmd = (
            f"python3 ./hooks/lane-path-guard.py --protocol antigravity {fixed_lane_guard}"
            if fixed_lane_guard
            else ""
        )
        stop_cmd = (
            f"python3 ./hooks/check-handoff.py --protocol antigravity {handoff_profile}"
            if handoff_profile
            else ""
        )

    hooks_doc: dict[str, Any] = {
        "uccs-pc-guard": {
            "PreToolUse": [
                {
                    "matcher": "*",
                    "hooks": [{"type": "command", "command": pc_cmd, "timeout": 15}],
                }
            ]
        }
    }
    if fixed_lane_guard and lane_cmd:
        hooks_doc["uccs-lane-guard"] = {
            "PreToolUse": [
                {
                    "matcher": "write_file|edit_file|replace_file_content|multi_replace_file_content",
                    "hooks": [{"type": "command", "command": lane_cmd, "timeout": 10}],
                }
            ]
        }
    if handoff_profile and stop_cmd and fixed_lane_guard:
        # Attach top-level Stop handoff check automatically for single-agent entrypoint packs (`tailscale-plan`)
        hooks_doc["uccs-handoff-guard"] = {
            "Stop": [{"type": "command", "command": stop_cmd, "timeout": 10}]
        }
    return hooks_doc


def _copy2_if_needed(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        try:
            if os.path.samefile(src, dst):
                return
        except OSError:
            pass
    shutil.copy2(src, dst)


def _install_antigravity_hooks(
    fw_root: Path,
    cust_root: Path,
    target_os: str,
    *,
    is_pipeline: bool,
    fixed_lane_guard: str | None = None,
    handoff_profile: str | None = None,
) -> None:
    """Install `hooks/*`, `pc-policy.json`, optional `lane-paths.json`, and `hooks.json` inside `cust_root`."""
    pc_mod = _load_pc_guard_module()
    hooks_dir = cust_root / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    for hsrc in sorted((fw_root / "tools" / "hooks").iterdir()):
        if hsrc.is_file():
            _copy2_if_needed(hsrc, hooks_dir / hsrc.name)

    policy_path = hooks_dir / "pc-policy.json"
    if not policy_path.exists():
        policy_path.write_text(json.dumps(pc_mod.DEFAULT_POLICY, indent=2) + "\n", encoding="utf-8")

    if is_pipeline:
        lane_paths_cfg = hooks_dir / "lane-paths.json"
        if not lane_paths_cfg.exists():
            lane_paths_cfg.write_text(
                json.dumps({"release_packaging_files": []}, indent=2) + "\n",
                encoding="utf-8",
            )

    hooks_json_path = cust_root / "hooks.json"
    existing_hooks: dict[str, Any] = {}
    if hooks_json_path.is_file():
        loaded = json.loads(hooks_json_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            existing_hooks = {k: v for k, v in loaded.items() if not k.startswith("uccs-")}
    existing_hooks.update(
        _build_antigravity_hooks_json(
            target_os,
            fixed_lane_guard=fixed_lane_guard,
            handoff_profile=handoff_profile,
        )
    )
    hooks_json_path.write_text(json.dumps(existing_hooks, indent=2) + "\n", encoding="utf-8")


def _write_rule_md_safely(rule_path: Path, content: str, marker: str, force: bool) -> None:
    if len(content.encode("utf-8")) > 24000:
        raise ValueError(f"Generated rule {rule_path} exceeds Google Antigravity 24,000-byte rule cap")
    if rule_path.exists():
        existing = rule_path.read_text(encoding="utf-8", errors="replace")
        if marker not in existing and not force:
            raise FileExistsError(
                f"{rule_path} already exists and is not managed by UCCS. Pass --force to overwrite."
            )
        if existing == content:
            return
    rule_path.parent.mkdir(parents=True, exist_ok=True)
    rule_path.write_text(content, encoding="utf-8", newline="\n")


def _write_plugin_manifest(plugin_root: Path, track: str, pack_name: str | None) -> None:
    plugin_root.mkdir(parents=True, exist_ok=True)
    desc = (
        "UCCS Lean Edition v2.10.0 — wave-gated parallel engineering, isolated uccs-tester verification, 3-Zone PC Control, and Pro security review."
        if track == "lean"
        else f"UCCS Pipeline v0.8.0 ({pack_name}) — N-way slice waves, run_workflow runners, and lane-check."
    )
    manifest = {
        "name": "uccs",
        "displayName": "UCCS Framework" if track == "lean" else f"UCCS Pipeline ({pack_name})",
        "version": "2.10.0" if track == "lean" else "0.8.0",
        "description": desc,
        "suggestedPrompts": [
            "Start UCCS — Project: demo — Mode: Standard — Task: add input validation and tests",
            "/pc status",
            "/security",
        ],
    }
    (plugin_root / "plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def cmd_install(args: argparse.Namespace) -> int:
    fw_root = _find_framework_root()
    target = Path(args.target).resolve()
    target.mkdir(parents=True, exist_ok=True)
    target_os = args.os or ("windows" if os.name == "nt" else "posix")

    cust_root = (target / ".agents" / "plugins" / "uccs") if args.as_plugin else (target / ".agents")

    if args.track == "lean":
        if (target / "docs" / "uccs").exists() and not args.force:
            sys.stderr.write(
                f"Refusing to install Lean track over existing Pipeline install in {target / 'docs/uccs'} (use --force).\n"
            )
            return 1

        lean_gemini = (fw_root / "GEMINI.md").read_text(encoding="utf-8")
        if args.as_plugin:
            _write_plugin_manifest(cust_root, "lean", None)
            _write_rule_md_safely(cust_root / "rules" / "AGENTS.md", lean_gemini, "# UCCS Orchestrator", True)
        else:
            _write_rule_md_safely(target / "GEMINI.md", lean_gemini, "# UCCS Orchestrator", args.force)
            _copy2_if_needed(fw_root / ".agents" / "hooks.example.json", target / ".agents" / "hooks.example.json")

        _copy2_if_needed(fw_root / "UCCS-Framework.md", target / "UCCS-Framework.md")

        agents_dst = cust_root / "agents"
        skills_dst = cust_root / "skills"
        agents_dst.mkdir(parents=True, exist_ok=True)
        skills_dst.mkdir(parents=True, exist_ok=True)

        for stale_agent in ("uccs-super.md", "uccs-coder-low.md"):
            stale_path = agents_dst / stale_agent
            if stale_path.exists() or stale_path.is_symlink():
                stale_path.unlink()
        for src in sorted((fw_root / ".agents" / "agents").glob("uccs-*.md")):
            _copy2_if_needed(src, agents_dst / src.name)
        for skill_dir in sorted((fw_root / ".agents" / "skills").iterdir()):
            if skill_dir.is_dir() and (skill_dir / "SKILL.md").is_file():
                for sf in sorted(skill_dir.rglob("*")):
                    if sf.is_file():
                        rel_sf = sf.relative_to(fw_root / ".agents" / "skills")
                        _copy2_if_needed(sf, skills_dst / rel_sf)

        if args.with_hooks:
            _install_antigravity_hooks(fw_root, cust_root, target_os, is_pipeline=False)

        mode_lbl = "plugin (.agents/plugins/uccs)" if args.as_plugin else "workspace (.agents)"
        print(f"Installed UCCS Lean v2.10.0 [{mode_lbl}, hooks={bool(args.with_hooks)}] into {target}")
        return 0

    # Pipeline track
    if (target / "UCCS-Framework.md").exists() and not args.force:
        sys.stderr.write(
            f"Refusing to install Pipeline track over existing Lean install in {target} (use --force).\n"
        )
        return 1

    pack_name = args.pack or "build"
    if pack_name not in PACK_CONFIG:
        sys.stderr.write(f"Unknown pack {pack_name!r}. Choose from: {', '.join(PACK_CONFIG)}\n")
        return 1

    cfg = PACK_CONFIG[pack_name]
    pipeline_src = fw_root / "pipeline"
    uccs_docs_dst = target / "docs" / "uccs"
    uccs_docs_dst.mkdir(parents=True, exist_ok=True)

    _copy2_if_needed(pipeline_src / "UCCS-CORE.md", uccs_docs_dst / "UCCS-CORE.md")
    _copy2_if_needed(pipeline_src / "uccs-pipeline.md", uccs_docs_dst / "uccs-pipeline.md")
    for rel_file in cfg["files"]:
        src_pack = pipeline_src / rel_file
        dst_pack = uccs_docs_dst / rel_file
        dst_pack.parent.mkdir(parents=True, exist_ok=True)
        _copy2_if_needed(src_pack, dst_pack)

    # Copy `run_workflow` scripts into `docs/uccs/workflows/`
    wf_src = pipeline_src / "workflows"
    if wf_src.is_dir():
        wf_dst = uccs_docs_dst / "workflows"
        wf_dst.mkdir(parents=True, exist_ok=True)
        for wf_file in sorted(wf_src.glob("*.py")):
            _copy2_if_needed(wf_file, wf_dst / wf_file.name)

    # Copy CLI + hooks into docs/uccs/tools so `python3 docs/uccs/tools/uccs.py` is self-contained
    tools_dst = uccs_docs_dst / "tools"
    hooks_lib_dst = tools_dst / "hooks"
    hooks_lib_dst.mkdir(parents=True, exist_ok=True)
    _copy2_if_needed(fw_root / "tools" / "uccs.py", tools_dst / "uccs.py")
    for hsrc in sorted((fw_root / "tools" / "hooks").iterdir()):
        if hsrc.is_file():
            _copy2_if_needed(hsrc, hooks_lib_dst / hsrc.name)

    extract_rel = cfg.get("extract_only", cfg["files"][0])
    pack_md_text = (pipeline_src / extract_rel).read_text(encoding="utf-8")
    extracted = extract_agent_blocks(pack_md_text)

    agents_dst = cust_root / "agents"
    agents_dst.mkdir(parents=True, exist_ok=True)
    for name, content in sorted(extracted.items()):
        (agents_dst / f"{name}.md").write_text(content, encoding="utf-8", newline="\n")

    # Install `uccs-pc` and `uccs-session` skills alongside Pipeline agents
    skills_dst = cust_root / "skills"
    for shared_skill in ("uccs-pc", "uccs-session", "uccs-map"):
        s_src = fw_root / ".agents" / "skills" / shared_skill / "SKILL.md"
        if s_src.is_file():
            _copy2_if_needed(s_src, skills_dst / shared_skill / "SKILL.md")

    entrypoint_md = (
        "# Project UCCS Entrypoint (Google Antigravity)\n\n"
        "<uccs_pipeline_entrypoint>\n"
        "**If you were invoked as a specialist subagent (`invoke_subagent` or `run_workflow`):** your `.agents/agents/<name>.md` "
        "file defines your role; never prompt the user, call `ask_question`, hold a gate, or delegate.\n\n"
        "Otherwise you are running the **UCCS Pipeline Track (`Core v2.9.0` · `Pipeline v2.9.0` · `Release v0.8.0`)**:\n"
        "- Core rules & 3-Zone PC baseline: `docs/uccs/UCCS-CORE.md`\n"
        "- Size × Risk tiering, gates, `lane-check`, & `run_workflow` rules: `docs/uccs/uccs-pipeline.md`\n"
        f"- Active domain pack (read via `read_file` on demand): `{cfg['pack_ref']}`\n"
        f"- Primary coordinator agent: `{cfg['entrypoint_agent']}` (`.agents/agents/{cfg['entrypoint_agent']}.md`)\n"
        "- Deterministic `run_workflow` phase scripts: `docs/uccs/workflows/design_phase.py` and `docs/uccs/workflows/implement_and_verify.py`\n"
        "- Specialist subagents remain flat (no `invoke_subagent`). Never paste YAML frontmatter into `GEMINI.md`.\n"
        "</uccs_pipeline_entrypoint>\n"
    )
    if args.as_plugin:
        _write_plugin_manifest(cust_root, "pipeline", pack_name)
        _write_rule_md_safely(cust_root / "rules" / "AGENTS.md", entrypoint_md, "# Project UCCS Entrypoint", True)
    else:
        _write_rule_md_safely(target / "GEMINI.md", entrypoint_md, "# Project UCCS Entrypoint", args.force)
        _copy2_if_needed(fw_root / ".agents" / "hooks.example.json", target / ".agents" / "hooks.example.json")

    if args.with_hooks:
        _install_antigravity_hooks(
            fw_root,
            cust_root,
            target_os,
            is_pipeline=True,
            fixed_lane_guard=cfg.get("fixed_lane_guard"),
            handoff_profile=cfg.get("handoff_profile"),
        )

    print(
        f"Installed UCCS Pipeline v0.8.0 (pack='{pack_name}', agents={len(extracted)}, "
        f"plugin={bool(args.as_plugin)}, hooks={bool(args.with_hooks)}) into {target}"
    )
    return 0


def cmd_pc_policy(args: argparse.Namespace) -> int:
    pc_mod = _load_pc_guard_module()
    proj = Path(args.project).resolve()
    proj_abs = str(proj)
    proj_real = os.path.realpath(proj_abs)
    home_raw = args.home or os.path.expanduser("~")
    home_abs = os.path.abspath(home_raw)
    home_real = os.path.realpath(home_raw)

    plugin_policy = Path(proj_real) / ".agents" / "plugins" / "uccs" / "hooks" / "pc-policy.json"
    ws_policy = Path(proj_real) / ".agents" / "hooks" / "pc-policy.json"
    policy_path = plugin_policy if (plugin_policy.exists() and not ws_policy.exists()) else ws_policy
    if policy_path.is_symlink():
        sys.stderr.write("ERROR: pc-policy.json cannot be a symlink.\n")
        return 2

    try:
        current = pc_mod.load_pc_policy(proj_real, proj_abs, home_abs, home_real)
    except Exception as exc:
        sys.stderr.write(f"ERROR: invalid pc-policy.json: {exc}\n")
        return 2

    sub = args.pc_cmd
    if sub != "status" and any(os.environ.get(marker) for marker in AGENT_SESSION_ENV_MARKERS):
        sys.stderr.write(
            "BLOCKED: uccs.py pc-policy changes must be run directly by the user from their own terminal, "
            "never from inside an Antigravity, Gemini CLI, or Claude agent session.\n"
        )
        return 2
    if sub == "status":
        print(json.dumps(current, indent=2))
        return 0

    if sub == "reset":
        current = dict(pc_mod.DEFAULT_POLICY)
    elif sub in ("allow-read", "allow-write"):
        try:
            validated = pc_mod.validate_policy_entry_path(
                args.path, proj_abs, proj_real, home_abs, home_real
            )
        except ValueError as exc:
            sys.stderr.write(f"BLOCKED: {exc}\n")
            return 2
        key = "allow_read" if sub == "allow-read" else "allow_write"
        if validated not in current[key]:
            current[key].append(validated)
    elif sub == "revoke":
        target_real = os.path.realpath(pc_mod._expand_vars(args.path, home_abs))
        for key in ("allow_read", "allow_write"):
            current[key] = [p for p in current[key] if os.path.realpath(p) != target_real]
    elif sub == "set":
        if args.gui is not None:
            current["allow_gui"] = args.gui == "on"
        if args.app_launch is not None:
            current["allow_app_launch"] = args.app_launch == "on"
        if args.unlisted_read is not None:
            current["unlisted_read"] = args.unlisted_read
        if args.unlisted_write is not None:
            current["unlisted_write"] = args.unlisted_write

    policy_path.parent.mkdir(parents=True, exist_ok=True)
    policy_path.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(current, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="uccs.py", description="UCCS Framework CLI (Google Antigravity Edition)")
    sub = parser.add_subparsers(dest="command", required=True)

    # install
    p_inst = sub.add_parser("install", help="Install UCCS into a target project for Google Antigravity")
    p_inst.add_argument("--track", choices=("lean", "pipeline"), default="lean")
    p_inst.add_argument(
        "--pack",
        choices=tuple(PACK_CONFIG.keys()),
        default="build",
        help="Pipeline pack to install when --track=pipeline (default: build)",
    )
    p_inst.add_argument(
        "--with-hooks",
        action="store_true",
        help="Install .agents/hooks/ and wire .agents/hooks.json (or plugin hooks.json)",
    )
    p_inst.add_argument(
        "--as-plugin",
        action="store_true",
        help="Package installation as a toggleable Antigravity plugin bundle (.agents/plugins/uccs/)",
    )
    p_inst.add_argument("--os", choices=("posix", "windows"), default=None)
    p_inst.add_argument("--force", action="store_true", help="Overwrite existing unmanaged GEMINI.md or mixed track")
    p_inst.add_argument("target", help="Target project directory")
    p_inst.set_defaults(func=cmd_install)

    # extract-agents
    p_ext = sub.add_parser("extract-agents", help="Extract .agents/agents/*.md from a pack Markdown file")
    p_ext.add_argument("pack_md", help="Path to pack Markdown file")
    p_ext.add_argument("--out", required=True, help="Output directory for .agents/agents/")
    p_ext.set_defaults(func=cmd_extract_agents)

    # pc-policy
    p_pc = sub.add_parser("pc-policy", help="Inspect or update 3-Zone PC access policy (.agents/hooks/pc-policy.json)")
    pc_sub = p_pc.add_subparsers(dest="pc_cmd", required=True)

    def _add_common_pc_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--project", default=".", help="Project root directory (default: current directory)")
        sp.add_argument("--home", default=None, help="Override HOME directory")
        sp.set_defaults(func=cmd_pc_policy)

    p_pc_status = pc_sub.add_parser("status", help="Show active PC access policy")
    _add_common_pc_args(p_pc_status)

    p_pc_ar = pc_sub.add_parser("allow-read", help="Allow reading a specific non-Red directory/file outside workspace")
    p_pc_ar.add_argument("path", help="Directory or file path (e.g. ~/Downloads)")
    _add_common_pc_args(p_pc_ar)

    p_pc_aw = pc_sub.add_parser("allow-write", help="Allow reading & writing a specific non-Red directory/file outside workspace")
    p_pc_aw.add_argument("path", help="Directory or file path (e.g. ~/Documents/Exports)")
    _add_common_pc_args(p_pc_aw)

    p_pc_rev = pc_sub.add_parser("revoke", help="Revoke outside-workspace read/write access for a path")
    p_pc_rev.add_argument("path", help="Directory or file path to revoke")
    _add_common_pc_args(p_pc_rev)

    p_pc_set = pc_sub.add_parser("set", help="Configure Amber Zone GUI, app-launch, or unlisted path behavior")
    p_pc_set.add_argument("--gui", choices=("on", "off"), default=None, help="Allow GUI/clipboard/screenshot/browser/MCP desktop tools")
    p_pc_set.add_argument("--app-launch", choices=("on", "off"), default=None, help="Allow desktop app launch / process kill")
    p_pc_set.add_argument("--unlisted-read", choices=("ask", "block"), default=None)
    p_pc_set.add_argument("--unlisted-write", choices=("ask", "block"), default=None)
    _add_common_pc_args(p_pc_set)

    p_pc_rst = pc_sub.add_parser("reset", help="Reset PC policy to locked-down workspace-only defaults")
    _add_common_pc_args(p_pc_rst)

    # lane-check
    p_lane = sub.add_parser("lane-check", help="Deterministic UCCS pipeline §6 lane change check")
    lane_sub = p_lane.add_subparsers(dest="lane_cmd", required=True)

    p_snap = lane_sub.add_parser("snapshot", help="Capture pre-dispatch manifest")
    p_snap.add_argument("--repo", required=True, help="Main workspace directory")
    p_snap.add_argument("--out", required=True, help="Output JSON manifest path")
    p_snap.add_argument("--exclude-worktree", action="append", default=[], help="Existing worktree path to exclude")
    p_snap.add_argument("--exclude-regen", action="append", default=[], help="Repo-relative regenerable dir")
    p_snap.add_argument("--home", default=None, help="Override HOME directory for user-config hashing")
    p_snap.set_defaults(func=cmd_lane_snapshot)

    p_ver = lane_sub.add_parser("verify", help="Verify post-dispatch workspace against pre-dispatch manifest")
    p_ver.add_argument("--repo", required=True, help="Main workspace directory")
    p_ver.add_argument("--before", required=True, help="Pre-dispatch JSON manifest path")
    p_ver.add_argument(
        "--lane",
        choices=("worktree", "qa", "release", "plan-design", "custom"),
        required=True,
    )
    p_ver.add_argument("--worktree", action="append", default=[], help="Worktree spec NAME=PATH (for --lane worktree)")
    p_ver.add_argument("--packaging-file", action="append", default=[], help="Plan-approved packaging path (release)")
    p_ver.add_argument("--allow-prefix", action="append", default=[], help="Allowed path/glob (custom lane)")
    p_ver.add_argument("--home", default=None, help="Override HOME directory for user-config hashing")
    p_ver.set_defaults(func=cmd_lane_verify)

    p_mrg = lane_sub.add_parser("verify-merge", help="Verify worktree branch cleanliness & ownership before merge")
    p_mrg.add_argument("--repo", required=True, help="Main workspace directory")
    p_mrg.add_argument("--worktree", required=True, help="Worktree spec NAME=PATH")
    p_mrg.add_argument("--base", required=True, help="Base revision/SHA")
    p_mrg.add_argument("--branch", required=True, help="Worktree branch or commit ref")
    p_mrg.add_argument("--expected-sha", default=None, help="Expected commit SHA reported in HANDOFF")
    p_mrg.add_argument("--allow-prefix", action="append", required=True, help="Owned file/dir prefix or glob")
    p_mrg.set_defaults(func=cmd_lane_verify_merge)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        parsed = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        return parsed.func(parsed)
    except FileExistsError as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
