"""Rubric runner protocol - VERIFY tier 2 and the CHECKPOINT adversarial critic (R-1.5, R-4.5, R-5.1)."""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from acs.schemas.results import RubricResult

Purpose = Literal["verify", "critic"]

# Held-out adversarial rubric: never shown to BRANCH/SYNTH prompts (RESEARCH K-3).
ADVERSARIAL_RUBRIC: tuple[str, ...] = (
    "The change fully satisfies the ORIGINAL GOAL and the node goal, not just the checks that were run.",
    "Edge cases implied by the goal (empty/invalid inputs, boundaries, error paths) are handled, not only the "
    "examples exercised by the tests.",
    "The change does not special-case or hard-code test inputs/expected values to make checks pass "
    "(no overfitting to narrow unit tests).",
    "There is no spec drift: no unrequested behaviour changes, removed functionality, or weakened/deleted tests.",
    "The change introduces no obvious security problems (hard-coded secrets, injection, unsafe deserialisation, "
    "path traversal, disabled TLS verification).",
)


@runtime_checkable
class RubricRunner(Protocol):
    name: str

    async def evaluate(self, subject: str, criteria: list[str], purpose: Purpose) -> RubricResult: ...


def build_subject(goal: str, node_goal: str, criteria: list[str], diff: str, evidence: str) -> str:
    """The artifact under review. Builder reasoning is deliberately excluded (Builder != Verifier)."""
    crit = "\n".join(f"- {c}" for c in criteria) or "- (none declared)"
    return (
        "You are reviewing a proposed code change produced by an autonomous agent.\n\n"
        f"ORIGINAL GOAL:\n{goal}\n\nNODE GOAL:\n{node_goal}\n\nDECLARED VERIFICATION CRITERIA:\n{crit}\n\n"
        f"DETERMINISTIC CHECK EVIDENCE:\n{evidence or '(none)'}\n\n"
        f"UNIFIED DIFF (the only thing that will be committed):\n{diff or '(empty diff)'}\n"
    )
