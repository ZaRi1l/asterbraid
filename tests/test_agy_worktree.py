"""Tests for the agy worktree adapter integrations/agy/worktree.py.

Contract: docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md §5.9, §6.2, §14 WT-1~WT-5.
Real Core (legacy, copied from asterbraid/.claude/hooks) in a temp Git repository outside this
repository whose path has a space and Hangul. The adapter runs as a subprocess with a fake agy first on
PATH (it must never be started). Core state.json bytes are compared around every ensure call.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORKTREE_PY = REPO / "integrations" / "agy" / "worktree.py"
TEMPLATE = REPO / "asterbraid" / ".claude"
DROP_ENV = ("ASTERBRAID_OWNER", "ASTERBRAID_MANAGER_TOKEN", "ASTERBRAID_USER_SESSION", "ASTERBRAID_VERIFIER_TOKEN",
            "ASTERBRAID_AGY_ROOT", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")


def norm(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


class Repo:
    def __init__(self, test: unittest.TestCase, core=True):
        self.test = test
        self.tmp = Path(tempfile.mkdtemp(prefix="ncaps wt ")).resolve()
        test.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.root = self.tmp / "작업 저장소 root"
        self.root.mkdir()
        self.fakebin = self.tmp / "fake bin"
        self.fakebin.mkdir()
        (self.fakebin / "agy.cmd").write_bytes(b'@echo invoked>"%~dp0invoked.txt"\r\n@exit /b 97\r\n')
        (self.fakebin / "agy").write_bytes(b'#!/bin/sh\necho invoked > "$(dirname "$0")/invoked.txt"\nexit 97\n')
        (self.fakebin / "agy").chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if k.upper() not in DROP_ENV}
        self.env["PATH"] = str(self.fakebin) + os.pathsep + os.environ.get("PATH", "")
        self.env["PYTHONIOENCODING"] = "utf-8"
        self.git("init", "-q", "-b", "integration")
        if core:
            shutil.copytree(str(TEMPLATE / "hooks"), str(self.root / ".claude" / "hooks"),
                            ignore=shutil.ignore_patterns("__pycache__"))
        (self.root / "README.md").write_text("x\n", encoding="utf-8")
        self.git("add", "-A")
        self.commit("init")
        if core:
            self.sched("init")
            self.sched("limit", "implement", "10")
        test.addCleanup(self.assert_agy_not_invoked)

    def assert_agy_not_invoked(self):
        self.test.assertFalse((self.fakebin / "invoked.txt").exists(), "agy was invoked")

    def git(self, *args, cwd=None, check=True):
        p = subprocess.run(["git", "-C", str(cwd or self.root)] + list(args), capture_output=True, timeout=60,
                           env=self.env)
        if check and p.returncode != 0:
            raise AssertionError("git {} failed: {}".format(args, p.stderr.decode("utf-8", "replace")))
        return p.stdout.decode("utf-8").strip()

    def commit(self, msg, cwd=None):
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", msg, cwd=cwd)

    def sched(self, *args, cwd=None, check=True):
        p = subprocess.run([sys.executable, str(self.root / ".claude" / "hooks" / "sched.py")] + list(args),
                           cwd=str(cwd or self.root), capture_output=True, timeout=120, env=self.env)
        if check and p.returncode != 0:
            raise AssertionError("sched {} failed: {}".format(args, p.stderr.decode("utf-8", "replace")))
        out = p.stdout.decode("utf-8")
        return json.loads(out) if out.strip().startswith(("{", "[")) else out

    def add(self, task_id, start=True, risk="low"):
        self.sched("add", "--id", task_id, "--title", "t " + task_id, "--criteria", "c", "--paths", "src/" + task_id,
                   "--profile", "standard", "--risk", risk)
        if start:
            self.sched("start", task_id, "--pool", "implement", "--agent", "i-" + task_id)

    def task(self, task_id) -> dict:
        return next(t for t in self.sched("status", "--json")["tasks"] if t["id"] == task_id)

    def state_bytes(self) -> bytes:
        return (self.root / ".git" / "claude-auto" / "state.json").read_bytes()

    def ensure(self, *args, cwd=None):
        p = subprocess.run([sys.executable, str(WORKTREE_PY), "ensure"] + list(args), cwd=str(cwd or self.root),
                           capture_output=True, timeout=120, env=self.env)
        out = p.stdout.decode("utf-8")
        return p.returncode, (json.loads(out) if p.returncode == 0 else None), p.stderr.decode("utf-8", "replace")

    def ensure_ok(self, *args, cwd=None) -> dict:
        before = self.state_bytes()
        rc, out, err = self.ensure(*args, cwd=cwd)
        self.test.assertEqual(rc, 0, err)
        self.test.assertEqual(self.state_bytes(), before, "worktree.py changed Core state")
        self.test.assertEqual(set(out), {"id", "worktree", "branch", "base", "created"})
        return out

    def refuse(self, *args, contains=None, cwd=None) -> str:
        before = self.state_bytes() if (self.root / ".git" / "claude-auto" / "state.json").exists() else None
        wts = self.git("worktree", "list", "--porcelain")
        branches = self.git("branch", "--list")
        rc, out, err = self.ensure(*args, cwd=cwd)
        self.test.assertEqual(rc, 2, err)
        self.test.assertIn("[worktree] 거부:", err)
        if contains:
            self.test.assertIn(contains, err)
        self.test.assertEqual(self.git("worktree", "list", "--porcelain"), wts)
        self.test.assertEqual(self.git("branch", "--list"), branches)
        if before is not None:
            self.test.assertEqual(self.state_bytes(), before)
        return err

    def pool(self) -> Path:
        return self.root / ".claude" / "worktrees"

    def worktree_add(self, name, branch, new=True, start="integration", force=False):
        path = self.pool() / name
        args = ["worktree", "add"] + (["-f"] if force else [])
        args += (["-b", branch, str(path), start] if new else [str(path), branch])
        self.git(*args)
        return path

    def submit_from(self, task_id, path: Path, name="a.txt"):
        (path / "src" / task_id).mkdir(parents=True, exist_ok=True)
        (path / "src" / task_id / name).write_text(task_id + "\n", encoding="utf-8")
        self.git("add", "src", cwd=path)
        self.commit("work " + task_id, cwd=path)
        self.sched("submit", task_id, cwd=path)


class WorktreeCreateTest(unittest.TestCase):
    def test_agy_worktree_create(self):
        r = Repo(self)
        r.add("T1")
        base = r.task("T1")["base"]
        out = r.ensure_ok("T1")
        self.assertEqual(norm(out["worktree"]), norm(r.pool() / "agy-T1"))
        self.assertTrue(os.path.isabs(out["worktree"]))
        self.assertEqual((out["id"], out["branch"], out["base"], out["created"]), ("T1", "agy/T1", base, True))
        self.assertEqual(r.git("rev-parse", "agy/T1"), base)
        self.assertEqual(r.git("rev-parse", "--abbrev-ref", "HEAD", cwd=out["worktree"]), "agy/T1")
        t = r.task("T1")
        self.assertIsNone(t["worktree"])  # Core records the worktree only at submit
        self.assertIsNone(t["branch"])

    def test_agy_worktree_create_from_subfolder_cwd(self):
        r = Repo(self)
        r.add("T1")
        (r.root / "sub dir").mkdir()
        out = r.ensure_ok("T1", cwd=r.root / "sub dir")
        self.assertEqual(norm(out["worktree"]), norm(r.pool() / "agy-T1"))
        again = r.ensure_ok("T1", cwd=out["worktree"])  # from inside the worktree: same main checkout
        self.assertEqual((norm(again["worktree"]), again["created"]), (norm(out["worktree"]), False))


class WorktreeReuseTest(unittest.TestCase):
    def test_agy_worktree_reuse(self):
        r = Repo(self)
        # second call
        r.add("T1")
        first = r.ensure_ok("T1")
        second = r.ensure_ok("T1")
        self.assertEqual((norm(second["worktree"]), second["branch"], second["created"]),
                         (norm(first["worktree"]), "agy/T1", False))
        # t.worktree recorded by Core (Claude-style worktree, then sent back for rework)
        r.add("T2")
        claude_wt = r.worktree_add("agent-x2", "work/T2")
        r.submit_from("T2", claude_wt)
        r.sched("fail", "T2", "--reason", "rework")
        r.sched("start", "T2", "--pool", "implement", "--agent", "i-T2")
        self.assertEqual(norm(r.task("T2")["worktree"]), norm(claude_wt))
        out = r.ensure_ok("T2")
        self.assertEqual((norm(out["worktree"]), out["branch"], out["created"]), (norm(claude_wt), "work/T2", False))
        # t.branch checked out in another worktree (the recorded path is gone)
        r.add("T3")
        wt3 = r.worktree_add("agent-x3", "work/T3")
        r.submit_from("T3", wt3)
        r.sched("fail", "T3", "--reason", "rework")
        r.sched("start", "T3", "--pool", "implement", "--agent", "i-T3")
        r.git("worktree", "remove", str(wt3))
        moved = r.worktree_add("other-T3", "work/T3", new=False)
        out = r.ensure_ok("T3")
        self.assertEqual((norm(out["worktree"]), out["branch"], out["created"]), (norm(moved), "work/T3", False))
        # t.branch exists without a worktree -> checked out at the new path
        r.git("worktree", "remove", str(moved))
        out = r.ensure_ok("T3")
        self.assertEqual((norm(out["worktree"]), out["branch"], out["created"]),
                         (norm(r.pool() / "agy-T3"), "work/T3", True))
        # only agy/<ID> exists -> a new worktree on that branch
        r.add("T4")
        r.git("branch", "agy/T4", "integration")
        out = r.ensure_ok("T4")
        self.assertEqual((norm(out["worktree"]), out["branch"], out["created"]),
                         (norm(r.pool() / "agy-T4"), "agy/T4", True))
        self.assertEqual(r.git("rev-parse", "--abbrev-ref", "HEAD", cwd=out["worktree"]), "agy/T4")


class WorktreeAdoptTest(unittest.TestCase):
    def test_agy_worktree_adopt(self):
        r = Repo(self)
        r.add("T1")
        claude_wt = r.worktree_add("agent-x", "claude/x")
        (claude_wt / "src").mkdir()
        (claude_wt / "src" / "미커밋 파일.txt").write_text("keep\n", encoding="utf-8")
        (claude_wt / "README.md").write_text("changed\n", encoding="utf-8")
        out = r.ensure_ok("T1", "--adopt", str(claude_wt))
        self.assertEqual((norm(out["worktree"]), out["branch"], out["created"]), (norm(claude_wt), "claude/x", False))
        self.assertEqual((claude_wt / "src" / "미커밋 파일.txt").read_text(encoding="utf-8"), "keep\n")
        self.assertEqual((claude_wt / "README.md").read_text(encoding="utf-8"), "changed\n")
        self.assertFalse((r.pool() / "agy-T1").exists())
        # relative --adopt path from the main checkout
        out = r.ensure_ok("T1", "--adopt", os.path.join(".claude", "worktrees", "agent-x"))
        self.assertEqual(norm(out["worktree"]), norm(claude_wt))
        # outside .claude/worktrees
        outside = r.tmp / "outside wt"
        r.git("worktree", "add", "-b", "claude/out", str(outside), "integration")
        r.refuse("T1", "--adopt", str(outside), contains=".claude/worktrees/")
        # the worktree of another task in progress
        r.add("O1")
        other = r.worktree_add("agent-o1", "work/O1")
        r.submit_from("O1", other)
        r.refuse("T1", "--adopt", str(other), contains="다른 진행 중 작업")
        # a worktree on the integration branch, on main, detached
        integ = r.worktree_add("agent-integ", "integration", new=False, force=True)
        r.refuse("T1", "--adopt", str(integ), contains="작업 브랜치가 아니다")
        r.git("branch", "main", "integration")
        on_main = r.worktree_add("agent-main", "main", new=False)
        r.refuse("T1", "--adopt", str(on_main), contains="작업 브랜치가 아니다")
        detached = r.pool() / "agent-detached"
        r.git("worktree", "add", "--detach", str(detached), "integration")
        r.refuse("T1", "--adopt", str(detached), contains="detached")
        # a folder that git does not know
        plain = r.pool() / "plain folder"
        plain.mkdir()
        r.refuse("T1", "--adopt", str(plain), contains="git worktree가 아니다")
        self.assertTrue(plain.is_dir())


class WorktreeRefusalTest(unittest.TestCase):
    def test_agy_worktree_refusals(self):
        r = Repo(self)
        r.add("R1", start=False)
        r.refuse("R1", contains="구현 배정(start --pool implement) 뒤에 만든다: READY")
        r.refuse("NOPE", contains="작업이 없다: NOPE")
        r.add("T1")
        squat = r.pool() / "agy-T1"
        squat.mkdir(parents=True)
        (squat / "user file.txt").write_text("mine\n", encoding="utf-8")
        r.refuse("T1", contains="경로가 이미 있다(git worktree가 아님)")
        self.assertEqual((squat / "user file.txt").read_text(encoding="utf-8"), "mine\n")
        self.assertFalse(r.git("branch", "--list", "agy/T1"))
        rc, _, err = r.ensure()
        self.assertEqual(rc, 2)
        # Core failure: a repository without Core, and a broken sched.py
        bare = Repo(self, core=False)
        rc, _, err = bare.ensure("T1")
        self.assertEqual(rc, 2)
        self.assertIn("상태를 읽지 못했다", err)
        sched = r.root / ".claude" / "hooks" / "sched.py"
        saved = sched.read_bytes()
        sched.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
        try:
            rc, _, err = r.ensure("T1")
        finally:
            sched.write_bytes(saved)
        self.assertEqual(rc, 2)
        self.assertIn("상태를 읽지 못했다", err)
        # not a git repository at all
        rc, _, err = r.ensure("T1", cwd=r.tmp)
        self.assertEqual(rc, 2)
        self.assertIn("메인 .git", err)


class WorktreeSubmitCompatTest(unittest.TestCase):
    def test_agy_worktree_submit_compat(self):
        r = Repo(self)
        r.add("T1")
        out = r.ensure_ok("T1")
        wt = Path(out["worktree"])
        r.submit_from("T1", wt, name="한글 파일.txt")
        t = r.task("T1")
        self.assertEqual(t["state"], "VERIFYING")
        self.assertEqual(norm(t["worktree"]), norm(out["worktree"]))
        self.assertEqual(t["branch"], "agy/T1")
        self.assertEqual(t["head"], r.git("rev-parse", "agy/T1"))


if __name__ == "__main__":
    unittest.main()
