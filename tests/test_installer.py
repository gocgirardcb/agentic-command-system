from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
UCCS_CLI = REPO_ROOT / "tools" / "uccs.py"


def run_uccs(*args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    # Ensure tests running inside a Claude Code host shell don't inherit live session markers unless tested explicitly
    for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_AGENT_ID"):
        env.pop(k, None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(UCCS_CLI), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class TestInstaller:
    def test_removed_super_track_and_pack_rejected(self, tmp_path: Path) -> None:
        target = tmp_path / "no-super"
        r_track = run_uccs("install", "--track", "super", str(target))
        assert r_track.returncode != 0
        r_pack = run_uccs("install", "--track", "pipeline", "--pack", "super", str(target))
        assert r_pack.returncode != 0
        assert not target.exists()

    def test_lean_install_and_overwrite_guards(self, tmp_path: Path) -> None:
        target = tmp_path / "lean-proj"
        res = run_uccs("install", "--track", "lean", "--with-settings", "--with-hooks", str(target))
        assert res.returncode == 0, res.stderr

        assert (target / "CLAUDE.md").is_file()
        assert (target / "UCCS-Framework.md").is_file()
        assert not (target / "UCCS-Super.md").exists()
        assert (target / ".claude" / "settings.json").is_file()
        assert (target / ".claude" / "settings.example.json").is_file()
        assert not (target / ".claude" / "settings.super.json").exists()
        assert (target / ".claude" / "hooks" / "pc-guard.py").is_file()
        assert (target / ".claude" / "hooks" / "pc-guard.ps1").is_file()
        assert (target / ".claude" / "hooks" / "pc-policy.json").is_file()

        settings = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8"))
        assert settings["model"] == "fable"
        assert settings["effortLevel"] == "medium"
        assert settings["env"]["ANTHROPIC_DEFAULT_FABLE_MODEL"] == "claude-fable-5-2"
        assert settings["env"]["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "claude-opus-5-5"
        assert settings["env"]["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "claude-sonnet-5-5"
        assert settings["env"]["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "claude-haiku-5-5"
        pre_hooks = settings["hooks"]["PreToolUse"]
        assert any(h.get("matcher") == ".*" for h in pre_hooks)
        expected_guard = "pc-guard.ps1" if os.name == "nt" else "pc-guard.py"
        assert expected_guard in json.dumps(pre_hooks)

        installed_agents = list((target / ".claude" / "agents").glob("uccs-*.md"))
        assert len(installed_agents) == 11
        assert (target / ".claude" / "agents" / "uccs-researcher.md").is_file()
        for af in installed_agents:
            af_txt = af.read_text(encoding="utf-8")
            af_fm = af_txt.split("\n---\n", 1)[0]
            assert any(f"model: {tier}" in af_fm for tier in ("opus", "sonnet", "haiku"))
            assert "model: fable" not in af_fm
            assert ("effort: high" in af_fm) or ("effort: medium" in af_fm)
        assert len(list((target / ".claude" / "commands").glob("uccs-*.md"))) == 18
        assert (target / ".claude" / "commands" / "uccs-research.md").is_file()

        # Re-installing Lean prunes stale legacy agents (e.g. uccs-coder-low.md from v2.8.x)
        stale_low = target / ".claude" / "agents" / "uccs-coder-low.md"
        stale_low.write_text("# legacy\n", encoding="utf-8")
        res_upgrade = run_uccs("install", "--track", "lean", str(target))
        assert res_upgrade.returncode == 0, res_upgrade.stderr
        assert not stale_low.exists()
        assert (target / ".claude" / "agents" / "uccs-patcher.md").is_file()
        assert (target / ".claude" / "agents" / "uccs-tester.md").is_file()
        assert (target / ".claude" / "agents" / "uccs-researcher.md").is_file()
        assert (target / ".claude" / "commands" / "uccs-test.md").is_file()
        assert (target / ".claude" / "commands" / "uccs-research.md").is_file()

        # Refuses to install pipeline track on top of lean without --force
        assert run_uccs("install", "--track", "pipeline", "--pack", "build", str(target)).returncode != 0

        # Refuses to clobber unmanaged CLAUDE.md without --force
        unmanaged = tmp_path / "existing-proj"
        unmanaged.mkdir()
        (unmanaged / "CLAUDE.md").write_text("# Custom Team Rules\n", encoding="utf-8")
        blocked = run_uccs("install", "--track", "lean", str(unmanaged))
        assert blocked.returncode != 0
        assert "Custom Team Rules" in (unmanaged / "CLAUDE.md").read_text(encoding="utf-8")

        forced = run_uccs("install", "--track", "lean", "--force", str(unmanaged))
        assert forced.returncode == 0

        # In-place self-install (fw_root == target) succeeds without SameFileError / WinError 32
        fw_copy = tmp_path / "fw-self"
        shutil.copytree(REPO_ROOT / "tools", fw_copy / "tools")
        shutil.copytree(
            REPO_ROOT / ".claude",
            fw_copy / ".claude",
            ignore=shutil.ignore_patterns("settings.json", "settings.local.json", "hooks"),
        )
        for rel_file in ("CLAUDE.md", "UCCS-Framework.md"):
            shutil.copy2(REPO_ROOT / rel_file, fw_copy / rel_file)
        self_cli = fw_copy / "tools" / "uccs.py"
        self_res = subprocess.run(
            [sys.executable, str(self_cli), "install", "--track", "lean", "--with-settings", "--with-hooks", str(fw_copy)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert self_res.returncode == 0, self_res.stderr
        assert (fw_copy / ".claude" / "settings.json").is_file()
        assert (fw_copy / ".claude" / "hooks" / "pc-guard.py").is_file()
        assert (fw_copy / ".claude" / "hooks" / "pc-policy.json").is_file()

    def test_pc_policy_cli_management_and_red_vault_rejection(self, tmp_path: Path) -> None:
        proj = tmp_path / "pc-proj"
        home = tmp_path / "home"
        dl = home / "Downloads"
        exports = home / "Exports"
        proj.mkdir()
        dl.mkdir(parents=True)
        exports.mkdir(parents=True)

        # Granting safe folders succeeds and canonicalizes paths
        r1 = run_uccs("pc-policy", "allow-read", "~/Downloads", "--project", str(proj), "--home", str(home))
        assert r1.returncode == 0, r1.stderr
        r2 = run_uccs("pc-policy", "allow-write", str(exports), "--project", str(proj), "--home", str(home))
        assert r2.returncode == 0, r2.stderr
        r3 = run_uccs("pc-policy", "set", "--gui", "on", "--app-launch", "on", "--project", str(proj), "--home", str(home))
        assert r3.returncode == 0, r3.stderr

        state = json.loads(r3.stdout)
        assert str(dl.resolve()) in state["allow_read"]
        assert str(exports.resolve()) in state["allow_write"]
        assert state["allow_gui"] is True
        assert state["allow_app_launch"] is True

        # Rejects Red-Zone vaults, home root (~), parent-of-HOME (S6), filesystem root (/), and OS system directories (/etc)
        for forbidden in ("~/.ssh", "~/.aws", "/", "~", str(home.parent), "/etc", str(proj / ".env")):
            bad = run_uccs("pc-policy", "allow-read", forbidden, "--project", str(proj), "--home", str(home))
            assert bad.returncode == 2, f"Expected pc-policy rejection for {forbidden}"

        # S3: Blocks self-widening pc-policy mutations when CLAUDECODE / CLAUDE_CODE_ENTRYPOINT / CLAUDE_AGENT_ID is set
        for marker_var in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_AGENT_ID"):
            tamper = run_uccs(
                "pc-policy",
                "allow-read",
                "~/Downloads",
                "--project",
                str(proj),
                "--home",
                str(home),
                extra_env={marker_var: "1"},
            )
            assert tamper.returncode == 2, f"Expected {marker_var} tamper block"
            status_ok = run_uccs(
                "pc-policy",
                "status",
                "--project",
                str(proj),
                "--home",
                str(home),
                extra_env={marker_var: "1"},
            )
            assert status_ok.returncode == 0

        # Revoke & reset restore locked-down defaults
        rev = run_uccs("pc-policy", "revoke", "~/Downloads", "--project", str(proj), "--home", str(home))
        assert rev.returncode == 0 and json.loads(rev.stdout)["allow_read"] == []

        rst = run_uccs("pc-policy", "reset", "--project", str(proj), "--home", str(home))
        assert rst.returncode == 0
        reset_state = json.loads(rst.stdout)
        assert reset_state["allow_write"] == [] and reset_state["allow_gui"] is False

    def test_pipeline_packs_install_with_hooks_posix_and_windows(self, tmp_path: Path) -> None:
        expected_counts = {
            "build": 8,
            "review-refactor": 1,
            "tailscale-desktop": 12,
            "tailscale-plan": 1,
        }
        for pack, count in expected_counts.items():
            for target_os in ("posix", "windows"):
                proj = tmp_path / f"{pack}-{target_os}"
                res = run_uccs(
                    "install",
                    "--track",
                    "pipeline",
                    "--pack",
                    pack,
                    "--with-hooks",
                    "--os",
                    target_os,
                    str(proj),
                )
                assert res.returncode == 0, f"{pack} ({target_os}) failed: {res.stderr}"

                assert (proj / "docs" / "uccs" / "UCCS-CORE.md").is_file()
                assert (proj / "docs" / "uccs" / "uccs-pipeline.md").is_file()
                assert (proj / "docs" / "uccs" / "tools" / "uccs.py").is_file()
                assert (proj / ".claude" / "hooks" / "pc-guard.py").is_file()
                assert (proj / ".claude" / "hooks" / "pc-guard.ps1").is_file()
                assert (proj / ".claude" / "hooks" / "pc-policy.json").is_file()
                assert (proj / ".claude" / "hooks" / "lane-path-guard.py").is_file()
                assert (proj / ".claude" / "hooks" / "check-handoff.py").is_file()
                assert (proj / ".claude" / "hooks" / "lane-paths.json").is_file()
                assert (proj / ".claude" / "settings.json").is_file()
                assert (proj / ".claude" / "settings.example.json").is_file()
                assert not (proj / ".claude" / "settings.super.json").exists()
                pipe_settings = json.loads((proj / ".claude" / "settings.json").read_text(encoding="utf-8"))
                assert any(h.get("matcher") == ".*" for h in pipe_settings["hooks"]["PreToolUse"])

                claude_md = (proj / "CLAUDE.md").read_text(encoding="utf-8")
                assert not claude_md.startswith("---"), "Root CLAUDE.md must remain frontmatter-free"

                agents = list((proj / ".claude" / "agents").glob("*.md"))
                assert len(agents) == count
                if pack == "build":
                    researcher_file = proj / ".claude" / "agents" / "researcher.md"
                    assert researcher_file.is_file()
                    res_fm = researcher_file.read_text(encoding="utf-8").split("\n---\n", 1)[0]
                    assert "Stop:" in res_fm and "check-handoff" in res_fm

                for agent_file in agents:
                    txt = agent_file.read_text(encoding="utf-8")
                    assert txt.startswith("---\n")
                    end_fm = txt.find("\n---\n", 4)
                    assert end_fm != -1
                    fm = txt[4:end_fm]
                    if agent_file.stem == "uccs-orchestrator":
                        assert "model: fable" in fm and "effort: medium" in fm
                        assert "hooks:" not in fm
                    else:
                        assert any(f"model: {tier}" in fm for tier in ("opus", "sonnet", "haiku")), (
                            f"Missing 3-tier subagent alias in {agent_file}"
                        )
                        assert "model: fable" not in fm, f"Specialist {agent_file} must never use fable"
                        assert ("effort: high" in fm) or ("effort: medium" in fm), f"Missing effort in {agent_file}"
                        assert fm.count("hooks:") >= 1
                        top_hooks = [ln for ln in fm.splitlines() if ln.startswith("hooks:")]
                        assert len(top_hooks) == 1
                        if agent_file.stem in ("qa-engineer", "release-engineer", "uccs-plan-designer"):
                            assert "PreToolUse:" in fm
                            assert "lane-path-guard" in fm
                        assert "Stop:" in fm
                        assert "check-handoff" in fm
