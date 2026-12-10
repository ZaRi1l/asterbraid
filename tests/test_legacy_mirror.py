"""Unit tests for tests/legacy_mirror.py (fast tier).

Each test builds a small fake repository root in a temp folder (fake asterbraid/, fixtures and
original-style tests that only print and assert) and runs the mirror runner on it with --root, so
these tests never copy or run the real imported original tests.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import legacy_mirror  # noqa: E402
import run_all  # noqa: E402

MIRROR = HERE / "legacy_mirror.py"
LEAK = ["CLAUDE_PROJECT_DIR", "VERIFY_TIMEOUT", "VERIFY_CONFIG", "GIT_DIR", "GIT_INDEX_FILE",
        "ASTERBRAID_TEST_TIER", "ASTERBRAID_DEV_TESTS_ACTIVE", "CLAUDE_AUTO_FAULT"]

HELPERS = """\
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
"""

# Looks like the original tests: finds everything through helpers.ROOT. Also leaves a read-only
# file in the mirror (as git objects do on Windows) so cleanup has to handle it.
LEGACY_TEST = """\
import os, stat, unittest
from pathlib import Path
import helpers

class Layout(unittest.TestCase):
    def test_root_is_mirror(self):
        print("ROOT=" + str(helpers.ROOT))
        self.assertEqual(os.path.realpath(str(helpers.ROOT)), os.path.realpath(os.getcwd()))
        self.assertTrue((helpers.ROOT / "asterbraid" / "product.txt").is_file())
        for name in ("autonomous-parallel-dev", "verified-parallel-dev"):
            self.assertTrue((helpers.ROOT / name / ".claude" / "hook.txt").is_file())
        ro = helpers.ROOT / "readonly.bin"
        ro.write_bytes(b"x")
        os.chmod(str(ro), stat.S_IREAD)

    def test_env(self):
        for key in %(leak)r + ["PYTHONUTF8", "PYTHONIOENCODING", "PYTHONDONTWRITEBYTECODE"]:
            print("ENV %%s=%%s" %% (key, os.environ.get(key, "<unset>")))
"""

CORE_TEST = """\
import unittest
import helpers

class Core(unittest.TestCase):
    def test_core_sees_legacy_helpers(self):
        print("CORE ROOT=" + str(helpers.ROOT))
        self.assertTrue((helpers.ROOT / "tests" / "test_legacy_fake.py").is_file())
