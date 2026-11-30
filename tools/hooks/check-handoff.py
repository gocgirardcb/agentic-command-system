#!/usr/bin/env python3
"""Fail-closed Stop handoff-packet guard for UCCS (Google Antigravity & CLI).

Usage:
    python3 check-handoff.py [--protocol antigravity|legacy] [core|build|tailscale|plan-design]
"""

from __future__ import annotations

import json
import os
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


def _parse_args(argv: list[str]) -> tuple[str, str | None]:
    profile = ""
    protocol: str | None = None
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--protocol" and i + 1 < len(argv):
            protocol = argv[i + 1].strip().lower()
            i += 1
        elif tok.startswith("--protocol="):
            protocol = tok.split("=", 1)[1].strip().lower()
        elif tok == "--profile" and i + 1 < len(argv):
            profile = argv[i + 1].strip()
            i += 1
        elif not tok.startswith("-") and not profile:
            profile = tok.strip()
        i += 1
    return (profile or "core"), protocol


def _extract_last_message_from_transcript(transcript_path: str) -> str:
    if not transcript_path or not os.path.isfile(transcript_path):
        return ""
    last_text = ""
    with open(transcript_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except Exception:
                continue
            if not isinstance(entry, dict):
                continue
            for key in ("response", "text", "message", "content", "plannerResponse"):
                val = entry.get(key)
                if isinstance(val, str) and val.strip():
                    last_text = val
                elif isinstance(val, dict):
                    for sub_k in ("response", "text", "message", "modifiedResponse"):
                        sub_v = val.get(sub_k)
                        if isinstance(sub_v, str) and sub_v.strip():
                            last_text = sub_v
    return last_text


def _validate_handoff(msg: str, profile: str) -> str | None:
    labels = PROFILES[profile]
    header_match = re.search(r"HANDOFF\s+from:\s*(\S.*?)(?:\s+to:\s*(\S.*))?$", msg, re.MULTILINE)
    missing = [label for label in labels if label not in msg]
    if not header_match or missing:
        detail = ", ".join(missing) if missing else "HANDOFF from: header"
        return f"Incomplete HANDOFF packet for profile '{profile}'. Missing: {detail}"

    from_val = header_match.group(1).strip()
    if from_val.startswith("<") and from_val.endswith(">"):
        return "Unfilled <agent> placeholder in HANDOFF header"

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
        return f"Unfilled or empty HANDOFF fields for profile '{profile}': {', '.join(unfilled)}"
    return None


def main(argv: list[str] | None = None) -> int:
    profile, protocol = _parse_args(argv if argv is not None else sys.argv[1:])
    agy = protocol == "antigravity"
    try:
        if profile not in PROFILES:
            raise ValueError(f"unknown handoff profile: {profile!r}")

        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("stdin JSON must be an object")
        if protocol is None and any(
            k in data for k in ("continuationActive", "terminationReason", "executionNum", "hookEventName")
        ):
            agy = True

        # Prevent infinite retry loops in both Antigravity (`continuationActive`) and legacy (`stop_hook_active`)
        if data.get("stop_hook_active") is True or data.get("continuationActive") is True:
            if agy:
                sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
            return 0

        if agy and data.get("terminationReason", "NO_TOOL_CALL") != "NO_TOOL_CALL":
            sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
            return 0

        msg = str(
            data.get("lastAssistantMessage")
            or data.get("last_assistant_message")
            or ""
        )
        if not msg and isinstance(data.get("transcriptPath"), str):
            msg = _extract_last_message_from_transcript(data["transcriptPath"])

        err = _validate_handoff(msg, profile)
        if err is None:
            if agy:
                sys.stdout.write(json.dumps({"decision": "allow"}) + "\n")
            return 0

        if agy:
            sys.stdout.write(json.dumps({"decision": "continue", "reason": err}) + "\n")
            return 0
        sys.stderr.write(err + "\n")
        return 2
    except BaseException as exc:
        if agy:
            sys.stdout.write(
                json.dumps({"decision": "continue", "reason": f"Stop hook fail-closed: {exc!r}"}) + "\n"
            )
            return 0
        sys.stderr.write(f"SubagentStop hook fail-closed: {exc!r}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
