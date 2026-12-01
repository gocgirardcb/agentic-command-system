"""Plain-file reasoning state (R-2, R-3.1): everything lives under ``.acs/runs/<run_id>/``.

    run.json            goal, base sha/branch, result branch, status
    context.json        INSPECT observation
    dag.json            DECOMPOSE output
    envelopes.jsonl     every validated envelope (audit trail, R-3.3)
    trace.jsonl         JSONL mirror of the Langfuse tree
    nodes/<E>/tree.json, episodic.jsonl, artifact.json, diffs/<branch>.patch
    bundle/             diagnostic bundles (R-6.0)
    checkpoints.sqlite  LangGraph checkpointer (resume)
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from acs.schemas.dag import Dag
from acs.schemas.state import ArtifactRef, DiagnosticBundle, EpisodicFailure, HypothesisTree, now_iso

_LOCK = threading.RLock()


def new_run_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


class RunInfo(BaseModel):
    run_id: str
    goal: str
    repo: str
    base_sha: str
    base_branch: str
    result_branch: str
    status: str = "running"
    created: str = ""
    finished: str | None = None
    final_diff_stat: str = ""
    escalations: list[str] = []


class RunStore:
    def __init__(self, repo: Path, run_id: str):
        self.repo = repo
        self.run_id = run_id
        self.dir = repo / ".acs" / "runs" / run_id
        self.dir.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- primitives
    def _write_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + f".tmp{os.getpid()}{threading.get_ident()}")
        payload = data.model_dump(mode="json") if isinstance(data, BaseModel) else data
        tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        os.replace(tmp, path)

    def _read_json(self, path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def append_jsonl(self, name: str | Path, record: Any) -> None:
        path = self.dir / name if isinstance(name, str) else name
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = record.model_dump(mode="json") if isinstance(record, BaseModel) else record
        with _LOCK, path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, default=str) + "\n")

    def read_jsonl(self, path: Path) -> list[dict]:
        if not path.exists():
            return []
        return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]

    # ---------------------------------------------------------------- run
    @property
    def run_path(self) -> Path:
        return self.dir / "run.json"

    def save_run(self, info: RunInfo) -> None:
        with _LOCK:
            self._write_json(self.run_path, info)

    def load_run(self) -> RunInfo:
        return RunInfo.model_validate(self._read_json(self.run_path))

    def update_run(self, **fields: Any) -> RunInfo:
        with _LOCK:
            info = self.load_run().model_copy(update=fields)
            self.save_run(info)
            return info

    def save_context(self, data: dict) -> None:
        self._write_json(self.dir / "context.json", data)

    def load_context(self) -> dict:
        path = self.dir / "context.json"
        return self._read_json(path) if path.exists() else {}

    # ---------------------------------------------------------------- dag
    def save_dag(self, dag: Dag) -> None:
        self._write_json(self.dir / "dag.json", dag)

    def load_dag(self) -> Dag:
        return Dag.model_validate(self._read_json(self.dir / "dag.json"))

    def has_dag(self) -> bool:
        return (self.dir / "dag.json").exists()

    # ---------------------------------------------------------------- per node
    def node_dir(self, dag_node_id: str) -> Path:
        d = self.dir / "nodes" / dag_node_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def load_tree(self, dag_node_id: str) -> HypothesisTree:
        path = self.node_dir(dag_node_id) / "tree.json"
        if not path.exists():
            return HypothesisTree(dag_node_id=dag_node_id)
        return HypothesisTree.model_validate(self._read_json(path))

    def save_tree(self, tree: HypothesisTree) -> None:
        with _LOCK:
            self._write_json(self.node_dir(tree.dag_node_id) / "tree.json", tree)

    def append_failure(self, failure: EpisodicFailure) -> None:
        self.append_jsonl(self.node_dir(failure.dag_node_id) / "episodic.jsonl", failure)

    def failures(self, dag_node_id: str) -> list[EpisodicFailure]:
        return [EpisodicFailure.model_validate(r) for r in self.read_jsonl(self.node_dir(dag_node_id) / "episodic.jsonl")]

    def memory_window(self, dag_node_id: str, n: int) -> list[str]:
        """Reflexion bounded memory: the latest ``n`` distinct post-mortems for this DAG node (R-3.5.3)."""
        seen: set[str] = set()
        out: list[str] = []
        for f in reversed(self.failures(dag_node_id)):
            if f.error_hash in seen:
                continue
            seen.add(f.error_hash)
            out.append(f.render())
            if len(out) >= n:
                break
        return list(reversed(out))

    def save_diff(self, dag_node_id: str, branch_id: str, diff: str) -> None:
        path = self.node_dir(dag_node_id) / "diffs" / f"{branch_id}.patch"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(diff, encoding="utf-8")

    def load_diff(self, dag_node_id: str, branch_id: str) -> str:
        path = self.node_dir(dag_node_id) / "diffs" / f"{branch_id}.patch"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def save_artifact(self, art: ArtifactRef) -> None:
        self._write_json(self.node_dir(art.dag_node_id) / "artifact.json", art)

    def artifacts(self) -> dict[str, ArtifactRef]:
        out: dict[str, ArtifactRef] = {}
        base = self.dir / "nodes"
        if base.exists():
            for p in base.glob("*/artifact.json"):
                art = ArtifactRef.model_validate(self._read_json(p))
                out[art.dag_node_id] = art
        return out

    def set_node_status(self, dag_node_id: str, status: str) -> None:
        self._write_json(self.node_dir(dag_node_id) / "status.json", {"status": status, "ts": now_iso()})

    def node_status(self, dag_node_id: str) -> str | None:
        path = self.dir / "nodes" / dag_node_id / "status.json"
        return self._read_json(path)["status"] if path.exists() else None

    # ---------------------------------------------------------------- bundles
    def save_bundle(self, bundle: DiagnosticBundle) -> Path:
        d = self.dir / "bundle"
        d.mkdir(parents=True, exist_ok=True)
        self._write_json(d / f"{bundle.dag_node_id}.json", bundle)
        (d / f"{bundle.dag_node_id}.best.diff").write_text(bundle.best_partial_diff, encoding="utf-8")
        lines = [
            f"# ACS escalation - run {bundle.run_id}, node {bundle.dag_node_id}",
            "",
            f"**Breaker:** `{bundle.breaker}`  ",
            f"**Reason:** {bundle.reason}",
            "",
            "## Tried hypotheses",
            "",
            "| Branch | Parent | Depth | Status | Best reward | Hypothesis |",
            "|---|---|---|---|---|---|",
        ]
        for t in bundle.tried:
            hyp = t.hypothesis.replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {t.branch_id} | {t.parent_branch} | {t.depth} | {t.status} | {t.best_reward:.2f} | {hyp} |")
        lines += ["", "## Falsified assumptions", ""]
        lines += [f"- {a}" for a in bundle.falsified_assumptions] or ["- (none recorded)"]
        lines += [
            "",
            "## Best partial diff",
            "",
            f"Branch `{bundle.best_branch}` (reward {bundle.best_reward:.2f}) - see `{bundle.dag_node_id}.best.diff`.",
            "",
            f"Trace: {bundle.trace_url or 'trace.jsonl in the run directory'}",
            "",
            f"Resume: {bundle.resume_hint}",
        ]
        (d / f"{bundle.dag_node_id}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return d / f"{bundle.dag_node_id}.json"

    def bundles(self) -> list[DiagnosticBundle]:
        d = self.dir / "bundle"
        if not d.exists():
            return []
        return [DiagnosticBundle.model_validate(self._read_json(p)) for p in sorted(d.glob("E*.json"))]
