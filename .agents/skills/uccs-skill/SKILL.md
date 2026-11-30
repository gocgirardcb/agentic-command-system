---
name: uccs-skill
description: >-
  Design, update, or §7 security-audit an Antigravity SKILL.md package under
  .agents/skills/<name>/ when the user invokes /skill or /uccs-skill.
---

# UCCS Gated Skill Authoring & Audit (`uccs-skill-builder`)

Enforce a two-phase read-only draft/audit → human gate → path-fenced write workflow for `.agents/skills/<name>/SKILL.md` packages.

## Steps

1. **Phase 1 — Read-Only Draft or Audit:**
   - Invoke `uccs-skill-builder` (`TypeName: "uccs-skill-builder"`, `Model: "pro"` if `SEC`-sensitive or multi-file, else omit `Model`) **without** any `User approved skill path:` header.
   - Pass the project stack, constraints (`offline-only` if set), existing `.agents/skills/` context, and the requested `create`, `update`, or `audit` spec.
2. **Phase 2 — Gate (`create` / `update`):**
   - Present the target path (`.agents/skills/<name>/`), YAML frontmatter (`name`, `description`), progressive-disclosure layout (`SKILL.md` `< 200` lines + `references/` / `scripts/`), and §7 security table, then end with:
     `Proceed? (Y/N/Modify)`
   - *(For read-only `audit` with no edits requested, relay the findings table and `Not checked:` directly.)*
3. **Phase 3 — Fenced Write (Only After User `Y`):**
   - Re-invoke `uccs-skill-builder` with the exact top-of-request header line:
     `User approved skill path: .agents/skills/<name>`
   - Runtime `pc-guard.py` enforces that `uccs-skill-builder` writes strictly inside `.agents/skills/<name>/` and never runs shell commands.
   - If the skill includes executable `scripts/` or instructs shell/network commands, immediately invoke `uccs-security` (`Model: "pro"`) on `.agents/skills/<name>/` before closing the step.
