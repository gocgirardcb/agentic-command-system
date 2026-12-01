from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
sys.path.insert(0, str(Path(__file__).parent))

from pydantic_ai import models  # noqa: E402

models.ALLOW_MODEL_REQUESTS = False  # no real LLM calls anywhere in the suite


@pytest.fixture
def calc_repo(tmp_path: Path) -> Path:
    from helpers import CALC_FILES, make_repo

    return make_repo(tmp_path / "calc", CALC_FILES)


def pytest_collection_modifyitems(config, items):
    from acs.runtime.rubric.promptfoo import node_available
    from acs.runtime.sandbox.swerex import docker_available

    have_docker = docker_available()
    have_node = node_available()
    for item in items:
        if "docker" in item.keywords and not have_docker:
            item.add_marker(pytest.mark.skip(reason="Docker daemon not available"))
        if "promptfoo" in item.keywords and not have_node:
            item.add_marker(pytest.mark.skip(reason="Node/npx not available for promptfoo"))
        if "e2b" in item.keywords and os.environ.get("ACS_E2B_TESTS") != "1":
            item.add_marker(pytest.mark.skip(reason="E2B tests disabled (set ACS_E2B_TESTS=1)"))
