"""agy installer tests (N-OVERLAY, IN-1..IN-10).

Contract: docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md §5.2 and §14 (N-OVERLAY rows).
Every test works in a temporary Git repository outside this repository (folder names with spaces and
Korean). Core is a stub `.claude/hooks/sched.py` that only answers `owner status`; the source folder
is a fake copy of integrations/agy with stub runtime files (N-HOOKS/N-CAPS files are not needed).
A fake agy is first on PATH for every subprocess; it writes invoked.txt if anything runs it.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
AGY_SRC = REPO / "integrations" / "agy"
TEMPLATE_CLAUDE = REPO / "asterbraid" / ".claude"
GIT_LOCATION_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX"}
HOME_VARS = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME")


def load_install():
    spec = importlib.util.spec_from_file_location("agy_install_under_test", str(AGY_SRC / "install.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


install = load_install()

EXPECTED_OWNED = [
    ".agents/agents/manager.md", ".agents/agents/implementer.md", ".agents/agents/verifier.md",
    ".agents/agents/architect.md", ".agents/agents/researcher.md", ".agents/agents/designer.md",
    ".agents/agents/asterbraid-explore.md", ".agents/rules/asterbraid.md", ".agents/hooks.json",
    ".agents/asterbraid/hook.py", ".agents/asterbraid/agy_rules.py", ".agents/asterbraid/ab.py",
    ".agents/asterbraid/settings.json", ".agents/asterbraid/session.py", ".agents/asterbraid/worktree.py",
    ".agents/asterbraid/capabilities.py", ".agents/asterbraid/capabilities.json",
    ".agents/asterbraid/ab-agy.cmd", ".agents/asterbraid/ab-agy", ".agents/asterbraid/manifest.json",
]
EXCLUDE_BLOCK = (
    "# asterbraid-agy begin (install.py가 관리한다)\n"
    "/.agents/asterbraid/\n"
    "/.agents/hooks.json\n"
    "/.agents/rules/asterbraid.md\n"
    "/.agents/agents/manager.md\n"
    "/.agents/agents/implementer.md\n"
    "/.agents/agents/verifier.md\n"
    "/.agents/agents/architect.md\n"
    "/.agents/agents/researcher.md\n"
    "/.agents/agents/designer.md\n"
    "/.agents/agents/asterbraid-explore.md\n"
    "/.asterbraid-tmp/\n"
    "# asterbraid-agy end\n"
).encode("utf-8")

WEB_BLOCK = ("# asterbraid-web begin (launcher.py가 관리한다)\n/ab-web.cmd\n/ab-web\n"
             "# asterbraid-web end\n").encode("utf-8")
WEB_OK = {"ok": True, "problems": []}
CHECK_OK = {"ok": True, "problems": [], "web": WEB_OK}

STUB_SCHED = """import json, sys
MODE = {mode!r}
if sys.argv[1:3] == ["owner", "status"]:
    if MODE == "fail":
        sys.stderr.write("unknown command owner\\n")
        sys.exit(2)
    if MODE == "garbage":
        print("not json")
        sys.exit(0)
    print(json.dumps({{"kind": MODE, "epoch": 0}}))
    sys.exit(0)
