"""Persisted reasoning state: hypothesis tree, episodic failures, artifacts, bundle (R-2, R-3.5, R-6.0)."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

HypStatus = Literal["open", "active", "passed", "failed", "pruned"]


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class HypothesisNode(BaseModel):
    branch_id: str
    parent_branch: str
    dag_node_id: str
    depth: int
    title: str = ""
    approach_key: str = ""
    plan: str = ""
    hypothesis: str
    falsifiable_check: str
    verify: list[str] = Field(default_factory=list)
    targets: list[str] = Field(default_factory=list)
    prior_value: float = 0.5
    visits: int = 0
    value_sum: float = 0.0
    refines: int = 0
    status: HypStatus = "open"
    worktree_path: str | None = None
    git_branch: str | None = None
    base_ref: str | None = None
    last_error_hash: str | None = None
    hash_streak: int = 0
    best_reward: float = 0.0

    @property
    def mean_value(self) -> float:
        return (self.prior_value + self.value_sum) / (1 + self.visits)


class HypothesisTree(BaseModel):
    """LATS-style search tree for one DAG node (R-2.1, R-1.4, R-5.4)."""

    dag_node_id: str
    nodes: dict[str, HypothesisNode] = Field(default_factory=dict)
    counter: int = 0
    root_visits: int = 0

    def new_id(self) -> str:
        self.counter += 1
        return f"{self.dag_node_id}-hyp-{self.counter}"

    def add(self, node: HypothesisNode) -> None:
        self.nodes[node.branch_id] = node

    def children(self, parent: str) -> list[HypothesisNode]:
        return [n for n in self.nodes.values() if n.parent_branch == parent]

    def frontier(self) -> list[HypothesisNode]:
        return [n for n in self.nodes.values() if n.status == "open"]

    def visits_of(self, branch_id: str) -> int:
        return self.root_visits if branch_id == "root" else self.nodes[branch_id].visits

    def uct(self, n: HypothesisNode, w: float) -> float:
        parent_visits = self.visits_of(n.parent_branch) if n.parent_branch in self.nodes else self.root_visits
        return n.mean_value + w * math.sqrt(math.log(1 + parent_visits) / (1 + n.visits))

    def select(self, w: float) -> HypothesisNode | None:
        """UCT selection over the open frontier; deterministic tie-break on creation order."""
        front = self.frontier()
        if not front:
            return None
        return max(front, key=lambda n: (round(self.uct(n, w), 12), -self._seq(n.branch_id)))

    def backprop(self, branch_id: str, reward: float) -> None:
        cur: str | None = branch_id
        while cur and cur in self.nodes:
            node = self.nodes[cur]
            node.visits += 1
            node.value_sum += reward
            cur = node.parent_branch if node.parent_branch != cur else None
        self.root_visits += 1

    def expansion_parent(self, max_depth: int) -> str | None:
        """Backtrack target when the frontier is empty: best failed (not pruned) node below max depth."""
        eligible = [n for n in self.nodes.values() if n.status == "failed" and n.depth < max_depth]
        if not eligible:
            return None
        best = max(eligible, key=lambda n: (n.best_reward, n.mean_value, -self._seq(n.branch_id)))
        return best.branch_id

    def expanded_parents(self) -> set[str]:
        return {n.parent_branch for n in self.nodes.values()}

    @staticmethod
    def _seq(branch_id: str) -> int:
        try:
            return int(branch_id.rsplit("-", 1)[-1])
        except ValueError:
            return 0


class EpisodicFailure(BaseModel):
    """Structured post-mortem (R-3.5.3). ``error_hash`` is computed in code, never by the LLM."""

    error_hash: str
    root_cause: str
    falsified_assumption: str
    branch_id: str
    dag_node_id: str
    verify_cmd: str = ""
    excerpt: str = ""
    ts: str = Field(default_factory=now_iso)

    def render(self) -> str:
        return f"{self.branch_id} failed [{self.error_hash}]: {self.root_cause} (falsified: {self.falsified_assumption})"


class ArtifactRef(BaseModel):
    """Output of a completed DAG node; the value a ``#E<n>`` placeholder resolves to (R-1.1)."""

    dag_node_id: str
    branch_id: str
    commit_sha: str
    changed_paths: list[str] = Field(default_factory=list)
    summary: str = ""

    def render(self) -> str:
        paths = ", ".join(self.changed_paths) or "no file changes"
        return f"commit {self.commit_sha[:10]} ({paths}) - {self.summary}"


class TriedHypothesis(BaseModel):
    branch_id: str
    parent_branch: str
    depth: int
    title: str
    hypothesis: str
    falsifiable_check: str
    status: str
    best_reward: float
    prior_value: float


class DiagnosticBundle(BaseModel):
    """Exception-only escalation payload (R-6.0)."""

    run_id: str
    dag_node_id: str
    breaker: Literal["error_hash_cycle", "tree_exhausted", "blast_radius", "budget", "internal_error"]
    reason: str
    tried: list[TriedHypothesis] = Field(default_factory=list)
    falsified_assumptions: list[str] = Field(default_factory=list)
    best_branch: str | None = None
    best_reward: float = 0.0
    best_partial_diff: str = ""
    trace_url: str | None = None
    resume_hint: str = ""
    ts: str = Field(default_factory=now_iso)
