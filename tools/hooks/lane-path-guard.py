#!/usr/bin/env python3
"""Fail-closed Claude Code PreToolUse path guard for UCCS specialist lanes.

Usage:
    python3 lane-path-guard.py <qa|release|plan-design>

Optional release packaging config (no script edits needed):
    <repo>/.claude/hooks/lane-paths.json
    {"release_packaging_files": ["pyproject.toml", "src-tauri/tauri.conf.json"]}

Exit codes:
    0 = allow Write/Edit
    2 = block tool call (fail-closed on policy violation or any unexpected error)
"""

try:
    import json
    import os
    import re
    import sys

    ALLOW = {
        "qa": r"(tests/.+|docs/TEST-[^/]+\.md)",
        "release": r"(\.github/.+|docs/RELEASE\.md)",
        "plan-design": r"docs/(APP-BRIEF|UX-FLOWS|DESIGN-BLUEPRINT|BUILD-HANDOFF)\.md",
    }

    # Protected paths, never writable by any lane (case-insensitive):
    # **/CLAUDE.md, **/CLAUDE.local.md, **/.claude/** (any depth), and docs/uccs/**.
    DENY = re.compile(
        r"((^|/)(CLAUDE(\.local)?\.md|\.claude)(/|$)|^docs/uccs(/|$))",
        re.IGNORECASE,
    )

    def _validate_rel_segments(rel_str: str) -> None:
        if not rel_str or rel_str.startswith("/"):
            raise ValueError("invalid relative path")
        if re.search(r'[:*?"<>|]', rel_str):
            raise ValueError("invalid path characters")
        # Windows ignores trailing dots and spaces in path segments ('CLAUDE.md.' -> 'CLAUDE.md').
        if re.search(r"[. ](/|$)", rel_str):
            raise ValueError("path segment ends with a dot or space")
        # Windows 8.3 short names (e.g. CLAUDE~1.MD) can alias a protected name.
        if re.search(r"~\d", rel_str):
            raise ValueError("path segment looks like an 8.3 short name")
        parts = rel_str.split("/")
        if any(p in ("", ".", "..") for p in parts):
            raise ValueError("dot or empty segment in path")

    def _load_release_packaging_files(root_real: str) -> set[str]:
        cfg_path = os.path.join(root_real, ".claude", "hooks", "lane-paths.json")
        if not os.path.exists(cfg_path):
            return set()
        if os.path.islink(cfg_path):
            raise ValueError("lane-paths.json cannot be a symlink")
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

    lane = sys.argv[1] if len(sys.argv) > 1 else ""
    if lane not in ALLOW:
        raise ValueError(f"unknown lane: {lane!r}")

    data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    if not isinstance(data, dict) or data.get("tool_name") not in ("Write", "Edit"):
        raise ValueError("tool_name is not Write or Edit")

    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        raise ValueError("tool_input is not an object")

    raw = str(tool_input.get("file_path", "") or "")
    if not raw.strip():
        raise ValueError("empty file_path")
    if not os.path.isabs(raw):
        raise ValueError("file_path is not an absolute path")

    # Reject raw traversal segments before any normalization/symlink resolution.
    raw_norm_sep = raw.replace("\\", "/")
    if any(seg == ".." for seg in raw_norm_sep.split("/")):
        raise ValueError("path traversal '..' is not allowed")

    project_dir = (os.environ.get("CLAUDE_PROJECT_DIR") or "").strip()
    if not project_dir or not os.path.isabs(project_dir):
        raise ValueError("CLAUDE_PROJECT_DIR must be set to an absolute path")

    root_abs = os.path.abspath(project_dir)
    root_real = os.path.realpath(project_dir)
    raw_abs = os.path.abspath(raw)

    # Extract repo-relative path whether caller passed lexical project_dir or realpath(project_dir)
    # (e.g. macOS /tmp -> /private/tmp).
    rel: str | None = None
    for candidate_root in (root_abs, root_real):
        prefix = candidate_root.rstrip(os.sep) + os.sep
        if raw_abs.startswith(prefix):
            rel = raw_abs[len(prefix) :].replace(os.sep, "/")
            break
    if rel is None:
        raise ValueError("outside repo root")

    _validate_rel_segments(rel)

    # Reject any symlink or NTFS junction/reparse component inside the repository tree.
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
            "protected path (CLAUDE.md, CLAUDE.local.md, .claude/, docs/uccs/) is never writable by a lane"
        )

    packaging_files = _load_release_packaging_files(root_real) if lane == "release" else set()
    if re.fullmatch(ALLOW[lane], rel) or (lane == "release" and rel in packaging_files):
        sys.exit(0)

    sys.stderr.write(f"{lane} path guard blocked: {rel}\n")
    sys.exit(2)
except SystemExit:
    raise
except BaseException as exc:
    try:
        import sys as _sys

        _sys.stderr.write(f"path guard fail-closed: {exc!r}\n")
    finally:
        raise SystemExit(2)
