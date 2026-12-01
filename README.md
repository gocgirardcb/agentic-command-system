# ACS: Artifact Command System

A **gate-free, autonomous** Chain-of-Thought framework that implements the **ACS v0.4 CoT protocol**: five reasoning
stages with automatic backtracking and **no mandatory human gates**, running directly on plain workspace files and
Git worktrees.

```
1. Decompose (ReWOO DAG) → 2. Branch & Score (ToT / GoT / LATS) → 3. Act & Verify (ReAct + sandbox)
      PASS → 5. Critique & Save (critic + git commit)
      FAIL → 4. Reflect & Backtrack (Reflexion memory + prune/pivot) → back to 2 or 3
Circuit breakers (exception-only escalation): repeated error hash · search tree exhausted · blast radius
```

Package `acs-artifact` **0.1.0** implements protocol **v0.4**. The design record lives in
[`planning/acs-v0.4/`](planning/acs-v0.4/): REQUIREMENTS (frozen brief), RESEARCH, PLAN, and
[IMPLEMENTATION](planning/acs-v0.4/IMPLEMENTATION.md) (status and deviations).

> **Its own engine.** This `artifact` edition runs on the `acs` engine in this branch. It neither uses nor depends
> on the UCCS engine (`tools/uccs.py`) that powers the human-gated
> [`claude`](https://github.com/gocgirardcb/agentic-command-system/tree/claude) and
> [`gemini`](https://github.com/gocgirardcb/agentic-command-system/tree/gemini) editions.
> Hub: [agentic-command-system](https://github.com/gocgirardcb/agentic-command-system).

---

## Requirements

| Need | Why |
|---|---|
| Python **≥ 3.11** | pydantic-ai, langfuse and e2b require it |
| `git` | every hypothesis is an isolated worktree |
| **Docker** | default SWE-ReX sandbox (alternatively E2B) |
| **Node ≥ 22** + `npx` | Promptfoo critic (alternatively `ACS_RUBRIC_RUNNER=reasoner`) |
| Claude model access | the reasoning roles run on Claude through Pydantic AI's Anthropic provider |
| Langfuse (optional) | `ACS_LANGFUSE_ENABLED=true`; the Langfuse SDK reads its own connection settings |

## Install the engine

```bash
git clone -b artifact https://github.com/gocgirardcb/agentic-command-system.git acs-artifact
cd acs-artifact
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[swerex]"          # add ,e2b for the E2B sandbox; ,dev for tests
acs sandbox build-image             # offline SWE-ReX image (wheels downloaded on the host, installed with --no-index)
```

## Use it from Claude Code: `acs install`

```bash
acs install /path/to/your-project   # --skip-image to skip the sandbox build, --force to overwrite managed files
acs doctor  /path/to/your-project   # readiness checks (Python, git, Docker, sandbox image, Node)
acs uninstall /path/to/your-project # removes only what install added; keeps policy, config and runs
```

| Written by `acs install` | Purpose |
|---|---|
| `.mcp.json` | registers the `acs` MCP server (`acs mcp serve --project`); other servers are kept |
| `.claude/settings.json` | enables that server and **denies agent edits** to `.acs/policy.json` and `.acs/runs/` |
| `.claude/commands/acs-run.md`, `acs-status.md`, `acs-resume.md`, `acs-doctor.md` | `/acs-run <goal>`, `/acs-status`, `/acs-resume`, `/acs-doctor` |
| `CLAUDE.md` | a managed `<!-- acs:begin -->` block; your content is preserved |
| `.acs/policy.json`, `.acs/config.json` | opt-in policy (all `false`) and project settings, created only if missing |
| `.acs/install.json` | manifest, so `uninstall` touches only files ACS wrote and you didn't edit |

The `acs` MCP server gives Claude Code five tools: `acs_start_run`, `acs_run_status`, `acs_list_runs`,
`acs_resume_run` and `acs_doctor`. A run starts as a detached background process, so it can take longer than an
MCP tool-call timeout. On purpose, these tools take **no opt-in parameters**: the agent calling them can never
widen the blast radius.

## Run

```bash
cd /path/to/your/repo
acs run --goal "Fix the compound QST rounding bug in src/tax_calculator.py"
```

The run never stops to ask questions. It ends in one of two ways:

- **`DONE`**: every DAG node passed verification and the critic. You audit **one clean branch**,
  `acs/<run_id>/result`, with one squashed commit per DAG node. Your current branch is never touched.
- **`ESCALATED`**: a circuit breaker tripped. `.acs/runs/<run_id>/bundle/<node>.md` lists every tried hypothesis,
  every falsified assumption and the **best partial diff**.

Other commands:

```bash
acs inspect-run <run_id>            # DAG, hypothesis trees, episodic failures
acs resume <run_id>                 # continue a crashed run from its last LangGraph checkpoint
acs clean <run_id> [--all]          # remove leftover worktrees / hypothesis branches
acs mcp serve --project <dir>       # control server (what `acs install` registers)
acs mcp serve --run <run_id>        # run-scoped server: the 7 command tools over MCP stdio
```

Settings come from `.acs/config.json`; `ACS_*` environment variables override it.

### Blast-radius opt-in (R-6.3)

Inspection, branching, patching and sandboxed tests run fully autonomously. **Destructive** commands (`rm -rf`
outside caches, `git reset --hard`, …) and **external** side effects (push, publish, deploy, uploads, remote shells)
are blocked unless you opt in **before** the run:

```bash
acs run --goal "..." --allow-external          # or --allow-destructive
# or persist it: .acs/policy.json  {"allow_destructive": false, "allow_external": true}
```

A blocked command trips the breaker; the run escalates instead of prompting. Some actions are never allowed, even
with opt-in: reading credential vaults or `.env*`, dumping the environment, piping a download into a shell, and
tampering with ACS itself. These rules are ported from the existing ACS `pc-guard`.

## How it works

| Stage | Command(s) | Implementation |
|---|---|---|
| grounding | `INSPECT` | reads goal-relevant tracked files, `git log`/`git diff` → `context.json` |
| 1 Decompose | `DECOMPOSE` | Planner agent → flat, acyclic DAG `E1..En` with `#E<n>` placeholders, `verify` commands, `owned_files`; independent nodes with disjoint files run **in parallel** (LangGraph `Send`) |
| 2 Branch & Score | `BRANCH` | ToT *propose* k candidates (k=1 deterministic, k=3 ambiguous) → LATS value `λ·LM + (1−λ)·self-consistency` → GoT merge into the top plan → UCT selection |
| 3 Act & Verify | `SYNTH` → `VERIFY` | ReAct loop (read / edit / finish) with Aider-style SEARCH/REPLACE edits in the hypothesis worktree → deterministic checks in the sandbox (network off) → optional Promptfoo rubric |
| 4 Reflect & Backtrack | `REFLECT` | structured post-mortem `{error_hash, root_cause, falsified_assumption}` → refine the branch, backtrack via UCT, or LATS-expand from the best failed node |
| 5 Critique & Save | `CHECKPOINT` | independent adversarial critic (different model and prompt; held-out rubric; no builder reasoning) → squash-commit to `acs/<run>/result` → losing branches deleted |

Every reasoning turn produces a typed JSON **envelope**. The envelope carries the brief's fields: `branch_id`,
`parent_branch`, `cmd`, `target`, `hypothesis`, `falsifiable_check`, `prior_reflections` and `verify`, plus a
command-specific `args` field. Each envelope is validated by Pydantic AI and routed to the matching **MCP tool**
(`mcp` v2 `MCPServer`). It is also logged to `envelopes.jsonl` and to the Langfuse trace.

### Circuit breakers

| Breaker | Trigger | Default |
|---|---|---|
| Error-hash cycle (R-6.1) | the same normalized error hash on consecutive reflections of a branch → prune it | `ACS_HASH_STOP_REPEATS=2` |
| Tree exhaustion (R-6.2) | no open hypothesis and no expandable node within the limits | `ACS_MAX_DEPTH=3`, `ACS_MAX_BRANCHES_PER_NODE=9`, `ACS_MAX_REFINES_PER_BRANCH=3` |
| Blast radius (R-6.3) | a command classified destructive or external without opt-in | policy file / CLI flags |
| Budget (defense in depth) | wall-clock limit | `ACS_MAX_WALL_SECONDS=3600` |

### Configuration (`ACS_*` environment variables)

| Setting | Default |
|---|---|
| `ACS_PLANNER_MODEL` / `ACS_BUILDER_MODEL` / `ACS_CRITIC_MODEL` | `anthropic:claude-opus-5-5` / `anthropic:claude-sonnet-5-5` / `anthropic:claude-opus-5-5` |
| `ACS_K_DETERMINISTIC` / `ACS_K_AMBIGUOUS` | `1` / `3` |
| `ACS_REACT_MAX_STEPS`, `ACS_MEMORY_WINDOW`, `ACS_UCT_W`, `ACS_VALUE_LAMBDA` | `8`, `3`, `1.0`, `0.8` |
| `ACS_SANDBOX` | `swerex` (`e2b`; `local` is an **unisolated test double**, which also needs `ACS_ALLOW_UNSAFE_LOCAL_SANDBOX=1`) |
| `ACS_RUBRIC_RUNNER` | `promptfoo` (pinned `0.126.0`, explicit Claude grader) or `reasoner` |
| `ACS_LANGFUSE_ENABLED` / `ACS_REQUIRE_LANGFUSE` | `false` / `false` (with export disabled, runs trace to `trace.jsonl` only) |
| `ACS_ROUTE_VIA_MCP` | `true` |

### State on disk

```
.acs/                                # git-excluded automatically
  policy.json                        # optional opt-in policy
  runs/<run_id>/
    run.json  context.json  dag.json  envelopes.jsonl  trace.jsonl  checkpoints.sqlite
    nodes/<E>/tree.json  episodic.jsonl  artifact.json  diffs/<branch>.patch  verify-<branch>.json
    bundle/<E>.json  <E>.md  <E>.best.diff
  worktrees/<run_id>/<branch>/       # live hypotheses (removed when pruned or merged)
```

## Security notes

- The sandbox container joins an `--internal` Docker network, so it has **no egress**. It drops all capabilities,
  sets `no-new-privileges`, has memory, PID and CPU limits, and mounts only the run's worktree directory.
- Repository hooks and commit signing are disabled for ACS's internal git commands. Nothing is ever pushed.
- Workspace content and tool output are framed as `<untrusted_data>` and sanitized before they reach a prompt.
  The LLM cannot widen the opt-in policy.
- Credential-shaped values and secret-named fields are masked in `trace.jsonl` and in Langfuse exports.

## Tests

```bash
pip install -e ".[dev,swerex]"
python -m pytest -q          # no LLM calls (scripted Pydantic AI FunctionModels)
```

| Suite | What it covers |
|---|---|
| `tests/unit` | schemas, DAG, UCT, error hash, patcher, blast radius, worktrees, installer, control plane, doctor; contract tests for Pydantic AI retries, the Langfuse span tree, MCP (in-memory and stdio) and Promptfoo |
| `tests/scenario` | real git + local test double: happy path, backtrack, refine, error-hash prune, tree exhaustion, blast radius, critic rejection, parallel DAG with placeholders, crash-resume, MCP vs direct routing |
| `tests/integration` | real SWE-ReX Docker sandbox (egress blocked, timeouts) and a full run through it; E2B when `ACS_E2B_TESTS=1` |
| `tests/test_traceability.py` | fails if any requirement in R-0 to R-7 lacks a test |

Docker, Promptfoo and E2B tests skip automatically when their prerequisites are missing.
