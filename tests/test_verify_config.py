"""Which paths make the development verify hook run the tests.

Uses the real is_relevant() and load_config() of .claude/hooks/verify.py (imported read-only,
never modified) with the real .claude/hooks/verify.config.json, so a change to either file that
drops product paths from verification fails here.
"""

from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "verify.py"
CONFIG = ROOT / ".claude" / "hooks" / "verify.config.json"


def load_verify():
    # verify.py reads $VERIFY_CONFIG at import time; pin it to this checkout's config.
    with mock.patch.dict(os.environ, {"VERIFY_CONFIG": str(CONFIG)}):
        spec = importlib.util.spec_from_file_location("asterbraid_dev_verify_hook", HOOK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    module.CFG = module.load_config()
    return module


class VerifyConfigRelevanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.verify = load_verify()

    def test_product_and_test_paths_are_relevant(self):
        for path in [
            "asterbraid/README.md",
            "asterbraid/templates/roles/manager.md",
            "asterbraid/.claude/agents/x.md",
            "asterbraid/.claude/skills/s/SKILL.md",
            "asterbraid/engine/core.py",
            "integrations/paseo/src/index.ts",
            "integrations/paseo/src/ui/Panel.tsx",
            "integrations/paseo/paseo-plugin.json",
            "tests/run_all.py",
            "tests/suites.json",
            "tests/fixtures/notes.md",
            "tests\\windows\\style.py",
            "package.json",
            "tsconfig.json",
        ]:
            with self.subTest(path=path):
                self.assertTrue(self.verify.is_relevant(path), path)

    def test_docs_and_root_harness_paths_are_ignored(self):
        for path in [
            "docs/README.md",
            "docs/asterbraid/design/x.md",
            "docs/tool.py",
            "docs/data.json",
            ".claude/hooks/verify.py",
            ".claude/hooks/verify.config.json",
            ".claude/agents/manager.md",
            "tests/__pycache__/run_all.cpython-313.pyc",
        ]:
            with self.subTest(path=path):
                self.assertFalse(self.verify.is_relevant(path), path)

    def test_test_command_is_this_runner(self):
        cfg = self.verify.CFG
        self.assertEqual(cfg["test_command"], ["{python}", "tests/run_all.py"])
        self.assertEqual(cfg["success_pattern"], r"^DEV-TESTS PASS\b")
        self.assertIn(r"^DEV-TESTS BLOCKED\b", cfg["blocked_patterns"])


if __name__ == "__main__":
    unittest.main()
