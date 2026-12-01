"""ReWOO-style dependency DAG (R-1.1, R-4.2).

Flat, id-referenced node list (Claude structured outputs reject recursive schemas - RESEARCH §3.3).
Placeholders ``#E<n>`` in ``inputs``/``goal`` refer to the artifact outputs of completed nodes.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NODE_ID_RE = re.compile(r"^E[1-9][0-9]*$")
PLACEHOLDER_RE = re.compile(r"#(E[1-9][0-9]*)\b")


class DagNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(description="Node id like E1, E2, ... (ReWOO evidence label)")
    goal: str
    targets: list[str] = Field(default_factory=list, description="Relative paths this node is expected to change")
    deps: list[str] = Field(default_factory=list)
    inputs: list[str] = Field(default_factory=list, description="Placeholders like #E1 for upstream artifacts")
    verification_criteria: list[str] = Field(default_factory=list)
    verify: list[str] = Field(default_factory=list, description="Deterministic check commands")
    rubric: list[str] = Field(default_factory=list, description="Optional LLM-rubric checks for VERIFY tier 2")
    ambiguity: Literal["deterministic", "ambiguous"] = "deterministic"
    owned_files: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not NODE_ID_RE.match(v):
            raise ValueError(f"DAG node ids must look like E1, E2, ...; got {v!r}")
        return v

    @field_validator("targets", "owned_files")
    @classmethod
    def _paths(cls, v: list[str]) -> list[str]:
        from acs.schemas.envelope import check_relative_target

        return [check_relative_target(p) for p in v]

    def placeholders(self) -> set[str]:
        refs = set()
        for text in [self.goal, *self.inputs]:
            refs.update(PLACEHOLDER_RE.findall(text))
        return refs

    def files(self) -> set[str]:
        return set(self.owned_files or self.targets)


class Dag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[DagNode]

    @model_validator(mode="after")
    def _validate(self) -> Dag:
        if not self.nodes:
            raise ValueError("DAG must contain at least one node")
        ids = [n.id for n in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("DAG node ids must be unique")
        known = set(ids)
        for n in self.nodes:
            if n.id in n.deps:
                raise ValueError(f"{n.id} depends on itself")
            unknown = set(n.deps) - known
            if unknown:
                raise ValueError(f"{n.id} depends on unknown nodes {sorted(unknown)}")
            undeclared = n.placeholders() - set(n.deps)
            if undeclared:
                raise ValueError(f"{n.id} references {sorted(undeclared)} without declaring them as deps")
        self.topological_order()  # raises on cycles
        return self

    def by_id(self) -> dict[str, DagNode]:
        return {n.id: n for n in self.nodes}

    def topological_order(self) -> list[str]:
        indeg = {n.id: len(set(n.deps)) for n in self.nodes}
        children: dict[str, list[str]] = {n.id: [] for n in self.nodes}
        for n in self.nodes:
            for d in set(n.deps):
                children[d].append(n.id)
        ready = sorted([i for i, d in indeg.items() if d == 0], key=_node_num)
        order: list[str] = []
        while ready:
            cur = ready.pop(0)
            order.append(cur)
            for c in children[cur]:
                indeg[c] -= 1
                if indeg[c] == 0:
                    ready.append(c)
                    ready.sort(key=_node_num)
        if len(order) != len(self.nodes):
            raise ValueError("DAG contains a cycle")
        return order

    def ready(self, done: set[str], blocked: set[str] | None = None) -> list[str]:
        """Nodes whose deps are all done, not themselves done/blocked, in topological order."""
        blocked = blocked or set()
        nodes = self.by_id()
        return [
            nid
            for nid in self.topological_order()
            if nid not in done and nid not in blocked and set(nodes[nid].deps) <= done
        ]

    def parallel_batch(self, done: set[str], blocked: set[str] | None = None) -> list[str]:
        """Ready nodes with pairwise-disjoint owned files (overlaps are serialized - PLAN §4.2)."""
        nodes = self.by_id()
        batch: list[str] = []
        claimed: set[str] = set()
        for nid in self.ready(done, blocked):
            files = nodes[nid].files()
            if not files and batch:
                continue  # unknown footprint -> run alone
            if batch and not nodes[batch[0]].files():
                break
            if files & claimed:
                continue
            batch.append(nid)
            claimed |= files
        return batch

    def downstream_of(self, nid: str) -> set[str]:
        out: set[str] = set()
        frontier = [nid]
        while frontier:
            cur = frontier.pop()
            for n in self.nodes:
                if cur in n.deps and n.id not in out:
                    out.add(n.id)
                    frontier.append(n.id)
        return out


def _node_num(nid: str) -> int:
    return int(nid[1:])


def resolve_placeholders(text: str, artifacts: dict[str, str]) -> str:
    """Substitute ``#E<n>`` with the rendered artifact of node E<n> (any number of digits)."""

    def _sub(m: re.Match[str]) -> str:
        key = m.group(1)
        return f"[{key}: {artifacts[key]}]" if key in artifacts else m.group(0)

    return PLACEHOLDER_RE.sub(_sub, text)