"""


class MirrorCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="mirror-unit-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.root = Path(tmp) / "한글 root"
        files = {
            "asterbraid/product.txt": "p",
            "tests/legacy/fixtures/autonomous-parallel-dev/.claude/hook.txt": "a",
            "tests/legacy/fixtures/verified-parallel-dev/.claude/hook.txt": "v",
            "tests/legacy/tests/helpers.py": HELPERS,
            "tests/legacy/tests/test_legacy_fake.py": LEGACY_TEST % {"leak": LEAK},
            "tests/core/test_core_fake.py": CORE_TEST,
            "tests/core/notes.txt": "not copied",
        }
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def mirror(self, *args, env=None):
        base = {k: v for k, v in os.environ.items() if k not in LEAK}
        proc = subprocess.run([sys.executable, str(MIRROR), "--root", str(self.root), *args],
                              env={**base, **(env or {})}, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)
        return proc.returncode, proc.stdout + proc.stderr

    def mirror_path(self, out):
        found = re.findall(r"(?m)^mirror: (.+)$", out)
        self.assertEqual(len(found), 1, out)
        return Path(found[0].strip())


class MirrorTests(MirrorCase):
    def test_mirror_layout_and_cleanup(self):
        code, out = self.mirror("--set", "legacy", "--expect", "2")
        self.assertEqual(code, 0, out)
        mirror = self.mirror_path(out)
        self.assertTrue(mirror.name.startswith("ablegacy-"), out)
        self.assertEqual(os.path.realpath(str(mirror.parent)), os.path.realpath(tempfile.gettempdir()))
        self.assertIn(f"ROOT={mirror}", out)
        self.assertRegex(out, r"(?m)^Ran 2 tests in ")
        self.assertNotIn("test_core_sees_legacy_helpers", out)  # --set legacy leaves tests/core out
        self.assertFalse(mirror.exists(), "mirror must be removed, read-only files included")
        self.assertNotIn("warning: mirror left", out)
        self.assertFalse((self.root / "tests/legacy/tests/__pycache__").exists())

    def test_mirror_scrubs_harness_env(self):
        leaked = {key: str(self.root) for key in LEAK}
        leaked.update(PYTHONUTF8="0", PYTHONIOENCODING="latin-1")
        code, out = self.mirror("--set", "legacy", env=leaked)
        self.assertEqual(code, 0, out)
        for key in LEAK:
            self.assertIn(f"ENV {key}=<unset>", out)
        self.assertIn("ENV PYTHONUTF8=1", out)
        self.assertIn("ENV PYTHONIOENCODING=utf-8", out)
        self.assertIn("ENV PYTHONDONTWRITEBYTECODE=1", out)

    def test_mirror_missing_input_is_blocked(self):
        shutil.rmtree(str(self.root / "tests/legacy/fixtures/verified-parallel-dev"))
        code, out = self.mirror("--set", "legacy")
        self.assertEqual(code, 2, out)
        self.assertRegex(out, r"(?m)^SUITE BLOCKED: missing .*verified-parallel-dev")
        self.assertNotIn("mirror:", out)
        self.assertNotIn("Ran ", out)
        # run_all.py turns it into a BLOCKED suite (not FAIL)
        suites = self.root / "suites.json"
        suites.write_text(json.dumps({"stage": "M1", "stage_order": ["M1"], "suites": [
            {"name": "legacy", "command": ["{python}", str(MIRROR), "--root", str(self.root), "--set", "legacy"],
             "count_pattern": r"^Ran (\d+) tests? in "}]}), encoding="utf-8")
        buf = io.StringIO()
        self.assertEqual(run_all.run(suites, self.root, buf), 2, buf.getvalue())
        self.assertIn("DEV-TESTS BLOCKED (tier=fast; legacy=BLOCKED", buf.getvalue())

    def test_mirror_missing_core_folder_is_blocked_only_for_core(self):
        shutil.rmtree(str(self.root / "tests/core"))
        code, out = self.mirror("--set", "core")
        self.assertEqual(code, 2, out)
        self.assertRegex(out, r"(?m)^SUITE BLOCKED: missing .*core")
        code, out = self.mirror("--set", "legacy")
        self.assertEqual(code, 0, out)

    def test_mirror_expect_mismatch_fails(self):
        code, out = self.mirror("--set", "legacy", "--expect", "3")
        self.assertEqual(code, 1, out)
        self.assertIn("LEGACY COUNT MISMATCH: expected 3, ran 2", out)
        self.assertFalse(self.mirror_path(out).exists())

    def test_mirror_expect_without_count_line_fails(self):
        (self.root / "tests/legacy/tests/test_legacy_fake.py").write_text("import os\nos._exit(0)\n", encoding="utf-8")
        (self.root / "tests/legacy/tests/helpers.py").write_text("", encoding="utf-8")
        code, out = self.mirror("--set", "legacy", "--expect", "2")
        self.assertEqual(code, 1, out)
        self.assertIn("LEGACY COUNT MISMATCH: expected 2, ran none", out)

    def test_failing_original_test_fails(self):
        path = self.root / "tests/legacy/tests/test_legacy_fake.py"
        path.write_text(path.read_text(encoding="utf-8") + textwrap.dedent("""\

            class Broken(unittest.TestCase):
                def test_broken(self):
                    self.fail("broken")
            """), encoding="utf-8")
        code, out = self.mirror("--set", "legacy", "--expect", "3")
        self.assertEqual(code, 1, out)
        self.assertNotIn("LEGACY COUNT MISMATCH", out)
        self.assertNotRegex(out, r"(?m)^SUITE BLOCKED")

    def test_core_set_runs_core_tests_with_original_helpers(self):
        code, out = self.mirror("--set", "core")
        self.assertEqual(code, 0, out)
        mirror = self.mirror_path(out)
        self.assertIn(f"CORE ROOT={mirror}", out)
        self.assertRegex(out, r"(?m)^Ran 1 test in ")  # only test_core_*.py are discovered
        self.assertFalse(mirror.exists())

    def test_names_run_selected_tests_only(self):
        code, out = self.mirror("--set", "core", "--", "test_core_fake")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"(?m)^Ran 1 test in ")
        code, out = self.mirror("--set", "legacy", "--", "test_legacy_fake.Layout.test_env")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"(?m)^Ran 1 test in ")

    def test_names_with_expect_is_a_usage_error(self):
        code, out = self.mirror("--set", "legacy", "--expect", "1", "--", "test_legacy_fake")
        self.assertEqual(code, 2, out)
        self.assertNotRegex(out, r"(?m)^SUITE BLOCKED")
        self.assertNotIn("mirror:", out)

    def test_mirror_core_name_clash_is_blocked(self):
        (self.root / "tests/core/helpers.py").write_text("ROOT = None\n", encoding="utf-8")
        code, out = self.mirror("--set", "core")
        self.assertEqual(code, 2, out)
        self.assertRegex(out, r"(?m)^SUITE BLOCKED: name clash helpers\.py$")
        self.assertNotIn("mirror:", out)

    def test_mirror_refuses_temp_inside_repo(self):
        inner = self.root / "tmp"
        inner.mkdir()
        env = {"TMP": str(inner), "TEMP": str(inner), "TMPDIR": str(inner)}
        code, out = self.mirror("--set", "legacy", env=env)
        self.assertEqual(code, 2, out)
        self.assertRegex(out, r"(?m)^SUITE BLOCKED: temp dir inside repo$")
        self.assertEqual(list(inner.iterdir()), [])

    def test_keep_leaves_mirror_for_diagnosis(self):
        code, out = self.mirror("--set", "legacy", "--keep")
        self.assertEqual(code, 0, out)
        mirror = self.mirror_path(out)
        self.addCleanup(legacy_mirror.remove, mirror)
        self.assertIn(f"mirror kept at {mirror}", out)
        self.assertTrue((mirror / "tests" / "helpers.py").is_file())


class HelperTests(unittest.TestCase):
    def test_inside_compares_normalized_real_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.assertTrue(legacy_mirror.inside(base / "a" / ".." / "b", base))
            self.assertTrue(legacy_mirror.inside(base, base))
            self.assertFalse(legacy_mirror.inside(Path(str(base) + "x"), base))
            if os.name == "nt":
                self.assertTrue(legacy_mirror.inside(str(base).upper(), str(base).lower()))

    def test_scrub_list_matches_contract(self):
        self.assertEqual(set(legacy_mirror.SCRUB), {
            "CLAUDE_PROJECT_DIR", "VERIFY_TARGET_DIR", "VERIFY_CONFIG", "VERIFY_PYTHON", "VERIFY_BASE_REF",
            "VERIFY_TIMEOUT", "ASTERBRAID_TEST_TIER", "ASTERBRAID_DEV_TESTS_ACTIVE", "CLAUDE_AUTO_FAULT",
            "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"})


if __name__ == "__main__":
    unittest.main()
