#!/usr/bin/env python3
"""ab-web launcher installer: start the web dashboard with `ab-web` from a project folder.

  launcher.py install   --target DIR
  launcher.py check     --target DIR
  launcher.py uninstall --target DIR

install writes <root>/ab-web.cmd (Windows) and <root>/ab-web (POSIX sh). Both run
`uv run --no-project python "<this folder>/server.py" --project "<root>"` with the absolute paths baked in
and pass extra arguments through (%*, "$@"). The two files are hidden from git by one marked block in
<root>/.git/info/exclude (same block handling as integrations/agy/install.py, separate block name).

Refused (exit 2, nothing written): not a Git main checkout root, a path with a character a shell or
cmd.exe could re-parse, a file of the same name that this tool did not write or that git tracks, a
symlink/junction on the way. Nothing is written when nothing changed.
Exit codes: install/uninstall 0 ok, 2 refused. check 0 ok, 1 reinstall needed, 2 not a target.
Standard library only, Python 3.8 compatible.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE / "server.py"
TOOL = "ab-web"

CMD_REL = "ab-web.cmd"
SH_REL = "ab-web"
FILES = (CMD_REL, SH_REL)
EXCLUDE_REL = ".git/info/exclude"
MARK = "asterbraid-web launcher (written by integrations/web/launcher.py, do not edit)"

EXCLUDE_BEGIN = "# asterbraid-web begin (launcher.py가 관리한다)"
EXCLUDE_END = "# asterbraid-web end"
EXCLUDE_BLOCK = "\n".join([EXCLUDE_BEGIN] + ["/" + rel for rel in FILES] + [EXCLUDE_END]).encode("utf-8") + b"\n"

# Same set as integrations/agy/session.py: characters cmd.exe or sh could re-parse inside the files.
UNSAFE_CHARS = ('"', "%", "$", "`", "\n", "\r", "!", "^", "&", "|", "<", ">")
GIT_LOCATION_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX"}
GIT_TIMEOUT = 30


class Refused(Exception):
    pass


class ExcludeError(ValueError):
    pass


# ---------------------------------------------------------------- helpers

def _norm(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _path(root: Path, rel: str) -> Path:
    return root.joinpath(*rel.split("/"))


def _read_or_none(path: Path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k.upper() not in GIT_LOCATION_VARS}
    return subprocess.run(["git", "-C", str(root)] + list(args), stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=GIT_TIMEOUT, env=env)


def _is_link(path: Path) -> bool:
    """A symlink, a Windows junction or any other reparse point."""
    try:
        st = os.lstat(str(path))
    except FileNotFoundError:
        return False
    if path.is_symlink():
        return True
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


def _check_safe(path: Path, what: str) -> None:
    for ch in UNSAFE_CHARS:
        if ch in str(path):
            shown = ch.encode("unicode_escape").decode("ascii") if ch in "\r\n" else ch
            raise Refused("{}에 쓸 수 없는 문자가 있다: {}".format(what, shown))


# ---------------------------------------------------------------- target

def resolve_target(target) -> Path:
    """An existing Git main checkout root whose path (and server.py's) has no unsafe characters."""
    t = Path(target)
    if not t.is_dir():
        raise Refused("대상 폴더가 없다: {}".format(t))
    root = t.resolve()
    _check_safe(root, "프로젝트 경로")
    _check_safe(SERVER, "AsterBraid 경로")
    if not SERVER.is_file():
        raise Refused("웹 관제 server.py가 없다: {}".format(SERVER))
    try:
        proc = _git(root, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Refused("git을 실행하지 못했다({})".format(type(e).__name__))
    lines = proc.stdout.decode("utf-8").splitlines() if proc.returncode == 0 else []
    if len(lines) != 2 or not lines[0].strip():
        raise Refused("Git 저장소의 작업 폴더가 아니다(bare 저장소이거나 Git 밖): {}".format(root))
    if _norm(Path(lines[0].strip()).resolve()) != _norm(root):
        raise Refused("Git 저장소의 루트가 아니다: {}".format(root))
    if (not (root / ".git").is_dir()
            or _norm(Path(lines[1].strip()).resolve()) != _norm((root / ".git").resolve())):
        raise Refused("메인 체크아웃이 아니다(linked worktree·bare 저장소에는 설치하지 않는다): {}".format(root))
    return root


# ---------------------------------------------------------------- file contents

def _cmd_text(server: str, root: str, utf8=None) -> str:
    line = '@uv run --no-project python "{}" --project "{}" %*\r\n'.format(server, root)
    head = "@rem {}\r\n".format(MARK)
    if utf8 is None:
        utf8 = any(ord(c) > 127 for c in server + root)
    if utf8:
        # cmd.exe decodes a batch file with the console code page; switch to UTF-8 first.
        head += "@chcp 65001 >nul\r\n"
    return head + line


def _sh_text(server: str, root: str) -> str:
    return '#!/bin/sh\n# {}\nexec uv run --no-project python "{}" --project "{}" "$@"\n'.format(MARK, server, root)


def _posix(path: Path) -> str:
    return path.as_posix() if os.name == "nt" else str(path)


def expected(root: Path) -> dict:
    """rel -> bytes for the current server.py and root."""
    return {CMD_REL: _cmd_text(str(SERVER), str(root)).encode("utf-8"),
            SH_REL: _sh_text(_posix(SERVER), _posix(root)).encode("utf-8")}


_SENTINEL_S, _SENTINEL_R = "\x00S\x00", "\x00R\x00"


def _pattern(text: str):
    body = re.escape(text).replace(re.escape(_SENTINEL_S), '([^"\r\n]+)').replace(re.escape(_SENTINEL_R),
                                                                                   '([^"\r\n]+)')
    return re.compile("\\A" + body + "\\Z", re.S)


def is_ours(rel: str, data: bytes) -> bool:
    """True when data is exactly what install writes, for any server/root path (paths may be stale)."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if rel == CMD_REL:
        return any(_pattern(_cmd_text(_SENTINEL_S, _SENTINEL_R, utf8)).match(text) for utf8 in (False, True))
    return bool(_pattern(_sh_text(_SENTINEL_S, _SENTINEL_R)).match(text))


def _tracked(root: Path) -> list:
    try:
        proc = _git(root, "ls-files", "-z", "--", *FILES)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Refused("git ls-files를 실행하지 못했다({})".format(type(e).__name__))
    if proc.returncode != 0:
        raise Refused("git ls-files가 실패했다")
    listed = {p for p in proc.stdout.decode("utf-8").split("\0") if p}
    return [rel for rel in FILES if rel in listed]


def _check_links(root: Path) -> None:
    bad = [rel for rel in FILES + (".git", ".git/info", EXCLUDE_REL) if _is_link(_path(root, rel))]
    if bad:
        raise Refused("설치 경로에 링크(symlink·junction)가 있다: {}".format(", ".join(bad)))


# ---------------------------------------------------------------- exclude block

def _split_exclude(data: bytes):
    """(lines without our block, index where the block was or None, blocks)."""
    begin, end = EXCLUDE_BEGIN.encode("utf-8"), EXCLUDE_END.encode("utf-8")
    kept, first, inside, blocks = [], None, False, []
    for line in data.splitlines(keepends=True):
        bare = line.rstrip(b"\r\n")
        if bare == begin:
            if inside:
                raise ExcludeError("exclude 표시 블록이 깨졌다(begin 중복)")
            inside = True
            blocks.append([line])
            if first is None:
                first = len(kept)
        elif bare == end:
            if not inside:
                raise ExcludeError("exclude 표시 블록이 깨졌다(begin 없는 end)")
            inside = False
            blocks[-1].append(line)
        elif inside:
            blocks[-1].append(line)
        else:
            kept.append(line)
    if inside:
        raise ExcludeError("exclude 표시 블록이 깨졌다(end 없음)")
    return kept, first, blocks


def exclude_with_block(data):
    if data is None:
        return EXCLUDE_BLOCK
    kept, first, _ = _split_exclude(data)
    if first is not None:
        return b"".join(kept[:first]) + EXCLUDE_BLOCK + b"".join(kept[first:])
    head = data
    if head and not head.endswith(b"\n"):
        head += b"\n"
    return head + EXCLUDE_BLOCK


def exclude_without_block(data: bytes) -> bytes:
    kept, _, _ = _split_exclude(data)
    return b"".join(kept)


def exclude_ok(data) -> bool:
    if data is None:
        return False
    try:
        _, _, blocks = _split_exclude(data)
    except ExcludeError:
        return False
    return len(blocks) == 1 and b"".join(line.rstrip(b"\r\n") + b"\n" for line in blocks[0]) == EXCLUDE_BLOCK


# ---------------------------------------------------------------- actions

def plan_install(root: Path, exclude_data):
    """(writes {rel: bytes} for the two files that differ, new exclude bytes). Raises Refused.

    exclude_data is the exclude content to add the block to (the caller may have changed it already)."""
    _check_links(root)
    tracked = _tracked(root)
    if tracked:
        raise Refused("git이 추적하는 파일이다: {}".format(", ".join(tracked)))
    want = expected(root)
    writes, foreign = {}, []
    for rel, data in want.items():
        path = _path(root, rel)
        if not (path.exists() or path.is_symlink()):
            writes[rel] = data
            continue
        current = path.read_bytes() if path.is_file() else None
        if current == data:
            continue
        if current is None or not is_ours(rel, current):
            foreign.append(rel)
        else:
            writes[rel] = data  # ours with old paths (project or AsterBraid moved)
    if foreign:
        raise Refused("ab-web이 만들지 않았거나 손으로 바뀐 파일이 있다(옮기거나 지운 뒤 다시): {}".format(
            ", ".join(foreign)))
    try:
        new_exclude = exclude_with_block(exclude_data)
    except ExcludeError as e:
        raise Refused("{}: {}".format(e, EXCLUDE_REL))
    return writes, new_exclude


def write_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("{}.{}.tmp".format(path.name, os.getpid()))
    try:
        with open(str(tmp), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(str(tmp), str(path))
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    if path.name == SH_REL and os.name != "nt":
        os.chmod(str(path), 0o755)


def do_install(root: Path) -> dict:
    exclude_path = _path(root, EXCLUDE_REL)
    old_exclude = _read_or_none(exclude_path)
    writes, new_exclude = plan_install(root, old_exclude)
    plan = [(_path(root, rel), data) for rel, data in writes.items()]
    if new_exclude != old_exclude:
        plan.append((exclude_path, new_exclude))
    done = []
    try:
        for path, data in plan:
            done.append((path, _read_or_none(path)))
            write_file(path, data)
    except OSError as e:
        for path, old in reversed(done):
            try:
                if old is None:
                    path.unlink()
                else:
                    path.write_bytes(old)
            except OSError:
                pass
        raise Refused("설치 실패(되돌림): {}".format(type(e).__name__))
    return {"installed": list(writes), "unchanged": len(FILES) - len(writes), "root": str(root),
            "next": "프로젝트 폴더에서 ab-web (브라우저, 127.0.0.1)"}


def do_check(root: Path):
    _check_links(root)
    problems = []
    tracked = _tracked(root)
    want = expected(root)
    for rel in FILES:
        path = _path(root, rel)
        if rel in tracked:
            problems.append({"kind": "tracked", "path": rel})
        elif not path.is_file():
            problems.append({"kind": "missing", "path": rel})
        else:
            data = path.read_bytes()
            if data == want[rel]:
                continue
            problems.append({"kind": "moved" if is_ours(rel, data) else "modified", "path": rel})
    if not exclude_ok(_read_or_none(_path(root, EXCLUDE_REL))):
        problems.append({"kind": "exclude", "path": EXCLUDE_REL})
    return (0 if not problems else 1), {"ok": not problems, "problems": problems}


def do_uninstall(root: Path) -> dict:
    """Remove only untouched files this tool wrote (any baked-in paths) and the exclude block."""
    _check_links(root)
    exclude_path = _path(root, EXCLUDE_REL)
    old_exclude = _read_or_none(exclude_path)
    try:
        new_exclude = exclude_without_block(old_exclude) if old_exclude is not None else None
    except ExcludeError as e:
        raise Refused("{}: {}".format(e, EXCLUDE_REL))
    tracked = _tracked(root)
    removed, kept = [], []
    for rel in FILES:
        path = _path(root, rel)
        if not path.is_file():
            continue
        if rel not in tracked and is_ours(rel, path.read_bytes()):
            path.unlink()
            removed.append(rel)
        else:
            kept.append(rel)
    if new_exclude is not None and new_exclude != old_exclude:
        write_file(exclude_path, new_exclude)
    return {"removed": removed, "kept": kept}


def install_hint(root) -> str:
    """The one-line install command for this checkout of AsterBraid."""
    return 'uv run --no-project python "{}" install --target "{}"'.format(HERE / "launcher.py", root)


# ---------------------------------------------------------------- CLI

def run(action: str, target) -> int:
    try:
        root = resolve_target(target)
    except Refused as e:
        print("[{}] 거부: {}".format(TOOL, str(e).replace("\n", " ")), file=sys.stderr)
        if action == "check":
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 2
    try:
        if action == "install":
            print(json.dumps(do_install(root), ensure_ascii=False))
            return 0
        if action == "check":
            code, report = do_check(root)
            print(json.dumps(report, ensure_ascii=False))
            return code
        print(json.dumps(do_uninstall(root), ensure_ascii=False))
        return 0
    except Refused as e:
        print("[{}] 거부: {}".format(TOOL, str(e).replace("\n", " ")), file=sys.stderr)
        return 2
    except OSError as e:
        print("[{}] 거부: 파일 처리 실패({})".format(TOOL, type(e).__name__), file=sys.stderr)
        return 2


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="launcher.py", description="ab-web(웹 관제 실행 파일) 설치기")
    sub = parser.add_subparsers(dest="action")
    sub.required = True
    for name in ("install", "check", "uninstall"):
        sub.add_parser(name).add_argument("--target", required=True)
    args = parser.parse_args(argv)
    return run(args.action, args.target)


if __name__ == "__main__":
    sys.exit(main())
