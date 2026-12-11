"""ab-web launcher installer tests (WEB-LAUNCH): integrations/web/launcher.py.

Every test works in a temporary Git repository outside this repository whose path has a space and
Hangul. The server is never started: the generated files are checked by content.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LAUNCHER = REPO / "integrations" / "web" / "launcher.py"
SERVER = REPO / "integrations" / "web" / "server.py"
GIT_LOCATION_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX"}
EXCLUDE_BLOCK = ("# asterbraid-web begin (launcher.py가 관리한다)\n/ab-web.cmd\n/ab-web\n"
                 "# asterbraid-web end\n").encode("utf-8")


def load_launcher():
    spec = importlib.util.spec_from_file_location("web_launcher_under_test", str(LAUNCHER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


launcher = load_launcher()


def base_env() -> dict:
    return {k: v for k, v in os.environ.items() if k.upper() not in GIT_LOCATION_VARS}


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-c", "user.name=AB Test", "-c", "user.email=ab@example.invalid",
                           "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", "-C", str(cwd)] + list(args),
                          capture_output=True, env=base_env(), stdin=subprocess.DEVNULL, timeout=60)
    if proc.returncode != 0:
        raise AssertionError("git {} failed: {}".format(args, proc.stderr.decode("utf-8", "replace")))
    return proc.stdout.decode("utf-8")


def tree(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if rel.startswith(".git/") and rel != ".git/info/exclude":
            continue
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "<dir>"
    return out


class LauncherTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ab web 실행 "))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.repo = self.make_repo(self.tmp / "내 프로젝트 repo")

    def make_repo(self, path: Path) -> Path:
        path.mkdir(parents=True)
        git(path, "init", "-q")
        (path / "app.py").write_bytes(b"print('hi')\n")
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", "init")
        return path.resolve()

    def cli(self, action: str, target: Path):
        proc = subprocess.run([sys.executable, str(LAUNCHER), action, "--target", str(target)],
                              capture_output=True, env=base_env(), stdin=subprocess.DEVNULL, timeout=120)
        return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

    def ok(self, action: str, target: Path = None) -> dict:
        code, out, err = self.cli(action, target or self.repo)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def check(self):
        code, out, _ = self.cli("check", self.repo)
        return code, json.loads(out)

    def exclude(self) -> bytes:
        path = self.repo / ".git" / "info" / "exclude"
        return path.read_bytes() if path.exists() else b""


class WebLauncherTest(LauncherTestBase):
    def test_install_writes_both_files_and_exclude(self):
        result = self.ok("install")
        self.assertEqual(result["installed"], ["ab-web.cmd", "ab-web"])
        self.assertEqual((result["unchanged"], result["root"]), (0, str(self.repo)))
        cmd = (self.repo / "ab-web.cmd").read_bytes().decode("utf-8")
        sh = (self.repo / "ab-web").read_bytes().decode("utf-8")
        # cmd: CRLF, quoted absolute paths, arguments passed through; UTF-8 code page for the Hangul path.
        self.assertTrue(cmd.startswith("@rem asterbraid-web launcher"))
        self.assertIn("\r\n@chcp 65001 >nul\r\n", cmd)
        self.assertTrue(cmd.endswith('@uv run --no-project python "{}" --project "{}" %*\r\n'.format(
            SERVER, self.repo)))
        self.assertNotIn("\n", cmd.replace("\r\n", ""))
        # sh: shebang, forward-slash paths in double quotes, "$@".
        server_sh = SERVER.as_posix() if os.name == "nt" else str(SERVER)
        root_sh = self.repo.as_posix() if os.name == "nt" else str(self.repo)
        self.assertTrue(sh.startswith("#!/bin/sh\n"))
        self.assertTrue(sh.endswith('exec uv run --no-project python "{}" --project "{}" "$@"\n'.format(
            server_sh, root_sh)))
        self.assertNotIn("\r", sh)
        if os.name != "nt":
            self.assertEqual(os.stat(str(self.repo / "ab-web")).st_mode & 0o777, 0o755)
        # Hidden from git, nothing staged.
        self.assertEqual(self.exclude().count(EXCLUDE_BLOCK), 1)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.check(), (0, {"ok": True, "problems": []}))

    def test_ascii_path_has_no_codepage_line(self):
        ascii_tmp = Path(tempfile.mkdtemp(prefix="abweb-"))
        self.addCleanup(shutil.rmtree, str(ascii_tmp), True)
        repo = self.make_repo(ascii_tmp / "ascii repo")
        self.ok("install", repo)
        cmd = (repo / "ab-web.cmd").read_bytes().decode("utf-8")
        if all(ord(c) < 128 for c in str(SERVER) + str(repo)):
            self.assertNotIn("chcp", cmd)
        self.assertTrue(launcher.is_ours("ab-web.cmd", cmd.encode("utf-8")))

    def test_install_is_idempotent(self):
        self.ok("install")
        before = tree(self.repo)
        mtimes = {n: (self.repo / n).stat().st_mtime_ns for n in ("ab-web", "ab-web.cmd")}
        again = self.ok("install")
        self.assertEqual((again["installed"], again["unchanged"]), ([], 2))
        self.assertEqual(tree(self.repo), before)
        self.assertEqual({n: (self.repo / n).stat().st_mtime_ns for n in mtimes}, mtimes)

    def test_exclude_keeps_other_lines_and_other_blocks(self):
        exclude = self.repo / ".git" / "info" / "exclude"
        original = "# 사용자 줄\r\n# asterbraid-agy begin (install.py가 관리한다)\n/.agents/\n# asterbraid-agy end\n*.log".encode(
            "utf-8")
        exclude.write_bytes(original)
        self.ok("install")
        self.assertEqual(exclude.read_bytes(), original + b"\n" + EXCLUDE_BLOCK)
        self.ok("uninstall")
        self.assertEqual(exclude.read_bytes(), original + b"\n")
        # A broken block is refused and nothing is written.
        exclude.write_bytes(b"a\n" + EXCLUDE_BLOCK.splitlines(True)[0])
        before = tree(self.repo)
        code, _, err = self.cli("install", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("exclude", err)
        self.assertEqual(tree(self.repo), before)

    def test_check_codes(self):
        # 1: not installed.
        code, report = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(report["problems"], [{"kind": "missing", "path": "ab-web.cmd"},
                                              {"kind": "missing", "path": "ab-web"},
                                              {"kind": "exclude", "path": ".git/info/exclude"}])
        self.ok("install")
        # 1: changed by hand.
        (self.repo / "ab-web").write_bytes(b"#!/bin/sh\necho mine\n")
        self.assertEqual(self.check(), (1, {"ok": False, "problems": [{"kind": "modified", "path": "ab-web"}]}))
        # 1: generated for another path (project or AsterBraid moved); install fixes it.
        (self.repo / "ab-web").unlink()
        self.ok("install")
        cmd = self.repo / "ab-web.cmd"
        cmd.write_bytes(cmd.read_bytes().replace(str(self.repo).encode("utf-8"), b"D:\\old place"))
        self.assertEqual(self.check(), (1, {"ok": False, "problems": [{"kind": "moved", "path": "ab-web.cmd"}]}))
        self.assertEqual(self.ok("install")["installed"], ["ab-web.cmd"])
        self.assertEqual(self.check()[0], 0)
        # 2: not a target (subfolder, not Git).
        (self.repo / "sub").mkdir()
        code, out, err = self.cli("check", self.repo / "sub")
        self.assertEqual(code, 2)
        self.assertFalse(json.loads(out)["ok"])
        self.assertIn("루트가 아니다", err)

    def test_refuses_non_git_and_unsafe_paths(self):
        cases = [self.tmp / "git 아님"]
        cases[0].mkdir()
        for name in ("a&b", "a^b", "a!b", "a%b", "a$b", "a`b"):
            try:
                cases.append(self.make_repo(self.tmp / name))
            except OSError:  # a name the file system refuses is not a case here
                continue
        for target in cases:
            with self.subTest(target=target.name):
                before = tree(target)
                code, out, err = self.cli("install", target)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("거부", err)
                self.assertEqual(tree(target), before)
                self.assertFalse((target / "ab-web.cmd").exists())
        for target in cases[1:]:
            self.assertIn("쓸 수 없는 문자", self.cli("install", target)[2])

    def test_refuses_linked_worktree(self):
        wt = self.tmp / "작업 wt"
        git(self.repo, "worktree", "add", "-q", "-b", "wt", str(wt))
        code, _, err = self.cli("install", wt)
        self.assertEqual(code, 2)
        self.assertIn("메인 체크아웃이 아니다", err)
        self.assertFalse((wt / "ab-web.cmd").exists())

    def test_refuses_foreign_and_tracked_files(self):
        (self.repo / "ab-web").write_bytes(b"#!/bin/sh\necho mine\n")
        before = tree(self.repo)
        code, _, err = self.cli("install", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("ab-web이 만들지 않았거나", err)
        self.assertEqual(tree(self.repo), before)
        (self.repo / "ab-web").unlink()
        # A tracked file is refused even when its content is ours.
        self.ok("install")
        git(self.repo, "add", "-f", "ab-web.cmd")
        git(self.repo, "commit", "-q", "-m", "track")
        before = tree(self.repo)
        code, _, err = self.cli("install", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("git이 추적하는 파일이다: ab-web.cmd", err)
        self.assertEqual(tree(self.repo), before)
        self.assertIn({"kind": "tracked", "path": "ab-web.cmd"}, self.check()[1]["problems"])
        # uninstall never deletes a tracked file.
        result = self.ok("uninstall")
        self.assertEqual((result["removed"], result["kept"]), (["ab-web"], ["ab-web.cmd"]))
        self.assertTrue((self.repo / "ab-web.cmd").exists())

    def test_refuses_link(self):
        target = self.tmp / "다른 곳.txt"
        target.write_bytes(b"x\n")
        try:
            os.symlink(str(target), str(self.repo / "ab-web"))
        except (OSError, NotImplementedError):
            if os.name != "nt":
                raise
            # Windows without symlink rights: a directory junction is a reparse point too.
            os.makedirs(str(self.tmp / "jt"))
            proc = subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(self.repo / "ab-web"), str(self.tmp / "jt")],
                                  capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        code, _, err = self.cli("install", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("링크", err)
        self.assertEqual(target.read_bytes(), b"x\n")

    def test_uninstall_keeps_changed_files(self):
        exclude_before = self.exclude()
        self.ok("install")
        (self.repo / "ab-web.cmd").write_bytes(b"@echo mine\r\n")
        result = self.ok("uninstall")
        self.assertEqual(result, {"removed": ["ab-web"], "kept": ["ab-web.cmd"]})
        self.assertEqual((self.repo / "ab-web.cmd").read_bytes(), b"@echo mine\r\n")
        self.assertFalse((self.repo / "ab-web").exists())
        self.assertNotIn(b"asterbraid-web", self.exclude())
        self.assertEqual(self.exclude(), exclude_before)
        # Nothing installed: nothing removed, still 0.
        (self.repo / "ab-web.cmd").unlink()
        self.assertEqual(self.ok("uninstall"), {"removed": [], "kept": []})

    def test_install_hint(self):
        hint = launcher.install_hint(self.repo)
        self.assertEqual(hint, 'uv run --no-project python "{}" install --target "{}"'.format(LAUNCHER, self.repo))


if __name__ == "__main__":
    unittest.main()
