"""Every test module under tests/ belongs to exactly one suite of tests/suites.json (fast tier).

A test file that no suite runs would silently drop out of the gate; one that two suites run would
be counted twice. Coverage is derived from the real suite commands:
  python-unittest  discover -s tests -p test*.py: tests/test*.py and test*.py in packages under tests/
                   (discover only descends into folders that have __init__.py)
  legacy           tests/legacy_mirror.py --set legacy: tests/legacy/tests/test*.py
  core             tests/legacy_mirror.py --set core:   tests/core/test_core_*.py
"""

from __future__ import annotations

import fnmatch
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import run_all  # noqa: E402

SKIP_DIRS = {"__pycache__", "node_modules", ".no-pycache"}


def discovered(start: Path, pattern: str) -> set:
    """Files unittest discover would import: matching files in start and in packages below it."""
    found = {p for p in start.glob("*.py") if fnmatch.fnmatch(p.name, pattern)}
    for sub in start.iterdir():
        if sub.is_dir() and sub.name not in SKIP_DIRS and (sub / "__init__.py").is_file():
            found |= discovered(sub, pattern)
    return found


def suite_files(suite: dict) -> set:
    cmd = suite["command"]
    if cmd[1:4] == ["-m", "unittest", "discover"]:
        start = HERE.parent / cmd[cmd.index("-s") + 1]
        return discovered(start, cmd[cmd.index("-p") + 1])
    if cmd[1:2] == ["tests/legacy_mirror.py"]:
        which = cmd[cmd.index("--set") + 1]
        if which == "legacy":
            return set((HERE / "legacy" / "tests").glob("test*.py"))
        return set((HERE / "core").glob("test_core_*.py"))
    return set()  # mod: the Mod's own TypeScript tests, not Python modules


def all_test_modules() -> set:
    out = set()
    for p in HERE.rglob("test*.py"):
        if not SKIP_DIRS.intersection(p.relative_to(HERE).parts):
            out.add(p)
    return out


class SuiteLayoutTests(unittest.TestCase):
    def setUp(self):
        self.cfg = run_all.load_suites(HERE / "suites.json")

    def test_every_test_module_is_in_exactly_one_suite(self):
        owners = {}
        for suite in self.cfg["suites"]:
            for path in suite_files(suite):
                owners.setdefault(path, []).append(suite["name"])
        for path in sorted(all_test_modules()):
            with self.subTest(path=str(path.relative_to(HERE))):
                self.assertEqual(len(owners.get(path, [])), 1, f"{path}: suites {owners.get(path, [])}")

    def test_legacy_and_core_are_not_discovered_by_the_fast_suite(self):
        fast = next(s for s in self.cfg["suites"] if s["name"] == "python-unittest")
        for folder in ("legacy", "core"):
            with self.subTest(folder=folder):
                self.assertFalse(any(HERE / folder in p.parents for p in suite_files(fast)))
                self.assertEqual(list((HERE / folder).rglob("__init__.py")), [])

    def test_core_holds_only_core_test_modules(self):
        core = HERE / "core"
        self.assertTrue(core.is_dir(), core)
        names = sorted(p.name for p in core.glob("*.py"))
        self.assertIn("test_core_smoke.py", names)
        self.assertIn("test_core_cli_contract.py", names)
        self.assertEqual([n for n in names if not n.startswith("test_core_")], [])


if __name__ == "__main__":
    unittest.main()
