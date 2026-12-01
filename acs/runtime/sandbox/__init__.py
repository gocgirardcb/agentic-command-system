"""Sandbox adapters (D-3): SWE-ReX Docker (default), E2B (opt-in), local test double."""

from __future__ import annotations

from acs.config import AcsConfig
from acs.runtime.sandbox.base import ExecResult, Sandbox


def make_sandbox(config: AcsConfig) -> Sandbox:
    if config.sandbox == "swerex":
        from acs.runtime.sandbox.swerex import SweRexSandbox

        return SweRexSandbox(config.sandbox_image)
    if config.sandbox == "e2b":
        from acs.runtime.sandbox.e2b import E2BSandbox

        return E2BSandbox()
    if not config.allow_unsafe_local_sandbox:
        raise RuntimeError(
            "sandbox='local' is an unisolated test double; set ACS_ALLOW_UNSAFE_LOCAL_SANDBOX=1 to use it"
        )
    from acs.runtime.sandbox.local import LocalTestDoubleSandbox

    return LocalTestDoubleSandbox()


__all__ = ["ExecResult", "Sandbox", "make_sandbox"]
