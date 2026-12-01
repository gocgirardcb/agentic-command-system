from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.pop("LANGFUSE_PUBLIC_KEY", None)
os.environ.pop("LANGFUSE_SECRET_KEY", None)
sys.path.insert(0, str(Path(__file__).parent))

from pydantic_ai import models  # noqa: E402

models.ALLOW_MODEL_REQUESTS = False  # no real LLM calls anywhere in the suite


@pytest.fixture
def calc_repo(tmp_path: Path) -> Path:
    from helpers import CALC_FILES, make_repo

    return make_repo(tmp_path / "calc", CALC_FILES)
