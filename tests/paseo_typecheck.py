#!/usr/bin/env python3
"""Paseo bridge typecheck gate (M2-DESIGN section 13, M-3 / R-8). Not a tests/suites.json suite.

  python tests/paseo_typecheck.py install            people (manager/user) only: npm ci into the tool folder
  python tests/paseo_typecheck.py check [--root DIR] tsc --noEmit for integrations/paseo of a checkout

node_modules is ignored by git, so no worktree has it. tsc lives in a fixed folder outside the repository:
  <devtools>/paseo-typecheck-<lockSha8>/node_modules/typescript/bin/tsc
  <devtools>  win32: <LocalAppData>\\AsterBraid\\devtools, LocalAppData = the user shell folder registry value
                     with %USERPROFILE% taken from the process token (GetUserProfileDirectoryW)
              POSIX: <passwd home>/.local/state/asterbraid/devtools
  No environment variable is read for this path and no argument changes it (section 14.1.1 rule).
  SHGetKnownFolderPath itself is not used: it expands %USERPROFILE% from the process environment. lockSha8 = first 8 hex of sha256(tests/paseo-typecheck/package-lock.json bytes
  with CRLF read as LF, so a checkout with core.autocrlf gives the same folder); a new lock gives a new folder.

check results (one line, last):
  TYPECHECK PASS     exit 0  tsc exited 0
  TYPECHECK FAIL     exit 1  tsc reported errors, or path B packages are in the lock without an approval record
  TYPECHECK BLOCKED  exit 2  tool not installed, node missing, tsc could not run (never counted as PASS)

Path A (default): typescript only; Node and host (@getpaseo/plugin, zod) types are hand-written in
tests/paseo-typecheck/ambient.d.ts. Path B (@types/node, @getpaseo/plugin, zod in the lock) is allowed only
when tests/paseo-typecheck/README has a line "path-B-approval: <ID>" (a sched decision ID such as D-41, or a
requirements document under docs/asterbraid/requirements/ that holds the user's answer).
Python 3.8, standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REL = Path("tests") / "paseo-typecheck"
PATH_B_PACKAGES = ("@types/node", "@getpaseo/plugin", "zod")
APPROVAL = re.compile(r"^path-B-approval:\s*(D-\d+|docs/asterbraid/requirements/\S+\.md)\s*$", re.M)
TSC_TIMEOUT_S = 600
NPM_TIMEOUT_S = 900
CODES = {"PASS": 0, "FAIL": 1, "BLOCKED": 2}
NOT_INSTALLED = "도구 미설치: tests/paseo_typecheck.py install"


class GateError(Exception):
    pass


def _profile_dir() -> str:
    """The current user's profile folder from the process token (registry ProfileList, not USERPROFILE)."""
    import ctypes
    from ctypes import wintypes

    kernel32, advapi32, userenv = ctypes.windll.kernel32, ctypes.windll.advapi32, ctypes.windll.userenv
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    userenv.GetUserProfileDirectoryW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise GateError("OpenProcessToken failed")
    try:
        size = wintypes.DWORD(0)
        userenv.GetUserProfileDirectoryW(token, None, ctypes.byref(size))
        buf = ctypes.create_unicode_buffer(max(size.value, 1))
        if not userenv.GetUserProfileDirectoryW(token, buf, ctypes.byref(size)) or not buf.value:
            raise GateError("GetUserProfileDirectoryW failed")
        return buf.value
    finally:
        kernel32.CloseHandle(token)


def _local_app_data() -> Path:
    """FOLDERID_LocalAppData without the process environment.

    SHGetKnownFolderPath expands the registry value %USERPROFILE%\\AppData\\Local with the process
    environment (a changed USERPROFILE gives another folder or an error), so this reads the same user
    shell folder registry value and expands %USERPROFILE% with the token's profile folder."""
    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            raw, _kind = winreg.QueryValueEx(key, "Local AppData")
    except OSError:
        raw = r"%USERPROFILE%\AppData\Local"
    if not isinstance(raw, str) or not raw:
        raise GateError("Local AppData registry value is not a string")
    value = re.sub(r"(?i)%USERPROFILE%", lambda _m: _profile_dir(), raw)
    if "%" in value:
        raise GateError(f"Local AppData uses another environment variable: {raw}")
    return Path(value)


