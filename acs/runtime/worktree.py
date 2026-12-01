"""Git worktree manager - competing hypotheses as isolated worktrees (R-3.5.2, R-5.2, D-4).

* every hypothesis gets ``acs/<run>/<node>/<branch>`` checked out in ``.acs/worktrees/<run>/<branch>``
* winners merge onto ``acs/<run>/result`` (never the user's branch); losers are removed with their branches,
  so pruned hypotheses "vanish without polluting repo history"
* ref/index-mutating git commands are serialised with one process-wide lock (RESEARCH §4.5)
* repo hooks and signing are disabled for ACS-internal commits (autonomous runs must not execute repo hooks)
"""

from __future__ import annotations

import os
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()

ACS_IDENTITY = ("ACS Artifact Command System", "acs@localhost")


class GitError(RuntimeError):
    def __init__(self, args: list[str], code: int, output: str):
        super().__init__(f"git {' '.join(args)} failed ({code}): {output.strip()[-2000:]}")
        self.code = code
        self.output = output


def _lock_for(repo: Path) -> threading.RLock:
    key = str(repo.resolve())
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def run_git(cwd: Path, args: list[str], check: bool = True, input_text: str | None = None) -> str:
    hooks_null = "NUL" if os.name == "nt" else "/dev/null"
    cmd = [
        "git",
        "-c", f"core.hooksPath={hooks_null}",
        "-c", "commit.gpgsign=false",
        "-c", "tag.gpgsign=false",
        "-c", f"user.name={ACS_IDENTITY[0]}",
        "-c", f"user.email={ACS_IDENTITY[1]}",
        "-c", "advice.detachedHead=false",
        *args,
    ]  # fmt: skip
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
    proc = subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True, env=env, input=input_text, timeout=120, check=False
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    if check and proc.returncode != 0:
        raise GitError(args, proc.returncode, out)
    return proc.stdout if proc.returncode == 0 else out


@dataclass
class WorktreeManager:
    repo: Path
    run_id: str

    def __post_init__(self) -> None:
        self.repo = Path(run_git(self.repo, ["rev-parse", "--show-toplevel"]).strip())
        self.lock = _lock_for(self.repo)
        self.root = self.repo / ".acs" / "worktrees" / self.run_id
        self.result_branch = f"acs/{self.run_id}/result"
        self.result_worktree = self.root / "_result"

    # ------------------------------------------------------------------ setup / teardown
    def ensure_excluded(self) -> None:
        """Keep ``.acs/`` out of ``git status`` without editing tracked files."""
        common = Path(run_git(self.repo, ["rev-parse", "--git-common-dir"]).strip())
        if not common.is_absolute():
            common = (self.repo / common).resolve()
        exclude = common / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        if ".acs/" not in existing.split():
            with exclude.open("a", encoding="utf-8") as fh:
                fh.write(("\n" if existing and not existing.endswith("\n") else "") + ".acs/\n")

    def head_sha(self, ref: str = "HEAD") -> str:
        return run_git(self.repo, ["rev-parse", "--verify", f"{ref}^{{commit}}"]).strip()

    def current_branch(self) -> str:
        return run_git(self.repo, ["rev-parse", "--abbrev-ref", "HEAD"]).strip()

    def init_result(self, base_sha: str) -> None:
        with self.lock:
            self.root.mkdir(parents=True, exist_ok=True)
            if not self.result_worktree.exists():
                exists = run_git(self.repo, ["branch", "--list", self.result_branch]).strip()
                if exists:
                    run_git(self.repo, ["worktree", "add", str(self.result_worktree), self.result_branch])
                else:
                    run_git(
                        self.repo,
                        ["worktree", "add", "-b", self.result_branch, str(self.result_worktree), base_sha],
                    )

    def reconcile(self) -> None:
        with self.lock:
            run_git(self.repo, ["worktree", "prune"], check=False)

    # ------------------------------------------------------------------ hypotheses
    def branch_name(self, dag_node_id: str, branch_id: str) -> str:
        return f"acs/{self.run_id}/{dag_node_id}/{branch_id}"

    def create(self, dag_node_id: str, branch_id: str, base_ref: str) -> tuple[Path, str]:
        branch = self.branch_name(dag_node_id, branch_id)
        path = self.root / branch_id
        with self.lock:
            if path.exists():
                return path, branch
            self.root.mkdir(parents=True, exist_ok=True)
            run_git(self.repo, ["worktree", "add", "-b", branch, str(path), base_ref])
        return path, branch

    def snapshot(self, worktree: Path, message: str) -> str:
        """Commit the worktree state on its hypothesis branch (needed for child bases and partial diffs)."""
        with self.lock:
            run_git(worktree, ["add", "-A"])
            staged = run_git(worktree, ["diff", "--cached", "--name-only"]).strip()
            if staged:
                run_git(worktree, ["commit", "-q", "--no-verify", "-m", message])
            return run_git(worktree, ["rev-parse", "HEAD"]).strip()

    def diff(self, worktree: Path, base_ref: str) -> str:
        with self.lock:
            run_git(worktree, ["add", "-A"])
            return run_git(worktree, ["diff", "--cached", base_ref])

    def changed_paths(self, worktree: Path, base_ref: str) -> list[str]:
        with self.lock:
            run_git(worktree, ["add", "-A"])
            out = run_git(worktree, ["diff", "--cached", "--name-only", base_ref])
        return [p for p in out.splitlines() if p.strip()]

    def result_head(self) -> str:
        return run_git(self.result_worktree, ["rev-parse", "HEAD"]).strip()

    def promote(self, worktree: Path, branch: str, message: str) -> str:
        """Commit the winning worktree and merge it onto the run's result branch."""
        with self.lock:
            run_git(worktree, ["add", "-A"])
            if run_git(worktree, ["diff", "--cached", "--name-only"]).strip():
                run_git(worktree, ["commit", "-q", "--no-verify", "-m", message])
            try:
                run_git(self.result_worktree, ["merge", "--no-ff", "--no-verify", "-q", "-m", message, branch])
            except GitError:
                run_git(self.result_worktree, ["merge", "--abort"], check=False)
                raise
            return self.result_head()

    def remove(self, worktree: Path | None, branch: str | None) -> None:
        with self.lock:
            if worktree is not None and Path(worktree).exists():
                run_git(self.repo, ["worktree", "remove", "--force", "--force", str(worktree)], check=False)
            if branch:
                run_git(self.repo, ["branch", "-D", branch], check=False)
            run_git(self.repo, ["worktree", "prune"], check=False)

    def remove_result_worktree(self) -> None:
        """Keep the result *branch*, drop its checkout."""
        with self.lock:
            if self.result_worktree.exists():
                run_git(self.repo, ["worktree", "remove", "--force", str(self.result_worktree)], check=False)
            run_git(self.repo, ["worktree", "prune"], check=False)

    def acs_branches(self) -> list[str]:
        out = run_git(self.repo, ["branch", "--list", f"acs/{self.run_id}/*", "--format=%(refname:short)"])
        return sorted(b.strip() for b in out.splitlines() if b.strip())

    def worktrees(self) -> list[str]:
        out = run_git(self.repo, ["worktree", "list", "--porcelain"])
        return [ln.split(" ", 1)[1] for ln in out.splitlines() if ln.startswith("worktree ")]
