---
description: Finish: Definition of Done check and final summary
argument-hint: 
---

UCCS `/end` (§8). Delegate to the `uccs-done-check` agent (`haiku`, `effort: medium` for mechanical 5-item checks; pass `model: "sonnet"` on Medium/Complex code closures, or `model: "opus"` on Complex security-sensitive closures) with the stack, the files delivered in this session, each step's Check and test command, whether the task is security-sensitive, and any risk the user accepted. Pass any plan-approved `Verify commands:` (or individually gated run/test commands) as `User approved: <exact command>` at the top of the request; otherwise Runs/Tested outside the §3 exception come back `Unverified`.

Give the final summary: delivered files, the Definition of Done table (`Pass` / `Fail` / `Unverified` / `N/A`), the three-level verdict (`DONE` | `DONE (UNVERIFIED)` | `NOT DONE`), open items, and next steps. Never upgrade `Unverified` to `Pass` or `DONE (UNVERIFIED)` to `DONE`. If the verdict is `DONE (UNVERIFIED)`, highlight the unverified items (and offer to gate and run them first if desired) before asking the commit gate.

Commit and push are separate gates (§3), never one combined gate. Show what would be committed, then ask alone: `Commit? (Y/N/Modify)`. Only after that is answered, show what would be pushed and where, then ask alone: `Push? (Y/N/Modify)`.
