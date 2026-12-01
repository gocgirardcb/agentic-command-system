# ACS v0.4 — Implementation Status

> The plan and its recommendations (PLAN §2 decisions, §9 defaults Q-1…Q-10) were approved, then implemented on this
> branch. The requirements in [REQUIREMENTS.md](REQUIREMENTS.md) are unchanged.

## Work packages

| WP | Status | Where |
|---|---|---|
| 0.2 Scaffold, CI | ✅ | `pyproject.toml`, `.github/workflows/acs-ci.yml` |
| 0.3 Fixture repos | ✅ | `tests/helpers.py` (built per test with `make_repo`) |
| 1.1 Envelopes | ✅ | `acs/schemas/envelope.py`; the brief's sample validates unchanged (`test_brief_sample_envelope_validates_unchanged`) |
| 1.2 DAG / ReWOO | ✅ | `acs/schemas/dag.py`, placeholders `#E<n>` with any number of digits |
| 1.3 Tree / ToT / GoT / LATS | ✅ | `acs/schemas/state.py`, `acs/cognition/search.py` |
| 1.4 Episodic memory / error hash | ✅ | `acs/cognition/error_hash.py`, `acs/store.py` |
| 1.5 LangGraph + breakers | ✅ | `acs/graph/build.py` (outer graph + cyclic per-node subgraph, SQLite checkpointer) |
| 1.6 Pydantic AI agents | ✅ | `acs/reasoning/` |
| 2.1 Worktrees | ✅ | `acs/runtime/worktree.py` |
| 2.2 SEARCH/REPLACE patcher | ✅ | `acs/runtime/patch.py` |
| 2.3 Sandboxes | ✅ SWE-ReX and local test double verified; E2B written, **untested here (no E2B access)** | `acs/runtime/sandbox/` |
| 2.4 Blast radius | ✅ | `acs/runtime/blast_radius.py` |
| 2.5 Real SYNTH / VERIFY / REFLECT | ✅ | `acs/commands/tools.py` |
| 2.6 Live Claude smoke run | ⏳ **not run**: no Claude model access in the build environment | — |
| 3.1 Promptfoo runner | ✅ verified against the real CLI 0.126.0 (code assertions) | `acs/runtime/rubric/promptfoo.py` |
| 3.2 Independent critic | ✅ | `tools.checkpoint`, `ADVERSARIAL_RUBRIC` |
| 3.3 Langfuse tracer | ✅ mapping verified against a recording client; no live server | `acs/observability/tracer.py` |
| 3.4 MCP server | ✅ in-memory and stdio transports | `acs/mcp_server.py` |
| 3.5 CLI and docs | ✅ | `acs/cli.py`, `README.md` (this branch); hub pointer on `main` |

## Decoupling from UCCS (follow-up, approved)

- **Own branch.** ACS lives on the orphan `artifact` edition branch, next to `claude` and `gemini`, with its own
  README, SECURITY and LICENSE and no UCCS material. Hub `main` keeps only a pointer.
- **Own engine surface.** The `acs` engine replaces what `tools/uccs.py install` does for the UCCS editions:
  - `acs install` / `uninstall` (`acs/installer.py`): MCP registration, `/acs-*` commands, a managed `CLAUDE.md`
    block, deny rules that protect the opt-in policy, policy and config files, and the sandbox image build.
  - The control MCP server (`acs/control.py`): start, status, list, resume and doctor tools.
  - `acs doctor` (`acs/doctor.py`).
  - Project config in `.acs/config.json`.
- ACS imports nothing from `tools/uccs.py` or `pc-guard.py`. The blast-radius patterns were adapted from pc-guard
  once and are maintained independently in `acs/runtime/blast_radius.py`.

## Deviations from the plan (implementation detail; requirements unchanged)

1. **SWE-ReX container start.** ACS starts the container itself on an `--internal` Docker network and drives it
   with SWE-ReX's `RemoteRuntime` on the container IP. Stock `DockerDeployment` publishes a port, which needs a
   bridge network with egress, and pip-installs SWE-ReX at start-up. The image is built offline from wheels by
   `acs sandbox build-image`. Result: no egress, a ~0.6 s start, and no network needed when the sandbox starts.
2. **Promotion is a squash merge.** Each DAG node lands as one commit on `acs/<run>/result`, so the WIP
   snapshots of failed parent hypotheses never reach history (R-3.5.2).
3. **MCP routing uses the SDK's in-memory transport** inside a run. The same server is exposed over stdio with
   `acs mcp serve`.
4. **The Promptfoo critic grades an existing artifact** through the `echo` provider, with one `llm-rubric` per
   criterion and an explicit Claude grader. `js:` criteria map to deterministic `javascript` assertions.
5. **LATS backprop:** a failed attempt contributes `best_reward − 1` (in [−1, 0)); a passed checkpoint
   contributes `+1`. An already-expanded failed node is not expanded again, which guarantees the search ends.
6. **`ACS_RUBRIC_RUNNER=reasoner`** runs the critic through Pydantic AI. It is for environments without Node; it
   does not replace Promptfoo, which stays the default.

## Verification evidence (build environment, 2026-12-01)

```
ruff check acs tests        -> All checks passed
python -m pytest -q         -> 86 passed, 1 skipped (E2B: disabled)
```

The suite includes:
- real git worktrees;
- a full autonomous run through the **real SWE-ReX Docker sandbox**, with egress confirmed blocked;
- the **real Promptfoo 0.126.0 CLI**;
- MCP over **stdio**;
- the Langfuse observation hierarchy (recording client);
- crash → `acs resume` from the LangGraph checkpoint.

All LLM turns in tests are scripted Pydantic AI `FunctionModel`s (`ALLOW_MODEL_REQUESTS=False`).

## Open items

- **WP 2.6:** a live run needs access to the Claude models; Promptfoo's `llm-rubric` grading does too.
- **E2B adapter:** the contract test (`tests/integration/test_e2b.py`) runs with `ACS_E2B_TESTS=1` and configured E2B access.
- **Langfuse:** the tracer mapping is tested against a recording client; no live server was used.
- **Hub pointer:** the hub changes (a pointer to `artifact`) are on the development branch and reach `main` when it
  is merged.
