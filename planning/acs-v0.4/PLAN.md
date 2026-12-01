# ACS v0.4 — Implementation Plan (Artifact Command System)

> **Status:** APPROVED and IMPLEMENTED (package `acs-artifact` 0.1.0). See [IMPLEMENTATION.md](IMPLEMENTATION.md) for work-package status and deviations.
> **Inputs:** [REQUIREMENTS.md](REQUIREMENTS.md) (frozen brief, `R-*` IDs) · [RESEARCH.md](RESEARCH.md) (evidence, `K-*` risks).
> **Rule:** the plan **does not change any requirement**.
> - Where the brief offers an either/or, §2 picks one option and records why. The other option stays allowed.
> - Where the brief is silent (numbers, file layout), §9 proposes **configurable defaults**, marked as defaults.

---

## 1. Architecture at a glance

```
                     ┌──────────────────── LangGraph StateGraph (SqliteSaver checkpointer) ────────────────────┐
 goal ─▶ INSPECT ─▶ DECOMPOSE ─▶ SCHEDULER ──Send(node)──▶ ┌─ per-DAG-node subgraph ───────────────────────────┐
           (R-4.1)   (R-4.2)      (ready nodes,             │ BRANCH ─▶ SYNTH ─▶ VERIFY ──pass──▶ CHECKPOINT ───┼─▶ SCHEDULER
                                   topo order)              │ (R-4.3)  (R-4.4)  (R-4.5)            (R-4.7)      │   (unlock deps)
                                                            │   ▲         ▲        │fail                         │
                                                            │   │backtrack│refine  ▼                             │
                                                            │   └─────────┴──── REFLECT (R-4.6) ──breaker──▶ ESCALATE (R-6)
                                                            └───────────────────────────────────────────────────┘
 State on disk (R-2):  .acs/runs/<run_id>/{dag.json, tree.jsonl, episodic.jsonl, envelopes.jsonl, bundle/}
 Git (R-3.5.2):        worktree per hypothesis → acs/<run>/<node>/<hyp>; winners merged onto acs/<run>/result
 Tools (R-4.0):        7 commands exposed as MCP tools (mcp.MCPServer) with blast-radius annotations
 Traces (R-2.5):       Langfuse trace per run → agent obs per DAG node → span per hypothesis → tool / evaluator children
```

**Stage → command mapping** (answers Q-3 without changing either list):

| Stage (R-1) | Command(s) (R-4) | Notes |
|---|---|---|
| (grounding for stage 1) | `INSPECT` | The brief says INSPECT "feeds grounded repo state into DECOMPOSE", so it runs before stage 1 and can be re-entered by REFLECT for more context. |
| 1. Decompose | `DECOMPOSE` | ReWOO-style flat DAG with `#E<n>` placeholders |
| 2. Branch & Score | `BRANCH` | ToT propose + LATS value + GoT aggregate |
| 3. Act & Verify / Ground | `SYNTH` → `VERIFY` | ReAct loop, SEARCH/REPLACE diffs, sandbox |
| 4. Reflect & Backtrack | `REFLECT` | Reflexion entry + LATS refine/backtrack + breakers |
| 5. Critique & Save | `CHECKPOINT` | Independent critic (Promptfoo) → git commit → Langfuse tree |

---

## 2. Decision log (choices inside what the brief allows)

