# ACS v0.4 — Research Findings

> **Scope:** due diligence on all 17 repositories named in [REQUIREMENTS.md](REQUIREMENTS.md) §R-8, plus the existing ACS code
> on the `claude` / `gemini` branches. **Snapshot date: 2026-12-01.**
> **Method:** PyPI/npm JSON APIs, raw GitHub sources and docs, plus a direct `pip index` / `npm view` cross-check from this container.
> Some domains (arxiv.org, langfuse.com, ai.pydantic.dev, docs.langchain.com) could not be reached from the research sandbox.
> Claims that rely only on a paper are marked *(paper)*; unconfirmed claims are marked **UNVERIFIED**.
> This document **informs** the plan. It does **not** change any requirement.

---

## 1. Summary: how each building block should be consumed

| R-ID | Building block | Latest (2026-12-01) | License | Health | How ACS should consume it |
|---|---|---|---|---|---|
| R-8.1 | themptyone/SCNS-UCCS-Framework | no releases (last commit 2025-09-08) | BSD-2-Clause | docs-only | **Baseline to replace.** Its Y/N/Modify gate, preview, UPL and coordinates map to R-5.1–R-5.4 and R-3.1. |
| R-8.2 | billxbf/ReWOO | no package (last commit 2023-07) | MIT | reference code | **Reimplement** Planner / Worker / Solver over a typed JSON DAG |
| R-8.3 | princeton-nlp/tree-of-thought-llm | `tree-of-thoughts-llm` 0.1.0 (2023) | MIT | reference code | **Reimplement** propose → value/vote → select |
| R-8.4 | spcl/graph-of-thoughts | `graph_of_thoughts` 0.0.2 (2023) | BSD-3-Clause | reference code; heavy deps (torch, old openai SDK) | **Reimplement** Aggregate / KeepBestN / Score operations; do not import |
| R-8.5 | andyz245/LanguageAgentTreeSearch | no package (last commit 2024-07) | MIT | reference code | **Reimplement** UCT select / expand / backprop / reflect |
| R-8.6 | ysymyth/ReAct | notebooks only (2023-07) | MIT | reference code | **Reimplement** the Thought → Action → Observation loop inside SYNTH/VERIFY |
| R-8.7 | noahshinn/reflexion | no package (last commit 2025-01) | MIT | reference code | **Reimplement** the evaluator → self-reflection → episodic buffer |
| R-8.8 | pydantic/pydantic-ai | **2.77.0** (2026-11-27) | MIT | very active | **Hard dependency**: envelope call layer, retries, `TestModel` |
| R-8.9 | 567-labs/instructor | 1.18.0 (2026-11-26) | MIT | maintained; heavy deps | **Not used.** The brief allows Pydantic AI *or* Instructor (see D-1). |
| R-8.10 | langchain-ai/langgraph | **1.2.24** (2026-11-20) | MIT | very active | **Hard dependency**: cyclic graph, `Send` fan-out, SQLite checkpointer |
| R-8.11 | The-Pocket/PocketFlow | 0.0.3 (2025-07, stale) | MIT | stale package; ~100-line core | **Fallback only.** The brief allows LangGraph *or* PocketFlow (see D-2). |
| R-8.12 | Aider-AI/aider | `aider-chat` 0.86.2 (2026-02) | Apache-2.0 | near-dormant; Python `<3.13` | **Reimplement** the SEARCH/REPLACE edit format and applier; do not import |
| R-8.13 | SWE-agent/SWE-ReX | 1.4.0 (2025-08, no release for 15 months) | MIT | stagnant (upstream now favours mini-swe-agent) | **Adapter** behind an ACS `Sandbox` protocol: local Docker, no account needed |
| R-8.14 | e2b-dev/e2b | **2.67.1** (2026-11-30) | MIT (SDK); Apache-2.0 (E2B Runtime) | very active | **Adapter** behind the same `Sandbox` protocol: cloud or self-hosted, needs an E2B account or a self-hosted install |
| R-8.15 | promptfoo/promptfoo | **0.126.0** npm (2026-11-18) | MIT | active; OpenAI announced acquisition 2026-03-09 | **External CLI**, pinned version, Claude as grader |
| R-8.16 | modelcontextprotocol/python-sdk | **`mcp` 2.3.0** (2026-10-02) | MIT | very active; v2 is breaking | **Hard dependency**: `MCPServer` exposes the 7 commands as tools |
| R-8.17 | langfuse/langfuse | Python SDK **5.2.0** (2026-11-05); server 4.90 | MIT (`ee/` excluded) | active; acquired by ClickHouse (2026-01) | **Hard dependency** (SDK). Tracer adapter; export enabled explicitly, otherwise a no-op. |

