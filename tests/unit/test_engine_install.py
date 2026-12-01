"""ACS's own engine surface: project config, `acs install`/`uninstall`, control plane, doctor."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest
from helpers import git

from acs.config import AcsConfig
from acs.control import Controller, build_control_server
from acs.installer import BEGIN, END, install, uninstall


def test_project_config_file_env_and_override_precedence(tmp_path, monkeypatch):
    (tmp_path / ".acs").mkdir()
    (tmp_path / ".acs" / "config.json").write_text(json.dumps({"_comment": "x", "max_depth": 5, "k_ambiguous": 2}))
    assert AcsConfig.for_repo(tmp_path).max_depth == 5
    monkeypatch.setenv("ACS_MAX_DEPTH", "4")
    cfg = AcsConfig.for_repo(tmp_path, k_ambiguous=4)
    assert (cfg.max_depth, cfg.k_ambiguous) == (4, 4)
    (tmp_path / ".acs" / "config.json").write_text(json.dumps({"no_such_setting": 1}))
    with pytest.raises(ValueError, match="unknown settings"):
        AcsConfig.for_repo(tmp_path)


def test_install_is_idempotent_merges_and_uninstalls_cleanly(calc_repo: Path):
    (calc_repo / "CLAUDE.md").write_text("# Project rules\n\nUse tabs.\n")
    (calc_repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}))
    rep = install(calc_repo, build_image=False)
    assert ".claude/commands/acs-run.md" in rep.written
    mcp = json.loads((calc_repo / ".mcp.json").read_text())
    assert set(mcp["mcpServers"]) == {"other", "acs"}
    assert mcp["mcpServers"]["acs"]["args"][:4] == ["-m", "acs.cli", "mcp", "serve"]
    assert mcp["mcpServers"]["acs"]["command"] == sys.executable
    settings = json.loads((calc_repo / ".claude" / "settings.json").read_text())
    assert settings["enabledMcpjsonServers"] == ["acs"]
    assert "Edit(.acs/policy.json)" in settings["permissions"]["deny"]  # agent cannot widen the opt-in (R-6.3)
    claude = (calc_repo / "CLAUDE.md").read_text()
    assert claude.startswith("# Project rules") and claude.count(BEGIN) == 1 and END in claude
    assert json.loads((calc_repo / ".acs" / "policy.json").read_text()) == {"allow_destructive": False,
                                                                            "allow_external": False}  # fmt: skip
    # re-install: no duplicates, user edits to a managed command are protected
    (calc_repo / ".claude" / "commands" / "acs-status.md").write_text("my custom status\n")
    rep2 = install(calc_repo, build_image=False)
    assert any("acs-status.md" in s for s in rep2.skipped)
    assert (calc_repo / "CLAUDE.md").read_text().count(BEGIN) == 1
    assert json.loads((calc_repo / ".claude" / "settings.json").read_text())["permissions"]["deny"].count(
        "Edit(.acs/policy.json)") == 1
    assert ".acs/" not in git(calc_repo, "status", "--porcelain")
    # uninstall: only ACS additions removed
    uninstall(calc_repo)
    assert json.loads((calc_repo / ".mcp.json").read_text()) == {"mcpServers": {"other": {"command": "x"}}}
    assert not (calc_repo / ".claude" / "settings.json").exists()
    assert (calc_repo / "CLAUDE.md").read_text() == "# Project rules\n\nUse tabs.\n"
    assert not (calc_repo / ".claude" / "commands" / "acs-run.md").exists()
    assert (calc_repo / ".claude" / "commands" / "acs-status.md").read_text() == "my custom status\n"
    assert (calc_repo / ".acs" / "policy.json").exists()


def _fake_spawn(script: str):
    def spawn(args, cwd, log_path):
        import subprocess

        log = log_path.open("ab")
        proc = subprocess.Popen([sys.executable, "-c", script, *args], cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
        log.close()
        spawn.calls.append(args)
        spawn.proc = proc
        return proc.pid

    spawn.calls = []
    return spawn


def test_controller_start_status_list_and_validation(calc_repo: Path):
    spawn = _fake_spawn("import sys; print('fake run', sys.argv[1:3])")
    ctl = Controller(calc_repo, spawn=spawn)
    handle = ctl.start_run("Fix add()")
    assert spawn.calls[0][:3] == ["run", "--goal", "Fix add()"] and "--run-id" in spawn.calls[0]
    spawn.proc.wait(timeout=30)
    st = ctl.status(handle.run_id)
    assert st.process == "exited" and st.status == "failed"  # never wrote run.json
    assert "fake run" in st.console_tail
    assert [r.run_id for r in ctl.list_runs().runs] == [handle.run_id]
    for bad in ("", "x" * 5000):
        with pytest.raises(ValueError):
            ctl.start_run(bad)
    for bad in ("../../etc", "a/b", ""):
        with pytest.raises(ValueError):
            ctl.status(bad)


def test_controller_reports_interrupted_runs_and_resumes(calc_repo: Path):
    from acs.store import RunInfo, RunStore

    spawn = _fake_spawn("pass")
    ctl = Controller(calc_repo, spawn=spawn)
    store = RunStore(calc_repo, "r-1")
    store.save_run(RunInfo(run_id="r-1", goal="g", repo=str(calc_repo), base_sha="abc", base_branch="main",
                           result_branch="acs/r-1/result"))  # fmt: skip
    (store.dir / "pid").write_text("999999")
    st = ctl.status("r-1")
    assert st.status == "interrupted" and st.review_hint == "acs resume r-1"
    ctl.resume_run("r-1")
    assert spawn.calls[-1][:2] == ["resume", "r-1"]
    spawn.proc.wait(timeout=30)
    store.update_run(status="DONE")
    with pytest.raises(ValueError, match="already finished"):
        ctl.resume_run("r-1")


@pytest.mark.req("R-4.0")
async def test_control_mcp_server_tools(calc_repo: Path):
    from mcp import Client

    spawn = _fake_spawn("pass")
    server = build_control_server(Controller(calc_repo, spawn=spawn))
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == {"acs_start_run", "acs_run_status", "acs_list_runs", "acs_resume_run", "acs_doctor"}
        assert tools["acs_run_status"].annotations.read_only_hint is True
        # opt-in can never be passed through the tool surface (R-6.3)
        assert set(tools["acs_start_run"].input_schema["properties"]) == {"goal"}
        res = await client.call_tool("acs_start_run", {"goal": "Fix add()"})
        assert not res.is_error
        run_id = res.structured_content["run_id"]
        spawn.proc.wait(timeout=30)
        time.sleep(0.1)
        listed = await client.call_tool("acs_list_runs", {})
        assert listed.structured_content["runs"][0]["run_id"] == run_id
        doc = await client.call_tool("acs_doctor", {})
        assert "checks" in doc.structured_content
        bad = await client.call_tool("acs_run_status", {"run_id": "../x"})
        assert bad.is_error


def test_doctor_reports_prerequisites(calc_repo: Path, tmp_path: Path):
    from acs.doctor import ready, run_checks

    checks = {c.name: c for c in run_checks(calc_repo)}
    assert checks["python"].ok and checks["git"].ok and checks["project repo"].ok
    assert checks["project install"].required is False and checks["langfuse"].required is False
    not_repo = {c.name: c for c in run_checks(tmp_path)}
    assert not not_repo["project repo"].ok and not ready(list(not_repo.values()))
