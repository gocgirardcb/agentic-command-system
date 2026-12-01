"""Typed tool results returned by the seven MCP command tools (observations in the ReAct sense)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class FileView(BaseModel):
    path: str
    content: str
    truncated: bool = False


class InspectResult(BaseModel):
    files: list[FileView] = Field(default_factory=list)
    matches: list[str] = Field(default_factory=list)
    git_log: str = ""
    git_diff: str = ""
    tracked_files: list[str] = Field(default_factory=list)


class DecomposeResult(BaseModel):
    order: list[str]
    node_count: int


class BranchResult(BaseModel):
    created: list[str]
    selected: str | None
    values: dict[str, float] = Field(default_factory=dict)


class SynthResult(BaseModel):
    action: str
    applied: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    observations: list[str] = Field(default_factory=list)
    worktree: str = ""


class CommandRun(BaseModel):
    command: str
    exit_code: int
    output: str
    blocked: bool = False
    classification: str = "safe"


class RubricItemResult(BaseModel):
    criterion: str
    passed: bool
    score: float = 0.0
    reason: str = ""


class RubricResult(BaseModel):
    passed: bool
    items: list[RubricItemResult] = Field(default_factory=list)
    error: str | None = None

    @property
    def pass_fraction(self) -> float:
        if not self.items:
            return 1.0 if self.passed else 0.0
        return sum(1 for i in self.items if i.passed) / len(self.items)

    def failure_text(self) -> str:
        if self.error:
            return f"rubric runner error: {self.error}"
        return "\n".join(f"- FAILED: {i.criterion}: {i.reason}" for i in self.items if not i.passed)


class VerifyResult(BaseModel):
    passed: bool
    reward: float
    runs: list[CommandRun] = Field(default_factory=list)
    rubric: RubricResult | None = None
    blocked_reason: str | None = None
    failure_output: str = ""


class ReflectResult(BaseModel):
    decision: Literal["refine", "backtrack", "escalate"]
    error_hash: str
    pruned: bool = False
    next_branch: str | None = None
    needs_expansion_from: str | None = None
    breaker: str | None = None
    reason: str = ""


class CheckpointResult(BaseModel):
    passed: bool
    commit_sha: str | None = None
    critique: RubricResult | None = None
    failure_output: str = ""
    changed_paths: list[str] = Field(default_factory=list)
