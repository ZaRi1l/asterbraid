"""Phase 0 regression tests: SKIP_PARTS relative check, finalize lock release,
atomic dashboard HTML write, and sched status --brief terminal task summary."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = ROOT / "asterbraid"
HOOKS = PRODUCT / ".claude" / "hooks"


def run(cmd, cwd, check=True):
    return subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=check,
    )


def init_git_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    run(["git", "init", "-b", "main"], path)
    run(["git", "config", "user.email", "test@example.com"], path)
    run(["git", "config", "user.name", "Test"], path)
    (path / "README.md").write_text("hello\n", encoding="utf-8")
    run(["git", "add", "README.md"], path)
    run(["git", "commit", "-m", "init"], path)


class TestPhase0Fixes(unittest.TestCase):
    def test_installer_works_when_template_is_inside_worktrees_dir(self):
        """D-01 / H-5: SKIP_PARTS must inspect relative path, not absolute parent dirs."""
        with tempfile.TemporaryDirectory() as tmp:
            tpl_copy = Path(tmp) / "worktrees" / "agent-1" / "asterbraid"
            shutil.copytree(PRODUCT, tpl_copy, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
            target = Path(tmp) / "target-repo"
            init_git_repo(target)

            res = run([sys.executable, str(tpl_copy / "asterbraid.py"), "install", str(target), "--yes"], tpl_copy)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertTrue((target / ".claude" / "hooks" / "sched.py").is_file())
            self.assertTrue((target / ".claude" / "asterbraid.lock.json").is_file())

    def test_status_brief_summarizes_terminal_tasks(self):
        """sched status --brief summarizes COMPLETED/CANCELLED and lists only active tasks."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            init_git_repo(repo)
            run([sys.executable, str(PRODUCT / "asterbraid.py"), "install", str(repo), "--yes"], PRODUCT)
            run(["git", "switch", "-c", "integration"], repo)
            sched = repo / ".claude" / "hooks" / "sched.py"
            run([sys.executable, str(sched), "init"], repo)
            run([sys.executable, str(sched), "add", "--id", "T-DONE", "--title", "Done task", "--criteria", "ok", "--paths", "a.py", "--profile", "fast"], repo)
            run([sys.executable, str(sched), "add", "--id", "T-CANCEL", "--title", "Cancelled task", "--criteria", "ok", "--paths", "b.py", "--profile", "fast"], repo)
            run([sys.executable, str(sched), "add", "--id", "T-ACTIVE", "--title", "Active task", "--criteria", "ok", "--paths", "c.py", "--profile", "fast"], repo)
            run([sys.executable, str(sched), "cancel", "T-CANCEL", "--reason", "not needed"], repo)

            # Mark T-DONE as COMPLETED directly in state.json to test brief summary formatting
            state_path = repo / ".git" / "claude-auto" / "state.json"
            st = json.loads(state_path.read_text(encoding="utf-8"))
            st["tasks"]["T-DONE"]["state"] = "COMPLETED"
            state_path.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")

            brief = run([sys.executable, str(sched), "status", "--brief"], repo)
            self.assertIn("COMPLETED=1", brief.stdout)
            self.assertIn("CANCELLED=1", brief.stdout)
            self.assertIn("T-ACTIVE", brief.stdout)
            self.assertNotIn("T-DONE", brief.stdout)
            self.assertNotIn("T-CANCEL", brief.stdout)

            full = run([sys.executable, str(sched), "status"], repo)
            self.assertIn("T-DONE", full.stdout)
            self.assertIn("T-CANCEL", full.stdout)
            self.assertIn("T-ACTIVE", full.stdout)

            as_json = run([sys.executable, str(sched), "status", "--brief", "--json"], repo)
            parsed = json.loads(as_json.stdout)
            self.assertEqual(len(parsed["tasks"]), 3)

    def test_dashboard_uses_atomic_write(self):
        """D-10: sched dashboard writes previews/index.html atomically without leaving .tmp files."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            init_git_repo(repo)
            run([sys.executable, str(PRODUCT / "asterbraid.py"), "install", str(repo), "--yes"], PRODUCT)
            run(["git", "switch", "-c", "integration"], repo)
            sched = repo / ".claude" / "hooks" / "sched.py"
            run([sys.executable, str(sched), "init"], repo)
            res = run([sys.executable, str(sched), "dashboard"], repo)
            data = json.loads(res.stdout)
            out = Path(data["dashboard"])
            self.assertTrue(out.is_file())
            self.assertEqual(list(out.parent.glob("*.tmp")), [])

    def test_finalize_releases_state_lock_during_verify(self):
        """D-02: finalize.py must not hold state.lock while verify.py runs."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            init_git_repo(repo)
            run([sys.executable, str(PRODUCT / "asterbraid.py"), "install", str(repo), "--yes"], PRODUCT)
            run(["git", "switch", "-c", "integration"], repo)

            # Configure verify.config.json to run a tiny check that asserts state.lock is NOT present
            lock_probe = repo / "probe_lock.py"
            lock_probe.write_text(
                "import pathlib, sys\n"
                "lock = pathlib.Path('.git/claude-auto/state.lock')\n"
                "if lock.exists():\n"
                "    print('FAIL: state.lock still held during verify', file=sys.stderr)\n"
                "    sys.exit(1)\n"
                "print('OK')\n",
                encoding="utf-8",
            )
            vcfg = repo / ".claude" / "hooks" / "verify.config.json"
            cfg = json.loads(vcfg.read_text(encoding="utf-8"))
            cfg["test_command"] = [sys.executable, "probe_lock.py"]
            cfg["success_pattern"] = "^OK\\b"
            vcfg.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            run(["git", "add", "."], repo)
            run(["git", "commit", "-m", "setup verify probe"], repo)

            sched = repo / ".claude" / "hooks" / "sched.py"
            finalize = repo / ".claude" / "hooks" / "finalize.py"
            run([sys.executable, str(sched), "init"], repo)
            run([sys.executable, str(sched), "add", "--id", "T-1", "--title", "Done", "--criteria", "ok", "--paths", "README.md", "--profile", "fast"], repo)
            state_path = repo / ".git" / "claude-auto" / "state.json"
            st = json.loads(state_path.read_text(encoding="utf-8"))
            st["tasks"]["T-1"]["state"] = "COMPLETED"
            st["tasks"]["T-1"]["head"] = None
            state_path.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")

            res = run([sys.executable, str(finalize), "--target", "main", "--apply"], repo, check=False)
            self.assertEqual(res.returncode, 0, res.stdout + "\n" + res.stderr)
            self.assertIn("SUCCESS", res.stdout)


if __name__ == "__main__":
    unittest.main()
