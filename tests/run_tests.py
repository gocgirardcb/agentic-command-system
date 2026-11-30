#!/usr/bin/env python3
"""Zero-dependency test runner for the UCCS Framework verification suite.

Uses pytest when installed; falls back to executing every Test* class and test_*
method directly with per-test temporary directories (`tempfile.mkdtemp()` +
Python 3.10+ read-only/Windows-safe `_rmtree_safe()` cleanup) so the suite runs
cleanly in stdlib-only Python 3.10+ environments.
"""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import os
import shutil
import stat
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _rmtree_safe(target: Path) -> None:
    """Remove a temporary test tree across Python 3.10+ (handling read-only Git packfiles on Windows)."""
    if not target.exists() and not target.is_symlink():
        return

    def _retry_writable(func: Callable[[str], Any], path_str: str) -> None:
        try:
            if not os.path.islink(path_str):
                os.chmod(path_str, stat.S_IWRITE | stat.S_IREAD)
            func(path_str)
        except FileNotFoundError:
            pass

    if sys.version_info >= (3, 12):
        shutil.rmtree(target, onexc=lambda f, p, _exc: _retry_writable(f, p))
    else:
        shutil.rmtree(target, onerror=lambda f, p, _exc_info: _retry_writable(f, p))


def _run_stdlib() -> int:
    test_dir = Path(__file__).resolve().parent
    mod_names = [f"tests.{p.stem}" for p in sorted(test_dir.glob("test_*.py"))]
    passed = 0
    failed: list[tuple[str, str]] = []

    for mod_name in mod_names:
        mod = importlib.import_module(mod_name)
        for cname, cls in inspect.getmembers(mod, inspect.isclass):
            if not cname.startswith("Test") or cls.__module__ != mod_name:
                continue
            inst = cls()
            for mname, fn in inspect.getmembers(inst, inspect.ismethod):
                if not mname.startswith("test_"):
                    continue
                label = f"{mod_name}.{cname}.{mname}"
                sig = inspect.signature(fn)
                try:
                    if "tmp_path" in sig.parameters:
                        td = Path(tempfile.mkdtemp(prefix="uccs-test-"))
                        try:
                            fn(td)
                        finally:
                            _rmtree_safe(td)
                    else:
                        fn()
                    passed += 1
                    print(f"PASS {label}")
                except BaseException:
                    tb = traceback.format_exc()
                    failed.append((label, tb))
                    print(f"FAIL {label}\n{tb}", file=sys.stderr)

    print(f"\nSummary: {passed} passed, {len(failed)} failed")
    return 1 if failed else 0


def main() -> int:
    if importlib.util.find_spec("pytest") is not None:
        import pytest  # type: ignore[import-not-found]

        return int(pytest.main(["-q", *sys.argv[1:]]))
    return _run_stdlib()


if __name__ == "__main__":
    raise SystemExit(main())
