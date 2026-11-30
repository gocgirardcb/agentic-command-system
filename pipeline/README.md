# UCCS Multi-File Pipeline Track (Release v0.7.0)

Core v2.8.0 · Pipeline v2.8.0 · Release v0.7.0

This directory holds the **UCCS Multi-File Pipeline Track** (promoted from `v0.1.8/`): a phase-gated, worktree-isolated multi-agent orchestration system with a **Fable 5.2 (`fable` · `medium`) main orchestrator** delegating strictly across **`opus / sonnet / haiku` specialist subagents** in **N-way parallel worktree slice waves (max 4 concurrent worktrees per wave)**, deterministic filesystem/Git tamper verification (`tools/uccs.py lane-check`), **3-Zone Controlled PC Access** (`tools/hooks/pc-guard.py` + `tools/uccs.py pc-policy`), and fail-closed Claude Code hooks (`tools/hooks/`).

> **Which track?** Choose **one** track per project (`--track lean` or `--track pipeline`); do not install multiple tracks together unless `--force` is passed. Vocabulary is unified across all tracks: `/mode guided|standard|fast` (`accelerator` and `/upl 1-10` aliases), `/tier simple|medium|complex`, and the 4-level severity scale (`Critical / High / Medium (Med) / Low`).

---

## Architecture & Pack Catalog

```text
pipeline/
├── UCCS-CORE.md                        # Session registry, UIP gates, Core §1.1 security & §1.2 3-Zone PC baseline
├── uccs-pipeline.md                    # Size × Risk tiering, phase cards, Fable orchestrator + 3-tier subagent spec, worktree & lane-check
└── packs/
    ├── build.md                        # Generic 7-agent build & release pack (any web/API/CLI/desktop/lib)
    ├── review-refactor.md              # Read-only review, analysis, and baseline-pinned refactor pack
    └── tailscale-desktop/              # Domain packs for private Tailscale WS + Claude Code CLI apps
        ├── uccs-plan-design.md         # Stage A: 7-track discovery & blueprinting (`uccs-plan-designer`)
        └── uccs-agent.md               # Stage B: 12-agent hardened Tauri/Electron + Tailscale + `claude -p` build
```

| Pack (`--pack`) | Agents (`fable` orchestrator → `opus / sonnet / haiku` subagents) | Use it for |
|---|---|---|
| `build` *(default)* | 7 (`uccs-orchestrator` on `fable` · `medium`; `backend-engineer`, `frontend-engineer`, `security-auditor` on `opus` · `high`; `architect`, `qa-engineer` on `sonnet` · `high`; `release-engineer` on `sonnet` · `medium`, with `opus` `Complex`/`SEC` escalation) | Any software project needing parallel Git worktrees, independent QA & security sign-off, and gated releases |
| `review-refactor` | 1 (`uccs-review-analyst` on `sonnet` · `high`; `opus` escalation on `Complex`/`SEC`/concurrency diffs) | Code reviews, architecture/impact analysis, and behavior-preserving refactors |
| `tailscale-plan` | 1 (`uccs-plan-designer` on `sonnet` · `high`; `opus` escalation on `Complex`/`SEC` architectures) | Upstream discovery interview & 4-doc blueprinting for private Tailscale + `claude -p` desktop apps |
| `tailscale-desktop` | 12 (`uccs-orchestrator` on `fable` · `medium`; 6 `opus` · `high` 4 engineers + `threat-modeler` + `security-auditor`; 4 `sonnet` · `high` 3 architects/designers + `qa-engineer`; 1 `sonnet` · `medium` `release-engineer`, with `opus` `Complex`/`SEC` escalation) | Full `Complex + Secure` build & signed release of private Tailscale WebSocket + Tauri/Electron + `claude -p` apps |

---

## One-Command Installation (Claude Code)

From the `UCCS-Framework` repository root:

```bash
# Generic multi-agent build pack (with PC guard, lane path guard, and handoff hooks)
python3 tools/uccs.py install --track pipeline --pack build --with-hooks --with-settings /path/to/your-project

# Read-only review & refactor pack
python3 tools/uccs.py install --track pipeline --pack review-refactor --with-hooks /path/to/your-project

# Tailscale desktop domain packs (Stage A planning, or Stage B 12-agent build)
python3 tools/uccs.py install --track pipeline --pack tailscale-plan --with-hooks /path/to/your-project
python3 tools/uccs.py install --track pipeline --pack tailscale-desktop --with-hooks /path/to/your-project
```

