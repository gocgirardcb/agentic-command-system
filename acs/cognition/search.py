"""Branch & Score maths: ToT propose-k, LATS value blending, GoT aggregation hand-off (R-1.2, R-4.3).

* ToT (princeton-nlp/tree-of-thought-llm): one *propose* call yields k candidates (cheaper than k samples).
* LATS (andyz245/LanguageAgentTreeSearch): ``V = lambda * LM_score + (1 - lambda) * self_consistency``;
  lambda defaults to 0.8 (the paper's programming setting). This *lookahead* value only ranks candidates
  before execution; post-execution reward comes from deterministic VERIFY results (RESEARCH K-2).
* GoT (spcl/graph-of-thoughts): KeepBestN + Aggregate - strongest sub-ideas are merged into the top plan.
"""

from __future__ import annotations

import re
from collections import Counter

from acs.schemas.envelope import Candidate


def _norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-") or "unknown"


def self_consistency(candidates: list[Candidate]) -> list[float]:
    """Fraction of proposals that share each candidate's approach family (LATS self-consistency term)."""
    if not candidates:
        return []
    keys = [_norm_key(c.approach_key) for c in candidates]
    counts = Counter(keys)
    n = len(candidates)
    return [counts[k] / n for k in keys]


def lookahead_values(candidates: list[Candidate], lam: float) -> list[float]:
    sc = self_consistency(candidates)
    return [round(lam * c.lm_score + (1 - lam) * s, 6) for c, s in zip(candidates, sc, strict=True)]


def keep_best_n(candidates: list[Candidate], values: list[float], n: int) -> list[tuple[Candidate, float]]:
    """GoT KeepBestN with stable ordering (ties keep proposal order)."""
    ranked = sorted(enumerate(zip(candidates, values, strict=True)), key=lambda t: (-t[1][1], t[0]))
    seen: set[str] = set()
    out: list[tuple[Candidate, float]] = []
    for _, (cand, val) in ranked:
        sig = _norm_key(cand.title) + "|" + _norm_key(cand.plan[:200])
        if sig in seen:  # ToT: duplicate thoughts within a step score zero -> drop
            continue
        seen.add(sig)
        out.append((cand, val))
        if len(out) >= n:
            break
    return out


def apply_aggregation(top: Candidate, merged_plan: str | None) -> Candidate:
    """GoT Aggregate: fold the merged plan into the top-ranked candidate."""
    if not merged_plan or not merged_plan.strip():
        return top
    return top.model_copy(update={"plan": merged_plan.strip()})
