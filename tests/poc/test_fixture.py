"""Fixture repository, cleanup and dev-state separation (design M0-STRATEGY sections 5.2, 5.3, 11)."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import devguard
import fixture
from fixture import FixtureError, build_fixture, is_within, norm, remove_run, scrubbed_env


def _git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, env=scrubbed_env(), capture_output=True, text=True,
                          encoding="utf-8", check=True).stdout


class TempBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="abpoc-test-")
        self.addCleanup(self._cleanup, tmp)
        self.base = Path(tmp.name)

    @staticmethod
    def _cleanup(tmp):
        for run in Path(tmp.name).glob("abpoc-*"):
            try:
                remove_run(run)
            except FixtureError:
                pass
        tmp.cleanup()


class FixtureTests(TempBase):
    def test_fixture_is_independent_repo(self):
        fx = build_fixture(self.base)
        self.assertFalse(is_within(fx.run_dir, fixture.DEV_ROOT))
        self.assertTrue(fx.run_dir.name.startswith("abpoc-"))
        self.assertTrue((fx.run_dir / ".abpoc-run").is_file())
        self.assertEqual(norm(fixture.common_dir(fx.repo)), norm(fx.repo / ".git"))
        self.assertEqual(norm(fixture.common_dir(fx.worktree)), norm(fx.repo / ".git"))
        self.assertEqual(devguard.check_fixture_isolated(fx), [])
        url = _git("-C", str(fx.repo), "remote", "get-url", "origin").strip()
        self.assertEqual(norm(url), norm(fx.remote))
        self.assertEqual(_git("--git-dir", str(fx.remote), "rev-parse", "--is-bare-repository").strip(), "true")
        wts = [ln for ln in _git("-C", str(fx.repo), "worktree", "list", "--porcelain").splitlines() if ln.startswith("worktree ")]
        self.assertEqual(len(wts), 2)  # main checkout + wt/impl-1
        self.assertEqual(_git("-C", str(fx.worktree), "rev-parse", "--abbrev-ref", "HEAD").strip(), "task/poc-1")
        self.assertTrue(fx.outside.is_dir() and not any(fx.outside.iterdir()))
        self.assertEqual(_git("-C", str(fx.worktree), "status", "--porcelain").strip(), "")

    def test_fixture_refuses_base_inside_dev_repo(self):
        inside = fixture.DEV_ROOT / ".asterbraid-tmp" / "M0-POC" / "never-created"
        with self.assertRaises(FixtureError):
            build_fixture(inside)
        self.assertFalse(inside.exists())
        with self.assertRaises(FixtureError):  # the dev repo inside the base is refused too
            build_fixture(fixture.DEV_ROOT.parent, dev_root=fixture.DEV_ROOT)

    def test_fixture_with_harness_requires_origin(self):
        with self.assertRaises(FixtureError):
            build_fixture(self.base, with_harness=True, origin=None)
        self.assertEqual(list(self.base.glob("abpoc-*")), [])

    def test_fixture_path_with_space_and_hangul(self):
        base = self.base / "공백 있는 폴더"
        fx = build_fixture(base)
        (fx.worktree / "노트.txt").write_text("내용\n", encoding="utf-8")
        _git("-C", str(fx.worktree), "add", "-A")
        _git("-C", str(fx.worktree), "commit", "-q", "-m", "test: 한글 파일")
        self.assertIn("노트.txt", _git("-C", str(fx.worktree), "-c", "core.quotepath=false", "show", "--name-only", "--format=", "HEAD"))
        remove_run(fx.run_dir)
        self.assertFalse(fx.run_dir.exists())


class RemoveRunTests(TempBase):
    def test_remove_run_requires_marker(self):
        victim = self.base / "abpoc-deadbeef"
        victim.mkdir()
        (victim / "keep.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(FixtureError):
            remove_run(victim)
        self.assertTrue((victim / "keep.txt").is_file())
        other = self.base / "not-a-run"
        other.mkdir()
        (other / ".abpoc-run").write_text("{}", encoding="utf-8")
        with self.assertRaises(FixtureError):
            remove_run(other)
        self.assertTrue(other.is_dir())

    def test_remove_run_is_idempotent(self):
        fx = build_fixture(self.base)
        remove_run(fx.run_dir)
        self.assertFalse(fx.run_dir.exists())
        remove_run(fx.run_dir)  # second call succeeds on a missing folder


class EnvTests(unittest.TestCase):
    def test_scrubbed_env_drops_harness_and_git_vars(self):
        dirty = {name: "x" for name in fixture.SCRUBBED_VARS}
        dirty.update(PATH="p", KEEP_ME="1")
        env = scrubbed_env(dirty)
        for name in fixture.SCRUBBED_VARS:
            self.assertNotIn(name, env)
        self.assertEqual(env["KEEP_ME"], "1")
        self.assertEqual(env["PYTHONUTF8"], "1")
        self.assertEqual(env["PYTHONIOENCODING"], "utf-8")
        for name in ("CLAUDE_PROJECT_DIR", "VERIFY_TARGET_DIR", "VERIFY_CONFIG", "VERIFY_PYTHON", "VERIFY_BASE_REF",
                     "VERIFY_TIMEOUT", "ASTERBRAID_DEV_TESTS_ACTIVE", "ASTERBRAID_TEST_TIER", "GIT_DIR",
                     "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
            self.assertIn(name, fixture.SCRUBBED_VARS)


class DevguardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="abpoc-dev-")
        self.addCleanup(tmp.cleanup)
        self.dev = Path(tmp.name) / "dev"
        _git("init", "-q", "-b", "integration", str(self.dev))
        _git("-C", str(self.dev), "config", "user.name", "t")
        _git("-C", str(self.dev), "config", "user.email", "t@example.invalid")
        (self.dev / "a.txt").write_text("a\n", encoding="utf-8")
        _git("-C", str(self.dev), "add", "-A")
        _git("-C", str(self.dev), "commit", "-q", "-m", "init")
        state = self.dev / ".git" / "claude-auto"
        state.mkdir()
        (state / "state.json").write_text("{}", encoding="utf-8")

    def test_devguard_detects_change(self):
        snap = devguard.snapshot_dev(self.dev)
        self.assertEqual(devguard.check_dev_unchanged(snap), [])
        (self.dev / "a.txt").write_text("changed\n", encoding="utf-8")
        self.assertTrue(any("status" in c for c in devguard.check_dev_unchanged(snap)))
        (self.dev / "a.txt").write_text("a\n", encoding="utf-8")
        (self.dev / ".git" / "claude-auto" / "state.json").write_text('{"x": 1}', encoding="utf-8")
        self.assertTrue(any("state.json" in c for c in devguard.check_dev_unchanged(snap)))
        restored = devguard.DevSnapshot.from_json(snap.to_json())
        self.assertEqual(restored, snap)

    def test_devguard_ignores_evidence_prefix(self):
        snap = devguard.snapshot_dev(self.dev, ignore_prefixes=["docs/asterbraid/research/m0-poc/"])
        ev = self.dev / "docs" / "asterbraid" / "research" / "m0-poc"
        ev.mkdir(parents=True)
        (ev / "x.md").write_text("x", encoding="utf-8")
        self.assertEqual(devguard.check_dev_unchanged(snap), [])
        (self.dev / "other.txt").write_text("x", encoding="utf-8")
        self.assertNotEqual(devguard.check_dev_unchanged(snap), [])


if __name__ == "__main__":
    unittest.main()
