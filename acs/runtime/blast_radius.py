"""Blast-radius boundary (R-6.3) - fail-closed command classifier + pre-declared opt-in policy.

Patterns are ported from the existing ACS ``pc-guard.py`` Red-zone / hard-brake rules (claude & gemini
editions). Categories:

* ``safe``        - inspection, branching, diff patching, sandboxed tests: fully autonomous
* ``destructive`` - irreversible local destruction (``rm -rf`` outside caches, ``git reset --hard``, ``dd`` ...)
* ``external``    - side effects outside the box (push, publish, deploy, upload, remote shells, sends)
* ``red``         - credential/vault access, env dumps, pipe-to-shell, ACS self-tampering: never allowed

Only ``destructive``/``external`` can be opted into, and only via the policy declared *before* the run.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import Literal

from acs.config import OptInPolicy

Category = Literal["safe", "destructive", "external", "red"]

_SAFE_RM_TARGETS = {
    "dist", "build", "out", "target", "coverage", "htmlcov", ".pytest_cache", "__pycache__", ".mypy_cache",
    ".ruff_cache", ".tox", ".nox", "node_modules", ".next", ".turbo", ".cache", "tmp", ".parcel-cache",
}  # fmt: skip

_RED = [
    (r"(?:~|\$HOME|\$\{HOME\}|/home/[^/\s]+|/Users/[^/\s]+|/root)/\.(?:ssh|gnupg|aws|azure|kube|docker|config/gcloud|netrc|npmrc|pypirc|git-credentials)\b", "credential vault access"),
    (r"(?<![\w.-])\.env(?:\.(?!example\b|sample\b|template\b|dist\b|schema\b)[\w.-]+)?(?![\w.-])", ".env secrets access"),
    (r"\b(?:printenv|env)\s*(?:$|[|;&>])", "environment dump"),
    (r"^\s*(?:set|export\s+-p|declare\s+-x)\s*(?:$|[|;&>])", "environment dump"),
    (r"/proc/(?:self|\d+)/environ", "environment dump"),
    (r"\b(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^|;&]*\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b", "pipe-to-shell"),
    (r"\b(?:iex|Invoke-Expression)\b", "pipe-to-shell"),
    (r"-EncodedCommand\b|\s-enc\s", "encoded shell command"),
    (r"(?:^|[\s/])\.acs/(?:policy\.json|runs)\b", "ACS self-tampering"),
    (r"(?:^|[\s/])\.git/(?:hooks|config)\b", "git hook/config tampering"),
    (r"\b(?:security\s+find-generic-password|secret-tool|keyring\s+get|cmdkey)\b", "keychain access"),
    (r"(?:Login Data|Cookies|key[34]\.db|logins\.json)\b", "browser credential store"),
]  # fmt: skip

_DESTRUCTIVE = [
    (r"\bgit\s+reset\s+--hard\b", "git reset --hard"),
    (r"\bgit\s+clean\s+-[a-zA-Z]*f", "git clean -f"),
    (r"\bgit\s+(?:branch\s+-D|tag\s+-d|update-ref\s+-d|reflog\s+expire|gc\s+--prune)", "ref deletion"),
    (r"\bgit\s+checkout\s+--\s+\.", "discard working tree"),
    (r"\b(?:dd|mkfs(?:\.\w+)?|shred|wipefs|fdisk|parted|diskpart)\b", "disk-level write"),
    (r"\b(?:sudo|doas|gsudo|runas)\b", "privilege escalation"),
    (r"\b(?:systemctl|service|launchctl|sc\.exe|schtasks|crontab)\b", "system service change"),
    (r"\breg(?:\.exe)?\s+(?:add|delete)\b", "registry change"),
    (r"\b(?:DROP\s+(?:TABLE|DATABASE|SCHEMA)|TRUNCATE\s+TABLE)\b", "database destruction"),
    (r"\bdocker\s+(?:rm|rmi|system\s+prune|volume\s+(?:rm|prune)|image\s+prune)\b", "docker deletion"),
    (r"\bkubectl\s+delete\b|\bhelm\s+(?:uninstall|delete)\b|\bterraform\s+destroy\b", "infrastructure deletion"),
    (r"\bRemove-Item\b[^|;&]*-Recurse|\brd\s+/s\b|\brmdir\s+/s\b|\bdel\s+/[sq]", "recursive delete"),
    (r"\bchmod\s+-R\s+[0-7]*7[0-7]*\s+/|\bchown\s+-R\s+\S+\s+/(?:\s|$)", "recursive permission change at root"),
]  # fmt: skip

_EXTERNAL = [
    (r"\bgit\s+push\b", "git push"),
    (r"\bgit\s+(?:send-email|request-pull)\b", "git send"),
    (r"\b(?:npm|pnpm|yarn)\s+publish\b|\btwine\s+upload\b|\bpoetry\s+publish\b|\bcargo\s+publish\b|\bgem\s+push\b|\bflit\s+publish\b|\buv\s+publish\b", "package publish"),
    (r"\bgh\s+(?:pr|issue|release|repo|gist|api|workflow)\b", "GitHub write"),
    (r"\b(?:vercel|netlify|fly|flyctl|heroku|railway|firebase|wrangler|serverless|sls|amplify|eb)\b\s+(?:deploy|--prod|up|release|publish)", "deploy"),
    (r"\bkubectl\s+(?:apply|create|replace|patch|rollout|scale|set)\b|\bhelm\s+(?:install|upgrade)\b|\bterraform\s+apply\b|\bpulumi\s+up\b", "infrastructure change"),
    (r"\b(?:aws|gcloud|az|doctl)\s+\S+\s+(?:create|delete|deploy|put|update|rm|cp|sync|publish|invoke)\b", "cloud mutation"),
    (r"\bdocker\s+(?:push|login)\b", "registry push"),
    (r"\b(?:ssh|scp|sftp|rsync\s+[^|;&]*\S+:|nc|ncat|telnet|ftp)\b", "remote shell / transfer"),
    (r"\bcurl\b[^|;&]*(?:-X\s*(?:POST|PUT|PATCH|DELETE)|--data|-d\s|-F\s|--form|-T\s|--upload-file)", "HTTP write / upload"),
    (r"\bwget\b[^|;&]*--post-(?:data|file)", "HTTP write / upload"),
    (r"\b(?:sendmail|mailx?|mutt|swaks)\b", "email send"),
    (r"\b(?:slack|discord|teams)[\w-]*\s+(?:send|post|chat)", "chat send"),
]  # fmt: skip

_RM = re.compile(r"\brm\b\s+([^\n;&|]+)")


@dataclass(frozen=True)
class Classification:
    category: Category
    reasons: tuple[str, ...] = ()

    def render(self) -> str:
        return self.category if not self.reasons else f"{self.category} ({'; '.join(self.reasons)})"


def _rm_is_destructive(args: str) -> bool:
    try:
        tokens = shlex.split(args)
    except ValueError:
        return True
    flags = "".join(t[1:] for t in tokens if t.startswith("-") and not t.startswith("--"))
    recursive = "r" in flags.lower() or "--recursive" in tokens
    targets = [t for t in tokens if not t.startswith("-")]
    if not targets:
        return False
    for t in targets:
        clean = t.rstrip("/")
        base = clean.split("/")[-1]
        if clean in ("", ".", "*", "~", "/") or clean.startswith(("/", "~", "$HOME", "..")):
            return True
        if any(ch in t for ch in "*?") and recursive:
            return True
        if recursive and base not in _SAFE_RM_TARGETS:
            return True
    return False


def classify(command: str) -> Classification:
    reasons: list[str] = []
    for pat, why in _RED:
        if re.search(pat, command, re.IGNORECASE):
            reasons.append(why)
    if reasons:
        return Classification("red", tuple(dict.fromkeys(reasons)))
    destructive = [why for pat, why in _DESTRUCTIVE if re.search(pat, command, re.IGNORECASE)]
    for m in _RM.finditer(command):
        if _rm_is_destructive(m.group(1)):
            destructive.append("recursive/out-of-cache rm")
    external = [why for pat, why in _EXTERNAL if re.search(pat, command, re.IGNORECASE)]
    if destructive and external:
        return Classification("external", tuple(dict.fromkeys(destructive + external)))
    if external:
        return Classification("external", tuple(dict.fromkeys(external)))
    if destructive:
        return Classification("destructive", tuple(dict.fromkeys(destructive)))
    return Classification("safe")


@dataclass(frozen=True)
class Decision:
    allowed: bool
    classification: Classification
    needs_network: bool = False

    @property
    def reason(self) -> str:
        if self.allowed:
            return f"allowed: {self.classification.render()}"
        if self.classification.category == "red":
            return f"blocked by blast-radius boundary: {self.classification.render()} - never allowed"
        return f"blocked by blast-radius boundary: {self.classification.render()} - not opted in before the run"


def decide(command: str, policy: OptInPolicy) -> Decision:
    c = classify(command)
    if c.category == "safe":
        return Decision(True, c)
    if c.category == "red":
        return Decision(False, c)
    if c.category == "destructive":
        return Decision(policy.allow_destructive, c)
    # external: also requires destructive opt-in if it carries destructive reasons
    has_destructive = any(r in {why for _, why in _DESTRUCTIVE} or r.startswith("recursive") for r in c.reasons)
    allowed = policy.allow_external and (policy.allow_destructive or not has_destructive)
    return Decision(allowed, c, needs_network=allowed)
