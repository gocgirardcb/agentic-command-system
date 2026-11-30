from __future__ import annotations

import ast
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


def _parse_tools_list(raw_tools: str) -> set[str]:
    cleaned = raw_tools.strip()
    assert cleaned.startswith("[") and cleaned.endswith("]"), f"Expected YAML inline list [..], got {raw_tools!r}"
    return {item.strip() for item in cleaned[1:-1].split(",") if item.strip()}


class TestRepositoryCoherence:
    def test_lean_version_and_rules_budget_alignment(self) -> None:
        fw = (REPO_ROOT / "UCCS-Framework.md").read_text(encoding="utf-8")
        gemini_md_path = REPO_ROOT / "GEMINI.md"
        gemini_md = gemini_md_path.read_text(encoding="utf-8")
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        testdrive = (REPO_ROOT / "tests" / "TESTDRIVE.md").read_text(encoding="utf-8")
        sync_fixture = (REPO_ROOT / "tests" / "testdrive-fixture" / "sync.py").read_text(encoding="utf-8")
        hooks_example = json.loads((REPO_ROOT / ".agents" / "hooks.example.json").read_text(encoding="utf-8"))

        # Superseded Claude-only files should not remain on the Antigravity branch
        assert not (REPO_ROOT / "CLAUDE.md").exists()
        assert not (REPO_ROOT / ".claude").exists()

        # Antigravity rules contract: frontmatter-free, GEMINI.md < 8 KB, UCCS-Framework.md < 24,000 bytes
        assert not gemini_md.startswith("---")
        assert len(gemini_md_path.read_bytes()) < 8192
        assert len((REPO_ROOT / "UCCS-Framework.md").read_bytes()) < 24000

        assert "**Version:** 2.10.0" in fw
        assert "UCCS active. v2.10.0" in fw and "UCCS active. v2.10.0" in gemini_md
        assert "uccs-tester" in fw and "uccs-tester" in gemini_md
        assert "uccs-researcher" in fw and "uccs-researcher" in gemini_md
        assert "DONE (UNVERIFIED)" in fw and "DONE (UNVERIFIED)" in gemini_md
        assert "search_web" in fw and "search_web" in gemini_md
        assert "7.1 Controlled PC access" in fw
        assert "**2.10.0**" in readme and "**v0.8.0**" in readme
        assert "v2.10.0" in testdrive and "v0.8.0" in testdrive

        assert hooks_example["uccs-pc-guard"]["PreToolUse"][0]["matcher"] == "*"

        # S13: Scanner-safe synthetic fixture tokens preserved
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
        ts_agent = (REPO_ROOT / "pipeline" / "packs" / "tailscale-desktop" / "uccs-agent.md").read_text(encoding="utf-8")
        ts_plan = (REPO_ROOT / "pipeline" / "packs" / "tailscale-desktop" / "uccs-plan-design.md").read_text(encoding="utf-8")

        for doc in (core, pipe, pipe_readme, build_pack, rev_pack, ts_agent, ts_plan):
            assert "Core v2.9.0" in doc
            assert "Pipeline v2.9.0" in doc
            assert "v0.8.0" in doc

        assert "version: pipeline-2.9.0" in pipe
        assert "pipeline-2.8.0" in pipe
        assert "1.2 Controlled PC access" in core
        assert "Critical / High / Medium (Med) / Low" in pipe_readme

    def test_lean_pruned_subagents_and_progressive_skills(self) -> None:
        expected_models = {
            "uccs-researcher": "inherit",
            "uccs-coder": "inherit",
            "uccs-tester": "inherit",
            "uccs-reviewer": "inherit",
            "uccs-security": "pro",
            "uccs-debugger": "inherit",
            "uccs-skill-builder": "inherit",
            "uccs-done-check": "flash",
        }
        agent_files = sorted((REPO_ROOT / ".agents" / "agents").glob("*.md"))
        assert {af.stem for af in agent_files} == set(expected_models)

        # Tier-switching subagents pruned in favor of Gemini App main-session + skills
        for pruned in ("uccs-coder-low", "uccs-patcher", "uccs-planner", "uccs-mapper"):
            assert not (REPO_ROOT / ".agents" / "agents" / f"{pruned}.md").exists()

        for af in agent_files:
            txt = af.read_text(encoding="utf-8")
            fm = _parse_frontmatter(txt)
            assert fm["name"] == af.stem
            assert fm.get("subagent") == "true"
            assert fm.get("mainAgent") == "false"
            assert fm.get("model") == expected_models[af.stem]

            tools_set = _parse_tools_list(fm["tools"])
            assert "read_file" in tools_set
            assert "search_web" in tools_set
            # Subagents must never hold delegation or user-prompting tools
            assert tools_set.isdisjoint({"invoke_subagent", "run_workflow", "ask_question", "swarm"})

            if af.stem not in ("uccs-coder", "uccs-tester", "uccs-skill-builder"):
                assert tools_set.isdisjoint({"write_file", "edit_file"})
            if af.stem == "uccs-skill-builder":
                assert "run_command" not in tools_set
                assert "User approved skill path: .agents/skills/" in txt
            if af.stem == "uccs-tester":
                assert "Builder != Verifier" in txt
                assert "pc-guard" in txt
            if af.stem == "uccs-reviewer":
                assert "Cross-Slice Contract Coherence" in txt

            assert "never ask the user, hold a gate, or delegate" in txt.lower()
            assert "Not checked:" in txt

        # Verify all 10 progressive-disclosure skills
        expected_skills = {
            "uccs-session",
            "uccs-research",
            "uccs-plan",
            "uccs-map",
            "uccs-pc",
            "uccs-test",
            "uccs-review",
            "uccs-debug",
            "uccs-skill",
            "uccs-end",
        }
        skill_dirs = [d for d in sorted((REPO_ROOT / ".agents" / "skills").iterdir()) if d.is_dir()]
        assert {d.name for d in skill_dirs} == expected_skills
        for sd in skill_dirs:
            skill_md = (sd / "SKILL.md").read_text(encoding="utf-8")
            fm = _parse_frontmatter(skill_md)
            assert fm["name"] == sd.name
            assert "description" in fm
            assert len(skill_md.splitlines()) < 200, f"Skill {sd.name} exceeds 200-line progressive disclosure target"

    def test_pipeline_extracted_agents_enforce_flat_dispatch_and_pro_gatekeepers(self) -> None:
        expected_pack_models: dict[str, dict[str, str]] = {
            "build.md": {
                "uccs-orchestrator": "inherit",
                "researcher": "inherit",
                "architect": "pro",
                "backend-engineer": "inherit",
                "frontend-engineer": "inherit",
                "qa-engineer": "inherit",
                "security-auditor": "pro",
                "release-engineer": "inherit",
            },
            "review-refactor.md": {
                "uccs-review-analyst": "pro",
            },
            "uccs-agent.md": {
                "uccs-orchestrator": "inherit",
                "threat-modeler": "pro",
                "tailnet-architect": "pro",
                "desktop-architect": "pro",
                "ws-protocol-designer": "pro",
                "ws-server-engineer": "inherit",
                "ws-client-engineer": "inherit",
                "desktop-shell-engineer": "inherit",
                "ai-cli-engineer": "inherit",
                "qa-engineer": "inherit",
                "security-auditor": "pro",
                "release-engineer": "inherit",
            },
            "uccs-plan-design.md": {
                "uccs-plan-designer": "pro",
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
                assert fm.get("model") == expected_pack_models[pp.name][name], (
                    f"{name} in {pp.name} model={fm.get('model')!r} != {expected_pack_models[pp.name][name]!r}"
                )
                tools_set = _parse_tools_list(fm["tools"])
                assert {"read_file", "search_web"}.issubset(tools_set)
                if name == "uccs-orchestrator":
                    assert fm.get("mainAgent") == "true"
                    assert fm.get("subagent") == "false"
                    assert {"invoke_subagent", "run_workflow"}.issubset(tools_set)
                elif name in ("uccs-review-analyst", "uccs-plan-designer"):
                    assert fm.get("mainAgent") == "true"
                    assert fm.get("subagent") == "true"
                    assert "invoke_subagent" not in tools_set
                else:
                    assert fm.get("mainAgent") == "false"
                    assert fm.get("subagent") == "true"
                    assert tools_set.isdisjoint({"invoke_subagent", "run_workflow", "ask_question"})

    def test_run_workflow_scripts_compile_with_top_level_await_and_zero_local_imports(self) -> None:
        stdlib_allowed = set(sys.stdlib_module_names)
        wf_files = sorted((REPO_ROOT / "pipeline" / "workflows").glob("*.py"))
        assert {f.name for f in wf_files} == {
            "design_phase.py",
            "implement_and_verify.py",
            "lean_step_loop.py",
        }
        for wf in wf_files:
            src = wf.read_text(encoding="utf-8")
            code_obj = compile(src, str(wf), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            assert code_obj is not None

            tree = ast.parse(src, filename=str(wf))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root_mod = alias.name.split(".")[0]
                        assert root_mod in stdlib_allowed, f"{wf.name} imports non-stdlib module {root_mod!r}"
                elif isinstance(node, ast.ImportFrom):
                    assert node.level == 0 and node.module is not None, f"{wf.name} uses relative import"
                    root_mod = node.module.split(".")[0]
                    assert root_mod in stdlib_allowed, f"{wf.name} imports non-stdlib module {root_mod!r}"

            if wf.name in ("lean_step_loop.py", "design_phase.py"):
                assert "_sanitize_obj" in src, f"{wf.name} missing _sanitize_obj"
                assert "PARTIAL" in src, f"{wf.name} missing PARTIAL halt handling"

    def test_markdown_relative_links_resolve(self) -> None:
        md_files = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "GEMINI.md",
            REPO_ROOT / "UCCS-Framework.md",
            REPO_ROOT / "tests" / "TESTDRIVE.md",
            *sorted((REPO_ROOT / ".agents").rglob("*.md")),
            *sorted((REPO_ROOT / "pipeline").rglob("*.md")),
        ]
        link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        for md in md_files:
            stripped = re.sub(r"```.*?```", "", md.read_text(encoding="utf-8"), flags=re.DOTALL)
            stripped = re.sub(r"`[^`\n]+`", "", stripped)
            for match in link_re.finditer(stripped):
                target = match.group(1).strip()
                if target.startswith(("http://", "https://", "mailto:", "file://", "customization://", "conversation://", "#")):
                    continue
                rel_part = target.split("#", 1)[0]
                if not rel_part:
                    continue
                resolved = (md.parent / rel_part).resolve()
                assert resolved.exists(), f"Broken link in {md.relative_to(REPO_ROOT)}: {target!r} -> {resolved}"

    def test_run_tests_rmtree_safe_python310_fallback(self, tmp_path: Path) -> None:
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
        _rmtree_safe(tmp_path / "already-gone")
