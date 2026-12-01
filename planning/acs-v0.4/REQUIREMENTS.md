# ACS v0.4 — Requirements Baseline (frozen)

> **Status:** Frozen input for the new iteration. This file restates the brief **without changing it**.
> Every item gets a stable ID (`R-…`) so [PLAN.md](PLAN.md) and [RESEARCH.md](RESEARCH.md) can trace back to it.
> Where the brief itself is ambiguous or inconsistent, the item is **not reinterpreted here**. It is listed under
> [Open questions](#open-questions-as-written-in-the-brief) and handled in PLAN.md §9.

---

## R-0 Identity

| ID | Requirement (verbatim intent) |
|---|---|
| R-0.1 | Name: **ACS: Artifact Command System**. |
| R-0.2 | A **gate-free, autonomous** Chain-of-Thought framework built around a **five-stage** cognitive reasoning protocol. |
| R-0.3 | It combines dependency decomposition, multi-branch hypothesis search, grounded execution, episodic self-reflection, and adversarial critique **directly over plain workspace files**. |
| R-0.4 | Five structured CoT protocol stages with **automatic backtracking** and **zero mandatory human gates**. |
| R-0.5 | Replaces linear prompting with a **branching, self-correcting** CoT reasoning loop. |
| R-0.6 | Protocol label: **"ACS v0.4 CoT protocol"**. It combines ReWOO decomposition, ToT/LATS hypothesis branching, ReAct grounded verification, and Reflexion backtracking over standard Git artifacts. |

## R-1 Five-stage protocol (the loop)

```
1. Decompose (ReWOO DAG)
   → 2. Branch & Score (ToT / GoT / LATS)
   → 3. Act & Verify (ReAct + Sandbox)
        ├─ PASS → 5. Critique & Save (Critic + Git Commit)
        └─ FAIL → 4. Reflect & Backtrack (Reflexion Memory + Prune/Pivot)
                    └─ Pivot branch → back to 2 / 3
   Circuit Breaker (exception-only escalation): repeated failure hash · branches exhausted
```

| ID | Stage | Cognitive mechanism | Building block named in brief | Problem it solves |
|---|---|---|---|---|
| R-1.1 | **1. Decompose** | Break the goal into an **upfront dependency DAG** with **symbolic placeholders** for intermediate artifact outputs | `billxbf/ReWOO` + `pydantic/pydantic-ai` typed DAG schemas | Prevents myopic step-by-step wandering; exposes parallelizable sub-tasks |
| R-1.2 | **2. Branch & Score** | Generate **k candidate approaches** for non-trivial nodes, **score** each against constraints, **merge** complementary ideas into a single plan | `princeton-nlp/tree-of-thought-llm` + `spcl/graph-of-thoughts` | Eliminates single-trajectory lock-in |
| R-1.3 | **3. Act & Ground** | Interleave thought steps with **real file reads, minimal diff patches, and sandboxed execution** so every claim is tested against live observations | `ysymyth/ReAct` + `SWE-agent/SWE-ReX` + `Aider-AI/aider` diffs | Replaces unverified reasoning with compiler, test, and runtime evidence |
| R-1.4 | **4. Reflect & Backtrack** | Convert failed traces into **structured causal post-mortems in episodic memory**; **refine** the branch or **backtrack** up the tree to expand the **next-best** hypothesis | `noahshinn/reflexion` + `andyz245/LanguageAgentTreeSearch` | Stops blind retries; escapes dead-end designs autonomously |
| R-1.5 | **5. Adversarial Critique** | Run an **independent critic pass** against the original goal, edge cases, and rubrics **before** promoting the verified diff to a **Git checkpoint** | `promptfoo/promptfoo` + `langchain-ai/langgraph` | Catches spec drift and overfitting to narrow unit tests before commit |

## R-2 Reasoning state (persisted)

| ID | State element |
|---|---|
| R-2.1 | Hypothesis Tree |
| R-2.2 | Episodic Failures |
| R-2.3 | Plain File Paths |
| R-2.4 | Git Checkpoints |
| R-2.5 | Langfuse Traces |

## R-3 Structured reasoning envelope over plain workspace files

| ID | Requirement |
|---|---|
| R-3.1 | Operates directly on **ordinary relative file paths and Git branches**, with **no custom coordinate syntax**. |
| R-3.2 | **Every reasoning turn** emits a **strict JSON envelope** validated by **Instructor or Pydantic AI**. |
| R-3.3 | The hypothesis, falsifiable prediction, and command stay **machine-parseable** and **auditable in Langfuse**. |
| R-3.4 | Reference envelope (field set as given): |

```json
{
  "branch_id": "hyp-2",
  "parent_branch": "root",
  "cmd": "SYNTH",
  "target": "src/tax_calculator.py",
  "hypothesis": "Separate regional VAT rules into a lookup table to eliminate nested overrides",
  "falsifiable_check": "pytest tests/test_tax.py passes all EU and NA edge cases",
  "prior_reflections": ["hyp-1 failed on compound Quebec QST rounding"],
  "verify": ["pytest tests/test_tax.py", "ruff check src/tax_calculator.py"]
}
```

### R-3.5 Design properties

| ID | Property | Statement | Contract tag |
|---|---|---|---|
| R-3.5.1 | **Falsifiable thoughts** | Every reasoning step must declare a **testable hypothesis** and an **explicit falsification condition before touching a file**, which turns CoT from narration into scientific iteration. | `Contract: Hypothesis → Check` |
| R-3.5.2 | **Native Git branching** | Competing branches map to **lightweight Git worktrees or stashes**. Winning hypotheses commit cleanly; **pruned branches vanish without polluting repo history**. | `Zero coordinate maintenance` |
| R-3.5.3 | **Episodic failure memory** | Every failed branch appends a structured **`{error_hash, root_cause, falsified_assumption}`** entry so **sibling branches never repeat the same mistake**. | `Cross-branch learning` |

## R-4 The seven core commands

| ID | Command | Inputs | Autonomous behavior | Next transition |
|---|---|---|---|---|
| R-4.0 | (all) | | Executed through **seven typed commands routed over MCP tools**, orchestrated as a **cyclic graph in LangGraph or PocketFlow**. | |
| R-4.1 | `INSPECT` | File paths, globs, or search query | Reads target artifacts, imports, and **recent Git diffs** into working context | Feeds grounded repo state into `DECOMPOSE` |
| R-4.2 | `DECOMPOSE` | Goal + inspected context | Builds a ReWOO-style dependency DAG of sub-goals with **explicit verification criteria** | Dispatches independent nodes to `BRANCH` |
| R-4.3 | `BRANCH` | Sub-goal + prior reflections | Proposes **k** candidate hypotheses, scores them via **lookahead value function**, and **merges** strong sub-ideas | Selects top-ranked branch for `SYNTH` |
| R-4.4 | `SYNTH` | Selected branch + target file | Applies a **minimal targeted diff** in an **isolated working tree or sandbox** | Passes modified artifact directly to `VERIFY` |
| R-4.5 | `VERIFY` | Draft artifact + check suite | Runs **deterministic checks in SWE-ReX/E2B**, then **Promptfoo rubrics if needed** | On pass → `CHECKPOINT`; on fail → `REFLECT` |
| R-4.6 | `REFLECT` | Failed trace + branch history | Extracts causal root cause into episodic memory; decides **refine active branch** vs **backtrack to next hypothesis** | Loops back to `BRANCH` or `SYNTH`; **trips breaker if exhausted** |
| R-4.7 | `CHECKPOINT` | Verified diff + critic pass | Runs an **independent adversarial critique** against the original goal, **commits to Git**, and **logs the full reasoning tree to Langfuse** | Marks DAG node complete and **unlocks downstream nodes** |

## R-5 Gate replacement (replaces SCNS-UCCS manual gates)

| ID | Manual-gate pattern | ACS CoT replacement | Why it works without a human |
|---|---|---|---|
| R-5.1 | Confirm Gate (Y/N/Modify) | **Tiered VERIFY cascade** (sandbox tests → Promptfoo rubric) + **adversarial critic** | Objective assertions and an independent critic catch defects without halting every turn |
| R-5.2 | Mandatory Preview step | **Isolated Git branch/worktree** + **full hypothesis tree logged in Langfuse** | Unverified branches never touch main; you audit **one clean verified diff at the end** |
| R-5.3 | Proficiency Level | **Adaptive branching depth** (**k=1** for deterministic tasks, **k=3 + backtracking** for ambiguous architecture) | Reasoning rigor scales with task ambiguity, not user micromanagement |
| R-5.4 | Manual Iteration prompt | **Reflexion episodic memory + LATS tree backtracking** | Failed attempts systematically prune bad assumptions and explore alternatives |

## R-6 Circuit breakers (exception-only escalation)

| ID | Requirement |
|---|---|
| R-6.0 | ACS runs **autonomously from start to finish** and pauses **only** when the reasoning search itself hits a structural wall, returning a **clean diagnostic bundle** of **tried hypotheses** and the **best partial diff**. |
| R-6.1 | **Cycle & error-hash stop.** If **two consecutive reflections on a branch** produce the **same normalized error hash**, ACS **immediately prunes that branch** instead of repeating a circular fix. *Trigger: identical error hash on retry.* |
| R-6.2 | **Search-tree exhaustion.** Each DAG node enforces a **maximum tree depth and branch count**. If **all** candidate hypotheses fail verification after backtracking, ACS escalates with **every falsified assumption**. *Trigger: depth or branch limit reached.* |
| R-6.3 | **Blast-radius boundary.** Inspection, branching, diff patching, and sandboxed testing run fully autonomously. **Only irreversible external side effects** (deploys, deletions, external sends) **require opt-in**. *Trigger: command tagged destructive or external.* |

## R-7 Implementation roadmap (as suggested in the brief)

| ID | Phase | Scope |
|---|---|---|
| R-7.1 | **Phase 1 — Typed CoT Envelope & State Graph** | Define the **seven command envelopes**, **hypothesis tree state**, and **episodic failure schema** in Pydantic AI (or Instructor), wired into LangGraph or PocketFlow. |
| R-7.2 | **Phase 2 — Grounded Execution & Backtracking Loop** | Connect **SWE-ReX (or E2B)** sandboxes and **Aider-style Git worktree diffs** so failed branches automatically trigger **Reflexion post-mortems** and **LATS backtracking**. |
| R-7.3 | **Phase 3 — Adversarial Critique, Tracing & MCP Tools** | Add **Promptfoo** rubric checks for the final critic pass, log full reasoning trees to **Langfuse**, and standardize tool adapters via **modelcontextprotocol/python-sdk**. |

## R-8 Referenced repositories (building blocks)

| ID | Repository | Role in brief |
|---|---|---|
| R-8.1 | `themptyone/SCNS-UCCS-Framework` | Iterative workflow baseline |
| R-8.2 | `billxbf/ReWOO` | Dependency DAG planning without per-step observation |
| R-8.3 | `princeton-nlp/tree-of-thought-llm` | Multi-branch hypothesis search (ToT) |
| R-8.4 | `spcl/graph-of-thoughts` | Graph-based thought merging and refinement (GoT) |
| R-8.5 | `andyz245/LanguageAgentTreeSearch` | Value-guided tree search and backtracking (LATS) |
| R-8.6 | `ysymyth/ReAct` | Grounded Thought → Action → Observation loop |
| R-8.7 | `noahshinn/reflexion` | Verbal self-reflection & episodic failure memory |
| R-8.8 | `pydantic/pydantic-ai` | Typed Python agents, tools, and graph flows |
| R-8.9 | `567-labs/instructor` | Schema-validated structured LLM outputs |
| R-8.10 | `langchain-ai/langgraph` | Cyclic stateful graph orchestration |
| R-8.11 | `The-Pocket/PocketFlow` | 100-line minimalist graph runtime |
| R-8.12 | `Aider-AI/aider` | Git-native minimal diff patching & auto-commits |
| R-8.13 | `SWE-agent/SWE-ReX` | Parallel sandboxed execution layer |
| R-8.14 | `e2b-dev/e2b` | Open-source secure agent sandboxes |
| R-8.15 | `promptfoo/promptfoo` | Automated CLI/CI assertions & LLM rubrics |
| R-8.16 | `modelcontextprotocol/python-sdk` | Official Python MCP tool SDK |
| R-8.17 | `langfuse/langfuse` | Open-source reasoning-tree tracing |

---

## Open questions (as written in the brief)

These are **observations, not changes**. Each one gets a proposed default in PLAN.md §9 that stays inside the brief's wording.

| ID | Observation |
|---|---|
| Q-1 | **Version labels:** the protocol is "ACS v0.4", while the roadmap is titled "Suggested **v0.1** implementation roadmap". |
| Q-2 | **Stage names:** stage 3 appears as both "Act & Verify" (diagram) and "Act & Ground" (table); stage 5 as both "Critique & Save" (diagram) and "Adversarial Critique" (table). |
| Q-3 | **Stage vs command mapping:** 5 stages and 7 commands. `INSPECT` has no stage of its own, and `CHECKPOINT` covers stage 5. |
| Q-4 | **"Either/or" choices:** Instructor *or* Pydantic AI; LangGraph *or* PocketFlow; SWE-ReX *or* E2B; worktrees *or* stashes. |
| Q-5 | **Name change:** the existing hub calls ACS the "Agentic Command System" (human-gated, UCCS engine). The brief names the new iteration the "**Artifact** Command System" (gate-free). |
| Q-6 | **Dependency policy:** existing editions are "Python 3.10+ stdlib only, zero dependencies". The brief names third-party building blocks (Pydantic AI, LangGraph, Langfuse, Promptfoo, etc.). |
| Q-7 | **Envelope scope:** the sample envelope is for `SYNTH`. The brief requires "seven command envelopes" but gives only one example field set. |
| Q-8 | **Breaker limits:** "maximum tree depth and branch count" are required, but no numeric defaults are given beyond k=1 / k=3. |
