# UCCS Framework (Google Antigravity & Gemini Edition)

> This is the **`gemini` branch** of **ACS (Agentic Command System)**.
> [Hub (`main`)](https://github.com/gocgirardcb/agentic-command-system) · [Landing Page](https://gocgirardcb.github.io/agentic-command-system/) · [User Guide](https://github.com/gocgirardcb/agentic-command-system/blob/main/GUIDE.md) · [Claude Edition (`claude` branch)](https://github.com/gocgirardcb/agentic-command-system/tree/claude) · [LICENSE](LICENSE)

A structured, human-in-control engineering and multi-agent framework optimized for **Google Antigravity** and **Gemini 4 Orchestrator** models — scaling cleanly from **step-gated Lean Edition (`GEMINI.md` + `UCCS-Framework.md`)** up to **worktree-isolated `run_workflow` multi-agent pipelines (`pipeline/`)**.

## Quick start (Google Antigravity)

### Option A: Lean Edition — Step-Gated Control (`GEMINI.md` + `.agents/`)
1. Install into your project workspace (or package as a toggleable Antigravity Plugin with `--as-plugin`):
   ```bash
   python3 tools/uccs.py install --track lean --with-hooks /path/to/your-project
   # Optional single-toggle plugin bundle (.agents/plugins/uccs/):
   python3 tools/uccs.py install --track lean --as-plugin --with-hooks /path/to/your-project
   ```
2. Open the project in Google Antigravity and start with **`Start UCCS — Project: <name> — Mode: Guided | Standard | Fast — Task: <task>`**, or run **`/pc [status | diag | <task>]`** for controlled host PC diagnostics & tasks.

### Option B: Multi-File Pipeline Track — Parallel Branch Workspaces & `run_workflow` Runners (`pipeline/`)
```bash
python3 tools/uccs.py install --track pipeline --pack build --with-hooks /path/to/your-project
```
Commit `docs/uccs/` so fresh `Workspace: "branch"` clones/worktrees contain the framework files, then start a session in Google Antigravity (`uccs-orchestrator`) with `Start UCCS`.

### Managing Host PC Scope (`pc-policy`)
When installed with `--with-hooks`, `.agents/hooks.json` runs [`tools/hooks/pc-guard.py`](tools/hooks/pc-guard.py) (`PreToolUse`, `matcher: "*"`) to enforce **3-Zone PC Control** (`allow`, `ask`, `force_ask`, `deny`). Grant or revoke outside-workspace folder or GUI/desktop scope from your own terminal:
```bash
python3 tools/uccs.py pc-policy status --project /path/to/your-project
python3 tools/uccs.py pc-policy allow-read ~/Downloads --project /path/to/your-project
python3 tools/uccs.py pc-policy allow-write ~/Documents/Exports --project /path/to/your-project
python3 tools/uccs.py pc-policy set --gui on --app-launch on --project /path/to/your-project
python3 tools/uccs.py pc-policy reset --project /path/to/your-project
```

---

## What's inside

| Capability | Purpose |
|---|---|
| **Gemini Model Routing & Wave Subagents** | Aligns with Antigravity App main-session selection (e.g., Carbon Med + Neon High): keeps `/plan` (Wave DAGs), `/map`, `/impact`, `Simple` tasks, single-file `Low` fixes, and single-file debugger diffs in the main session; dispatches read-only `uccs-researcher` (`/research`) pre-plan for repo LOC/anchors and verified API docs; enforces **Atomic Slice Budgets** (`1–3` files, `<= ~200` net LOC, `<= 3–4` functions) and fans out up to **4 concurrent write subagents** per wave on strictly disjoint `Owned files:` (`uccs-coder` on `inherit`/`flash`/`pro` + independent `uccs-tester` locked to test paths by `pc-guard`) followed by concurrent `uccs-reviewer` + `uccs-security` (`pro`) with fail-closed `Status: PARTIAL` checkpoints |
| **Thin Core Rule + Progressive Skills** | Compact `< 8 KB` `GEMINI.md` (respecting Antigravity's `24 KB` per-file / `20k`-token rules budget) paired with 10 on-demand `.agents/skills/uccs-*/SKILL.md` packages (including `/research` and `/test`) |
| **Deterministic `run_workflow` Runners** | Self-contained Python workflow scripts (`pipeline/workflows/`: `lean_step_loop.py`, `design_phase.py`, `implement_and_verify.py`) supporting optional pre-design `researcher`, sanitized untrusted context-pack blocks, fail-closed `Status: PARTIAL` / `Deviations: PARTIAL` halts, `lane-check snapshot` → `parallel()` isolated `branch` agents with **JSON-Schema `finish` handoffs** → `lane-check verify`/`verify-merge` → stateful QA & `pro` Security verification between human Hard Gates |
| **3-Zone Controlled PC Access + Sandbox** | **Green** = `BypassSandbox: false` workspace, Antigravity `artifactDirectoryPath`, temp dirs & safe diagnostics (`allow`); **Amber** = allowlisted external dirs, `BypassSandbox: true`, `browser` subagent & `mcp__*` GUI tools (`ask`); **Red** = hard-blocked credential/browser/keychain vaults, `.env*`, `.agents/hooks/**`, `~/.gemini/config/**`, and hardened read-only subagent shell & `mcp__*` mutation fences with full `pc-guard.{py,ps1}` Antigravity + legacy CLI parity (`deny`) + hard-braked `sudo`/`gsudo`/services/registry/disk/`git push`/`publish` (`force_ask`, ignoring cached approvals) |
| **Confirm Loop & Native UI Gates** | `Proceed? (Y/N/Modify)` + `HARD GATE` prompts, Plan Artifacts with `RequestFeedback: true`, `ask_question` setup prompts, `update_steps` live checklists, and plan-approved `Verify commands:` |
| **Definition of Done** | `Pass / Fail / Unverified / N/A` per item → `DONE` · `DONE (UNVERIFIED)` · `NOT DONE` |
| **Pipeline Packs (`pipeline/`)** | Generic 8-agent build pack (`build`, including `researcher`), `review-refactor` pack, and Tailscale desktop domain packs (`tailscale-plan`, `tailscale-desktop` preserving full `SEC-BASE D/T/W/A/R`) |
| **Zero-Dep CLI & Plugin Packaging (`tools/`)** | Python 3.10+ stdlib `tools/uccs.py` (`install`, `--as-plugin`, `pc-policy`, `extract-agents`, `lane-check`) + cross-platform `PreToolUse` (`pc-guard`, `lane-path-guard`) and `Stop` (`check-handoff`) hooks |

---

## Tracks & Versions

Pick **one** track per project (`uccs.py install` prevents mixing them accidentally):

| Track | Current Version | Best for | Start at |
|---|---|---|---|
| **Lean Edition** | **2.10.0** | Gemini main session + Wave `(Y/N/Modify)` gates + 8 isolation-critical subagents (read-only `uccs-researcher`, parallel `uccs-coder` slices, `pc-guard`-fenced `uccs-tester`) + 10 progressive `uccs-*` skills (`/research`, `/pc`, `/skill`, `/test`) | [`GEMINI.md`](GEMINI.md) · [`UCCS-Framework.md`](UCCS-Framework.md) |
| **Pipeline Track** | **v0.8.0** (`Core 2.9.0` · `Pipeline 2.9.0`) | `uccs-orchestrator` + `run_workflow` phase runners (`design_phase.py` with optional `researcher`, `implement_and_verify.py`) + Atomic Slice Budgets & N-way parallel slice waves (max 4/wave, `Workspace: "branch"`/`"share"`), fail-closed `PARTIAL` checkpoints, formal `THREAT`/`DESIGN`/`RELEASE` hard gates, deterministic `lane-check`, and domain packs | [`pipeline/README.md`](pipeline/README.md) |

### Changelog

**Lean Edition**
- **2.10.0** (current, `gemini/uccs-adaptation`) — **Wave-Based Parallel Delegation, Research-First Discovery & Fail-Closed `PARTIAL` Checkpoints**: upgrades `uccs-plan` to Contract-First Wave DAGs with **Atomic Slice Budgets** (`1–3` files, `<= ~200` net LOC, `<= 3–4` functions; max **4** concurrent write subagents per wave on strictly disjoint `Owned files:` with `Workspace: "inherit"` and file-local syntax checks in-wave); adds **`uccs-researcher` + `uccs-research` (`/research`)** for pre-plan repo LOC/`File:line` anchors, verified docs, and `<40`-line `Coder Context Pack` blocks; adds **`uccs-tester` + `uccs-test` (`/test`)** for spec-driven unit/boundary/§7 negative tests and single post-wave `Verify commands:` execution; hardens **`pc-guard.{py,ps1}`** with full Antigravity & legacy CLI parity across read-only subagent shell-mutation & camelCase/delimiter-safe `mcp__*` mutation fences (covering `uccs-researcher` and `researcher`); upgrades `uccs-reviewer` with cross-slice contract coherence running concurrently with `uccs-security` (`pro`); adds fail-closed Reserve-3-Turns `Status: PARTIAL` checkpoints and untrusted-context sanitization across `pipeline/workflows/lean_step_loop.py` and `design_phase.py`; adds `Model: "flash"` routing for low-risk boilerplate/parallel `Low` fix slices alongside main-session single-file fixes; tightens `GEMINI.md` strictly under `8 KB` (`< 8,192` bytes) and `UCCS-Framework.md` under `24,000` bytes; and prunes stale legacy agents on upgrade.
- **2.9.0** — **Google Antigravity & Gemini 4 Orchestrator Edition**: replaces monolithic `@import` rules with XML-structured `GEMINI.md` + progressive-disclosure `.agents/skills/uccs-*/SKILL.md` skills; prunes cold tier-switching subagents (`uccs-coder-low`, `uccs-planner`, `uccs-mapper`); upgrades `pc-guard.{py,ps1}`, `lane-path-guard.{py,ps1}`, and `check-handoff.{py,ps1}` to Antigravity's camelCase `hooks.json` protocol; protects `GEMINI.md`, `AGENTS.md`, `.agents/**`, `.gemini/**`, and `~/.gemini/config/**` across `uccs.py`; adds `--as-plugin` bundle packaging; and adds `pipeline/workflows/lean_step_loop.py`.
- **2.8.2** — Step-gated baseline (`claude/start-uccs-4cqux5`) with `R1–R8` & `S1–S14` security/reliability hardening, 3-Zone PC Control, `DONE (UNVERIFIED)`, and `Verify commands:`.

**Pipeline Track (`pipeline/`)**
- **0.8.0** (current, `Core v2.9.0` · `Pipeline v2.9.0`) — upgrades `uccs-pipeline.md`, the 8-agent `packs/build.md` (adding pre-design `researcher` and fail-closed Reserve-3-Turns `Deviations: PARTIAL` max-1 continuation policy), `pipeline/workflows/design_phase.py` (optional `run_research`, recursive untrusted-reference sanitization, and fail-closed `halted_partial` / `PARTIAL` security-verdict `BLOCK` enforcement alongside `lean_step_loop.py`), and `pipeline/workflows/implement_and_verify.py` to **Atomic Slice Budgets & Wave-Based N-Way Slice Isolation (max 4 concurrent slices per wave)** across disjoint prefixes (`Workspace: "branch"` default or configurable `"share"` / git worktrees), batch `uccs.py lane-check verify --lane worktree`, concurrent read-only candidate audits, and `Model="flash"` fix routing.
- **0.7.0** (`Core v2.8.0` · `Pipeline v2.8.0`) — adapts all 21 Pipeline pack agents (`build`, `review-refactor`, `tailscale-desktop`, `tailscale-plan`) to Google Antigravity frontmatter (`mainAgent`/`subagent`, native tools, `inherit`/`pro`/`flash` routing with `pro` pinned on `threat-modeler`, `security-auditor`, and architects); ships deterministic `run_workflow` Python phase runners (`pipeline/workflows/design_phase.py` and `pipeline/workflows/implement_and_verify.py`) enforcing JSON-Schema `finish` handoffs and automatic `lane-check` verification; and hardens `lane-check` pre-git hashing over `~/.gemini/config/**` and `.agents/**`.

---

## Testing

Run the automated verification suite (uses `pytest` if installed, or zero-dependency stdlib fallback):

```bash
python3 tests/run_tests.py
```

See [`tests/TESTDRIVE.md`](tests/TESTDRIVE.md) for automated test coverage and reproducible Google Antigravity verification scenarios against `tests/testdrive-fixture/`.
