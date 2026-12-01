"""The seven ACS commands as MCP tools (R-4.0, R-7.3, D-7) + the router the graph uses to call them.

* ``build_mcp_server(services)`` - ``mcp.server.MCPServer`` (SDK v2) with one tool per command; inputs are the
  typed envelopes, outputs the typed results (structured content), annotations encode the blast radius
  (MCP annotations are hints - enforcement stays in ``acs.runtime.blast_radius``).
* ``McpRouter`` - the LangGraph nodes route every command through an MCP ``Client`` session (in-memory
  transport by default, so the same server can also be served over stdio to any MCP host).
* ``DirectRouter`` - in-process calls (used for debugging / when ``route_via_mcp=False``).
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from acs.commands import tools
from acs.commands.services import Services
from acs.schemas.envelope import (
    BaseEnvelope,
    BranchEnvelope,
    CheckpointEnvelope,
    DecomposeEnvelope,
    InspectEnvelope,
    ReflectEnvelope,
    SynthEnvelope,
    VerifyEnvelope,
)
from acs.schemas.results import (
    BranchResult,
    CheckpointResult,
    DecomposeResult,
    InspectResult,
    ReflectResult,
    SynthResult,
    VerifyResult,
)

RESULT_TYPES = {
    "INSPECT": InspectResult,
    "DECOMPOSE": DecomposeResult,
    "BRANCH": BranchResult,
    "SYNTH": SynthResult,
    "VERIFY": VerifyResult,
    "REFLECT": ReflectResult,
    "CHECKPOINT": CheckpointResult,
}

TOOL_NAMES = {cmd: f"acs_{cmd.lower()}" for cmd in RESULT_TYPES}

# Blast-radius annotations (R-6.3). Nothing here is destructive or open-world by default: SYNTH writes only an
# isolated worktree, VERIFY runs in a network-less sandbox, CHECKPOINT commits to a local acs/* branch.
ANNOTATIONS = {
    "INSPECT": ToolAnnotations(title="Inspect artifacts", read_only_hint=True, open_world_hint=False),
    "DECOMPOSE": ToolAnnotations(title="Decompose goal into DAG", read_only_hint=False, destructive_hint=False,
                                 idempotent_hint=True, open_world_hint=False),
    "BRANCH": ToolAnnotations(title="Branch & score hypotheses", read_only_hint=False, destructive_hint=False,
                              idempotent_hint=False, open_world_hint=False),
    "SYNTH": ToolAnnotations(title="Synthesize minimal diff in worktree", read_only_hint=False,
                             destructive_hint=False, idempotent_hint=False, open_world_hint=False),
    "VERIFY": ToolAnnotations(title="Verify in sandbox", read_only_hint=False, destructive_hint=False,
                              idempotent_hint=True, open_world_hint=False),
    "REFLECT": ToolAnnotations(title="Reflect & backtrack", read_only_hint=False, destructive_hint=False,
                               idempotent_hint=False, open_world_hint=False),
    "CHECKPOINT": ToolAnnotations(title="Critique & checkpoint", read_only_hint=False, destructive_hint=False,
                                  idempotent_hint=False, open_world_hint=False),
}  # fmt: skip


def build_mcp_server(svc: Services) -> MCPServer:
    server = MCPServer(
        name="acs",
        title="ACS - Artifact Command System",
        instructions="Seven typed CoT commands over plain workspace files and git worktrees (ACS v0.4 protocol).",
        version="0.1.0",
    )

    @server.tool(name=TOOL_NAMES["INSPECT"], annotations=ANNOTATIONS["INSPECT"],
                 description="Read target artifacts, imports and recent git diffs into working context.")
    async def acs_inspect(envelope: InspectEnvelope) -> InspectResult:
        return await tools.inspect(svc, envelope)

    @server.tool(name=TOOL_NAMES["DECOMPOSE"], annotations=ANNOTATIONS["DECOMPOSE"],
                 description="Persist a ReWOO-style dependency DAG of sub-goals with verification criteria.")
    async def acs_decompose(envelope: DecomposeEnvelope) -> DecomposeResult:
        return await tools.decompose(svc, envelope)

    @server.tool(name=TOOL_NAMES["BRANCH"], annotations=ANNOTATIONS["BRANCH"],
                 description="Score k candidate hypotheses (lookahead value), merge sub-ideas, select by UCT.")
    async def acs_branch(envelope: BranchEnvelope) -> BranchResult:
        return await tools.branch(svc, envelope)

    @server.tool(name=TOOL_NAMES["SYNTH"], annotations=ANNOTATIONS["SYNTH"],
                 description="Read files or apply a minimal SEARCH/REPLACE diff in the hypothesis worktree.")
    async def acs_synth(envelope: SynthEnvelope) -> SynthResult:
        return await tools.synth(svc, envelope)

    @server.tool(name=TOOL_NAMES["VERIFY"], annotations=ANNOTATIONS["VERIFY"],
                 description="Run deterministic checks in the sandbox, then rubric checks if declared.")
    async def acs_verify(envelope: VerifyEnvelope) -> VerifyResult:
        return await tools.verify(svc, envelope)

    @server.tool(name=TOOL_NAMES["REFLECT"], annotations=ANNOTATIONS["REFLECT"],
                 description="Record a causal post-mortem; refine, backtrack (LATS) or trip a circuit breaker.")
    async def acs_reflect(envelope: ReflectEnvelope) -> ReflectResult:
        return await tools.reflect(svc, envelope)

    @server.tool(name=TOOL_NAMES["CHECKPOINT"], annotations=ANNOTATIONS["CHECKPOINT"],
                 description="Adversarial critique, then commit the verified diff to the run's result branch.")
    async def acs_checkpoint(envelope: CheckpointEnvelope) -> CheckpointResult:
        return await tools.checkpoint(svc, envelope)

    return server


class CommandError(RuntimeError):
    pass


class DirectRouter:
    def __init__(self, svc: Services):
        self.svc = svc

    async def __aenter__(self) -> DirectRouter:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    async def call(self, env: BaseEnvelope):
        return await tools.HANDLERS[env.cmd](self.svc, env)


class McpRouter:
    """Routes every command through an MCP client session to the ACS MCP server (R-4.0)."""

    def __init__(self, svc: Services):
        from mcp import Client

        self.svc = svc
        self.server = build_mcp_server(svc)
        self.client = Client(self.server, raise_exceptions=True)

    async def __aenter__(self) -> McpRouter:
        await self.client.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.client.__aexit__(*exc)

    async def call(self, env: BaseEnvelope):
        res = await self.client.call_tool(TOOL_NAMES[env.cmd], {"envelope": env.model_dump(mode="json")})
        if res.is_error:
            text = " ".join(getattr(c, "text", "") for c in res.content)
            raise CommandError(f"{env.cmd} tool failed: {text}")
        data = res.structured_content
        if data is None:
            text = "".join(getattr(c, "text", "") for c in res.content)
            data = json.loads(text)
        if isinstance(data, dict) and set(data) == {"result"} and isinstance(data["result"], dict):
            data = data["result"]
        return RESULT_TYPES[env.cmd].model_validate(data)


def make_router(svc: Services):
    return McpRouter(svc) if svc.config.route_via_mcp else DirectRouter(svc)
