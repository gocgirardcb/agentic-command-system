"""Run configuration (PLAN §9 Q-8 defaults; every number is configurable via ``ACS_*`` env vars or CLI)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class OptInPolicy(BaseModel):
    """Blast-radius opt-in (R-6.3). Declared *before* a run; the LLM can never widen it."""

    allow_destructive: bool = False
    allow_external: bool = False

    @classmethod
    def load(cls, repo: Path) -> OptInPolicy:
        path = repo / ".acs" / "policy.json"
        if not path.is_file():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls.model_validate(data)


class AcsConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ACS_", extra="ignore")

    # --- Adaptive branching (R-5.3) -------------------------------------------------------
    k_deterministic: int = Field(1, ge=1)
    k_ambiguous: int = Field(3, ge=1)

    # --- Search-tree limits (R-6.2) -------------------------------------------------------
    max_depth: int = Field(3, ge=1)
    max_branches_per_node: int = Field(9, ge=1)
    max_refines_per_branch: int = Field(3, ge=0)
    react_max_steps: int = Field(8, ge=1)

    # --- Cycle / error-hash stop (R-6.1) --------------------------------------------------
    hash_stop_repeats: int = Field(2, ge=2)

    # --- Reflexion / LATS -----------------------------------------------------------------
    memory_window: int = Field(3, ge=1)
    uct_w: float = Field(1.0, ge=0.0)
    value_lambda: float = Field(0.8, ge=0.0, le=1.0)

    # --- Defense-in-depth guards (below the R-6 breakers) ---------------------------------
    recursion_limit: int = Field(2000, ge=50)
    max_wall_seconds: float = Field(3600.0, gt=0)

    # --- Models (D-10: builder != critic) -------------------------------------------------
    planner_model: str = "anthropic:claude-opus-5-5"
    builder_model: str = "anthropic:claude-sonnet-5-5"
    critic_model: str = "anthropic:claude-opus-5-5"
    output_retries: int = Field(2, ge=0)

    # --- Execution ------------------------------------------------------------------------
    sandbox: Literal["swerex", "e2b", "local"] = "swerex"
    sandbox_image: str = "acs-sandbox:py3.12"
    sandbox_base_image: str = "python:3.12-slim"
    sandbox_packages: list[str] = Field(default_factory=lambda: ["pytest", "ruff"])
    command_timeout: float = Field(300.0, gt=0)
    allow_unsafe_local_sandbox: bool = False

    # --- Critique (R-1.5) -----------------------------------------------------------------
    rubric_runner: Literal["promptfoo", "reasoner"] = "promptfoo"
    promptfoo_version: str = "0.126.0"

    # --- Tracing (R-2.5) ------------------------------------------------------------------
    langfuse_enabled: bool = False  # the Langfuse SDK reads its own connection settings
    require_langfuse: bool = False

    # --- Routing (R-4.0) ------------------------------------------------------------------
    route_via_mcp: bool = True

    def k_for(self, ambiguity: str) -> int:
        return self.k_ambiguous if ambiguity == "ambiguous" else self.k_deterministic

    @classmethod
    def for_repo(cls, repo: Path, **overrides) -> AcsConfig:
        """Project config: ``.acs/config.json`` < ``ACS_*`` environment variables < explicit overrides."""
        import os

        data: dict = {}
        path = Path(repo) / ".acs" / "config.json"
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError(f"{path} must contain a JSON object")
            data = {k: v for k, v in raw.items() if not k.startswith("_")}
            unknown = set(data) - set(cls.model_fields)
            if unknown:
                raise ValueError(f"unknown settings in {path}: {sorted(unknown)}")
            data = {k: v for k, v in data.items() if f"ACS_{k.upper()}" not in os.environ}
        data.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**data)
