---
name: uccs-review
description: >-
  Run independent UCCS code & cross-slice review (/review) and §7 security
  audits (/security) via parallel clean-thread subagents so the builder never
  verifies its own work.
---

# UCCS Adversarial Review & Security Skill (`Builder != Verifier`)

Always delegate `/review`, `/security`, and post-wave `Medium`/`Complex` verification to isolated subagents via `invoke_subagent`.

## `/review` (and Post-Wave Code Review)
1. Invoke `uccs-reviewer` (`TypeName: "uccs-reviewer"`) with stack, target file paths / wave slices, shared contracts, step `Check`s, and `offline-only` if set:
   - Omit `Model` (`inherit`) for standard diffs; pass `Model: "pro"` on `Complex`, concurrency, or §7 `SEC` diffs; pass `Model: "flash"` on docs-only checks.
   - When reviewing a §7 security-sensitive wave, invoke `uccs-reviewer` and `uccs-security` **concurrently in the same turn**.
2. Relay the findings table (`Critical / High / Med / Low`) and `Not checked:` footer honestly.

## `/security` (and Post-Wave §7 Audit)
1. **Network scanner gate check:** If a network-contacting scanner (`semgrep --config auto`, `pip-audit`, `npm audit`) would add value and the project is not `offline-only`, gate the exact command and destination first (`Proceed? (Y/N/Modify)`).
2. Invoke `uccs-security` (`TypeName: "uccs-security"`, **`Model: "pro"` — never downgrade**), placing `User approved: <exact command> -> <destination>` at the very top of `Prompt` only for scanners the user approved.
3. **Secret redaction invariant:** Never repeat secret values (API keys/tokens `<= 4` chars; passwords/PINs/`<16`-char secrets `0` chars — type + `File:line` only). Any exposed secret is **Critical** with mandatory **rotate/revoke** first.

## Fix Routing (After User Gate `Proceed? (Y/N/Modify)`)
- **Unfixed `Critical`, `High`, or complex architectural `Med` findings:** Delegate approved fixes to `uccs-coder` (`Model: "pro"` for `SEC`/concurrency, else `inherit`), then re-verify (`uccs-tester` + review).
- **Single-file `Low` findings (or only `Low` findings remain):** Apply approved fixes directly in the Main Orchestrator session (zero cold-subagent overhead).
- **Multi-file parallel `Low` or mechanical `Med` fixes:** Fan out up to 4 concurrent `uccs-coder` calls (`Model: "flash"` on disjoint `Owned files:`; escalate to `Model: "pro"` on subtle `SEC`/concurrency `Med` fixes), then verify post-wave with `uccs-tester`.
