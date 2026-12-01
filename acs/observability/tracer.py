"""Reasoning-tree tracing (R-2.5, R-3.3, R-4.7, R-5.2, D-8).

* ``JsonlTracer`` - always on; ``.acs/runs/<id>/trace.jsonl`` is the offline source of truth
* ``LangfuseTracer`` - Langfuse v5 SDK: one trace per run -> ``agent`` observation per DAG node ->
  ``span`` per hypothesis -> ``tool``/``evaluator``/``chain`` children per command, plus scores.
  Without ``LANGFUSE_PUBLIC_KEY``/``LANGFUSE_SECRET_KEY`` it is not constructed (SDK would no-op anyway).

Tracing must never break a run: every exporter call is guarded.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any

from acs.schemas.state import now_iso

log = logging.getLogger("acs.trace")

_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)(api[_-]?key|secret|token|password)(\s*[:=]\s*)['\"]?[^\s'\"]{8,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]

_SECRET_KEY = re.compile(r"(?i)(pass(word|wd)?|secret|token|api[_-]?key|private[_-]?key|credential|auth(?!or))")


def mask_secrets(data: Any) -> Any:
    if isinstance(data, str):
        out = data
        for pat in _SECRET_PATTERNS:
            out = pat.sub(lambda m: (m.group(1) + m.group(2) + "[REDACTED]") if m.lastindex else "[REDACTED]", out)
        return out
    if isinstance(data, dict):
        return {
            k: "[REDACTED]" if isinstance(k, str) and _SECRET_KEY.search(k) and isinstance(v, str) else mask_secrets(v)
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [mask_secrets(v) for v in data]
    return data


class Tracer:
    """No-op base; subclasses override what they export."""

    def start_run(self, run_id: str, goal: str, meta: dict) -> None: ...
    def start_node(self, dag_node_id: str, goal: str) -> None: ...
    def start_hypothesis(self, dag_node_id: str, branch_id: str, parent_branch: str, meta: dict) -> None: ...
    def event(self, cmd: str, dag_node_id: str | None, branch_id: str | None, envelope: dict, result: dict) -> None: ...
    def score(self, name: str, value: float, dag_node_id: str | None, branch_id: str | None, comment: str = "") -> None: ...
    def end_hypothesis(self, branch_id: str, status: str) -> None: ...
    def end_node(self, dag_node_id: str, status: str) -> None: ...
    def end_run(self, status: str, summary: dict) -> None: ...
    def trace_url(self) -> str | None:
        return None
    def flush(self) -> None: ...


class JsonlTracer(Tracer):
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _write(self, kind: str, **fields: Any) -> None:
        rec = {"ts": now_iso(), "kind": kind, **mask_secrets(fields)}
        with self._lock, self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")

    def start_run(self, run_id, goal, meta):
        self._write("run_start", run_id=run_id, goal=goal, meta=meta)

    def start_node(self, dag_node_id, goal):
        self._write("node_start", dag_node_id=dag_node_id, goal=goal)

    def start_hypothesis(self, dag_node_id, branch_id, parent_branch, meta):
        self._write("hypothesis_start", dag_node_id=dag_node_id, branch_id=branch_id, parent_branch=parent_branch, meta=meta)

    def event(self, cmd, dag_node_id, branch_id, envelope, result):
        self._write("command", cmd=cmd, dag_node_id=dag_node_id, branch_id=branch_id, envelope=envelope, result=result)

    def score(self, name, value, dag_node_id, branch_id, comment=""):
        self._write("score", name=name, value=value, dag_node_id=dag_node_id, branch_id=branch_id, comment=comment)

    def end_hypothesis(self, branch_id, status):
        self._write("hypothesis_end", branch_id=branch_id, status=status)

    def end_node(self, dag_node_id, status):
        self._write("node_end", dag_node_id=dag_node_id, status=status)

    def end_run(self, status, summary):
        self._write("run_end", status=status, summary=summary)


_AS_TYPE = {
    "INSPECT": "retriever",
    "DECOMPOSE": "chain",
    "BRANCH": "chain",
    "SYNTH": "tool",
    "VERIFY": "tool",
    "REFLECT": "chain",
    "CHECKPOINT": "evaluator",
}


class LangfuseTracer(Tracer):
    def __init__(self, client=None) -> None:
        if client is None:
            from langfuse import Langfuse

            client = Langfuse(mask=lambda *, data, **_: mask_secrets(data))
        self.client = client
        self.trace_id: str | None = None
        self.run_obs = None
        self.nodes: dict[str, Any] = {}
        self.hyps: dict[str, Any] = {}
        self._lock = threading.Lock()

    @staticmethod
    def configured() -> bool:
        return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))

    def _ctx(self, parent) -> dict:
        ctx = {"trace_id": self.trace_id}
        if parent is not None:
            ctx["parent_span_id"] = parent.id
        return ctx

    def _guard(self, fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except Exception as exc:  # noqa: BLE001
            log.warning("langfuse export failed: %s", exc)
            return None

    def start_run(self, run_id, goal, meta):
        def _do():
            self.trace_id = self.client.create_trace_id(seed=run_id)
            self.run_obs = self.client.start_observation(
                trace_context={"trace_id": self.trace_id}, name=f"acs-run {run_id}", as_type="agent",
                input=mask_secrets({"goal": goal}), metadata=mask_secrets(meta),
            )  # fmt: skip

        self._guard(_do)

    def start_node(self, dag_node_id, goal):
        with self._lock:
            self.nodes[dag_node_id] = self._guard(
                self.client.start_observation, trace_context=self._ctx(self.run_obs), name=f"node {dag_node_id}",
                as_type="agent", input=mask_secrets({"goal": goal}),
            )  # fmt: skip

    def start_hypothesis(self, dag_node_id, branch_id, parent_branch, meta):
        with self._lock:
            parent = self.hyps.get(parent_branch) or self.nodes.get(dag_node_id)
            self.hyps[branch_id] = self._guard(
                self.client.start_observation, trace_context=self._ctx(parent), name=branch_id, as_type="span",
                input=mask_secrets(meta), metadata={"parent_branch": parent_branch, "dag_node_id": dag_node_id},
            )  # fmt: skip

    def event(self, cmd, dag_node_id, branch_id, envelope, result):
        with self._lock:
            parent = self.hyps.get(branch_id or "") or self.nodes.get(dag_node_id or "") or self.run_obs

        def _do():
            obs = self.client.start_observation(
                trace_context=self._ctx(parent), name=cmd, as_type=_AS_TYPE.get(cmd, "span"),
                input=mask_secrets(envelope), output=mask_secrets(result),
            )  # fmt: skip
            obs.end()

        self._guard(_do)

    def score(self, name, value, dag_node_id, branch_id, comment=""):
        with self._lock:
            target = self.hyps.get(branch_id or "") or self.nodes.get(dag_node_id or "")
        self._guard(
            self.client.create_score, name=name, value=float(value), trace_id=self.trace_id,
            observation_id=getattr(target, "id", None), data_type="NUMERIC", comment=comment or None,
        )  # fmt: skip

    def end_hypothesis(self, branch_id, status):
        obs = self.hyps.get(branch_id)
        if obs is not None:
            self._guard(lambda: (obs.update(output={"status": status}), obs.end()))

    def end_node(self, dag_node_id, status):
        obs = self.nodes.get(dag_node_id)
        if obs is not None:
            self._guard(lambda: (obs.update(output={"status": status}), obs.end()))

    def end_run(self, status, summary):
        if self.run_obs is not None:
            self._guard(lambda: (self.run_obs.update(output={"status": status, **summary}), self.run_obs.end()))
        self.flush()

    def trace_url(self):
        if not self.trace_id:
            return None
        return self._guard(self.client.get_trace_url, trace_id=self.trace_id)

    def flush(self):
        self._guard(self.client.flush)


class CompositeTracer(Tracer):
    def __init__(self, tracers: list[Tracer]):
        self.tracers = tracers

    def __getattribute__(self, name: str):
        if name in {"tracers", "trace_url"} or name.startswith("_"):
            return object.__getattribute__(self, name)
        attr = getattr(Tracer, name, None)
        if callable(attr):

            def _fan(*a, **kw):
                for t in object.__getattribute__(self, "tracers"):
                    try:
                        getattr(t, name)(*a, **kw)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("tracer %s.%s failed: %s", type(t).__name__, name, exc)

            return _fan
        return object.__getattribute__(self, name)

    def trace_url(self) -> str | None:
        for t in self.tracers:
            url = t.trace_url()
            if url:
                return url
        return None


def make_tracer(run_dir: Path, require_langfuse: bool = False) -> CompositeTracer:
    tracers: list[Tracer] = [JsonlTracer(run_dir / "trace.jsonl")]
    if LangfuseTracer.configured():
        try:
            tracers.append(LangfuseTracer())
        except Exception as exc:  # noqa: BLE001
            if require_langfuse:
                raise
            log.warning("Langfuse unavailable, continuing with JSONL trace only: %s", exc)
    elif require_langfuse:
        raise RuntimeError("require_langfuse=True but LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY are not set")
    else:
        log.warning("Langfuse keys not set: reasoning tree is traced to trace.jsonl only (PLAN Q-10)")
    return CompositeTracer(tracers)