| ID | Brief allows | Chosen | Why (evidence) | Alternative kept |
|---|---|---|---|---|
| D-1 | Pydantic AI **or** Instructor (R-3.2, R-7.1) | **Pydantic AI 2.77** + Pydantic v2 models as the envelope source of truth | Native Claude structured output; built-in validation retries; `TestModel`/`FunctionModel` allow the CoT loop to be tested without an LLM. Instructor's forced-tool mode returns 400 on current Claude models, and its dependencies are heavy (RESEARCH §3.1–3.3). | Instructor `Mode.JSON_SCHEMA` could replace the call layer, since the envelope models do not depend on it |
| D-2 | LangGraph **or** PocketFlow (R-4.0, R-7.1) | **LangGraph 1.2** + `langgraph-checkpoint-sqlite` | Cycles, `Send` fan-out for parallel DAG nodes, crash-resume checkpoints. LangGraph is also named for stage 5 (R-1.5). PocketFlow has no step guard and no checkpointing (RESEARCH §3.4–3.5). | Node logic is plain functions over typed state, so a vendored PocketFlow runner stays possible |
| D-3 | SWE-ReX **or** E2B (R-4.5, R-7.2) | **Both**, as adapters behind one `Sandbox` protocol. SWE-ReX Docker is the default; E2B is opt-in. | SWE-ReX: local, no account needed, bind-mounts worktrees, but stagnant (K-5). E2B: active, microVM, but needs an E2B account or self-hosting (RESEARCH §4.2). | A local `subprocess` sandbox exists **only as a test double**; it does not satisfy R-4.5. |
| D-4 | Worktrees **or** stashes (R-3.5.2) | **Git worktrees** | Parallel hypotheses need simultaneous checkouts; stashes are serial (RESEARCH §4.5). | none needed |
| D-5 | "Aider diffs" / "Aider-style" (R-1.3, R-7.2) | **Reimplement** Aider's SEARCH/REPLACE format and applier (~150 LOC) | Aider's scripting API is unsupported. It auto-commits on its own, needs Python <3.13, and is near-dormant (RESEARCH §4.1). | `udiff` format can be added later |
| D-6 | Promptfoo rubrics (R-1.5, R-4.5, R-7.3) | **Promptfoo CLI pinned `0.126.0`**, with `anthropic:messages:<model>` as an **explicit** grader | Required by the brief. Pinned version and explicit grader avoid the "auto grader = same model" trap and drift after the acquisition (K-6). | — |
| D-7 | MCP python-sdk (R-4.0, R-7.3) | **`mcp>=2.3,<3`**, `MCPServer` | v2 is GA; FastMCP was renamed (K-7). | — |
| D-8 | Langfuse (R-2.5, R-3.3, R-4.7, R-7.3) | **`langfuse>=5.2,<6`** SDK behind a `Tracer` port, plus a local JSONL mirror of the tree | The tree must be auditable even offline. Export is opt-in; otherwise the SDK is a no-op (RESEARCH §4.4). | — |
| D-9 | Seven research algorithms (R-8.2–R-8.7) | **Reimplement** as small typed modules | None of them is maintained or installable usefully (RESEARCH §1). | — |
| D-10 | LLM provider (not specified) | Claude via Pydantic AI, models set in config. Builder and critic use **different** model and prompt settings. | Default to the latest Claude models. Builder ≠ Verifier is carried over from existing ACS (RESEARCH §5). Forced `tool_choice` is never used (K-8). | Any Pydantic AI provider |

---

## 3. Target repository layout (new iteration)

Proposed location: a new top-level Python package on this development branch. Where it finally lives is Q-5/Q-9, §9.

