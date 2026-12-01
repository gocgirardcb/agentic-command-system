# ACS — Agentic Command System

A human-in-control engineering and multi-agent framework for **Claude Code** and **Google Antigravity** — combining step-gated plans, parallel wave subagents, and 3-Zone PC security.

[Live Landing Page](https://gocgirardcb.github.io/agentic-command-system/) · [User Guide](GUIDE.md) · [Claude Edition (`claude`)](https://github.com/gocgirardcb/agentic-command-system/tree/claude) · [Gemini Edition (`gemini`)](https://github.com/gocgirardcb/agentic-command-system/tree/gemini) · [Artifact Edition (`artifact`)](https://github.com/gocgirardcb/agentic-command-system/tree/artifact) · [Security](SECURITY.md)

> **Naming note:** the `claude` and `gemini` editions are powered internally by the **UCCS** engine, so their installer CLI is `tools/uccs.py` and session commands use `Start UCCS` / `/uccs-*`. The `artifact` edition has its own `acs` engine and does not use UCCS.

---

## Choose Your Edition

This repository keeps `main` as the documentation and landing-page hub. Each edition lives on its own branch. The UCCS editions have zero third-party dependencies (**Python 3.10+ stdlib only**).

| Branch | Target Platform | Versions | Highlights | Link |
|---|---|---|---|---|
| `claude` | **Claude & Claude Code** | Lean `v2.9.0` · Pipeline `v0.7.0` | Fable / Opus / Sonnet / Haiku routing, `.claude/` agents & slash commands, `CLAUDE.md`, `pc-guard.py` PreToolUse hook | [Browse `claude`](https://github.com/gocgirardcb/agentic-command-system/tree/claude) |
| `gemini` | **Gemini & Google Antigravity** | Lean `v2.10.0` · Pipeline `v0.8.0` | Gemini 4 + Antigravity model routing (`inherit`/`flash`/`pro`), `.agents/` skills & subagents, `<8 KB` `GEMINI.md`, `--as-plugin` bundle, deterministic `run_workflow` runners, `pc-guard.py` hook | [Browse `gemini`](https://github.com/gocgirardcb/agentic-command-system/tree/gemini) |
| `artifact` | **Autonomous (Claude Code via MCP)** | Engine `v0.1.0` · Protocol `v0.4` | Gate-free five-stage CoT loop, own `acs` engine (`acs install` / `acs run`), SWE-ReX sandbox, Git-worktree hypotheses, circuit breakers. Python 3.11+ with third-party dependencies | [Browse `artifact`](https://github.com/gocgirardcb/agentic-command-system/tree/artifact) |

### Autonomous alternative: `artifact` edition

**ACS v0.4 — Artifact Command System** is a separate, gate-free edition with its own `acs` engine (Python 3.11+). It replaces approval gates with sandboxed verification, an adversarial critic, Git-worktree isolation and exception-only circuit breakers. → [Browse `artifact`](https://github.com/gocgirardcb/agentic-command-system/tree/artifact)

---

## Quick Start (3 Steps)

### 1. Clone the branch for your AI tool

```bash
# Claude & Claude Code
git clone -b claude https://github.com/gocgirardcb/agentic-command-system.git acs-claude

# Gemini & Google Antigravity
git clone -b gemini https://github.com/gocgirardcb/agentic-command-system.git acs-gemini
```

### 2. Install into your project

**Claude Edition (`claude` branch):**
```bash
# Lean Edition (recommended default)
python3 acs-claude/tools/uccs.py install --track lean --with-hooks --with-settings /path/to/your-project

# Pipeline Track (isolated worktrees & formal review gates)
python3 acs-claude/tools/uccs.py install --track pipeline --pack build --with-settings --with-hooks /path/to/your-project
```

**Gemini Edition (`gemini` branch):**
```bash
# Lean Edition (recommended default)
python3 acs-gemini/tools/uccs.py install --track lean --with-hooks /path/to/your-project

# Pipeline Track (or add --as-plugin for a toggleable Antigravity plugin bundle)
python3 acs-gemini/tools/uccs.py install --track pipeline --pack build --with-hooks /path/to/your-project
```

### 3. Start a gated session

Open your project in Claude Code or Google Antigravity and start a session:

```text
Start UCCS — Project: <name> — Mode: Guided — Task: <one-line goal>
```

Or use the slash command `/uccs-start <task>`. The orchestrator replies with a compact status block and waits for your explicit `Y` before planning or editing.

---

## Two Tracks, One Safety Model

| Track | Best For | Execution Model | Gates & Isolation |
|---|---|---|---|
| **Lean Edition** | Daily feature work, refactors, bug fixes | Single session + parallel wave subagents (`<= 4` disjoint slices/wave) | Interactive `Y/N/Modify` plan, wave, test, commit, and push gates |
| **Pipeline Track** | High-stakes, multi-module, or security-critical builds | Isolated `git worktree` lanes and dedicated branches per role | Formal Threat, Design, QA, Security, and Release gates with deterministic lane checks |

Both tracks enforce the same **§7 Security Baseline**, **3-Zone PC Policy**, and **Builder != Verifier** separation.

---

## Core Pillars

- **Confirm Loop (`Guided` / `Standard` / `Fast`):** Nothing runs or edits without your explicit approval; only your own message counts as `Y`.
- **Research-First & Wave Parallelism:** Maps symbols and verifies packages before planning, then dispatches up to 4 concurrent subagents on strictly disjoint `Owned files:`.
- **3-Zone PC Control (`pc-guard`):** Enforces **Green** (workspace & temp), **Amber** (outside-workspace paths, GUI/app launches — gated), and **Red** (SSH/cloud/env vaults & admin actions — hard-blocked).
- **§7 Security Baseline:** Always-on secret redaction, parameterized queries, input/path validation, TLS checks with timeouts, loopback defaults, and independent security review.
- **Honest Definition of Done:** Every task closes with an evidence-backed verdict — `DONE`, `DONE (UNVERIFIED)`, or `NOT DONE` — never claiming a test or check passed without real output.

---

## Documentation & License

- **Full walkthrough:** [GUIDE.md](GUIDE.md)
- **Vulnerability reporting & security policy:** [SECURITY.md](SECURITY.md)
- **Requirements:** Python 3.10+ (standard library only, zero external packages)
- **License:** [MIT License](LICENSE) — ACS is powered internally by the UCCS engine (`tools/uccs.py`).