sys.exit(2)
"""

RUNTIME_STUBS = {
    "hooks/hook.py": b"# stub hook (N-HOOKS)\n",
    "hooks/agy_rules.py": b"# stub agy_rules (N-HOOKS)\n",
    "hooks/ab.py": b"# stub ab (N-HOOKS)\n",
    "hooks/settings.json": b'{"permissions": {"deny": [], "ask": []}}\n',
    "session.py": "# stub session (N-CAPS) 한글\r\n".encode("utf-8"),
    "worktree.py": b"# stub worktree (N-CAPS)\n",
    "../capabilities.py": b"# stub capabilities (N-CAPS)\n",
    "../capabilities.json": b'{"schema": 1, "rows": []}\n',
}


def base_env() -> dict:
    return {k: v for k, v in os.environ.items() if k.upper() not in GIT_LOCATION_VARS}


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-c", "user.name=AB Test", "-c", "user.email=ab@example.invalid",
                           "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", "-C", str(cwd)] + list(args),
                          capture_output=True, env=base_env(), stdin=subprocess.DEVNULL, timeout=60)
    if proc.returncode != 0:
        raise AssertionError("git {} failed: {}".format(args, proc.stderr.decode("utf-8", "replace")))
    return proc.stdout.decode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tree(root: Path, skip_git: bool = True) -> dict:
    if not root.exists():
        return {}
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if skip_git and (rel == ".git" or rel.startswith(".git/")):
            continue
        out[rel] = sha(p.read_bytes()) if p.is_file() else "<dir>"
    return out


class InstallTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ab agy 설치 "))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        # Fake agy: first on PATH for every subprocess; it must never run.
        self.fake_bin = self.tmp / "fake agy bin"
        self.fake_bin.mkdir()
        (self.fake_bin / "agy.cmd").write_bytes(b'@echo invoked> "%~dp0invoked.txt"\r\n@exit /b 97\r\n')
        posix = self.fake_bin / "agy"
        posix.write_bytes(b'#!/bin/sh\necho invoked > "$(dirname "$0")/invoked.txt"\nexit 97\n')
        os.chmod(str(posix), 0o755)
        self.addCleanup(self.assert_agy_not_invoked)
        # Fake source folder = a copy of integrations/agy (installer + overlay) with stub runtime files.
        self.source = self.tmp / "src 소스" / "integrations" / "agy"
        (self.source / "overlay").parent.mkdir(parents=True)
        shutil.copytree(str(AGY_SRC / "overlay"), str(self.source / "overlay"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(str(AGY_SRC / "install.py"), str(self.source / "install.py"))
        for rel, data in RUNTIME_STUBS.items():
            path = self.source.joinpath(*rel.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        # integrations/web next to the fake source: the real launcher and a stub server.
        web = self.source.parent / "web"
        web.mkdir()
        shutil.copyfile(str(REPO / "integrations" / "web" / "launcher.py"), str(web / "launcher.py"))
        (web / "server.py").write_bytes(b"# stub server (WEB-LAUNCH)\n")
        self.repo = self.make_repo(self.tmp / "내 프로젝트 repo")

    def assert_agy_not_invoked(self):
        self.assertFalse((self.fake_bin / "invoked.txt").exists(), "agy was invoked")

    def make_repo(self, path: Path, mode: str = "legacy-claude") -> Path:
        path.mkdir(parents=True)
        git(path, "init", "-q")
        shutil.copytree(str(TEMPLATE_CLAUDE / "agents"), str(path / ".claude" / "agents"))
        shutil.copyfile(str(TEMPLATE_CLAUDE / "asterbraid.md"), str(path / ".claude" / "asterbraid.md"))
        (path / ".claude" / "hooks").mkdir()
        self.set_core(path, mode)
        (path / "CLAUDE.md").write_bytes("# 프로젝트\r\n\r\n@.claude/asterbraid.md\r\n".encode("utf-8"))
        (path / "src").mkdir()
        (path / "src" / "app.py").write_bytes(b"print('hi')\n")
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", "init")
        return path.resolve()

    def set_core(self, repo: Path, mode: str):
        (repo / ".claude" / "hooks" / "sched.py").write_text(STUB_SCHED.format(mode=mode), encoding="utf-8")

    def env(self, **extra) -> dict:
        env = base_env()
        env["PATH"] = str(self.fake_bin) + os.pathsep + env.get("PATH", "")
        env.update(extra)
        return env

    def cli(self, action: str, target: Path, env: dict = None):
        proc = subprocess.run([sys.executable, str(self.source / "install.py"), action, "--target", str(target)],
                              capture_output=True, env=env or self.env(), stdin=subprocess.DEVNULL, timeout=120)
        return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

    def install_ok(self, target: Path = None) -> dict:
        code, out, err = self.cli("install", target or self.repo)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        return json.loads(out)

    def p(self, rel: str, root: Path = None) -> Path:
        return (root or self.repo).joinpath(*rel.split("/"))

    def snapshot(self, root: Path = None) -> dict:
        root = root or self.repo
        snap = tree(root)
        for rel in (".git/info/exclude", ".git/index"):
            path = root.joinpath(*rel.split("/"))
            snap[rel] = sha(path.read_bytes()) if path.exists() else None
        return snap


class AgyInstallTest(InstallTestBase):
    def test_agy_install_creates_files(self):  # IN-1
        self.assertEqual(list(install.OWNED), EXPECTED_OWNED)
        result = self.install_ok()
        self.assertEqual(result["installed"], EXPECTED_OWNED)
        self.assertEqual(result["unchanged"], 0)
        self.assertEqual(result["root"], str(self.repo))
        self.assertEqual(result["next"], "커밋하지 않는다(로컬 전용). 시작: .agents\\asterbraid\\ab-agy")
        made = {rel for rel, kind in tree(self.repo / ".agents").items() if kind != "<dir>"}
        self.assertEqual(made, {rel[len(".agents/"):] for rel in EXPECTED_OWNED})

        # hooks.json: ASCII, no BOM, JSON, §5.2.4 layout, timeouts, absolute hook path in the command.
        raw = self.p(".agents/hooks.json").read_bytes()
        raw.decode("ascii")
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(raw.endswith(b"}\n"))
        whole = json.loads(raw.decode("ascii"))
        # Top level = one hook *name*, not event names (AGY-DOCS2 §1-1: the event-key layout loaded nothing).
        self.assertEqual(list(whole), ["asterbraid"])
        hooks = whole["asterbraid"]
        self.assertEqual(list(hooks), ["enabled", "PreToolUse", "Stop"])
        self.assertIs(hooks["enabled"], True)
        self.assertEqual(len(hooks["PreToolUse"]), 1)
        self.assertEqual(hooks["PreToolUse"][0]["matcher"], "*")
        pre = hooks["PreToolUse"][0]["hooks"]
        self.assertEqual(len(pre), 1)
        self.assertEqual((pre[0]["type"], pre[0]["timeout"]), ("command", 10))
        self.assertEqual(len(hooks["Stop"]), 1)
        stop = hooks["Stop"][0]
        self.assertEqual((stop["type"], stop["timeout"]), ("command", 20))
        hook_path = str((self.repo / ".agents" / "asterbraid" / "hook.py").resolve())
        self.assertTrue(Path(hook_path).is_absolute())
        prefix = 'uv run --no-project --offline python "'
        self.assertEqual(pre[0]["command"], prefix + hook_path + '" pretool')
        self.assertEqual(stop["command"], prefix + hook_path + '" stop')
        self.assertEqual(raw, (json.dumps(whole, ensure_ascii=True, indent=2) + "\n").encode("ascii"))
        self.assertIn("\\u", raw.decode("ascii"), "non-ASCII path must be escaped")

        # Launchers.
        self.assertEqual(self.p(".agents/asterbraid/ab-agy.cmd").read_bytes(),
                         b'@uv run --no-project --offline python "%~dp0session.py" %*\r\n')
        self.assertEqual(self.p(".agents/asterbraid/ab-agy").read_bytes(),
                         b'#!/bin/sh\nexec uv run --no-project --offline python "$(dirname "$0")/session.py" "$@"\n')
        if os.name != "nt":
            self.assertEqual(os.stat(str(self.p(".agents/asterbraid/ab-agy"))).st_mode & 0o777, 0o755)

        # Runtime files are byte copies; overlay files equal the builder output.
        for src_rel, dst in install.RUNTIME_FILES:
            self.assertEqual(self.p(dst).read_bytes(), RUNTIME_STUBS[src_rel], dst)
        for rel, data in install.build.build_all(self.repo, AGY_SRC / "overlay").items():
            self.assertEqual(self.p(rel).read_bytes(), data, rel)

        # Manifest: format and hashes.
        raw_manifest = self.p(".agents/asterbraid/manifest.json").read_bytes()
        manifest = json.loads(raw_manifest.decode("utf-8"))
        self.assertEqual(raw_manifest, (json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2)
                                        + "\n").encode("utf-8"))
        self.assertEqual(set(manifest), {"schema", "generator", "root", "files", "sources"})
        self.assertEqual((manifest["schema"], manifest["generator"], manifest["root"]), (1, 1, str(self.repo)))
        self.assertEqual(sorted(manifest["files"]), sorted(EXPECTED_OWNED[:-1]))
        for rel, digest in manifest["files"].items():
            self.assertEqual(digest, sha(self.p(rel).read_bytes()), rel)
        self.assertEqual(manifest["sources"], install.build.source_hashes(self.repo))
        self.assertNotIn("at", manifest)

        # Exclude block hides the installed files from git.
        self.assertIn(EXCLUDE_BLOCK, self.p(".git/info/exclude").read_bytes())
        self.assertEqual(git(self.repo, "ls-files", "--others", "--exclude-standard", "-z"), "")
        code, out, err = self.cli("check", self.repo)
        self.assertEqual((code, json.loads(out)), (0, CHECK_OK), err)

    def test_agy_install_leaves_claude_and_home_untouched(self):  # IN-2
        homes = {}
        for var in HOME_VARS:
            home = self.tmp / "가짜 홈" / var.lower()
            home.mkdir(parents=True)
            homes[var] = str(home)
        (self.tmp / "가짜 홈" / "home" / ".gemini").mkdir()
        (self.tmp / "가짜 홈" / "home" / ".gemini" / "settings.json").write_bytes(b"{}\n")
        env = self.env(**homes)
        home_before = tree(self.tmp / "가짜 홈")
        claude_before = tree(self.repo / ".claude")
        claude_md = self.p("CLAUDE.md").read_bytes()
        exclude_before = self.p(".git/info/exclude").read_bytes()
        index_before = self.p(".git/index").read_bytes()
        head_before = git(self.repo, "rev-parse", "HEAD")
        for action in ("install", "check", "install"):
            code, out, err = self.cli(action, self.repo, env)
            self.assertEqual(code, 0, err)
        self.assertEqual(tree(self.repo / ".claude"), claude_before)
        self.assertEqual(self.p("CLAUDE.md").read_bytes(), claude_md)
        self.assertFalse(self.p("AGENTS.md").exists())
        self.assertFalse(self.p("GEMINI.md").exists())
        self.assertFalse(self.p(".gemini").exists())
        self.assertEqual(tree(self.tmp / "가짜 홈"), home_before)
        exclude_after = self.p(".git/info/exclude").read_bytes()
        self.assertEqual(exclude_after, exclude_before + (b"" if exclude_before.endswith(b"\n") else b"\n")
                         + EXCLUDE_BLOCK + WEB_BLOCK)
        self.assertEqual(self.p(".git/index").read_bytes(), index_before)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head_before)
        # Nothing else outside .agents/ changed (apart from the exclude file checked above and ab-web).
        outside = {k: v for k, v in tree(self.repo).items() if not (k == ".agents" or k.startswith(".agents/"))}
        self.assertEqual(set(outside), {".claude", "CLAUDE.md", "src", "src/app.py", "ab-web", "ab-web.cmd"} | {
            ".claude/" + k for k in claude_before})

    def test_agy_install_exclude_keeps_other_lines(self):  # IN-2 (exclude bytes outside the block)
        original = "# 사용자 줄\r\n/.asterbraid-tmp/\r\n*.log".encode("utf-8")  # CRLF, no final newline
        self.p(".git/info/exclude").write_bytes(original)
        self.install_ok()
        after = self.p(".git/info/exclude").read_bytes()
        self.assertEqual(after, original + b"\n" + EXCLUDE_BLOCK + WEB_BLOCK)
        # Reinstall keeps exactly one block; a block in the middle is replaced in place.
        self.p(".git/info/exclude").write_bytes(b"a\n" + EXCLUDE_BLOCK.replace(b"/.asterbraid-tmp/\n", b"") + b"b\n")
        result = self.install_ok()
        self.assertEqual(result["installed"], [])
        self.assertEqual(self.p(".git/info/exclude").read_bytes(), b"a\n" + EXCLUDE_BLOCK + b"b\n" + WEB_BLOCK)
        # A broken block (begin without end) is refused, nothing written.
        self.p(".git/info/exclude").write_bytes(b"a\n" + EXCLUDE_BLOCK.splitlines(True)[0] + b"b\n")
        self.p(".agents/agents/verifier.md").unlink()
        before = self.snapshot()
        code, _, err = self.cli("install", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("exclude", err)
        self.assertEqual(self.snapshot(), before)

    def test_agy_install_refuses_conflicts(self):  # IN-3
        cases = []

        def foreign_hooks():
            self.p(".agents").mkdir()
            self.p(".agents/hooks.json").write_bytes(b"{}\n")
            return [".agents/hooks.json"], "AsterBraid가 만들지 않은 파일이 있다"

        def foreign_manager():
            self.p(".agents/agents").mkdir(parents=True)
            self.p(".agents/agents/manager.md").write_bytes(b"---\nname: manager\n---\nmine\n")
            return [".agents/agents/manager.md"], "AsterBraid가 만들지 않은 파일이 있다"

        def tracked():
            self.p(".agents/rules").mkdir(parents=True)
            self.p(".agents/rules/asterbraid.md").write_bytes(b"team rules\n")
            git(self.repo, "add", ".agents/rules/asterbraid.md")
            git(self.repo, "commit", "-q", "-m", "team rules")
            self.p(".agents/rules/asterbraid.md").unlink()  # tracked but absent from the work tree
            return [".agents/rules/asterbraid.md"], "git이 추적하는 파일이다"

        cases = [foreign_hooks, foreign_manager, tracked]
        for make in cases:
            with self.subTest(case=make.__name__):
                self.repo = self.make_repo(self.tmp / ("충돌 " + make.__name__))
                paths, message = make()
                before = self.snapshot()
                code, out, err = self.cli("install", self.repo)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertTrue(err.startswith("[install] 거부: "), err)
                self.assertEqual(len(err.strip().splitlines()), 1)
                self.assertIn(message, err)
                for rel in paths:
                    self.assertIn(rel, err)
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(self.p(".agents/asterbraid").exists())

    def test_agy_install_preconditions(self):  # IN-4
        def check_refused(target: Path, watched: Path, needle: str = ""):
            before = self.snapshot(watched)
            for action in ("install", "check", "uninstall"):
                code, out, err = self.cli(action, target)
                self.assertEqual(code, 2, (action, out, err))
                self.assertIn("거부", err)
                if needle and action == "install":
                    self.assertIn(needle, err)
            self.assertEqual(self.snapshot(watched), before)

        with self.subTest(case="not a folder"):
            check_refused(self.repo / "CLAUDE.md", self.repo, "대상 폴더가 없다")
            check_refused(self.repo / "없는 폴더", self.repo, "대상 폴더가 없다")
        with self.subTest(case="not a git root"):
            check_refused(self.repo / "src", self.repo, "루트가 아니다")
            plain = self.tmp / "git 아님"
            plain.mkdir()
            check_refused(plain, plain)
        with self.subTest(case="linked worktree"):
            linked = self.tmp / "연결 worktree"
            git(self.repo, "worktree", "add", "-q", "-b", "side", str(linked))
            check_refused(linked, self.repo, "메인 체크아웃이 아니다")
            self.assertFalse((linked / ".agents").exists())
        with self.subTest(case="bare repository"):
            bare = self.tmp / "bare 저장소.git"
            bare.mkdir()
            git(bare, "init", "-q", "--bare")
            check_refused(bare, bare)
        with self.subTest(case="no Core"):
            self.p(".claude/hooks/sched.py").unlink()
            code, _, err = self.cli("install", self.repo)
            self.assertEqual(code, 2)
            self.assertIn(".claude/hooks/sched.py", err)
            self.set_core(self.repo, "legacy-claude")
        with self.subTest(case="missing original"):
            self.p(".claude/agents/designer.md").rename(self.p(".claude/designer.md.bak"))
            before = self.snapshot()
            code, _, err = self.cli("install", self.repo)
            self.assertEqual(code, 2)
            self.assertIn(".claude/agents/designer.md", err)
            self.assertEqual(self.snapshot(), before)
            self.p(".claude/designer.md.bak").rename(self.p(".claude/agents/designer.md"))
        for mode in ("fail", "garbage"):
            with self.subTest(case="Core without owner: " + mode):
                self.set_core(self.repo, mode)
                before = self.snapshot()
                code, _, err = self.cli("install", self.repo)
                self.assertEqual(code, 2)
                self.assertIn("Core가 owner 명령을 모른다(M1 이전). asterbraid.py update 먼저", err)
                self.assertEqual(self.snapshot(), before)
        with self.subTest(case="missing runtime source"):
            self.set_core(self.repo, "legacy-claude")
            (self.source / "worktree.py").unlink()
            before = self.snapshot()
            code, _, err = self.cli("install", self.repo)
            self.assertEqual(code, 2)
            self.assertIn("worktree.py", err)
            self.assertEqual(self.snapshot(), before)

    def test_agy_install_refuses_unsafe_root(self):  # IN-5
        for name, ch in (("a%PATH%b repo", "%"), ("a$HOME b repo", "$"), ("a`b repo", "`")):
            with self.subTest(name=name):
                repo = self.make_repo(self.tmp / name)
                before = self.snapshot(repo)
                for action in ("install", "check", "uninstall"):
                    code, _, err = self.cli(action, repo)
                    self.assertEqual(code, 2, err)
                    self.assertIn("설치 경로에 쓸 수 없는 문자가 있다: " + ch, err)
                self.assertEqual(self.snapshot(repo), before)

    def test_agy_install_update_and_modified(self):  # IN-6
        self.install_ok()
        first = tree(self.repo / ".agents")
        exclude = self.p(".git/info/exclude").read_bytes()
        # Second install: idempotent.
        again = self.install_ok()
        self.assertEqual((again["installed"], again["unchanged"]), ([], len(EXPECTED_OWNED)))
        self.assertEqual(tree(self.repo / ".agents"), first)
        self.assertEqual(self.p(".git/info/exclude").read_bytes(), exclude)
        # Original agent changed: only that overlay (and the manifest) is rewritten.
        with open(str(self.p(".claude/agents/verifier.md")), "ab") as f:
            f.write("\r\n추가 줄\r\n".encode("utf-8"))
        updated = self.install_ok()
        self.assertEqual(updated["installed"], [".agents/agents/verifier.md", ".agents/asterbraid/manifest.json"])
        self.assertEqual(updated["unchanged"], len(EXPECTED_OWNED) - 2)
        after = tree(self.repo / ".agents")
        self.assertEqual({k for k in first if first[k] != after[k]},
                         {"agents/verifier.md", "asterbraid/manifest.json"})
        self.assertIn("추가 줄".encode("utf-8"), self.p(".agents/agents/verifier.md").read_bytes())
        # An installed file edited by hand: refused with the list, nothing written.
        self.p(".agents/agents/manager.md").write_bytes(b"edited\n")
        self.p(".agents/asterbraid/ab.py").write_bytes(b"edited\n")
        with open(str(self.p(".claude/agents/implementer.md")), "ab") as f:
            f.write(b"more\n")
        before = self.snapshot()
        code, out, err = self.cli("install", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("설치 뒤 바뀐 파일이 있다", err)
        self.assertIn(".agents/agents/manager.md", err)
        self.assertIn(".agents/asterbraid/ab.py", err)
        self.assertNotIn("implementer", err)
        self.assertEqual(self.snapshot(), before)
        # A deleted installed file is simply written again.
        self.p(".agents/agents/manager.md").unlink()
        self.p(".agents/asterbraid/ab.py").unlink()
        result = self.install_ok()
        self.assertEqual(result["installed"], [".agents/agents/manager.md", ".agents/agents/implementer.md",
                                               ".agents/asterbraid/ab.py", ".agents/asterbraid/manifest.json"])

    def test_agy_install_upgrades_old_layout(self):
        """N-AGYFIX2: an older install (event-key hooks.json, no `tools`) is stale in check and rewritten by install."""
        self.install_ok()
        hooks_path, manager_path = self.p(".agents/hooks.json"), self.p(".agents/agents/manager.md")
        new = json.loads(hooks_path.read_text("ascii"))["asterbraid"]
        old_hooks = (json.dumps({"PreToolUse": [dict(new["PreToolUse"][0], matcher=".*")], "Stop": new["Stop"]},
                                ensure_ascii=True, indent=2) + "\n").encode("ascii")
        hooks_path.write_bytes(old_hooks)
        lines = manager_path.read_bytes().split(b"\n")
        manager_path.write_bytes(b"\n".join(line for line in lines if not line.startswith(b"tools: ")))
        manifest_path = self.p(".agents/asterbraid/manifest.json")
        manifest = json.loads(manifest_path.read_text("utf-8"))
        for rel, path in ((".agents/hooks.json", hooks_path), (".agents/agents/manager.md", manager_path)):
            manifest["files"][rel] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2) + "\n", "utf-8")

        code, out, _ = self.cli("check", self.repo)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["problems"], [{"kind": "stale", "path": ".agents/agents/manager.md"},
                                                       {"kind": "stale", "path": ".agents/hooks.json"}])
        result = self.install_ok()
        self.assertEqual(result["installed"], [".agents/agents/manager.md", ".agents/hooks.json",
                                               ".agents/asterbraid/manifest.json"])
        self.assertEqual(list(json.loads(hooks_path.read_text("ascii"))), ["asterbraid"])
        self.assertIn(b"\ntools: [read_file, edit_file, write_file, run_command, invoke_subagent, manage_task, "
                      b"send_message, schedule]\n", manager_path.read_bytes())
        code, out, _ = self.cli("check", self.repo)
        self.assertEqual(code, 0, out)

    def test_agy_install_check(self):  # IN-7
        def check(target=None):  # the agy part; the web part is checked in test_agy_install_web_launcher
            code, out, err = self.cli("check", target or self.repo)
            report = json.loads(out) if out else None
            if report is not None:
                self.assertIn("web", report)
                del report["web"]
            return code, report, err

        code, report, _ = check()
        self.assertEqual((code, report), (1, {"ok": False, "problems": ["설치되지 않았다"]}))
        self.install_ok()
        self.assertEqual(check()[:2], (0, {"ok": True, "problems": []}))

        self.p(".agents/asterbraid/session.py").unlink()
        self.assertEqual(check()[:2], (1, {"ok": False, "problems": [
            {"kind": "missing", "path": ".agents/asterbraid/session.py"}]}))
        self.install_ok()

        self.p(".agents/agents/verifier.md").write_bytes(b"x\n")
        self.assertEqual(check()[:2], (1, {"ok": False, "problems": [
            {"kind": "modified", "path": ".agents/agents/verifier.md"}]}))
        self.p(".agents/agents/verifier.md").unlink()
        self.install_ok()

        with open(str(self.p(".claude/asterbraid.md")), "ab") as f:
            f.write(b"\n")
        self.assertEqual(check()[:2], (1, {"ok": False, "problems": [
            {"kind": "stale", "path": ".claude/asterbraid.md"}]}))
        self.install_ok()
        self.assertEqual(check()[0], 0)

        data = self.p(".git/info/exclude").read_bytes()
        self.p(".git/info/exclude").write_bytes(data.replace(EXCLUDE_BLOCK, b""))
        self.assertEqual(check()[:2], (1, {"ok": False, "problems": [
            {"kind": "exclude", "path": ".git/info/exclude"}]}))
        self.p(".git/info/exclude").write_bytes(data.replace(b"/.agents/hooks.json\n", b""))
        self.assertEqual(check()[1]["problems"], [{"kind": "exclude", "path": ".git/info/exclude"}])
        self.install_ok()
        self.assertEqual(check()[0], 0)

        moved = self.tmp / "옮긴 프로젝트"
        os.rename(str(self.repo), str(moved))
        self.repo = moved.resolve()
        code, report, _ = check()
        self.assertEqual(code, 1)
        self.assertEqual(report["problems"], [{"kind": "root-moved", "path": ".agents/asterbraid/manifest.json"}])
        result = self.install_ok()
        self.assertEqual(result["installed"], [".agents/hooks.json", ".agents/asterbraid/manifest.json"])
        self.assertIn(str(self.repo / ".agents" / "asterbraid" / "hook.py"),
                      json.loads(self.p(".agents/hooks.json").read_text("ascii"))["asterbraid"]["Stop"][0]["command"])
        self.assertEqual(check()[0], 0)

        self.p(".agents/asterbraid/manifest.json").write_bytes(b"{broken")
        self.assertEqual(check()[:2], (1, {"ok": False, "problems": [
            {"kind": "modified", "path": ".agents/asterbraid/manifest.json"}]}))

        code, report, err = check(self.tmp / "git 아님")
        self.assertEqual((code, report), (2, None))
        plain = self.tmp / "git 아님 폴더"
        plain.mkdir()
        self.assertEqual(check(plain)[0], 2)

    def test_agy_install_uninstall(self):  # IN-8
        exclude_before = self.p(".git/info/exclude").read_bytes()
        claude_before = tree(self.repo / ".claude")
        self.install_ok()
        self.p(".asterbraid-tmp/_agy/stop").mkdir(parents=True)
        self.p(".asterbraid-tmp/_agy/stop/conv.json").write_bytes(b'{"count": 1}\n')
        self.p(".asterbraid-tmp/_agy/ack.json").write_bytes(b'{"at": "x", "notice": 1}\n')
        self.p(".asterbraid-tmp/N-1").mkdir()
        self.p(".asterbraid-tmp/N-1/note.txt").write_bytes(b"keep\n")

        code, out, err = self.cli("uninstall", self.repo)
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(sorted(result["removed"]), sorted(EXPECTED_OWNED))
        self.assertEqual(result["kept"], [])
        self.assertFalse(self.p(".agents").exists())
        self.assertFalse(self.p(".asterbraid-tmp/_agy").exists())
        self.assertEqual(self.p(".asterbraid-tmp/N-1/note.txt").read_bytes(), b"keep\n")
        self.assertEqual(self.p(".git/info/exclude").read_bytes(), exclude_before)
        self.assertEqual(tree(self.repo / ".claude"), claude_before)
        # Uninstalling again is harmless.
        code, out, _ = self.cli("uninstall", self.repo)
        self.assertEqual((code, json.loads(out)), (0, {"removed": [], "kept": [], "web": {"removed": [], "kept": []}}))

        with self.subTest(case="modified file is kept"):
            self.install_ok()
            self.p(".agents/agents/architect.md").write_bytes(b"my notes\n")
            self.p(".agents/skills/x").mkdir(parents=True)
            self.p(".agents/skills/x/SKILL.md").write_bytes(b"other tool\n")
            code, out, err = self.cli("uninstall", self.repo)
            self.assertEqual(code, 0, err)
            result = json.loads(out)
            self.assertEqual(result["kept"], [".agents/agents/architect.md"])
            self.assertNotIn(".agents/agents/architect.md", result["removed"])
            self.assertEqual(len(result["removed"]), len(EXPECTED_OWNED) - 1)
            self.assertEqual(self.p(".agents/agents/architect.md").read_bytes(), b"my notes\n")
            self.assertEqual(self.p(".agents/skills/x/SKILL.md").read_bytes(), b"other tool\n")
            self.assertFalse(self.p(".agents/asterbraid").exists())
            self.assertFalse(self.p(".agents/rules").exists())
            self.assertEqual(self.p(".git/info/exclude").read_bytes(), exclude_before)
            self.p(".agents/agents/architect.md").unlink()

        for mode, needle in (("native-agy", "소유권이 native-agy다. 먼저 ab-agy release"),
                             ("fail", "확인하지 못했다"), ("garbage", "확인하지 못했다")):
            with self.subTest(case="owner " + mode):
                self.set_core(self.repo, "legacy-claude")
                self.install_ok()
                self.set_core(self.repo, mode)
                before = self.snapshot()
                code, out, err = self.cli("uninstall", self.repo)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn(needle, err)
                self.assertEqual(self.snapshot(), before)

    def test_agy_install_web_launcher(self):  # WEB-LAUNCH: ab-web is installed, checked and removed too
        result = self.install_ok()
        self.assertEqual(result["web"], {"installed": ["ab-web.cmd", "ab-web"], "unchanged": 0})
        self.assertNotIn("ab-web.cmd", result["installed"])
        server = self.source.parent / "web" / "server.py"
        cmd = self.p("ab-web.cmd").read_bytes().decode("utf-8")
        self.assertTrue(cmd.endswith('@uv run --no-project python "{}" --project "{}" %*\r\n'.format(server, self.repo)))
        self.assertIn('--project "', self.p("ab-web").read_bytes().decode("utf-8"))
        self.assertEqual(self.install_ok()["web"], {"installed": [], "unchanged": 2})
        # check: an ab-web problem alone makes the whole check 1.
        self.p("ab-web.cmd").unlink()
        code, out, _ = self.cli("check", self.repo)
        self.assertEqual((code, json.loads(out)), (1, {"ok": False, "problems": [], "web": {
            "ok": False, "problems": [{"kind": "missing", "path": "ab-web.cmd"}]}}))
        self.assertEqual(self.install_ok()["web"]["installed"], ["ab-web.cmd"])
        # A foreign ab-web refuses the whole install, nothing written.
        other = self.make_repo(self.tmp / "다른 ab-web")
        (other / "ab-web").write_bytes(b"#!/bin/sh\necho mine\n")
        before = self.snapshot(other)
        code, out, err = self.cli("install", other)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("ab-web: ab-web이 만들지 않았거나", err)
        self.assertEqual(self.snapshot(other), before)
        self.assertFalse((other / ".agents").exists())
        # A path the launcher refuses (cmd.exe metacharacter) refuses the agy install as well.
        amp = self.make_repo(self.tmp / "a&b repo")
        before = self.snapshot(amp)
        code, _, err = self.cli("install", amp)
        self.assertEqual(code, 2)
        self.assertIn("쓸 수 없는 문자가 있다: &", err)
        self.assertEqual(self.snapshot(amp), before)
        # uninstall removes ab-web and its block; a hand-edited ab-web is kept.
        self.p("ab-web").write_bytes(b"#!/bin/sh\necho edited\n")
        code, out, err = self.cli("uninstall", self.repo)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["web"], {"removed": ["ab-web.cmd"], "kept": ["ab-web"]})
        self.assertNotIn(b"asterbraid-web", self.p(".git/info/exclude").read_bytes())
        self.assertEqual(self.p("ab-web").read_bytes(), b"#!/bin/sh\necho edited\n")

    def test_agy_install_rollback(self):  # IN-9
        real_write = install._atomic_write

        def failing_on(n):
            calls = {"n": 0}

            def fake(path, data):
                calls["n"] += 1
                if calls["n"] == n:
                    raise OSError(28, "No space left on device")
                return real_write(path, data)
            return fake

        def run_in_process():
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = install.run("install", self.repo, source=self.source)
            return code, out.getvalue(), err.getvalue()

        # Fresh install fails on the third file: nothing is left behind.
        before = self.snapshot()
        with mock.patch.object(install, "_atomic_write", failing_on(3)):
            code, out, err = run_in_process()
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("설치 실패(되돌림)", err)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.p(".agents").exists())

        # Update fails on the third changed file: earlier files get their old bytes back.
        self.assertEqual(run_in_process()[0], 0)
        for role in ("manager", "implementer", "verifier"):
            with open(str(self.p(".claude/agents/{}.md".format(role))), "ab") as f:
                f.write(b"changed\n")
        before = self.snapshot()
        agents_before = {rel: self.p(rel).read_bytes() for rel in EXPECTED_OWNED}
        with mock.patch.object(install, "_atomic_write", failing_on(3)):
            code, out, err = run_in_process()
        self.assertEqual(code, 2)
        self.assertIn("되돌림", err)
        self.assertEqual(self.snapshot(), before)
        for rel, data in agents_before.items():
            self.assertEqual(self.p(rel).read_bytes(), data, rel)
        self.assertEqual([p.name for p in self.repo.rglob("*.tmp")], [])
        # Failing on the manifest (4th and last write: 3 overlays, then the manifest) restores everything.
        with mock.patch.object(install, "_atomic_write", failing_on(4)):
            code, _, err = run_in_process()
        self.assertEqual(code, 2, err)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(run_in_process()[0], 0)

    def test_agy_install_never_invokes_agy(self):  # IN-10
        # The fake is what any `agy` lookup in the child environment would find (checked, not run).
        found = shutil.which("agy", path=self.env()["PATH"])
        self.assertIsNotNone(found)
        self.assertEqual(os.path.normcase(str(Path(found).parent)), os.path.normcase(str(self.fake_bin)))
        for action in ("install", "check", "install", "uninstall", "check"):
            self.cli(action, self.repo)
        self.cli("install", self.tmp / "없는 곳")
        self.assertTrue((self.fake_bin / "agy.cmd").exists())
        self.assertFalse((self.fake_bin / "invoked.txt").exists())
        # The installer source has no code path that runs agy.
        text = (AGY_SRC / "install.py").read_text(encoding="utf-8")
        self.assertNotIn('"agy"', text)
        self.assertNotIn("'agy'", text)

    @staticmethod
    def make_link(target: Path, link: Path):
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(str(target), str(link), target_is_directory=True)
        except OSError:
            import _winapi  # Windows without symlink privilege: a junction needs none
            _winapi.CreateJunction(str(target), str(link))

    def test_agy_install_refuses_links(self):  # §5.2.9: links outside and inside the target
        outside = self.tmp / "바깥 폴더"
        outside.mkdir()
        (outside / "keep.txt").write_bytes(b"keep\n")
        cases = [
            (".agents", lambda: outside, False),
            (".agents/asterbraid", lambda: self.repo / ".claude" / "hooks", False),
            (".agents/agents", lambda: self.repo / ".git", False),
            (".agents/rules", lambda: self.repo / ".claude", False),
            # After a normal install: the state folder pointing at Core must not be emptied by uninstall.
            (".asterbraid-tmp/_agy", lambda: self.repo / ".claude" / "hooks", True),
        ]
        for i, (rel, where, installed_first) in enumerate(cases):
            with self.subTest(link=rel):
                self.repo = self.make_repo(self.tmp / "링크 {}".format(i))
                if installed_first:
                    self.install_ok()
                self.make_link(where(), self.p(rel))
                watched = [self.repo / ".claude", self.repo / ".git", outside]
                before = [tree(p, skip_git=False) for p in watched]
                agents_before = tree(self.repo / ".agents")
                for action in ("install", "check", "uninstall"):
                    code, out, err = self.cli(action, self.repo)
                    self.assertEqual(code, 2, (action, out, err))
                    self.assertIn("링크", err)
                    self.assertIn(rel, err)
                self.assertEqual([tree(p, skip_git=False) for p in watched], before)
                self.assertEqual(tree(self.repo / ".agents"), agents_before)

    def test_agy_uninstall_ignores_foreign_manifest_entries(self):  # uninstall deletes OWNED paths only
        self.install_ok()
        manifest_path = self.p(".agents/asterbraid/manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        victims = ["CLAUDE.md", ".claude/hooks/sched.py", "src/app.py", "../outside.txt",
                   ".agents/skills/x/SKILL.md"]
        (self.repo.parent / "outside.txt").write_bytes(b"outside\n")
        self.p(".agents/skills/x").mkdir(parents=True)
        self.p(".agents/skills/x/SKILL.md").write_bytes(b"skill\n")
        for rel in victims:
            manifest["files"][rel] = sha(self.p(rel).read_bytes())
        manifest_path.write_bytes((json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2)
                                   + "\n").encode("utf-8"))
        kept_bytes = {rel: self.p(rel).read_bytes() for rel in victims}
        code, out, err = self.cli("uninstall", self.repo)
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        for rel in victims:
            self.assertEqual(self.p(rel).read_bytes(), kept_bytes[rel], rel)
            self.assertNotIn(rel, result["removed"])
        self.assertEqual(sorted(result["removed"]), sorted(EXPECTED_OWNED))

    def test_agy_install_ignores_git_location_env(self):  # the installer itself drops GIT_DIR etc.
        decoy = self.make_repo(self.tmp / "엉뚱한 저장소")
        decoy_git = tree(decoy / ".git", skip_git=False)
        decoy_files = tree(decoy)
        env = self.env(GIT_DIR=str(decoy / ".git"), GIT_WORK_TREE=str(decoy),
                       GIT_INDEX_FILE=str(decoy / ".git" / "index"), GIT_COMMON_DIR=str(decoy / ".git"))
        self.assertEqual(env["GIT_DIR"], str(decoy / ".git"))  # really passed to the child
        for action in ("install", "check"):
            code, out, err = self.cli(action, self.repo, env)
            self.assertEqual(code, 0, (action, err))
        self.assertIn(EXCLUDE_BLOCK, self.p(".git/info/exclude").read_bytes())
        self.assertTrue(self.p(".agents/asterbraid/manifest.json").is_file())
        # Tracked-file conflicts are looked up in the target, not in GIT_DIR.
        self.p(".agents/hooks.json").unlink()
        git(self.repo, "rm", "-q", "--cached", "src/app.py")
        code, _, err = self.cli("install", self.repo, env)
        self.assertEqual(code, 0, err)
        self.assertEqual(tree(decoy / ".git", skip_git=False), decoy_git)
        self.assertEqual(tree(decoy), decoy_files)
        code, out, err = self.cli("uninstall", self.repo, env)
        self.assertEqual(code, 0, err)
        self.assertEqual(tree(decoy / ".git", skip_git=False), decoy_git)

    def test_agy_install_copies_runtime_bytes(self):  # CRLF/LF/mixed sources are copied verbatim
        variants = {
            "hooks/settings.json": b'{\r\n  "permissions": {"deny": [], "ask": []}\r\n}\r\n',
            "hooks/hook.py": b"# lf\nx = 1\r\ny = 2\n",
            "session.py": "# 한글\r\nprint('x')\r\n".encode("utf-8"),
        }
        for rel, data in variants.items():
            self.source.joinpath(*rel.split("/")).write_bytes(data)
        self.install_ok()
        manifest = json.loads(self.p(".agents/asterbraid/manifest.json").read_text(encoding="utf-8"))
        for src_rel, dst in install.RUNTIME_FILES:
            expected = variants.get(src_rel, RUNTIME_STUBS[src_rel])
            self.assertEqual(self.p(dst).read_bytes(), expected, dst)
            self.assertEqual(manifest["files"][dst], sha(expected), dst)
        self.assertEqual(json.loads(self.cli("check", self.repo)[1]), CHECK_OK)
        self.assertEqual(self.install_ok()["installed"], [])
        # A checkout that switched the line endings of a source is an update, not a local edit.
        self.source.joinpath("hooks", "settings.json").write_bytes(variants["hooks/settings.json"].replace(b"\r\n", b"\n"))
        self.assertEqual(self.install_ok()["installed"],
                         [".agents/asterbraid/settings.json", ".agents/asterbraid/manifest.json"])


if __name__ == "__main__":
    unittest.main()
