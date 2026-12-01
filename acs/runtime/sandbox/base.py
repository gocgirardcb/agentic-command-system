"""Sandbox protocol (R-1.3, R-4.5, D-3). VERIFY runs every deterministic check through one of these."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

SCRUBBED_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "TZ", "TERM")


@dataclass
class ExecResult:
    exit_code: int
    output: str
    timed_out: bool = False


@runtime_checkable
class Sandbox(Protocol):
    name: str
    isolated: bool  # False only for the local test double

    async def start(self, mount_root: Path) -> None: ...

    async def run(self, command: str, cwd: Path, timeout: float, network: bool = False) -> ExecResult: ...

    async def stop(self) -> None: ...


def clip(text: str, limit: int = 20_000) -> str:
    if len(text) <= limit:
        return text
    head = limit // 4
    return text[:head] + f"\n... [{len(text) - limit} chars elided] ...\n" + text[-(limit - head) :]
