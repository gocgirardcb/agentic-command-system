# UCCS Multi-File Pipeline Track — Google Antigravity Edition (Release v0.8.0)

Core v2.9.0 · Pipeline v2.9.0 · Release v0.8.0

This directory holds the **UCCS Multi-File Pipeline Track** optimized for **Google Antigravity** and **Gemini Orchestrator** models: a phase-gated, **wave-based N-way isolated multi-agent orchestration system (max 4 concurrent slices per wave)** pairing **`uccs-orchestrator`** with **`run_workflow` Python phase runners** (`pipeline/workflows/`), frontier **`pro`** security & architecture specialists, **`inherit`/`flash`** contract-bound engineering slices, deterministic filesystem/Git tamper verification (`tools/uccs.py lane-check`), **3-Zone Controlled PC Access** (`tools/hooks/pc-guard.py` + `tools/uccs.py pc-policy`), and fail-closed Antigravity hooks (`.agents/hooks.json`).

> **Which track?** Choose **one** track per project (`--track lean` or `--track pipeline`); do not install multiple tracks together unless `--force` is passed. Vocabulary is unified across all tracks: `/mode guided|standard|fast` (`accelerator` and `/upl 1-10` aliases), `/tier simple|medium|complex`, and the 4-level severity scale (`Critical / High / Medium (Med) / Low`).

---

## Architecture, Workflows & Pack Catalog

```text
pipeline/
├── UCCS-CORE.md                        # Session registry, UIP gates, Core §1.1 security & §1.2 3-Zone PC baseline
├── uccs-pipeline.md                    # Size × Risk tiering, phase cards, Orchestrator + pro/flash routing, lane-check
├── workflows/                          # Self-contained Google Antigravity `run_workflow` Python phase runners
│   ├── design_phase.py                 # THREAT + DESIGN + Security Auditor Review 1 (JSON-Schema handoffs)
│   ├── implement_and_verify.py         # lane-check snapshot -> N-way slice wave -> verify -> QA & Review 2
│   └── lean_step_loop.py               # Fast-mode wave runner with post-wave uccs-tester + parallel review/pro security
└── packs/
    ├── build.md                        # Generic 7-agent build & release pack (any web/API/CLI/desktop/lib)
    ├── review-refactor.md              # Read-only review, analysis, and baseline-pinned refactor pack
    └── tailscale-desktop/              # Domain packs for private Tailscale WS + AI CLI desktop apps
        ├── uccs-plan-design.md         # Stage A: 7-track discovery & blueprinting (`uccs-plan-designer`)
        └── uccs-agent.md               # Stage B: 12-agent hardened Tauri/Electron + Tailscale + AI CLI build
```

| Pack (`--pack`) | Agents (`uccs-orchestrator` → `pro / inherit / flash` specialists) | Use it for |
|---|---|---|
| `build` *(default)* | 7 (`uccs-orchestrator` on `inherit`; `architect` & `security-auditor` pinned to `pro`; `backend-engineer`, `frontend-engineer`, `qa-engineer`, `release-engineer` on `inherit` with `pro` `SEC` escalation / `flash` boilerplate downshift) | Any software project needing parallel `Workspace: "branch"` builds, independent QA & `pro` security sign-off, and gated releases |
| `review-refactor` | 1 (`uccs-review-analyst` on `pro`) | Code reviews, architecture/impact analysis, and behavior-preserving refactors |
| `tailscale-plan` | 1 (`uccs-plan-designer` on `pro`) | Upstream discovery interview & 4-doc blueprinting for private Tailscale + AI CLI desktop apps |
| `tailscale-desktop` | 12 (`uccs-orchestrator` on `inherit`; `threat-modeler`, `security-auditor`, and 3 architects/designers pinned to `pro`; 4 engineering lanes + `qa-engineer` + `release-engineer` on `inherit` with `pro` `SEC` escalation) | Full `Complex + Secure` build & signed release of private Tailscale WebSocket + Tauri/Electron + AI CLI apps |

---

## One-Command Installation (Google Antigravity)

From the `UCCS-Framework` repository root:

