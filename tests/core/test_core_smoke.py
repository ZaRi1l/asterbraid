"""Core suite base check (runs only inside the legacy mirror: tests/legacy_mirror.py --set core).

New Core tests reuse the original test_asterbraid.ModsCase (temporary git repository with the product
template, Korean + space path, `ok`/`refused`/`state` helpers). This checks that the repository it
builds is a throwaway one outside the development repository, so Core tests can never touch the
development `.git/claude-auto` state. Python 3.8+, standard library only.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

import helpers
from test_asterbraid import ModsCase


def real(path) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


def under(path, parent) -> bool:
    p, q = real(path), real(parent)
    return p == q or p.startswith(q.rstrip(os.sep) + os.sep)


class TestCoreSmoke(ModsCase):
    def test_core_fixture_is_outside_dev_repo(self):
        mirror = helpers.ROOT
        # The mirror itself is a temporary folder that is not inside any git work tree
        # (so it is not the development repository or one of its worktrees).
        self.assertTrue(under(mirror, tempfile.gettempdir()), mirror)
        self.assertTrue((mirror / "asterbraid" / ".claude" / "hooks" / "sched.py").is_file())
        probe = subprocess.run(["git", "-C", str(mirror), "rev-parse", "--is-inside-work-tree"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertNotEqual(probe.stdout.strip(), "true", "mirror is inside a git work tree")

        # The fixture repository is its own repository under the temp dir, with the product template.
        common = Path(self.repo.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        self.assertTrue(under(common, tempfile.gettempdir()), common)
        self.assertEqual(real(common), real(self.repo.path / ".git"))
        self.assertFalse(under(common, mirror), common)
        self.assertIn("한글 폴더", str(self.repo.path))
        self.assertEqual((self.repo.path / ".claude/hooks/sched.py").read_bytes(),
                         (mirror / "asterbraid/.claude/hooks/sched.py").read_bytes())

        # Scheduler state written by the fixture lives in the fixture's common dir.
        self.assertTrue((common / "claude-auto" / "state.json").is_file())
        self.assertEqual(self.ok("status", "--json")["integration_branch"], "integration")

        # The mirror runner removed the variables that could point the hooks at the development repo.
        for key in ("CLAUDE_PROJECT_DIR", "VERIFY_TARGET_DIR", "VERIFY_CONFIG", "GIT_DIR", "GIT_COMMON_DIR"):
            self.assertNotIn(key, os.environ)
