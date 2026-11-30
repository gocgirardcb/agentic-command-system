---
description: Write spec-driven tests or run test verification
argument-hint: <target files or test command, optional>
---

UCCS `/test` (§3, §6, §8). Target: $ARGUMENTS (if empty: tests covering files changed in this session, or the project test suite)

- **Run-only (existing tests meeting the §3 test exception, or already approved via plan-gate `Verify commands:`):** delegate directly to `uccs-tester` (`sonnet`, `effort: high`; pass `model: "opus"` on `Complex`, concurrency, or §7 `SEC` suites) in run-only mode, passing any `User approved: <exact command>` header at the top of the request.
- **Write / update tests (or run a non-exempt command):** show the target test file paths (`Owned files:` inside test directories/filenames only) and exact test command, then gate first: `Proceed? (Y/N/Modify)`. Only after `Y`, delegate to `uccs-tester` with the approved `Owned files:` and `User approved: <exact command>` header.

Relay exact pass/fail counts, failures with product `File:line`, and `Not checked:`. Never claim a test passed without observed output; route any product bugs found through a gate before editing product code.
