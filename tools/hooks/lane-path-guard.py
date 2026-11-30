#!/usr/bin/env python3
"""Fail-closed PreToolUse path guard for UCCS specialist lanes (Google Antigravity & CLI).

Usage:
    python3 lane-path-guard.py [--protocol antigravity|legacy] <qa|release|plan-design>

Optional release packaging config:
    <repo>/.agents/hooks/lane-paths.json (or .claude/hooks/lane-paths.json)
    {"release_packaging_files": ["pyproject.toml", "src-tauri/tauri.conf.json"]}
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse

ALLOW = {
    "qa": r"(tests/.+|docs/TEST-[^/]+\.md)",
    "release": r"(\.github/.+|docs/RELEASE\.md)",
    "plan-design": r"docs/(APP-BRIEF|UX-FLOWS|DESIGN-BLUEPRINT|BUILD-HANDOFF)\.md",
}

DENY = re.compile(
    r"((^|/)((GEMINI|CLAUDE)(\.local)?\.md|AGENTS\.md|\.(agents?|gemini|claude)|_agents?)(/|$)|^docs/uccs(/|$))",
    re.IGNORECASE,
)

WRITE_TOOLS = frozenset(
    {"write_file", "edit_file", "replace_file_content", "multi_replace_file_content", "Write", "Edit"}
)


def _strip_file_uri(raw: str) -> str:
    s = raw.strip()
    if s.lower().startswith("file://"):
        parsed = urllib.parse.urlparse(s)
        path = urllib.parse.unquote(parsed.path or "")
        if os.name == "nt" and re.match(r"^/[A-Za-z]:/", path):
            path = path[1:]
        return path
    return s


def _validate_rel_segments(rel_str: str) -> None:
    if not rel_str or rel_str.startswith("/"):
        raise ValueError("invalid relative path")
    if re.search(r'[:*?"<>|]', rel_str):
        raise ValueError("invalid path characters")
    if re.search(r"[. ](/|$)", rel_str):
        raise ValueError("path segment ends with a dot or space")
    if re.search(r"~\d", rel_str):
        raise ValueError("path segment looks like an 8.3 short name")
    parts = rel_str.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError("dot or empty segment in path")


def _load_release_packaging_files(root_real: str) -> set[str]:
    candidates = (
        os.path.join(root_real, ".agents", "hooks", "lane-paths.json"),
        os.path.join(root_real, ".agents", "plugins", "uccs", "hooks", "lane-paths.json"),
        os.path.join(root_real, ".claude", "hooks", "lane-paths.json"),
    )
    cfg_path: str | None = None
    for cand in candidates:
        if os.path.islink(cand):
            raise ValueError("lane-paths.json cannot be a symlink")
        if os.path.exists(cand):
            cfg_path = cand
            break
    if cfg_path is None:
        return set()
    with open(cfg_path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    if not isinstance(cfg, dict):
        raise ValueError("lane-paths.json must be a JSON object")
    raw_list = cfg.get("release_packaging_files", [])
    if not isinstance(raw_list, list):
        raise ValueError("release_packaging_files must be a list")
    validated: set[str] = set()
    for entry in raw_list:
        if not isinstance(entry, str) or "\\" in entry:
            raise ValueError("packaging file entry must be a forward-slash string")
        _validate_rel_segments(entry)
        if DENY.search(entry):
            raise ValueError(f"protected path cannot be listed in release_packaging_files: {entry}")
        validated.add(entry)
    return validated


def _parse_args(argv: list[str]) -> tuple[str, str | None]:
    lane = ""
    protocol: str | None = None
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--protocol" and i + 1 < len(argv):
            protocol = argv[i + 1].strip().lower()
            i += 1
        elif tok.startswith("--protocol="):
            protocol = tok.split("=", 1)[1].strip().lower()
        elif tok == "--lane" and i + 1 < len(argv):
            lane = argv[i + 1].strip()
            i += 1
        elif not tok.startswith("-") and not lane:
            lane = tok.strip()
        i += 1
    if not lane:
        lane = (os.environ.get("UCCS_LANE") or "").strip()
    return lane, protocol


def main(argv: list[str] | None = None) -> int:
    lane, protocol = _parse_args(argv if argv is not None else sys.argv[1:])
    agy = protocol == "antigravity"
    try:
        if lane not in ALLOW:
            raise ValueError(f"unknown lane: {lane!r}")

        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("stdin payload is not an object")
        if protocol is None and any(k in data for k in ("toolCall", "workspacePaths", "hookEventName")):
            agy = True

        if "toolCall" in data:
            tc = data.get("toolCall")
            if not isinstance(tc, dict):
                raise ValueError("toolCall is not an object")
            tool_name = str(tc.get("name") or "")
            tool_input = tc.get("args")
        else:
            tool_name = str(data.get("tool_name") or "")
            tool_input = data.get("tool_input")

        if tool_name not in WRITE_TOOLS:
            raise ValueError(f"tool {tool_name!r} is not a write/edit tool")
        if not isinstance(tool_input, dict):
            raise ValueError("tool_input is not an object")

        raw = str(
            tool_input.get("Path")
            or tool_input.get("TargetFile")
            or tool_input.get("file_path")
            or ""
        )
        if not raw.strip():
            raise ValueError("empty file path")
        raw = _strip_file_uri(raw)
        if not os.path.isabs(raw):
            raise ValueError("file path is not an absolute path")

        raw_norm_sep = raw.replace("\\", "/")
        if any(seg == ".." for seg in raw_norm_sep.split("/")):
            raise ValueError("path traversal '..' is not allowed")

        project_dir = ""
        ws_paths = data.get("workspacePaths")
        if isinstance(ws_paths, list) and ws_paths and isinstance(ws_paths[0], str):
            project_dir = _strip_file_uri(ws_paths[0])
        if not project_dir and isinstance(data.get("cwd"), str) and data["cwd"].strip():
            project_dir = _strip_file_uri(data["cwd"])
        if not project_dir:
            project_dir = (os.environ.get("UCCS_PROJECT_DIR") or os.environ.get("CLAUDE_PROJECT_DIR") or "").strip()
        if not project_dir or not os.path.isabs(project_dir):
            raise ValueError("workspace root must be set to an absolute path")

        root_abs = os.path.abspath(project_dir)
        root_real = os.path.realpath(project_dir)
        raw_abs = os.path.abspath(raw)

        rel: str | None = None
        for candidate_root in (root_abs, root_real):
            prefix = candidate_root.rstrip(os.sep) + os.sep
            if os.name == "nt":
                if raw_abs.lower().startswith(prefix.lower()):
                    rel = raw_abs[len(prefix) :].replace(os.sep, "/")
                    break
            elif raw_abs.startswith(prefix):
                rel = raw_abs[len(prefix) :].replace(os.sep, "/")
                break
        if rel is None:
            raise ValueError("outside repo root")

        _validate_rel_segments(rel)

        cur = root_real
        is_junction = getattr(os.path, "isjunction", lambda _p: False)
        for part in rel.split("/"):
            cur = os.path.join(cur, part)
            if os.path.islink(cur) or is_junction(cur):
                raise ValueError(f"symlink or junction inside repo path is blocked: {rel}")

        full_real = os.path.realpath(cur)
        if os.path.commonpath([root_real, full_real]) != root_real or full_real == root_real:
            raise ValueError("resolved path escapes repo root")
        if os.path.normcase(full_real) != os.path.normcase(os.path.abspath(cur)):
            raise ValueError(f"reparse/alias indirection inside repo path is blocked: {rel}")

        if DENY.search(rel):
            raise ValueError(
                "protected path (GEMINI.md, AGENTS.md, .agents/, .gemini/, CLAUDE.md, .claude/, docs/uccs/) is never writable by a lane"
            )

        packaging_files = _load_release_packaging_files(root_real) if lane == "release" else set()
        if re.fullmatch(ALLOW[lane], rel) or (lane == "release" and rel in packaging_files):
            if agy:
                sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
            return 0

        msg = f"{lane} path guard blocked: {rel}"
        if agy:
            sys.stdout.write(json.dumps({"decision": "deny", "reason": msg}) + "\n")
            return 0
        sys.stderr.write(msg + "\n")
        return 2
    except BaseException as exc:
        msg = f"path guard fail-closed: {exc!r}"
        if agy:
            sys.stdout.write(json.dumps({"decision": "deny", "reason": msg}) + "\n")
            return 0
        sys.stderr.write(msg + "\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
