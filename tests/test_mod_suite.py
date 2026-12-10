"""Unit tests for tests/mod_suite.py (fast tier). A fake `claude` stands in for the pinned one, so no
Claude Code runs here; the fake logs its argv, cwd and environment."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import mod_suite  # noqa: E402

SCRIPT = HERE / "mod_suite.py"

FAKE = """\
import json, os, sys
LOG = {log!r}
with open(LOG, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"argv": sys.argv[1:], "cwd": os.getcwd(),
                         "env": {{k: os.environ.get(k) for k in ("DISABLE_AUTOUPDATER",
                                                              "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")}}}}) + "\\n")
args = sys.argv[1:]
if args == ["--version"]:
    print({version!r})
    sys.exit(0)
if args[:2] == ["plugin", "validate"]:
    print("Validation passed")
    sys.exit({validate})
if args[:2] == ["plugin", "test"]:
    print("(pass) one")
    print("Ran 5 tests across 1 files. [0.10s]")
    sys.exit({test})
sys.exit(9)
"""


class ModSuiteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="modsuite-unit-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.tmp = Path(tmp)
        self.log = self.tmp / "calls.jsonl"

    def fake(self, version="2.1.331 (Claude Code)", validate=0, test=0) -> Path:
        script = self.tmp / "fake_claude.py"
        script.write_text(FAKE.format(log=str(self.log), version=version, validate=validate, test=test),
                          encoding="utf-8")
        if os.name == "nt":
            exe = self.tmp / "claude.cmd"
            exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="ascii")
        else:
            exe = self.tmp / "claude"
            exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
            exe.chmod(0o755)
        return exe

    def run_suite(self, exe):
        env = {k: v for k, v in os.environ.items()
               if k not in ("DISABLE_AUTOUPDATER", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")}
        env[mod_suite.EXE_ENV] = str(exe)
        proc = subprocess.run([sys.executable, str(SCRIPT)], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)
        return proc.returncode, proc.stdout + proc.stderr

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_mod_suite_blocks_without_pinned_claude(self):
        missing = self.tmp / "no-such" / "claude.cmd"
        code, out = self.run_suite(missing)
        self.assertEqual(code, 2, out)
        self.assertIn(f"SUITE BLOCKED: pinned Claude Code 2.1.331 not found at {missing}", out)

    def test_mod_suite_blocks_on_version_drift(self):
        for version in ("2.1.341 (Claude Code)", "2.1.3310 (Claude Code)", ""):
            with self.subTest(version=version):
                if self.log.exists():
                    self.log.unlink()
                code, out = self.run_suite(self.fake(version=version))
                self.assertEqual(code, 2, out)
                self.assertIn(f"SUITE BLOCKED: Claude Code version drift: {version}".rstrip(), out)
                self.assertEqual([c["argv"] for c in self.calls()], [["--version"]])  # no plugin command ran

    def test_mod_suite_runs_validate_then_test(self):
        code, out = self.run_suite(self.fake())
        self.assertEqual(code, 0, out)
        calls = self.calls()
        self.assertEqual([c["argv"] for c in calls],
                         [["--version"], ["plugin", "validate", mod_suite.MOD], ["plugin", "test", mod_suite.MOD]])
        for c in calls:
            self.assertEqual(c["env"], {"DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
            self.assertEqual(os.path.realpath(c["cwd"]), os.path.realpath(str(HERE.parent)))
        self.assertRegex(out, r"Ran (\d+) tests across")
        self.assertNotIn("SUITE BLOCKED", out)

    def test_mod_suite_fails_when_a_step_fails(self):
        for validate, test in ((1, 0), (0, 1)):
            with self.subTest(validate=validate, test=test):
                if self.log.exists():
                    self.log.unlink()
                code, out = self.run_suite(self.fake(validate=validate, test=test))
                self.assertEqual(code, 1, out)
                self.assertNotIn("SUITE BLOCKED", out)
                self.assertEqual(len(self.calls()), 3)  # both steps still run and report

    def test_default_location_is_the_pinned_install(self):
        path = str(mod_suite.default_exe()).replace("\\", "/")
        self.assertIn("/asterbraid-tools/claude-code-2.1.331/node_modules/.bin/claude", path)
        if os.name == "nt":
            self.assertTrue(path.endswith("claude.cmd"), path)
        self.assertEqual(mod_suite.PINNED, "2.1.331")
        self.assertEqual(mod_suite.MOD, "asterbraid/.claude/skills/asterbraid-dashboard")


if __name__ == "__main__":
    unittest.main()
