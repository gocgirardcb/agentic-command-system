# Security Policy - ACS: Artifact Command System (`artifact` branch)

Repository: `https://github.com/gocgirardcb/agentic-command-system` (branch `artifact`)

## Supported versions

| Branch | Package | Protocol | Supported |
|---|---|---|---|
| `artifact` | `acs-artifact` 0.1.x | ACS v0.4 | Yes |

## Security architecture at a glance

ACS runs **autonomously, with no approval gates**. Its safety comes from boundaries enforced in code, never from
the LLM:

- **Sandboxed verification:** checks run in a SWE-ReX Docker container on an `--internal` network (no egress), with
  all capabilities dropped, `no-new-privileges`, memory/PID/CPU limits, and only the run's worktree directory
  mounted. E2B microVMs are an alternative.
- **Git isolation:** every hypothesis is a separate worktree. Results land only on `acs/<run_id>/result`. ACS never
  modifies your current branch, never pushes, and disables repository hooks and signing for its internal commits.
- **Blast-radius boundary (fail-closed):**
  - Destructive and external commands (push, publish, deploy, uploads, remote shells, `rm -rf` outside caches) run
    only if opted in **before** the run, in `.acs/policy.json` or with CLI flags.
  - Credential vaults, `.env*`, environment dumps, pipe-to-shell and ACS self-tampering are **never** allowed.
  - The MCP control tools take no opt-in parameters.
  - `acs install` adds Claude Code deny rules so the agent cannot edit the policy.
- **Untrusted data:** workspace files and tool output are framed as `<untrusted_data>` and sanitized before they
  reach a prompt.
- **Secret masking:** traces (`trace.jsonl`, Langfuse) redact token patterns and values stored under secret-like keys.

## Reporting a vulnerability

1. Use **GitHub Security Advisories** (private vulnerability reporting):
   `https://github.com/gocgirardcb/agentic-command-system/security/advisories/new`
2. **Do not** open a public issue with exploit details, proof-of-concept payloads, or secrets.
3. Include the affected branch (`artifact`), the version, and minimal reproduction steps.

If a real API key or token was ever exposed in a commit, issue, log, trace or prompt, **rotate and revoke it
immediately**.