After installing into a Git repository:
1. **Commit `docs/uccs/`** before dispatching `isolation: worktree` lanes so fresh worktrees contain the framework files.
2. Launch Claude Code (`v2.1.321+` required for Fable 5.2; `v2.1.284+` for 5.5 aliases) with the pack's entrypoint agent:
   - `claude --agent uccs-orchestrator` (`build` and `tailscale-desktop`)
   - `claude --agent uccs-review-analyst` (`review-refactor`)
   - `claude --agent uccs-plan-designer` (`tailscale-plan`)

---

## Deterministic Tooling (`tools/`)

- **`tools/hooks/pc-guard.{py,ps1}` + `tools/uccs.py pc-policy`**: fail-closed (`exit 2`, `matcher: ".*"`) `PreToolUse` guard enforcing Core §1.2 **3-Zone Controlled PC Access** across `Read`, `Write`, `Edit`, `Glob`, `Grep`, `Bash`, `PowerShell`, `mcp__*` desktop tools, and unknown tools (hard-blocking credential/browser/keychain vaults, `.env*` secrets, hook/`CLAUDECODE` tampering, `curl/irm | sh/iex`, `-EncodedCommand`, env dumps, file upload exfiltration, and disk wipe commands while scoping outside-workspace folders, `agent_type` fences, and GUI tools via `.claude/hooks/pc-policy.json`).
- **`tools/uccs.py lane-check`** (`snapshot`, `verify`, `verify-merge`): deterministic Python implementation of [uccs-pipeline.md §6](uccs-pipeline.md#6-checkpoints--deterministic-lane-change-check) (requires Python 3.10+ and Git 2.32+).
- **`tools/hooks/lane-path-guard.{py,ps1}`**: fail-closed (`exit 2`) `PreToolUse` `Write|Edit` path guard for `qa`, `release` (reading `.claude/hooks/lane-paths.json`), and `plan-design` lanes.
- **`tools/hooks/check-handoff.{py,ps1}`**: fail-closed (`exit 2`) `Stop`/`SubagentStop` handoff-packet validator supporting `core`, `build`, `tailscale`, and `plan-design` profiles and rejecting unfilled `<placeholder>` templates.

---

## Changes in Release v0.7.0 (from v0.6.2)

| Component | Version | Summary of changes |
|---|---|---|
| [Core](UCCS-CORE.md) | 2.8.0 | Aligned with Pipeline v2.8.0 wave delegation and N-way worktree slicing (`Release v0.7.0`). |
| [Pipeline](uccs-pipeline.md) | 2.8.0 | Formalized §3/§7 **Wave-Based N-Way Worktree Slicing (max 4 concurrent `isolation: worktree` engineers per wave)** across disjoint module prefixes (even within a single role on headless/CLI/API projects), batch `uccs.py lane-check verify --lane worktree --worktree ...` verification, concurrent read-only audit dispatches, and tiered fix routing (`sonnet` on mechanical/Low fixes, `opus` medium/high on subtle/`Critical`/`High`/`SEC` fixes). |
| [Generic Build Pack](packs/build.md) | 1.3.0 | Upgraded `architect` and `uccs-orchestrator` to emit Wave-grouped **Slice Ownership Maps** (`backend-slice-1..N`, `frontend-slice-1..N`) so headless and full-stack builds run up to 4 concurrent worktree slices per wave. |
| [Review & Refactor Pack](packs/review-refactor.md) | 1.5.0 | Aligned with Core v2.8.0 / Pipeline v2.8.0 (`Release v0.7.0`). |
| [Tailscale Agent Pack](packs/tailscale-desktop/uccs-agent.md) | 2.5.0 | Aligned with Core v2.8.0 / Pipeline v2.8.0 (`Release v0.7.0`). |
| [Tailscale Plan & Design](packs/tailscale-desktop/uccs-plan-design.md) | 1.4.0 | Aligned with Core v2.8.0 / Pipeline v2.8.0 and `uccs-agent.md v2.5.0` (`Release v0.7.0`). |
