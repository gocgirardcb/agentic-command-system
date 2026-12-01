"""Strict JSON envelopes for the seven ACS commands (R-3.2, R-3.4, R-3.5.1, R-4, R-7.1).

Every envelope carries *exactly* the brief's base field set (``branch_id``, ``parent_branch``, ``cmd``,
``target``, ``hypothesis``, ``falsifiable_check``, ``prior_reflections``, ``verify``) plus a typed,
command-specific ``args`` payload (PLAN §9 Q-7). ``args`` is optional on the wire so the brief's sample
envelope validates unchanged.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from acs.schemas.dag import DagNode

Command = Literal["INSPECT", "DECOMPOSE", "BRANCH", "SYNTH", "VERIFY", "REFLECT", "CHECKPOINT"]
COMMANDS: tuple[str, ...] = ("INSPECT", "DECOMPOSE", "BRANCH", "SYNTH", "VERIFY", "REFLECT", "CHECKPOINT")


def check_relative_target(value: str) -> str:
    """Plain relative paths only (R-3.1): no absolute paths, no parent traversal, no NUL bytes."""
    v = value.strip()
    if not v:
        raise ValueError("target must not be empty")
    if "\x00" in v:
        raise ValueError("target must not contain NUL bytes")
    norm = v.replace("\\", "/")
    if norm.startswith("/") or norm.startswith("~") or (len(norm) > 1 and norm[1] == ":"):
        raise ValueError(f"target must be a relative workspace path, got {value!r}")
    if any(part == ".." for part in norm.split("/")):
        raise ValueError(f"target must not traverse outside the workspace: {value!r}")
    return v


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------------------------
# Command-specific args
# --------------------------------------------------------------------------------------------


class InspectArgs(_Strict):
    paths: list[str] = Field(default_factory=list, description="Relative file paths or globs to read")
    query: str | None = Field(None, description="Optional literal text to search for in tracked files")
    git_log_n: int = 5

    @field_validator("paths")
    @classmethod
    def _paths(cls, v: list[str]) -> list[str]:
        return [check_relative_target(p) for p in v]


class DecomposeArgs(_Strict):
    nodes: list[DagNode]


class Candidate(_Strict):
    title: str
    approach_key: str = Field(description="Short label of the approach family (used for self-consistency)")
    plan: str
    hypothesis: str
    falsifiable_check: str
    targets: list[str] = Field(default_factory=list)
    verify: list[str] = Field(default_factory=list)
    lm_score: float = Field(0.5, description="Lookahead value estimate in [0, 1]")

    @field_validator("lm_score")
    @classmethod
    def _score(cls, v: float) -> float:
        return min(1.0, max(0.0, float(v)))

    @field_validator("targets")
    @classmethod
    def _targets(cls, v: list[str]) -> list[str]:
        return [check_relative_target(p) for p in v]


class BranchArgs(_Strict):
    dag_node_id: str
    candidates: list[Candidate]
    merged_plan: str | None = Field(None, description="GoT-style aggregation of the strongest sub-ideas")


class SynthArgs(_Strict):
    dag_node_id: str
    thought: str = ""
    action: Literal["read", "edit", "finish"]
    paths: list[str] = Field(default_factory=list)
    edits: str = Field("", description="Aider-style SEARCH/REPLACE blocks")

    @field_validator("paths")
    @classmethod
    def _paths(cls, v: list[str]) -> list[str]:
        return [check_relative_target(p) for p in v]


class VerifyArgs(_Strict):
    dag_node_id: str
    rubric: list[str] = Field(default_factory=list)


class ReflectArgs(_Strict):
    dag_node_id: str
    failure_output: str
    root_cause: str
    falsified_assumption: str
    suggested: Literal["refine", "backtrack"] = "backtrack"


class CheckpointArgs(_Strict):
    dag_node_id: str
    summary: str = ""


# --------------------------------------------------------------------------------------------
# Envelopes
# --------------------------------------------------------------------------------------------


class BaseEnvelope(_Strict):
    branch_id: str
    parent_branch: str
    cmd: Command
    target: str
    hypothesis: str
    falsifiable_check: str
    prior_reflections: list[str] = Field(default_factory=list)
    verify: list[str] = Field(default_factory=list)

    @field_validator("target")
    @classmethod
    def _target(cls, v: str) -> str:
        return check_relative_target(v)

    @field_validator("hypothesis", "falsifiable_check")
    @classmethod
    def _falsifiable(cls, v: str) -> str:
        # R-3.5.1 "Contract: Hypothesis -> Check": required on every turn, before touching a file.
        if not v or not v.strip():
            raise ValueError("every reasoning step must declare a hypothesis and a falsification condition")
        return v.strip()

    @field_validator("branch_id", "parent_branch")
    @classmethod
    def _ids(cls, v: str) -> str:
        v = v.strip()
        if not v or any(c.isspace() for c in v) or ":" in v or "$" in v:
            raise ValueError("branch ids are plain tokens like 'root' or 'E1-hyp-2' (no coordinate syntax)")
        return v


class InspectEnvelope(BaseEnvelope):
    cmd: Literal["INSPECT"]
    args: InspectArgs | None = None


class DecomposeEnvelope(BaseEnvelope):
    cmd: Literal["DECOMPOSE"]
    args: DecomposeArgs | None = None


class BranchEnvelope(BaseEnvelope):
    cmd: Literal["BRANCH"]
    args: BranchArgs | None = None


class SynthEnvelope(BaseEnvelope):
    cmd: Literal["SYNTH"]
    args: SynthArgs | None = None


class VerifyEnvelope(BaseEnvelope):
    cmd: Literal["VERIFY"]
    args: VerifyArgs | None = None


class ReflectEnvelope(BaseEnvelope):
    cmd: Literal["REFLECT"]
    args: ReflectArgs | None = None


class CheckpointEnvelope(BaseEnvelope):
    cmd: Literal["CHECKPOINT"]
    args: CheckpointArgs | None = None


Envelope = Annotated[
    InspectEnvelope
    | DecomposeEnvelope
    | BranchEnvelope
    | SynthEnvelope
    | VerifyEnvelope
    | ReflectEnvelope
    | CheckpointEnvelope,
    Field(discriminator="cmd"),
]

ENVELOPE_TYPES: dict[str, type[BaseEnvelope]] = {
    "INSPECT": InspectEnvelope,
    "DECOMPOSE": DecomposeEnvelope,
    "BRANCH": BranchEnvelope,
    "SYNTH": SynthEnvelope,
    "VERIFY": VerifyEnvelope,
    "REFLECT": ReflectEnvelope,
    "CHECKPOINT": CheckpointEnvelope,
}


def parse_envelope(data: dict | str) -> BaseEnvelope:
    """Validate any of the seven envelopes from a dict or JSON string."""
    from pydantic import TypeAdapter

    adapter: TypeAdapter[BaseEnvelope] = TypeAdapter(Envelope)
    if isinstance(data, str):
        return adapter.validate_json(data)
    return adapter.validate_python(data)
