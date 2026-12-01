"""SWE-ReX sandbox adapter - default production sandbox (R-4.5, R-7.2, D-3).

Runs ``swerex-remote`` inside a Docker container and drives it through SWE-ReX's ``RemoteRuntime``.
Hardening beyond SWE-ReX's stock ``DockerDeployment`` (RESEARCH §4.2):

* the container joins an ``--internal`` Docker network: no egress, but the host can reach the runtime on
  the container IP (stock SWE-ReX publishes a port, which requires a bridge network with egress)
* the image is pre-built from wheels downloaded on the host (``acs sandbox build-image``), so container
  start-up needs no network at all (stock SWE-ReX pip-installs itself at start-up)
* only the run's worktree root is bind-mounted (same absolute path, so cwd values match)
* memory / pid / cpu limits; runs as the invoking uid:gid on POSIX
* opted-in ``external`` commands (R-6.3) temporarily attach the default bridge network
"""

from __future__ import annotations

import asyncio
import os
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

from acs.runtime.sandbox.base import ExecResult, clip

INTERNAL_NETWORK = "acs-sandbox-internal"


class SandboxUnavailable(RuntimeError):
    pass


def _docker(args: list[str], check: bool = True, timeout: float = 600) -> str:
    proc = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, check=False)
    if check and proc.returncode != 0:
        raise SandboxUnavailable(f"docker {' '.join(args[:3])} failed: {(proc.stderr or proc.stdout).strip()}")
    return proc.stdout.strip()


def docker_available() -> bool:
    try:
        _docker(["info", "--format", "{{.ServerVersion}}"], timeout=20)
        return True
    except (SandboxUnavailable, FileNotFoundError, subprocess.TimeoutExpired):
        return False


def image_exists(image: str) -> bool:
    try:
        _docker(["image", "inspect", image], timeout=30)
        return True
    except SandboxUnavailable:
        return False


def build_image(image: str, base_image: str, packages: list[str], python_version: str = "3.12") -> None:
    """Build the sandbox image offline: download wheels on the host, install them with ``--no-index``."""
    import platform
    import sys

    arch = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}.get(
        platform.machine().lower(), "x86_64"
    )
    reqs = ["swe-rex", "aiohttp", *packages]
    with tempfile.TemporaryDirectory(prefix="acs-img-") as tmp:
        wheels = Path(tmp) / "wheels"
        wheels.mkdir()
        cmd = [
            sys.executable, "-m", "pip", "download", "-q", "--only-binary=:all:",
            "--platform", f"manylinux2014_{arch}", "--platform", f"manylinux_2_28_{arch}",
            "--python-version", python_version, "--implementation", "cp", "-d", str(wheels), *reqs,
        ]  # fmt: skip
        subprocess.run(cmd, check=True)
        (Path(tmp) / "Dockerfile").write_text(
            f"FROM {base_image}\n"
            "COPY wheels /tmp/wheels\n"
            f"RUN pip install --no-cache-dir --no-index --find-links /tmp/wheels {' '.join(reqs)} && rm -rf /tmp/wheels\n"
            "WORKDIR /workspace\n",
            encoding="utf-8",
        )
        subprocess.run(["docker", "build", "-q", "-t", image, tmp], check=True)


class SweRexSandbox:
    name = "swe-rex-docker"
    isolated = True

    def __init__(self, image: str, memory: str = "2g", pids: int = 512, cpus: str = "2"):
        self.image = image
        self.memory = memory
        self.pids = pids
        self.cpus = cpus
        self.container: str | None = None
        self.runtime = None
        self._lock = asyncio.Lock()

    async def start(self, mount_root: Path) -> None:
        try:
            from swerex.runtime.config import RemoteRuntimeConfig
            from swerex.runtime.remote import RemoteRuntime
        except ImportError as exc:  # pragma: no cover - depends on extras
            raise SandboxUnavailable("install the 'swerex' extra: pip install 'acs-artifact[swerex]'") from exc
        if not docker_available():
            raise SandboxUnavailable("Docker daemon is not reachable")
        if not image_exists(self.image):
            raise SandboxUnavailable(f"sandbox image {self.image!r} missing - run `acs sandbox build-image` first")
        if not _docker(["network", "ls", "-q", "--filter", f"name=^{INTERNAL_NETWORK}$"], timeout=30):
            _docker(["network", "create", "--internal", INTERNAL_NETWORK], timeout=30)
        mount_root.mkdir(parents=True, exist_ok=True)
        token = secrets.token_urlsafe(24)
        user = [f"--user={os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") and os.getuid() != 0 else []
        root = str(mount_root.resolve())
        self.container = _docker(
            [
                "run", "-d", "--rm", "--network", INTERNAL_NETWORK,
                "--memory", self.memory, "--pids-limit", str(self.pids), "--cpus", self.cpus,
                "--security-opt", "no-new-privileges", "--cap-drop", "ALL",
                "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "HOME=/tmp",
                "-v", f"{root}:{root}:rw", *user,
                self.image, "swerex-remote", "--auth-token", token,
            ],
            timeout=120,
        )  # fmt: skip
        ip = _docker(
            ["inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", self.container]
        ).split()[0]
        self.runtime = RemoteRuntime.from_config(RemoteRuntimeConfig(host=f"http://{ip}", port=8000, auth_token=token))
        deadline = time.monotonic() + 60
        while True:
            try:
                if (await self.runtime.is_alive(timeout=2)).is_alive:
                    return
            except Exception:  # noqa: BLE001 - runtime not up yet
                pass
            if time.monotonic() > deadline:
                await self.stop()
                raise SandboxUnavailable("swerex-remote did not become alive within 60s")
            await asyncio.sleep(0.3)

    async def run(self, command: str, cwd: Path, timeout: float, network: bool = False) -> ExecResult:
        from swerex.runtime.abstract import Command

        if self.runtime is None or self.container is None:
            raise SandboxUnavailable("sandbox not started")
        async with self._lock:
            if network:
                _docker(["network", "connect", "bridge", self.container], check=False, timeout=30)
            try:
                resp = await self.runtime.execute(
                    Command(
                        command=command,
                        shell=True,
                        cwd=str(cwd.resolve()),
                        timeout=timeout,
                        check=False,
                        merge_output_streams=True,
                    )
                )
                out = (resp.stdout or "") + (resp.stderr or "")
                return ExecResult(resp.exit_code if resp.exit_code is not None else 1, clip(out))
            except Exception as exc:  # noqa: BLE001 - timeouts surface as runtime errors
                msg = str(exc)
                timed_out = "timeout" in msg.lower()
                return ExecResult(124 if timed_out else 1, clip(f"sandbox error: {msg}"), timed_out=timed_out)
            finally:
                if network:
                    _docker(["network", "disconnect", "bridge", self.container], check=False, timeout=30)

    async def stop(self) -> None:
        if self.runtime is not None:
            try:
                await self.runtime.close()
            except Exception:  # noqa: BLE001
                pass
        if self.container:
            _docker(["rm", "-f", self.container], check=False, timeout=60)
        self.container = None
        self.runtime = None
