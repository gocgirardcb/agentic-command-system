---
name: uccs-test
description: >-
  Write spec-driven unit/boundary/§7 negative tests (gated) or execute
  approved test verification via uccs-tester when the user invokes /test or
  /uccs-test, or after a parallel coding wave completes.
---

# UCCS Testing & Verification Skill (`Builder != Verifier`)

Keep test authoring and verification independent of `uccs-coder`. Always delegate `/test`, `/uccs-test`, and post-wave suite execution to `uccs-tester` (`TypeName: "uccs-tester"`).

## Operating Modes

1. **Run-Only (existing tests meeting §3 exception, or already approved via plan-gate `Verify commands:`):**
   - Dispatch `uccs-tester` (`Model: "inherit"` default; pass `Model: "pro"` on `Complex` concurrency or adversarial `SEC` suites) **without** an `Owned files:` write list.
   - Pass any pre-approved `User approved: <exact command>` lines at the very top of `Prompt`.

2. **Write + Verify (new or updated test files, or non-exempt test commands):**
   - Show the exact target test `Owned files:` (strictly inside repository test directories/filenames — `pc-guard` hard-blocks non-test paths) and the exact test command, then gate first: `Proceed? (Y/N/Modify)`.
   - Only after `Y`, dispatch `uccs-tester` with the approved `Owned files:`, contract/spec summary, and `User approved: <exact command>` header.
   - **In a parallel wave:** instruct `uccs-tester` to author tests and run **file-local syntax checks only**, then dispatch `uccs-tester` once post-wave in run-only mode so concurrent edits never collide on test caches.

3. **Relay & Bug Routing:**
   - Relay exact pass/fail/skip counts, failures with product `File:line`, and `Not checked:`.
   - Never modify product code inside `uccs-tester` or weaken assertions; route any product bugs discovered back through a user gate to `uccs-coder` (or Main Orchestrator for single-file `Low` fixes).
