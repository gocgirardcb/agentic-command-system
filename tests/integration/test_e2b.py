"""E2B adapter contract test - runs only with ACS_E2B_TESTS=1 and configured E2B access (R-4.5, D-3)."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2b


@pytest.mark.req("R-4.5")
async def test_e2b_sandbox_runs_checks_without_internet(tmp_path):
    pytest.importorskip("e2b")
    from acs.runtime.sandbox.e2b import E2BSandbox

    (tmp_path / "test_a.py").write_text("def test_a():\n    assert True\n")
    sbx = E2BSandbox()
    await sbx.start(tmp_path)
    try:
        ok = await sbx.run("python -m pip install -q pytest >/dev/null 2>&1; python -m pytest -q", tmp_path, 300,
                           network=True)  # fmt: skip
        assert ok.exit_code == 0
        net = await sbx.run("python -c \"import socket; socket.create_connection(('1.1.1.1', 443), timeout=3)\"",
                            tmp_path, 60)  # fmt: skip
        assert net.exit_code != 0
    finally:
        await sbx.stop()
