"""Deterministic error normalisation + hashing for the cycle / error-hash breaker (R-6.1, R-3.5.3).

Two failures that differ only in incidental detail (worktree paths, line numbers, addresses, timings, temp names)
must produce the same hash; different failures must not.
"""

from __future__ import annotations

import hashlib
import re

_RULES: list[tuple[re.Pattern[str], str]] = [
    # ANSI colour codes
    (re.compile(r"\x1b\[[0-9;]*[A-Za-z]"), ""),
    # ACS worktree / temp directories and any absolute path prefix up to the repo-relative part
    (re.compile(r"(?:[A-Za-z]:)?[/\\](?:[^\s:'\"()\[\]]+[/\\])*?\.acs[/\\]worktrees[/\\][^/\\\s]+[/\\][^/\\\s]+[/\\]"), ""),
    (re.compile(r"(?:/tmp|/var/folders|/private/var)/[^\s:'\"]+?/"), "<TMP>/"),
    (re.compile(r"/(?:home|Users|root)/[^\s:'\"]+/"), "<HOME>/"),
    # hex addresses / object ids / hashes
    (re.compile(r"0x[0-9a-fA-F]+"), "<ADDR>"),
    (re.compile(r"\b[0-9a-f]{12,64}\b"), "<HEX>"),
    # timestamps, durations
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?"), "<TS>"),
    (re.compile(r"\b\d+(?:\.\d+)?\s?(?:s|ms|sec|seconds)\b"), "<DUR>"),
    # line / column numbers
    (re.compile(r"(?i)\bline \d+"), "line <N>"),
    (re.compile(r":\d+:\d+\b"), ":<N>:<N>"),
    (re.compile(r":\d+\b"), ":<N>"),
    # pids, ports, random temp names
    (re.compile(r"\bpid[ =]\d+", re.I), "pid <N>"),
    (re.compile(r"\btmp[a-z0-9_]{6,}\b", re.I), "<TMPNAME>"),
]

_NOISE_LINE = re.compile(
    r"^(=+|-+|_+|\s*platform .*|\s*rootdir: .*|\s*cachedir: .*|\s*plugins: .*|collected \d+ items?.*|\s*)$",
    re.I,
)
_SIGNAL_LINE = re.compile(
    r"(Error|Exception|FAILED|FAIL:|assert|Traceback|error:|E\s{2,}|failed|not found|No such|Timeout|Killed|panic)",
)


def normalize_error(output: str, max_lines: int = 40) -> str:
    text = output.replace("\r\n", "\n")
    for pattern, repl in _RULES:
        text = pattern.sub(repl, text)
    lines = [ln.rstrip() for ln in text.split("\n")]
    signal = [ln for ln in lines if _SIGNAL_LINE.search(ln) and not _NOISE_LINE.match(ln)]
    chosen = signal or [ln for ln in lines if not _NOISE_LINE.match(ln)]
    # Order-insensitive within the chosen set keeps parallel test output stable; dedupe repeated lines.
    uniq = sorted(set(re.sub(r"\s+", " ", ln).strip() for ln in chosen if ln.strip()))
    return "\n".join(uniq[:max_lines])


def error_hash(output: str) -> str:
    return hashlib.sha256(normalize_error(output).encode("utf-8")).hexdigest()[:16]
