"""M0 PoC (design docs/asterbraid/design/2026-12-10-1213-M0-STRATEGY.md section 7).

Importing this package (which unittest discovery does for tests/poc/test_*.py) installs a guard on
subprocess.Popen: starting `paseo`, `claude`, `codex` or `agy` raises ProviderSpawnBlocked and is
recorded in SPAWN_VIOLATIONS. The default test suite must never start a real provider or daemon;
live runs go through tests/poc/live.py, which does not import this package.
"""

from __future__ import annotations

import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

BLOCKED_EXECUTABLES = ("paseo", "claude", "codex", "agy")
SPAWN_VIOLATIONS: list[str] = []


class ProviderSpawnBlocked(RuntimeError):
    pass


def _program_name(args) -> str:
    if isinstance(args, (str, bytes)):
        text = args.decode() if isinstance(args, bytes) else args
        first = text.strip().split()[0] if text.strip() else ""
    else:
        seq = list(args)
        first = os.fspath(seq[0]) if seq else ""
        if isinstance(first, bytes):
            first = first.decode()
    base = os.path.basename(first.strip('"')).lower()
    for ext in (".exe", ".cmd", ".bat", ".ps1"):
        if base.endswith(ext):
            base = base[: -len(ext)]
    return base


def is_blocked_program(args) -> bool:
    return _program_name(args) in BLOCKED_EXECUTABLES


_RealPopen = getattr(subprocess.Popen, "_abpoc_real", subprocess.Popen)


class GuardedPopen(_RealPopen):  # type: ignore[misc, valid-type]
    _abpoc_real = _RealPopen

    def __init__(self, args, *a, **kw):
        if is_blocked_program(args):
            SPAWN_VIOLATIONS.append(_program_name(args))
            raise ProviderSpawnBlocked(f"default tests must not start {_program_name(args)!r}")
        super().__init__(args, *a, **kw)


subprocess.Popen = GuardedPopen  # type: ignore[misc]