```
acs/                          # package: "Artifact Command System"
  __init__.py
  config.py                   # AcsConfig (pydantic-settings): k, depth, branch caps, budgets, models, sandbox, opt-ins
  schemas/
    envelope.py               # BaseEnvelope + 7 command envelopes (discriminated on `cmd`)   ← R-3.4, R-7.1
    dag.py                    # DagNode, Dag (flat, id-referenced, acyclic validator)          ← R-1.1
    tree.py                   # HypothesisNode, HypothesisTree (LATS stats)                    ← R-2.1
    episodic.py               # EpisodicFailure {error_hash, root_cause, falsified_assumption} ← R-3.5.3
    bundle.py                 # DiagnosticBundle                                               ← R-6.0
  cognition/
    rewoo.py                  # planner prompt, placeholder resolution (#E<n>)                 ← R-8.2
    tot.py                    # propose-k, value/vote                                          ← R-8.3
    got.py                    # aggregate / keep-best-n merge                                  ← R-8.4
    lats.py                   # UCT select, backprop, backtrack target                         ← R-8.5
    react.py                  # bounded Thought→Action→Observation loop                        ← R-8.6
    reflexion.py              # post-mortem builder, memory window                             ← R-8.7
    error_hash.py             # deterministic normalizer + hash                                ← R-6.1
  commands/                   # one module per command: pure-ish handlers (state in → state + envelope out)
    inspect.py decompose.py branch.py synth.py verify.py reflect.py checkpoint.py
  graph/
    state.py                  # AcsState (TypedDict + reducers)
    build.py                  # StateGraph wiring, conditional edges, Send fan-out, recursion_limit
    breakers.py               # cycle/hash stop, exhaustion, blast-radius                     ← R-6
  runtime/
    worktree.py               # git worktree manager (create / prune / promote / reconcile)    ← R-3.5.2
    patch.py                  # SEARCH/REPLACE parser + applier                                ← R-1.3, R-7.2
    sandbox/
      base.py                 # Sandbox protocol: run(cmd, cwd, timeout, network=False) → ExecResult
      swerex.py  e2b.py  local_testdouble.py
    rubric/
      promptfoo.py            # writes config YAML, runs pinned CLI, parses results.json        ← R-1.5
    blast_radius.py           # classifier (ported from pc-guard patterns) + opt-in policy     ← R-6.3
  observability/
    tracer.py                 # Tracer port; langfuse adapter; JSONL mirror                    ← R-2.5
  mcp_server.py               # MCPServer exposing the 7 commands as tools with ToolAnnotations ← R-4.0
  cli.py                      # `acs run --goal ... --repo .`, `acs resume <run_id>`, `acs inspect-run <run_id>`
tests/
  unit/ scenario/ fixtures/repos/<seeded-bug repos>/
pyproject.toml                # Python >=3.11; extras: [e2b], [swerex], [dev]
```

---

## 4. Data contracts (Phase 1 core)

### 4.1 Envelope (R-3.2, R-3.4, R-3.5.1, R-7.1)
Every command emits a `BaseEnvelope` carrying **exactly the brief's field set**, plus a typed per-command `args` payload. The brief requires seven envelopes but shows only one; the `args` payload is how the other six are told apart (Q-7, §9).

```python
class BaseEnvelope(BaseModel, extra="forbid"):
    branch_id: str                 # "root" | "hyp-<n>" (ordinary IDs; no coordinates — R-3.1)
    parent_branch: str
    cmd: Literal["INSPECT","DECOMPOSE","BRANCH","SYNTH","VERIFY","REFLECT","CHECKPOINT"]
    target: str                    # relative path, glob, or query — validated: no absolute, no "..", inside repo
    hypothesis: str                # non-empty  ┐ R-3.5.1: required on EVERY turn, before any file is touched
    falsifiable_check: str         # non-empty  ┘ ("Contract: Hypothesis → Check")
    prior_reflections: list[str]   # rendered from episodic memory window
    verify: list[str]              # commands; each must pass blast-radius classification

class SynthEnvelope(BaseEnvelope):  cmd: Literal["SYNTH"];  args: SynthArgs   # edit blocks, target files
# ... InspectEnvelope, DecomposeEnvelope, BranchEnvelope, VerifyEnvelope, ReflectEnvelope, CheckpointEnvelope
Envelope = Annotated[Union[...7...], Field(discriminator="cmd")]
```
- **Validation rules** (Pydantic validators, because Claude schemas cannot express min/max — K-8):
  - Paths must be relative and inside the repository.
  - `hypothesis` and `falsifiable_check` must be non-empty.
  - `verify` entries must classify as non-destructive unless opted in.
  - `branch_id` and `parent_branch` must exist in the tree.
