---
description: Create, update, or security-audit a Claude Code SKILL.md skill package
argument-hint: [create|update|audit] <skill-name or workflow description>
---

UCCS `/skill`. Request: $ARGUMENTS

1. **Draft or Audit first (read-only):** Delegate to the `uccs-skill-builder` agent (`sonnet`, `effort: medium` by default; pass `model: "opus"` on `SEC`-sensitive or complex multi-file skill architectures) **without** a `User approved skill path:` header so it inspects the repo/existing `.claude/skills/` and returns a complete draft or audit table. Pass the project stack, constraints (including `offline-only` if set), and the target skill request.
2. **Gate (`create` / `update`):** Show the user the proposed skill directory (`.claude/skills/<name>/`), frontmatter summary (`allowed-tools`, `disable-model-invocation`, `context`, `model`/`effort`), `SKILL.md` (and any `scripts/` / `references/`) preview, and §7 check, then gate: `Proceed? (Y/N/Modify)`. (For read-only `audit` with no edits requested, relay the findings table directly and gate fixes if any.)
3. **Write (only after `Y`):** Re-invoke `uccs-skill-builder` with `User approved skill path: .claude/skills/<name>` at the top of the request to write the approved files inside `.claude/skills/<name>/`. If the skill adds executable `scripts/` or shell/network tool patterns, also run `uccs-security` (`opus`, `effort: high`) before closing the step.
