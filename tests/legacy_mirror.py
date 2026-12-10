#!/usr/bin/env python3
"""Run the imported original tests (and tests/core) in a mirror of the original layout.

The original tests find their files relative to their own folder (helpers.ROOT = <tests>/..), so they
are run from a fresh temporary folder outside the repository that has the original layout:

  <tempdir>/ablegacy-<8hex>/
    asterbraid/                       <- <root>/asterbraid/
    autonomous-parallel-dev/.claude/  <- <root>/tests/legacy/fixtures/autonomous-parallel-dev/.claude/
    verified-parallel-dev/.claude/    <- <root>/tests/legacy/fixtures/verified-parallel-dev/.claude/
    tests/                            <- <root>/tests/legacy/tests/*.py (+ <root>/tests/core/*.py for --set core)

Usage:
  python tests/legacy_mirror.py --set legacy|core [--expect N] [--keep] [-- <unittest name...>]

  --set legacy   unittest discover -s tests -p "test*.py" -v (the original CI command)
  --set core     same mirror plus tests/core, discover -p "test_core_*.py"
  -- NAMES       run `unittest -v NAMES` instead of discover (cannot be combined with --expect)
  --expect N     the last "Ran N tests in" line must show N, else LEGACY COUNT MISMATCH (exit 1)
  --keep         keep the mirror folder for diagnosis (not for suites)
  --root DIR     repository root to mirror (default: this checkout; used by the unit tests)

Exit: the child's unittest exit code (0/1); 1 on a count mismatch; 2 with a "SUITE BLOCKED: ..." line
when an input folder is missing, a tests/core file name clashes with an original test, the temp dir
is inside the repository, or the mirror cannot be created. Standard library only, Python 3.8+.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ("autonomous-parallel-dev", "verified-parallel-dev")
# The original hooks read CLAUDE_PROJECT_DIR and VERIFY_*; under the development verify they would
# point at the development repository. Git variables would redirect the fixtures' git commands.
SCRUB = ("CLAUDE_PROJECT_DIR", "VERIFY_TARGET_DIR", "VERIFY_CONFIG", "VERIFY_PYTHON", "VERIFY_BASE_REF",
         "VERIFY_TIMEOUT", "ASTERBRAID_TEST_TIER", "ASTERBRAID_DEV_TESTS_ACTIVE", "CLAUDE_AUTO_FAULT",
         "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")
ADD = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".no-pycache")
NAMED_RUN = ("import sys, unittest; sys.path.insert(0, 'tests'); "
             "unittest.main(module=None, argv=['python -m unittest', '-v'] + sys.argv[1:])")


class Blocked(Exception):
    pass


def norm(path) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


def inside(path, parent) -> bool:
    p, q = norm(path), norm(parent)
    return p == q or p.startswith(q.rstrip(os.sep) + os.sep)


def child_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k.upper() not in SCRUB}
    env.update(ADD)
    return env


def inputs(root: Path, which: str) -> list:
    """(source, destination relative to the mirror) pairs; the tests folder is handled separately."""
    pairs = [(root / "asterbraid", "asterbraid")]
    pairs += [(root / "tests/legacy/fixtures" / f / ".claude", f + "/.claude") for f in FIXTURES]
    pairs.append((root / "tests/legacy/tests", "tests"))
    if which == "core":
        pairs.append((root / "tests/core", "tests"))
    return pairs


def check(root: Path, which: str) -> None:
    if inside(tempfile.gettempdir(), root):
        raise Blocked("temp dir inside repo")
    for src, _ in inputs(root, which):
        if not src.is_dir():
            raise Blocked(f"missing {src}")
    if which == "core":
        legacy = {p.name for p in (root / "tests/legacy/tests").glob("*.py")}
        for p in sorted((root / "tests/core").glob("*.py")):
            if p.name in legacy:
                raise Blocked(f"name clash {p.name}")


def build(root: Path, which: str) -> Path:
    try:
        mirror = Path(tempfile.gettempdir()) / f"ablegacy-{uuid.uuid4().hex[:8]}"
        mirror.mkdir()
    except OSError as e:
        raise Blocked(f"cannot create mirror: {e}") from e
    try:
        for src, dest in inputs(root, which):
            if dest == "tests":
                (mirror / "tests").mkdir(exist_ok=True)
                for f in sorted(src.glob("*.py")):
                    shutil.copy2(str(f), str(mirror / "tests" / f.name))
            else:
                shutil.copytree(str(src), str(mirror / dest), ignore=IGNORE)
    except (OSError, shutil.Error) as e:
        if not remove(mirror):
            print(f"warning: mirror left at {mirror}", flush=True)
        raise Blocked(f"cannot create mirror: {e}") from e
    return mirror


def remove(path: Path) -> bool:
    """Delete the mirror; git leaves read-only objects on Windows, so retry once with write permission."""
    def force(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    for attempt in range(2):
        try:
            shutil.rmtree(str(path), onerror=force if attempt else None)
            return True
        except OSError:
            if not path.exists():
                return True
    return not path.exists()


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Run the original tests in a mirror of the original layout.")
    parser.add_argument("--set", dest="which", required=True, choices=["legacy", "core"])
    parser.add_argument("--expect", type=int, default=None)
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("names", nargs="*")
    args = parser.parse_args(argv)
    if args.names and args.expect is not None:
        parser.error("--expect cannot be combined with test names")
    root = args.root.resolve()

    try:
        check(root, args.which)
        mirror = build(root, args.which)
    except Blocked as e:
        print(f"SUITE BLOCKED: {e}", flush=True)
        return 2
    print(f"mirror: {mirror}", flush=True)
    try:
        if args.names:
            # `python -m unittest -v NAMES`, with tests/ importable as discover -s tests makes it
            cmd = [sys.executable, "-c", NAMED_RUN, *args.names]
        else:
            pattern = "test_core_*.py" if args.which == "core" else "test*.py"
            cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", pattern, "-v"]
        proc = subprocess.run(cmd, cwd=str(mirror), env=child_env(), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        output = proc.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
        sys.stdout.write(output if output.endswith("\n") or not output else output + "\n")
        code = proc.returncode
        if args.expect is not None:
            found = RAN.findall(output)
            ran = found[-1] if found else "none"
            if ran != str(args.expect):
                print(f"LEGACY COUNT MISMATCH: expected {args.expect}, ran {ran}")
                code = 1
        return code
    finally:
        if args.keep:
            print(f"mirror kept at {mirror}", flush=True)
        elif not remove(mirror):
            print(f"warning: mirror left at {mirror}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
