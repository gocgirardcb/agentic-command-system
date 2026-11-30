#!/usr/bin/env python3
"""Fail-closed PreToolUse PC safety & 3-Zone guard for UCCS (Google Antigravity & CLI).

Supports two wire protocols automatically:
1. Google Antigravity (`hooks.json` camelCase JSON on stdin -> JSON `decision` on stdout):
   - `"allow"`     : Green Zone (workspace, `artifactDirectoryPath`, OS temp dirs, safe sandbox diagnostics, allowlisted Amber dirs/GUI)
   - `"ask"`       : Amber Zone (unlisted external read, `BypassSandbox: true`, `browser_*`/`mcp__*` without `allow_gui`, desktop app launch, unknown tools)
   - `"force_ask"` : Red Hard-Brakes (`sudo`/`gsudo`/Admin, services/tasks/registry/firewall/tunnels, out-of-cache recursive deletes, `git push`/`publish`/`reset --hard`)
   - `"deny"`      : Red Hard-Blocks (SSH/GPG/AWS/cloud keys, browser cookies/logins, OS keychains, `.env*` secrets, pipes/cradles/`-EncodedCommand`, upload exfiltration, bare `env` dumps, disk wipes, `.agents`/`GEMINI`/`pc-policy` self-tampering, `agent_type` fences, and fail-closed errors)
2. Direct CLI / Legacy `PreToolUse` (`tool_name` / `tool_input` -> `exit 0` / `ask` JSON / `exit 2`).

Usage:
    python3 pc-guard.py [--protocol antigravity|legacy] [--strict]
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import urllib.parse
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
        # Google Antigravity native orchestration & web research tools
        "search_web",
        "read_url_content",
        "invoke_subagent",
        "define_subagent",
        "manage_subagents",
        "send_message",
        "run_workflow",
        "manage_task",
        "schedule",
        "ask_question",
        "update_focus",
        "update_steps",
        "search_marketplace",
        "list_plugin_accounts",
        "swarm",
        "generate_image",
        # Legacy / cross-CLI orchestration tools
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

WEB_QUERY_TOOLS = frozenset({"search_web", "read_url_content", "WebSearch", "WebFetch"})

READ_FILE_TOOLS = frozenset(
    {"read_file", "view_file", "view_file_outline", "view_code_item", "Read", "NotebookRead"}
)
WRITE_FILE_TOOLS = frozenset(
    {
        "write_file",
        "edit_file",
        "replace_file_content",
        "multi_replace_file_content",
        "Write",
        "Edit",
        "MultiEdit",
        "NotebookEdit",
    }
)
SEARCH_TOOLS = frozenset({"grep_search", "find_by_name", "list_dir", "Glob", "Grep"})
SHELL_TOOLS = frozenset({"run_command", "Bash", "PowerShell"})

READONLY_SUBAGENTS = frozenset(
    {
        "uccs-security",
        "uccs-debugger",
        "uccs-done-check",
        "uccs-reviewer",
        "uccs-researcher",
        "uccs-planner",
        "uccs-mapper",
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
    + r"\.ssh|\.gnupg|\.config/age|\.aws|\.azure|\.config/gcloud|\.kube|"
    + r"\.docker/config\.json|\.npmrc|\.pypirc|\.netrc|\.git-credentials|"
    + r"\.cargo/credentials(\.toml)?|\.config/gh/hosts\.yml|\.config/gh|"
    + r"\.password-store|\.local/share/keyrings|Library/Keychains|"
    + r"Microsoft[/\\](Credentials|Vault|Protect)|"
    + r"Google[-/\\]Chrome|Brave-Browser|Microsoft[- /\\]Edge|\.mozilla[/\\]firefox|Firefox[/\\]Profiles|Library[/\\]Safari|"
    + r"/etc/shadow|/etc/gshadow|/etc/master\.passwd|/etc/sudoers|System32[/\\]config[/\\](SAM|SYSTEM|SECURITY)|"
    + r"\.bitcoin|\.ethereum|\.config/solana"
    + r")"
    + _DELIM_POST,
    re.IGNORECASE,
)
BASH_SELF_TAMPER_RE = re.compile(
    r"("
    r"\.agents[/\\](hooks|hooks\.json|plugins\.json|skills\.json|rules\.json|plugins[/\\][^/\\\s]+[/\\](hooks|hooks\.json|plugin\.json))|"
    r"\.gemini[/\\](config|settings|GEMINI\.md|antigravity-cli[/\\]settings)|"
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
    r"(?:^|[\s\"'=/\\;|&<>(){}\[\],:])\.?(?:env|gemini|agents|claude|settin|pc-pol|pc-gua)[a-z0-9_-]*~\d|"
    r"[\\/](?!HEAD~\d|main~\d|master~\d)[a-z0-9_.-]{1,6}~\d(?:\.[a-z0-9]{1,4})?(?=[\\/\s\"';|&<>)]|$)"
    r")",
    re.IGNORECASE,
)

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

READONLY_BASH_MUTATION_RE = re.compile(
    r"("
    r"(?:^|[;&|\n(`{])\s*(?:rm|rmdir|rd|del|erase|mv|cp|chmod|chown|touch|truncate|dd|mkdir|md|tee|ln|patch|"
    r"Remove-Item|ri|Move-Item|Copy-Item|Set-Content|Add-Content|Out-File|New-Item|Clear-Content|"
    r"Rename-Item|rni|ren|Set-Item|Tee-Object)\b|"
    r"\bsed\b[^\n;|&]*(?:\s-(?:[a-zA-Z]*i)\b|\s--in-place\b)|"
    r"\bperl\b[^\n;|&]*\s-[a-zA-Z]*i\b|"
    r"\bfind\b[^\n;|&]*\s-(?:delete|fprint|fprintf)\b|"
    r"\|\s*tee\b|"
    r"\bgit(?:\s+(?:-[Cc]\s+\S+|--git-dir(?:=\S+|\s+\S+)|--work-tree(?:=\S+|\s+\S+)|--no-pager|--bare))*"
    r"\s+(?:add|commit|push|pull|merge|rebase|reset|checkout|restore|clean|stash|tag|cherry-pick)\b|"
    r"\b(?:pip|pip3|npm|pnpm|yarn|bun|cargo|uv|poetry)\s+(?:install|add|remove|uninstall|update|publish)\b|"
    r"\bcurl\b[^\n;|&]*(?:\s-(?:[a-zA-Z]*[oO])\b|\s--output\b)|"
    r"\bwget\b[^\n;|&]*(?:\s-(?:[a-zA-Z]*[oO])\b|\s--output-document\b)|"
    r"\b(?:iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^\n;|&]*\s-OutFile\b|"
    r"(?<![0-9-=])(?:[012])?>>?(?![>&=])\s*(?!/dev/null\b|\$null\b|nul\b)\S"
    r")",
    re.IGNORECASE,
)

READONLY_MCP_MUTATION_RE = re.compile(
    r"(?:^|(?<=[^A-Za-z0-9])|(?<=[a-z0-9])(?=[A-Z]))"
    r"(?i:write|edit|create|delete|move|patch|mkdir|remove|rename|copy|append|save|put|rm|"
    r"replace|update|upsert|insert|unlink|rmdir|truncate|modify|drop|chmod|chown|symlink|push)"
    r"(?:(?=$|[^A-Za-z0-9])|(?<=[a-z])(?=[A-Z])|(?=[A-Z][a-z]))"
)

BASH_GUI_CLIP_RE = re.compile(
    r"\b(pbcopy|pbpaste|xclip|xsel|wl-copy|wl-paste|Get-Clipboard|Set-Clipboard|"
    r"screencapture|scrot|gnome-screenshot|grim|flameshot)\b",
    re.IGNORECASE,
)
BASH_APP_PROC_RE = re.compile(
    r"(^|[;&|]\s*)(open|xdg-open|Start-Process|kill|killall|pkill|taskkill|Stop-Process)\b",
    re.IGNORECASE,
)

SKILL_REL_PATH_RE = re.compile(r"^(\.agents|\.claude)/skills/[a-z0-9][a-z0-9-]*/.+")
TESTER_REL_PATH_RE = re.compile(
    r"^((.+/)?(tests?|__tests__)/.+|"
    r"(.+/)?(conftest\.py|test_[^/]+\.py|[^/]+_test\.(py|go|rs|rb)|[^/]+\.(test|spec)\.[a-z0-9]+))$",
    re.IGNORECASE,
)
TESTER_PROTECTED_RE = re.compile(
    r"((^|/)((GEMINI|CLAUDE)(\.local)?\.md|AGENTS\.md|\.(agents?|gemini|claude)|_agents?)(/|$)|^docs/uccs(/|$))",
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


def _strip_file_uri(raw: str) -> str:
    s = raw.strip()
    if s.lower().startswith("file://"):
        parsed = urllib.parse.urlparse(s)
        path = urllib.parse.unquote(parsed.path or "")
        if os.name == "nt" and re.match(r"^/[A-Za-z]:/", path):
            path = path[1:]
        return path
    return s


def _expand_vars(raw: str, home_dir: str) -> str:
    out = _strip_file_uri(raw)
    if out == "~":
        out = home_dir
    elif out.startswith("~/") or out.startswith("~\\"):
        out = os.path.join(home_dir, out[2:])
    out = out.replace("${HOME}", home_dir).replace("$HOME", home_dir)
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

    if not os.path.isabs(expanded) and proj_real:
        expanded = os.path.join(proj_real, expanded)
    abs_p = os.path.abspath(expanded)
    real_p = os.path.realpath(expanded)

    for cand in (abs_p, real_p):
        norm = _norm_slash(cand)
        low = norm.lower()
        base = os.path.basename(low.rstrip("/"))

        if (base == ".env" or base.startswith(".env.")) and base not in SAFE_ENV_TEMPLATES:
            return f"secret environment file ({base})"

        if OS_CREDENTIAL_FILES_RE.search(low):
            return f"OS credential file ({norm})"

        if is_write and OS_SYSTEM_WRITE_RE.search(low):
            return f"OS system directory write ({norm})"

        for h_root in (home_abs, home_real):
            if h_root and _is_under(cand, h_root):
                rel_h = _norm_slash(cand)[len(_norm_slash(h_root).rstrip("/")) :].lstrip("/")
                if HOME_RED_VAULT_RE.search(rel_h):
                    return f"Red-Zone user credential/profile vault (~/{rel_h})"
                if is_write and re.match(
                    r"^(\.gemini/(config|settings[^/]*|GEMINI\.md|antigravity-cli/settings[^/]*)|\.claude)(/|$)",
                    rel_h,
                    re.IGNORECASE,
                ):
                    return f"protected user configuration (~/{rel_h})"

        if ANY_USER_VAULT_RE.search(low):
            return f"Red-Zone user credential/profile vault ({norm})"

        for p_root in (proj_abs, proj_real):
            if p_root and _is_under(cand, p_root):
                rel_p = _norm_slash(cand)[len(_norm_slash(p_root).rstrip("/")) :].lstrip("/")
                if is_write and re.match(
                    r"^("
                    r"\.agents/(hooks|hooks\.json|plugins\.json|skills\.json|rules\.json|plugins/[^/]+/(hooks|hooks\.json|plugin\.json))|"
                    r"\.gemini|"
                    r"\.claude/(hooks|settings[^/]*)|"
                    r"\.git/(hooks|config[^/]*)|"
                    r"GEMINI\.local\.md|CLAUDE\.local\.md"
                    r")(/|$)",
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


def _resolve_policy_file(proj_real: str) -> str | None:
    candidates = (
        os.path.join(proj_real, ".agents", "hooks", "pc-policy.json"),
        os.path.join(proj_real, ".agents", "plugins", "uccs", "hooks", "pc-policy.json"),
        os.path.join(proj_real, ".claude", "hooks", "pc-policy.json"),
    )
    for cfg_path in candidates:
        if os.path.islink(cfg_path):
            raise ValueError("pc-policy.json cannot be a symlink")
        if os.path.exists(cfg_path):
            return cfg_path
    return None


def load_pc_policy(
    proj_real: str,
    proj_abs: str,
    home_abs: str,
    home_real: str,
) -> dict[str, Any]:
    cfg_path = _resolve_policy_file(proj_real)
    if cfg_path is None:
        return dict(DEFAULT_POLICY)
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


def _format_decision(
    decision: str,
    reason: str,
    *,
    antigravity: bool,
    strict: bool,
) -> tuple[int, str, str]:
    """Translate abstract decision ('allow'|'ask'|'force_ask'|'deny') into protocol wire output."""
    if strict and decision in ("ask", "force_ask"):
        decision = "deny"

    if antigravity:
        if decision == "allow":
            return (0, json.dumps({"decision": "allow"}), "")
        prefix = "UCCS Hard Brake: " if decision == "force_ask" else ("UCCS PC Guard: " if decision == "ask" else "")
        full_reason = reason if reason.startswith("UCCS ") else f"{prefix}{reason}"
        return (0, json.dumps({"decision": decision, "reason": full_reason}), "")

    # Legacy CLI wire format
    if decision == "allow":
        return (0, "", "")
    if decision in ("ask", "force_ask"):
        return (
            0,
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "ask",
                        "permissionDecisionReason": f"UCCS PC Guard: {reason}",
                    }
                }
            ),
            "",
        )
    return (2, "", reason)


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
        return "uccs-skill-builder may only write inside project .agents/skills/<name>/"
    if os.path.normcase(real_p) != os.path.normcase(abs_p) and not _is_under(abs_p, proj_real):
        return "symlink/junction indirection blocked in skill path"

    rel = _norm_slash(real_p)[len(_norm_slash(proj_real).rstrip("/")) :].lstrip("/")
    if not SKILL_REL_PATH_RE.fullmatch(rel) or ".." in rel.split("/"):
        return f"uccs-skill-builder write outside .agents/skills/<slug>/ is blocked ({rel})"

    is_junction = getattr(os.path, "isjunction", lambda _p: False)
    cur = proj_real
    for seg in rel.split("/"):
        cur = os.path.join(cur, seg)
        if os.path.islink(cur) or is_junction(cur):
            return f"symlink or junction inside skills directory is blocked ({rel})"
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
    artifact_real: str,
    policy: dict[str, Any],
) -> tuple[str, str]:
    red = check_red_zone_path(raw_path, proj_abs, proj_real, home_abs, home_real, is_write=is_write)
    if red:
        return ("deny", f"UCCS pc-guard BLOCKED (Red Zone): {red}")

    expanded = _expand_vars(raw_path, home_abs)
    if not os.path.isabs(expanded):
        expanded = os.path.join(proj_real, expanded)
    real_p = os.path.realpath(expanded)
    abs_p = os.path.abspath(expanded)

    # Green Zone: workspace files (both lexical and realpath must remain inside workspace)
    if (_is_under(abs_p, proj_abs) or _is_under(abs_p, proj_real)) and _is_under(real_p, proj_real):
        return ("allow", "")

    # Green Zone: Google Antigravity conversation artifact & scratch directory
    if artifact_real and _is_under(abs_p, artifact_real) and _is_under(real_p, artifact_real):
        return ("allow", "")

    # Green Zone: OS temporary directories (except user HOME if HOME resides inside /tmp)
    if not (home_real and _is_under(real_p, home_real)):
        for tr in _temp_roots():
            if _is_under(real_p, tr):
                return ("allow", "")

    # Amber Zone: check allow_write and allow_read
    for allowed_w in policy["allow_write"]:
        if _is_under(real_p, allowed_w):
            return ("allow", "")
    if not is_write:
        for allowed_r in policy["allow_read"]:
            if _is_under(real_p, allowed_r):
                return ("allow", "")

    posture = policy["unlisted_write"] if is_write else policy["unlisted_read"]
    verb = "write" if is_write else "read"
    subcmd = "allow-write" if is_write else "allow-read"
    if posture == "ask":
        return ("ask", f"Amber Zone {verb} outside workspace ({real_p}). Approve or allowlist via uccs.py pc-policy.")
    return (
        "deny",
        f"UCCS pc-guard BLOCKED: {verb} outside workspace ({real_p}) is not allowlisted. "
        f"User can grant access via: python3 tools/uccs.py pc-policy {subcmd} <dir>",
    )


def _is_safe_rm_rf(cmd: str, proj_real: str, home_real: str) -> bool:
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
    *,
    agent_type: str = "",
    bypass_sandbox: bool = False,
) -> tuple[str, str]:
    if not cmd or not cmd.strip():
        return ("deny", "UCCS pc-guard BLOCKED: empty shell command")

    if agent_type == "uccs-skill-builder":
        return ("deny", "UCCS pc-guard BLOCKED: uccs-skill-builder is not permitted to run shell commands")

    # 1. Red Hard-Blocks
    if BASH_PIPE_EXEC_RE.search(cmd):
        return ("deny", "UCCS pc-guard BLOCKED (Red Zone): remote script pipe, iex download cradle, or -EncodedCommand")
    if BASH_EXFIL_RE.search(cmd):
        return ("deny", "UCCS pc-guard BLOCKED (Red Zone): uploading/exfiltrating local files via curl/wget/iwr")
    if BASH_ENV_DUMP_RE.search(cmd):
        return (
            "deny",
            "UCCS pc-guard BLOCKED (Red Zone): full environment dump exposes secrets; query specific non-secret vars (e.g. echo $PATH)",
        )
    if BASH_DISK_WIPE_RE.search(cmd) or BASH_ROOT_HOME_RM_RE.search(cmd):
        return ("deny", "UCCS pc-guard BLOCKED (Red Zone): catastrophic disk or root/home wipe command")
    if BASH_VAULT_MENTION_RE.search(cmd):
        return ("deny", "UCCS pc-guard BLOCKED (Red Zone): command references a protected credential/browser/keychain vault")
    if BASH_SELF_TAMPER_RE.search(cmd):
        return (
            "deny",
            "UCCS pc-guard BLOCKED (Red Zone): command targets protected .agents/hooks, .gemini/config, .claude/hooks, .git/hooks, or pc-policy mutations",
        )
    if BASH_SHORTNAME_83_RE.search(cmd):
        return ("deny", "UCCS pc-guard BLOCKED (Red Zone): Windows 8.3 short-name alias in shell command")

    for m in BASH_DOTENV_TOKEN_RE.finditer(cmd):
        env_tok = m.group(1).lower()
        if env_tok not in SAFE_ENV_TEMPLATES:
            return ("deny", f"UCCS pc-guard BLOCKED (Red Zone): shell command accesses secret {env_tok} file")

    if agent_type in READONLY_SUBAGENTS and READONLY_BASH_MUTATION_RE.search(cmd):
        return ("deny", f"UCCS pc-guard BLOCKED: read-only subagent {agent_type!r} cannot run mutating shell commands")
    if agent_type == "uccs-tester" and TESTER_BASH_MUTATION_RE.search(cmd):
        return (
            "deny",
            "UCCS pc-guard BLOCKED: uccs-tester cannot run mutating git, package, or source-edit shell commands",
        )

    # 2. Red Hard-Brakes (`force_ask` in Antigravity, ignoring cached approvals)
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
        return ("force_ask", f"{brake_reason}: `{cmd[:120]}`")

    # 3. Amber Zone checks
    if BASH_GUI_CLIP_RE.search(cmd) and not policy["allow_gui"]:
        return ("ask", "Amber Zone — clipboard or screenshot access")

    if BASH_APP_PROC_RE.search(cmd) and not policy["allow_app_launch"]:
        return ("ask", "Amber Zone — desktop app launch or process termination")

    if bypass_sandbox:
        return ("ask", f"Amber Zone — BypassSandbox requested for `{cmd[:100]}`")

    return ("allow", "")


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


def _first_str(d: dict[str, Any], keys: tuple[str, ...]) -> str:
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def is_antigravity_payload(payload: Any, protocol_flag: str | None = None) -> bool:
    if protocol_flag == "antigravity":
        return True
    if protocol_flag == "legacy":
        return False
    if isinstance(payload, dict):
        return any(k in payload for k in ("toolCall", "workspacePaths", "hookEventName", "artifactDirectoryPath"))
    return False


def evaluate_tool_call(
    payload: Any,
    project_dir: str | None,
    home_dir: str | None = None,
    *,
    strict: bool = False,
    protocol: str | None = None,
) -> tuple[int, str, str]:
    agy = is_antigravity_payload(payload, protocol)
    if not isinstance(payload, dict):
        return _format_decision("deny", "UCCS pc-guard fail-closed: payload must be a JSON object", antigravity=agy, strict=strict)

    if "toolCall" in payload:
        tc = payload.get("toolCall")
        if not isinstance(tc, dict):
            return _format_decision("deny", "UCCS pc-guard fail-closed: toolCall must be an object", antigravity=agy, strict=strict)
        tool_name = str(tc.get("name") or "").strip()
        tool_input = tc.get("args")
    else:
        tool_name = str(payload.get("tool_name") or "").strip()
        tool_input = payload.get("tool_input")

    if not tool_name or not isinstance(tool_input, dict):
        return _format_decision("deny", "UCCS pc-guard fail-closed: missing tool name or args", antigravity=agy, strict=strict)

    agent_type = str(
        payload.get("agentType")
        or payload.get("agent_type")
        or os.environ.get("UCCS_AGENT_TYPE")
        or ""
    ).strip()

    proj_raw = ""
    ws_paths = payload.get("workspacePaths")
    if isinstance(ws_paths, list) and ws_paths and isinstance(ws_paths[0], str) and ws_paths[0].strip():
        proj_raw = _strip_file_uri(ws_paths[0])
    if not proj_raw and isinstance(payload.get("cwd"), str) and payload["cwd"].strip():
        proj_raw = _strip_file_uri(payload["cwd"])
    if not proj_raw:
        proj_raw = (project_dir or "").strip()

    if not proj_raw or not os.path.isabs(proj_raw):
        return _format_decision(
            "deny",
            "UCCS pc-guard fail-closed: workspace project directory must be set to an absolute path",
            antigravity=agy,
            strict=strict,
        )

    proj_abs = os.path.abspath(proj_raw)
    proj_real = os.path.realpath(proj_raw)
    h_raw = (home_dir or os.path.expanduser("~") or "").strip()
    home_abs = os.path.abspath(h_raw) if h_raw else ""
    home_real = os.path.realpath(h_raw) if h_raw else ""

    artifact_real = ""
    raw_art = payload.get("artifactDirectoryPath")
    if isinstance(raw_art, str) and raw_art.strip():
        clean_art = _strip_file_uri(raw_art)
        if os.path.isabs(clean_art) and not check_red_zone_path(
            clean_art, proj_abs, proj_real, home_abs, home_real, is_write=True
        ):
            artifact_real = os.path.realpath(clean_art)

    policy = load_pc_policy(proj_real, proj_abs, home_abs, home_real)

    def _evaluate_path_tool(raw_p: str, *, is_write: bool) -> tuple[str, str]:
        if is_write and agent_type in READONLY_SUBAGENTS:
            return (
                "deny",
                f"UCCS pc-guard BLOCKED: read-only subagent {agent_type!r} cannot call {tool_name}",
            )
        if is_write and agent_type == "uccs-skill-builder":
            err = _check_skill_builder_write(raw_p, proj_abs, proj_real, home_abs)
            if err:
                return ("deny", f"UCCS pc-guard BLOCKED: {err}")
        if is_write and agent_type == "uccs-tester":
            err = _check_tester_write(raw_p, proj_abs, proj_real, home_abs)
            if err:
                return ("deny", f"UCCS pc-guard BLOCKED: {err}")
        return _check_path_access(
            raw_p,
            is_write=is_write,
            proj_abs=proj_abs,
            proj_real=proj_real,
            home_abs=home_abs,
            home_real=home_real,
            artifact_real=artifact_real,
            policy=policy,
        )

    # 1. File read / write / edit tools
    if tool_name in READ_FILE_TOOLS or tool_name in WRITE_FILE_TOOLS:
        is_write = tool_name in WRITE_FILE_TOOLS
        if is_write and agent_type in READONLY_SUBAGENTS:
            return _format_decision(
                "deny",
                f"UCCS pc-guard BLOCKED: read-only subagent {agent_type!r} cannot call {tool_name}",
                antigravity=agy,
                strict=strict,
            )

        raw_path = _first_str(
            tool_input,
            ("Path", "TargetFile", "AbsolutePath", "File", "file_path", "notebook_path", "path"),
        )
        if not raw_path:
            return _format_decision(
                "deny", f"UCCS pc-guard fail-closed: empty path in {tool_name}", antigravity=agy, strict=strict
            )

        dec, reason = _evaluate_path_tool(raw_path, is_write=is_write)
        return _format_decision(dec, reason, antigravity=agy, strict=strict)

    # 2. Search / directory listing tools
    if tool_name in SEARCH_TOOLS:
        raw_path = _first_str(tool_input, ("SearchPath", "DirectoryPath", "Path", "path")) or proj_real
        pattern = _first_str(tool_input, ("Query", "Pattern", "pattern"))
        glob_val = tool_input.get("Includes") or tool_input.get("glob") or ""
        glob_list = glob_val if isinstance(glob_val, list) else [glob_val]
        for expr in [pattern, *(str(x) for x in glob_list if x)]:
            reason = _check_search_glob_or_pattern("pattern", expr)
            if reason:
                return _format_decision("deny", f"UCCS pc-guard BLOCKED (Red Zone): {reason}", antigravity=agy, strict=strict)
        dec, reason = _check_path_access(
            raw_path,
            is_write=False,
            proj_abs=proj_abs,
            proj_real=proj_real,
            home_abs=home_abs,
            home_real=home_real,
            artifact_real=artifact_real,
            policy=policy,
        )
        return _format_decision(dec, reason, antigravity=agy, strict=strict)

    # 3. Shell tools (`run_command`, `Bash`, `PowerShell`)
    if tool_name in SHELL_TOOLS:
        cmd = _first_str(tool_input, ("CommandLine", "command", "script"))
        bypass_sb = bool(tool_input.get("BypassSandbox") is True)
        dec, reason = _evaluate_shell(
            cmd,
            proj_real,
            home_real,
            policy,
            agent_type=agent_type,
            bypass_sandbox=bypass_sb,
        )
        return _format_decision(dec, reason, antigravity=agy, strict=strict)

    # 4. Browser & MCP desktop/filesystem tools
    if tool_name.startswith(("mcp__", "mcp_", "browser_")) or tool_name == "browser":
        is_mcp_tool = tool_name.startswith(("mcp__", "mcp_"))
        is_mcp_mutation = bool(READONLY_MCP_MUTATION_RE.search(tool_name))
        lower_tool = tool_name.lower()
        for val in _iter_strings(tool_input):
            if not val:
                continue
            if BASH_VAULT_MENTION_RE.search(val):
                return _format_decision(
                    "deny",
                    f"UCCS pc-guard BLOCKED (Red Zone): {tool_name} input references a credential vault",
                    antigravity=agy,
                    strict=strict,
                )
            for m in BASH_DOTENV_TOKEN_RE.finditer(val):
                env_tok = m.group(1).lower()
                if env_tok not in SAFE_ENV_TEMPLATES:
                    return _format_decision(
                        "deny",
                        f"UCCS pc-guard BLOCKED (Red Zone): {tool_name} input accesses secret {env_tok} file",
                        antigravity=agy,
                        strict=strict,
                    )
            is_single_line = "\n" not in val and "\r" not in val
            is_path_like = is_single_line and (
                val.startswith(("file://", "/", "~/", "~\\", "."))
                or val.lower().startswith("%userprofile%")
                or bool(re.match(r"^[A-Za-z]:[\\/]", val))
                or (
                    ("/" in val or "\\" in val)
                    and not re.match(r"^https?://", val, re.IGNORECASE)
                    and not re.search(r"\s:\s", val)
                )
            )
            if is_path_like and BASH_SHORTNAME_83_RE.search(val):
                return _format_decision(
                    "deny",
                    f"UCCS pc-guard BLOCKED (Red Zone): Windows 8.3 short-name alias in {tool_name}",
                    antigravity=agy,
                    strict=strict,
                )
            if is_mcp_mutation and (
                BASH_SELF_TAMPER_RE.search(val)
                or re.search(r"(?:^|[/\\])(?:GEMINI|CLAUDE)\.local\.md(?:$|[/\\])", val, re.IGNORECASE)
            ):
                return _format_decision(
                    "deny",
                    f"UCCS pc-guard BLOCKED (Red Zone): {tool_name} targets protected UCCS/Git control path",
                    antigravity=agy,
                    strict=strict,
                )
            if is_path_like:
                red = check_red_zone_path(
                    val,
                    proj_abs,
                    proj_real,
                    home_abs,
                    home_real,
                    is_write=is_mcp_mutation,
                )
                if red:
                    return _format_decision("deny", f"UCCS pc-guard BLOCKED (Red Zone): {red}", antigravity=agy, strict=strict)

        if is_mcp_tool and is_mcp_mutation and agent_type in READONLY_SUBAGENTS:
            return _format_decision(
                "deny",
                f"UCCS pc-guard BLOCKED: read-only subagent {agent_type!r} cannot mutate via {tool_name}",
                antigravity=agy,
                strict=strict,
            )

        if "filesystem" in lower_tool:
            extracted_paths: list[str] = []
            for key in ("path", "file_path", "filePath", "source", "destination", "target", "uri", "Path"):
                if key in tool_input:
                    raw_val = tool_input[key]
                    if not isinstance(raw_val, str) or not raw_val.strip():
                        return _format_decision(
                            "deny",
                            f"UCCS pc-guard fail-closed: invalid path value in {tool_name}.{key}",
                            antigravity=agy,
                            strict=strict,
                        )
                    extracted_paths.append(raw_val)
            for key in ("paths", "files", "sources", "targets"):
                if key in tool_input:
                    raw_list = tool_input[key]
                    if not isinstance(raw_list, list) or not raw_list:
                        return _format_decision(
                            "deny",
                            f"UCCS pc-guard fail-closed: invalid or empty path list in {tool_name}.{key}",
                            antigravity=agy,
                            strict=strict,
                        )
                    for item in raw_list:
                        if not isinstance(item, str) or not item.strip():
                            return _format_decision(
                                "deny",
                                f"UCCS pc-guard fail-closed: non-string path item in {tool_name}.{key}",
                                antigravity=agy,
                                strict=strict,
                            )
                        extracted_paths.append(item)
            if not extracted_paths:
                return _format_decision(
                    "deny",
                    f"UCCS pc-guard fail-closed: no path arguments found in {tool_name}",
                    antigravity=agy,
                    strict=strict,
                )

            pending_ask: tuple[str, str] | None = None
            for raw_p in extracted_paths:
                dec, reason = _evaluate_path_tool(raw_p, is_write=is_mcp_mutation)
                if dec == "deny":
                    return _format_decision("deny", reason, antigravity=agy, strict=strict)
                if dec == "ask" and pending_ask is None:
                    pending_ask = (dec, reason)
            if pending_ask is not None:
                return _format_decision(pending_ask[0], pending_ask[1], antigravity=agy, strict=strict)
            return _format_decision("allow", "", antigravity=agy, strict=strict)

        if policy["allow_gui"]:
            return _format_decision("allow", "", antigravity=agy, strict=strict)
        return _format_decision("ask", f"Amber Zone — GUI/Browser/MCP tool `{tool_name}`", antigravity=agy, strict=strict)

    # 5. Safe orchestration & web research tools
    if tool_name in SAFE_PASSTHROUGH_TOOLS:
        if tool_name in WEB_QUERY_TOOLS:
            for val in _iter_strings(tool_input):
                if val.lower().startswith("file://") or BASH_VAULT_MENTION_RE.search(val):
                    return _format_decision(
                        "deny",
                        f"UCCS pc-guard BLOCKED (Red Zone): {tool_name} references local/vault path",
                        antigravity=agy,
                        strict=strict,
                    )
        # Guard invoke_subagent(TypeName="browser") under Amber Zone unless allow_gui is enabled
        if tool_name == "invoke_subagent" and str(tool_input.get("TypeName") or "").strip() == "browser":
            if not policy["allow_gui"]:
                return _format_decision(
                    "ask",
                    "Amber Zone — delegating live browser UI interaction (`browser` subagent)",
                    antigravity=agy,
                    strict=strict,
                )
        return _format_decision("allow", "", antigravity=agy, strict=strict)

    # 6. Fail closed on unrecognized tools
    return _format_decision("ask", f"Unrecognized tool `{tool_name}` requires confirmation", antigravity=agy, strict=strict)


def _parse_cli_flags(argv: list[str]) -> tuple[bool, str | None]:
    strict = False
    protocol: str | None = None
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--strict":
            strict = True
        elif tok == "--protocol" and i + 1 < len(argv):
            protocol = argv[i + 1].strip().lower()
            i += 1
        elif tok.startswith("--protocol="):
            protocol = tok.split("=", 1)[1].strip().lower()
        i += 1
    return strict, protocol


def main(argv: list[str] | None = None) -> int:
    raw_args = argv if argv is not None else sys.argv[1:]
    strict, protocol = _parse_cli_flags(raw_args)
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        code, stdout_text, stderr_text = evaluate_tool_call(
            payload,
            os.environ.get("UCCS_PROJECT_DIR") or os.environ.get("CLAUDE_PROJECT_DIR"),
            os.environ.get("UCCS_PC_HOME") or os.path.expanduser("~"),
            strict=strict,
            protocol=protocol,
        )
        if stdout_text:
            sys.stdout.write(stdout_text + "\n")
        if stderr_text:
            sys.stderr.write(stderr_text + "\n")
        return code
    except Exception as exc:
        if protocol == "antigravity":
            sys.stdout.write(json.dumps({"decision": "deny", "reason": f"UCCS pc-guard fail-closed: {exc}"}) + "\n")
            return 0
        sys.stderr.write(f"UCCS pc-guard fail-closed: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
