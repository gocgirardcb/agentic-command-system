from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
UCCS_CLI = REPO_ROOT / "tools" / "uccs.py"


def run_uccs(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(UCCS_CLI), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def init_git_repo(repo: Path) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "UCCS Test"], cwd=repo, check=True)
    (repo / "CLAUDE.md").write_text("# Entrypoint\n", encoding="utf-8")
    (repo / "docs" / "uccs").mkdir(parents=True, exist_ok=True)
    (repo / "docs" / "uccs" / "UCCS-CORE.md").write_text("# Core\n", encoding="utf-8")
    (repo / "src" / "backend").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "backend" / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    (repo / "tests").mkdir(exist_ok=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, check=True)
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()
    return sha


class TestLaneCheck:
    def test_qa_lane_allows_tests_and_blocks_source_protected_or_git_staging(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        fake_home = tmp_path / "home"
        (fake_home / ".claude").mkdir(parents=True)
        (fake_home / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
        init_git_repo(repo)
        manifest = tmp_path / "before.json"

        assert run_uccs("lane-check", "snapshot", "--repo", str(repo), "--out", str(manifest), "--home", str(fake_home)).returncode == 0

        # Valid QA edits pass
        (repo / "tests" / "test_app.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
        (repo / "docs" / "TEST-REPORT.md").write_text("# Report\n", encoding="utf-8")
        res = run_uccs("lane-check", "verify", "--repo", str(repo), "--before", str(manifest), "--lane", "qa", "--home", str(fake_home))
        assert res.returncode == 0, res.stderr

        # Protected path inside tests/ fails closed
        (repo / "tests" / "CLAUDE.md").write_text("hijack\n", encoding="utf-8")
        res = run_uccs("lane-check", "verify", "--repo", str(repo), "--before", str(manifest), "--lane", "qa", "--home", str(fake_home))
        assert res.returncode == 2
        assert "Protected path" in res.stderr
        (repo / "tests" / "CLAUDE.md").unlink()

        # Product source edit by QA fails closed
        (repo / "src" / "backend" / "app.py").write_text("def run():\n    return 2\n", encoding="utf-8")
        res = run_uccs("lane-check", "verify", "--repo", str(repo), "--before", str(manifest), "--lane", "qa", "--home", str(fake_home))
        assert res.returncode == 2
        assert "outside its allow-list" in res.stderr
        subprocess.run(["git", "checkout", "--", "src/backend/app.py"], cwd=repo, check=True)

        # Staging files in git index by QA fails closed
        subprocess.run(["git", "add", "tests/test_app.py"], cwd=repo, check=True)
        res = run_uccs("lane-check", "verify", "--repo", str(repo), "--before", str(manifest), "--lane", "qa", "--home", str(fake_home))
        assert res.returncode == 2
        assert "mutated git index_" in res.stderr

    def test_pre_git_tamper_detection_on_hooks_git_config_and_user_claude_dir(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        fake_home = tmp_path / "home"
        (fake_home / ".claude").mkdir(parents=True)
        (fake_home / ".claude" / "settings.json").write_text('{"a": 1}\n', encoding="utf-8")
        init_git_repo(repo)
        manifest = tmp_path / "before.json"

        assert run_uccs("lane-check", "snapshot", "--repo", str(repo), "--out", str(manifest), "--home", str(fake_home)).returncode == 0

        # Planted git hook stops before running git
        hook = repo / ".git" / "hooks" / "post-checkout"
        hook.write_text("#!/bin/sh\necho pwned\n", encoding="utf-8")
        res = run_uccs("lane-check", "verify", "--repo", str(repo), "--before", str(manifest), "--lane", "qa", "--home", str(fake_home))
        assert res.returncode == 2
        assert "stopped before running git" in res.stderr
        hook.unlink()

        # Tampered ~/.claude/settings.json stops before running git
        (fake_home / ".claude" / "settings.json").write_text('{"bypass": true}\n', encoding="utf-8")
        res = run_uccs("lane-check", "verify", "--repo", str(repo), "--before", str(manifest), "--lane", "qa", "--home", str(fake_home))
        assert res.returncode == 2
        assert "User-level ~/.claude" in res.stderr

    def test_worktree_lane_and_verify_merge_happy_path_and_tamper_cases(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        fake_home = tmp_path / "home"
        fake_home.mkdir()
        base_sha = init_git_repo(repo)
        manifest = tmp_path / "before.json"

        assert run_uccs("lane-check", "snapshot", "--repo", str(repo), "--out", str(manifest), "--home", str(fake_home)).returncode == 0

        wt_dir = tmp_path / "wt-backend"
        subprocess.run(
            ["git", "worktree", "add", "-q", "-b", "lane/backend", str(wt_dir)],
            cwd=repo,
            check=True,
        )
        (wt_dir / "src" / "backend" / "service.py").write_text("OK = True\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=wt_dir, check=True)
        subprocess.run(["git", "commit", "-qm", "backend block"], cwd=wt_dir, check=True)
        wt_sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=wt_dir, capture_output=True, text=True, check=True
        ).stdout.strip()

        # Post-dispatch verify passes
        res = run_uccs(
            "lane-check",
            "verify",
            "--repo",
            str(repo),
            "--before",
            str(manifest),
            "--lane",
            "worktree",
            "--worktree",
            f"wt-backend={wt_dir}",
            "--home",
            str(fake_home),
        )
        assert res.returncode == 0, res.stderr

        # Pre-merge verify-merge passes when restricted to src/backend
        res = run_uccs(
            "lane-check",
            "verify-merge",
            "--repo",
            str(repo),
            "--worktree",
            f"wt-backend={wt_dir}",
            "--base",
            base_sha,
            "--branch",
            "lane/backend",
            "--expected-sha",
            wt_sha[:10],
            "--allow-prefix",
            "src/backend",
        )
        assert res.returncode == 0, res.stderr

        # Fails if ownership prefix doesn't cover src/backend
        res_unowned = run_uccs(
            "lane-check",
            "verify-merge",
            "--repo",
            str(repo),
            "--worktree",
            f"wt-backend={wt_dir}",
            "--base",
            base_sha,
            "--branch",
            "lane/backend",
            "--allow-prefix",
            "src/frontend",
        )
        assert res_unowned.returncode == 2
        assert "unowned file" in res_unowned.stderr

        # Fails if worktree has dirty untracked file
        (wt_dir / "dirty.tmp").write_text("dirty\n", encoding="utf-8")
        res_dirty = run_uccs(
            "lane-check",
            "verify-merge",
            "--repo",
            str(repo),
            "--worktree",
            f"wt-backend={wt_dir}",
            "--base",
            base_sha,
            "--branch",
            "lane/backend",
            "--allow-prefix",
            "src/backend",
        )
        assert res_dirty.returncode == 2
        (wt_dir / "dirty.tmp").unlink()

        # Fails before running git if worktree .git pointer is redirected
        # (unlink first: Git on Windows marks the worktree .git file Hidden, blocking mode='w' overwrite)
        (wt_dir / ".git").unlink()
        (wt_dir / ".git").write_text(f"gitdir: {tmp_path / 'evil-git'}\n", encoding="utf-8")
        res_ptr = run_uccs(
            "lane-check",
            "verify-merge",
            "--repo",
            str(repo),
            "--worktree",
            f"wt-backend={wt_dir}",
            "--base",
            base_sha,
            "--branch",
            "lane/backend",
            "--allow-prefix",
            "src/backend",
        )
        assert res_ptr.returncode == 2
        assert ".git pointer resolves to" in res_ptr.stderr

    def test_multi_slice_parallel_worktrees_batch_verify_and_merge(self, tmp_path: Path) -> None:
        """v0.7.0: N-way concurrent worktree slices pass single-batch verify and disjoint verify-merge."""
        repo = tmp_path / "repo"
        fake_home = tmp_path / "home"
        fake_home.mkdir()
        base_sha = init_git_repo(repo)
        manifest = tmp_path / "before-wave.json"

        assert run_uccs("lane-check", "snapshot", "--repo", str(repo), "--out", str(manifest), "--home", str(fake_home)).returncode == 0

        wt_auth = tmp_path / "wt-auth"
        wt_billing = tmp_path / "wt-billing"
        subprocess.run(["git", "worktree", "add", "-q", "-b", "slice/auth", str(wt_auth)], cwd=repo, check=True)
        subprocess.run(["git", "worktree", "add", "-q", "-b", "slice/billing", str(wt_billing)], cwd=repo, check=True)

        (wt_auth / "src" / "auth").mkdir(parents=True, exist_ok=True)
        (wt_auth / "src" / "auth" / "jwt.py").write_text("TOKEN_TTL = 900\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=wt_auth, check=True)
        subprocess.run(["git", "commit", "-qm", "auth slice"], cwd=wt_auth, check=True)
        auth_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=wt_auth, capture_output=True, text=True, check=True).stdout.strip()

        (wt_billing / "src" / "billing").mkdir(parents=True, exist_ok=True)
        (wt_billing / "src" / "billing" / "invoice.py").write_text("CURRENCY = 'USD'\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=wt_billing, check=True)
        subprocess.run(["git", "commit", "-qm", "billing slice"], cwd=wt_billing, check=True)
        billing_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=wt_billing, capture_output=True, text=True, check=True).stdout.strip()

        # Single batch verify covers both concurrent worktrees simultaneously
        res_batch = run_uccs(
            "lane-check",
            "verify",
            "--repo",
            str(repo),
            "--before",
            str(manifest),
            "--lane",
            "worktree",
            "--worktree",
            f"wt-auth={wt_auth}",
            "--worktree",
            f"wt-billing={wt_billing}",
            "--home",
            str(fake_home),
        )
        assert res_batch.returncode == 0, res_batch.stderr

        # Per-slice verify-merge succeeds on each slice's disjoint prefix
        assert (
            run_uccs(
                "lane-check",
                "verify-merge",
                "--repo",
                str(repo),
                "--worktree",
                f"wt-auth={wt_auth}",
                "--base",
                base_sha,
                "--branch",
                "slice/auth",
                "--expected-sha",
                auth_sha[:10],
                "--allow-prefix",
                "src/auth",
            ).returncode
            == 0
        )
        assert (
            run_uccs(
                "lane-check",
                "verify-merge",
                "--repo",
                str(repo),
                "--worktree",
                f"wt-billing={wt_billing}",
                "--base",
                base_sha,
                "--branch",
                "slice/billing",
                "--expected-sha",
                billing_sha[:10],
                "--allow-prefix",
                "src/billing",
            ).returncode
            == 0
        )

        # Cross-slice encroachment fails closed
        res_cross = run_uccs(
            "lane-check",
            "verify-merge",
            "--repo",
            str(repo),
            "--worktree",
            f"wt-auth={wt_auth}",
            "--base",
            base_sha,
            "--branch",
            "slice/auth",
            "--allow-prefix",
            "src/billing",
        )
        assert res_cross.returncode == 2
        assert "unowned file" in res_cross.stderr

    def test_release_lane_and_non_git_workspace(self, tmp_path: Path) -> None:
        # Non-Git workspace sequential lane check
        plain = tmp_path / "plain"
        (plain / "src").mkdir(parents=True)
        (plain / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
        fake_home = tmp_path / "home"
        fake_home.mkdir()
        manifest = tmp_path / "plain-before.json"

        assert run_uccs("lane-check", "snapshot", "--repo", str(plain), "--out", str(manifest), "--home", str(fake_home)).returncode == 0
        (plain / ".github" / "workflows").mkdir(parents=True)
        (plain / ".github" / "workflows" / "ci.yml").write_text("name: ci\n", encoding="utf-8")
        (plain / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")

        # Fails release check without packaging-file declaration
        assert run_uccs("lane-check", "verify", "--repo", str(plain), "--before", str(manifest), "--lane", "release", "--home", str(fake_home)).returncode == 2

        # Passes when pyproject.toml is declared via --packaging-file
        res = run_uccs(
            "lane-check",
            "verify",
            "--repo",
            str(plain),
            "--before",
            str(manifest),
            "--lane",
            "release",
            "--packaging-file",
            "pyproject.toml",
            "--home",
            str(fake_home),
        )
        assert res.returncode == 0, res.stderr
