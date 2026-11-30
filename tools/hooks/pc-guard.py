#!/usr/bin/env python3
"""Fail-closed Claude Code PreToolUse PC safety & zone guard for UCCS Framework.

Enforces the UCCS 3-Zone PC Control Model across Read, Write, Edit, MultiEdit,
NotebookEdit, NotebookRead, Glob, Grep, Bash, PowerShell, MCP desktop/computer-use
tools (`mcp__*`), and subagent `agent_type` boundaries:

- GREEN Zone (exit 0):
    Workspace files, OS temp dirs, benign orchestration tools, and safe read-only PC/project commands.
- AMBER Zone (exit 0 if allowlisted in `.claude/hooks/pc-policy.json`, else `ask` or `block`):
    User folders outside workspace (`allow_read` / `allow_write`), GUI/clipboard/screenshots
    & MCP computer-use (`allow_gui`), desktop app launch / process signals (`allow_app_launch`),
    and unrecognized third-party tools.
- RED Zone:
    * Hard-Blocked (`exit 2`, never overridable): SSH/GPG/AWS/Azure/cloud keys, browser cookies/logins,
      OS keychains, `.env*` secrets (except `.env.example` templates), `.claude/hooks` & `.git/hooks`
      self-tampering, `uccs.py pc-policy` self-widening, bare `env`/`set`/`gci env:`/`/proc/*/environ`
      secret dumps, `curl/iwr/irm | sh/iex`, `iex (irm ...)`, `-EncodedCommand`, file upload
      exfiltration, and disk wipe commands.
    * Hard-Braked (`permissionDecision: "ask"`, or `exit 2` with `--strict`): `sudo`/`gsudo`/Admin,
      system services, scheduled tasks, registry, firewall, reverse tunnels, out-of-cache `rm -rf` /
      `Remove-Item -Recurse` / `rd /s`, and `git push` / package publish / `git reset --hard`.

Usage:
    python3 pc-guard.py [--strict]
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from typing import Any

DEFAULT_POLICY: dict[str, Any] = {
    "version": 1,
    "allow_read": [],
    "allow_write": [],
    "allow_gui": False,
    "allow_app_launch": False,
    "unlisted_read": "ask",
    "unlisted_write": "block",
}

SAFE_ENV_TEMPLATES = frozenset(
    {
        ".env.example",
        ".env.sample",
        ".env.template",
        ".env.dist",
        ".env.schema",
    }
)

SAFE_RM_TARGETS = frozenset(
    {
        "dist",
        "build",
        "out",
        "target",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        ".venv",
        "venv",
        "coverage",
        ".coverage",
        "htmlcov",
        ".next",
        ".nuxt",
        ".turbo",
    }
)

SAFE_PASSTHROUGH_TOOLS = frozenset(
    {
        "WebSearch",
        "WebFetch",
        "Agent",
        "Task",
        "TaskOutput",
        "TaskStop",
        "TodoRead",
        "TodoWrite",
        "AskUserQuestion",
        "Skill",
        "SlashCommand",
        "EnterPlanMode",
        "ExitPlanMode",
        "ToolSearch",
        "ListMcpResourcesTool",
        "ReadMcpResourceTool",
    }
)

READONLY_SUBAGENTS = frozenset(
    {
        "uccs-researcher",
        "uccs-security",
        "uccs-debugger",
        "uccs-done-check",
        "uccs-planner",
        "uccs-mapper",
        "uccs-reviewer",
        "researcher",
        "architect",
        "threat-modeler",
        "tailnet-architect",
        "desktop-architect",
        "ws-protocol-designer",
        "security-auditor",
        "uccs-review-analyst",
    }
)

# Relative to a user home directory (matched lowercased with '/' separators)
HOME_RED_VAULT_RE = re.compile(
    r"^("
    r"\.ssh|\.gnupg|\.config/age|"
    r"\.aws|\.azure|\.config/gcloud|\.kube|\.docker/config\.json|\.terraform\.d|"
    r"\.npmrc|\.pypirc|\.netrc|\.git-credentials|\.cargo/credentials(\.toml)?|"
    r"\.config/gh/hosts\.yml|\.config/gh|\.config/hub|"
    r"\.password-store|\.local/share/keyrings|library/keychains|"
    r"appdata/(local|roaming)/microsoft/(credentials|vault|protect)|"
    r"(library/application support|\.config|appdata/local)/"
    r"(google[-/]chrome|chromium|(bravesoftware/)?brave-browser|microsoft[- /]edge)|"
    r"(library/application support/firefox|\.mozilla/firefox|appdata/roaming/mozilla/firefox)|"
    r"library/(safari|cookies)|"
    r"\.(bitcoin|ethereum)|\.config/solana"
    r")(/|$)",
    re.IGNORECASE,
)

# Matches user-home prefixes even for another local OS user account
ANY_USER_VAULT_RE = re.compile(
    r"(^|/)(users/[^/]+|home/[^/]+|root)/("
    r"\.ssh|\.gnupg|\.config/age|"
    r"\.aws|\.azure|\.config/gcloud|\.kube|\.docker/config\.json|\.terraform\.d|"
    r"\.npmrc|\.pypirc|\.netrc|\.git-credentials|\.cargo/credentials(\.toml)?|"
    r"\.config/gh/hosts\.yml|\.config/gh|\.config/hub|"
    r"\.password-store|\.local/share/keyrings|library/keychains|"
    r"appdata/(local|roaming)/microsoft/(credentials|vault|protect)|"
    r"(library/application support|\.config|appdata/local)/"
    r"(google[-/]chrome|chromium|(bravesoftware/)?brave-browser|microsoft[- /]edge)|"
    r"(library/application support/firefox|\.mozilla/firefox|appdata/roaming/mozilla/firefox)|"
    r"library/(safari|cookies)|"
    r"\.(bitcoin|ethereum)|\.config/solana"
    r")(/|$)",
    re.IGNORECASE,
)

OS_CREDENTIAL_FILES_RE = re.compile(
    r"^("
    r"([a-z]:)?/(private/)?etc/(shadow|gshadow|master\.passwd|sudoers|sudoers\.d)|"
    r"[a-z]:/windows/system32/config/(sam|system|security)"
    r")(/|$)",
    re.IGNORECASE,
)

OS_SYSTEM_WRITE_RE = re.compile(
    r"^("
    r"([a-z]:)?/(private/)?(etc|boot|system|usr|bin|sbin|lib|lib64)|"
    r"[a-z]:/(windows|program files|program files \(x86\))"
    r")(/|$)",
    re.IGNORECASE,
)

# Shell Red-Zone Hard Blocks (exit 2)
BASH_PIPE_EXEC_RE = re.compile(
    r"("
    r"\b(curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b[^|\n]*\|\s*(sudo\s+|gsudo\s+)?"
    r"(sh|bash|zsh|dash|ksh|fish|python3?|node|perl|ruby|pwsh|powershell|cmd|iex|invoke-expression)\b|"
    r"\b(iex|invoke-expression)\b\s*\([^)\n]*\b(iwr|irm|invoke-webrequest|invoke-restmethod|"
    r"downloadstring|downloaddata|webclient|curl|wget)\b|"
    r"\b(powershell|pwsh)(\.exe)?\b[^\n]*\s-(?:e|ec|enc|encodedcommand)\b"
    r")",
    re.IGNORECASE,
)
BASH_EXFIL_RE = re.compile(
    r"(\bcurl\b[^\n]*(\s(-d|--data|--data-binary|--data-raw|--data-urlencode)\s*@|"
    r"\s(-F|--form)\s+[^\s]*=@|\s(-T|--upload-file)\s)|"
    r"\bwget\b[^\n]*--post-file|"
    r"\b(invoke-restmethod|invoke-webrequest|irm|iwr)\b[^\n]*\s-InFile\b)",
    re.IGNORECASE,
)
BASH_ENV_DUMP_RE = re.compile(
    r"("
    r"(^|[;&|]\s*|\$\(\s*)(env|printenv|set|export\s+-p|declare\s+-x)(\s*([;&|)>\"']|$))|"
    r"\b(get-childitem|gci|dir|ls)\s+env:(?![/\\][a-zA-Z0-9_]+)|"
    r"\[environment\]::getenvironmentvariables\b|"
    r"/proc/(?:self|\d+)/environ\b"
    r")",
    re.IGNORECASE,
)
BASH_DISK_WIPE_RE = re.compile(
    r"(\b(mkfs(\.[a-z0-9]+)?|fdisk|parted|sfdisk|wipefs|diskpart|format-volume|clear-disk)\b|"
    r"\bdiskutil\s+(eraseDisk|eraseVolume|partitionDisk|apfs\s+deleteContainer)\b|"
    r"\bdd\b[^\n]*\bof=/dev/|"
    r"\bcipher\s+/w:)",
    re.IGNORECASE,
)
BASH_ROOT_HOME_RM_RE = re.compile(
    r"\brm\b[^\n]*\s-(?:[a-zA-Z]*r[a-zA-Z]*f|[a-zA-Z]*f[a-zA-Z]*r)[a-zA-Z]*\s+"
    r"(/($|\s)|/\*|\~($|\s|/\*|/$)|\$HOME($|\s|/\*|/$)|\$\{HOME\}($|\s|/\*|/$)|%USERPROFILE%($|\s))",
    re.IGNORECASE,
)

_DELIM_PRE = r"(?:^|[\s\"'=/~\\;|&<>(){}\[\],:])"
_DELIM_POST = r"(?:[/\\\s\"';|&<>(){}\[\],:*?]|$)"

BASH_VAULT_MENTION_RE = re.compile(
    _DELIM_PRE
    + r"("
    r"\.ssh|\.gnupg|\.config/age|\.aws|\.azure|\.config/gcloud|\.kube|"
    r"\.docker/config\.json|\.npmrc|\.pypirc|\.netrc|\.git-credentials|"
    r"\.cargo/credentials(\.toml)?|\.config/gh/hosts\.yml|\.config/gh|"
    r"\.password-store|\.local/share/keyrings|Library/Keychains|"
    r"Microsoft[/\\](Credentials|Vault|Protect)|"
    r"Google[-/\\]Chrome|Brave-Browser|Microsoft[- /\\]Edge|\.mozilla[/\\]firefox|Firefox[/\\]Profiles|Library[/\\]Safari|"
    r"/etc/shadow|/etc/gshadow|/etc/master\.passwd|/etc/sudoers|System32[/\\]config[/\\](SAM|SYSTEM|SECURITY)|"
    r"\.bitcoin|\.ethereum|\.config/solana"
    r")"
    + _DELIM_POST,
    re.IGNORECASE,
)
BASH_SELF_TAMPER_RE = re.compile(
    r"("
    r"\.claude[/\\](hooks|settings)|"
    r"\.git[/\\](hooks|config)|"
    r"\bpc-policy\s+(allow-read|allow-write|revoke|set|reset)\b"
    r")",
    re.IGNORECASE,
)
BASH_DOTENV_TOKEN_RE = re.compile(
    r"(?:^|[\s\"'=/\\;|&<>(){}\[\],:])(\.env(?:\*[a-zA-Z0-9_.*?-]*|\?[a-zA-Z0-9_.*?-]*|\.[a-zA-Z0-9_.*?-]+)?)(?=[\s\"';|&<>(){}\[\],:]|$)",
    re.IGNORECASE,
)
BASH_SHORTNAME_83_RE = re.compile(
    r"("
    r"(?:^|[\s\"'=/\\;|&<>(){}\[\],:])\.?(?:env|claude|settin|pc-pol|pc-gua)[a-z0-9_-]*~\d|"
    r"[\\/](?!HEAD~\d|main~\d|master~\d)[a-z0-9_.-]{1,6}~\d(?:\.[a-z0-9]{1,4})?(?=[\\/\s\"';|&<>)]|$)"
    r")",
    re.IGNORECASE,
)

# Shell Red Hard-Brakes (ask, or block in --strict)
BASH_PRIV_ESC_RE = re.compile(
    r"((^|[;&|]\s*)(sudo|sudo\.exe|gsudo|su|doas|pkexec|runas)\b|Start-Process\b[^\n]*-Verb\s+RunAs)",
    re.IGNORECASE,
)
BASH_SYS_ADMIN_RE = re.compile(
    r"(\b(systemctl|service|launchctl|sc\.exe|crontab|schtasks|bcdedit)\b|"
    r"\b(New-Service|Set-Service|Remove-Service|Stop-Service|Restart-Service|"
    r"Register-ScheduledTask|Set-ScheduledTask|Unregister-ScheduledTask|"
    r"New-NetFirewallRule|Set-NetFirewallRule|Remove-NetFirewallRule|Set-NetFirewallProfile)\b|"
    r"\breg(\.exe)?\s+(add|delete|import|restore|save)\b|"
    r"\b(Set-ItemProperty|New-ItemProperty|Remove-ItemProperty)\b[^\n]*(HKLM:|Registry::|CurrentVersion[\\/]Run)|"
    r"CurrentVersion[\\/]Run(Once)?\b|"
    r"\b(ufw|iptables|ip6tables|nft|pfctl)\b|\bnetsh\s+advfirewall\b|"
    r"\b(ngrok|cloudflared)\b|\btailscale\s+funnel\b|\bssh\b[^\n]*\s-R\s)",
    re.IGNORECASE,
)
BASH_RM_RF_RE = re.compile(r"\brm\b\s+([^\n;&|]+)")
BASH_WIN_RECURSIVE_DEL_RE = re.compile(
    r"("
    r"\b(Remove-Item|ri|del|erase|rd|rmdir)\b[^\n;|&]*\s-Recurse\b|"
    r"\b(rd|rmdir)\b[^\n;|&]*\s/s\b|"
    r"\b(del|erase)\b[^\n;|&]*\s/[sqf]+\b"
    r")",
    re.IGNORECASE,
)
BASH_PUBLISH_PUSH_BRAKE_RE = re.compile(
    r"("
    r"\bgit\s+push\b|['\"]git['\"]\s*,\s*['\"]push['\"]|"
    r"\bgh\s+(?:pr\s+merge|release\s+(?:create|upload|delete))\b|"
    r"\b(?:npm|pnpm|yarn|bun|cargo|uv|poetry|gem)\s+publish\b|"
    r"\bdotnet\s+nuget\s+push\b|"
    r"\btwine\s+upload\b|"
    r"\bdocker\s+(?:push|buildx\s+build[^\n]*--push)\b|"
    r"\bgit\s+reset\s+--hard\b|"
    r"\bgit\s+clean\b[^\n;|&]*\s-[a-zA-Z]*f|"
    r"\bgit\s+checkout\s+(?:--\s+|\.\s*(?:[;&|]|$))|"
    r"\bgit\s+restore\s+(?:--staged\s+)?\."
    r")",
    re.IGNORECASE,
)

# Read-only subagent Bash/PowerShell mutation block
READONLY_BASH_MUTATION_RE = re.compile(
    r"("
    r"(?:^|[;&|\n(`{])\s*(?:rm|del|erase|Remove-Item|ri|rd|rmdir|mkdir|md|New-Item|touch|mv|cp|chmod|chown|truncate|dd|"
    r"Move-Item|Copy-Item|Rename-Item|rni|ren|Set-Item|Set-Content|Add-Content|Out-File|Clear-Content|Tee-Object)\b|"
    r"\bsed\b[^\n;|&]*(?:\s-[a-zA-Z]*i\b|\s--in-place\b)|"
    r"\bperl\b[^\n;|&]*\s-[a-zA-Z]*i\b|"
    r"\|\s*tee\b|"
    r"\bcurl\b[^\n;|&]*\s(?:-o\b|-O\b|--output(?:=|\b))|"
    r"\bwget\b[^\n;|&]*\s(?:-O\b|--output-document(?:=|\b))|"
    r"\b(?:iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^\n;|&]*\s-OutFile\b|"
    r"\bgit\s+(?:add|commit|push|pull|merge|rebase|reset|checkout|restore|clean|stash|tag|cherry-pick)\b|"
    r"\b(?:pip|pip3|npm|pnpm|yarn|bun|cargo|uv|poetry)\s+(?:install|add|remove|uninstall|update|publish)\b|"
    r"(?<![0-9A-Za-z_.-])(?:[012])?>>?(?![>&=])\s*(?!/dev/null\b|\$null\b|nul\b)\S"
    r")",
    re.IGNORECASE,
)

# Token/segment-boundary-safe read-only MCP mutation verb matcher (camelCase & snake/kebab/dot aware)
READONLY_MCP_MUTATION_RE = re.compile(
    r"^(?i:mcp__)(?:.*(?:[_\-.]|(?<=[a-z0-9])(?=[A-Z])))?"
    r"(?i:write|edit|create|delete|move|patch|mkdir|remove|rename|copy|append|save|put|rm)"
    r"(?:$|[_\-.]|(?=[A-Z]))"
)

# Shell Amber Zone
BASH_GUI_CLIP_RE = re.compile(
    r"\b(pbcopy|pbpaste|xclip|xsel|wl-copy|wl-paste|Get-Clipboard|Set-Clipboard|"
    r"screencapture|scrot|gnome-screenshot|grim|flameshot)\b",
    re.IGNORECASE,
)
BASH_APP_PROC_RE = re.compile(
    r"(^|[;&|]\s*)(open|xdg-open|Start-Process|kill|killall|pkill|taskkill|Stop-Process)\b",
    re.IGNORECASE,
)

SKILL_REL_PATH_RE = re.compile(r"^\.claude/skills/[a-z0-9][a-z0-9-]*/.+")
TESTER_REL_PATH_RE = re.compile(
    r"^((.+/)?(tests?|__tests__)/.+|"
    r"(.+/)?(conftest\.py|test_[^/]+\.py|[^/]+_test\.(py|go|rs|rb)|[^/]+\.(test|spec)\.[a-z0-9]+))$",
    re.IGNORECASE,
)
TESTER_PROTECTED_RE = re.compile(
    r"((^|/)(CLAUDE(\.local)?\.md|\.claude|\.git)(/|$)|^docs/uccs(/|$))",
    re.IGNORECASE,
)
TESTER_BASH_MUTATION_RE = re.compile(
    r"("
    r"(?:^|[;&|]\s*)(?:mv|cp|chmod|chown|truncate|dd|"
    r"Move-Item|Copy-Item|Set-Content|Add-Content|Out-File|New-Item|Clear-Content)\b|"
    r"\b(?:sed|perl)\b[^\n;|&]*\s-i\b|"
    r"\|\s*tee\b|"
    r"\bgit\s+(?:add|commit|push|pull|merge|rebase|reset|checkout|restore|clean|stash|tag|cherry-pick)\b|"
    r"\b(?:pip|pip3|npm|pnpm|yarn|bun|cargo|uv|poetry)\s+(?:install|add|remove|uninstall|update|publish)\b|"
    r"(?<![0-9&])>>?(?![>&])\s*(?!/dev/null\b|\$null\b|nul\b)\S"
    r")",
    re.IGNORECASE,
)


def _norm_slash(p: str) -> str:
    return p.replace("\\", "/")


def _expand_vars(raw: str, home_dir: str) -> str:
    out = raw.strip()
    if out.startswith("file://"):
        out = out[7:]
    if out == "~":
        out = home_dir
    elif out.startswith("~/") or out.startswith("~\\"):
        out = os.path.join(home_dir, out[2:])
    out = out.replace("${HOME}", home_dir).replace("$HOME", home_dir)
    # Callable replacement: a Windows home dir (C:\Users\...) is not a valid
    # re.sub template ("bad escape \U").
    out = re.sub(r"%USERPROFILE%", lambda _m: home_dir, out, flags=re.IGNORECASE)
    return out


def _has_windows_path_quirks(raw: str) -> str | None:
    norm = _norm_slash(raw)
    tail = norm[2:] if re.match(r"^[A-Za-z]:/", norm) else norm
    if ":" in tail:
        return "alternate data stream or colon in path"
    if re.search(r"~\d", tail):
        return "Windows 8.3 short-name alias in path"
    if re.search(r"[. ](/|$)", tail) and tail not in ("/", ""):
        return "trailing dot or space in path segment"
    return None


def _is_under(child: str, parent: str) -> bool:
    c = _norm_slash(child).rstrip("/")
    p = _norm_slash(parent).rstrip("/")
    if not p:
        return c.startswith("/")
    if os.name == "nt":
        c, p = c.lower(), p.lower()
    return c == p or c.startswith(p + "/")


def check_red_zone_path(
    raw_path: str,
    proj_abs: str,
    proj_real: str,
    home_abs: str,
    home_real: str,
    *,
    is_write: bool = False,
) -> str | None:
    """Return a non-empty reason if raw_path hits a Red-Zone vault or protected target, else None."""
    expanded = _expand_vars(raw_path, home_abs)
    quirk = _has_windows_path_quirks(expanded)
    if quirk:
        return quirk

    abs_p = os.path.abspath(expanded)
    real_p = os.path.realpath(expanded)

    for cand in (abs_p, real_p):
        norm = _norm_slash(cand)
        low = norm.lower()
        base = os.path.basename(low.rstrip("/"))

        # 1. .env secret files (templates like .env.example remain allowed)
        if (base == ".env" or base.startswith(".env.")) and base not in SAFE_ENV_TEMPLATES:
            return f"secret environment file ({base})"

        # 2. OS credential databases
        if OS_CREDENTIAL_FILES_RE.search(low):
            return f"OS credential file ({norm})"

        # 3. OS system directories on write
        if is_write and OS_SYSTEM_WRITE_RE.search(low):
            return f"OS system directory write ({norm})"

        # 4. User credential/browser/crypto vaults (current user + any local account)
        for h_root in (home_abs, home_real):
            if h_root and _is_under(cand, h_root):
                rel_h = _norm_slash(cand)[len(_norm_slash(h_root).rstrip("/")) :].lstrip("/")
                if HOME_RED_VAULT_RE.search(rel_h):
                    return f"Red-Zone user credential/profile vault (~/{rel_h})"
                if is_write and re.match(r"^\.claude(/|$)", rel_h, re.IGNORECASE):
                    return "protected user ~/.claude configuration"

        if ANY_USER_VAULT_RE.search(low):
            return f"Red-Zone user credential/profile vault ({norm})"

        # 5. Project hook & git config self-tampering protection
        for p_root in (proj_abs, proj_real):
            if p_root and _is_under(cand, p_root):
                rel_p = _norm_slash(cand)[len(_norm_slash(p_root).rstrip("/")) :].lstrip("/")
                if is_write and re.match(
                    r"^(\.claude/(hooks|settings[^/]*)|\.git/(hooks|config[^/]*)|CLAUDE\.local\.md)(/|$)",
                    rel_p,
                    re.IGNORECASE,
                ):
                    return f"protected UCCS/Git control path ({rel_p})"

    return None


def validate_policy_entry_path(
    entry: str,
    proj_abs: str,
    proj_real: str,
    home_abs: str,
    home_real: str,
) -> str:
    """Validate an allow_read / allow_write directory or file path for pc-policy.json."""
    if not isinstance(entry, str) or not entry.strip():
        raise ValueError("policy path entry must be a non-empty string")
    expanded = _expand_vars(entry, home_abs)
    if not os.path.isabs(expanded):
        raise ValueError(f"policy path must be absolute or start with ~/: {entry!r}")
    quirk = _has_windows_path_quirks(expanded)
    if quirk:
        raise ValueError(f"invalid policy path {entry!r}: {quirk}")

    abs_p = os.path.abspath(expanded)
    real_p = os.path.realpath(expanded)
    for cand in (abs_p, real_p):
        norm = _norm_slash(cand).rstrip("/")
        if norm in ("", "/") or re.match(r"^[A-Za-z]:$", norm):
            raise ValueError(f"cannot allowlist filesystem root: {entry!r}")
        for h_root in (home_abs, home_real):
            # Blocks both HOME itself (`~`) and any ancestor/parent of HOME (e.g. `/Users`, `C:\Users`, `/home`)
            if h_root and _is_under(h_root, cand):
                raise ValueError(
                    "cannot allowlist home directory root (~) or a parent of HOME; allowlist specific folders such as ~/Downloads"
                )
        if OS_SYSTEM_WRITE_RE.search(norm.lower() + "/"):
            raise ValueError(f"cannot allowlist OS system directory: {entry!r}")

    red = check_red_zone_path(expanded, proj_abs, proj_real, home_abs, home_real, is_write=True)
    if red:
        raise ValueError(f"cannot allowlist Red-Zone path ({entry!r}): {red}")
    return real_p


def load_pc_policy(
    proj_real: str,
    proj_abs: str,
    home_abs: str,
    home_real: str,
) -> dict[str, Any]:
    cfg_path = os.path.join(proj_real, ".claude", "hooks", "pc-policy.json")
    if not os.path.exists(cfg_path):
        if os.path.islink(cfg_path):
            raise ValueError("pc-policy.json cannot be a symlink")
        return dict(DEFAULT_POLICY)
    if os.path.islink(cfg_path):
        raise ValueError("pc-policy.json cannot be a symlink")
    with open(cfg_path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise ValueError("pc-policy.json must be a JSON object")

    policy = dict(DEFAULT_POLICY)
    for list_key in ("allow_read", "allow_write"):
        val = raw.get(list_key, [])
        if not isinstance(val, list):
            raise ValueError(f"{list_key} must be a list")
        policy[list_key] = [
            validate_policy_entry_path(item, proj_abs, proj_real, home_abs, home_real)
            for item in val
        ]

    for bool_key in ("allow_gui", "allow_app_launch"):
        val = raw.get(bool_key, DEFAULT_POLICY[bool_key])
        if not isinstance(val, bool):
            raise ValueError(f"{bool_key} must be a boolean")
        policy[bool_key] = val

    for mode_key in ("unlisted_read", "unlisted_write"):
        val = raw.get(mode_key, DEFAULT_POLICY[mode_key])
        if val not in ("ask", "block"):
            raise ValueError(f"{mode_key} must be 'ask' or 'block'")
        policy[mode_key] = val

    return policy


def _temp_roots() -> list[str]:
    candidates = [
        "/tmp",
        "/private/tmp",
        "/var/tmp",
        tempfile.gettempdir(),
        os.environ.get("TMPDIR", ""),
        os.environ.get("TEMP", ""),
        os.environ.get("TMP", ""),
    ]
    roots: list[str] = []
    for c in candidates:
        if c and os.path.isabs(c):
            roots.append(os.path.abspath(c))
            roots.append(os.path.realpath(c))
    return roots


def _make_ask_json(reason: str) -> str:
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": f"UCCS PC Guard: {reason}",
            }
        }
    )


def _check_search_glob_or_pattern(label: str, expr: str) -> str | None:
    if not expr:
        return None
    norm = _norm_slash(expr)
    if ".." in norm.split("/"):
        return f"'..' traversal in search {label}"
    if BASH_VAULT_MENTION_RE.search(expr) or HOME_RED_VAULT_RE.search(norm.lstrip("~/")):
        return f"search {label} targets a credential vault"
    if re.search(r"~\d", norm):
        return f"Windows 8.3 short-name alias in search {label}"
    base = os.path.basename(norm.lower().rstrip("/"))
    if (base == ".env" or base.startswith(".env")) and base not in SAFE_ENV_TEMPLATES:
        return f"search {label} targets secret {base}"
    for m in BASH_DOTENV_TOKEN_RE.finditer(norm):
        tok = m.group(1).lower()
        if tok not in SAFE_ENV_TEMPLATES:
            return f"search {label} targets secret {tok}"
    return None


def _check_skill_builder_write(raw_path: str, proj_abs: str, proj_real: str, home_abs: str) -> str | None:
    expanded = _expand_vars(raw_path, home_abs)
    if not os.path.isabs(expanded):
        expanded = os.path.join(proj_real, expanded)
    abs_p = os.path.abspath(expanded)
    real_p = os.path.realpath(expanded)
    if not ((_is_under(abs_p, proj_abs) or _is_under(abs_p, proj_real)) and _is_under(real_p, proj_real)):
        return "uccs-skill-builder may only write inside project .claude/skills/<name>/"
    if os.path.normcase(real_p) != os.path.normcase(abs_p) and not _is_under(abs_p, proj_real):
        return "symlink/junction indirection blocked in skill path"

    rel = _norm_slash(real_p)[len(_norm_slash(proj_real).rstrip("/")) :].lstrip("/")
    if not SKILL_REL_PATH_RE.fullmatch(rel) or ".." in rel.split("/"):
        return f"uccs-skill-builder write outside .claude/skills/<slug>/ is blocked ({rel})"

    is_junction = getattr(os.path, "isjunction", lambda _p: False)
    cur = proj_real
    for seg in rel.split("/"):
        cur = os.path.join(cur, seg)
        if os.path.islink(cur) or is_junction(cur):
            return f"symlink or junction inside .claude/skills/ is blocked ({rel})"
    return None


def _check_tester_write(raw_path: str, proj_abs: str, proj_real: str, home_abs: str) -> str | None:
    if ".." in _norm_slash(raw_path).split("/"):
        return "uccs-tester path traversal '..' is blocked"
    expanded = _expand_vars(raw_path, home_abs)
    if not os.path.isabs(expanded):
        expanded = os.path.join(proj_real, expanded)
    abs_p = os.path.abspath(expanded)
    real_p = os.path.realpath(expanded)
    if not ((_is_under(abs_p, proj_abs) or _is_under(abs_p, proj_real)) and _is_under(real_p, proj_real)):
        return "uccs-tester may only write test files inside the project workspace"

    rel_abs: str | None = None
    for cand_root in (proj_abs, proj_real):
        if _is_under(abs_p, cand_root):
            rel_abs = _norm_slash(abs_p)[len(_norm_slash(cand_root).rstrip("/")) :].lstrip("/")
            break
    if not rel_abs:
        return "uccs-tester path outside project root"

    is_junction = getattr(os.path, "isjunction", lambda _p: False)
    cur = proj_real
    for seg in rel_abs.split("/"):
        cur = os.path.join(cur, seg)
        if os.path.islink(cur) or is_junction(cur):
            return f"symlink or junction inside test path is blocked ({rel_abs})"

    rel = _norm_slash(real_p)[len(_norm_slash(proj_real).rstrip("/")) :].lstrip("/")
    if not rel or ".." in rel.split("/"):
        return f"invalid uccs-tester path ({rel})"
    if TESTER_PROTECTED_RE.search(rel):
        return f"uccs-tester write to protected path is blocked ({rel})"
    if not TESTER_REL_PATH_RE.fullmatch(rel):
        return f"uccs-tester write outside test paths is blocked ({rel})"
    return None


def _check_path_access(
    raw_path: str,
    *,
    is_write: bool,
    proj_abs: str,
    proj_real: str,
    home_abs: str,
    home_real: str,
    policy: dict[str, Any],
    strict: bool,
) -> tuple[int, str, str]:
    red = check_red_zone_path(raw_path, proj_abs, proj_real, home_abs, home_real, is_write=is_write)
    if red:
        return (2, "", f"UCCS pc-guard BLOCKED (Red Zone): {red}")

    expanded = _expand_vars(raw_path, home_abs)
    if not os.path.isabs(expanded):
        expanded = os.path.join(proj_real, expanded)
    real_p = os.path.realpath(expanded)
    abs_p = os.path.abspath(expanded)

    # Green Zone: both lexical path and resolved realpath stay inside workspace (defeats symlink escape)
    if (_is_under(abs_p, proj_abs) or _is_under(abs_p, proj_real)) and _is_under(real_p, proj_real):
        return (0, "", "")

    # Green Zone: OS temporary directories (except user HOME if HOME itself resides inside /tmp)
    if not (home_real and _is_under(real_p, home_real)):
        for tr in _temp_roots():
            if _is_under(real_p, tr):
                return (0, "", "")

    # Amber Zone: check allow_write (covers read+write) and allow_read (covers read)
    for allowed_w in policy["allow_write"]:
        if _is_under(real_p, allowed_w):
            return (0, "", "")
    if not is_write:
        for allowed_r in policy["allow_read"]:
            if _is_under(real_p, allowed_r):
                return (0, "", "")

    posture = policy["unlisted_write"] if is_write else policy["unlisted_read"]
    verb = "write" if is_write else "read"
    subcmd = "allow-write" if is_write else "allow-read"
    if posture == "ask" and not strict:
        return (
            0,
            _make_ask_json(f"Amber Zone {verb} outside workspace ({real_p}). Approve or allowlist via uccs.py pc-policy."),
            "",
        )
    return (
        2,
        "",
        f"UCCS pc-guard BLOCKED: {verb} outside workspace ({real_p}) is not allowlisted. "
        f"User can grant access via: python3 tools/uccs.py pc-policy {subcmd} <dir>",
    )


def _is_safe_rm_rf(cmd: str, proj_real: str, home_real: str) -> bool:
    """Return True only if every `rm -rf` target is a standard local cache/build dir or /tmp child."""
    temp_roots = _temp_roots()
    for match in BASH_RM_RF_RE.finditer(cmd):
        args_str = match.group(1).strip()
        tokens = [t.strip("\"'") for t in args_str.split() if t.strip("\"'")]
        flags = [t for t in tokens if t.startswith("-")]
        targets = [t for t in tokens if not t.startswith("-")]
        has_rf = any(("r" in f.lower() or "f" in f.lower()) for f in flags)
        if not has_rf:
            continue
        if not targets:
            return False
        for tgt in targets:
            if ".." in _norm_slash(tgt).split("/"):
                return False
            clean = _norm_slash(tgt).strip("/")
            if clean in SAFE_RM_TARGETS:
                continue
            if os.path.isabs(tgt):
                real_t = os.path.realpath(tgt)
                if _is_under(real_t, proj_real):
                    rel = _norm_slash(real_t)[len(_norm_slash(proj_real).rstrip("/")) :].strip("/")
                    if rel in SAFE_RM_TARGETS:
                        continue
                if not (home_real and _is_under(real_t, home_real)):
                    if any(_is_under(real_t, tr) and real_t.rstrip("/") != tr.rstrip("/") for tr in temp_roots):
                        continue
            return False
    return True


def _evaluate_shell(
    cmd: str,
    proj_real: str,
    home_real: str,
    policy: dict[str, Any],
    strict: bool,
    *,
    agent_type: str = "",
) -> tuple[int, str, str]:
    if not cmd or not cmd.strip():
        return (2, "", "UCCS pc-guard BLOCKED: empty shell command")

    if agent_type == "uccs-skill-builder":
        return (2, "", "UCCS pc-guard BLOCKED: uccs-skill-builder is not permitted to run shell commands")

    # 1. Red Hard-Blocks (exit 2)
    if BASH_PIPE_EXEC_RE.search(cmd):
        return (
            2,
            "",
            "UCCS pc-guard BLOCKED (Red Zone): remote script pipe, iex download cradle, or -EncodedCommand",
        )
    if BASH_EXFIL_RE.search(cmd):
        return (2, "", "UCCS pc-guard BLOCKED (Red Zone): uploading/exfiltrating local files via curl/wget/iwr")
    if BASH_ENV_DUMP_RE.search(cmd):
        return (
            2,
            "",
            "UCCS pc-guard BLOCKED (Red Zone): full environment dump exposes secrets; query specific non-secret vars (e.g. echo $PATH)",
        )
    if BASH_DISK_WIPE_RE.search(cmd) or BASH_ROOT_HOME_RM_RE.search(cmd):
        return (2, "", "UCCS pc-guard BLOCKED (Red Zone): catastrophic disk or root/home wipe command")
    if BASH_VAULT_MENTION_RE.search(cmd):
        return (2, "", "UCCS pc-guard BLOCKED (Red Zone): command references a protected credential/browser/keychain vault")
    if BASH_SELF_TAMPER_RE.search(cmd):
        return (
            2,
            "",
            "UCCS pc-guard BLOCKED (Red Zone): command targets protected .claude/hooks, .claude/settings, .git/hooks, or pc-policy mutations",
        )
    if BASH_SHORTNAME_83_RE.search(cmd):
        return (2, "", "UCCS pc-guard BLOCKED (Red Zone): Windows 8.3 short-name alias in shell command")

    for m in BASH_DOTENV_TOKEN_RE.finditer(cmd):
        env_tok = m.group(1).lower()
        if env_tok not in SAFE_ENV_TEMPLATES:
            return (2, "", f"UCCS pc-guard BLOCKED (Red Zone): shell command accesses secret {env_tok} file")

    if agent_type in READONLY_SUBAGENTS and READONLY_BASH_MUTATION_RE.search(cmd):
        return (
            2,
            "",
            f"UCCS pc-guard BLOCKED: read-only subagent {agent_type!r} cannot run mutating shell commands",
        )
    if agent_type == "uccs-tester" and TESTER_BASH_MUTATION_RE.search(cmd):
        return (
            2,
            "",
            "UCCS pc-guard BLOCKED: uccs-tester cannot run mutating git, package, or source-edit shell commands",
        )

    # 2. Red Hard-Brakes (always ask user, or exit 2 in --strict)
    brake_reason: str | None = None
    if BASH_PRIV_ESC_RE.search(cmd):
        brake_reason = "Hard Brake — privilege escalation (sudo/gsudo/Admin)"
    elif BASH_SYS_ADMIN_RE.search(cmd):
        brake_reason = "Hard Brake — OS service, scheduled task, registry, firewall, boot, or tunnel modification"
    elif BASH_PUBLISH_PUSH_BRAKE_RE.search(cmd):
        brake_reason = "Hard Brake — external push, publish, or destructive git reset/clean"
    elif BASH_WIN_RECURSIVE_DEL_RE.search(cmd):
        brake_reason = "Hard Brake — recursive/forced Windows deletion"
    elif re.search(r"\brm\b[^\n]*\s-[a-zA-Z]*[rf]", cmd) and not _is_safe_rm_rf(cmd, proj_real, home_real):
        brake_reason = "Hard Brake — recursive/forced file deletion outside safe build/temp caches"

    if brake_reason:
        if strict:
            return (2, "", f"UCCS pc-guard BLOCKED ({brake_reason})")
        return (0, _make_ask_json(f"{brake_reason}: `{cmd[:120]}`"), "")

    # 3. Amber Zone checks
    if BASH_GUI_CLIP_RE.search(cmd) and not policy["allow_gui"]:
        if strict:
            return (2, "", "UCCS pc-guard BLOCKED: Amber GUI/clipboard/screenshot command requires allow_gui")
        return (0, _make_ask_json("Amber Zone — clipboard or screenshot access"), "")

    if BASH_APP_PROC_RE.search(cmd) and not policy["allow_app_launch"]:
        if strict:
            return (2, "", "UCCS pc-guard BLOCKED: Amber desktop app launch or process termination requires allow_app_launch")
        return (0, _make_ask_json("Amber Zone — desktop app launch or process termination"), "")

    return (0, "", "")


def _iter_strings(obj: Any) -> list[str]:
    out: list[str] = []
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            out.extend(_iter_strings(v))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_iter_strings(item))
    return out


def evaluate_tool_call(
    payload: Any,
    project_dir: str | None,
    home_dir: str | None = None,
    *,
    strict: bool = False,
) -> tuple[int, str, str]:
    if not isinstance(payload, dict):
        return (2, "", "UCCS pc-guard fail-closed: payload must be a JSON object")

    tool_name = str(payload.get("tool_name") or "").strip()
    tool_input = payload.get("tool_input")
    if not tool_name or not isinstance(tool_input, dict):
        return (2, "", "UCCS pc-guard fail-closed: missing tool_name or tool_input")

    agent_type = str(payload.get("agent_type") or os.environ.get("UCCS_AGENT_TYPE") or "").strip()

    proj_raw = (project_dir or "").strip()
    if not proj_raw or not os.path.isabs(proj_raw):
        return (2, "", "UCCS pc-guard fail-closed: CLAUDE_PROJECT_DIR must be set to an absolute path")

    proj_abs = os.path.abspath(proj_raw)
    proj_real = os.path.realpath(proj_raw)
    h_raw = (home_dir or os.path.expanduser("~") or "").strip()
    home_abs = os.path.abspath(h_raw) if h_raw else ""
    home_real = os.path.realpath(h_raw) if h_raw else ""

    policy = load_pc_policy(proj_real, proj_abs, home_abs, home_real)

    # File read/write/edit tools
    if tool_name in ("Read", "NotebookRead", "Write", "Edit", "MultiEdit", "NotebookEdit"):
        is_write = tool_name not in ("Read", "NotebookRead")
        if is_write and agent_type in READONLY_SUBAGENTS:
            return (2, "", f"UCCS pc-guard BLOCKED: read-only subagent {agent_type!r} cannot call {tool_name}")

        raw_path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "").strip()
        if not raw_path:
            return (2, "", f"UCCS pc-guard fail-closed: empty path in {tool_name}")

        if is_write and agent_type == "uccs-skill-builder":
            err = _check_skill_builder_write(raw_path, proj_abs, proj_real, home_abs)
            if err:
                return (2, "", f"UCCS pc-guard BLOCKED: {err}")
        if is_write and agent_type == "uccs-tester":
            err = _check_tester_write(raw_path, proj_abs, proj_real, home_abs)
            if err:
                return (2, "", f"UCCS pc-guard BLOCKED: {err}")

        return _check_path_access(
            raw_path,
            is_write=is_write,
            proj_abs=proj_abs,
            proj_real=proj_real,
            home_abs=home_abs,
            home_real=home_real,
            policy=policy,
            strict=strict,
        )

    # Search tools (Glob / Grep)
    if tool_name in ("Glob", "Grep"):
        raw_path = str(tool_input.get("path") or proj_real).strip()
        pattern = str(tool_input.get("pattern") or "").strip()
        glob_arg = str(tool_input.get("glob") or "").strip()
        for lbl, expr in (("pattern", pattern), ("glob", glob_arg)):
            reason = _check_search_glob_or_pattern(lbl, expr)
            if reason:
                return (2, "", f"UCCS pc-guard BLOCKED (Red Zone): {reason}")
        return _check_path_access(
            raw_path,
            is_write=False,
            proj_abs=proj_abs,
            proj_real=proj_real,
            home_abs=home_abs,
            home_real=home_real,
            policy=policy,
            strict=strict,
        )

    # Shell commands (Bash AND Windows PowerShell tool)
    if tool_name in ("Bash", "PowerShell"):
        cmd = str(tool_input.get("command") or tool_input.get("script") or "")
        return _evaluate_shell(cmd, proj_real, home_real, policy, strict, agent_type=agent_type)

    # MCP tools (computer-use, desktop, browser, filesystem, etc.)
    if tool_name.startswith("mcp__"):
        for val in _iter_strings(tool_input):
            if BASH_VAULT_MENTION_RE.search(val):
                return (2, "", f"UCCS pc-guard BLOCKED (Red Zone): {tool_name} input references a credential vault")
            if val.startswith(("file://", "/", "~/")) or re.match(r"^[A-Za-z]:[\\/]", val):
                red = check_red_zone_path(
                    val,
                    proj_abs,
                    proj_real,
                    home_abs,
                    home_real,
                    is_write=("write" in tool_name.lower() or "edit" in tool_name.lower() or "delete" in tool_name.lower()),
                )
                if red:
                    return (2, "", f"UCCS pc-guard BLOCKED (Red Zone): {red}")

        if agent_type in READONLY_SUBAGENTS and READONLY_MCP_MUTATION_RE.search(tool_name):
            return (
                2,
                "",
                f"UCCS pc-guard BLOCKED: read-only subagent '{agent_type}' cannot mutate via {tool_name}",
            )

        if tool_name.startswith("mcp__filesystem"):
            is_write = any(w in tool_name.lower() for w in ("write", "edit", "create", "move", "delete"))
            if is_write and agent_type in READONLY_SUBAGENTS:
                return (
                    2,
                    "",
                    f"UCCS pc-guard BLOCKED: read-only subagent '{agent_type}' cannot mutate via {tool_name}",
                )
            for key in ("path", "file_path", "source", "destination"):
                if key in tool_input and isinstance(tool_input[key], str):
                    if is_write and agent_type == "uccs-tester":
                        err = _check_tester_write(tool_input[key], proj_abs, proj_real, home_abs)
                        if err:
                            return (2, "", f"UCCS pc-guard BLOCKED: {err}")
                    code, out, err = _check_path_access(
                        tool_input[key],
                        is_write=is_write,
                        proj_abs=proj_abs,
                        proj_real=proj_real,
                        home_abs=home_abs,
                        home_real=home_real,
                        policy=policy,
                        strict=strict,
                    )
                    if code != 0 or out:
                        return (code, out, err)
            return (0, "", "")

        if policy["allow_gui"]:
            return (0, "", "")
        if strict:
            return (2, "", f"UCCS pc-guard BLOCKED: MCP/desktop tool {tool_name} requires allow_gui")
        return (0, _make_ask_json(f"Amber Zone — MCP/desktop tool `{tool_name}`"), "")

    # Known benign orchestration/web tools (guard WebSearch/WebFetch against file:// or vault leakage)
    if tool_name in SAFE_PASSTHROUGH_TOOLS:
        if tool_name in ("WebSearch", "WebFetch"):
            for val in _iter_strings(tool_input):
                if val.lower().startswith("file://") or BASH_VAULT_MENTION_RE.search(val):
                    return (2, "", f"UCCS pc-guard BLOCKED (Red Zone): {tool_name} references local/vault path")
        return (0, "", "")

    # Fail closed on unrecognized tools (S1)
    if strict:
        return (2, "", f"UCCS pc-guard BLOCKED: unrecognized tool {tool_name!r}")
    return (0, _make_ask_json(f"Unrecognized tool `{tool_name}` requires confirmation"), "")


def main(argv: list[str] | None = None) -> int:
    try:
        args = argv if argv is not None else sys.argv[1:]
        strict = "--strict" in args
        # Read raw bytes and strip a UTF-8 BOM: Windows PowerShell 5.1 prepends one
        # when piping a string to a native process (pc-guard.ps1 -> python).
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        code, stdout_text, stderr_text = evaluate_tool_call(
            payload,
            os.environ.get("CLAUDE_PROJECT_DIR"),
            os.environ.get("UCCS_PC_HOME") or os.path.expanduser("~"),
            strict=strict,
        )
        if stdout_text:
            sys.stdout.write(stdout_text + "\n")
        if stderr_text:
            sys.stderr.write(stderr_text + "\n")
        return code
    except Exception as exc:
        sys.stderr.write(f"UCCS pc-guard fail-closed: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
