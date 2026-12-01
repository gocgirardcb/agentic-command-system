"""Every requirement in planning/acs-v0.4/REQUIREMENTS.md sections R-0..R-7 must be covered by a test marker."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQS = ROOT / "planning" / "acs-v0.4" / "REQUIREMENTS.md"

# Requirements satisfied by repository structure / process rather than a runtime behaviour.
STRUCTURAL = {
    "R-0.1": "package metadata names the Artifact Command System (checked below)",
    "R-0.2": "gate-free: no interrupt()/input() in the package (checked below)",
    "R-0.3": "combination of R-1.x mechanisms, each tested",
    "R-0.5": "branching loop: covered by R-1.2/R-1.4 scenarios",
    "R-0.6": "protocol label exported as acs.PROTOCOL_VERSION (checked below)",
}


def required_ids() -> set[str]:
    text = REQS.read_text(encoding="utf-8")
    body = text.split("## R-8", 1)[0]
    return set(re.findall(r"^\|\s*(R-[0-7](?:\.\d+)*)\s*\|", body, flags=re.M))


def covered_ids() -> set[str]:
    ids: set[str] = set()
    for f in (ROOT / "tests").rglob("test_*.py"):
        for m in re.finditer(r"pytest\.mark\.req\(([^)]*)\)", f.read_text(encoding="utf-8"), flags=re.S):
            ids.update(re.findall(r"\"(R-[\d.]+)\"", m.group(1)))
    return ids


def test_every_requirement_has_a_test():
    missing = sorted(required_ids() - covered_ids() - set(STRUCTURAL), key=lambda s: [int(x) for x in s[2:].split(".")])
    assert not missing, f"requirements without tests: {missing}"


def test_structural_requirements():
    import acs

    assert acs.PROTOCOL_VERSION == "0.4"
    assert "Artifact Command System" in (ROOT / "pyproject.toml").read_text()
    for py in (ROOT / "acs").rglob("*.py"):
        src = py.read_text(encoding="utf-8")
        assert "interrupt(" not in src and "input(" not in src, f"human gate found in {py}"
