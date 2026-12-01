"""Local subprocess runner - **test double only** (PLAN D-3).

It provides timeouts, a scrubbed environment and process-group kill, but no filesystem, network or resource
isolation, so it does NOT satisfy R-4.5 on its own. Enabled only with ``ACS_ALLOW_UNSAFE_LOCAL_SANDBOX=1``.
"""

from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path

from acs.runtime.sandbox.base import SCRUBBED_ENV_KEYS, ExecResult, clip


class LocalTestDoubleSandbox:
    name = "local-test-double"
    isolated = False

    async def start(self, mount_root: Path) -> None:
        self.mount_root = mount_root

    async def run(self, command: str, cwd: Path, timeout: float, network: bool = False) -> ExecResult:
        env = {k: os.environ[k] for k in SCRUBBED_ENV_KEYS if k in os.environ}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=str(cwd),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
            return ExecResult(124, f"timed out after {timeout}s", timed_out=True)
        return ExecResult(proc.returncode or 0, clip(out.decode("utf-8", "replace")))

    async def stop(self) -> None:
        return None
