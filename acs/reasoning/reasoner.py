"""Reasoner port + Pydantic AI implementation (R-3.2, D-1, D-10).

One Pydantic AI ``Agent`` per role with a typed ``output_type``; validation failures are retried by the model
(``retries``). Forced tool choice is never used (rejected by current Claude models - RESEARCH §3.3).
Tests swap models for ``FunctionModel``/``TestModel`` - no LLM calls (``ALLOW_MODEL_REQUESTS=False``).
"""

from __future__ import annotations

import os
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.models import Model

from acs.config import AcsConfig
from acs.reasoning import prompts
from acs.reasoning.outputs import (
    AggregateOutput,
    BranchOutput,
    CritiqueOutput,
    DecomposeOutput,
    ReflectOutput,
    SynthStepOutput,
)
from acs.runtime.rubric.base import Purpose
from acs.schemas.results import RubricItemResult, RubricResult

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

ROLES = ("planner", "brancher", "aggregator", "builder", "reflector", "critic")


class Reasoner:
    """Typed reasoning calls used by the graph nodes. Each returns a validated output model."""

    def __init__(self, config: AcsConfig, models: dict[str, Model | str] | None = None):
        models = models or {}
        default = {
            "planner": config.planner_model,
            "brancher": config.planner_model,
            "aggregator": config.planner_model,
            "builder": config.builder_model,
            "reflector": config.builder_model,
            "critic": config.critic_model,
        }
        spec: dict[str, tuple[str, type]] = {
            "planner": (prompts.PLANNER, DecomposeOutput),
            "brancher": (prompts.BRANCHER, BranchOutput),
            "aggregator": (prompts.AGGREGATOR, AggregateOutput),
            "builder": (prompts.BUILDER, SynthStepOutput),
            "reflector": (prompts.REFLECTOR, ReflectOutput),
            "critic": (prompts.CRITIC, CritiqueOutput),
        }
        self.agents: dict[str, Agent[Any, Any]] = {}
        for role, (system, out) in spec.items():
            self.agents[role] = Agent(
                models.get(role, default[role]),
                output_type=out,
                instructions=system,
                retries=config.output_retries,
                name=f"acs-{role}",
                defer_model_check=True,
            )
        self.calls: dict[str, int] = dict.fromkeys(ROLES, 0)

    async def _run(self, role: str, prompt: str):
        self.calls[role] += 1
        result = await self.agents[role].run(prompt)
        return result.output

    async def decompose(self, prompt: str) -> DecomposeOutput:
        return await self._run("planner", prompt)

    async def propose(self, prompt: str) -> BranchOutput:
        return await self._run("brancher", prompt)

    async def aggregate(self, prompt: str) -> AggregateOutput:
        return await self._run("aggregator", prompt)

    async def synth_step(self, prompt: str) -> SynthStepOutput:
        return await self._run("builder", prompt)

    async def reflect(self, prompt: str) -> ReflectOutput:
        return await self._run("reflector", prompt)

    async def critique(self, prompt: str) -> CritiqueOutput:
        return await self._run("critic", prompt)


class ReasonerRubricRunner:
    """Rubric runner backed by the critic agent (used when ``rubric_runner='reasoner'``, e.g. without Node).

    Criteria prefixed ``js:`` are not supported here and fail closed.
    """

    name = "reasoner"

    def __init__(self, reasoner: Reasoner):
        self.reasoner = reasoner

    async def evaluate(self, subject: str, criteria: list[str], purpose: Purpose) -> RubricResult:
        if not criteria:
            return RubricResult(passed=True)
        llm_criteria = [c for c in criteria if not c.startswith("js:")]
        listed = "\n".join(f"{i}. {c}" for i, c in enumerate(llm_criteria, start=1))
        prompt = f"PURPOSE: {purpose}\n\nCRITERIA:\n{listed}\n\nSUBJECT:\n{subject}"
        try:
            out = await self.reasoner.critique(prompt) if llm_criteria else CritiqueOutput(items=[])
        except Exception as exc:  # noqa: BLE001 - fail closed
            return RubricResult(passed=False, error=f"critic call failed: {exc}")
        items: list[RubricItemResult] = []
        by_text = {i.criterion.strip(): i for i in out.items}
        for idx, crit in enumerate(criteria):
            if crit.startswith("js:"):
                items.append(RubricItemResult(criterion=crit, passed=False, reason="js assertions need promptfoo"))
                continue
            got = by_text.get(crit.strip())
            if got is None and idx < len(out.items):
                got = out.items[idx]
            if got is None:
                items.append(RubricItemResult(criterion=crit, passed=False, reason="critic did not assess"))
            else:
                items.append(RubricItemResult(criterion=crit, passed=got.passed, score=float(got.passed), reason=got.reason))
        return RubricResult(passed=all(i.passed for i in items), items=items)