- **Audit trail:** every envelope is appended to `envelopes.jsonl` and attached to its Langfuse observation (R-3.3).

### 4.2 DAG (R-1.1, R-4.2)
- **Shape:** a flat `nodes: list[DagNode]` with `{id: "E1", goal, targets[], deps[], inputs: ["#E<n>"], verification_criteria[], ambiguity: "deterministic"|"ambiguous", owned_files[]}`. The list is flat because Claude schemas cannot be recursive (K-8).
- **Validators:** acyclic, ids unique, `deps` ⊆ ids, and every `#E<n>` in `inputs` must be a declared dependency.
- **Placeholder resolution:** at dispatch time, `#E<n>` is replaced by the completed node's `ArtifactRef {changed_paths, commit_sha, summary}` ("symbolic placeholders for intermediate artifact outputs").
- **Parallel safety:** nodes that are independent **and** have disjoint `owned_files` may run in parallel. Nodes that overlap are serialized by the scheduler. This reuses the existing ACS rule (RESEARCH §5).

### 4.3 Hypothesis tree (R-2.1, R-4.3, R-4.6)
- **Node fields:** `HypothesisNode {branch_id, parent_branch, dag_node_id, depth, plan_text, prior_value, visits, value_sum, status: open|active|passed|failed|pruned, worktree_path, git_branch, base_sha, best_diff_stat}`.
- **Values:**
  - `prior_value` = LATS blend `λ·LM_score + (1−λ)·self_consistency`, with λ default 0.8 (the programming setting). It **ranks** candidates before execution.
  - The reward after VERIFY is deterministic: the pass fraction of the `verify` suite (K-2). It is backpropagated as a running mean; a failed terminal counts as −1.
- **Selection:** the next hypothesis is chosen by **UCT**, with w default 1.0.

### 4.4 Episodic failure memory (R-2.2, R-3.5.3)
- **Entry:** `EpisodicFailure {error_hash, root_cause, falsified_assumption, branch_id, dag_node_id, verify_cmd, excerpt, ts}`.
- **`error_hash` is computed in code, not by the LLM.** Normalize the failing output by:
  - stripping absolute and worktree paths,
  - masking line numbers, column numbers, hex addresses, timestamps, durations and temporary names,
  - keeping exception types, messages and failing test IDs.
  Then `sha256(...)[:16]`.
- **`root_cause` / `falsified_assumption`:** written by the REFLECT LLM call, using a validated schema.
- **Sharing:** the memory is shared across sibling branches of the **same DAG node** and the window is fed into BRANCH and SYNTH prompts ("siblings never repeat the same mistake"). The memory window is default 3 (Reflexion).

### 4.5 Diagnostic bundle (R-6.0)
- **Location:** `bundle/` under the run directory, containing `bundle.json` and `README.md`.
- **Contents:**
  - the breaker that tripped, and the DAG node;
  - every hypothesis tried, with plan, value, verify results and status;
  - every falsified assumption;
  - the **best partial diff**, taken from the highest-reward branch's worktree (`git diff base_sha`);
  - the Langfuse trace URL, if one exists;
  - instructions to resume.

---

## 5. Control flow & breakers

1. **INSPECT.** Read the target paths and globs, follow imports one level deep, and run `git log -n` and `git diff` on recent changes. File contents enter prompts as **untrusted data**, framed and sanitized (K-10).
2. **DECOMPOSE.** One planner call → validated DAG. For each node, set `ambiguity` and therefore k:
   - k=1 for deterministic nodes;
   - k=3 with backtracking for ambiguous ones (R-5.3).
