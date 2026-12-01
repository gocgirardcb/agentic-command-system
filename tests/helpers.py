"""Test harness: scripted Pydantic AI models (no LLM calls), fixture git repos, convenience builders."""

from __future__ import annotations

import subprocess
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic_ai.messages import ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from acs.config import AcsConfig
from acs.reasoning.reasoner import Reasoner, ReasonerRubricRunner

Item = dict | Callable[[str], dict]


class Script:
    """Per-role queues of structured outputs. Items may be dicts or ``fn(prompt) -> dict``."""

    def __init__(self, **roles: list[Item]):
        self.queues: dict[str, deque[Item]] = {r: deque(v) for r, v in roles.items()}
        self.prompts: dict[str, list[str]] = {}

    def add(self, role: str, *items: Item) -> Script:
        self.queues.setdefault(role, deque()).extend(items)
        return self

    def model(self, role: str) -> FunctionModel:
        def fn(messages, info: AgentInfo) -> ModelResponse:
            prompt = ""
            for m in messages:
                for part in getattr(m, "parts", []):
                    if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                        prompt = part.content
            self.prompts.setdefault(role, []).append(prompt)
            q = self.queues.get(role)
            if not q:
                raise AssertionError(f"script exhausted for role {role!r}; prompt was:\n{prompt[:2000]}")
            item = q.popleft()
            data = item(prompt) if callable(item) else item
            return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=data)])

        return FunctionModel(fn, model_name=f"scripted-{role}")

    def reasoner(self, config: AcsConfig) -> Reasoner:
        roles = ("planner", "brancher", "aggregator", "builder", "reflector", "critic")
        return Reasoner(config, models={r: self.model(r) for r in roles})

    def remaining(self) -> dict[str, int]:
        return {r: len(q) for r, q in self.queues.items() if q}


def critic_verdict(passed: bool = True, fail_reason: str = "does not satisfy the goal") -> Callable[[str], dict]:
    """Critic output assessing every numbered criterion found in the prompt."""

    def fn(prompt: str) -> dict:
        crits = []
        section = prompt.split("CRITERIA:", 1)[-1].split("SUBJECT:", 1)[0]
        for line in section.strip().splitlines():
            if ". " in line and line.split(". ", 1)[0].isdigit():
                crits.append(line.split(". ", 1)[1])
        return {"items": [{"criterion": c, "passed": passed, "reason": "ok" if passed else fail_reason} for c in crits]}

    return fn


def acs_config(**overrides: Any) -> AcsConfig:
    base = dict(sandbox="local", allow_unsafe_local_sandbox=True, rubric_runner="reasoner", command_timeout=120.0)
    base.update(overrides)
    return AcsConfig(**base)


def make_rubric(reasoner: Reasoner) -> ReasonerRubricRunner:
    return ReasonerRubricRunner(reasoner)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def make_repo(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "dev@example.com")
    git(root, "config", "user.name", "Dev")
    git(root, "config", "commit.gpgsign", "false")
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "initial")
    return root


CALC_FILES = {
    "calc.py": "def add(a, b):\n    return a - b\n\n\ndef mul(a, b):\n    return a * b\n",
    "tests/test_calc.py": (
        "from calc import add, mul\n\n\n"
        "def test_add():\n    assert add(2, 3) == 5\n    assert add(-1, 1) == 0\n\n\n"
        "def test_mul():\n    assert mul(2, 3) == 6\n"
    ),
    "README.md": "# calc\n",
}

PYTEST = "python -m pytest -q -p no:cacheprovider tests"


def edit_block(path: str, search: str, replace: str) -> str:
    return f"{path}\n<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"


# ----------------------------------------------------------------------------- output builders
def dag_out(*nodes: dict, hypothesis: str = "The goal decomposes into the listed nodes") -> dict:
    return {"hypothesis": hypothesis, "falsifiable_check": "each node's verify commands pass", "nodes": list(nodes)}


def node(nid: str, goal: str, verify: list[str], targets: list[str] | None = None, deps: list[str] | None = None,
         ambiguity: str = "deterministic", **extra: Any) -> dict:  # fmt: skip
    return {"id": nid, "goal": goal, "targets": targets or [], "deps": deps or [], "verify": verify,
            "verification_criteria": extra.pop("criteria", [f"{goal} works"]), "ambiguity": ambiguity,
            "owned_files": targets or [], **extra}  # fmt: skip


def cand(title: str, key: str, score: float, plan: str = "", verify: list[str] | None = None,
         targets: list[str] | None = None) -> dict:  # fmt: skip
    return {"title": title, "approach_key": key, "plan": plan or title, "hypothesis": f"{title} fixes the node",
            "falsifiable_check": "the verify commands fail", "targets": targets or [], "verify": verify or [],
            "lm_score": score}  # fmt: skip


def branch_out(*cands: dict) -> dict:
    return {"hypothesis": "one candidate passes verification", "falsifiable_check": "all candidates fail",
            "candidates": list(cands)}  # fmt: skip


def step(action: str, paths: list[str] | None = None, edits: str = "", thought: str = "think") -> dict:
    return {"hypothesis": "this step moves the hypothesis forward", "falsifiable_check": "the observation contradicts it",
            "thought": thought, "action": action, "paths": paths or [], "edits": edits}  # fmt: skip


def reflect_out(cause: str, assumption: str, suggested: str = "backtrack") -> dict:
    return {"hypothesis": "a different change will pass", "falsifiable_check": "verify still fails",
            "root_cause": cause, "falsified_assumption": assumption, "suggested": suggested}  # fmt: skip


def aggregate_out(plan: str) -> dict:
    return {"hypothesis": "merged plan is stronger", "falsifiable_check": "merged plan fails verify", "merged_plan": plan}