def devtools_root(_base: Path | None = None) -> Path:
    """<devtools>. _base (tests only, not reachable from the command line) replaces the known folder."""
    if _base is not None:
        root = Path(_base) / "AsterBraid" / "devtools"
    elif sys.platform == "win32":
        root = _local_app_data() / "AsterBraid" / "devtools"
    else:
        import pwd
        root = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local" / "state" / "asterbraid" / "devtools"
    if not root.is_absolute():
        raise GateError(f"tool folder is not absolute: {root}")
    return root


def lock_sha8(lock: Path) -> str:
    data = Path(lock).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()[:8]


def tools_dir(root: Path, _base: Path | None = None) -> Path:
    lock = Path(root) / REL / "package-lock.json"
    try:
        sha8 = lock_sha8(lock)
    except OSError as e:
        raise GateError(f"cannot read {lock}: {e}") from e
    folder = devtools_root(_base) / f"paseo-typecheck-{sha8}"
    for repo in {REPO.resolve(), Path(root).resolve()}:
        if _inside(folder, repo):
            raise GateError(f"tool folder is inside a repository checkout: {folder}")
    return folder


def _inside(path: Path, parent: Path) -> bool:
    try:
        Path(os.path.normcase(str(path.resolve()))).relative_to(os.path.normcase(str(parent)))
        return True
    except ValueError:
        return False


def path_b_packages(lock_text: str) -> list:
    """Path B packages named in a package-lock (packages / dependencies keys)."""
    try:
        data = json.loads(lock_text)
    except ValueError:
        return sorted(PATH_B_PACKAGES)  # unreadable lock: cannot show it is path A
    if not isinstance(data, dict):
        return sorted(PATH_B_PACKAGES)
    names = set()
    packages = data.get("packages") if isinstance(data.get("packages"), dict) else {}
    for key, entry in packages.items():
        names.add(key.rsplit("node_modules/", 1)[-1])
        if isinstance(entry, dict):
            for deps in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
                if isinstance(entry.get(deps), dict):
                    names.update(entry[deps])
    if isinstance(data.get("dependencies"), dict):  # lockfileVersion 1
        names.update(data["dependencies"])
    return sorted(p for p in PATH_B_PACKAGES if p in names)


def approval_id(readme_text: str | None) -> str | None:
    m = APPROVAL.search(readme_text or "")
    return m.group(1) if m else None


def path_b_violation(lock_text: str, readme_text: str | None) -> str | None:
    """None when the lock is path A or path B with an approval record; else the reason (R-8)."""
    found = path_b_packages(lock_text)
    if found and approval_id(readme_text) is None:
        return f"경로 B 패키지({', '.join(found)})가 lock에 있는데 README에 사용자 승인 기록(path-B-approval: <ID>)이 없음"
    return None


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def temp_tsconfig(root: Path, tools: Path, path_b: bool) -> dict:
    """extends the checkout's tsconfig. Its include list is repeated as absolute paths: tsc 5.9 finds no
    inputs through an inherited include when the config sits elsewhere and the checkout path has a
    dot folder (.claude/worktrees/...)."""
    base = (Path(root) / REL / "tsconfig.json").resolve()
    try:
        include = json.loads(base.read_text(encoding="utf-8")).get("include") or []
    except (OSError, ValueError, AttributeError):
        include = []
    options: dict = {"typeRoots": [], "types": []}
    if path_b:
        modules = (tools / "node_modules").as_posix()
        options = {"typeRoots": [f"{modules}/@types"], "types": ["node"], "paths": {"*": [f"{modules}/*"]}}
    config: dict = {"extends": base.as_posix(), "compilerOptions": options}
    if include:
        config["include"] = [os.path.normpath(str(base.parent / p)).replace("\\", "/") for p in include]
    return config


