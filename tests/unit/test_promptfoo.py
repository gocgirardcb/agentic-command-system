from __future__ import annotations

import pytest

from acs.runtime.rubric.promptfoo import PromptfooRubricRunner, build_config, parse_results, to_promptfoo_provider


@pytest.mark.req("R-1.5")
def test_config_uses_explicit_claude_grader_and_escapes_templates():
    cfg = build_config("diff {{x}}", ["Handles {{ edge }} cases", "js:output.length > 0"],
                       to_promptfoo_provider("anthropic:claude-opus-5-5"), "critic")  # fmt: skip
    assert cfg["defaultTest"]["options"]["provider"] == "anthropic:messages:claude-opus-5-5"
    assert cfg["providers"] == ["echo"]
    a1, a2 = cfg["tests"][0]["assert"]
    assert a1["type"] == "llm-rubric" and "{{" not in a1["value"]
    assert a2["type"] == "javascript"


def test_parse_results_maps_metrics_to_criteria():
    data = {"results": {"results": [{"gradingResult": {"pass": False, "componentResults": [
        {"pass": True, "score": 1, "reason": "ok", "assertion": {"metric": "c2"}},
        {"pass": False, "score": 0, "reason": "bad", "assertion": {"metric": "c1"}}]}}]}}  # fmt: skip
    items = parse_results(data, ["first", "second"])
    assert [(i.criterion, i.passed) for i in items] == [("second", True), ("first", False)]


@pytest.mark.promptfoo
@pytest.mark.req("R-1.5", "R-4.5", "R-5.1", "R-7.3")
async def test_real_promptfoo_cli_pass_and_fail():
    runner = PromptfooRubricRunner("anthropic:claude-opus-5-5")
    ok = await runner.evaluate("a clean {{diff}}", ["js:output.includes('clean')"], "verify")
    assert ok.passed and ok.items[0].passed
    bad = await runner.evaluate("a clean diff", ["js:output.includes('clean')", "js:output.includes('tests')"], "critic")
    assert not bad.passed and [i.passed for i in bad.items] == [True, False]
    assert "FAILED" in bad.failure_text()
