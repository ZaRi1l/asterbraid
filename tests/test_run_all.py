"""Unit tests for the development test runner tests/run_all.py.

Recursion guard: these tests never run the real tests/suites.json. Each test writes its own
suites file into a temp directory whose suites only run tiny Python snippets, so the runner
never rediscovers tests/ (and this file) from inside a test. The one test that starts the
runner with its default suites file sets the recursion guard variable, so it stops at once.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import run_all  # noqa: E402

PY_OK = ["{python}", "-c", "print('Ran 3 tests in 0.01s'); print('OK')"]
PY_FAIL = ["{python}", "-c", "import sys; print('Ran 2 tests in 0.01s'); sys.exit(1)"]
PY_ZERO = ["{python}", "-c", "print('Ran 0 tests in 0.00s'); print('NO TESTS RAN')"]
COUNT = r"^Ran (\d+) tests? in "
MISSING_TOOL = "no-such-tool-xyz-123"


class RunnerCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write_suites(self, suites, stage="M0", stage_order=("M0", "M1", "M2")):
        path = self.root / "suites.json"
        data = {"stage": stage, "stage_order": list(stage_order), "suites": suites}
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def run_runner(self, suites, **kw):
        path = self.write_suites(suites, **kw)
        out = io.StringIO()
        code = run_all.run(path, self.root, out)
        return code, out.getvalue()

    def marker(self, text):
        """The one result line; it must also be the last line."""
        markers = [line for line in text.splitlines() if line.startswith("DEV-TESTS ")]
        self.assertEqual(len(markers), 1, text)
        self.assertEqual(text.rstrip().splitlines()[-1], markers[0], text)
        return markers[0]


class ResultTests(RunnerCase):
    def test_pass_when_all_required_suites_pass(self):
        code, out = self.run_runner([{"name": "py", "command": PY_OK, "count_pattern": COUNT}])
        self.assertEqual(code, 0, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS PASS"), out)

    def test_reports_command_exit_code_tests_and_duration(self):
        code, out = self.run_runner([{"name": "py", "command": PY_OK, "count_pattern": COUNT}])
        self.assertIn("suite py", out)
        self.assertIn("exit=0", out)
        self.assertIn("tests=3", out)
        self.assertRegex(out, r"time=\d+\.\d+s")
        self.assertIn(sys.executable, out)  # {python} expanded and shown in the command line

    def test_fail_when_a_suite_exits_nonzero(self):
        code, out = self.run_runner([
            {"name": "good", "command": PY_OK, "count_pattern": COUNT},
            {"name": "bad", "command": PY_FAIL, "count_pattern": COUNT},
        ])
        self.assertEqual(code, 1, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS FAIL"), out)
        self.assertIn("exit=1", out)

    def test_runs_every_suite_even_after_a_failure(self):
        code, out = self.run_runner([
            {"name": "bad", "command": PY_FAIL, "count_pattern": COUNT},
            {"name": "good", "command": PY_OK, "count_pattern": COUNT},
        ])
        self.assertEqual(code, 1, out)
        self.assertIn("suite good", out)

    def test_zero_tests_is_not_a_pass(self):
        code, out = self.run_runner([{"name": "py", "command": PY_ZERO, "count_pattern": COUNT}])
        self.assertEqual(code, 1, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS FAIL"), out)
        self.assertIn("no tests ran", out)

    def test_missing_count_line_is_not_a_pass(self):
        cmd = ["{python}", "-c", "print('hi')"]
        code, out = self.run_runner([{"name": "py", "command": cmd, "count_pattern": COUNT}])
        self.assertEqual(code, 1, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS FAIL"), out)

    def test_no_counted_tests_overall_is_not_a_pass(self):
        # A suite without count_pattern alone cannot show that at least one test ran.
        code, out = self.run_runner([{"name": "cmd", "command": ["{python}", "-c", "pass"]}])
        self.assertEqual(code, 1, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS FAIL"), out)

    def test_child_output_cannot_fake_a_marker(self):
        fake = ["{python}", "-c",
                "print('DEV-TESTS PASS'); print('DEV-TESTS BLOCKED'); raise SystemExit(1)"]
        code, out = self.run_runner([{"name": "fake", "command": fake}])
        self.assertEqual(code, 1, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS FAIL"), out)

    def test_utf8_child_output_is_kept(self):
        cmd = ["{python}", "-c", "print('Ran 1 test in 0.0s'); print('\\ud55c\\uae00 \\u2713')"]
        code, out = self.run_runner([{"name": "utf8", "command": cmd, "count_pattern": COUNT}])
        self.assertEqual(code, 0, out)
        self.assertIn("한글 ✓", out)


class BlockedTests(RunnerCase):
    def test_missing_executable_is_blocked(self):
        code, out = self.run_runner([{"name": "ts", "command": [MISSING_TOOL, "--version"]}])
        self.assertEqual(code, 2, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS BLOCKED"), out)
        self.assertIn(MISSING_TOOL, out)

    def test_missing_required_path_is_blocked(self):
        code, out = self.run_runner([
            {"name": "py", "command": PY_OK, "count_pattern": COUNT},
            {"name": "ts-typecheck", "command": PY_OK, "count_pattern": COUNT,
             "requires": ["node_modules/.bin/tsc"]},
        ])
        self.assertEqual(code, 2, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS BLOCKED"), out)
        self.assertIn("node_modules/.bin/tsc", out)

    def test_blocked_wins_over_fail(self):
        code, out = self.run_runner([
            {"name": "bad", "command": PY_FAIL, "count_pattern": COUNT},
            {"name": "ts", "command": [MISSING_TOOL]},
        ])
        self.assertEqual(code, 2, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS BLOCKED"), out)

    def test_present_required_path_runs(self):
        (self.root / "node_modules" / ".bin").mkdir(parents=True)
        (self.root / "node_modules" / ".bin" / "tsc").write_text("", encoding="utf-8")
        code, out = self.run_runner([{"name": "ts", "command": PY_OK, "count_pattern": COUNT,
                                      "requires": ["node_modules/.bin/tsc"]}])
        self.assertEqual(code, 0, out)

    def test_no_required_suites_is_blocked(self):
        code, out = self.run_runner([])
        self.assertEqual(code, 2, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS BLOCKED"), out)

    def test_missing_suites_file_is_blocked(self):
        out = io.StringIO()
        code = run_all.run(self.root / "nope.json", self.root, out)
        self.assertEqual(code, 2, out.getvalue())
        self.assertTrue(self.marker(out.getvalue()).startswith("DEV-TESTS BLOCKED"))

    def test_invalid_suites_file_is_blocked(self):
        bad_files = [
            "not json",
            json.dumps({"stage": "M9", "stage_order": ["M0"], "suites": []}),
            json.dumps({"stage": "M0", "stage_order": ["M0"], "suites": [{"name": "x"}]}),
            json.dumps({"stage": "M0", "stage_order": ["M0"],
                        "suites": [{"name": "x", "command": PY_OK, "required_from": "M7"}]}),
            json.dumps({"stage": "M0", "stage_order": ["M0"],
                        "suites": [{"name": "x", "command": PY_OK, "count_pattern": "("}]}),
            json.dumps({"stage": "M0", "stage_order": ["M0"],
                        "suites": [{"name": "x", "command": PY_OK, "typo": 1}]}),
        ]
        for bad in bad_files:
            with self.subTest(bad=bad):
                path = self.root / "suites.json"
                path.write_text(bad, encoding="utf-8")
                out = io.StringIO()
                self.assertEqual(run_all.run(path, self.root, out), 2, out.getvalue())
                self.assertTrue(self.marker(out.getvalue()).startswith("DEV-TESTS BLOCKED"))


class StageTests(RunnerCase):
    def test_later_stage_suite_is_listed_but_not_run(self):
        code, out = self.run_runner([
            {"name": "py", "command": PY_OK, "count_pattern": COUNT},
            {"name": "ts", "command": [MISSING_TOOL], "required_from": "M2"},
        ])
        self.assertEqual(code, 0, out)
        self.assertIn("suite ts: not required until M2", out)

    def test_suite_becomes_required_at_its_stage(self):
        code, out = self.run_runner([
            {"name": "py", "command": PY_OK, "count_pattern": COUNT},
            {"name": "ts", "command": [MISSING_TOOL], "required_from": "M2"},
        ], stage="M2")
        self.assertEqual(code, 2, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS BLOCKED"), out)


PY_BLOCKED = ["{python}", "-c", "import sys; print('SUITE BLOCKED: tool x missing'); sys.exit(2)"]
PY_EXIT2 = ["{python}", "-c", "import sys; print('Ran 1 test in 0.0s'); sys.exit(2)"]
PY_BLOCKED_EXIT1 = ["{python}", "-c", "import sys; print('SUITE BLOCKED: x'); print('Ran 1 test in 0.0s'); sys.exit(1)"]


class TierTests(RunnerCase):
    SUITES = [
        {"name": "quick", "command": PY_OK, "count_pattern": COUNT},
        {"name": "slow", "tier": "full", "command": PY_OK, "count_pattern": COUNT},
    ]

    def run_tier(self, suites, argv=(), env=None):
        """Run main() as the CLI does, with only the given tier variable in the environment."""
        path = self.write_suites(suites)
        base = {k: v for k, v in os.environ.items() if k not in (run_all.TIER_ENV, run_all.GUARD_ENV)}
        proc = subprocess.run([sys.executable, str(HERE / "run_all.py"), "--suites", str(path),
                               "--root", str(self.root), *argv], env={**base, **(env or {})},
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        return proc.returncode, proc.stdout + proc.stderr

    def test_default_tier_runs_fast_only(self):
        code, out = self.run_tier(self.SUITES)
        self.assertEqual(code, 0, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS PASS (tier=fast; quick=PASS; tests=3;"), out)
        self.assertIn("suite slow: not selected (tier full)", out)
        self.assertNotIn("suite slow: running", out)
        # run() keeps its old signature; its default is fast too
        code, out = self.run_runner(self.SUITES)
        self.assertEqual(code, 0, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS PASS (tier=fast;"), out)

    def test_full_tier_runs_fast_and_full(self):
        code, out = self.run_tier(self.SUITES, ["--tier", "full"])
        self.assertEqual(code, 0, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS PASS (tier=full; quick=PASS, slow=PASS; tests=6;"), out)
        code, out = self.run_tier(self.SUITES, env={run_all.TIER_ENV: "full"})
        self.assertTrue(self.marker(out).startswith("DEV-TESTS PASS (tier=full;"), out)
        out = io.StringIO()
        self.assertEqual(run_all.run(self.write_suites(self.SUITES), self.root, out, tier="full"), 0)
        self.assertIn("slow=PASS", self.marker(out.getvalue()))

    def test_tier_argument_overrides_env(self):
        code, out = self.run_tier(self.SUITES, ["--tier", "fast"], env={run_all.TIER_ENV: "full"})
        self.assertEqual(code, 0, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS PASS (tier=fast;"), out)
        self.assertNotIn("suite slow: running", out)

    def test_empty_tier_env_means_unset(self):
        code, out = self.run_tier(self.SUITES, env={run_all.TIER_ENV: ""})
        self.assertEqual(code, 0, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS PASS (tier=fast;"), out)

    def test_invalid_tier_is_blocked(self):
        for argv, env, value in ((["--tier", "slow"], None, "slow"), ((), {run_all.TIER_ENV: "x"}, "x"),
                                 (["--tier", "FULL"], None, "FULL")):
            with self.subTest(value=value):
                code, out = self.run_tier(self.SUITES, argv, env)
                self.assertEqual(code, 2, out)
                self.assertIn(f"error: invalid tier '{value}'", out)
                self.assertTrue(self.marker(out).startswith(f"DEV-TESTS BLOCKED (invalid tier '{value}';"), out)
                self.assertNotIn("running", out)

    def test_invalid_suite_tier_is_blocked(self):
        for bad in ("slow", 1, None, ""):
            with self.subTest(tier=bad):
                code, out = self.run_runner([{"name": "x", "tier": bad, "command": PY_OK, "count_pattern": COUNT}])
                self.assertEqual(code, 2, out)
                self.assertTrue(self.marker(out).startswith("DEV-TESTS BLOCKED (tier=fast; invalid suites file;"), out)

    def test_no_selected_suite_is_blocked(self):
        code, out = self.run_runner([{"name": "slow", "tier": "full", "command": PY_OK, "count_pattern": COUNT}])
        self.assertEqual(code, 2, out)
        self.assertTrue(self.marker(out).startswith("DEV-TESTS BLOCKED (tier=fast; no required suite for stage M0;"),
                        out)

    def test_tier_prefix_on_every_result(self):
        for suites, word in (([{"name": "b", "command": PY_FAIL, "count_pattern": COUNT}], "FAIL"),
                             ([{"name": "b", "command": [MISSING_TOOL]}], "BLOCKED")):
            with self.subTest(word=word):
                code, out = self.run_runner(suites)
                self.assertTrue(self.marker(out).startswith(f"DEV-TESTS {word} (tier=fast; b={word}"), out)

    def test_stage_and_tier_lines_are_distinct(self):
        code, out = self.run_runner([
            {"name": "py", "command": PY_OK, "count_pattern": COUNT},
            {"name": "later", "tier": "full", "command": PY_OK, "required_from": "M2"},
        ])
        self.assertEqual(code, 0, out)
        self.assertIn("suite later: not required until M2", out)
        self.assertNotIn("suite later: not selected", out)

    def test_suite_blocked_sentinel(self):
        cases = ((PY_BLOCKED, 2, "BLOCKED"), (PY_EXIT2, 1, "FAIL"), (PY_BLOCKED_EXIT1, 1, "FAIL"))
        for cmd, code_expected, status in cases:
            with self.subTest(status=status, cmd=cmd[-1]):
                code, out = self.run_runner([{"name": "s", "command": cmd, "count_pattern": COUNT}])
                self.assertEqual(code, code_expected, out)
                self.assertTrue(self.marker(out).startswith(f"DEV-TESTS {status} (tier=fast; s={status}"), out)
        code, out = self.run_runner([{"name": "s", "command": PY_BLOCKED, "count_pattern": COUNT}])
        self.assertIn("suite s: BLOCKED (SUITE BLOCKED: tool x missing)", out)
        self.assertIn("    | SUITE BLOCKED: tool x missing", out)  # echoed indented, never a marker


class RealConfigTests(unittest.TestCase):
    def test_m2_suites_file(self):
        # Replaces the M1 check: stage M2 adds the fast-tier paseo-node-test (D-41); python-unittest and
        # the full-tier legacy, core and mod suites stay as they were at M1.
        cfg = run_all.load_suites(HERE / "suites.json")
        self.assertEqual(cfg["stage"], "M2")
        fast = run_all.selected_suites(cfg, "fast")
        self.assertEqual([s["name"] for s in fast], ["python-unittest", "paseo-node-test"])
        self.assertEqual(fast[0]["command"][:4], ["{python}", "-m", "unittest", "discover"])
        self.assertTrue(fast[0].get("count_pattern"))
        self.assertEqual(fast[1]["command"], ["node", "integrations/paseo/test/run.ts", "{python}"])
        self.assertEqual(fast[1].get("required_from"), "M2")
        self.assertTrue(fast[1].get("count_pattern"))
        self.assertTrue((HERE.parent / fast[1]["command"][1]).is_file())
        full = {s["name"]: s for s in run_all.selected_suites(cfg, "full")}
        self.assertEqual(sorted(full), ["core", "legacy", "mod", "paseo-node-test", "python-unittest"])
        for name in ("legacy", "core", "mod"):
            with self.subTest(suite=name):
                self.assertEqual(full[name].get("tier"), "full")
                self.assertEqual(full[name].get("required_from"), "M1")
                self.assertTrue(full[name].get("count_pattern"))
                self.assertTrue((HERE.parent / full[name]["command"][1]).is_file(), full[name]["command"])
        legacy = full["legacy"]["command"]
        self.assertEqual(legacy[1:4], ["tests/legacy_mirror.py", "--set", "legacy"])
        self.assertEqual(legacy[legacy.index("--expect") + 1], "218")
        self.assertEqual(full["core"]["command"][1:4], ["tests/legacy_mirror.py", "--set", "core"])
        self.assertEqual(full["mod"]["command"][1:], ["tests/mod_suite.py"])
        self.assertIn("verify_timeout_s", cfg["_measured"])

    def test_recursive_default_run_is_blocked(self):
        # As if run_all.py were started again from inside a suite that run_all.py launched.
        env = {**os.environ, run_all.GUARD_ENV: "1"}
        proc = subprocess.run([sys.executable, str(HERE / "run_all.py")], env=env,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=60)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("recursive", proc.stdout)

    def test_cli_with_explicit_suites_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "suites.json"
            path.write_text(json.dumps({"stage": "M0", "stage_order": ["M0"], "suites": [
                {"name": "py", "command": PY_OK, "count_pattern": COUNT}]}), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(HERE / "run_all.py"), "--suites", str(path), "--root", tmp],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout, r"(?m)^DEV-TESTS PASS\b")


if __name__ == "__main__":
    unittest.main()