3. **SCHEDULER.** Pick the ready nodes (deps checkpointed, owned files disjoint) → `Send` each to the node subgraph. When every node is checkpointed → END with one clean result branch (R-5.2).
4. **BRANCH.** Make one *propose* call → k candidates (ToT), using the memory window as input. Score each with the lookahead value (LATS λ). Make one *aggregate* call to merge the strongest sub-ideas (GoT). The node keeps the top-ranked hypothesis plus the ranked remainder as frontier. Each hypothesis gets its worktree **lazily**, on first SYNTH.
5. **SYNTH.** Bounded ReAct loop (default ≤ 8 steps):
   - The model emits SEARCH/REPLACE blocks; the applier writes them in the hypothesis worktree.
   - An apply failure becomes an Observation, with Aider-style "did you mean" lines.
   - SYNTH ends once the edits apply cleanly.
6. **VERIFY.** A tiered cascade (R-5.1):
   - (a) deterministic `verify` commands in the sandbox, with network off and timeouts;
   - (b) only if `(a)` passes **and** the node has rubric criteria: Promptfoo `llm-rubric` checks ("if needed").
   - Pass → CHECKPOINT. Fail → REFLECT.
7. **REFLECT.** Compute `error_hash` → write the episodic entry → decide:
   - **Breaker R-6.1:** if this branch's previous reflection had the same `error_hash`, **prune immediately**: remove its worktree and delete its branch.
   - **Refine:** if the failure is local (the patch is near-correct and the refine count is under its cap), go back to SYNTH on the same branch.
   - **Backtrack:** otherwise, mark the branch failed, backprop −1, and run UCT over the frontier. If the frontier is empty and the depth or branch caps allow, expand again via BRANCH, with the new reflections as input.
   - **Breaker R-6.2:** if the depth cap or the branch-count cap is reached with no passing branch → ESCALATE.
8. **CHECKPOINT.**
   - Run the **independent adversarial critic**. It uses a different model and prompt from the builder, and it sees the original goal, the DAG node criteria, the edge-case rubric and the diff. It does **not** see the builder's reasoning. Its rubric is held out from BRANCH/SYNTH (K-3). It runs through Promptfoo.
   - If the critic **fails**, treat it as a VERIFY failure → REFLECT, with the critic's findings as the root-cause input.
   - If it **passes**: commit in the worktree (deterministic message: node id, hypothesis, checks), merge onto `acs/<run>/result`, prune the sibling worktrees and branches, close the Langfuse node observation with scores, and mark the DAG node complete → SCHEDULER (unlock downstream nodes).
9. **Blast radius (R-6.3).** Every command string or tool call that SYNTH, VERIFY or CHECKPOINT would execute passes `blast_radius.classify()` first.
   - The classifier is ported from the pc-guard Red-zone and brake regexes, plus MCP `destructive_hint` / `open_world_hint`.
   - `destructive` or `external` actions run **only** if the run's pre-declared opt-in policy allows that category. Otherwise the **breaker trips** → ESCALATE with a bundle.
   - Nothing pauses mid-run for a Y/N.
   - CHECKPOINT never pushes. Local commits on `acs/*` branches are reversible and in scope.
10. **ESCALATE.** Write the diagnostic bundle, keep the best worktree, end the run with status `ESCALATED`. This is the **only** stop besides success (R-6.0).

**Safety guards below the breakers** (defense in depth; they do not replace R-6):
- LangGraph `recursion_limit` is set explicitly.
- A per-run token and wall-clock budget. Hitting it is reported as R-6.2 exhaustion.

---

## 6. Phased work plan

The three phases follow the brief's roadmap (R-7.1–R-7.3). **Phase 0** is preparation only and builds no features. Each work package (WP) lists its acceptance criteria (AC) and the requirements it covers.

### Phase 0 — Scaffold & decisions sign-off (prep)
| WP | Deliverable | AC |
|---|---|---|
| 0.1 | Review of this plan; answers to §9 open questions | Q-1…Q-9 resolved or defaults accepted |
| 0.2 | `pyproject.toml` (Python ≥3.11, pinned majors), `acs/` skeleton, CI (ruff + pytest), `.acs/` in `.gitignore` | `pytest` runs green on an empty suite in CI |
| 0.3 | Fixture repos under `tests/fixtures/repos/`, each a git repo with seeded bugs. Scenarios: one-hypothesis fix; first-idea-wrong (needs backtrack); circular-fix trap (same error twice); unsolvable; destructive verify command | Fixtures build with a single script |