```bash
# Generic multi-agent build pack (installs .agents/, GEMINI.md, docs/uccs/, workflows/, and hooks.json)
python3 tools/uccs.py install --track pipeline --pack build --with-hooks /path/to/your-project

# Optional: package as a single-toggle Antigravity Plugin (.agents/plugins/uccs/)
python3 tools/uccs.py install --track pipeline --pack build --as-plugin --with-hooks /path/to/your-project

# Read-only review & refactor pack
python3 tools/uccs.py install --track pipeline --pack review-refactor --with-hooks /path/to/your-project

# Tailscale desktop domain packs (Stage A planning, or Stage B 12-agent build)
python3 tools/uccs.py install --track pipeline --pack tailscale-plan --with-hooks /path/to/your-project
python3 tools/uccs.py install --track pipeline --pack tailscale-desktop --with-hooks /path/to/your-project
```

After installing into a Git repository:
1. **Commit `docs/uccs/`** before dispatching `Workspace: "branch"` / worktree lanes so fresh branch clones contain the framework files.
2. Open the project in **Google Antigravity** (or run `agy`) and begin with `Start UCCS`.

---

## Deterministic Tooling (`tools/` & `pipeline/workflows/`)

- **`tools/hooks/pc-guard.{py,ps1}` + `tools/uccs.py pc-policy`**: fail-closed `PreToolUse` guard (`matcher: "*"` in `.agents/hooks.json`) enforcing Core §1.2 **3-Zone Controlled PC Access** across `read_file`, `write_file`, `edit_file`, `run_command`, `search_web`, `browser_*`, and `mcp__*` tools (`allow`, `ask`, `force_ask`, `deny`).
- **`tools/uccs.py lane-check`** (`snapshot`, `verify`, `verify-merge`): deterministic Python implementation of [uccs-pipeline.md §6](uccs-pipeline.md#6-checkpoints--deterministic-lane-change-check) protecting `GEMINI.md`, `AGENTS.md`, `.agents/**`, `.gemini/**`, `docs/uccs/**`, and `~/.gemini/config/**` before invoking hardened Git 2.32+.
- **`pipeline/workflows/*.py` (`run_workflow` phase runners)**: execute multi-agent phases deterministically in Python with JSON-Schema `finish` validation and automatic `lane-check` brackets, returning cleanly before every human Hard Gate.
- **`tools/hooks/lane-path-guard.{py,ps1}` & `check-handoff.{py,ps1}`**: fail-closed path and `Stop` handoff-packet guards for direct `invoke_subagent` dispatches.

---

## Changes in Release v0.8.0 (from v0.7.0)

| Component | Version | Summary of changes |
|---|---|---|
| [Core](UCCS-CORE.md) | 2.9.0 | Aligned with Pipeline v2.9.0 wave delegation and N-way slice isolation (`Release v0.8.0`). |
| [Pipeline](uccs-pipeline.md) | 2.9.0 | Added §3/§7 **Wave-Based N-Way Slicing (max 4 concurrent slices/wave)** across disjoint prefixes (`Workspace: "branch"` / `"share"` / git worktrees), batch `uccs.py lane-check verify --lane worktree`, concurrent read-only candidate audits, and `Model="flash"` routing for boilerplate/parallel `Low` fixes. |
| [Generic Build Pack](packs/build.md) | 1.4.0 | Upgraded `architect`, `uccs-orchestrator`, `backend-engineer`, and `frontend-engineer` to emit and execute Wave-grouped **Slice Ownership Maps** (`backend-slice-1..N`, `frontend-slice-1..N`). |
| [Review & Refactor Pack](packs/review-refactor.md) | 1.6.0 | Aligned with Core v2.9.0 / Pipeline v2.9.0 (`Release v0.8.0`). |
| [Tailscale Agent Pack](packs/tailscale-desktop/uccs-agent.md) | 2.6.0 | Aligned with Core v2.9.0 / Pipeline v2.9.0 (`Release v0.8.0`). |
| [Tailscale Plan & Design](packs/tailscale-desktop/uccs-plan-design.md) | 1.5.0 | Aligned with Core v2.9.0 / Pipeline v2.9.0 and `uccs-agent.md v2.6.0` (`Release v0.8.0`). |
