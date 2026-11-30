#!/usr/bin/env python3
"""Fail-closed Claude Code Stop / SubagentStop handoff-packet guard for UCCS.

Usage:
    python3 check-handoff.py [core|build|tailscale|plan-design]

Exit codes:
    0 = let stop through (valid handoff packet, or stop_hook_active is True)
    2 = block stop and force retry (incomplete/unfilled packet, or parse failure)
"""

try:
    import json
    import re
    import sys

    PROFILES = {
        "core": (
            "Done:",
            "Artifacts:",
            "Evidence:",
            "Deviations:",
            "Decisions needed:",
            "Next:",
        ),
        "build": (
            "Done:",
            "Worktree branch/SHA:",
            "Lane files changed:",
            "Artifacts:",
            "Evidence:",
            "Deviations:",
            "Open issues:",
            "Decisions needed:",
            "Next:",
        ),
        "tailscale": (
            "Done:",
            "Worktree branch/SHA:",
            "Lane files changed:",
            "Artifacts:",
            "Evidence:",
            "SEC-BASE:",
            "Open issues:",
            "Decisions needed:",
        ),
        "plan-design": (
            "Done:",
            "Worktree branch/SHA:",
            "Lane files changed:",
            "Artifacts:",
            "Evidence:",
            "Deviations:",
            "SEC-BASE alignment:",
            "Coverage gaps:",
            "Open issues:",
            "Decisions needed:",
            "Next:",
        ),
    }

    profile = sys.argv[1] if len(sys.argv) > 1 else "core"
    if profile not in PROFILES:
        raise ValueError(f"unknown handoff profile: {profile!r}")
    labels = PROFILES[profile]

    data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("stdin JSON must be an object")
    if data.get("stop_hook_active") is True:
        sys.exit(0)

    msg = str(data.get("last_assistant_message", "") or "")
    header_match = re.search(r"HANDOFF\s+from:\s*(\S.*?)(?:\s+to:\s*(\S.*))?$", msg, re.MULTILINE)
    missing = [label for label in labels if label not in msg]
    if not header_match or missing:
        detail = ", ".join(missing) if missing else "HANDOFF from: header"
        sys.stderr.write(
            f"Incomplete HANDOFF packet for profile '{profile}'. Missing: {detail}\n"
        )
        sys.exit(2)

    # Reject raw unfilled angle-bracket template placeholders like `<agent>` or `<blocks completed>`.
    from_val = header_match.group(1).strip()
    if from_val.startswith("<") and from_val.endswith(">"):
        sys.stderr.write("Unfilled <agent> placeholder in HANDOFF header\n")
        sys.exit(2)

    handoff_tail = msg[header_match.start() :]
    unfilled = []
    for label in labels:
        m = re.search(r"^[ \t]*" + re.escape(label) + r"[ \t]*(.*)$", handoff_tail, re.MULTILINE)
        if not m:
            unfilled.append(label)
            continue
        val = m.group(1).strip()
        if not val or (val.startswith("<") and val.endswith(">")):
            unfilled.append(label)
    if unfilled:
        sys.stderr.write(
            f"Unfilled or empty HANDOFF fields for profile '{profile}': {', '.join(unfilled)}\n"
        )
        sys.exit(2)

    sys.exit(0)
except SystemExit:
    raise
except BaseException as exc:
    try:
        import sys as _sys

        _sys.stderr.write(f"SubagentStop hook fail-closed: {exc!r}\n")
    finally:
        raise SystemExit(2)
