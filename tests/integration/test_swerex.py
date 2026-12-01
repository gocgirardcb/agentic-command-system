"""SWE-ReX Docker sandbox: real container, internal network, offline image (R-1.3, R-4.5, R-7.2)."""

from __future__ import annotations

import pytest
from helpers import PYTEST, Script, acs_config, branch_out, cand, critic_verdict, dag_out, edit_block, git, node, step

from acs import engine
from acs.config import AcsConfig, OptInPolicy
from acs.reasoning.reasoner import ReasonerRubricRunner
from acs.runtime.sandbox.swerex import SweRexSandbox, build_image, image_exists

pytestmark = pytest.mark.docker
IMAGE = AcsConfig().sandbox_image


@pytest.fixture(scope="module")
def sandbox_image():
    cfg = AcsConfig()
    if not image_exists(IMAGE):
        build_image(IMAGE, cfg.sandbox_base_image, cfg.sandbox_packages)
    return IMAGE


@pytest.mark.req("R-1.3", "R-4.5", "R-7.2")
async def test_swerex_sandbox_runs_checks_without_network(sandbox_image, tmp_path):
    root = tmp_path / "wt"
    (root / "proj").mkdir(parents=True)
    (root / "proj" / "test_a.py").write_text("def test_a():\n    assert 1 + 1 == 2\n")
    sbx = SweRexSandbox(sandbox_image)
    await sbx.start(root)
    try:
        ok = await sbx.run("python -m pytest -q -p no:cacheprovider", root / "proj", timeout=60)
        assert ok.exit_code == 0 and "1 passed" in ok.output
        fail = await sbx.run("python -c 'import sys; sys.exit(3)'", root / "proj", timeout=30)
        assert fail.exit_code == 3
        net = await sbx.run(
            "python -c \"import socket; socket.create_connection(('1.1.1.1', 443), timeout=3)\"", root, timeout=30
        )
        assert net.exit_code != 0  # internal docker network: no egress
        outside = await sbx.run("ls /root/.ssh 2>&1; ls /home 2>&1; cat /etc/hostname", root, timeout=30)
        assert str(tmp_path.parent) not in outside.output
        slow = await sbx.run("sleep 30", root, timeout=2)
        assert slow.exit_code != 0
    finally:
        await sbx.stop()
    assert sbx.container is None


@pytest.mark.req("R-0.4", "R-1.3", "R-4.5", "R-7.2")
async def test_full_run_with_swerex_sandbox(sandbox_image, calc_repo):
    cfg = acs_config(sandbox="swerex", sandbox_image=sandbox_image)
    script = Script(
        planner=[dag_out(node("E1", "Fix add()", [PYTEST], targets=["calc.py"]))],
        brancher=[branch_out(cand("Use plus", "plus", 0.9))],
        builder=[step("edit", edits=edit_block("calc.py", "    return a - b", "    return a + b")), step("finish")],
        critic=[critic_verdict(True)],
    )
    reasoner = script.reasoner(cfg)
    engine.preflight(calc_repo, cfg)
    out = await engine.run("Fix add()", calc_repo, config=cfg, policy=OptInPolicy(), reasoner=reasoner,
                           rubric=ReasonerRubricRunner(reasoner))  # fmt: skip
    assert out.status == "DONE", out.log
    assert "return a + b" in git(calc_repo, "show", f"{out.result_branch}:calc.py")
