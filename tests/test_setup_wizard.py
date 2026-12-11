"""setup-asterbraid.py (SETUP-WIZARD) tests.

Every case runs the wizard as a subprocess against folders in a temporary directory outside this
repository (names with spaces and Korean). asterbraid.py install/update run for real.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LOCK = ".claude/asterbraid.lock.json"
GIT_LOCATION_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX"}


def env() -> dict:
    e = {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_VARS}
    e["PYTHONIOENCODING"] = "utf-8"
    return e


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          cwd=str(cwd), env=env(), capture_output=True, text=True, encoding="utf-8")


def copy_source(dst: Path) -> None:
    """Copy what the wizard calls, so it never runs from inside this repository (whose worktree path
    contains `worktrees`, a part asterbraid.py skips)."""
    ignore = shutil.ignore_patterns("__pycache__", "node_modules")
    shutil.copy2(str(REPO / "setup-asterbraid.py"), str(dst / "setup-asterbraid.py"))
    shutil.copytree(str(REPO / "asterbraid"), str(dst / "asterbraid"), ignore=ignore)
    for name in ("capabilities.py", "capabilities.json"):
        shutil.copy2(str(REPO / "integrations" / name), str(dst / "integrations" / name))
    for name in ("agy", "web"):
        shutil.copytree(str(REPO / "integrations" / name), str(dst / "integrations" / name), ignore=ignore)


def setUpModule():
    global SRC_TMP, SRC, WIZARD, WEB_LAUNCHER
    SRC_TMP = Path(tempfile.mkdtemp(prefix="ab setup src "))
    SRC = SRC_TMP / "Aster Braid 원본"
    (SRC / "integrations").mkdir(parents=True)
    copy_source(SRC)
    WIZARD = SRC / "setup-asterbraid.py"
    WEB_LAUNCHER = SRC / "integrations" / "web" / "launcher.py"


def tearDownModule():
    shutil.rmtree(str(SRC_TMP), ignore_errors=True)


def wizard(*args: str, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(WIZARD), *args], input=stdin, env=env(), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=600)


def branch(p: Path) -> str:
    return git(p, "symbolic-ref", "--short", "HEAD").stdout.strip()


class SetupWizardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ab setup 마법사 "))
        self.assertNotIn(str(REPO).lower(), str(self.tmp.resolve()).lower())

    def tearDown(self):
        def onerror(func, path, _exc):
            os.chmod(path, 0o700)
            func(path)
        shutil.rmtree(str(self.tmp), onerror=onerror)

    def make_repo(self, name: str = "진행 중") -> Path:
        p = self.tmp / name
        p.mkdir()
        self.assertEqual(git(p, "init", "-b", "main").returncode, 0)
        (p / "app.txt").write_text("기존 내용\n", encoding="utf-8")
        git(p, "add", "app.txt")
        self.assertEqual(git(p, "commit", "-m", "init").returncode, 0)
        return p

    def assertRefused(self, proc, text: str):
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("거부", proc.stderr)
        self.assertIn(text, proc.stderr)

    # --- 새 프로젝트

    def test_new_project_missing_folder(self):
        target = self.tmp / "새 프로젝트" / "앱"
        proc = wizard("--target", str(target), "--yes", "--no-agy", "--no-web")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue((target / LOCK).is_file())
        self.assertTrue((target / ".claude" / "hooks" / "sched.py").is_file())
        self.assertEqual(branch(target), "integration")
        self.assertNotEqual(git(target, "rev-parse", "--verify", "-q", "HEAD").returncode, 0, "커밋이 없어야 한다")
        self.assertIn("claude --agent manager", proc.stdout)
        self.assertIn("server.py", proc.stdout)

    def test_new_project_empty_folder_interactive_path(self):
        target = self.tmp / "빈 폴더"
        target.mkdir()
        # 경로, agy 질문(n), web 질문(n). asterbraid.py는 터미널이 아니라 미리보기만 하므로 적용되지 않는다
        proc = wizard(stdin="{}\nn\nn\n".format(target))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(branch(target), "integration")
        self.assertFalse((target / LOCK).exists())
        self.assertIn("적용되지 않았다", proc.stderr)

    # --- 진행 중 Git

    def test_existing_repo_main_switches_to_integration(self):
        p = self.make_repo()
        head = git(p, "rev-parse", "HEAD").stdout.strip()
        proc = wizard("--target", str(p), "--yes", "--no-agy", "--no-web")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(branch(p), "integration")
        self.assertEqual(git(p, "rev-parse", "HEAD").stdout.strip(), head)
        self.assertEqual(git(p, "rev-list", "--count", "--all").stdout.strip(), "1")
        self.assertEqual((p / "app.txt").read_text(encoding="utf-8"), "기존 내용\n")
        self.assertTrue((p / LOCK).is_file())

    def test_existing_integration_branch_is_reused(self):
        p = self.make_repo()
        git(p, "branch", "integration")
        proc = wizard("--target", str(p), "--yes", "--no-agy", "--no-web")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(branch(p), "integration")

    def test_existing_repo_decline_switch_keeps_main(self):
        p = self.make_repo()
        # 브랜치 전환 n, agy n, web n
        proc = wizard("--target", str(p), stdin="n\nn\nn\n")
        self.assertEqual(branch(p), "main")
        self.assertIn("manager가 시작 준비에서", proc.stdout)

    def test_dirty_repo_refused(self):
        p = self.make_repo()
        (p / "app.txt").write_text("바뀜\n", encoding="utf-8")
        proc = wizard("--target", str(p), "--yes")
        self.assertRefused(proc, "커밋 안 된 변경")
        self.assertEqual(branch(p), "main")
        self.assertFalse((p / ".claude").exists())

    def test_subfolder_refused(self):
        p = self.make_repo()
        sub = p / "src"
        sub.mkdir()
        proc = wizard("--target", str(sub), "--yes")
        self.assertRefused(proc, "하위 폴더")
        self.assertFalse((sub / ".git").exists())
        self.assertFalse((sub / ".claude").exists())
        proc = wizard("--target", str(p / "없는 폴더"), "--yes")
        self.assertRefused(proc, "하위 폴더")
        self.assertFalse((p / "없는 폴더").exists())

    def test_linked_worktree_refused(self):
        p = self.make_repo()
        wt = self.tmp / "작업 트리"
        self.assertEqual(git(p, "worktree", "add", "-b", "w", str(wt)).returncode, 0)
        proc = wizard("--target", str(wt), "--yes")
        self.assertRefused(proc, "worktree")

    def test_already_installed_runs_update(self):
        p = self.make_repo()
        self.assertEqual(wizard("--target", str(p), "--yes", "--no-agy", "--no-web").returncode, 0)
        git(p, "add", "-A")
        self.assertEqual(git(p, "commit", "-m", "asterbraid").returncode, 0)
        proc = wizard("--target", str(p), "--yes", "--no-agy", "--no-web")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("이미 AsterBraid가 설치돼 있다", proc.stdout)
        self.assertIn("asterbraid.py update", proc.stdout)
        # 거절하면 아무것도 부르지 않는다
        proc = wizard("--target", str(p), "--no-agy", "--no-web", stdin="n\n")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertNotIn("== asterbraid.py", proc.stdout)

    # --- 비 Git 폴더

    def test_non_git_folder_git_init(self):
        p = self.tmp / "파일 있음"
        p.mkdir()
        (p / "notes.txt").write_text("메모\n", encoding="utf-8")
        proc = wizard("--target", str(p), "--yes", "--no-agy", "--no-web")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue((p / ".git").is_dir())
        self.assertNotEqual(git(p, "rev-parse", "--verify", "-q", "HEAD").returncode, 0, "커밋이 없어야 한다")
        self.assertEqual((p / "notes.txt").read_text(encoding="utf-8"), "메모\n")
        self.assertTrue((p / LOCK).is_file())

    def test_non_git_folder_decline_init(self):
        p = self.tmp / "파일 있음"
        p.mkdir()
        (p / "notes.txt").write_text("메모\n", encoding="utf-8")
        proc = wizard("--target", str(p), "--no-agy", "--no-web", stdin="n\n")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertFalse((p / ".git").exists())
        self.assertFalse((p / ".claude").exists())

    # --- 경로 거부

    def test_unsafe_characters_refused(self):
        for ch in ('"', "%", "$", "`", "!", "^", "&", "|", "<", ">", "\n"):
            target = str(self.tmp / "a{}b".format(ch))
            proc = wizard("--target", target, "--yes")
            self.assertRefused(proc, "쓸 수 없는 문자")
        self.assertEqual(list(self.tmp.iterdir()), [])
        proc = wizard(stdin="{}\n".format(self.tmp / "a&b"))
        self.assertRefused(proc, "쓸 수 없는 문자")

    def test_asterbraid_repo_refused(self):
        # the copy the wizard runs from, its inside and its parent
        for target in (SRC, SRC / "asterbraid", SRC / "새 폴더", SRC.parent):
            proc = wizard("--target", str(target), "--yes")
            self.assertRefused(proc, "AsterBraid")
        self.assertFalse((SRC / "새 폴더").exists())
        # this repository itself matches the original template pattern
        for target in (REPO, REPO / "tests"):
            self.assertEqual(wizard("--target", str(target), "--yes").returncode, 2)

    def template_repo(self, name: str, files) -> Path:
        """A clean Git repository shaped like the original harness-templates (hooks only under asterbraid/)."""
        t = self.tmp / name
        for rel in files:
            (t / rel).parent.mkdir(parents=True, exist_ok=True)
            (t / rel).write_text("", encoding="utf-8")
        self.assertEqual(git(t, "init", "-b", "main").returncode, 0)
        git(t, "add", "-A")
        self.assertEqual(git(t, "commit", "-m", "template").returncode, 0)
        self.assertEqual(git(t, "status", "--porcelain").stdout, "")
        return t

    def test_template_repo_pattern_refused(self):
        shapes = {
            "harness-templates": ("asterbraid/asterbraid.py", "asterbraid/.claude/hooks/sched.py"),
            "설치기만": ("asterbraid/asterbraid.py",),
            "훅만": ("asterbraid/.claude/hooks/sched.py",),
        }
        for name, files in shapes.items():
            t = self.template_repo(name, files)
            head = git(t, "rev-parse", "HEAD").stdout
            for target in (t, t / "asterbraid", t / "sub"):
                proc = wizard("--target", str(target), "--yes", "--no-agy", "--no-web")
                self.assertRefused(proc, "원본 템플릿")
            self.assertFalse((t / "sub").exists())
            self.assertFalse((t / ".claude").exists())
            self.assertFalse((t / LOCK).exists())
            self.assertEqual(branch(t), "main")
            self.assertEqual(git(t, "rev-parse", "HEAD").stdout, head)

    def test_home_and_drive_root_refused(self):
        self.assertRefused(wizard("--target", str(Path.home()), "--yes"), "홈 폴더")
        self.assertRefused(wizard("--target", self.tmp.anchor, "--yes"), "드라이브 루트")

    def test_link_refused(self):
        real = self.tmp / "실제"
        real.mkdir()
        link = self.tmp / "링크"
        if os.name == "nt":
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True)
            if made.returncode != 0:
                self.skipTest("junction을 만들 수 없다")
        else:
            os.symlink(str(real), str(link))
        proc = wizard("--target", str(link), "--yes")
        self.assertRefused(proc, "링크")
        self.assertFalse((real / ".git").exists())
        if os.name == "nt":
            os.rmdir(str(link))

    # --- agy·web

    def test_agy_and_web(self):
        target = self.tmp / "agy 프로젝트"
        proc = wizard("--target", str(target), "--yes", "--agy", "--web")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue((target / ".agents" / "asterbraid" / "ab-agy.cmd").is_file())
        self.assertIn("ab-agy.cmd", proc.stdout)
        if WEB_LAUNCHER.is_file():
            self.assertIn("== 웹 관제 설치 ==", proc.stdout)
        else:
            self.assertIn("launcher.py)가 아직 없어 건너뛴다", proc.stdout)
            self.assertIn("server.py", proc.stdout)
        self.assertEqual(branch(target), "integration")
        self.assertNotEqual(git(target, "rev-parse", "--verify", "-q", "HEAD").returncode, 0)


if __name__ == "__main__":
    unittest.main()
