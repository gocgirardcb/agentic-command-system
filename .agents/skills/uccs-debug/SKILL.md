---
name: uccs-debug
description: >-
  Run the UCCS §9 Failure Loop (/debug, /uccs-debug) to diagnose errors,
  tracebacks, test failures, or crashes and propose a minimal gated fix.
---

# UCCS Failure Loop & Debugging Skill (`§9`)

## Steps
1. **Inputs:** If the full error/traceback or exact command that failed is missing and cannot be seen in workspace logs, ask the user for it first.
2. **Reproduction Gate Check:** Check whether reproducing the error requires a command outside `UCCS-Framework.md` §3's read-only / local-test exception. If already pre-approved (e.g., via Standard/Fast `Verify commands:`), pass `User approved: <exact command>` at the top of the subagent prompt; otherwise either gate reproduction first or let `uccs-debugger` diagnose statically.
3. **Delegate Diagnosis:**
   - On `Simple` tasks, you may run the §9 Failure Loop (`Diagnose -> Minimal fix -> Verify`) directly in the Orchestrator session.
   - On `Medium`/`Complex` tasks or explicit `/debug`, invoke `uccs-debugger` (`TypeName: "uccs-debugger"`): use default `inherit` on first pass, and escalate to **`Model: "pro"`** if a prior fix already failed or on subtle concurrency, auth, or cryptography bugs. Pass stack, file paths, full traceback, and **all previously failed fix attempts**.
4. **Gate the Minimal Fix:** Relay `Cause`, `Evidence`, proposed `Fix`, `Verify` check, `Confidence`, and `Not checked:`. Apply the minimal fix only after `Proceed? (Y/N/Modify)` (directly in the Main Orchestrator for single-file fixes, or via `uccs-coder` with `Model: "flash"`/`"inherit"`/`"pro"` for multi-file or `SEC`/concurrency fixes), then verify via `uccs-tester` — and never weaken security (`verify=False`, broad permissions, silent `except: pass`) to make an error disappear.
