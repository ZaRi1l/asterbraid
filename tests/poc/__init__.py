"""M0 PoC (design docs/asterbraid/design/2026-12-10-1213-M0-STRATEGY.md section 7).

Importing this package (which unittest discovery does for tests/poc/test_*.py) installs a guard on
subprocess.Popen: starting `paseo`, `claude`, `codex` or `agy` (directly or through a shell launcher
such as `cmd /c`) raises ProviderSpawnBlocked and is recorded in SPAWN_VIOLATIONS. Limit: programs
that start a provider by other means (for example `python -c` code) are not inspected. The default test suite must never start a real provider or daemon;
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


# shells that run another program named in their arguments (`cmd /c codex ...`)
SHELL_LAUNCHERS = ("cmd", "powershell", "pwsh", "sh", "bash", "wsl", "start")


def _tokens(args) -> list[str]:
    if isinstance(args, (str, bytes)):
        text = args.decode() if isinstance(args, bytes) else args
        return text.split()
    out = []
    for a in list(args):
        a = os.fspath(a)
        out.append(a.decode() if isinstance(a, bytes) else a)
    return out


def _base(token: str) -> str:
    base = os.path.basename(token.strip("\"'&;|()")).lower()
    for ext in (".exe", ".cmd", ".bat", ".ps1"):
        if base.endswith(ext):
            base = base[: -len(ext)]
    return base


def _program_name(args) -> str:
    """The provider program the call would start: argv[0], or for a shell launcher the first
    provider name among its arguments (each argument is also split on spaces)."""
    tokens = _tokens(args)
    first = _base(tokens[0]) if tokens else ""
    if first in SHELL_LAUNCHERS:
        for t in tokens[1:]:
            for word in t.split():
                if _base(word) in BLOCKED_EXECUTABLES:
                    return _base(word)
    return first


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
