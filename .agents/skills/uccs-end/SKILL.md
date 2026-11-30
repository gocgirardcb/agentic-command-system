---
name: uccs-end
description: >-
  Run the UCCS §8 Definition of Done check (/end, /uccs-end), compute the
  three-level closure verdict (DONE, DONE (UNVERIFIED), NOT DONE), and gate
  commit and push separately.
---

# UCCS Closure & Definition of Done Skill (`§8`)

## Steps

1. **Run `uccs-done-check`:**
   - Invoke `uccs-done-check` (`TypeName: "uccs-done-check"`): default `Model: "flash"` (or `"flash_lite"` on trivial `Simple`/docs-only checks); pass `Model: "inherit"` on `Medium`/`Complex` code closures or `Model: "pro"` on `Complex` security-sensitive closures.
   - Pass the stack, delivered files, each step's `Check`, whether the task is security-sensitive (§7), any specific risk accepted by the user in their own message, and any pre-approved `User approved: <exact command>` lines at the top of `Prompt`.
2. **Present Final Summary & Honest Verdict:**
   - Show delivered files (clickable `file://` links), the 5-item Definition of Done table (`Runs`, `Tested`, `Secure`, `Dependencies`, `Limits` → `Pass / Fail / Unverified / N/A`), `Not checked:`, and the three-level verdict:
     - **`DONE`** · **`DONE (UNVERIFIED)`** · **`NOT DONE`**
   - Never upgrade `Unverified` to `Pass` or `DONE (UNVERIFIED)` to `DONE`.
   - If `DONE (UNVERIFIED)`, highlight the exact unverified items (and offer to gate and run them now, or accept them explicitly) before asking to commit. If `NOT DONE`, block commit unless the user explicitly overrides.
3. **Separate Commit & Push Gates (§3):**
   - Never combine commit and push into one gate.
   - First show `git status` / diff summary and ask alone: `Commit? (Y/N/Modify)`.
   - Only after commit is approved and completed, if pushing was requested or applicable, show the target remote/branch and ask alone: `Push? (Y/N/Modify)`.
