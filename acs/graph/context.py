"""Prompt assembly for each reasoning role. Workspace content is always framed as untrusted data."""

from __future__ import annotations

import re

from acs.cognition.untrusted import frame
from acs.schemas.dag import DagNode, resolve_placeholders
from acs.schemas.envelope import Candidate
from acs.schemas.state import ArtifactRef, HypothesisNode

_SKIP_SUFFIX = (".lock", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".gz", ".whl", ".so", ".pyc")
_CODE_SUFFIX = (".py", ".ts", ".tsx", ".js", ".go", ".rs", ".java", ".rb", ".toml", ".cfg", ".md", ".json", ".yaml", ".yml")


def choose_inspect_paths(goal: str, tracked: list[str], limit: int = 30) -> list[str]:
    words = {w.lower() for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", goal)}
    scored: list[tuple[int, int, str]] = []
    for idx, path in enumerate(tracked):
        low = path.lower()
        if low.endswith(_SKIP_SUFFIX) or "/." in "/" + low:
            continue
        stem = re.split(r"[/.]", low)
        score = 0
        if path in goal:
            score += 10
        score += 3 * len(words.intersection(stem))
        if low.endswith(_CODE_SUFFIX):
            score += 1
        if low.startswith(("tests/", "test/")) or "/tests/" in low or low.split("/")[-1].startswith("test_"):
            score += 1
        if low in ("readme.md", "pyproject.toml", "package.json", "setup.cfg"):
            score += 2
        scored.append((score, idx, path))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [p for _, _, p in scored[:limit]]


def context_block(ctx: dict, max_files: int = 30) -> str:
    parts = []
    tracked = ctx.get("tracked_files", [])
    if tracked:
        parts.append("TRACKED FILES:\n" + "\n".join(tracked[:300]))
    for f in ctx.get("files", [])[:max_files]:
        parts.append(frame(f["path"], f["content"], 8000))
    if ctx.get("git_log"):
        parts.append(frame("git log", ctx["git_log"], 3000))
    if ctx.get("git_diff"):
        parts.append(frame("recent git diff", ctx["git_diff"], 4000))
    return "\n\n".join(parts)


def node_block(node: DagNode, artifacts: dict[str, ArtifactRef]) -> str:
    rendered = {k: v.render() for k, v in artifacts.items()}
    lines = [
        f"DAG NODE {node.id}: {resolve_placeholders(node.goal, rendered)}",
        f"targets: {', '.join(node.targets) or '(unspecified)'}",
        f"ambiguity: {node.ambiguity}",
        "verification criteria:\n" + ("\n".join(f"- {c}" for c in node.verification_criteria) or "- (none)"),
        "verify commands:\n" + ("\n".join(f"- {c}" for c in node.verify) or "- (none)"),
    ]
    if node.inputs:
        lines.append("inputs: " + ", ".join(resolve_placeholders(i, rendered) for i in node.inputs))
    ups = [rendered[d] for d in node.deps if d in rendered]
    if ups:
        lines.append("upstream artifacts:\n" + "\n".join(f"- {u}" for u in ups))
    return "\n".join(lines)


def reflections_block(reflections: list[str]) -> str:
    if not reflections:
        return "PRIOR REFLECTIONS: none"
    return "PRIOR REFLECTIONS (do not repeat these mistakes):\n" + "\n".join(f"- {r}" for r in reflections)


def hypothesis_block(h: HypothesisNode) -> str:
    return (
        f"ACTIVE HYPOTHESIS {h.branch_id} (parent {h.parent_branch}, depth {h.depth}): {h.title}\n"
        f"plan: {h.plan}\nhypothesis: {h.hypothesis}\nfalsifiable check: {h.falsifiable_check}\n"
        f"verify: {', '.join(h.verify) or '(node defaults)'}"
    )


def decompose_prompt(goal: str, ctx: dict) -> str:
    return f"GOAL:\n{goal}\n\nREPOSITORY CONTEXT:\n{context_block(ctx)}\n\nProduce the dependency DAG."


def branch_prompt(goal: str, node_txt: str, ctx: dict, reflections: list[str], k: int, parent: HypothesisNode | None) -> str:
    parent_txt = ""
    if parent is not None:
        parent_txt = (
            f"\n\nEXPANDING FROM FAILED HYPOTHESIS {parent.branch_id} (its code changes are the starting point):\n"
            f"{parent.plan}\nIts best partial reward was {parent.best_reward:.2f}. Propose refinements or alternatives."
        )
    return (
        f"GOAL:\n{goal}\n\n{node_txt}\n\n{reflections_block(reflections)}{parent_txt}\n\n"
        f"REPOSITORY CONTEXT:\n{context_block(ctx, 15)}\n\nPropose exactly {k} candidate approach(es)."
    )


def aggregate_prompt(goal: str, node_txt: str, ranked: list[tuple[Candidate, float]]) -> str:
    listed = "\n\n".join(
        f"#{i} (value {v:.2f}) {c.title} [{c.approach_key}]\n{c.plan}" for i, (c, v) in enumerate(ranked, start=1)
    )
    return f"GOAL:\n{goal}\n\n{node_txt}\n\nRANKED CANDIDATES (top first):\n{listed}\n\nMerge into an improved plan for #1."


def synth_prompt(goal: str, node_txt: str, hyp: HypothesisNode, reflections: list[str], observations: list[str],
                 ctx: dict, step: int, max_steps: int) -> str:  # fmt: skip
    obs = "\n\n".join(observations[-12:]) or "(no steps yet - start by reading the files you need, then edit)"
    return (
        f"GOAL:\n{goal}\n\n{node_txt}\n\n{hypothesis_block(hyp)}\n\n{reflections_block(reflections)}\n\n"
        f"REPOSITORY CONTEXT (at branch base):\n{context_block(ctx, 10)}\n\n"
        f"REACT TRANSCRIPT SO FAR:\n{obs}\n\nStep {step + 1} of at most {max_steps}. Choose the next action."
    )


def reflect_prompt(goal: str, node_txt: str, hyp: HypothesisNode, reflections: list[str], failure: str) -> str:
    return (
        f"GOAL:\n{goal}\n\n{node_txt}\n\n{hypothesis_block(hyp)}\n\n{reflections_block(reflections)}\n\n"
        f"FAILED VERIFICATION OUTPUT:\n{frame('verify output', failure, 10000)}\n\nWrite the post-mortem."
    )