### Phase 1 — Typed CoT envelope & state graph (R-7.1)
| WP | Deliverable | AC | Covers |
|---|---|---|---|
| 1.1 | `schemas/envelope.py`: Base + 7 envelopes, discriminated union, validators | Round-trip JSON tests; the brief's sample envelope (R-3.4) validates **unchanged**; empty hypothesis or check rejected; absolute or `..` paths rejected | R-3.1–3.5.1, R-4.1–4.7 |
| 1.2 | `schemas/dag.py`, `cognition/rewoo.py` | Acyclic validator; `#E<n>` resolution (incl. ≥ `#E10`); topological ready-set | R-1.1, R-4.2 |
| 1.3 | `schemas/tree.py`, `cognition/lats.py`, `tot.py`, `got.py` | UCT selection, backprop and frontier unit tests; k from `ambiguity` | R-1.2, R-2.1, R-4.3, R-5.3 |
| 1.4 | `schemas/episodic.py`, `cognition/error_hash.py`, `cognition/reflexion.py` | Same failure in two worktrees, with different paths and line numbers → same hash; different failure → different hash | R-2.2, R-3.5.3 |
| 1.5 | `graph/state.py`, `graph/build.py`, `graph/breakers.py`, with commands stubbed by fakes | Pydantic AI `FunctionModel` drives full scenarios **with no LLM and no sandbox**: pass path, refine path, backtrack path, hash-prune, exhaustion → bundle; SqliteSaver resume after a forced crash | R-1.x loop, R-4.0, R-6.1, R-6.2 |
| 1.6 | Pydantic AI agents per command (prompts + `output_type`), using native output and no forced tool choice | `TestModel` contract tests; validation-retry test (invalid → retried → valid) | R-3.2 |

**Phase 1 exit:** the full cyclic loop runs deterministically on scripted models. Every R-4 transition is covered by a test.

### Phase 2 — Grounded execution & backtracking loop (R-7.2)
| WP | Deliverable | AC | Covers |
|---|---|---|---|
| 2.1 | `runtime/worktree.py`: create from base SHA, process-wide git lock, prune (remove + `branch -D`), promote/merge, startup reconcile | After a run, `git branch --list 'acs/*'` and `git worktree list` show **only** the result branch; the main branch is untouched | R-3.5.2, R-5.2 |
| 2.2 | `runtime/patch.py`: SEARCH/REPLACE parse + apply (exact → whitespace-tolerant → elision), with ambiguity rejection and similar-lines hints | Golden tests modelled on Aider's cases; never edits outside the worktree | R-1.3, R-4.4 |
| 2.3 | `runtime/sandbox/` protocol + SWE-ReX Docker adapter (worktree bind-mount, `--network none`, timeouts, process-group kill) + E2B adapter + local test double | Adapter contract suite runs against SWE-ReX locally; E2B contract suite runs when E2B access is configured (skipped otherwise) | R-1.3, R-4.5 |
| 2.4 | `runtime/blast_radius.py`, ported from pc-guard regexes, plus an opt-in policy file read **before** the run | Classifier table tests (rm -rf outside cache, git push, curl \| sh, deploy CLIs, publish); with no opt-in → breaker + bundle; with opt-in → allowed and logged | R-6.3 |
| 2.5 | Real `SYNTH` (ReAct loop) and `VERIFY` (deterministic tier); `REFLECT` wired to the real error output | Fixture scenarios pass end to end with **scripted** LLM outputs against the real git and sandbox | R-1.3, R-1.4, R-4.4–4.6, R-5.4 |
| 2.6 | Live-model smoke run (Claude), opt-in and manual | Fixes the "first-idea-wrong" fixture through backtracking; recorded in `docs/` | R-0.4 |

