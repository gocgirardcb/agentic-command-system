from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.uccs import extract_agent_blocks


def _parse_frontmatter(md_text: str) -> dict[str, str]:
    assert md_text.startswith("---\n"), "Missing opening YAML frontmatter"
    end = md_text.find("\n---\n", 4)
    assert end != -1, "Missing closing YAML frontmatter"
    out: dict[str, str] = {}
    for line in md_text[4:end].splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


class TestRepositoryCoherence:
    def test_lean_version_alignment(self) -> None:
        fw = (REPO_ROOT / "UCCS-Framework.md").read_text(encoding="utf-8")
        claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        testdrive = (REPO_ROOT / "tests" / "TESTDRIVE.md").read_text(encoding="utf-8")
        sync_fixture = (REPO_ROOT / "tests" / "testdrive-fixture" / "sync.py").read_text(encoding="utf-8")

        for removed_rel in (
            "UCCS-Super.md",
            ".claude/agents/uccs-super.md",
            ".claude/agents/uccs-coder-low.md",
            ".claude/commands/uccs-super.md",
            ".claude/settings.super.json",
            "pipeline/packs/super.md",
        ):
            assert not (REPO_ROOT / removed_rel).exists(), f"{removed_rel} should be removed"

        assert "**Version:** 2.9.0" in fw
        assert "UCCS active. v2.9.0" in fw
        assert "v2.1.321+" in fw
        assert "DONE (UNVERIFIED)" in fw
        assert "Web research" in fw
        assert "7.1 Controlled PC access" in fw
        for tier in ("fable", "opus", "sonnet", "haiku"):
            assert tier in fw and tier in claude_md

        assert "Task-Dependent Override" in claude_md
        assert "v2.1.321+" in claude_md
        assert "ANTHROPIC_DEFAULT_FABLE_MODEL" in claude_md
        assert "ANTHROPIC_DEFAULT_HAIKU_MODEL" in claude_md
        assert "uccs-patcher" in claude_md and "uccs-patcher" in fw
        assert "uccs-tester" in claude_md and "uccs-tester" in fw
        assert "uccs-researcher" in claude_md and "uccs-researcher" in fw
        assert "uccs-coder-low" not in claude_md and "uccs-coder-low" not in fw

        assert "**2.9.0**" in readme
        assert "**v0.7.0**" in readme

        # R2: TESTDRIVE.md alignment
        assert "v2.9.0" in testdrive and "v0.7.0" in testdrive
        assert "python3 tests/run_tests.py" in testdrive
        assert "UCCS active. v2.9.0" in testdrive
        assert "TEST…" in testdrive
        assert "/uccs-skill" in testdrive
        assert "/uccs-test" in testdrive
        assert "/uccs-research" in testdrive

        # S13: Scanner-safe synthetic fixture tokens while preserving all >= 6 security flaws
        assert "sk-test" not in sync_fixture
        assert "hunter2" not in sync_fixture
        assert "TESTFIXTURE_API_TOKEN_DO_NOT_USE_0000" in sync_fixture
        assert "TESTFIXTURE_PW" in sync_fixture
        for flaw_marker in ("DEBUG = True", "base64.b64encode", "INSERT INTO users VALUES", "verify=False", "shell=True"):
            assert flaw_marker in sync_fixture

    def test_pipeline_version_alignment(self) -> None:
        core = (REPO_ROOT / "pipeline" / "UCCS-CORE.md").read_text(encoding="utf-8")
        pipe = (REPO_ROOT / "pipeline" / "uccs-pipeline.md").read_text(encoding="utf-8")
        pipe_readme = (REPO_ROOT / "pipeline" / "README.md").read_text(encoding="utf-8")
        build_pack = (REPO_ROOT / "pipeline" / "packs" / "build.md").read_text(encoding="utf-8")
        rev_pack = (REPO_ROOT / "pipeline" / "packs" / "review-refactor.md").read_text(encoding="utf-8")
        ts_agent = (REPO_ROOT / "pipeline" / "packs" / "tailscale-desktop" / "uccs-agent.md").read_text(
            encoding="utf-8"
        )
        ts_plan = (REPO_ROOT / "pipeline" / "packs" / "tailscale-desktop" / "uccs-plan-design.md").read_text(
            encoding="utf-8"
        )

        for doc in (core, pipe, pipe_readme, build_pack, rev_pack, ts_agent, ts_plan):
            assert "Core v2.8.0" in doc
            assert "Pipeline v2.8.0" in doc
            assert "v0.7.0" in doc

        assert "version: pipeline-2.8.0" in pipe
        assert "pipeline-2.7.2" in pipe
        assert "v2.1.321+" in pipe
        assert "v2.1.321+" in pipe_readme
        assert "v2.1.321+" in ts_agent
        assert "v2.1.321+" in ts_plan
        assert "Critical / High / Medium (Med) / Low" in pipe_readme
        for tier in ("fable", "opus", "sonnet", "haiku"):
            assert tier in pipe
        assert "1.2 Controlled PC access" in core

    def test_lean_agents_frontmatter_guards_models_and_web_tools(self) -> None:
        expected_models_effort = {
            "uccs-coder": ("opus", "high"),
            "uccs-patcher": ("sonnet", "high"),
            "uccs-tester": ("sonnet", "high"),
            "uccs-security": ("opus", "high"),
            "uccs-planner": ("sonnet", "medium"),
            "uccs-researcher": ("sonnet", "medium"),
            "uccs-reviewer": ("sonnet", "medium"),
            "uccs-debugger": ("sonnet", "medium"),
            "uccs-skill-builder": ("sonnet", "medium"),
            "uccs-mapper": ("haiku", "medium"),
            "uccs-done-check": ("haiku", "medium"),
        }
        expected_max_turns = {
            "uccs-coder": 28,
            "uccs-patcher": 22,
            "uccs-tester": 28,
            "uccs-planner": 25,
            "uccs-researcher": 25,
            "uccs-mapper": 22,
            "uccs-reviewer": 25,
            "uccs-security": 25,
            "uccs-debugger": 25,
            "uccs-skill-builder": 30,
            "uccs-done-check": 25,
        }
        agent_files = sorted((REPO_ROOT / ".claude" / "agents").glob("uccs-*.md"))
        assert len(agent_files) == len(expected_models_effort)
        assert {af.stem for af in agent_files} == set(expected_models_effort)

        for af in agent_files:
            txt = af.read_text(encoding="utf-8")
            fm = _parse_frontmatter(txt)
            assert fm["name"] == af.stem
            assert "description" in fm
            assert "tools" in fm
            assert "disallowedTools" in fm
            assert fm.get("model") in ("opus", "sonnet", "haiku"), (
                f"Lean subagent {af.stem} must never use fable (got {fm.get('model')!r})"
            )
            exp_model, exp_effort = expected_models_effort[af.stem]
            assert fm.get("model") == exp_model, (
                f"{af.stem} model={fm.get('model')!r} != {exp_model!r}"
            )
            assert fm.get("effort") == exp_effort, f"{af.stem} effort={fm.get('effort')!r} != {exp_effort!r}"
            assert "maxTurns" in fm and int(fm["maxTurns"]) > 0
            assert int(fm["maxTurns"]) == expected_max_turns[af.stem], (
                f"{af.stem} maxTurns={fm.get('maxTurns')!r} != {expected_max_turns[af.stem]!r}"
            )

            tools_set = {t.strip() for t in fm["tools"].split(",")}
            if af.stem != "uccs-mapper":
                assert {"WebSearch", "WebFetch"}.issubset(tools_set), (
                    f"{af.stem} should include WebSearch and WebFetch"
                )

            disallowed = {t.strip() for t in fm["disallowedTools"].split(",")}
            assert "Agent" in disallowed
            assert "EnterWorktree" in disallowed
            if af.stem not in ("uccs-coder", "uccs-patcher", "uccs-tester", "uccs-skill-builder"):
                assert {"Write", "Edit", "NotebookEdit"}.issubset(disallowed)
            if af.stem in ("uccs-researcher", "uccs-planner", "uccs-mapper", "uccs-reviewer"):
                assert {"MultiEdit", "PowerShell"}.issubset(disallowed), (
                    f"{af.stem} must disallow MultiEdit and PowerShell"
                )
            if af.stem == "uccs-skill-builder":
                assert "Bash" not in tools_set
                assert "Bash" in disallowed
                assert "User approved skill path:" in txt
                assert "disable-model-invocation: true" in txt

            assert "never ask the user, hold a gate, or delegate" in txt.lower()
            assert "Not checked:" in txt

    def test_no_fable_subagents_anywhere(self) -> None:
        """R6: Fable is strictly reserved for the main orchestrator session; zero subagents may use fable."""
        for af in sorted((REPO_ROOT / ".claude" / "agents").glob("*.md")):
            fm = _parse_frontmatter(af.read_text(encoding="utf-8"))
            model_val = fm.get("model", "").lower()
            assert "fable" not in model_val, f"Lean subagent {af.name} illegally pins fable ({model_val!r})"

        pack_paths = [
            REPO_ROOT / "pipeline" / "packs" / "build.md",
            REPO_ROOT / "pipeline" / "packs" / "review-refactor.md",
            REPO_ROOT / "pipeline" / "packs" / "tailscale-desktop" / "uccs-agent.md",
            REPO_ROOT / "pipeline" / "packs" / "tailscale-desktop" / "uccs-plan-design.md",
        ]
        fable_coordinators = 0
        non_fable_specialists = 0
        for pp in pack_paths:
            for name, body in extract_agent_blocks(pp.read_text(encoding="utf-8")).items():
                fm = _parse_frontmatter(body)
                model_val = fm.get("model", "").lower()
                if name == "uccs-orchestrator":
                    assert model_val == "fable" and fm.get("effort") == "medium"
                    fable_coordinators += 1
                else:
                    assert "fable" not in model_val, f"Specialist {name} in {pp.name} illegally pins {model_val!r}"
                    non_fable_specialists += 1
        assert fable_coordinators == 2
        assert non_fable_specialists == 20

    def test_lean_commands_and_settings_coherence(self) -> None:
        cmd_files = {p.stem for p in (REPO_ROOT / ".claude" / "commands").glob("uccs-*.md")}
        expected = {
            "uccs-start",
            "uccs-pc",
            "uccs-mode",
            "uccs-tier",
            "uccs-status",
            "uccs-plan",
            "uccs-research",
            "uccs-map",
            "uccs-impact",
            "uccs-review",
            "uccs-test",
            "uccs-security",
            "uccs-debug",
            "uccs-skill",
            "uccs-handoff",
            "uccs-pause",
            "uccs-resume",
            "uccs-end",
        }
        assert cmd_files == expected

        expected_env = {
            "ANTHROPIC_DEFAULT_FABLE_MODEL": "claude-fable-5-2",
            "ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5-5",
            "ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-sonnet-5-5",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": "claude-haiku-5-5",
        }
        settings = json.loads((REPO_ROOT / ".claude" / "settings.example.json").read_text(encoding="utf-8"))
        assert settings.get("model") == "fable"
        assert settings.get("effortLevel") == "medium"
        assert settings.get("env") == expected_env
        allow = set(settings["permissions"]["allow"])
        ask = set(settings["permissions"]["ask"])
        deny = set(settings["permissions"]["deny"])
        assert {
            "WebSearch",
            "Bash(uname:*)",
            "Bash(python tests/run_tests.py)",
            "PowerShell(python tests/run_tests.py)",
        }.issubset(allow)
        assert {
            "WebFetch",
            "Bash(git commit:*)",
            "Bash(git push:*)",
            "Bash(sudo:*)",
            "Bash(gsudo:*)",
            "PowerShell(git push:*)",
            "PowerShell(Remove-Item:*)",
        }.issubset(ask)
        assert {
            "Bash(curl:*)",
            "PowerShell(irm:*)",
            "Read(./.env)",
            "Read(./**/.env.production*)",
            "Read(~/.ssh/**)",
            "Read(~/.aws/**)",
            "Read(~/AppData/Local/Microsoft/Credentials/**)",
            "Edit(./.claude/hooks/**)",
            "Edit(./.claude/settings*)",
        }.issubset(deny)

    def test_pipeline_extracted_agents_enforce_flat_dispatch_models_and_web_tools(self) -> None:
        expected_pack_models: dict[str, dict[str, tuple[str, str]]] = {
            "build.md": {
                "uccs-orchestrator": ("fable", "medium"),
                "architect": ("sonnet", "high"),
                "researcher": ("sonnet", "medium"),
                "backend-engineer": ("opus", "high"),
                "frontend-engineer": ("opus", "high"),
                "qa-engineer": ("sonnet", "high"),
                "security-auditor": ("opus", "high"),
                "release-engineer": ("sonnet", "medium"),
            },
            "review-refactor.md": {
                "uccs-review-analyst": ("sonnet", "high"),
            },
            "uccs-agent.md": {
                "uccs-orchestrator": ("fable", "medium"),
                "threat-modeler": ("opus", "high"),
                "tailnet-architect": ("sonnet", "high"),
                "desktop-architect": ("sonnet", "high"),
                "ws-protocol-designer": ("sonnet", "high"),
                "ws-server-engineer": ("opus", "high"),
                "ws-client-engineer": ("opus", "high"),
                "desktop-shell-engineer": ("opus", "high"),
                "ai-cli-engineer": ("opus", "high"),
                "qa-engineer": ("sonnet", "high"),
                "security-auditor": ("opus", "high"),
                "release-engineer": ("sonnet", "medium"),
            },
            "uccs-plan-design.md": {
                "uccs-plan-designer": ("sonnet", "high"),
            },
        }
        pack_paths = [
            REPO_ROOT / "pipeline" / "packs" / "build.md",
            REPO_ROOT / "pipeline" / "packs" / "review-refactor.md",
            REPO_ROOT / "pipeline" / "packs" / "tailscale-desktop" / "uccs-agent.md",
            REPO_ROOT / "pipeline" / "packs" / "tailscale-desktop" / "uccs-plan-design.md",
        ]
        for pp in pack_paths:
            blocks = extract_agent_blocks(pp.read_text(encoding="utf-8"))
            assert set(blocks) == set(expected_pack_models[pp.name]), f"Agent mismatch in {pp.name}"
            for name, body in blocks.items():
                fm = _parse_frontmatter(body)
                assert fm["name"] == name
                if name == "uccs-orchestrator":
                    assert fm.get("model") == "fable", f"{name} in {pp.name} must use model: fable"
                else:
                    assert fm.get("model") in ("opus", "sonnet", "haiku"), (
                        f"Specialist {name} in {pp.name} must never use fable (got {fm.get('model')!r})"
                    )
                exp_model, exp_effort = expected_pack_models[pp.name][name]
                assert fm.get("model") == exp_model, (
                    f"{name} in {pp.name} model={fm.get('model')!r} != {exp_model!r}"
                )
                assert fm.get("effort") == exp_effort, (
                    f"{name} in {pp.name} effort={fm.get('effort')!r} != {exp_effort!r}"
                )
                tools_list = fm.get("tools", "")
                assert "WebSearch" in tools_list and "WebFetch" in tools_list, (
                    f"{name} in {pp.name} should have WebSearch and WebFetch enabled"
                )
                disallowed = {t.strip() for t in fm.get("disallowedTools", "").split(",") if t.strip()}
                assert "EnterWorktree" in disallowed
                if name != "uccs-orchestrator":
                    assert "Agent" in disallowed, f"Specialist {name} in {pp.name} must disallow Agent"
                    assert "maxTurns" in fm, f"Specialist {name} in {pp.name} must define maxTurns"
                if pp.name == "build.md":
                    if name == "architect":
                        assert fm.get("maxTurns") == "30", (
                            f"architect in build.md maxTurns={fm.get('maxTurns')!r} != '30'"
                        )
                    elif name == "researcher":
                        assert fm.get("maxTurns") == "25", (
                            f"researcher in build.md maxTurns={fm.get('maxTurns')!r} != '25'"
                        )

    def test_markdown_relative_links_resolve(self) -> None:
        md_files = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "UCCS-Framework.md",
            REPO_ROOT / "CLAUDE.md",
            REPO_ROOT / "tests" / "TESTDRIVE.md",
            *sorted((REPO_ROOT / "pipeline").rglob("*.md")),
        ]
        link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        for md in md_files:
            stripped = re.sub(r"```.*?```", "", md.read_text(encoding="utf-8"), flags=re.DOTALL)
            for match in link_re.finditer(stripped):
                target = match.group(1).strip()
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                rel_part = target.split("#", 1)[0]
                if not rel_part:
                    continue
                resolved = (md.parent / rel_part).resolve()
                assert resolved.exists(), f"Broken link in {md.relative_to(REPO_ROOT)}: {target!r} -> {resolved}"

    def test_run_tests_rmtree_safe_python310_fallback(self, tmp_path: Path) -> None:
        """R1 & R7: _rmtree_safe cleans up read-only files cleanly under both 3.12+ onexc and 3.10-3.11 onerror."""
        import os
        import stat
        from unittest.mock import patch

        from tests.run_tests import _rmtree_safe

        for fake_ver in ((3, 12, 0), (3, 10, 0)):
            sub = tmp_path / f"ro-{fake_ver[1]}"
            sub.mkdir()
            ro_file = sub / "packfile.idx"
            ro_file.write_text("readonly", encoding="utf-8")
            os.chmod(ro_file, stat.S_IREAD)
            with patch.object(sys, "version_info", fake_ver):
                _rmtree_safe(sub)
            assert not sub.exists()
        # Non-existent path is a safe no-op
        _rmtree_safe(tmp_path / "already-gone")
