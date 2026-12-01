# ACS User Guide

A practical walkthrough for installing, configuring, and running **ACS (Agentic Command System)** on your projects.

[Back to README](README.md) · [Live Landing Page](https://gocgirardcb.github.io/agentic-command-system/) · [Security Policy](SECURITY.md)

> **CLI & command naming:** ACS uses the internal **UCCS** engine, so CLI commands invoke `tools/uccs.py` and in-editor sessions start with `Start UCCS` or `/uccs-start`.

---

## 1. Which Branch & Track Should I Pick?

**Step 1 — Pick your platform branch:**
- Using **Claude / Claude Code** → clone the [`claude` branch](https://github.com/gocgirardcb/agentic-command-system/tree/claude) (Lean `v2.9.0` · Pipeline `v0.7.0`).
- Using **Gemini / Google Antigravity** → clone the [`gemini` branch](https://github.com/gocgirardcb/agentic-command-system/tree/gemini) (Lean `v2.10.0` · Pipeline `v0.8.0`).

**Step 2 — Pick your workflow track:**
- **Lean Edition (`--track lean`)** — Start here for 90% of work. Runs in your active workspace with `Y/N/Modify` step gates, parallel wave subagents (up to 4 disjoint slices), and independent post-wave review.
- **Pipeline Track (`--track pipeline`)** — Use for large, high-risk, or multi-component builds that benefit from isolated `git worktree` branches and formal Threat, Design, QA, and Release gates.

**Want fully autonomous runs instead of step gates?** Use the separate **ACS v0.4 Artifact Command System** edition (`artifact` branch, Python 3.11+). It replaces Y/N gates with tiered verification, an adversarial critic, Git-worktree isolation and exception-only circuit breakers. See the [`artifact` branch](https://github.com/gocgirardcb/agentic-command-system/tree/artifact); it has its own engine (`acs install`, `acs run`) and does not use `tools/uccs.py`.

> Keep one track per target project. Do not mix Lean and Pipeline files in the same workspace unless you intentionally switch with `--force`.

---

## 2. Installation & Plugin Packaging

Requires **Python 3.10+** (standard library only — no `pip install`).

### Common `tools/uccs.py install` Flags

| Flag | Applies To | Purpose |
|---|---|---|
| `--track lean\|pipeline` | Claude & Gemini | Selects Lean Edition (default) or Pipeline Track |
| `--pack build` | Pipeline Track | Selects the pipeline pack (`build`, `review-refactor`, `tailscale-desktop`, `tailscale-plan`) |
| `--with-hooks` | Claude & Gemini | Installs `pc-guard.py` and hook wiring for 3-Zone PC enforcement |
| `--with-settings` | Claude only | Writes Claude Code `.claude/settings.json` hook configuration |
| `--as-plugin` | Gemini only | Packages files into a toggleable `.agents/plugins/uccs/` Antigravity plugin bundle |
| `--force` | Claude & Gemini | Overwrites an existing unmanaged `CLAUDE.md`/`GEMINI.md` or switches tracks cleanly |

### Examples

```bash
# Claude — Lean Edition with hooks and settings
python3 tools/uccs.py install --track lean --with-hooks --with-settings /path/to/project

# Gemini — Lean Edition with hooks
python3 tools/uccs.py install --track lean --with-hooks /path/to/project

# Gemini — Toggleable Antigravity plugin bundle
python3 tools/uccs.py install --track lean --with-hooks --as-plugin /path/to/project

# Claude — Pipeline Track (build pack with hooks and settings)
python3 tools/uccs.py install --track pipeline --pack build --with-hooks --with-settings /path/to/project

# Gemini — Pipeline Track (build pack with hooks)
python3 tools/uccs.py install --track pipeline --pack build --with-hooks /path/to/project
```

---

## 3. Modes & Controls

### Approval Modes

| Mode | Behavior | Best For |
|---|---|---|
| **Guided** | Holds a `Y/N/Modify` gate before every plan, wave, command, and commit | New projects, unfamiliar codebases, security-sensitive work |
| **Standard** | Plan `Y` approves Wave 1 and pre-approves local offline `Verify commands:`; still gates wave transitions, commits, and §7/Red actions | Everyday feature development |
| **Fast** | Streamlined wave loop with pre-approved local verification; never bypasses §3 always-gates, §7 security, or Red PC controls | Well-tested repos and rapid iteration |

### Key Session Commands

> **Slash command prefix:** Claude Code uses the `/uccs-*` prefix (e.g., `/uccs-plan`, `/uccs-pc`, `/uccs-test`, `/uccs-end`), while Google Antigravity supports the short names (`/plan`, `/pc`, `/test`, `/end`).

- `Start UCCS — Project: <name> — Mode: <Guided|Standard|Fast> — Task: <goal>` or `/uccs-start` — Start a gated session.
- `/research` — Run read-only codebase/package discovery before planning.
- `/plan` — Generate a Contract-First Wave DAG with disjoint `Owned files:` and `Verify commands:`.
- `/test` — Author spec/boundary tests or run approved post-wave verification.
- `/review` & `/security` — Run independent code review and §7 security audit (`Builder != Verifier`).
- `/debug` — Run the structured Failure Loop to diagnose errors before patching.
- `/pc` — Inspect 3-Zone PC policy or run safe Green-Zone host diagnostics.
- `/status`, `/pause`, `/resume` — Check progress or cleanly checkpoint/resume a session.
- `/end` — Run the Definition of Done check (`DONE`, `DONE (UNVERIFIED)`, or `NOT DONE`) and separately gate commit and push.

---

## 4. Managing Host PC Access (3-Zone PC Policy)

ACS protects your host machine with a 3-Zone boundary enforced by `pc-guard.py`:

- **Green (Allow):** Active workspace, OS temp directories, and safe read-only diagnostics (never bare environment dumps).
- **Amber (Ask / Policy-Controlled):** Folders outside the workspace, unsandboxed runs, app launches, GUI/clipboard/browser tools.
- **Red (Hard-Blocked / Force-Ask):** Credential vaults (`~/.ssh`, `~/.aws`, `~/.kube`, `.env*`, keychains, browser profiles, hook configs) are always denied; admin/system commands (`sudo`, firewall, registry, `git push`) require explicit escalation.

Manage per-project Amber overrides **directly from your own terminal** (the CLI blocks policy edits from inside an agent session):

```bash
# Inspect active policy
python3 tools/uccs.py pc-policy status --project /path/to/project

# Grant read-only or read/write access to a specific non-Red folder
python3 tools/uccs.py pc-policy allow-read ~/Downloads --project /path/to/project
python3 tools/uccs.py pc-policy allow-write ~/Documents/Exports --project /path/to/project

# Toggle GUI / app-launch permissions or unlisted-path behavior
python3 tools/uccs.py pc-policy set --gui on --app-launch off --project /path/to/project

# Reset back to locked-down workspace-only defaults
python3 tools/uccs.py pc-policy reset --project /path/to/project
```

---

## 5. Running the Built-in Verification Suite

Each edition branch (`claude` and `gemini`) ships with a self-contained stdlib test suite covering installer behavior, `pc-guard` zone rules, and lane checks. Run it from your cloned branch root:

```bash
python3 tests/run_tests.py
```

---

## 6. Updating & Troubleshooting

- **Updating ACS:** Pull the latest commits on your edition branch (`git pull`) and re-run the same `python3 tools/uccs.py install ...` command against your project. Your `pc-policy.json` overrides are preserved unless you run `pc-policy reset`.
- **Switching tracks or replacing an existing `CLAUDE.md` / `GEMINI.md`:** Pass `--force` to `tools/uccs.py install`, and review `git diff` afterward so project-specific notes are kept.
- **Policy edit blocked:** If `pc-policy` refuses to modify settings, run it from a normal terminal outside Claude Code / Antigravity.
- **Bugs & Security Issues:** Open a GitHub issue on [`gocgirardcb/agentic-command-system`](https://github.com/gocgirardcb/agentic-command-system/issues) for bugs, or follow [SECURITY.md](SECURITY.md) for vulnerability reports.
