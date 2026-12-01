"""E2B sandbox adapter - opt-in production sandbox (R-4.5, D-3).

Firecracker microVMs, cloud or self-hosted (point ``E2B_DOMAIN`` at an E2B Runtime / Embed install).
Each VERIFY uploads the worktree snapshot (excluding ``.git``) and runs the command with internet access
disabled unless the command was opted in as ``external`` (R-6.3).
"""

from __future__ import annotations

import os
from pathlib import Path

from acs.runtime.sandbox.base import ExecResult, clip

_SKIP_DIRS = {".git", ".acs", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", "node_modules", ".venv"}
_MAX_UPLOAD_BYTES = 50 * 1024 * 1024


class E2BSandbox:
    name = "e2b"
    isolated = True

    def __init__(self, template: str | None = None, timeout: int = 900):
        self.template = template
        self.timeout = timeout
        self._sbx = None
        self._sbx_net = None

    async def start(self, mount_root: Path) -> None:
        if not os.environ.get("E2B_API_KEY"):
            raise RuntimeError("E2B_API_KEY is not set (required for the e2b sandbox)")
        try:
            import e2b  # noqa: F401
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("install the 'e2b' extra: pip install 'acs-artifact[e2b]'") from exc
        self.mount_root = mount_root

    async def _sandbox(self, network: bool):
        from e2b import AsyncSandbox

        attr = "_sbx_net" if network else "_sbx"
        sbx = getattr(self, attr)
        if sbx is None:
            kwargs = {"timeout": self.timeout, "allow_internet_access": network}
            if self.template:
                kwargs["template"] = self.template
            sbx = await AsyncSandbox.create(**kwargs)
            setattr(self, attr, sbx)
        return sbx

    def _collect(self, root: Path) -> list[dict]:
        files, total = [], 0
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root)
            if any(part in _SKIP_DIRS for part in rel.parts) or not path.is_file() or path.is_symlink():
                continue
            data = path.read_bytes()
            total += len(data)
            if total > _MAX_UPLOAD_BYTES:
                raise RuntimeError("worktree too large for E2B upload (>50MB)")
            files.append({"path": f"/home/user/work/{rel.as_posix()}", "data": data})
        return files

    async def run(self, command: str, cwd: Path, timeout: float, network: bool = False) -> ExecResult:
        sbx = await self._sandbox(network)
        await sbx.commands.run("rm -rf /home/user/work && mkdir -p /home/user/work", timeout=60)
        files = self._collect(cwd)
        if files:
            await sbx.files.write_files(files)
        try:
            res = await sbx.commands.run(command, cwd="/home/user/work", timeout=timeout)
            return ExecResult(res.exit_code, clip((res.stdout or "") + (res.stderr or "")))
        except Exception as exc:  # noqa: BLE001 - CommandExitException carries exit_code/stdout/stderr
            code = getattr(exc, "exit_code", 1)
            out = (getattr(exc, "stdout", "") or "") + (getattr(exc, "stderr", "") or "") or str(exc)
            return ExecResult(code if isinstance(code, int) else 1, clip(out), timed_out="timeout" in str(exc).lower())

    async def stop(self) -> None:
        for attr in ("_sbx", "_sbx_net"):
            sbx = getattr(self, attr)
            if sbx is not None:
                try:
                    await sbx.kill()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
