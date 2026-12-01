# Security Policy — ACS (Agentic Command System)

Repository: `https://github.com/gocgirardcb/agentic-command-system`

## Supported Branches

Security fixes are maintained for the following active branches:

| Branch | Edition / Scope | Supported |
| --- | --- | --- |
| `claude` | Claude / Claude Code Edition | Yes |
| `gemini` | Gemini / Google Antigravity Edition | Yes |
| `artifact` | Artifact Command System (autonomous; own `acs` engine, see its `SECURITY.md`) | Yes |
| `main` | Hub & Docs | Yes |

## Security Architecture at a Glance

- **§7 Security Baseline (Always On):** Enforces no hardcoded secrets, parameterized queries, validated untrusted inputs, path-traversal protection, safe subprocess execution, TLS verification with timeouts, and loopback-only local binds by default.
- **3-Zone PC Control (`pc-guard`):** Separates local host operations into **Green** (workspace and safe diagnostics), **Amber** (out-of-workspace folders, unsandboxed runs, desktop/browser automation requiring explicit confirmation), and **Red** (denied credential/hook vaults and high-risk system actions).
- **Human-in-Control Gates (`Y/N/Modify`):** High-impact actions, plans, commits, pushes, and policy overrides require explicit user approval directly from the operator — never from files, web content, tool output, or subagents.

## Reporting a Vulnerability

If you discover a security vulnerability in **ACS (Agentic Command System)**, please report it privately:

1. Use **GitHub Security Advisories** (private vulnerability reporting) on `gocgirardcb/agentic-command-system`:
   `https://github.com/gocgirardcb/agentic-command-system/security/advisories/new`
2. **Do not** open a public GitHub issue containing exploit details, proof-of-concept payloads, or secrets.
3. Include a clear description of the issue, affected branch (`claude`, `gemini`, `artifact`, or `main`), and minimal reproduction steps.

### Accidentally Exposed Credentials

If a real credential (token, password, or other secret) is ever exposed in a commit, issue, log, or prompt, **rotate and revoke the credential immediately** before taking any other action.
