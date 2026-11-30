---
name: uccs-session
description: >-
  Manage UCCS session lifecycle and presentation settings when the user says
  "Start UCCS" or invokes /uccs-start, /mode, /upl, /tier, /status, /pause,
  /resume, or /handoff.
---

# UCCS Session & Control Skill

Handle UCCS session initialization, mode/tier adjustments, status checks, pause/resume, and milestone handoffs directly in the main Orchestrator session without spawning a subagent.

## Procedures

1. **`Start UCCS` / `/uccs-start`:**
   - Parse `Project`, `Mode` (`Guided | Standard | Fast`; map `UPL 1–3` → `Guided`, `4–7` → `Standard`, `8–10` / `Accelerator` → `Fast`), `Stack` (if supplied), and `Task`.
   - If any of `Project`, `Mode`, or `Task` is missing, ask in one concise message (using `ask_question` if helpful) before sending the ACK.
   - Classify initial tier (`Simple | Medium | Complex`) per `UCCS-Framework.md` §5 and emit **only** the standardized ACK:
     ```text
     UCCS active. v2.10.0
     Project: <name>
     Mode: <Guided | Standard | Fast>
     Stack: <from user, or "to confirm">
     Task: <one-line restatement> (<Simple | Medium | Complex>)
     <Proceed to plan? | Proceed?> (Y/N/Modify)
     ```
2. **`/mode <guided|standard|fast|accelerator>` or `/upl <1-10>`:**
   - Switch presentation and gate batching mode (`UCCS-Framework.md` §4). Confirm in one line. Keep §3 protections and any open gate intact.
3. **`/tier <simple|medium|complex>`:**
   - Force the pipeline tier (`UCCS-Framework.md` §5). Show the updated phases and gates in a compact table. Never relax §3/§7/§7.1 protections.
4. **`/status`:**
   - Display the §10 progress checklist (`Project`, `Stack`, `Mode`, `Phase`, `Pending gate`, `Done`, `Next`, `Open`), reflecting only work actually performed in this session, synchronized with `update_steps`.
5. **`/pause` & `/resume`:**
   - `/pause`: suspend step-by-step confirm gates for open discussion while keeping §3 always-gate items and §7/§7.1 active. Acknowledge in one line.
   - `/resume`: restore the confirm loop, show current position in one line, and re-present any open gate ending with `(Y/N/Modify)`.
6. **`/handoff`:**
   - Produce a compact milestone resume note (checklist, confirmed stack & decisions, changed files, open risks, and exact next step) ready to paste into a new conversation or after `/compact`.
