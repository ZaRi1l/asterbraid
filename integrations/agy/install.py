#!/usr/bin/env python3
"""AsterBraid agy (native-agy, experimental) installer.

Contract: docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md §5.2.

  install.py install   --target DIR
  install.py check     --target DIR
  install.py uninstall --target DIR

Writes only files under <target>/.agents/ (the OWNED list) and one marked block in
<target>/.git/info/exclude, plus ab-web(.cmd) and its own exclude block through integrations/web/launcher.py. Never touches .claude/, CLAUDE.md, AGENTS.md, GEMINI.md, the user's home,
and never runs agy, git add or git commit. Installed files are machine-local (absolute paths) and are
hidden from git by the exclude block instead of being committed.
Exit codes: install/uninstall 0 ok, 2 refused. check 0 ok, 1 reinstall needed, 2 not a target/error.
Standard library only, Python 3.8 compatible.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_SOURCE = HERE


def _load_build():
    spec = importlib.util.spec_from_file_location("asterbraid_agy_overlay_build", str(HERE / "overlay" / "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = _load_build()


def _load_web_launcher():
    """integrations/web/launcher.py next to this folder (ab-web), or None when it is not there."""
    path = HERE.parent / "web" / "launcher.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("asterbraid_web_launcher", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


web = _load_web_launcher()

TOOL = "install"
ASTERBRAID_DIR = ".agents/asterbraid"
HOOKS_JSON = ".agents/hooks.json"
HOOK_NAME = "asterbraid"
CMD_LAUNCHER = ".agents/asterbraid/ab-agy.cmd"
SH_LAUNCHER = ".agents/asterbraid/ab-agy"
MANIFEST = ".agents/asterbraid/manifest.json"
SCHED = ".claude/hooks/sched.py"
EXCLUDE_REL = ".git/info/exclude"
AGY_STATE_DIR = ".asterbraid-tmp/_agy"

# (source relative to the source folder, target relative to the project root)
RUNTIME_FILES = (
    ("hooks/hook.py", ".agents/asterbraid/hook.py"),
    ("hooks/agy_rules.py", ".agents/asterbraid/agy_rules.py"),
    ("hooks/ab.py", ".agents/asterbraid/ab.py"),
    ("hooks/settings.json", ".agents/asterbraid/settings.json"),
    ("session.py", ".agents/asterbraid/session.py"),
    ("worktree.py", ".agents/asterbraid/worktree.py"),
    ("../capabilities.py", ".agents/asterbraid/capabilities.py"),
    ("../capabilities.json", ".agents/asterbraid/capabilities.json"),
)

CMD_BYTES = b'@uv run --no-project --offline python "%~dp0session.py" %*\r\n'
SH_BYTES = b'#!/bin/sh\nexec uv run --no-project --offline python "$(dirname "$0")/session.py" "$@"\n'

AGENT_FILES = tuple("{}/{}.md".format(build.AGENTS_DIR, role) for role in build.ROLE_SOURCES)
OWNED = AGENT_FILES + (build.RULES_TARGET, HOOKS_JSON) + tuple(dst for _, dst in RUNTIME_FILES) + (
    CMD_LAUNCHER, SH_LAUNCHER, MANIFEST)

EXCLUDE_BEGIN = "# asterbraid-agy begin (install.py가 관리한다)"
EXCLUDE_END = "# asterbraid-agy end"
EXCLUDE_BLOCK = "\n".join(
    [EXCLUDE_BEGIN, "/.agents/asterbraid/", "/" + HOOKS_JSON, "/" + build.RULES_TARGET]
    + ["/" + rel for rel in AGENT_FILES] + ["/.asterbraid-tmp/", EXCLUDE_END]).encode("utf-8") + b"\n"

UNSAFE_ROOT_CHARS = ('"', "%", "$", "`", "\n", "\r")
GIT_LOCATION_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX"}
CORE_TIMEOUT = 30
GIT_TIMEOUT = 30
NEXT_HINT = "커밋하지 않는다(로컬 전용). 시작: .agents\\asterbraid\\ab-agy"


class Refused(Exception):
    pass


class ExcludeError(ValueError):
    pass


# ---------------------------------------------------------------- helpers

def _norm(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _path(root: Path, rel: str) -> Path:
    return root.joinpath(*rel.split("/"))


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _child_env() -> dict:
    """The caller's environment without git location overrides (they would point git elsewhere)."""
    env = {k: v for k, v in os.environ.items() if k.upper() not in GIT_LOCATION_VARS}
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # running Core must not leave __pycache__ under .claude/
    return env


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root)] + list(args), stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=GIT_TIMEOUT, env=_child_env())


