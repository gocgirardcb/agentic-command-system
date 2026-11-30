from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
UCCS_CLI = REPO_ROOT / "tools" / "uccs.py"

ENV_MARKERS = (
    "ANTIGRAVITY_CSRF_TOKEN",
    "ANTIGRAVITY_LS_ADDRESS",
    "ANTIGRAVITY_AGENT",
    "GEMINI_CLI",
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_AGENT_ID",
)


def run_uccs(*args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for k in ENV_MARKERS:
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
    def test_lean_workspace_and_plugin_install_and_overwrite_guards(self, tmp_path: Path) -> None:
        target = tmp_path / "lean-proj"
        res = run_uccs("install", "--track", "lean", "--with-hooks", str(target))
        assert res.returncode == 0, res.stderr

        assert (target / "GEMINI.md").is_file()
        assert len((target / "GEMINI.md").read_bytes()) < 24000
        assert not (target / "GEMINI.md").read_text(encoding="utf-8").startswith("---")
        assert (target / "UCCS-Framework.md").is_file()
        assert (target / ".agents" / "hooks.json").is_file()
        assert (target / ".agents" / "hooks" / "pc-guard.py").is_file()
        assert (target / ".agents" / "hooks" / "pc-guard.ps1").is_file()
        assert (target / ".agents" / "hooks" / "pc-policy.json").is_file()

        hooks_cfg = json.loads((target / ".agents" / "hooks.json").read_text(encoding="utf-8"))
        assert hooks_cfg["uccs-pc-guard"]["PreToolUse"][0]["matcher"] == "*"

        # 8 isolation-critical Lean subagents + 10 progressive skills
        installed_agents = list((target / ".agents" / "agents").glob("uccs-*.md"))
        assert len(installed_agents) == 8
        assert {p.stem for p in installed_agents} == {
            "uccs-researcher",
            "uccs-coder",
            "uccs-tester",
            "uccs-reviewer",
            "uccs-security",
            "uccs-debugger",
            "uccs-skill-builder",
            "uccs-done-check",
        }
        assert (target / ".agents" / "agents" / "uccs-researcher.md").is_file()
        installed_skills = [d.name for d in (target / ".agents" / "skills").iterdir() if (d / "SKILL.md").is_file()]
        assert len(installed_skills) == 10
        assert "uccs-test" in installed_skills
        assert "uccs-research" in installed_skills
        assert (target / ".agents" / "skills" / "uccs-research" / "SKILL.md").is_file()

        # Re-installing Lean prunes stale legacy agents (e.g., uccs-coder-low.md)
        stale_low = target / ".agents" / "agents" / "uccs-coder-low.md"
        stale_low.write_text("# legacy\n", encoding="utf-8")
        res_upgrade = run_uccs("install", "--track", "lean", str(target))
        assert res_upgrade.returncode == 0, res_upgrade.stderr
        assert not stale_low.exists()
        assert (target / ".agents" / "agents" / "uccs-tester.md").is_file()
        assert (target / ".agents" / "agents" / "uccs-researcher.md").is_file()
        assert (target / ".agents" / "skills" / "uccs-test" / "SKILL.md").is_file()
        assert (target / ".agents" / "skills" / "uccs-research" / "SKILL.md").is_file()

        # `--as-plugin` bundle packaging places `plugin.json` and `hooks.json` directly at plugin root
        plug_target = tmp_path / "lean-plugin-proj"
        res_plug = run_uccs("install", "--track", "lean", "--as-plugin", "--with-hooks", str(plug_target))
        assert res_plug.returncode == 0, res_plug.stderr
        plug_root = plug_target / ".agents" / "plugins" / "uccs"
        assert (plug_root / "plugin.json").is_file()
        assert (plug_root / "hooks.json").is_file()
        assert (plug_root / "rules" / "AGENTS.md").is_file()
        assert not (plug_root / "rules" / "AGENTS.md").read_text(encoding="utf-8").startswith("---")
        assert len(list((plug_root / "agents").glob("uccs-*.md"))) == 8
        assert (plug_root / "agents" / "uccs-researcher.md").is_file()
        assert len([d for d in (plug_root / "skills").iterdir() if (d / "SKILL.md").is_file()]) == 10
        assert (plug_root / "skills" / "uccs-research" / "SKILL.md").is_file()

        # Refuses to install pipeline track over lean without --force
        assert run_uccs("install", "--track", "pipeline", "--pack", "build", str(target)).returncode != 0

        # Refuses to clobber unmanaged GEMINI.md without --force
        unmanaged = tmp_path / "existing-proj"
        unmanaged.mkdir()
        (unmanaged / "GEMINI.md").write_text("# Custom Team Rules\n", encoding="utf-8")
        blocked = run_uccs("install", "--track", "lean", str(unmanaged))
        assert blocked.returncode != 0
        assert "Custom Team Rules" in (unmanaged / "GEMINI.md").read_text(encoding="utf-8")

        forced = run_uccs("install", "--track", "lean", "--force", str(unmanaged))
        assert forced.returncode == 0

        # In-place self-install succeeds cleanly
        fw_copy = tmp_path / "fw-self"
        shutil.copytree(REPO_ROOT / "tools", fw_copy / "tools")
        shutil.copytree(
            REPO_ROOT / ".agents",
            fw_copy / ".agents",
            ignore=shutil.ignore_patterns("hooks.json", "hooks", "plugins"),
        )
        for rel_file in ("GEMINI.md", "UCCS-Framework.md"):
            shutil.copy2(REPO_ROOT / rel_file, fw_copy / rel_file)
        self_cli = fw_copy / "tools" / "uccs.py"
        self_res = subprocess.run(
            [sys.executable, str(self_cli), "install", "--track", "lean", "--with-hooks", str(fw_copy)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert self_res.returncode == 0, self_res.stderr
        assert (fw_copy / ".agents" / "hooks.json").is_file()

    def test_pc_policy_cli_management_and_antigravity_tamper_block(self, tmp_path: Path) -> None:
        proj = tmp_path / "pc-proj"
        home = tmp_path / "home"
        dl = home / "Downloads"
        exports = home / "Exports"
        proj.mkdir()
        dl.mkdir(parents=True)
        exports.mkdir(parents=True)

        r1 = run_uccs("pc-policy", "allow-read", "~/Downloads", "--project", str(proj), "--home", str(home))
        assert r1.returncode == 0, r1.stderr
        r2 = run_uccs("pc-policy", "allow-write", str(exports), "--project", str(proj), "--home", str(home))
        assert r2.returncode == 0, r2.stderr
        r3 = run_uccs("pc-policy", "set", "--gui", "on", "--app-launch", "on", "--project", str(proj), "--home", str(home))
        assert r3.returncode == 0, r3.stderr

        state = json.loads(r3.stdout)
        assert str(dl.resolve()) in state["allow_read"]
        assert str(exports.resolve()) in state["allow_write"]
        assert (proj / ".agents" / "hooks" / "pc-policy.json").is_file()

        # Rejects Red-Zone vaults, home root (~), parent-of-HOME, filesystem root (/), and .env
        for forbidden in ("~/.ssh", "~/.aws", "/", "~", str(home.parent), "/etc", str(proj / ".env")):
            bad = run_uccs("pc-policy", "allow-read", forbidden, "--project", str(proj), "--home", str(home))
            assert bad.returncode == 2, f"Expected pc-policy rejection for {forbidden}"

        # Blocks self-widening pc-policy mutations inside Antigravity / Gemini CLI / Claude sessions
        for marker_var in ("ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_LS_ADDRESS", "GEMINI_CLI", "CLAUDECODE"):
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

        rev = run_uccs("pc-policy", "revoke", "~/Downloads", "--project", str(proj), "--home", str(home))
        assert rev.returncode == 0 and json.loads(rev.stdout)["allow_read"] == []
        rst = run_uccs("pc-policy", "reset", "--project", str(proj), "--home", str(home))
        assert rst.returncode == 0 and json.loads(rst.stdout)["allow_gui"] is False

    def test_pipeline_packs_install_with_workflows_and_hooks_posix_and_windows(self, tmp_path: Path) -> None:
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
                assert (proj / "docs" / "uccs" / "workflows" / "design_phase.py").is_file()
                assert (proj / "docs" / "uccs" / "workflows" / "implement_and_verify.py").is_file()
                assert (proj / ".agents" / "hooks.json").is_file()
                assert (proj / ".agents" / "hooks" / "pc-guard.py").is_file()
                assert (proj / ".agents" / "hooks" / "pc-policy.json").is_file()
                assert (proj / ".agents" / "hooks" / "lane-paths.json").is_file()

                gemini_md = (proj / "GEMINI.md").read_text(encoding="utf-8")
                assert not gemini_md.startswith("---"), "Root GEMINI.md must remain frontmatter-free"
                assert len(gemini_md.encode("utf-8")) < 24000

                hooks_json = json.loads((proj / ".agents" / "hooks.json").read_text(encoding="utf-8"))
                assert "uccs-pc-guard" in hooks_json
                if pack == "tailscale-plan":
                    assert "uccs-lane-guard" in hooks_json
                    assert "uccs-handoff-guard" in hooks_json

                agents = list((proj / ".agents" / "agents").glob("*.md"))
                assert len(agents) == count
                if pack == "build":
                    assert (proj / ".agents" / "agents" / "researcher.md").is_file()
                for agent_file in agents:
                    txt = agent_file.read_text(encoding="utf-8")
                    assert txt.startswith("---\n")
                    fm = txt[4 : txt.find("\n---\n", 4)]
                    assert any(f"model: {tier}" in fm for tier in ("inherit", "pro", "flash", "flash_lite"))
                    assert "tools:" in fm
