---
description: Code review (bugs, cross-slice contracts, structure, delivery rules)
argument-hint: <files or folder, optional>
---

UCCS `/review`. Delegate to the `uccs-reviewer` agent (`sonnet`, `effort: medium` by default; pass `model: "opus"` on `Complex`, concurrency, or §7 `SEC` diffs; pass `model: "haiku"` on trivial docs-only formatting checks) for: $ARGUMENTS (if empty: the files changed in this session, or the whole project if none)

Relay findings as a table. Fixes are applied only after a gate: `Proceed? (Y/N/Modify)`. After `Y`, route `Critical`/`High` or architectural fixes to `uccs-coder` (`opus · high`), and route `Low` and mechanical `Med` fixes to `uccs-patcher` (`sonnet · high`; pass `model: "opus"` on subtle concurrency or §7 `SEC` `Med` fixes) — fanning out up to 4 parallel `uccs-patcher` calls when approved fixes span disjoint files.
