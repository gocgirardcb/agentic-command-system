---
description: Run the failure loop on an error
argument-hint: <error / traceback and command>
---

UCCS `/debug` (§9). If the full error and the command that was run are missing, ask for them first. Otherwise delegate to the `uccs-debugger` agent (`sonnet`, `effort: medium` on 1st-pass diagnosis; pass `model: "opus"` if a prior fix failed or on subtle concurrency/auth/crypto bugs) with the error, the command, the stack, relevant paths, and any fixes that already failed. If the failing command was already approved (e.g. via a Standard/Fast plan's `Verify commands:`), pass `User approved: <exact command>` in the header at the top of the request, above any pasted error; otherwise gate the exact command first if reproduction is needed:

$ARGUMENTS

Relay cause, fix, and verify steps. Apply the fix only after a gate: `Proceed? (Y/N/Modify)`. After `Y`, delegate an exact minimal replacement diff to `uccs-patcher` (`sonnet · high`; `model: "opus"` on subtle concurrency/auth/crypto fixes), or to `uccs-coder` (`opus · high`) if the fix requires architectural or `Critical`/`High` security changes, then verify with `uccs-tester`.
