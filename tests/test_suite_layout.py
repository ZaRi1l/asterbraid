"""Every test module under tests/ belongs to exactly one suite of tests/suites.json (fast tier).

A test file that no suite runs would silently drop out of the gate; one that two suites run would
be counted twice. Coverage is derived from the real suite commands:
  python-unittest  discover -s tests -p test*.py: tests/test*.py and test*.py in packages under tests/
                   (discover only descends into folders that have __init__.py)
  legacy           tests/legacy_mirror.py --set legacy: tests/legacy/tests/test*.py
  core             tests/legacy_mirror.py --set core:   tests/core/test_core_*.py
  paseo-node-test  node integrations/paseo/test/run.ts:  integrations/paseo/test/*.test.ts (TypeScript, M2)

Stage M2 (M2-DESIGN section 13, SC-6): paseo-node-test is required from M2 in the fast tier. The typecheck
(tsc) is a separate gate, tests/paseo_typecheck.py, never a suite: node_modules is ignored by git, so no
suite may require or run anything under node_modules.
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
CORE_NON_TEST_ALLOWED = frozenset({"core_helpers.py"})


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
        self.assertEqual(CORE_NON_TEST_ALLOWED, {"core_helpers.py"})
        # D-42: the only non-test module allowed is core_helpers.py (M1-CORE-DESIGN 13.1); it may be absent.
        self.assertEqual([n for n in names if not n.startswith("test_core_") and n not in CORE_NON_TEST_ALLOWED], [])


PASEO_NODE_TEST = {
    "name": "paseo-node-test",
    "required_from": "M2",
    "command": ["node", "integrations/paseo/test/run.ts", "{python}"],
    "count_pattern": "^# tests (\\d+)",
}
PASEO_TEST_DIR = HERE.parent / "integrations" / "paseo" / "test"


class StageM2Tests(unittest.TestCase):
    """SC-6: stage M2 adds exactly paseo-node-test (fast tier); the M1 suites stay as they were."""

    def setUp(self):
        self.cfg = run_all.load_suites(HERE / "suites.json")
        self.by_name = {s["name"]: s for s in self.cfg["suites"]}

    def test_stage_is_m2(self):
        self.assertEqual(self.cfg["stage"], "M2")
        self.assertEqual(self.cfg["stage_order"], ["M0", "M1", "M2", "M3", "M4", "M5"])

    def test_paseo_node_test_suite_is_exactly_the_contract(self):
        self.assertEqual(self.by_name.get("paseo-node-test"), PASEO_NODE_TEST)
        suite = self.by_name["paseo-node-test"]
        self.assertTrue(run_all.is_required(self.cfg, suite))
        self.assertEqual(suite.get("tier", "fast"), "fast")
        self.assertTrue((HERE.parent / suite["command"][1]).is_file())

    def test_fast_and_full_selection(self):
        fast = [s["name"] for s in run_all.selected_suites(self.cfg, "fast")]
        full = [s["name"] for s in run_all.selected_suites(self.cfg, "full")]
        self.assertEqual(fast, ["python-unittest", "paseo-node-test"])
        self.assertEqual(sorted(full), ["core", "legacy", "mod", "paseo-node-test", "python-unittest"])

    def test_m1_suites_unchanged(self):
        self.assertEqual(self.by_name["python-unittest"]["command"],
                         ["{python}", "-m", "unittest", "discover", "-s", "tests", "-p", "test*.py"])
        self.assertNotIn("tier", self.by_name["python-unittest"])
        for name in ("legacy", "core", "mod"):
            with self.subTest(suite=name):
                suite = self.by_name[name]
                self.assertEqual(suite.get("tier"), "full")
                self.assertEqual(suite.get("required_from"), "M1")
                self.assertTrue(suite.get("count_pattern"))
        legacy = self.by_name["legacy"]["command"]
        self.assertEqual(legacy[1:4], ["tests/legacy_mirror.py", "--set", "legacy"])
        self.assertEqual(legacy[legacy.index("--expect") + 1], "218")
        self.assertEqual(self.by_name["core"]["command"][1:], ["tests/legacy_mirror.py", "--set", "core"])
        self.assertEqual(self.by_name["mod"]["command"][1:], ["tests/mod_suite.py"])

    def test_no_suite_uses_node_modules_or_typecheck(self):
        for suite in self.cfg["suites"]:
            with self.subTest(suite=suite["name"]):
                text = " ".join(suite["command"] + suite.get("requires", [])).replace("\\", "/")
                self.assertNotIn("node_modules", text)
                self.assertNotIn("paseo_typecheck", text)
                self.assertNotIn("paseo-typecheck", text)
                self.assertNotIn("tsc", suite["command"][0].lower())
                self.assertNotIn("typecheck", suite["name"].lower())

    def test_every_paseo_ts_test_is_run_by_the_node_suite(self):
        # run.ts runs integrations/paseo/test/*.test.ts (one level). A .test.ts anywhere else under
        # integrations/paseo would never run.
        run_ts = (PASEO_TEST_DIR / "run.ts").read_text(encoding="utf-8")
        self.assertIn('"integrations/paseo/test/*.test.ts"', run_ts)
        plugin = HERE.parent / "integrations" / "paseo"
        tests = [p for p in plugin.rglob("*.test.ts") if "node_modules" not in p.parts]
        self.assertIn(PASEO_TEST_DIR / "smoke.test.ts", tests)
        self.assertIn(PASEO_TEST_DIR / "validate.test.ts", tests)
        self.assertEqual([p for p in tests if p.parent != PASEO_TEST_DIR], [])


if __name__ == "__main__":
    unittest.main()
