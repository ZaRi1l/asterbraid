#!/usr/bin/env python3
"""Project-local `ab-tui` / `ab-tui.cmd` launcher installer (stdlib-only, Python 3.8+)."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from integrations.runtime import git_exclude  # noqa: E402

TUI_SCRIPT = HERE / "tui.py"
CMD_NAME = "ab-tui.cmd"
SH_NAME = "ab-tui"
EXCLUDE_BEGIN = "# asterbraid-tui begin (launcher.py가 관리한다)"
EXCLUDE_END = "# asterbraid-tui end"
EXCLUDE_BLOCK = f"{EXCLUDE_BEGIN}\n/{CMD_NAME}\n/{SH_NAME}\n{EXCLUDE_END}\n".encode("utf-8")


def cmd_bytes(tui_py: Path) -> bytes:
    path_str = str(tui_py.resolve())
    return (
        "@echo off\r\n"
        "@chcp 65001 >nul\r\n"
        f'uv run --no-project --offline python "{path_str}" --project "%~dp0." %*\r\n'
    ).encode("utf-8")


def sh_bytes(tui_py: Path) -> bytes:
    path_str = str(tui_py.resolve()).replace("'", "'\"'\"'")
    return (
        "#!/bin/sh\n"
        'DIR="$(cd "$(dirname "$0")" && pwd)"\n'
        f"exec uv run --no-project --offline python '{path_str}' --project \"$DIR\" \"$@\"\n"
    ).encode("utf-8")


def _git_common(target: Path) -> Path:
    p = subprocess.run(
        ["git", "-C", str(target), "rev-parse", "--git-common-dir"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
    )
    if p.returncode != 0:
        raise RuntimeError(f"Git 저장소가 아니다: {target}")
    c = Path(p.stdout.strip())
    return c if c.is_absolute() else (target / c).resolve()


def install(target: Path) -> dict:
    target = Path(target).resolve()
    common = _git_common(target)
    cmd_path = target / CMD_NAME
    sh_path = target / SH_NAME
    for p in (cmd_path, sh_path):
        if git_exclude.is_link(p):
            raise RuntimeError(f"심볼릭 링크는 덮어쓰지 않는다: {p}")
    cmd_path.write_bytes(cmd_bytes(TUI_SCRIPT))
    sh_path.write_bytes(sh_bytes(TUI_SCRIPT))
    if os.name != "nt":
        sh_path.chmod(0o755)
    excl = common / "info" / "exclude"
    excl.parent.mkdir(parents=True, exist_ok=True)
    cur = excl.read_bytes() if excl.is_file() else b""
    excl.write_bytes(git_exclude.with_block(cur, EXCLUDE_BEGIN, EXCLUDE_END, EXCLUDE_BLOCK))
    return {"installed": [CMD_NAME, SH_NAME], "target": str(target)}


def uninstall(target: Path) -> dict:
    target = Path(target).resolve()
    common = _git_common(target)
    removed = []
    for name in (CMD_NAME, SH_NAME):
        p = target / name
        if p.is_file() and not git_exclude.is_link(p):
            p.unlink()
            removed.append(name)
    excl = common / "info" / "exclude"
    if excl.is_file():
        excl.write_bytes(git_exclude.without_block(excl.read_bytes(), EXCLUDE_BEGIN, EXCLUDE_END))
    return {"removed": removed, "target": str(target)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Install or remove project-local ab-tui launcher")
    ap.add_argument("action", choices=["install", "uninstall"])
    ap.add_argument("--target", required=True)
    args = ap.parse_args(argv)
    try:
        res = install(Path(args.target)) if args.action == "install" else uninstall(Path(args.target))
    except Exception as e:
        print(f"[ab-tui] 거부: {e}", file=sys.stderr)
        return 2
    print(f"[ab-tui] {args.action} 완료: {res['target']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
