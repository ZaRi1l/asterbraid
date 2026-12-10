#!/usr/bin/env python3
"""Mod regression with the pinned Claude Code (decision D-16): validate and test the dashboard Mod.

Same steps as the original CI job `mod`: `claude plugin validate <MOD>` then `claude plugin test <MOD>`,
with auto-update and non-essential traffic off. Neither command calls a model.

The executable is $ASTERBRAID_MOD_CLAUDE (absolute path) if set, else the pinned install
  Windows: %LOCALAPPDATA%\\asterbraid-tools\\claude-code-2.1.331\\node_modules\\.bin\\claude.cmd
  POSIX:   $HOME/.local/share/asterbraid-tools/claude-code-2.1.331/node_modules/.bin/claude
The `claude` on PATH is never used.

Exit: 0 both passed, 1 either failed, 2 with a "SUITE BLOCKED: ..." line when the pinned Claude Code is
missing or reports another version. Standard library only.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

PINNED = "2.1.331"
MOD = "asterbraid/.claude/skills/asterbraid-dashboard"
ROOT = Path(__file__).resolve().parent.parent
EXE_ENV = "ASTERBRAID_MOD_CLAUDE"
ENV = {"DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
VERSION = re.compile(r"(?<![\d.])" + re.escape(PINNED) + r"(?![\d.])")


def default_exe() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "asterbraid-tools" / f"claude-code-{PINNED}" / "node_modules" / ".bin" / "claude.cmd"
    return Path.home() / ".local/share/asterbraid-tools" / f"claude-code-{PINNED}" / "node_modules/.bin/claude"


def claude_exe() -> Path:
    value = os.environ.get(EXE_ENV)
    return Path(value) if value else default_exe()


def call(exe: Path, *args: str) -> tuple:
    proc = subprocess.run([str(exe), *args], cwd=str(ROOT), env={**os.environ, **ENV}, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return proc.returncode, proc.stdout.decode("utf-8", errors="replace")


def echo(text: str) -> None:
    sys.stdout.write(text if text.endswith("\n") or not text else text + "\n")
    sys.stdout.flush()


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    exe = claude_exe()
    if not exe.is_file():
        print(f"SUITE BLOCKED: pinned Claude Code {PINNED} not found at {exe}", flush=True)
        return 2
    try:
        code, out = call(exe, "--version")
    except OSError as e:
        print(f"SUITE BLOCKED: pinned Claude Code {PINNED} cannot start at {exe}: {e}", flush=True)
        return 2
    first = out.strip().splitlines()[0] if out.strip() else ""
    if code != 0 or not VERSION.search(out):
        print(f"SUITE BLOCKED: Claude Code version drift: {first}", flush=True)
        return 2
    print(f"claude: {exe} ({first})", flush=True)
    result = 0
    for step in ("validate", "test"):
        print(f"$ claude plugin {step} {MOD}", flush=True)
        code, out = call(exe, "plugin", step, MOD)
        echo(out)
        print(f"claude plugin {step}: exit={code}", flush=True)
        if code != 0:
            result = 1
    return result


if __name__ == "__main__":
    sys.exit(main())
