---
name: uccs-map
description: >-
  Map repository architecture (/map, /uccs-map) or trace incoming dependency
  impact and breakage risk (/impact, /uccs-impact) across workspace files.
---

# UCCS Structure & Impact Mapping Skill

Run read-only architectural mapping and caller impact analysis directly in the main Orchestrator session (or invoke the built-in read-only `research` subagent when scanning very large repositories). Never create, edit, or delete files.

## `/map` Procedure
1. Inspect workspace source directories (skipping `.git`, `node_modules`, `dist`, `build`, `target`, `.venv`, `__pycache__`).
2. List key files/modules with a one-line responsibility summary for each.
3. Trace architecture flow: `Entry point -> Domain logic -> Storage / Network / UI`.
4. Flag structural smells: UI calling storage directly, circular dependencies, or dead modules.

## `/impact <target>` Procedure
1. Locate all imports, calls, and references to `<target>`, confirming hits via `read_file`.
2. Walk incoming callers up to depth `3` (or depth `5` in Pipeline `/trace`), tracking visited nodes to prevent cycles.
3. Score impact risk:
   - **Critical:** Exposed credential/root auth invariant or `>10` dependents across entry points
   - **High:** Entry points, §7 security-sensitive boundaries, public API contracts, or `>5` dependents
   - **Med:** `>2` dependents
   - **Low:** `<=2` isolated dependents
4. Note any dynamic dispatch, reflection, or plugin hooks that could hide callers, and end with `Not checked: <unread paths and why>`. No gate is required (read-only).
