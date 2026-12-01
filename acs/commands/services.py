"""Per-run services shared by the command tools (no LLM here - tools are the grounded side-effect layer)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path

from acs.config import AcsConfig, OptInPolicy
from acs.observability.tracer import Tracer
from acs.runtime.rubric.base import RubricRunner
from acs.runtime.sandbox.base import Sandbox
from acs.runtime.worktree import WorktreeManager
from acs.store import RunStore


@dataclass
class Services:
    repo: Path
    run_id: str
    goal: str
    config: AcsConfig
    policy: OptInPolicy
    store: RunStore
    worktrees: WorktreeManager
    sandbox: Sandbox
    rubric: RubricRunner
    tracer: Tracer
    started: float = field(default_factory=time.monotonic)
    _sandbox_started: bool = False
    _sandbox_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def ensure_sandbox(self) -> Sandbox:
        async with self._sandbox_lock:
            if not self._sandbox_started:
                await self.sandbox.start(self.worktrees.root)
                self._sandbox_started = True
        return self.sandbox

    async def close(self) -> None:
        if self._sandbox_started:
            await self.sandbox.stop()
            self._sandbox_started = False

    def over_budget(self) -> bool:
        return time.monotonic() - self.started > self.config.max_wall_seconds

    def read_root(self) -> Path:
        return self.worktrees.result_worktree if self.worktrees.result_worktree.exists() else self.repo
