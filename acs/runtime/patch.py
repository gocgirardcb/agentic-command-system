"""Aider-style SEARCH/REPLACE edit blocks: parser + applier (R-1.3, R-4.4, R-7.2, D-5).

Reimplements the Aider-AI/aider ``diff`` edit format (Apache-2.0) rather than importing aider::

    path/to/file.py
    <<<<<<< SEARCH
    old text
    =======
    new text
    >>>>>>> REPLACE

Matching order (mirrors aider's effective behaviour, RESEARCH §4.1): exact -> uniform-leading-whitespace
tolerant -> trimmed blank lines. Ambiguous matches are rejected. Failures return a "did you mean" hint so the
ReAct loop can self-correct. Empty SEARCH creates a new file (or appends). Writes never leave the worktree.
"""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

HEAD = re.compile(r"^\s*<{5,9} SEARCH\s*$")
DIVIDER = re.compile(r"^\s*={5,9}\s*$")
UPDATED = re.compile(r"^\s*>{5,9} REPLACE\s*$")
FENCE = re.compile(r"^\s*```")


@dataclass
class EditBlock:
    path: str
    search: str
    replace: str


@dataclass
class ApplyReport:
    applied: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


class PatchError(ValueError):
    pass


def _clean_filename(line: str) -> str:
    name = line.strip()
    name = name.strip("`*").rstrip(":").strip()
    if name.startswith("#"):
        name = name.lstrip("#").strip()
    return name


def parse_blocks(text: str) -> list[EditBlock]:
    lines = text.replace("\r\n", "\n").split("\n")
    blocks: list[EditBlock] = []
    current_path: str | None = None
    i = 0
    while i < len(lines):
        if HEAD.match(lines[i]):
            # filename = nearest preceding non-empty, non-fence line (aider allows carry-over)
            j = i - 1
            while j >= 0 and (not lines[j].strip() or FENCE.match(lines[j])):
                j -= 1
            if j >= 0 and not UPDATED.match(lines[j]):
                cand = _clean_filename(lines[j])
                if cand and " " not in cand:
                    current_path = cand
            if not current_path:
                raise PatchError("SEARCH block without a file path line before it")
            i += 1
            search: list[str] = []
            while i < len(lines) and not DIVIDER.match(lines[i]):
                search.append(lines[i])
                i += 1
            if i >= len(lines):
                raise PatchError(f"unterminated SEARCH block for {current_path} (missing =======)")
            i += 1
            replace: list[str] = []
            while i < len(lines) and not UPDATED.match(lines[i]):
                replace.append(lines[i])
                i += 1
            if i >= len(lines):
                raise PatchError(f"unterminated REPLACE block for {current_path} (missing >>>>>>> REPLACE)")
            blocks.append(EditBlock(current_path, _join(search), _join(replace)))
        i += 1
    return blocks


def _join(lines: list[str]) -> str:
    return "\n".join(lines) + ("\n" if lines else "")


