"""Promptfoo rubric runner (R-1.5, R-4.5, R-7.3, D-6).

Grades an existing artifact with the ``echo`` provider (the "output" under test *is* the subject text) and
one ``llm-rubric`` assertion per criterion, graded by an **explicit** Claude provider so the grader is never
silently auto-selected. Pinned CLI version; exit codes 0 = pass, 100 = assertion failure, other = error.

Criteria prefixed with ``js:`` become deterministic ``javascript`` assertions (no LLM needed).
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
from pathlib import Path

from acs.runtime.rubric.base import Purpose
from acs.schemas.results import RubricItemResult, RubricResult


def to_promptfoo_provider(model: str) -> str:
    """``anthropic:claude-opus-5-5`` -> ``anthropic:messages:claude-opus-5-5``."""
    if model.startswith("anthropic:messages:"):
        return model
    if model.startswith("anthropic:"):
        return "anthropic:messages:" + model.split(":", 1)[1]
    return model


def node_available() -> bool:
    return shutil.which("npx") is not None and shutil.which("node") is not None


def _escape_template(text: str) -> str:
    # Assertion values are nunjucks templates in promptfoo; neutralise template syntax in criteria.
    return text.replace("{{", "{ {").replace("}}", "} }").replace("{%", "{ %").replace("%}", "% }")


def build_config(subject: str, criteria: list[str], grader: str, purpose: Purpose) -> dict:
    asserts = []
    for idx, crit in enumerate(criteria, start=1):
        if crit.startswith("js:"):
            asserts.append({"type": "javascript", "value": crit[3:].strip(), "metric": f"c{idx}"})
        else:
            asserts.append({"type": "llm-rubric", "value": _escape_template(crit), "metric": f"c{idx}"})
    return {
        "description": f"ACS {purpose} rubric",
        "prompts": ["{{subject}}"],
        "providers": ["echo"],
        "defaultTest": {"options": {"provider": grader}},
        "tests": [{"vars": {"subject": subject}, "assert": asserts}],
    }


def parse_results(data: dict, criteria: list[str]) -> list[RubricItemResult]:
    results = data.get("results", {})
    rows = results.get("results", []) if isinstance(results, dict) else results
    items: list[RubricItemResult] = []
    for row in rows or []:
        grading = row.get("gradingResult") or {}
        comps = grading.get("componentResults") or []
        for comp in comps:
            metric = (comp.get("assertion") or {}).get("metric", "")
            idx = int(metric[1:]) - 1 if metric.startswith("c") and metric[1:].isdigit() else len(items)
            crit = criteria[idx] if 0 <= idx < len(criteria) else (comp.get("assertion") or {}).get("value", "")
            items.append(
                RubricItemResult(
                    criterion=crit,
                    passed=bool(comp.get("pass")),
                    score=float(comp.get("score") or 0.0),
                    reason=str(comp.get("reason") or ""),
                )
            )
        if not comps and grading:
            items.append(
                RubricItemResult(
                    criterion="; ".join(criteria),
                    passed=bool(grading.get("pass")),
                    score=float(grading.get("score") or 0.0),
                    reason=str(grading.get("reason") or row.get("error") or ""),
                )
            )
    return items


class PromptfooRubricRunner:
    name = "promptfoo"

    def __init__(self, grader_model: str, version: str = "0.126.0", timeout: float = 600.0):
        self.grader = to_promptfoo_provider(grader_model)
        self.version = version
        self.timeout = timeout

    async def evaluate(self, subject: str, criteria: list[str], purpose: Purpose) -> RubricResult:
        if not criteria:
            return RubricResult(passed=True)
        if not node_available():
            return RubricResult(passed=False, error="promptfoo requires Node >= 22 and npx on PATH")
        with tempfile.TemporaryDirectory(prefix="acs-promptfoo-") as tmp:
            cfg = Path(tmp) / "promptfooconfig.yaml"
            out = Path(tmp) / "results.json"
            # JSON is valid YAML; avoids a PyYAML dependency.
            cfg.write_text(json.dumps(build_config(subject, criteria, self.grader, purpose)), encoding="utf-8")
            env = {
                **os.environ,
                "PROMPTFOO_DISABLE_TELEMETRY": "1",
                "PROMPTFOO_DISABLE_UPDATE": "1",
                "PROMPTFOO_CONFIG_DIR": str(Path(tmp) / ".promptfoo"),
                "PROMPTFOO_PASS_RATE_THRESHOLD": "100",
            }
            proc = await asyncio.create_subprocess_exec(
                "npx", "-y", f"promptfoo@{self.version}", "eval",
                "-c", str(cfg), "-o", str(out),
                "--no-cache", "--no-write", "--no-table", "--no-share", "--no-progress-bar",
                cwd=tmp, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )  # fmt: skip
            try:
                log, _ = await asyncio.wait_for(proc.communicate(), timeout=self.timeout)
            except TimeoutError:
                proc.kill()
                return RubricResult(passed=False, error=f"promptfoo timed out after {self.timeout}s")
            text = log.decode("utf-8", "replace")
            if not out.exists():
                return RubricResult(passed=False, error=f"promptfoo exit {proc.returncode}: {text[-2000:]}")
            items = parse_results(json.loads(out.read_text(encoding="utf-8")), criteria)
            if proc.returncode not in (0, 100):
                return RubricResult(passed=False, items=items, error=f"promptfoo exit {proc.returncode}: {text[-1500:]}")
            passed = proc.returncode == 0 and bool(items) and all(i.passed for i in items)
            return RubricResult(passed=passed, items=items)
