"""LLM-facing output schemas. Every reasoning turn returns one of these, validated by Pydantic AI (R-3.2),
then wrapped into the corresponding command envelope. All carry ``hypothesis`` + ``falsifiable_check``
(R-3.5.1). Constraints live in validators, not JSON-schema keywords (Claude strips min/max - RESEARCH §3.3).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from acs.schemas.dag import Dag, DagNode
from acs.schemas.envelope import Candidate, check_relative_target


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hypothesis: str = Field(description="What you believe this step will establish")
    falsifiable_check: str = Field(description="Concrete observation that would prove the hypothesis wrong")

    @field_validator("hypothesis", "falsifiable_check")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("must be a non-empty, testable statement")
        return v.strip()


class DecomposeOutput(_Out):
    nodes: list[DagNode] = Field(description="Flat dependency DAG; ids E1..En; deps reference earlier ids")

    @field_validator("nodes")
    @classmethod
    def _dag(cls, v: list[DagNode]) -> list[DagNode]:
        Dag(nodes=v)  # acyclic, unique ids, declared placeholders
        return v


class BranchOutput(_Out):
    candidates: list[Candidate]

    @field_validator("candidates")
    @classmethod
    def _some(cls, v: list[Candidate]) -> list[Candidate]:
        if not v:
            raise ValueError("propose at least one candidate approach")
        return v


class AggregateOutput(_Out):
    merged_plan: str = Field(description="The top plan improved with the strongest compatible sub-ideas of the others")


class SynthStepOutput(_Out):
    thought: str
    action: Literal["read", "edit", "finish"]
    paths: list[str] = Field(default_factory=list, description="Files to read (action=read)")
    edits: str = Field("", description="SEARCH/REPLACE blocks (action=edit)")

    @field_validator("paths")
    @classmethod
    def _paths(cls, v: list[str]) -> list[str]:
        return [check_relative_target(p) for p in v]

    @field_validator("edits")
    @classmethod
    def _edits(cls, v: str, info) -> str:
        return v


class ReflectOutput(_Out):
    root_cause: str = Field(description="Causal explanation of the failure, grounded in the observed output")
    falsified_assumption: str = Field(description="The specific assumption the failure disproved")
    suggested: Literal["refine", "backtrack"] = Field(
        description="refine = the approach is right but the patch is slightly wrong; backtrack = approach is wrong"
    )


class CritiqueItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criterion: str
    passed: bool
    reason: str


class CritiqueOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[CritiqueItem]
