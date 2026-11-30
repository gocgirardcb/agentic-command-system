---
description: Full security review (§7)
argument-hint: <files or folder, optional>
---

UCCS `/security` (§7). Target: $ARGUMENTS (if empty: the whole project)

Before delegating: if a scanner that contacts the network would be useful (`semgrep --config auto`, `pip-audit`, `npm audit`), gate it first, naming the exact command, its destination, and what is sent: `Proceed? (Y/N/Modify)`. Never on an offline-only project.

Then delegate to the `uccs-security` agent (`opus`, `effort: high` — never downgrade) for the target, putting `User approved: <exact command> → <destination>` at the top of the request, only for the scanners the user approved.

Relay its report. Never print a secret's value (§7 Leaks). If any secret is exposed, put "rotate/revoke" first. Fixes are applied only after a gate: `Proceed? (Y/N/Modify)`. After `Y`, route `Critical`/`High` or architectural security fixes to `uccs-coder` (`opus · high`), and route `Low` and mechanical `Med` hardening fixes to `uccs-patcher` (`sonnet · high`; pass `model: "opus"` on subtle §7 `SEC` `Med` fixes) — fanning out up to 4 parallel `uccs-patcher` calls across disjoint files when applicable.
