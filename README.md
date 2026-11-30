# UCCS Framework

> **ACS (Agentic Command System) — `claude` branch (Claude / Claude Code Edition)**
> [Hub (`main`)](https://github.com/gocgirardcb/agentic-command-system) · [Landing Page](https://gocgirardcb.github.io/agentic-command-system/) · [User Guide](https://github.com/gocgirardcb/agentic-command-system/blob/main/GUIDE.md) · [Gemini Edition (`gemini`)](https://github.com/gocgirardcb/agentic-command-system/tree/gemini) · [LICENSE](LICENSE)

A structured, human-in-control process and multi-agent framework for building software, desktop apps, APIs, scripts, and safe host-PC automations with Claude and Claude Code — from **step-gated Lean Edition (`UCCS-Framework.md`)** up to **worktree-isolated multi-agent pipelines (`pipeline/`)**.

## Quick start (Plain Chat or Claude Code)

### Option A: Lean Edition — Step-Gated Control (`UCCS-Framework.md`)
1. Attach [`UCCS-Framework.md`](UCCS-Framework.md) in chat or install in Claude Code:
   ```bash
   python3 tools/uccs.py install --track lean --with-settings --with-hooks /path/to/your-project
   ```
2. Start with **`/uccs-start Project: <name> — Mode: Guided | Standard | Fast — Task: <task>`**, or run **`/uccs-pc [status | diag | <task>]`** for controlled host PC diagnostics & tasks.

### Option B: Multi-File Pipeline Track — Parallel Worktrees & Hardened Releases (`pipeline/`)
```bash
python3 tools/uccs.py install --track pipeline --pack build --with-hooks --with-settings /path/to/your-project
claude --agent uccs-orchestrator
```

### Managing Host PC Scope (`pc-policy`)
When installed with `--with-hooks`, `PreToolUse` [`tools/hooks/pc-guard.py`](tools/hooks/pc-guard.py) enforces **3-Zone PC Control** automatically. Grant or revoke outside-workspace folder or GUI/desktop scope from your own terminal:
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
| **3-Zone Controlled PC Access (§7.1 / `pc-guard.py`)** | **Green** = free workspace & non-secret PC diagnostics; **Amber** = gated/allowlisted user folders, app launch, clipboard, screenshots & `mcp__*` desktop tools; **Red** = hard-blocked credential/browser/keychain vaults (`~/.ssh`, `~/.aws`, browser cookies, `.env*`, `CLAUDECODE`/hook tampering) + hard-braked `sudo`/`gsudo`/service/registry/disk commands across `Bash`, `PowerShell`, and unknown tools (`matcher: ".*"`) |
| **Confirm loop (Guided/Standard/Fast)** | `Proceed? (Y/N/Modify)` gates on plans and risky actions; Standard/Fast plans can pre-approve scoped local `Verify commands:` |
| **Modes & Tiers** | Unified across tracks: `/mode guided\|standard\|fast` (`accelerator` / `/upl 1-10` aliases), `/tier simple\|medium\|complex`, and `Critical / High / Medium (Med) / Low` severity |
| **Security (§7 / Core §1.1)** | Secret redaction (`Critical` + rotate/revoke), web & GUI/clipboard exfiltration/injection shields, parameterized queries, TLS/loopback rules, anti-slopsquatting checks |
| **Definition of Done** | `Pass / Fail / Unverified / N/A` per item → `DONE` · `DONE (UNVERIFIED)` · `NOT DONE` |
| **Fable `medium` Orchestrator → Wave-Based `opus / sonnet / haiku` Subagents** | Main orchestrator sessions (`CLAUDE.md`, Pipeline `uccs-orchestrator`) run on **Claude Fable 5.2 (`fable` · `medium`, Claude Code `v2.1.321+`)** for usage-efficient gate/context control, while **delegated subagents never use `fable`**: Research-First pre-plan (`uccs-researcher` / Pipeline `researcher`) distills a `<40`-line `Coder Context Pack` so planners enforce **Atomic Slice Budgets** (`1–3` files, `<= ~200` net LOC, `<= 3–4` functions/endpoints) and approved waves fan out up to **4 concurrent write subagents** on strictly disjoint `Owned files:` (shared-tree slices in Lean; N-way `isolation: worktree` slices in Pipeline). **`opus` · `high`** powers core logic slices (`uccs-coder`, Pipeline engineering slices) and security (`uccs-security`, `threat-modeler`, `security-auditor`); **`sonnet` · `high`** powers surgical patching/glue (`uccs-patcher` for `Low`/mechanical `Med` fixes, debugger diffs, and wiring slices), independent test authoring & post-wave verification (`uccs-tester`, locked to test paths by `pc-guard`, plus Pipeline `qa-engineer`), and Pipeline architects/designers; **`sonnet` · `medium`** powers `uccs-researcher` (and Pipeline `researcher`), `uccs-planner` (Atomic Wave DAGs), `uccs-reviewer` (cross-slice contract review), `uccs-debugger`, `uccs-skill-builder`, and `release-engineer`; and **`haiku` · `medium`** handles `uccs-mapper` and `uccs-done-check`, mapped via `ANTHROPIC_DEFAULT_{FABLE,OPUS,SONNET,HAIKU}_MODEL` in `.claude/settings.example.json` |
| **Lean Agents (`.claude/`)** | Fable `medium` orchestrator + 11 subagents (`researcher`, `planner`, `mapper`, `coder`, `patcher`, `tester`, `reviewer`, `security`, `debugger`, `skill-builder`, `done-check`) + 18 `/uccs-*` commands (including `/uccs-research`, `/uccs-pc`, `/uccs-skill`, and `/uccs-test`) |
| **Pipeline Packs (`pipeline/`)** | Generic 8-agent wave/worktree build pack (`build` — read-only `researcher` + up to 4 concurrent `backend-engineer` / `frontend-engineer` worktree slices per wave), `review-refactor` pack, and Tailscale desktop domain packs (`tailscale-plan`, `tailscale-desktop`) |
| **Deterministic CLI (`tools/`)** | Zero-dependency Python 3.10+ `tools/uccs.py` (`install`, `pc-policy`, `extract-agents`, `lane-check`) + fail-closed `PreToolUse` (`pc-guard.{py,ps1}` with `uccs-skill-builder`, `uccs-tester`, and read-only shell/MCP `agent_type` fences; `lane-path-guard`) and `Stop` (`check-handoff`) hooks |

---

## Tracks & Versions

Pick **one** track per project (`uccs.py install` prevents mixing them accidentally):

| Track | Current Version | Best for | Start at |
|---|---|---|---|
| **Lean Edition** | **2.9.0** | Fable `medium` orchestrator + Wave `(Y/N/Modify)` gates + 11 `opus/sonnet/haiku` subagents (`uccs-researcher` Context Pack + parallel `uccs-coder` slices + `uccs-patcher` + `pc-guard`-fenced `uccs-tester`) + 18 `/uccs-*` commands (`/uccs-research`, `/uccs-pc`, `/uccs-skill`, `/uccs-test`) | [`UCCS-Framework.md`](UCCS-Framework.md) |
| **Pipeline Track** | **v0.7.0** (`Core 2.8.0` · `Pipeline 2.8.0`) | Fable `medium` `uccs-orchestrator` + read-only `researcher` + Wave-based N-way parallel Git worktree builds (max 4 slices/wave), formal `THREAT`/`DESIGN`/`RELEASE` hard gates, deterministic `lane-check`, and domain packs | [`pipeline/README.md`](pipeline/README.md) |

### Changelog

**Lean Edition**
- **2.9.0** (current) — introduces **Wave-Based Parallel Delegation, Research-First Context Packs, Atomic Slice Budgets & Fail-Closed `PARTIAL` Continuation**: adds read-only **`uccs-researcher` (`sonnet · medium`, `maxTurns: 25`) + `/uccs-research`** to gather file LOC, `File:line` symbol anchors, verified docs/packages, and a `<40`-line `Coder Context Pack` before planning; replaces single-purpose `uccs-coder-low` with **`uccs-patcher` (`sonnet · high`, `maxTurns: 22`)** for `Low`/mechanical `Med` fixes, debugger-diagnosed diffs, and glue/config slices; adds **`uccs-tester` (`sonnet · high`, `maxTurns: 28`) + `/uccs-test`** for independent spec-driven test authoring and single post-wave `Verify commands:` runs; tightens `uccs-coder` (`opus · high`, `maxTurns: 28`) to disjoint core slices (`1..N` concurrent instances, max **4** write subagents per wave on non-overlapping `Owned files:` with file-local syntax checks in-wave); upgrades `uccs-planner` (`maxTurns: 25`) to Atomic Wave DAGs (`1–3` files, `<= ~200` net LOC, `<= 3–4` functions/endpoints, large-file sequential-wave splits), `uccs-mapper` (`maxTurns: 22`), and `uccs-reviewer` (`maxTurns: 25`) with Turn-1 batching, fail-closed Reserve-3-Turns `PARTIAL` Max-1 Continuation, anti-SSRF/untrusted-input guardrails, deterministic `pc-guard.{py,ps1}` read-only & test-path runtime fences, and automatic stale `uccs-coder-low.md` pruning on Lean upgrades.
- **2.8.2** — rebalances subagent models beneath the **Fable 5.2 (`"model": "fable"`, `"effortLevel": "medium"`, Claude Code `v2.1.321+`)** orchestrator so **`uccs-coder` and `uccs-security` pin `opus · high`**, `uccs-coder-low` pins `opus · medium`, `uccs-planner`/`uccs-reviewer`/`uccs-debugger`/`uccs-skill-builder` pin `sonnet · medium` (`Bash` removed from `uccs-skill-builder`), and `uccs-mapper`/`uccs-done-check` pin `haiku · medium` (zero `fable` subagents); removes the deprecated Super track/agent/pack; ships **`R1–R8` & `S1–S14` security/reliability hardening** (`pc-guard` `matcher: ".*"`, `PowerShell` & unknown-tool guards, `CLAUDECODE` env tamper block, `irm|iex` & `-EncodedCommand` blocks, `Grep` `.env*` & parent-of-`HOME` blocks, shell redirect/delimiter/8.3 `.env` & bare `set`/`gci env:`/`/proc/self/environ` blocks, Windows `rd /s`/`Remove-Item -Recurse`/`New-Service`/`gsudo`/Run-key brakes, runtime `agent_type` fences for `uccs-skill-builder` & read-only agents, scanner-safe test fixture tokens, and Python 3.10+ stdlib test runner compatibility).
- **2.8.1** — refines model delegation so **Fable 5.2 (`"model": "fable"`, `"effortLevel": "medium"`) is reserved exclusively for the main orchestrator session**, while **all delegated subagents stay strictly on `opus / sonnet / haiku`** (`opus` · `high` on `uccs-security`, `uccs-planner`, `uccs-reviewer`, `uccs-debugger`, `uccs-skill-builder`; `sonnet` · `high` on `uccs-coder`; `sonnet` · `medium` on `uccs-done-check`; `haiku` · `medium` on `uccs-mapper`).
- **2.8.0** — introduces portable Claude family alias pins (`ANTHROPIC_DEFAULT_{FABLE,OPUS,SONNET,HAIKU}_MODEL`), adds **`uccs-skill-builder` + `/uccs-skill`** for gated `SKILL.md` authoring/auditing, fixes in-place `uccs.py install`, hardens Windows `%USERPROFILE%` / UTF-8 BOM / CRLF `lane-check` / NTFS junction guards, and adds `tests/run_tests.py`.
- **2.7.0** — implements **task-dependent Claude 5.5 High subagent model routing**: pins `.claude/agents/uccs-*.md` subagents to `effort: high` and `claude-opus-5-5` or `claude-sonnet-5-5` with dynamic task-dependent overrides.
- **2.6.0** — adds **3-Zone Controlled PC Access** (`§7.1` in `UCCS-Framework.md`, `/uccs-pc` command, `tools/hooks/pc-guard.{py,ps1}`, `.claude/hooks/pc-policy.json`, `uccs.py pc-policy`, and `--with-hooks` across all tracks): unlocks safe PC diagnostics, scoped outside-workspace folders, and GUI/clipboard/`mcp__*` desktop tools while deterministically hard-blocking credential/browser/keychain vaults and hard-braking `sudo`/system/registry/disk actions.
- **2.4.1** — unlocks gate-free read-only `WebSearch` and `WebFetch` across §3, `CLAUDE.md`, `settings.example.json`, and Lean subagents under §7 Web research guardrails.
- **2.4.0** — adds `DONE (UNVERIFIED)` verdict (§8); unifies 4-level severity (`Critical/High/Med/Low`) and `Accelerator`/`UPL` aliases; adds plan-gate `Verify commands:`; hardens `.claude/agents/uccs-*.md` with `disallowedTools` and `maxTurns`; adds `tools/uccs.py` and `pytest` suite.
- **2.3.1** — spec/agent/command alignment (`UPL` mapping, Fast batch gate, secret redaction, scanner gates, separate commit/push gates).
- **2.3.0** — tiered ACK, expanded always-gate protections, secret masking, Definition of Done statuses.
- **2.2.0** — `/uccs-*` slash commands, permissions example, test drive in `tests/`.
- **2.1.0** — orchestrator (`CLAUDE.md`) and 7 Claude Code subagents.
- **2.0.0** — lean edition (SCNS coordinate addressing removed; security, setup, delivery, DoD, failure loop added).
- **1.1.0** — original UCCS-SCNS all-in-one framework in [`legacy/`](legacy/UCCS-SCNS-CLAUDE-AIO-v1.1.0.md).

**Pipeline Track (`pipeline/`)**
- **0.7.0** (current) — formalizes **Wave-Based N-Way Worktree Slicing (max 4 concurrent `isolation: worktree` engineers per wave)** across disjoint module prefixes (`backend-slice-1..N`, `frontend-slice-1..N`) so headless API/CLI projects parallelize as cleanly as full-stack apps; adds read-only **`researcher` (`sonnet · medium`, `maxTurns: 25`)** in `packs/build.md` producing `docs/RESEARCH.md` and a `<40`-line `Coder Context Pack` before architecture/planning; enforces **Atomic Slice Budgets** (`1–3` files, `<= ~200` net LOC, `<= 3–4` functions/endpoints, large-file sequential-wave splits) and fail-closed Reserve-3-Turns `Deviations: PARTIAL` Max-1 Continuation; hardens `pc-guard.{py,ps1}` read-only subagent shell/MCP enforcement; and retains batch `uccs.py lane-check verify --lane worktree --worktree ...`, concurrent read-only audit dispatches, and tiered fix routing (`sonnet` on mechanical/Low fixes, `opus` medium/high on subtle/`Critical`/`High`/`SEC` fixes) (`Core v2.8.0` · `Pipeline v2.8.0`).
- **0.6.2** — rebalances the 21 extracted Pipeline agents so `uccs-orchestrator` stays on **`fable` (`effort: medium`, Claude Code `v2.1.321+`)**, all 6 implementation lanes (`backend-engineer`, `frontend-engineer`, `ws-server-engineer`, `ws-client-engineer`, `desktop-shell-engineer`, `ai-cli-engineer`) plus `threat-modeler` and `security-auditor` pin **`opus` · `high`**, architects/protocol/plan/review/`qa-engineer` pin **`sonnet` · `high`** (with `opus` escalation on `Complex`/`SEC`/concurrency), and `release-engineer` pins **`sonnet` · `medium`**, alongside `R3`/`R8` prerequisite & severity unification and `S1–S12` hook hardening (`Core v2.7.2` · `Pipeline v2.7.2`).
- **0.6.1** — pins main-session `uccs-orchestrator` (`build`, `tailscale-desktop`) to **`fable` (`effort: medium`)** and confines all specialist subagents strictly to **`opus` · `high`** (`architect`, `threat-modeler`, `security-auditor`, domain architects/designers, `uccs-review-analyst`, `uccs-plan-designer`) and **`sonnet` · `high`/`medium`** (engineers, `qa-engineer`, `release-engineer`) (`Core v2.7.1` · `Pipeline v2.7.1`).
- **0.6.0** — introduces portable family aliases across extracted agents plus Windows CRLF `lane-check` and NTFS junction `lane-path-guard` hardening (`Core v2.7.0` · `Pipeline v2.7.0`).
- **0.5.0** — standardizes **Claude Opus 5.5 High (`claude-opus-5-5`, `effort: high`) & Sonnet 5.5 High (`claude-sonnet-5-5`, `effort: high`)** across extracted agents (`Core v2.6.0` · `Pipeline v2.6.0`).
- **0.4.0** — adds Core §1.2 **3-Zone Controlled PC Access**, `/pc` command, `pc-guard.{py,ps1}` runtime `PreToolUse` enforcement, and `uccs.py pc-policy` (`Core v2.5.0` · `Pipeline v2.5.0`).
- **0.2.1** — enables gate-free read-only `WebSearch` and `WebFetch` across orchestrators, engineers, QA, release, and `uccs-review-analyst` in all packs.
- **0.2.0** — promoted from `v0.1.8/` to `pipeline/`; unified vocabulary; added generic `build.md` pack; extracted `tailscale-desktop/` packs; shipped deterministic `tools/uccs.py lane-check` and `pytest`-verified `tools/hooks/*` guards.
- **0.1.8** — added `uccs-plan-design.md`, hardened lane-change spec, and two-dispatch release flow.

---

## Testing

Run the automated verification suite (uses `pytest` if installed, or zero-dependency stdlib fallback):

```bash
python3 tests/run_tests.py
```

See [`tests/TESTDRIVE.md`](tests/TESTDRIVE.md) for both the automated `pytest` coverage and the reproducible Claude Code CLI test-drive scenarios against `tests/testdrive-fixture/`.