**Phase 2 exit:** failed branches automatically produce Reflexion entries and LATS backtracking against real files, git and the sandbox.

### Phase 3 — Adversarial critique, tracing & MCP tools (R-7.3)
| WP | Deliverable | AC | Covers |
|---|---|---|---|
| 3.1 | `runtime/rubric/promptfoo.py`: generate YAML (explicit Claude grader), run `npx promptfoo@0.126.0 eval … -o results.json --no-share --no-write`, map exit codes 0/100/1 | A rubric pass and a rubric fail fixture each map correctly; tests skip cleanly when Node ≥ 22 is absent | R-1.5, R-4.5 |
| 3.2 | `commands/checkpoint.py` with the independent critic (different model and prompt; held-out rubric; no builder reasoning in its context) | A critic-fail fixture (passes narrow unit tests but violates the goal) is caught → REFLECT → fixed | R-1.5, R-4.7, R-5.1 |
| 3.3 | `observability/tracer.py`: Langfuse v5 adapter (trace / agent / span / tool / evaluator + scores), JSONL mirror, secret masking | The span tree mirrors the hypothesis tree; export disabled → no-op with no errors; every envelope is visible on its observation | R-2.5, R-3.3, R-4.7, R-5.2 |
| 3.4 | `mcp_server.py`: `MCPServer` with 7 tools, structured output = envelope models, `ToolAnnotations` (INSPECT read-only; SYNTH and VERIFY non-destructive, closed-world; CHECKPOINT non-destructive local) | An MCP `Client` contract test calls each tool over stdio; the graph routes commands **through** the MCP tool layer | R-4.0 |
| 3.5 | `cli.py` (`run`, `resume`, `inspect-run`), user docs, updates to the hub README / GUIDE / landing page (after Q-5) | Running `acs run` on the fixture leaves one clean result branch + trace + empty bundle; on the unsolvable fixture it leaves a bundle | R-0.x, R-6.0 |

**Phase 3 exit:** end-to-end autonomous runs with no mandatory gate. The run stops only at success or a breaker, and every run produces an auditable tree.

---

## 7. Test & verification strategy

| Layer | Tooling | What it proves |
|---|---|---|
| Unit | pytest | Schemas, DAG, UCT, error hash, patch applier, blast-radius table |
| Scripted-LLM scenarios | Pydantic AI `FunctionModel` / `TestModel`, `ALLOW_MODEL_REQUESTS=False` | Every R-4 transition and every R-6 breaker, deterministically |
| Integration | real git + SWE-ReX Docker, fixtures | Worktree isolation, prune leaves no residue, sandbox network off |
| Contract | MCP `Client` over stdio; Promptfoo CLI; Langfuse (only when export is enabled) | Adapters match the external APIs in RESEARCH.md |
| Live smoke (manual / nightly) | Claude models | The real search escapes a wrong first idea |

**Requirement traceability:** `tests/` carries pytest markers `@pytest.mark.req("R-6.1")`. A CI script fails if any R-ID in REQUIREMENTS.md §R-1–R-7 has no test.

---

## 8. Security baseline (carried over, applied to gate-free operation)

- **Sandbox:** network off by default; worktree-only filesystem view; timeouts; process-group kill.
- **Blast radius is enforced in code**, fail-closed. LLM output cannot widen the opt-in policy; the policy is loaded from a file before the run. This matches the existing rule that self-widening `pc-policy` is hard-blocked.
- **Untrusted text:** workspace files, tool output and web content are data, never instructions. They are framed and sanitized before entering prompts (K-10).
- **Secrets:** env scrubbing for sandbox commands; Langfuse masking hook; never send `.env*` or vault paths (pc-guard Red-zone list) to the LLM or to traces.
- **Pushes:** no `git push`, deploy or publish without opt-in (R-6.3). The default outcome is a local `acs/<run>/result` branch for the human to audit (R-5.2).