def git_toplevel(cwd: Path) -> Path:
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=str(cwd), capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise GateError(f"git rev-parse failed: {e}") from e
    if out.returncode != 0 or not out.stdout.strip():
        raise GateError(f"not a git checkout: {cwd}")
    return Path(out.stdout.strip())


def finish(status: str, detail: str = "") -> int:
    print(f"TYPECHECK {status}" + (f" ({detail})" if detail else ""), flush=True)
    return CODES[status]


def check(root: Path, _base: Path | None = None) -> int:
    root = Path(root).resolve()
    lock_path = root / REL / "package-lock.json"
    lock_text = _read(lock_path)
    if lock_text is None:
        return finish("BLOCKED", f"lock 없음: {lock_path}")
    violation = path_b_violation(lock_text, _read(root / REL / "README"))
    if violation:
        return finish("FAIL", violation)
    try:
        tools = tools_dir(root, _base)
    except GateError as e:
        return finish("BLOCKED", str(e))
    tsc = tools / "node_modules" / "typescript" / "bin" / "tsc"
    if not tsc.is_file():
        print(f"tool folder: {tools}")
        return finish("BLOCKED", NOT_INSTALLED)
    node = shutil.which("node")
    if not node:
        return finish("BLOCKED", "node 실행 파일 없음")
    tmp = Path(tempfile.mkdtemp(prefix="paseo-typecheck-"))
    try:
        config = tmp / "tsconfig.json"
        config.write_text(json.dumps(temp_tsconfig(root, tools, bool(path_b_packages(lock_text))), indent=2),
                          encoding="utf-8")
        cmd = [node, str(tsc), "-p", str(config)]
        print(f"running: {' '.join(cmd)}", flush=True)
        try:
            proc = subprocess.run(cmd, cwd=str(root), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=TSC_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return finish("BLOCKED", f"tsc 시간 초과 {TSC_TIMEOUT_S}s")
        except OSError as e:
            return finish("BLOCKED", f"tsc 실행 실패: {e}")
        output = (proc.stdout + proc.stderr).rstrip()
        if output:
            print(output)
        if proc.returncode == 0:
            return finish("PASS")
        return finish("FAIL", f"tsc exit {proc.returncode}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install(root: Path, _base: Path | None = None) -> int:
    """Copy package.json + lock to the tool folder and run npm ci there (U-P1: the lock's packages only)."""
    root = Path(root).resolve()
    src = root / REL
    lock_text = _read(src / "package-lock.json")
    if lock_text is None or _read(src / "package.json") is None:
        print(f"install: package.json or package-lock.json missing under {src}")
        return 2
    violation = path_b_violation(lock_text, _read(src / "README"))
    if violation:
        print(f"install refused: {violation}")
        return 1
    try:
        tools = tools_dir(root, _base)
    except GateError as e:
        print(f"install: {e}")
        return 2
    npm = shutil.which("npm")
    if not npm:
        print("install: npm not found")
        return 2
    tools.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(src / name, tools / name)
    cmd = [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
    print(f"install: {' '.join(cmd)} (cwd {tools})", flush=True)
    try:
        proc = subprocess.run(cmd, cwd=str(tools), stdin=subprocess.DEVNULL, timeout=NPM_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"install failed: {e}")
        return 2
    if proc.returncode != 0:
        print(f"install failed: npm exit {proc.returncode}")
        return 1
    print(f"install: OK {tools}")
    return 0


def main(argv: list | None = None, _base: Path | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Paseo bridge typecheck gate (separate from tests/run_all.py).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install", help="npm ci typescript into the fixed tool folder (people only)")
    p_check = sub.add_parser("check", help="tsc --noEmit for integrations/paseo")
    p_check.add_argument("--root", type=Path, default=None, help="checkout to check (default: cwd toplevel)")
    args = parser.parse_args(argv)
    try:
        root = args.root if getattr(args, "root", None) is not None else git_toplevel(Path.cwd())
    except GateError as e:
        if args.command == "check":
            return finish("BLOCKED", str(e))
        print(f"install: {e}")
        return 2
    if args.command == "install":
        return install(root, _base)
    return check(root, _base)


if __name__ == "__main__":
    sys.exit(main())