**The pattern:** none of the seven research repos (R-8.1–R-8.7) is maintained or installable in a useful form. ACS must *reimplement their algorithms*, which is how the brief frames them ("reused GitHub building blocks" = reused designs). The infrastructure libraries (R-8.8, 8.10, 8.13–8.17) are consumed as packages behind thin ACS interfaces.

---

## 2. Cognitive algorithms (stages 1, 2 and 4)

### 2.1 ReWOO → Stage 1 Decompose (R-1.1, R-4.2)
- **Original design:** a Planner writes the whole plan in **one** LLM call; Workers run the tools; a Solver combines the evidence. Steps are linked by `#E<n>` placeholders, e.g. `#E2 = LLM[... Given context: #E1]`.
  ([prompts/planner.py](https://raw.githubusercontent.com/billxbf/ReWOO/main/prompts/planner.py), [algos/PWS.py](https://raw.githubusercontent.com/billxbf/ReWOO/main/algos/PWS.py))
- **Weaknesses found in the reference parser:**
  - It parses line by line from free text.
  - Labels longer than 3 characters fail, so `#E10` and above break.
  - Execution is strictly sequential, with no DAG or cycle check.
  - Results are substituted with the regex `#E\d+`.
- **Reported result:** ~5× token efficiency and +4% accuracy on HotpotQA *(paper)*.
- **Implications for ACS:**
  - Keep the "plan everything upfront, with symbolic placeholders" idea.
  - Replace the text format with a **typed flat node list** `{id, goal, target, deps[], verification_criteria[], inputs: ["#E1", ...]}`.
  - Check the graph is acyclic (topological sort) and run nodes **by dependency order**. Independent nodes can run in parallel (R-1.1 "exposes parallelizable sub-tasks").
  - In ACS, placeholders resolve to **artifact outputs** of completed nodes: the file paths changed, the checkpoint commit SHA, and a summary.
  - A plan fixed upfront cannot adapt. Stage 4 backtracking (R-1.4) supplies that adaptation at node level.

### 2.2 Tree of Thoughts → Stage 2 Branch & Score (R-1.2, R-4.3)
- **Algorithm:** generate (`sample` = n independent completions, or `propose` = one call listing several options) → evaluate (`value` = each state scored independently n times, or `vote` = one comparison across states) → select (greedy top-b, or sampled).
  - The reference code caches values per prompt and scores duplicates as 0.
  - Game-of-24 maps `sure / likely / impossible` to `20 / 1 / 0.001`; the code itself calls this "ad hoc".
  ([bfs.py](https://raw.githubusercontent.com/princeton-nlp/tree-of-thought-llm/master/src/tot/methods/bfs.py), [game24.py](https://raw.githubusercontent.com/princeton-nlp/tree-of-thought-llm/master/src/tot/tasks/game24.py))
- **Script defaults:**
  - Game of 24: propose / value (3 samples) / greedy b=5.
  - Creative writing: sample k=5 / vote ×5 / b=1.
- **Cost:** grows roughly as breadth × samples × depth; one third-party estimate puts it at >100× a single CoT run.
- **Implication for ACS:** use `propose` (one call → k hypotheses), since it is cheaper than k independent samples. Bounded k is already in the brief (k=1 or k=3, R-5.3).

### 2.3 Graph of Thoughts → Stage 2 "merge complementary ideas" (R-1.2)
- **Architecture:** a Controller runs a static Graph of Operations, producing a Graph Reasoning State. Prompter and Parser each have 5 methods (generate / aggregate / improve / validate / score).
  - Operations: `Generate`, `Score`, `ValidateAndImprove(num_tries=3)`, `Aggregate`, `KeepBestN`, `KeepValid`.
  ([operations README](https://raw.githubusercontent.com/spcl/graph-of-thoughts/main/graph_of_thoughts/operations/README.md))
- **Reported result:** 62% better sorting quality than ToT at >31% lower cost *(paper)*.
- **Packaging:** the PyPI 0.0.2 release (2023) pulls in torch, transformers and `openai>=0.27`, so it is unsuitable as a dependency.
- **Implication for ACS:** BRANCH needs only two GoT operations, `Aggregate` (merge the strongest sub-ideas into one plan) and `KeepBestN`. A small typed reimplementation is enough.

### 2.4 LATS → Stage 2 scoring + Stage 4 backtracking (R-1.4, R-4.3, R-4.6, R-5.4)
- **Node:** `{state, parent, children, visits, value, depth, is_terminal, reward}`.
- **UCT:** `value/visits + w·sqrt(ln(parent.visits)/visits)`.
  - The HotPotQA code uses `sqrt(2·ln N/n)`; the programming code uses `w=1.0`.
  - In the paper, w=0.5 performed worse and w=2.0 converged faster but was not more accurate.
- **Value:** `V = λ·LM_score + (1−λ)·self_consistency`, with λ=0.5 for QA and **λ=0.8 for programming** *(paper)*.
- **Backprop:** running mean; a failed terminal counts as −1. Failed trajectories plus their reflections are fed into later value and generation prompts.
  ([hotpot/lats.py](https://raw.githubusercontent.com/andyz245/LanguageAgentTreeSearch/main/hotpot/lats.py), [programming/mcts.py](https://raw.githubusercontent.com/andyz245/LanguageAgentTreeSearch/main/programming/mcts.py))
- **Programming defaults:** n=5 children, max_iters=8, reward = fraction of internal tests passed.
- **⚠️ Test leakage:** the programming reward also adds `reward_real` from the hidden benchmark tests. This is effectively test leakage. **ACS must keep the critic's checks held out from the search signal.** This is exactly the overfitting risk R-1.5 targets.
- **⚠️ Revertible state:** LATS needs an environment that can **revert to earlier states**. In ACS, one git worktree per hypothesis gives this for free (R-3.5.2).
- **Implications for ACS:**
  - The "lookahead value function" (R-4.3) is a **pre-execution** LM estimate, using LATS λ-blending with self-consistency.
  - After execution, the node's reward comes from **deterministic VERIFY results**, not from LM opinion. The code uses this approach because LM values are noisy.

### 2.5 ReAct → Stage 3 Act & Ground (R-1.3)
- **Format:** `Thought i / Action i / Observation i`, with the LLM stopped at `\nObservation i:` so it cannot invent observations. Capped at 7 steps, then a forced finish.
  ([hotpotqa.ipynb](https://raw.githubusercontent.com/ysymyth/ReAct/master/hotpotqa.ipynb))
- **Known failure modes:** repetitive loops and reasoning errors *(Google Research blog)*.
- **Implications for ACS:**
  - Observations come **only** from real tool results: file reads, the patch applier and the sandbox.
  - Cap the steps per SYNTH.
  - Detect loops with the error-hash breaker (R-6.1).

### 2.6 Reflexion → Stage 4 Reflect (R-1.4, R-3.5.3, R-4.6)
- **Design:** Actor → Evaluator (binary, scalar or test-based) → Self-Reflection → episodic text buffer.
  - The code keeps the **last 3** reflections (`memory[-3:]`).
  - In the programming loop, only the *latest* reflection goes back into the prompt (max_iters=10).
  ([reflexion.py](https://raw.githubusercontent.com/noahshinn/reflexion/main/programming_runs/reflexion.py))
- **Reported result:** 91% vs 80% pass@1 on HumanEval *(paper)*.
- **Pitfalls:** hallucinated or unhelpful reflections; local minima; dependence on test quality.
- **Implications for ACS:**
  - The brief already requires a **structured** entry, `{error_hash, root_cause, falsified_assumption}` (R-3.5.3), rather than free text. That reduces hallucination risk, because the `error_hash` is computed deterministically from real output, not written by the LLM.
  - Feed a **bounded window** (latest 3 relevant entries) into prompts, and keep the full log on disk.

---

## 3. Orchestration & schema layer (R-1.1, R-3.2, R-4.0, R-7.1)

### 3.1 Pydantic AI 2.77 (R-8.8)
- **Structured output:** `output_type=` with `ToolOutput` / `NativeOutput` / `PromptedOutput`. Validation failures trigger a model retry (`Agent(retries={'output': N})`, `ModelRetry` in `@output_validator`).
- **Claude:** with thinking enabled, it switches automatically to Native Output (Claude `output_config.format`), with a fallback to tool output.
- **Testing:** `TestModel`, `FunctionModel`, `agent.override(model=...)` and `ALLOW_MODEL_REQUESTS=False` give **deterministic tests with no LLM calls**. This is essential for testing the CoT loop.
- **Python:** needs 3.11 or later.
- **MCP:** the client is `MCPToolset` (wraps FastMCP 4, which is built on `mcp` v2).
- **`pydantic_graph`:** exists, but its V2 **removed persistence**. Since the brief names LangGraph/PocketFlow for the graph anyway, it is not used as the runtime.
  ([output.md](https://github.com/pydantic/pydantic-ai/blob/main/docs/output.md), [testing.md](https://github.com/pydantic/pydantic-ai/blob/main/docs/testing.md), [graph.md](https://github.com/pydantic/pydantic-ai/blob/main/docs/graph.md))

### 3.2 Instructor 1.18 (R-8.9)
- **Status:** maintained, but the core has heavy dependencies (openai≥2, aiohttp, rich, typer, ...).
- **⚠️ Claude incompatibility:** `Mode.TOOLS` *forces* tool choice, and forced `tool_choice` returns HTTP 400 on current Claude models (Opus 5.5, Sonnet 5.5, Fable 5.x). Only `Mode.JSON_SCHEMA` is safe there.
- **Conclusion:** Pydantic AI covers everything Instructor would add.

### 3.3 Claude API constraints that shape the envelope schema
- **JSON output:** native structured output via `output_config={"format": {"type": "json_schema", ...}}`, or `strict: true` tools (both need `additionalProperties: false`).
- **⚠️ No recursive schemas.** The DECOMPOSE DAG must be a **flat list with id references**, which ReWOO's design wants anyway.
- **No min/max constraints** in the schema: they are enforced client-side by Pydantic validators.
- **⚠️ No forced tool choice** (`tool_choice: any/tool` returns 400 on Opus 5.5, Sonnet 5.5 and Fable 5.x): use `auto` + `strict`, or `output_config.format`.

### 3.4 LangGraph 1.2.24 (R-8.10)
- **Graph model:** `StateGraph` with reducer-typed state, `add_conditional_edges` and **cycles**. `Send` / `Command(goto=[Send…])` gives map-style fan-out, which fits parallel DAG nodes and parallel hypotheses.
- **Checkpointing:** `RetryPolicy` and `CachePolicy` are available. Checkpointers: `InMemorySaver`, and `langgraph-checkpoint-sqlite` 3.1.3 (`SqliteSaver`), which supports **crash-resume**.
- **⚠️ Recursion limit:** `recursion_limit` now defaults to **10007** on main; older docs say 25. **Always set it explicitly.** It acts as a last-resort guard under the R-6 breakers.
- **Cost:** depends on `langchain-core>=1.4.7,<2`.
- **Not used:** `interrupt()` exists, but ACS has **zero mandatory gates** (R-0.4).
  ([types.py](https://raw.githubusercontent.com/langchain-ai/langgraph/main/libs/langgraph/langgraph/types.py), [_config.py](https://raw.githubusercontent.com/langchain-ai/langgraph/main/libs/langgraph/langgraph/_internal/_config.py))

### 3.5 PocketFlow 0.0.3 (R-8.11)
- **Core:** about 96 lines, stdlib only. API: `prep / exec / post`; the string returned by `post` is the action; wiring is `a - "fail" >> b`.
- **⚠️ No step limit, no checkpointing, untyped shared dict.** Its `while curr:` loop has no step limit or visited set.
- **Conclusion:** viable only if vendored and wrapped with a step guard plus our own JSON checkpoint.
  ([pocketflow/__init__.py](https://raw.githubusercontent.com/The-Pocket/PocketFlow/main/pocketflow/__init__.py))

### 3.6 MCP Python SDK 2.3.0 (R-8.16)
- **⚠️ Breaking v2 changes:**
  - It implements spec revision **2026-07-28**, and still serves 2025-11-25.
  - **`FastMCP` was renamed `MCPServer`**; `mcp.server.fastmcp` no longer exists.
  - Context is now a `ctx: Context` parameter.
  - The `Client` is new; `streamablehttp_client` was removed.
  - Types moved to the `mcp-types` package.
  - `McpError` is now `MCPError`.
- **Structured output:** returning a Pydantic model produces an `outputSchema` and `structured_content`, which matches the typed envelopes.
- **Tool annotations:** `ToolAnnotations(read_only_hint, destructive_hint, idempotent_hint, open_world_hint)`. These map onto the **blast-radius tag** (R-6.3). The docs say they are "hints, not security", so **ACS must enforce its own policy**.
  ([migration](https://py.sdk.modelcontextprotocol.io/migration/index.md), [tools](https://py.sdk.modelcontextprotocol.io/servers/tools/index.md))

---

## 4. Execution, verification & tracing (R-1.3, R-1.5, R-4.4–R-4.7, R-7.2, R-7.3)

### 4.1 Aider edit format (R-8.12)
- **Edit formats:** `whole`, `diff` (SEARCH/REPLACE), `diff-fenced`, `udiff`.
- **SEARCH/REPLACE block:** `path` on its own line, then a fence containing `<<<<<<< SEARCH` / old / `=======` / new / `>>>>>>> REPLACE`.
- **How blocks are applied:** exact match → leading-whitespace-tolerant match → strip a spurious blank line → `...` elision handling.
  - The edit-distance fuzzy matcher is **dead code** (an unconditional `return` comes before it).
  - On failure, a "did you mean" hint (similar lines, ratio 0.6) goes back to the model.
  ([editblock_coder.py](https://raw.githubusercontent.com/Aider-AI/aider/main/aider/coders/editblock_coder.py))
- **Why not import it:**
  - The Python scripting API is "not officially supported".
  - It auto-commits with LLM-written messages and also commits a dirty tree first.
  - It needs Python `<3.13`, it is near-dormant, and its dependency tree is huge.
- **Conclusion:** **reimplement the format and applier** (about 150 LOC). The brief says "Aider-*style* … diffs" (R-7.2), which this satisfies. ACS owns commits through CHECKPOINT.

### 4.2 Sandboxes: SWE-ReX vs E2B (R-8.13, R-8.14)

| | SWE-ReX 1.4.0 | E2B 2.67.1 |
|---|---|---|
| Model | `Deployment` (local / docker / modal / fargate / daytona) → `RemoteRuntime` over HTTP; async; `execute(Command)`, `run_in_session(BashAction)`, file ops | `Sandbox.create(allow_internet_access=False, timeout=)`; `commands.run(cmd, cwd, timeout)`; `files.write_files` |
| Isolation | Docker container (network policy is up to us: `--network none`) | Firecracker microVM |
| Cost / access | local Docker, no account; ~19 s cold start in docs | E2B account; cloud, or self-hosted "E2B Runtime"/"Embed" (docker compose; KVM likely **UNVERIFIED**) |
| Health | **stagnant** (no release since 2025-08) | very active |
| Worktree flow | bind-mount the worktree (local) | upload the worktree, run, pull back results |

- **Conclusion:** the brief says "SWE-ReX/E2B" (R-4.5) and "SWE-ReX (or E2B)" (R-7.2). Build an ACS `Sandbox` protocol with **two production adapters**:
  - SWE-ReX Docker is the default: local, no account needed, works with bind-mounted worktrees.
  - E2B is opt-in: stronger isolation, remote scale.
- A plain `subprocess` runner is useful **only as a test double**. It lacks filesystem, network and resource isolation, so it does **not** meet R-4.5.

### 4.3 Promptfoo 0.126.0 (R-8.15)
- **Runtime:** npm package, MIT, **Node ≥ 22.22**. The PyPI `promptfoo` package is just an `npx …@latest` wrapper, so pin the npm version instead.
- **Assertions:** `llm-rubric`, `g-eval`, `model-graded-closedqa`, `factuality`, `select-best`, `trajectory:goal-success`, plus `python` / `javascript` code assertions.
- **Claude as grader:** `defaultTest.options.provider: anthropic:messages:<model>`, or `--grader`.
  - ⚠️ If that is not set explicitly, the grader is chosen automatically from whatever credentials are present.
- **CLI:** `npx promptfoo@0.126.0 eval -c cfg.yaml -o results.json --no-cache --no-write --no-table --no-share`.
  - Exit codes: **0** pass / **100** test failure / **1** error.
- **⚠️ Risk:** OpenAI announced its acquisition on 2026-03-09 and pledged to keep it open source. The license on main is still MIT. Pin the version and keep the rubric YAML portable.

### 4.4 Langfuse SDK 5.2.0 (R-8.17)
- **SDK:** OTel-based. API: `get_client()`, `start_as_current_observation(as_type=…)`, `@observe`, and observation types `agent / tool / evaluator / span / generation`. `create_score(...)` attaches scores. Python 3.11 or later. Needs server ≥ 4.59.
- **Mapping the hypothesis tree:**
  - 1 trace per run.
  - 1 `agent` observation per DAG node.
  - Child `span`s per hypothesis, linked through `trace_context={"trace_id", "parent_span_id"}`.
  - VERIFY runs as `tool`, the critic as `evaluator`, and branch values as scores.
- **No-op behaviour:** without connection settings the SDK falls back to an OTel no-op tracer (verified in source), so tests and offline use do not break. ACS enables export explicitly (`ACS_LANGFUSE_ENABLED`).
- **Self-hosting:** web, worker, Postgres 17, ClickHouse, Redis 7 and MinIO. That is too heavy to be a test dependency, so test against Langfuse Cloud or skip.

### 4.5 Git worktrees (R-3.5.2, R-5.2)
- **Create:** `git worktree add -b acs/<run>/<node>/<hyp> <path> <base-sha>`. Use an explicit base SHA, and give each hypothesis its own branch, because a branch can be checked out in only one worktree.
- **Prune a loser:** `git worktree remove --force` + `git branch -D`. This is how pruned branches "vanish without polluting history".
- **Recover after a crash:** run `git worktree prune` + `git worktree list --porcelain` at startup.
- **Concurrency:** serialize ref- and index-mutating git commands behind one process-wide lock.
- **Worktrees vs stashes:** stashes cannot hold parallel hypotheses, so **worktrees** are the right choice of the two the brief allows.

---

## 5. Existing ACS assets worth reusing (the `claude` / `gemini` branches)

| Asset | Location | Reuse in v0.4 |
|---|---|---|
| `pc-guard.py` (1,022 LOC): Red-zone vault regexes, priv-esc, `git push` / publish / `rm -rf` brakes, exfiltration and env-dump detection | `tools/hooks/pc-guard.py` | **Blast-radius classifier** (R-6.3): tag commands `destructive` / `external` before SYNTH, VERIFY or CHECKPOINT execute anything |
| Hardened git helpers: `_run_hardened_git`, worktree pointer verification, porcelain parsing, `lane-check` manifests | `tools/uccs.py` | Worktree manager, plus the "pruned branch left no residue" verification |
| "Owned files" disjointness and max-4 parallel wave concept | `UCCS-Framework.md`, gemini `pipeline/workflows/*.py` | The rule that lets independent DAG nodes run in parallel without checkpoint conflicts |
| `Builder ≠ Verifier` separation | framework §12 | Independent critic (R-1.5): separate model, prompt and context from the builder |
| Untrusted-text sanitizer (`_sanitize_untrusted_text`) | gemini `lean_step_loop.py` | Prompt-injection hygiene for file contents and tool output fed back into prompts |
| §7 security baseline, `DONE / DONE (UNVERIFIED) / NOT DONE` honesty | framework §7–8 | The critic rubric baseline, and the structure of the diagnostic bundle |
| stdlib test runner and test-drive fixture | `tests/run_tests.py`, `tests/testdrive-fixture/` | A pattern for the scenario fixture repos |

**Two tensions with the current editions** (recorded as Q-5 and Q-6; resolved in PLAN.md §9 without changing the brief):
1. The current editions are *human-gated* and *stdlib-only, Python 3.10+*. The brief is *gate-free* and names third-party libraries that need **Python ≥ 3.11** (pydantic-ai, langfuse, e2b), plus **Node ≥ 22** (promptfoo) and **Docker** (SWE-ReX).
2. The current name is "Agentic Command System"; the brief says "**Artifact** Command System".

---

## 6. Risk register

| # | Risk | Source | Mitigation in plan |
|---|---|---|---|
| K-1 | Search cost blows up (ToT/LATS can cost >100× CoT) | §2.2, §2.4 | Breaker limits (R-6.2) + a per-run token/time budget; `propose` instead of k samples; k=1 default for deterministic nodes (R-5.3) |
| K-2 | LM value function is unreliable | §2.4 | Pre-execution value only *ranks* hypotheses; post-execution reward comes from deterministic VERIFY results |
| K-3 | Tests leak into the search, causing overfitting | §2.4 (LATS `reward_real`) | The critic rubric and held-out checks are never shown to BRANCH/SYNTH (R-1.5) |
| K-4 | Reflections are hallucinated | §2.6 | Deterministic `error_hash`; structured entry; the critic sees raw evidence, not just reflections |
| K-5 | SWE-ReX is stagnant | §4.2 | `Sandbox` protocol + E2B adapter; pinned version |
| K-6 | Promptfoo direction after the acquisition | §4.3 | Pinned 0.126.0; portable rubric YAML; isolated behind a `RubricRunner` interface |
| K-7 | MCP SDK v2 churn (FastMCP → MCPServer) | §3.6 | Pin `mcp>=2.3,<3`; adapter module |
| K-8 | Claude rejects forced tool choice and recursive schemas | §3.3 | Flat DAG schema; Pydantic AI native output |
| K-9 | Langfuse self-hosting is heavy | §4.4 | Local JSONL tree as a mirror; Langfuse export is opt-in |
| K-10 | Prompt injection through workspace files or tool output | §5 | Untrusted-data framing + sanitizer; blast-radius policy enforced in code, not by the LLM |
| K-11 | A "gate-free" run takes an irreversible action | R-6.3 | Blast-radius classifier is fail-closed; opt-in is declared **before** the run; the default trips the breaker |
