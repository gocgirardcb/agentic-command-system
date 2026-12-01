from __future__ import annotations

import pytest
from pydantic import ValidationError

from acs.schemas import COMMANDS, ENVELOPE_TYPES, Dag, DagNode, parse_envelope, resolve_placeholders

SAMPLE = {
    "branch_id": "hyp-2",
    "parent_branch": "root",
    "cmd": "SYNTH",
    "target": "src/tax_calculator.py",
    "hypothesis": "Separate regional VAT rules into a lookup table to eliminate nested overrides",
    "falsifiable_check": "pytest tests/test_tax.py passes all EU and NA edge cases",
    "prior_reflections": ["hyp-1 failed on compound Quebec QST rounding"],
    "verify": ["pytest tests/test_tax.py", "ruff check src/tax_calculator.py"],
}


@pytest.mark.req("R-3.4", "R-3.2")
def test_brief_sample_envelope_validates_unchanged():
    env = parse_envelope(SAMPLE)
    assert type(env).__name__ == "SynthEnvelope"
    dumped = env.model_dump(exclude_none=True)
    assert dumped == SAMPLE


@pytest.mark.req("R-4.0", "R-7.1")
@pytest.mark.parametrize("cmd", COMMANDS)
def test_seven_typed_envelopes(cmd):
    env = parse_envelope({**SAMPLE, "cmd": cmd})
    assert isinstance(env, ENVELOPE_TYPES[cmd])
    assert len(ENVELOPE_TYPES) == 7


@pytest.mark.req("R-3.5.1")
@pytest.mark.parametrize("field", ["hypothesis", "falsifiable_check"])
def test_every_step_needs_hypothesis_and_check(field):
    with pytest.raises(ValidationError, match="hypothesis and a falsification condition"):
        parse_envelope({**SAMPLE, field: "   "})


@pytest.mark.req("R-3.1", "R-2.3")
@pytest.mark.parametrize("target", ["/etc/passwd", "../outside.py", "src/../../x", "~/.ssh/id_rsa", "C:\\x.py"])
def test_targets_are_plain_relative_paths(target):
    with pytest.raises(ValidationError):
        parse_envelope({**SAMPLE, "target": target})


@pytest.mark.req("R-3.1")
def test_no_coordinate_syntax_in_branch_ids():
    with pytest.raises(ValidationError):
        parse_envelope({**SAMPLE, "branch_id": "$UCCS:CORE:N0010$"})


def test_unknown_command_and_extra_fields_rejected():
    with pytest.raises(ValidationError):
        parse_envelope({**SAMPLE, "cmd": "DEPLOY"})
    with pytest.raises(ValidationError):
        parse_envelope({**SAMPLE, "surprise": 1})


def _n(nid, deps=(), **kw):
    return DagNode(id=nid, goal=kw.pop("goal", f"do {nid}"), deps=list(deps), **kw)


@pytest.mark.req("R-1.1", "R-4.2")
def test_dag_validation_and_order():
    dag = Dag(nodes=[_n("E2", ["E1"]), _n("E1"), _n("E3", ["E1"]), _n("E4", ["E2", "E3"])])
    assert dag.topological_order() == ["E1", "E2", "E3", "E4"]
    with pytest.raises(ValidationError, match="cycle"):
        Dag(nodes=[_n("E1", ["E2"]), _n("E2", ["E1"])])
    with pytest.raises(ValidationError, match="unknown"):
        Dag(nodes=[_n("E1", ["E9"])])
    with pytest.raises(ValidationError, match="without declaring"):
        Dag(nodes=[_n("E1"), _n("E2", goal="use #E1")])
    with pytest.raises(ValidationError, match="unique"):
        Dag(nodes=[_n("E1"), _n("E1")])
    with pytest.raises(ValidationError):
        _n("node-1")


@pytest.mark.req("R-1.1")
def test_placeholders_beyond_e9_resolve():
    text = "combine #E1, #E10 and #E12"
    out = resolve_placeholders(text, {"E1": "a", "E10": "b"})
    assert out == "combine [E1: a], [E10: b] and #E12"


@pytest.mark.req("R-1.1")
def test_parallel_batches_respect_disjoint_owned_files():
    dag = Dag(nodes=[
        _n("E1", owned_files=["a.py"]), _n("E2", owned_files=["b.py"]), _n("E3", owned_files=["a.py"]),
        _n("E4", ["E1", "E2"], owned_files=["c.py"]),
    ])  # fmt: skip
    assert dag.parallel_batch(set()) == ["E1", "E2"]
    assert dag.parallel_batch({"E1", "E2"}, {"E1", "E2"}) == ["E3", "E4"]
    assert dag.downstream_of("E1") == {"E4"}