def _is_link(path: Path) -> bool:
    """A symlink, a Windows junction or any other reparse point."""
    try:
        st = os.lstat(str(path))
    except FileNotFoundError:
        return False
    if path.is_symlink():
        return True
    return bool(getattr(st, "st_file_attributes", 0) & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


def _exact(root: Path, rel: str) -> bool:
    """The path and every folder from the root down to it are not links, and the real path is
    exactly the lexical one (a link anywhere, even one pointing inside the target, is refused)."""
    parts = rel.split("/")
    for i in range(1, len(parts) + 1):
        if _is_link(root.joinpath(*parts[:i])):
            return False
    expected = _norm(os.path.join(os.path.realpath(str(root)), *parts))
    return _norm(os.path.realpath(str(_path(root, rel)))) == expected


def _read_or_none(path: Path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


# ---------------------------------------------------------------- target conditions (§5.2.2)

def resolve_target(target) -> Path:
    """Condition 1 and 2: an existing main checkout root without unsafe characters."""
    t = Path(target)
    if not t.is_dir():
        raise Refused("대상 폴더가 없다: {}".format(t))
    root = t.resolve()
    for ch in UNSAFE_ROOT_CHARS:
        if ch in str(root):
            raise Refused("설치 경로에 쓸 수 없는 문자가 있다: {}".format(ch.encode("unicode_escape").decode("ascii")
                                                               if ch in "\r\n" else ch))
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


def check_sources(root: Path) -> None:
    """Condition 3: the Claude originals and Core exist."""
    rels = list(build.ROLE_SOURCES.values()) + [build.RULES_SOURCE, SCHED]
    missing = [rel for rel in rels if not _path(root, rel).is_file()]
    if missing:
        raise Refused("AsterBraid 원본 파일이 없다: {}".format(", ".join(missing)))


def owner_status(root: Path):
    """`sched owner status` as a dict with `kind`, or None when Core fails or does not know owner."""
    try:
        proc = subprocess.run([sys.executable, str(_path(root, SCHED)), "owner", "status"], cwd=str(root),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=CORE_TIMEOUT,
                              env=_child_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout.decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("kind"), str):
        return None
    return data


# ---------------------------------------------------------------- generated content

def HOOKS_LAYOUT(hook_path: str) -> dict:
    """The only place that knows the hooks.json layout.

    agy maps hook *names* to event configurations (research 2026-12-11-1609-AGY-DOCS2 §1-1, §5-1):
    the top level is one hook named "asterbraid", not event names (the old layout loaded nothing).
    """
    command = 'uv run --no-project --offline python "{}" '.format(hook_path)
    return {
        HOOK_NAME: {
            "enabled": True,
            "PreToolUse": [
                {"matcher": "*", "hooks": [{"type": "command", "command": command + "pretool", "timeout": 10}]},
            ],
            "Stop": [
                {"type": "command", "command": command + "stop", "timeout": 20},
            ],
        },
    }


def _hooks_layout_current(data: bytes) -> bool:
    """False for an older install (top-level event keys) or any layout other than the current one."""
    try:
        obj = json.loads(data.decode("utf-8"))
    except ValueError:
        return False
    return (isinstance(obj, dict) and list(obj) == [HOOK_NAME] and isinstance(obj[HOOK_NAME], dict)
            and set(obj[HOOK_NAME]) == set(HOOKS_LAYOUT("x")[HOOK_NAME]))


def hooks_json_bytes(root: Path) -> bytes:
    hook = str((root / ".agents" / "asterbraid" / "hook.py").resolve())
    return (json.dumps(HOOKS_LAYOUT(hook), ensure_ascii=True, indent=2) + "\n").encode("ascii")


def planned_files(root: Path, source: Path) -> dict:
    """Every OWNED file except the manifest, in OWNED order. Raises build.OverlayError / OSError."""
    produced = build.build_all(root, Path(source) / "overlay")
    produced[HOOKS_JSON] = hooks_json_bytes(root)
    for src, dst in RUNTIME_FILES:
        produced[dst] = _path(Path(source), src).read_bytes()
    produced[CMD_LAUNCHER] = CMD_BYTES
    produced[SH_LAUNCHER] = SH_BYTES
    return {rel: produced[rel] for rel in OWNED if rel != MANIFEST}


def manifest_bytes(root: Path, files: dict, sources: dict) -> bytes:
    obj = {"schema": 1, "generator": build.GENERATOR, "root": str(root),
           "files": {rel: _sha256(data) for rel, data in files.items()}, "sources": sources}
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def read_manifest(root: Path):
    """The manifest dict, None if absent. Raises Refused if it is unreadable or malformed."""
    path = _path(root, MANIFEST)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        data = None
    ok = (isinstance(data, dict) and isinstance(data.get("root"), str)
          and isinstance(data.get("files"), dict) and isinstance(data.get("sources"), dict)
          and all(isinstance(k, str) and isinstance(v, str) for k, v in data["files"].items())
          and all(isinstance(k, str) and isinstance(v, str) for k, v in data["sources"].items()))
    if not ok:
        raise Refused("manifest를 읽지 못했다: {}".format(MANIFEST))
    return data


# ---------------------------------------------------------------- exclude block (§5.2.8)

def _split_exclude(data: bytes):
    """(lines without any of our blocks, index where the first block was or None, block count)."""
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


# ---------------------------------------------------------------- writing

def _atomic_write(path: Path, data: bytes) -> None:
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


def _restore(path: Path, old) -> None:
    try:
        if old is None:
            if path.exists():
                path.unlink()
        else:
            with open(str(path), "wb") as f:
                f.write(old)
    except OSError:
        pass


def _make_dirs(path: Path, created: list) -> None:
    missing = []
    p = path
    while not p.exists():
        missing.append(p)
        p = p.parent
    for d in reversed(missing):
        d.mkdir()
        created.append(d)


def _write_all(root: Path, writes: list) -> None:
    """Write (path, bytes) in order; on any OSError undo everything written and re-raise."""
    done, created = [], []
    try:
        for path, data in writes:
            done.append((path, _read_or_none(path)))
            _make_dirs(path.parent, created)
            _atomic_write(path, data)
            if path.name in ("ab-agy", "ab-web") and os.name != "nt":
                os.chmod(str(path), 0o755)
    except OSError:
        for path, old in reversed(done):
            _restore(path, old)
        for d in reversed(created):
            try:
                d.rmdir()
            except OSError:
                pass
        raise


# ---------------------------------------------------------------- ab-web (integrations/web/launcher.py)

def _web_plan(root: Path, exclude_data):
    """ab-web files to write and the exclude with both blocks. A launcher refusal refuses the install."""
    if web is None:
        raise Refused("웹 관제 launcher가 없다: integrations/web/launcher.py")
    try:
        web.resolve_target(root)
        return web.plan_install(root, exclude_data)
    except web.Refused as e:
        raise Refused("ab-web: {}".format(e))


def _web_check(root: Path) -> dict:
    if web is None:
        return {"ok": False, "error": "웹 관제 launcher가 없다: integrations/web/launcher.py"}
    try:
        web.resolve_target(root)
        return web.do_check(root)[1]
    except web.Refused as e:
        return {"ok": False, "error": str(e)}


def _web_uninstall(root: Path) -> dict:
    if web is None:
        return {"error": "웹 관제 launcher가 없다: integrations/web/launcher.py"}
    try:
        return web.do_uninstall(root)
    except web.Refused as e:
        return {"error": str(e)}


# ---------------------------------------------------------------- actions

def _tracked(root: Path, rels) -> list:
    try:
        proc = _git(root, "ls-files", "-z", "--", *rels)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Refused("git ls-files를 실행하지 못했다({})".format(type(e).__name__))
    if proc.returncode != 0:
        raise Refused("git ls-files가 실패했다")
    listed = {p for p in proc.stdout.decode("utf-8").split("\0") if p}
    return [rel for rel in rels if rel in listed or any(p.startswith(rel + "/") for p in listed)]


def _check_links(root: Path) -> None:
    bad = [rel for rel in OWNED + (EXCLUDE_REL, AGY_STATE_DIR) if not _exact(root, rel)]
    if bad:
        raise Refused("설치 경로에 링크(symlink·junction)가 있다(대상 밖이나 다른 폴더를 가리킬 수 있다): {}".format(
            ", ".join(bad)))


def do_install(root: Path, source: Path) -> dict:
    check_sources(root)
    if owner_status(root) is None:
        raise Refused("Core가 owner 명령을 모른다(M1 이전). asterbraid.py update 먼저")
    source = Path(source)
    missing = [src for src, _ in RUNTIME_FILES if not _path(source, src).is_file()]
    if missing:
        raise Refused("설치할 소스 파일이 없다: {}".format(", ".join(missing)))
    _check_links(root)
    try:
        files = planned_files(root, source)
    except build.OverlayError as e:
        raise Refused(str(e))
    except OSError as e:
        raise Refused("소스 파일을 읽지 못했다({})".format(type(e).__name__))

    manifest = read_manifest(root)
    recorded = manifest["files"] if manifest else {}
    tracked = _tracked(root, list(files) + [MANIFEST])
    foreign, modified = [], []
    for rel in files:
        path = _path(root, rel)
        if rel in tracked or not (path.exists() or path.is_symlink()):
            continue
        if not path.is_file() or rel not in recorded:
            foreign.append(rel)
        elif _sha256(path.read_bytes()) != recorded[rel]:
            modified.append(rel)
    problems = []
    if tracked:
        problems.append("git이 추적하는 파일이다: " + ", ".join(tracked))
    if foreign:
        problems.append("AsterBraid가 만들지 않은 파일이 있다: " + ", ".join(foreign))
    if modified:
        problems.append("설치 뒤 바뀐 파일이 있다(옮기거나 되돌린 뒤 다시): " + ", ".join(modified))
    if problems:
        raise Refused("; ".join(problems))

    exclude_path = _path(root, EXCLUDE_REL)
    old_exclude = _read_or_none(exclude_path)
    try:
        new_exclude = exclude_with_block(old_exclude)
    except ExcludeError as e:
        raise Refused("{}: {}".format(e, EXCLUDE_REL))
    web_writes, new_exclude = _web_plan(root, new_exclude)
    new_manifest = manifest_bytes(root, files, build.source_hashes(root))

    writes, installed = [], []
    for rel, data in files.items():
        if _read_or_none(_path(root, rel)) != data:
            writes.append((_path(root, rel), data))
            installed.append(rel)
    for rel, data in web_writes.items():
        writes.append((_path(root, rel), data))
    if new_exclude != old_exclude:
        writes.append((exclude_path, new_exclude))
    if _read_or_none(_path(root, MANIFEST)) != new_manifest:
        writes.append((_path(root, MANIFEST), new_manifest))
        installed.append(MANIFEST)
    try:
        _write_all(root, writes)
    except OSError as e:
        raise Refused("설치 실패(되돌림): {}".format(type(e).__name__ + (": " + str(e) if str(e) else "")))
    return {"installed": installed, "unchanged": len(OWNED) - len(installed), "root": str(root),
            "next": NEXT_HINT, "web": {"installed": list(web_writes),
                                       "unchanged": len(web.FILES) - len(web_writes)}}


def do_check(root: Path):
    check_sources(root)
    _check_links(root)
    try:
        manifest = read_manifest(root)
    except Refused:
        return 1, {"ok": False, "problems": [{"kind": "modified", "path": MANIFEST}], "web": _web_check(root)}
    if manifest is None:
        return 1, {"ok": False, "problems": ["설치되지 않았다"], "web": _web_check(root)}
    problems = []
    if _norm(manifest["root"]) != _norm(root):
        problems.append({"kind": "root-moved", "path": MANIFEST})
    for rel in OWNED:
        if rel == MANIFEST:
            continue
        path = _path(root, rel)
        if not path.is_file():
            problems.append({"kind": "missing", "path": rel})
        elif manifest["files"].get(rel) != _sha256(path.read_bytes()):
            problems.append({"kind": "modified", "path": rel})
        elif rel == HOOKS_JSON and not _hooks_layout_current(path.read_bytes()):
            problems.append({"kind": "stale", "path": rel})
        elif rel in AGENT_FILES and not path.read_bytes().startswith(build.frontmatter(Path(rel).stem)):
            problems.append({"kind": "stale", "path": rel})  # older frontmatter (e.g. no `tools`)
    current = build.source_hashes(root)
    for rel in sorted(set(current) | set(manifest["sources"])):
        if current.get(rel) != manifest["sources"].get(rel):
            problems.append({"kind": "stale", "path": rel})
    if not exclude_ok(_read_or_none(_path(root, EXCLUDE_REL))):
        problems.append({"kind": "exclude", "path": EXCLUDE_REL})
    web_report = _web_check(root)
    ok = not problems and web_report["ok"]
    return (0 if ok else 1), {"ok": ok, "problems": problems, "web": web_report}


def do_uninstall(root: Path) -> dict:
    owner = owner_status(root)
    if owner is None:
        raise Refused("Core 소유권 상태를 확인하지 못했다(소유권을 확인할 수 없으면 제거하지 않는다)")
    if owner["kind"] == "native-agy":
        raise Refused("소유권이 native-agy다. 먼저 ab-agy release(또는 터미널에서 sched owner release)")
    _check_links(root)
    manifest = read_manifest(root)
    exclude_path = _path(root, EXCLUDE_REL)
    old_exclude = _read_or_none(exclude_path)
    try:
        new_exclude = exclude_without_block(old_exclude) if old_exclude is not None else None
    except ExcludeError as e:
        raise Refused("{}: {}".format(e, EXCLUDE_REL))

    removed, kept = [], []
    recorded = manifest["files"] if manifest else {}
    for rel in OWNED:  # only our own paths, whatever the manifest says
        if rel == MANIFEST or rel not in recorded:
            continue
        path = _path(root, rel)
        if not path.is_file():
            continue
        try:
            if _sha256(path.read_bytes()) == recorded[rel]:
                path.unlink()
                removed.append(rel)
            else:
                kept.append(rel)
        except OSError:
            kept.append(rel)
    if manifest is not None:
        _path(root, MANIFEST).unlink()
        removed.append(MANIFEST)
    if new_exclude is not None and new_exclude != old_exclude:
        _atomic_write(exclude_path, new_exclude)
    web_result = _web_uninstall(root)
    shutil.rmtree(str(_path(root, AGY_STATE_DIR)), ignore_errors=True)
    for rel in (ASTERBRAID_DIR, build.AGENTS_DIR, ".agents/rules", ".agents"):
        try:
            _path(root, rel).rmdir()  # only succeeds when empty
        except OSError:
            pass
    return {"removed": removed, "kept": kept, "web": web_result}


def _refuse(message: str) -> int:
    print("[{}] 거부: {}".format(TOOL, message.replace("\n", " ")), file=sys.stderr)
    return 2


def _emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def run(action: str, target: Path, source: Path = DEFAULT_SOURCE) -> int:
    try:
        if action not in ("install", "check", "uninstall"):
            return _refuse("동작은 install|check|uninstall이다")
        root = resolve_target(target)
        if action == "install":
            _emit(do_install(root, source))
            return 0
        if action == "check":
            code, report = do_check(root)
            _emit(report)
            return code
        _emit(do_uninstall(root))
        return 0
    except Refused as e:
        return _refuse(str(e))
    except OSError as e:
        return _refuse("파일 처리 실패({})".format(type(e).__name__))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="install.py", description="AsterBraid agy 실험판 설치기")
    sub = parser.add_subparsers(dest="action")
    sub.required = True
    for name in ("install", "check", "uninstall"):
        sub.add_parser(name).add_argument("--target", required=True)
    args = parser.parse_args(argv)
    return run(args.action, Path(args.target))


if __name__ == "__main__":
    sys.exit(main())