def safe_path(root: Path, rel: str) -> Path:
    rel_norm = rel.replace("\\", "/")
    if rel_norm.startswith("/") or (len(rel_norm) > 1 and rel_norm[1] == ":") or rel_norm.startswith("~"):
        raise PatchError(f"absolute paths are not allowed: {rel}")
    parts = [p for p in rel_norm.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise PatchError(f"path escapes the worktree: {rel}")
    if parts and parts[0] in (".git", ".acs"):
        raise PatchError(f"refusing to edit ACS/Git internals: {rel}")
    target = (root / Path(*parts)).resolve() if parts else root.resolve()
    root_real = root.resolve()
    if os.path.commonpath([str(target), str(root_real)]) != str(root_real):
        raise PatchError(f"path resolves outside the worktree (symlink?): {rel}")
    return target


def _replace_exact(content: str, search: str, replace: str) -> str | None:
    count = content.count(search)
    if count == 1:
        return content.replace(search, replace, 1)
    if count > 1:
        raise PatchError("SEARCH text matches multiple locations; include more surrounding lines to disambiguate")
    return None


def _replace_ws_tolerant(content: str, search: str, replace: str) -> str | None:
    c_lines = content.split("\n")
    s_lines = search.rstrip("\n").split("\n")
    r_lines = replace.rstrip("\n").split("\n") if replace.strip("\n") else []
    if not any(s.strip() for s in s_lines):
        return None
    n = len(s_lines)
    hits: list[tuple[int, str]] = []
    for start in range(0, len(c_lines) - n + 1):
        window = c_lines[start : start + n]
        if all(w.strip() == s.strip() for w, s in zip(window, s_lines, strict=True)):
            prefixes = set()
            for w, s in zip(window, s_lines, strict=True):
                if not w.strip():
                    continue
                w_ind = w[: len(w) - len(w.lstrip())]
                s_ind = s[: len(s) - len(s.lstrip())]
                if not w_ind.endswith(s_ind):
                    prefixes.add(None)
                else:
                    prefixes.add(w_ind[: len(w_ind) - len(s_ind)])
            if len(prefixes) == 1 and None not in prefixes:
                hits.append((start, prefixes.pop()))
    if len(hits) > 1:
        raise PatchError("SEARCH text matches multiple locations (ignoring indentation); add more context")
    if not hits:
        return None
    start, extra = hits[0]
    new_block = [(extra + r if r.strip() else r) for r in r_lines]
    out = c_lines[:start] + new_block + c_lines[start + n :]
    return "\n".join(out)


def _hint(content: str, search: str) -> str:
    s_lines = search.rstrip("\n").split("\n")
    c_lines = content.split("\n")
    best, best_ratio = None, 0.0
    n = max(1, len(s_lines))
    for start in range(0, max(1, len(c_lines) - n + 1)):
        chunk = c_lines[start : start + n]
        ratio = difflib.SequenceMatcher(None, "\n".join(chunk), "\n".join(s_lines)).ratio()
        if ratio > best_ratio:
            best, best_ratio = chunk, ratio
    if best is not None and best_ratio >= 0.6:
        return "Did you mean to match these actual lines?\n" + "\n".join(best)
    return "No similar lines found; re-read the file before editing."


def apply_block(root: Path, block: EditBlock) -> str:
    path = safe_path(root, block.path)
    if not block.search.strip():
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        if existing and not existing.endswith("\n"):
            existing += "\n"
        path.write_text(existing + block.replace, encoding="utf-8")
        return block.path
    if not path.is_file():
        raise PatchError(f"{block.path} does not exist (use an empty SEARCH section to create a new file)")
    content = path.read_text(encoding="utf-8")
    for strategy in (
        lambda: _replace_exact(content, block.search, block.replace),
        lambda: _replace_ws_tolerant(content, block.search, block.replace),
        lambda: _replace_exact(content, block.search.strip("\n") + "\n", block.replace.strip("\n") + "\n")
        if block.search.strip("\n") != block.search
        else None,
    ):
        new = strategy()
        if new is not None:
            path.write_text(new, encoding="utf-8")
            return block.path
    if "..." in block.search:
        raise PatchError(f"SEARCH block for {block.path} uses '...' elision; quote the exact lines instead")
    raise PatchError(f"SEARCH block did not match {block.path} exactly.\n{_hint(content, block.search)}")


def apply_edits(root: Path, text: str) -> ApplyReport:
    report = ApplyReport()
    try:
        blocks = parse_blocks(text)
    except PatchError as exc:
        report.errors.append(str(exc))
        return report
    if not blocks:
        report.errors.append("no SEARCH/REPLACE blocks found in edit text")
        return report
    for blk in blocks:
        try:
            applied = apply_block(root, blk)
            if applied not in report.applied:
                report.applied.append(applied)
        except PatchError as exc:
            report.errors.append(str(exc))
    return report