---

## 9. Open questions & proposed defaults (requirements unchanged)

| Q | Question | Proposed default (stays inside the brief) | Needs decision by |
|---|---|---|---|
| Q-1 | "ACS v0.4 CoT protocol" vs the "v0.1 implementation roadmap" | Treat **v0.4** as the *protocol/spec* version and **v0.1.0** as the first *package* release that implements it. Both labels are kept. | Phase 0 |
| Q-2 | Stage names differ (Act & Verify / Act & Ground; Critique & Save / Adversarial Critique) | Treat each pair as two names for one stage; the docs show both: "3. Act & Verify (Ground)" and "5. Critique & Save (Adversarial Critique)" | Phase 0 |
| Q-3 | 5 stages vs 7 commands | Mapping table in §1 | — (resolved) |
| Q-4 | Either/or library choices | D-1…D-4 in §2 | Phase 0 sign-off |
| Q-5 | "Artifact" vs "Agentic" Command System; where the code lives | The new iteration is named **Artifact Command System** as the brief says. It is developed on this branch, then becomes a new edition branch (e.g. `artifact`) next to `claude` / `gemini`, with the hub updated in WP 3.5. **Owner to confirm.** | Phase 0 |
| Q-6 | Existing editions are stdlib-only / Python 3.10; the brief requires third-party libraries | The new iteration is a separate package with **Python ≥ 3.11**, Node ≥ 22 for Promptfoo, and Docker for SWE-ReX. Existing editions stay untouched. | Phase 0 |
| Q-7 | Only one example envelope | The 8 brief fields go on **every** envelope (R-3.5.1 says every step); command-specific data goes in a typed `args` payload | Phase 1 (WP 1.1) |
| Q-8 | Breaker numbers not given | Configurable defaults: k=1 (deterministic) / k=3 (ambiguous) *(from the brief)*; `max_depth=3`, `max_branches_per_node=9`, `max_refines_per_branch=3`, `react_max_steps=8`, `memory_window=3`, UCT `w=1.0`, value `λ=0.8`, hash-stop after **2** consecutive identical hashes *(from the brief)* | Phase 1 (WP 1.5) |
| Q-9 | "Require opt-in" for destructive or external actions: when? | Opt-in is declared **before** the run (CLI flag or policy file) so the run stays gate-free. An action without opt-in trips the breaker and escalates (it does not prompt). | Phase 2 (WP 2.4) |
| Q-10 | Is Langfuse mandatory at runtime? | Mandatory for production runs, which warn loudly when export is not configured. The SDK no-op plus the JSONL mirror are allowed in tests and offline. | Phase 3 (WP 3.3) |

---

## 10. Requirement → plan traceability (summary)

| Requirement group | Where satisfied |
|---|---|
| R-0 identity / gate-free | §1, §5.10, WP 3.5 |
| R-1.1 Decompose | §4.2, WP 1.2 |
| R-1.2 Branch & Score | §4.3, §5.4, WP 1.3 |
| R-1.3 Act & Ground | §5.5–5.6, WP 2.2, 2.3, 2.5 |
| R-1.4 Reflect & Backtrack | §4.4, §5.7, WP 1.4, 2.5 |
| R-1.5 Adversarial Critique | §5.8, WP 3.1, 3.2 |
| R-2 Reasoning state | §1 state layout, §4.3–4.4, WP 3.3 |
| R-3 Envelope & properties | §4.1, WP 1.1, 2.1 |
| R-4 Seven commands | §1 mapping, §5, WP 1.5, 3.4 |
| R-5 Gate replacement | §5.6, §5.8, D-4, WP 2.1, 3.3 |
| R-6 Circuit breakers | §4.5, §5.7, §5.9, WP 1.5, 2.4 |
| R-7 Roadmap | §6 Phases 1–3 |
| R-8 Building blocks | §2, RESEARCH.md §1 |
