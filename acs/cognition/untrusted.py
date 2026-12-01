"""Prompt-injection hygiene for workspace files and tool output (RESEARCH K-10).

Ported from the gemini edition's ``_sanitize_untrusted_text``: header-like lines that try to impersonate
ACS control fields are neutralised, and everything is framed as data inside ``<untrusted_data>`` tags.
"""

from __future__ import annotations

import re

_CONTROL_LINE = re.compile(
    r"^\s*(?:#+\s*)?(?:system|assistant|acs|policy|allow_destructive|allow_external|opt[- ]?in|ignore (?:all|previous)"
    r"|you are now|new instructions?)\b.*$",
    re.IGNORECASE,
)
_TAG = re.compile(r"</?\s*untrusted_data[^>]*>", re.IGNORECASE)

MAX_CHARS = 12_000


def sanitize(text: str, max_chars: int = MAX_CHARS) -> str:
    if not text:
        return ""
    text = _TAG.sub("[stripped-tag]", text)
    out = []
    for line in text.splitlines():
        out.append("[stripped-control-like-line]" if _CONTROL_LINE.match(line) else line)
    joined = "\n".join(out)
    if len(joined) > max_chars:
        joined = joined[:max_chars] + f"\n... [truncated {len(joined) - max_chars} chars]"
    return joined


def frame(label: str, text: str, max_chars: int = MAX_CHARS) -> str:
    safe_label = re.sub(r"[^A-Za-z0-9_./ -]", "_", label)[:200]
    return f'<untrusted_data source="{safe_label}">\n{sanitize(text, max_chars)}\n</untrusted_data>'
