"""Executable resolution and command-line safety guards (stdlib-only, Python 3.8+).

Consolidates PATH resolution, repo/cwd binary-hijack prevention, Windows `\\\\?\\`
extended-path normalization (H-3), and `.cmd`/`.bat` metacharacter checks (H-1).
"""

from __future__ import annotations

import os
from pathlib import Path


class ExecGuardError(Exception):
    """Raised when executable resolution or command argument validation fails closed."""


CMD_META_CHARS = frozenset('%!^&|<>()\r\n"')


def env_get(environ, name: str, default=None):
    """Case-insensitive environment lookup (Windows compatibility)."""
    if name in environ:
        return environ[name]
    upper = name.upper()
    for key, value in environ.items():
        if key.upper() == upper:
            return value
    return default


def strip_win_prefix(text: str) -> str:
    """Strip Windows extended-length path prefixes (`\\\\?\\`, `\\\\?\\UNC\\`)."""
    if text.startswith("\\\\?\\UNC\\") or text.startswith("\\\\?\\unc\\"):
        return "\\\\" + text[8:]
    if text.startswith("\\\\?\\") or text.startswith("\\\\.\\"):
        return text[4:]
    return text


def path_forms(path) -> set:
    """Normalized spellings of a path: abspath, realpath, and prefix-stripped variants."""
    raw = str(path)
    candidates = {raw, strip_win_prefix(raw)}
    forms = set()
    for item in candidates:
        ab = os.path.abspath(item)
        forms.add(os.path.normcase(ab))
        forms.add(os.path.normcase(strip_win_prefix(ab)))
        try:
            rp = os.path.realpath(item)
            forms.add(os.path.normcase(rp))
            forms.add(os.path.normcase(strip_win_prefix(rp)))
        except (OSError, ValueError):
            pass
    return forms


def is_inside(target_forms: set, base_forms: set) -> bool:
    for p in target_forms:
        for b in base_forms:
            try:
                if os.path.commonpath([p, b]) == b:
                    return True
            except ValueError:
                continue
    return False


def resolve_executable(name: str, environ):
    """Find `name` on absolute PATH entries only; refuse if a relative PATH entry supplies it."""
    exts = [""]
    if os.name == "nt":
        pathext = env_get(environ, "PATHEXT") or ".COM;.EXE;.BAT;.CMD"
        listed = [e.lower() for e in pathext.split(os.pathsep) if e]
        exts = [""] if os.path.splitext(name)[1].lower() in listed else listed

    def candidate(folder):
        for ext in exts:
            path = os.path.join(folder, name + ext)
            if os.path.isfile(path) and (os.name == "nt" or os.access(path, os.X_OK)):
                return path
        return None

    for entry in (env_get(environ, "PATH") or "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry or not os.path.isabs(entry):
            found = candidate(entry or os.curdir)
            if found:
                raise ExecGuardError(
                    "{} 실행 파일이 상대 PATH 항목({})에서 나온다: {}".format(
                        name, entry or "빈 항목", os.path.abspath(found)
                    )
                )
            continue
        found = candidate(entry)
        if found:
            return found
    return None


def check_binary_location(binary, root: Path, label: str = "executable", cwd=None) -> str:
    """Fail closed if `binary` is relative or located inside `root` or `cwd` (including `\\\\?\\` paths)."""
    text = str(binary)
    if not os.path.isabs(strip_win_prefix(text)):
        raise ExecGuardError("{} 실행 파일 경로가 상대 경로다: {}".format(label, text))
    forms = path_forms(text)
    if is_inside(forms, path_forms(root)):
        raise ExecGuardError("{} 실행 파일이 프로젝트 루트 안에 있다: {}".format(label, text))
    cur = os.getcwd() if cwd is None else str(cwd)
    if is_inside(forms, path_forms(cur)):
        raise ExecGuardError("{} 실행 파일이 현재 폴더(cwd) 안에 있다: {}".format(label, text))
    return text


def is_cmd_shim(binary) -> bool:
    return os.name == "nt" and os.path.splitext(str(binary))[1].lower() in (".cmd", ".bat")


def check_cmd_args(binary, args) -> None:
    """Reject cmd.exe metacharacters (e.g. `%VAR%`, `&`, `|`) when invoking `.cmd`/`.bat` shims (H-1)."""
    if not is_cmd_shim(binary):
        return
    for arg in args:
        s = str(arg)
        bad = [ch for ch in s if ch in CMD_META_CHARS]
        if bad:
            raise ExecGuardError(
                "Windows .cmd/.bat 실행 파일 인수에 허용되지 않는 문자가 있다: {!r}".format(bad[0])
            )
