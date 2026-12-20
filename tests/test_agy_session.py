"""Tests for the agy launcher integrations/agy/session.py (ab-agy).

Contract: docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md §5.7, §6.1, §9.4, §14 SS-1~SS-10.
Every test works in a temp Git repository outside this repository (path with a space and Hangul) with
an installed-looking `.agents/asterbraid/` (real session.py / capabilities.*, stub files for the parts
other tasks own, a manifest made like install.py's). Core is a stub sched.py that logs its calls,
except where a test says "real Core". agy is never executed: the launcher gets a fake runner, and the
subprocess cases put a fake agy first on PATH that would write invoked.txt and exit 97.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
AGY_SRC = REPO / "integrations" / "agy"
TEMPLATE = REPO / "asterbraid" / ".claude"
ROLES = ("manager", "implementer", "verifier", "architect", "researcher", "designer", "asterbraid-explore")
INSTALLED = tuple(".agents/agents/{}.md".format(r) for r in ROLES) + (
    ".agents/rules/asterbraid.md", ".agents/hooks.json", ".agents/asterbraid/hook.py",
    ".agents/asterbraid/agy_rules.py", ".agents/asterbraid/ab.py", ".agents/asterbraid/settings.json",
    ".agents/asterbraid/session.py", ".agents/asterbraid/worktree.py", ".agents/asterbraid/capabilities.py",
    ".agents/asterbraid/capabilities.json", ".agents/asterbraid/ab-agy.cmd", ".agents/asterbraid/ab-agy")
REAL_COPIES = {".agents/asterbraid/session.py": AGY_SRC / "session.py",
               ".agents/asterbraid/worktree.py": AGY_SRC / "worktree.py",
               ".agents/asterbraid/capabilities.py": REPO / "integrations" / "capabilities.py",
               ".agents/asterbraid/capabilities.json": REPO / "integrations" / "capabilities.json",
               ".agents/asterbraid/ab.py": AGY_SRC / "hooks" / "ab.py"}
SOURCES = tuple(".claude/agents/{}.md".format(r) for r in ROLES) + (".claude/asterbraid.md",)
TOKEN = "MgrTok-" + "q" * 30
SECRETS = ("UserSess-secret-1234567890", "VerTok-secret-0987654321", "OldMgrTok-secret-1111")
ASTER_ENV = ("ASTERBRAID_OWNER", "ASTERBRAID_MANAGER_TOKEN", "ASTERBRAID_USER_SESSION",
             "ASTERBRAID_VERIFIER_TOKEN", "ASTERBRAID_AGY_ROOT")
GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")

STUB = r'''import json, os, sys
LOG = {log!r}
SCEN = {scen!r}
args = sys.argv[1:]
with open(LOG, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({{"args": args, "owner_env": os.environ.get("ASTERBRAID_OWNER"),
                         "stdin_tty": sys.stdin.isatty() if sys.stdin else None}}) + "\n")
with open(SCEN, encoding="utf-8") as fh:
    scen = json.load(fh)
resp = scen.get(" ".join(args[:2]), {{"rc": 2, "out": ""}})
out = resp["out"]
data = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
sys.stdout.buffer.write(data.encode("utf-8"))
sys.exit(resp["rc"])
'''


def clean_env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if k.upper() not in ASTER_ENV and k.upper() not in GIT_VARS}
    env.update(extra)
    return env


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), check=True, capture_output=True, timeout=60,
                          env=clean_env()).stdout.decode("utf-8").strip()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_fake_agy(folder: Path) -> Path:
    """agy.cmd (Windows) and agy (POSIX) that record a call in invoked.txt and exit 97."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "agy.cmd").write_bytes(b'@echo invoked>"%~dp0invoked.txt"\r\n@exit /b 97\r\n')
    posix = folder / "agy"
    posix.write_bytes(b'#!/bin/sh\necho invoked > "$(dirname "$0")/invoked.txt"\nexit 97\n')
    posix.chmod(0o755)
    return folder


class Project:
    """A temp main checkout with Core (stub or real) and an installed-looking agy overlay."""

    def __init__(self, test: unittest.TestCase, real_core=False):
        self.tmp = Path(tempfile.mkdtemp(prefix="ncaps session ")).resolve()
        test.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.root = self.tmp / "내 프로젝트 root"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "integration")
        shutil.copytree(str(TEMPLATE / "hooks"), str(self.root / ".claude" / "hooks"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(str(TEMPLATE / "agents"), str(self.root / ".claude" / "agents"))
        shutil.copy2(str(TEMPLATE / "asterbraid.md"), str(self.root / ".claude" / "asterbraid.md"))
        self.log = self.tmp / "core-calls.jsonl"
        self.scen = self.tmp / "scenario.json"
        if not real_core:
            (self.root / ".claude" / "hooks" / "sched.py").write_text(
                STUB.format(log=str(self.log), scen=str(self.scen)), encoding="utf-8")
            self.scenario(owner="legacy-claude")
        git(self.root, "add", "-A")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "init")
        if real_core:
            self.core("init")
        self.agy_dir = self.root / ".agents" / "asterbraid"
        self.install()
        (self.root / ".asterbraid-tmp" / "_agy").mkdir(parents=True)
        self.ack().write_text('{"at": "2026-12-10T00:00:00+09:00", "notice": 1}\n', encoding="utf-8")
        self.fakebin = make_fake_agy(self.tmp / "fake bin")
        self.mod = self.load_module()

    # --- install simulation (same manifest format as N-DESIGN §5.2.5) ---
    def install(self):
        files = {}
        for rel in INSTALLED:
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if rel in REAL_COPIES:
                shutil.copyfile(str(REAL_COPIES[rel]), str(path))
            else:
                path.write_bytes("stub {}\n".format(rel).encode("utf-8"))
            files[rel] = sha(path)
        self.write_manifest(files=files)

    def write_manifest(self, files=None, sources=None, root=None):
        path = self.agy_dir / "manifest.json"
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        obj = {"schema": 1, "generator": 1, "root": str(root or self.root),
               "files": files if files is not None else old["files"],
               "sources": sources if sources is not None else {rel: sha(self.root / rel) for rel in SOURCES}}
        path.write_text(json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def refresh_manifest(self):
        """Record the current bytes of the installed files (as if install.py had written them)."""
        self.write_manifest(files={rel: sha(self.root / rel) for rel in INSTALLED})

    def ack(self) -> Path:
        return self.root / ".asterbraid-tmp" / "_agy" / "ack.json"

    def load_module(self):
        name = "ncaps_session_{}".format(abs(hash(str(self.root))))
        spec = importlib.util.spec_from_file_location(name, str(self.agy_dir / "session.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    # --- real Core ---
    def core(self, *args, env=None):
        """Real sched.py, outside the launcher. Returns the CompletedProcess (stdin closed: no TTY)."""
        return subprocess.run([sys.executable, str(self.root / ".claude" / "hooks" / "sched.py")] + list(args),
                              cwd=str(self.root), capture_output=True, timeout=120, stdin=subprocess.DEVNULL,
                              env=clean_env() if env is None else env)

    def state_path(self) -> Path:
        return self.root / ".git" / "claude-auto" / "state.json"

    def grant_session(self) -> str:
        """An active user session written into state.json (M1-CORE-DESIGN §5.2 user_sessions schema)."""
        from datetime import datetime, timedelta
        import secrets
        st = json.loads(self.state_path().read_text(encoding="utf-8"))
        secret = secrets.token_urlsafe(32)
        at = datetime.now().astimezone()
        st.setdefault("user_sessions", []).append({
            "id": secrets.token_hex(4), "sha256": hashlib.sha256(secret.encode("utf-8")).hexdigest(),
            "created": at.isoformat(timespec="seconds"),
            "expires": (at + timedelta(minutes=60)).isoformat(timespec="seconds"), "closed": None, "proof": "tty"})
        self.state_path().write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        return secret

    # --- stub Core ---
    def scenario(self, owner="legacy-claude", epoch=0, acquire=None, acquire_rc=0, token_rc=0, tasks=None,
                 status_rc=0, release_rc=0):
        fence = None if owner == "legacy-claude" else "{}:{}".format(owner, epoch)
        acquire = acquire if acquire is not None else {
            "kind": "native-agy", "id": "agy", "epoch": epoch + 1, "fence": "native-agy:{}".format(epoch + 1),
            "acquired_at": "2026-12-10T00:00:00+09:00", "running": [], "holds_opened": [], "manager_token": TOKEN}
        scen = {
            "owner status": {"rc": status_rc, "out": {
                "kind": owner, "id": None, "epoch": epoch, "acquired_at": None, "last_write_at": None,
                "fence": fence, "declared": "", "fence_ok": owner == "legacy-claude", "enforced": owner != "legacy-claude",
                "caller_check": "auto", "manager_token": owner != "legacy-claude", "manager_token_issued_at": None}},
            "owner acquire": {"rc": acquire_rc, "out": acquire if acquire_rc == 0 else ""},
            "owner token": {"rc": token_rc, "out": {"manager_token": TOKEN, "issued_at": "2026-12-10T00:00:00+09:00"}
                            if token_rc == 0 else ""},
            "owner release": {"rc": release_rc, "out": {"kind": "legacy-claude", "epoch": epoch + 1,
                                                        "released": owner, "running": []}},
            "status --json": {"rc": 0, "out": {"integration_branch": "integration", "tasks": tasks or []}},
        }
        self.scen.write_text(json.dumps(scen, ensure_ascii=False), encoding="utf-8")

    def calls(self) -> list:
        if not self.log.exists():
            return []
        return [json.loads(line)["args"] for line in self.log.read_text(encoding="utf-8").splitlines() if line]

    def s_calls(self) -> list:
        return [c for c in self.calls() if c[:1] == ["owner"] and c[1:2] != ["status"]]

    # --- running the launcher in process ---
    def run(self, argv, environ=None, tty=True, which=None, stdin_text="", runner_rc=0, default_which=False):
        """default_which=True: the launcher's own PATH resolver (no injected `which`)."""
        calls = []

        def runner(argv_, cwd=None, env=None):
            calls.append({"argv": list(argv_), "cwd": cwd, "env": dict(env)})
            return runner_rc

        agy = self.agy()
        uv = str(self.fakebin / "uv")
        which = None if default_which else (which or (lambda name: {"agy": agy, "uv": uv}.get(name)))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", io.StringIO(stdin_text)):
            rc = self.mod.main(argv, runner=runner, isatty=lambda s: tty,
                               environ=clean_env() if environ is None else environ, which=which)
        return rc, out.getvalue(), err.getvalue(), calls

    def settings(self) -> str:
        return str(self.agy_dir / "settings.json")

    def agy(self) -> str:
        return str(self.fakebin / "agy.cmd")

    def tree_bytes(self, *folders) -> bytes:
        blob = b""
        for folder in folders:
            base = self.root / folder
            if base.exists():
                for p in sorted(base.rglob("*")):
                    if p.is_file():
                        blob += p.read_bytes()
        return blob


class SessionArgvTest(unittest.TestCase):
    def test_agy_session_argv(self):
        p = Project(self)
        base = [p.agy(), "--agent", "manager", "--settings", p.settings()]
        rc, _, err, calls = p.run([])
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls[0]["argv"], base)
        self.assertEqual(os.path.normcase(calls[0]["cwd"]), os.path.normcase(str(p.root)))
        self.assertTrue(os.path.isabs(calls[0]["argv"][4]))
        p.scenario(owner="native-agy", epoch=1)
        rc, _, err, calls = p.run(["--effort", "xhigh"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls[0]["argv"], base + ["--effort", "xhigh"])
        rc, _, err, calls = p.run(["start", "--conversation", "c1"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls[0]["argv"], base + ["--conversation", "c1"])
        rc, _, err, calls = p.run(["--effort", "low", "--conversation", "0f3a-11:b.c_d"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls[0]["argv"], base + ["--effort", "low", "--conversation", "0f3a-11:b.c_d"])

    def test_agy_session_argv_rejects_other_flags(self):
        p = Project(self)
        bad = [["--effort", "max"], ["-p"], ["-p", "do it"], ["--print"], ["--model", "x"], ["--settings", "y"],
               ["--dangerously-skip-permissions"], ["--mode", "auto"], ["--sandbox", "off"], ["--login"],
               ["start", "-p", "x"], ["start", "extra"], ["--eff", "low"], ["--effort=max"],
               ["--conversation", "a&b"], ["--conversation", "x y"], ["--conversation", "-p"],
               ["--conversation", "\"c\""], ["role", "implementer", "--task", "T1", "--model", "x"],
               ["release", "-p"], ["status", "--settings", "y"], ["shell"]]
        for argv in bad:
            with self.subTest(argv=argv):
                rc, _, _, calls = p.run(argv)
                self.assertEqual(rc, 2)
                self.assertEqual(calls, [])
        self.assertEqual(p.calls(), [])


class SessionEnvTest(unittest.TestCase):
    def test_agy_session_env_and_secret(self):
        p = Project(self)
        environ = clean_env(ASTERBRAID_USER_SESSION=SECRETS[0], ASTERBRAID_VERIFIER_TOKEN=SECRETS[1],
                            ASTERBRAID_MANAGER_TOKEN=SECRETS[2], asterbraid_owner="paseo:9",
                            ASTERBRAID_AGY_ROOT=str(p.root))
        rc, out, err, calls = p.run([], environ=environ)
        self.assertEqual(rc, 0, err)
        env = calls[0]["env"]
        upper = {k.upper(): v for k, v in env.items()}
        self.assertNotIn("ASTERBRAID_USER_SESSION", upper)
        self.assertNotIn("ASTERBRAID_VERIFIER_TOKEN", upper)
        self.assertNotIn("ASTERBRAID_AGY_ROOT", upper)
        self.assertEqual([k for k in env if k.upper() == "ASTERBRAID_OWNER"], ["ASTERBRAID_OWNER"])
        self.assertEqual(env["ASTERBRAID_OWNER"], "native-agy:1")
        self.assertEqual([k for k in env if k.upper() == "ASTERBRAID_MANAGER_TOKEN"], ["ASTERBRAID_MANAGER_TOKEN"])
        self.assertEqual(env["ASTERBRAID_MANAGER_TOKEN"], TOKEN)
        self.assertEqual(env["PATH"], environ["PATH"])  # the rest of the environment is kept
        for secret in (TOKEN,) + SECRETS:
            self.assertNotIn(secret, out)
            self.assertNotIn(secret, err)
            self.assertNotIn(secret, " ".join(calls[0]["argv"]))
            self.assertNotIn(secret.encode("utf-8"), p.tree_bytes(".asterbraid-tmp", ".agents"))

    def test_agy_session_core_gets_launcher_env(self):
        # Core owner commands run with the launcher's own environment (user session proof, D3)
        p = Project(self)
        rc, _, err, _ = p.run([], environ=clean_env(ASTERBRAID_USER_SESSION=SECRETS[0]))
        self.assertEqual(rc, 0, err)
        log = [json.loads(line) for line in p.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([e["args"][:2] for e in log], [["owner", "status"], ["owner", "acquire"]])
        self.assertTrue(all(e["owner_env"] is None for e in log))
        self.assertNotIn(SECRETS[0], p.log.read_text(encoding="utf-8"))


class SessionPreflightTest(unittest.TestCase):
    def assertRefusedNoRun(self, p, argv=None, contains=None, **kw):
        rc, out, err, calls = p.run(argv or [], **kw)
        self.assertEqual(rc, 2, err)
        self.assertEqual(calls, [])
        self.assertEqual(p.s_calls(), [])
        self.assertIn("[ab-agy] 거부:", err)
        if contains:
            self.assertIn(contains, err)
        self.assertNotIn(TOKEN, out + err)
        return err

    def test_agy_session_preflight(self):
        p = Project(self)
        self.assertRefusedNoRun(p, tty=False, contains="대화형 터미널")
        self.assertRefusedNoRun(p, ["--dry-run"], tty=False, contains="대화형 터미널")
        self.assertRefusedNoRun(p, environ=clean_env(ASTERBRAID_OWNER="native-agy:1"), contains="중첩")
        self.assertRefusedNoRun(p, which=lambda n: {"uv": "uv"}.get(n), contains="agy를 PATH")
        self.assertRefusedNoRun(p, which=lambda n: {"agy": p.agy()}.get(n), contains="uv를 PATH")
        self.assertRefusedNoRun(p, environ=clean_env(ASTERBRAID_AGY_ROOT=str(p.root / ".claude")),
                                contains="메인 체크아웃")
        p.scenario(owner="paseo", epoch=2)
        self.assertRefusedNoRun(p, contains="Paseo")
        p.scenario(owner="legacy-claude", status_rc=2)
        self.assertRefusedNoRun(p, contains="owner 명령을 모른다")
        p.scenario(owner="legacy-claude")
        rc, _, err, calls = p.run([])
        self.assertEqual(rc, 0, err)  # the same project passes when nothing is wrong

    def test_agy_session_preflight_install(self):
        p = Project(self)
        manifest = p.agy_dir / "manifest.json"
        saved = manifest.read_bytes()
        manifest.unlink()
        self.assertRefusedNoRun(p, contains="설치가 맞지 않다(not-installed)")
        manifest.write_bytes(b"{broken")
        self.assertRefusedNoRun(p, contains="설치가 맞지 않다(manifest)")
        manifest.write_bytes(saved)
        hooks = p.root / ".agents" / "hooks.json"
        hooks.write_bytes(hooks.read_bytes() + b" ")
        self.assertRefusedNoRun(p, contains="modified")
        p.install()
        (p.agy_dir / "ab.py").unlink()
        self.assertRefusedNoRun(p, contains="missing")
        p.install()
        p.write_manifest(root=p.tmp / "elsewhere")
        self.assertRefusedNoRun(p, contains="root-moved")
        p.install()
        src = p.root / ".claude" / "agents" / "manager.md"
        src.write_bytes(src.read_bytes() + b"\nchanged\n")
        err = self.assertRefusedNoRun(p, contains="stale")
        self.assertIn("install.py install --target", err)
        p.install()
        rc, _, err, _ = p.run([])
        self.assertEqual(rc, 0, err)

    def test_agy_session_preflight_account_stop(self):
        p = Project(self)
        marker = p.root / ".asterbraid-tmp" / "_agy" / "account-stop.json"
        marker.write_text(json.dumps({"at": "2026-12-10T10:00:00+09:00", "pattern": "http-403",
                                      "termination_reason": "ERROR"}), encoding="utf-8")
        err = self.assertRefusedNoRun(p, contains="--ack-account-error")
        self.assertIn("http-403", err)
        self.assertTrue(marker.exists())
        rc, _, err, calls = p.run(["--ack-account-error"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(calls), 1)
        self.assertFalse(marker.exists())
        marker.write_bytes(b"not json")
        p.log.unlink()
        self.assertRefusedNoRun(p, contains="계정 오류가 기록됐다")

    def test_agy_session_preflight_first_consent(self):
        p = Project(self)
        p.ack().unlink()
        err = self.assertRefusedNoRun(p, stdin_text="no\n", contains="동의")
        for phrase in ("실험적", "계정 정지", "비중요 계정", "Core", "yes"):
            self.assertIn(phrase, err)
        self.assertFalse(p.ack().exists())
        self.assertRefusedNoRun(p, stdin_text="", contains="동의")
        rc, _, err, calls = p.run([], stdin_text="yes\n")
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(calls), 1)
        ack = json.loads(p.ack().read_text(encoding="utf-8"))
        self.assertEqual(set(ack), {"at", "notice"})
        self.assertEqual(ack["notice"], 1)
        rc, _, err, _ = p.run([], stdin_text="")  # asked once only
        self.assertEqual(rc, 0, err)

    def test_agy_session_adds_tmp_exclude(self):
        p = Project(self)
        exclude = p.root / ".git" / "info" / "exclude"
        exclude.write_bytes(b"# keep me\n*.log")
        rc, _, err, _ = p.run([])
        self.assertEqual(rc, 0, err)
        self.assertEqual(exclude.read_bytes(), b"# keep me\n*.log\n.asterbraid-tmp/\n")
        rc, _, err, _ = p.run([])
        self.assertEqual(exclude.read_bytes().count(b".asterbraid-tmp/"), 1)


class SessionOwnerFlowTest(unittest.TestCase):
    def test_agy_session_owner_flow_stub(self):
        p = Project(self)
        rc, _, err, calls = p.run([])
        self.assertEqual(rc, 0, err)
        self.assertEqual(p.s_calls(), [["owner", "acquire", "native-agy", "--id", "agy", "--reason", "ab-agy start"]])
        self.assertIn("소유권은 native-agy로 남아 있다", err)
        # native-agy owner -> owner token, fence from owner status
        p.log.unlink()
        p.scenario(owner="native-agy", epoch=3)
        rc, _, err, calls = p.run([])
        self.assertEqual(rc, 0, err)
        self.assertEqual(p.s_calls(), [["owner", "token"]])
        self.assertEqual(calls[0]["env"]["ASTERBRAID_OWNER"], "native-agy:3")
        self.assertEqual(calls[0]["env"]["ASTERBRAID_MANAGER_TOKEN"], TOKEN)
        # Core refuses -> no agy
        p.scenario(owner="legacy-claude", acquire_rc=2)
        rc, _, err, calls = p.run([])
        self.assertEqual((rc, calls), (2, []))
        self.assertIn("소유권 처리가 거부됐다", err)
        p.scenario(owner="native-agy", epoch=3, token_rc=2)
        rc, _, err, calls = p.run([])
        self.assertEqual((rc, calls), (2, []))
        # output without a token, or with a bad fence -> refused
        p.scenario(owner="legacy-claude", acquire={"kind": "native-agy", "fence": "native-agy:1", "running": []})
        rc, _, err, calls = p.run([])
        self.assertEqual((rc, calls), (2, []))
        self.assertIn("manager 토큰", err)
        p.scenario(owner="legacy-claude", acquire={"fence": "legacy-claude:1", "manager_token": TOKEN})
        rc, out, err, calls = p.run([])
        self.assertEqual((rc, calls), (2, []))
        self.assertNotIn(TOKEN, out + err)
        # --confirm-stopped reaches Core; running / holds are shown
        p.log.unlink()
        p.scenario(owner="legacy-claude", acquire={
            "kind": "native-agy", "fence": "native-agy:1", "running": ["T7"], "holds_opened": ["HOLD-0123456789ab"],
            "manager_token": TOKEN})
        rc, _, err, calls = p.run(["--confirm-stopped"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(p.s_calls(), [["owner", "acquire", "native-agy", "--id", "agy", "--reason", "ab-agy start",
                                        "--confirm-stopped"]])
        self.assertIn("T7", err)
        self.assertIn("HOLD-0123456789ab", err)

    def test_agy_session_returns_agy_exit_code(self):
        p = Project(self)
        rc, _, err, calls = p.run([], runner_rc=5)
        self.assertEqual(rc, 5)
        self.assertEqual(len(calls), 1)

    def test_agy_session_release_stub(self):
        p = Project(self)
        rc, out, err, _ = p.run(["release"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out), {"kind": "legacy-claude", "released": None})
        self.assertEqual(p.s_calls(), [])
        p.scenario(owner="native-agy", epoch=1)
        rc, out, err, calls = p.run(["release", "--confirm-stopped"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls, [])
        self.assertEqual(p.s_calls(), [["owner", "release", "--reason", "ab-agy release", "--confirm-stopped"]])
        self.assertEqual(json.loads(out)["released"], "native-agy")
        self.assertIn("인계 노트", err)
        p.scenario(owner="native-agy", epoch=1, release_rc=2)
        rc, _, _, _ = p.run(["release"])
        self.assertEqual(rc, 2)
        p.scenario(owner="paseo", epoch=1)
        rc, _, err, _ = p.run(["release"])
        self.assertEqual(rc, 2)
        rc, _, err, _ = p.run(["release"], tty=False)
        self.assertEqual(rc, 2)
        self.assertIn("대화형 터미널", err)


class SessionRoleTest(unittest.TestCase):
    def test_agy_session_role(self):
        p = Project(self)
        tasks = [{"id": "T1", "state": "IMPLEMENTING", "risk": "medium"},
                 {"id": "H1", "state": "VERIFYING", "risk": "high"}]
        p.scenario(owner="native-agy", epoch=4, tasks=tasks)
        environ = clean_env(ASTERBRAID_MANAGER_TOKEN=SECRETS[2])
        rc, out, err, calls = p.run(["role", "implementer", "--task", "T1", "--effort", "low"], environ=environ)
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls[0]["argv"], [p.agy(), "--agent", "implementer", "--settings", p.settings(),
                                            "--effort", "low"])
        env_upper = {k.upper(): v for k, v in calls[0]["env"].items()}
        self.assertNotIn("ASTERBRAID_MANAGER_TOKEN", env_upper)
        self.assertEqual(calls[0]["env"]["ASTERBRAID_OWNER"], "native-agy:4")
        self.assertEqual(p.s_calls(), [])
        self.assertIn("marker", err)
        self.assertNotIn(SECRETS[2], out + err)
        # refusals
        for argv, phrase in ((["role", "implementer", "--task", "H1"], "high 위험"),
                             (["role", "manager", "--task", "T1"], "manager가 아닌 역할만"),
                             (["role", "asterbraid-explore", "--task", "T1"], "manager가 아닌 역할만"),
                             (["role", "boss", "--task", "T1"], "모르는 역할"),
                             (["role", "verifier", "--task", "NOPE"], "작업이 없다")):
            with self.subTest(argv=argv):
                rc, _, err, calls = p.run(argv)
                self.assertEqual((rc, calls), (2, []))
                self.assertIn(phrase, err)
        p.scenario(owner="legacy-claude", tasks=tasks)
        rc, _, err, calls = p.run(["role", "verifier", "--task", "T1"])
        self.assertEqual((rc, calls), (2, []))
        self.assertIn("먼저 ab-agy로 소유권을 가져온다", err)
        p.scenario(owner="paseo", epoch=1, tasks=tasks)
        rc, _, err, calls = p.run(["role", "verifier", "--task", "T1"])
        self.assertEqual((rc, calls), (2, []))
        self.assertEqual(p.s_calls(), [])
        rc, _, err, calls = p.run(["role", "verifier"])
        self.assertEqual((rc, calls), (2, []))

    def test_agy_session_role_dry_run(self):
        p = Project(self)
        p.scenario(owner="native-agy", epoch=2, tasks=[{"id": "T1", "risk": "low"}])
        rc, out, err, calls = p.run(["role", "designer", "--task", "T1", "--dry-run"])
        self.assertEqual((rc, calls), (0, []), err)
        plan = json.loads(out)
        self.assertEqual(plan["would"], "role")
        self.assertEqual(plan["argv"][1:3], ["--agent", "designer"])
        self.assertEqual(p.s_calls(), [])


class SessionDryRunTest(unittest.TestCase):
    def test_agy_session_dry_run(self):
        p = Project(self)
        rc, out, err, calls = p.run(["--dry-run", "--effort", "medium"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls, [])
        self.assertEqual(p.calls(), [["owner", "status"]])
        plan = json.loads(out)
        self.assertEqual(set(plan), {"owner", "would", "argv", "effort_label"})
        self.assertEqual(plan["would"], "acquire")
        self.assertEqual(plan["argv"], [p.agy(), "--agent", "manager", "--settings", p.settings(), "--effort", "medium"])
        self.assertEqual(plan["effort_label"], "지원")  # session-effort: supported (live 2026-12-11)
        self.assertNotIn(TOKEN, out + err)
        self.assertFalse((p.root / ".git" / "claude-auto").exists())
        p.scenario(owner="native-agy", epoch=1)
        rc, out, _, calls = p.run(["--dry-run"])
        self.assertEqual((rc, calls, json.loads(out)["would"]), (0, [], "token"))
        self.assertEqual(p.s_calls(), [])


class SessionCapabilityLabelTest(unittest.TestCase):
    def test_agy_session_capability_labels(self):
        p = Project(self)
        rc, _, err, calls = p.run(["--effort", "high"])
        self.assertEqual(rc, 0, err)
        self.assertIn("세션 effort: high — capability session-effort: 지원", err)
        self.assertNotIn("session-effort: 미지원", err)
        (p.agy_dir / "capabilities.json").write_bytes(b"{broken")
        p.refresh_manifest()
        rc, _, err, calls = p.run([])
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(calls), 1)  # display only: the session still starts
        self.assertIn("capability 표를 읽지 못해 모든 기능을 미지원으로 표시한다", err)
        self.assertIn("세션 effort: agy 기본 — capability session-effort: 미지원(표를 읽지 못함)", err)

    def test_agy_session_status(self):
        p = Project(self)
        marker = p.root / ".asterbraid-tmp" / "_agy" / "account-stop.json"
        marker.write_text(json.dumps({"at": "2026-12-10T10:00:00+09:00", "pattern": "quota",
                                      "termination_reason": None}), encoding="utf-8")
        rc, out, err, calls = p.run(["status"], tty=False)
        self.assertEqual((rc, calls), (0, []), err)
        data = json.loads(out)
        self.assertEqual(set(data), {"owner", "install", "capabilities", "account_stop"})
        self.assertEqual(data["owner"]["kind"], "legacy-claude")
        self.assertEqual(data["install"], {"ok": True, "problems": []})
        self.assertEqual(data["account_stop"]["pattern"], "quota")
        self.assertEqual(len(data["capabilities"]), 18)
        # only the rows confirmed by the 2026-12-11 live run are supported
        self.assertEqual(sorted(c["capability"] for c in data["capabilities"] if c["label"] == "지원"),
                         ["pretooluse-deny", "project-hooks-load", "session-effort"])
        self.assertEqual(p.s_calls(), [])
        self.assertTrue(marker.exists())
        (p.agy_dir / "hook.py").write_bytes(b"x")
        (p.agy_dir / "capabilities.json").write_bytes(b"[]")
        p.scenario(status_rc=2)
        rc, out, _, _ = p.run(["status"], tty=False)
        data = json.loads(out)
        self.assertEqual(rc, 0)
        self.assertIn("error", data["owner"])
        self.assertFalse(data["install"]["ok"])
        self.assertIn({"kind": "modified", "path": ".agents/asterbraid/hook.py"}, data["install"]["problems"])
        self.assertEqual([c["label"] for c in data["capabilities"]], ["미지원(표를 읽지 못함)"])

    def test_agy_session_web_dashboard_line(self):  # WEB-LAUNCH: one start-banner line about ab-web
        p = Project(self)
        rc, _, err, calls = p.run([])
        self.assertEqual((rc, len(calls)), (0, 1), err)
        lines = [line for line in err.splitlines() if "웹 관제" in line]
        self.assertEqual(lines, ['[ab-agy] 웹 관제: ab-web이 없다. 설치: uv run --no-project python '
                                 '<AsterBraid 폴더>\\integrations\\web\\launcher.py install --target "{}"'.format(p.root)])
        for name in ("ab-web.cmd", "ab-web"):
            (p.root / name).write_bytes(b"x\n")
        rc, out, err, calls = p.run([])
        self.assertEqual((rc, len(calls)), (0, 1), err)
        self.assertEqual([line for line in err.splitlines() if "웹 관제" in line],
                         ["[ab-agy] 웹 관제: 프로젝트 폴더에서 ab-web (브라우저, 127.0.0.1)"])
        self.assertNotIn(TOKEN, out + err)
        # dry-run output is unchanged (JSON only).
        rc, out, err, _ = p.run(["--dry-run"])
        self.assertEqual(set(json.loads(out)), {"owner", "would", "argv", "effort_label"})
        self.assertNotIn("웹 관제", out + err)


class SessionSubprocessTest(unittest.TestCase):
    def test_agy_never_invoked(self):
        p = Project(self)
        env = clean_env(PATH=str(p.fakebin) + os.pathsep + os.environ.get("PATH", ""), PYTHONIOENCODING="utf-8")
        session = p.agy_dir / "session.py"

        def run(*args, env_extra=None):
            e = dict(env, **(env_extra or {}))
            return subprocess.run([sys.executable, str(session)] + list(args), cwd=str(p.root), env=e,
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=120)

        cases = [("--dry-run",), (), ("--effort", "high"), ("role", "implementer", "--task", "T1"), ("release",),
                 ("-p", "x"), ("--model", "m"), ("--dangerously-skip-permissions",)]
        for args in cases:
            with self.subTest(args=args):
                r = run(*args)
                self.assertEqual(r.returncode, 2, r.stderr.decode("utf-8", "replace"))
        r = run("status")
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(r.stdout.decode("utf-8"))["owner"]["kind"], "legacy-claude")
        r = run("--dry-run", env_extra={"ASTERBRAID_OWNER": "native-agy:1"})
        self.assertEqual(r.returncode, 2)
        self.assertFalse((p.fakebin / "invoked.txt").exists())
        self.assertEqual(p.s_calls(), [])
        # the fake really is first on PATH (so a launcher call would have been caught)
        found = shutil.which("agy", path=env["PATH"])
        self.assertIsNotNone(found)
        self.assertEqual(os.path.normcase(str(Path(found).parent)), os.path.normcase(str(p.fakebin)))


@contextlib.contextmanager
def chdir(path):
    old = os.getcwd()
    os.chdir(str(path))
    try:
        yield
    finally:
        os.chdir(old)


def short_path(path: Path):
    """The 8.3 short spelling of an existing path, or None when the volume has no short names."""
    if os.name != "nt":
        return None
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, len(buf))
    if not n or n >= len(buf) or os.path.normcase(buf.value) == os.path.normcase(str(path)):
        return None
    return buf.value


class SessionAgyLocationTest(unittest.TestCase):
    """N-AGYFIX: an agy that the repository (project root / cwd) or a relative PATH entry supplies is never
    started. agy is never executed: the runner is fake and every fake agy would only write invoked.txt."""

    def path_env(self, *folders):
        """PATH = the given folders, then the real PATH (for uv), with no relative entries from the host."""
        rest = [e for e in os.environ.get("PATH", "").split(os.pathsep) if e and os.path.isabs(e)]
        return clean_env(PATH=os.pathsep.join([str(f) for f in folders] + rest))

    def assertRefused(self, p, contains, **kw):
        rc, out, err, calls = p.run([], **kw)
        self.assertEqual(rc, 2, err)
        self.assertIn("[ab-agy] 거부:", err)
        self.assertIn(contains, err)
        self.assertEqual(calls, [])
        self.assertEqual(p.s_calls(), [])
        self.assertNotIn(TOKEN, out + err)
        return err

    def assertNotInvoked(self, *folders):
        for folder in folders:
            self.assertFalse((Path(folder) / "invoked.txt").exists(), folder)

    def test_agy_location_root_fake_refused(self):
        p = Project(self)
        make_fake_agy(p.root)  # repository content: <root>/agy.cmd and <root>/agy
        old_path = str(p.fakebin) if os.name == "nt" else os.curdir + os.pathsep + str(p.fakebin)
        with chdir(p.root), mock.patch.dict(os.environ):
            os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
            # positive control: the old resolution (shutil.which, cwd = root) picks the repository's fake
            old = shutil.which("agy", path=old_path)
            self.assertIsNotNone(old)
            self.assertEqual(os.path.normcase(os.path.dirname(os.path.abspath(old))), os.path.normcase(str(p.root)))
            # the launcher refuses that path as the old resolver returns it (relative, from the cwd) and in
            # its absolute form (fail closed), and nothing ran
            self.assertRefused(p, "agy 실행 파일", which=lambda n: shutil.which(n, path=old_path)
                               if n == "agy" else "uv-path")
            err = self.assertRefused(p, "프로젝트 루트 안", which=lambda n: os.path.abspath(
                shutil.which(n, path=old_path)) if n == "agy" else "uv-path")
            self.assertIn(str(p.root), err)
            # the launcher's own resolver does not look at the cwd: the fake outside the root is chosen
            rc, _, err, calls = p.run([], environ=self.path_env(p.fakebin), default_which=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(os.path.normcase(os.path.dirname(calls[0]["argv"][0])), os.path.normcase(str(p.fakebin)))
        self.assertTrue(os.path.isabs(calls[0]["argv"][0]))
        self.assertNotInvoked(p.root, p.fakebin)

    def test_agy_location_root_subfolder_on_path(self):
        p = Project(self)
        sub = make_fake_agy(p.root / "도구 bin")
        with chdir(p.tmp):
            self.assertRefused(p, "프로젝트 루트 안", environ=self.path_env(sub), default_which=True)
            variants = {"upper": str(sub).upper(), "lower": str(sub).lower()} if os.name == "nt" else {}
            if os.name == "nt":
                variants["drive"] = str(sub)[0].swapcase() + str(sub)[1:]
                junction = p.tmp / "링크 bin"
                import _winapi
                _winapi.CreateJunction(str(sub), str(junction))
                self.addCleanup(lambda: os.path.lexists(str(junction)) and os.rmdir(str(junction)))
                variants["junction"] = str(junction)
            for label, folder in variants.items():
                with self.subTest(form=label):
                    self.assertRefused(p, "프로젝트 루트 안", environ=self.path_env(folder), default_which=True)
            # the check itself (also for an injected resolver): every spelling of a root file is refused
            for label, folder in variants.items():
                with self.subTest(check=label):
                    with self.assertRaises(p.mod.Refused):
                        p.mod.check_agy_location(os.path.join(folder, "agy.cmd"), p.root)
        self.assertNotInvoked(sub)

    def test_agy_location_short_name(self):
        p = Project(self)
        sub = make_fake_agy(p.root / "도구 bin long folder name")
        short = short_path(sub)
        if short is None:
            self.skipTest("8.3 short names are not available on this volume")
        with chdir(p.tmp):
            self.assertRefused(p, "프로젝트 루트 안", environ=self.path_env(short), default_which=True)
        self.assertNotInvoked(sub)

    def test_agy_location_cwd(self):
        p = Project(self)
        work = p.tmp / "작업 폴더 cwd"
        sub = make_fake_agy(work / "bin")
        with chdir(work):
            self.assertRefused(p, "현재 폴더(cwd) 안", environ=self.path_env(sub), default_which=True)
            self.assertRefused(p, "현재 폴더(cwd) 안", which=lambda n: str(sub / "agy.cmd") if n == "agy" else "uv")
        self.assertNotInvoked(sub)

    def test_agy_location_relative_path_entries(self):
        p = Project(self)
        make_fake_agy(p.root)
        rel = make_fake_agy(p.root / "상대 bin")
        with chdir(p.root):
            for entry in (os.curdir, "", "상대 bin", "." + os.sep + "상대 bin"):
                with self.subTest(entry=entry):
                    env = self.path_env(p.fakebin)
                    env["PATH"] = entry + os.pathsep + env["PATH"]
                    self.assertRefused(p, "상대 PATH", environ=env, default_which=True)
            # an injected resolver that hands back a relative path is refused too
            self.assertRefused(p, "상대 경로", which=lambda n: "agy.cmd" if n == "agy" else "uv")
            # a relative entry with no agy in it is not searched and not an error
            env = self.path_env(p.fakebin)
            env["PATH"] = "없는 폴더" + os.pathsep + env["PATH"]
            rc, _, err, calls = p.run([], environ=env, default_which=True)
            self.assertEqual(rc, 0, err)
            self.assertEqual(os.path.normcase(os.path.dirname(calls[0]["argv"][0])), os.path.normcase(str(p.fakebin)))
        self.assertNotInvoked(p.root, rel, p.fakebin)

    def test_agy_location_outside_root_allowed(self):
        p = Project(self)
        elsewhere = Path(tempfile.mkdtemp(prefix="agy cwd 다른 곳 ")).resolve()
        self.addCleanup(shutil.rmtree, str(elsewhere), True)
        with chdir(elsewhere):
            path = self.path_env(p.fakebin)
            found = p.mod.resolve_executable("agy", path)
            self.assertEqual(os.path.normcase(os.path.dirname(found)), os.path.normcase(str(p.fakebin)))
            self.assertEqual(p.mod.check_agy_location(found, p.root), found)
            rc, _, err, calls = p.run(["--effort", "high"], environ=path, default_which=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls[0]["argv"], [found, "--agent", "manager", "--settings", p.settings(), "--effort", "high"])
        self.assertNotInvoked(p.fakebin)


class SessionRealCoreTest(unittest.TestCase):
    """SS-5: the real M1-OWN Core (copied from asterbraid/.claude/hooks) in a temp repository, no agy hooks."""

    def ab(self, p, env, *args):
        return subprocess.run([sys.executable, str(p.agy_dir / "ab.py")] + list(args), cwd=str(p.root), env=env,
                              capture_output=True, timeout=120, stdin=subprocess.DEVNULL)

    def owner(self, p):
        r = p.core("owner", "status")
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return json.loads(r.stdout.decode("utf-8"))

    def test_agy_session_real_core_owner(self):
        p = Project(self, real_core=True)
        self.assertEqual(self.owner(p)["kind"], "legacy-claude")
        secret = p.grant_session()
        environ = clean_env(ASTERBRAID_USER_SESSION=secret)
        # dry-run against the real Core: plan only, state.json bytes unchanged
        before = p.state_path().read_bytes()
        rc, out, err, calls = p.run(["--dry-run"], environ=environ)
        self.assertEqual((rc, calls), (0, []), err)
        self.assertEqual(json.loads(out)["would"], "acquire")
        self.assertEqual(p.state_path().read_bytes(), before)
        # start: acquire through the user session, agy env carries the fence and the token
        rc, out, err, calls = p.run([], environ=environ)
        self.assertEqual(rc, 0, err)
        env = calls[0]["env"]
        self.assertEqual(env["ASTERBRAID_OWNER"], "native-agy:1")
        token = env["ASTERBRAID_MANAGER_TOKEN"]
        self.assertTrue(token)
        self.assertNotIn("ASTERBRAID_USER_SESSION", {k.upper() for k in env})
        state_text = p.state_path().read_text(encoding="utf-8")
        for value in (token, secret):
            self.assertNotIn(value, out + err)
            self.assertNotIn(value, state_text)
            self.assertNotIn(value.encode("utf-8"), p.tree_bytes(".asterbraid-tmp", ".agents"))
        st = self.owner(p)
        self.assertEqual((st["kind"], st["epoch"], st["fence"], st["manager_token"]),
                         ("native-agy", 1, "native-agy:1", True))
        # with the agy env, ab.py reaches Core and the A command passes the fence
        r = self.ab(p, env, "sched", "add", "--id", "A1", "--title", "t", "--criteria", "c", "--paths", "src")
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        # without it: ab.py refuses (AB-O) before Core, and Core itself refuses (E-OWN-1)
        r = self.ab(p, clean_env(), "sched", "add", "--id", "A2", "--title", "t", "--criteria", "c", "--paths", "x")
        self.assertEqual(r.returncode, 2)
        self.assertIn("ab-agy로 시작한 세션이 아니다", r.stderr.decode("utf-8"))
        r = p.core("add", "--id", "A3", "--title", "t", "--criteria", "c", "--paths", "y")
        self.assertEqual(r.returncode, 2)
        self.assertIn("실행 소유자가", r.stderr.decode("utf-8"))
        r = p.core("add", "--id", "A4", "--title", "t", "--criteria", "c", "--paths", "z",
                   env=clean_env(ASTERBRAID_OWNER="native-agy:0"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("실행 소유자가", r.stderr.decode("utf-8"))
        ids = {t["id"] for t in json.loads(p.core("status", "--json").stdout.decode("utf-8"))["tasks"]}
        self.assertEqual(ids, {"A1"})
        # a second ab-agy while native-agy owns: owner token, same fence, new token (old one void)
        rc, _, err, calls = p.run([], environ=environ)
        self.assertEqual(rc, 0, err)
        self.assertEqual(calls[0]["env"]["ASTERBRAID_OWNER"], "native-agy:1")
        self.assertNotEqual(calls[0]["env"]["ASTERBRAID_MANAGER_TOKEN"], token)
        # release back to legacy-claude (epoch 2), then release again is a no-op
        rc, out, err, calls = p.run(["release"], environ=environ)
        self.assertEqual((rc, calls), (0, []), err)
        self.assertEqual(json.loads(out)["released"], "native-agy")
        st = self.owner(p)
        self.assertEqual((st["kind"], st["epoch"], st["fence"], st["manager_token"]), ("legacy-claude", 2, None, False))
        rc, out, err, _ = p.run(["release"], environ=environ)
        self.assertEqual((rc, json.loads(out)), (0, {"kind": "legacy-claude", "released": None}), err)
        # with the old fence nothing writes any more
        r = self.ab(p, env, "sched", "add", "--id", "A5", "--title", "t", "--criteria", "c", "--paths", "w")
        self.assertEqual(r.returncode, 2)

    def test_agy_session_real_core_refuses_without_proof(self):
        # a user session Core does not know (Core never falls back to a TTY prompt then): Core refuses
        # acquire, agy is not started, owner stays legacy
        p = Project(self, real_core=True)
        before = p.state_path().read_bytes()
        rc, out, err, calls = p.run([], environ=clean_env(ASTERBRAID_USER_SESSION="not-a-session-secret"))
        self.assertEqual((rc, calls), (2, []))
        self.assertIn("소유권 처리가 거부됐다", err)
        self.assertEqual(self.owner(p)["kind"], "legacy-claude")
        self.assertEqual(p.state_path().read_bytes(), before)


class SessionStaticTest(unittest.TestCase):
    FORBIDDEN_FLAGS = {"--dangerously-skip-permissions", "--print", "-p", "--model", "--mode", "--sandbox", "--login"}
    SPAWNERS = {"call", "run", "Popen", "check_call", "check_output", "system", "popen", "startfile", "spawnl",
                "spawnv", "spawnve", "spawnlp", "spawnvp", "execv", "execve", "execl", "execlp", "execvp", "runner"}

    def sources(self) -> dict:
        return {p: p.read_text(encoding="utf-8") for p in sorted(AGY_SRC.rglob("*.py"))}

    def test_agy_static_single_spawn_site(self):
        files = self.sources()
        session = AGY_SRC / "session.py"
        self.assertIn(session, files)
        agy_literal = re.compile(r"(^|[\\/])(agy|antigravity)(\.exe|\.cmd)?$", re.I)
        runner_calls, which_agy = [], []
        for path, text in files.items():
            tree = ast.parse(text, filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                if name == "runner":
                    runner_calls.append((path, node.lineno))
                if name == "which" and node.args and isinstance(node.args[0], ast.Constant) \
                        and isinstance(node.args[0].value, str) and agy_literal.search(node.args[0].value):
                    which_agy.append((path, node.lineno))
                if name in self.SPAWNERS and node.args:
                    first = node.args[0]
                    elems = first.elts if isinstance(first, (ast.List, ast.Tuple)) else [first]
                    if elems and isinstance(elems[0], ast.Constant) and isinstance(elems[0].value, str):
                        self.assertFalse(agy_literal.search(elems[0].value.strip()),
                                         "{}:{} starts agy by name".format(path, node.lineno))
        self.assertEqual([p for p, _ in runner_calls], [session], runner_calls)
        self.assertEqual([p for p, _ in which_agy], [session], which_agy)
        tree = ast.parse(files[session])
        funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        spawn = funcs["spawn_agy"]
        self.assertEqual(sum(1 for n in ast.walk(spawn) if isinstance(n, ast.Call)
                             and getattr(n.func, "id", None) == "runner"), 1)
        callers = [n for n in funcs.values()
                   if any(isinstance(c, ast.Call) and getattr(c.func, "id", None) == "spawn_agy" for c in ast.walk(n))]
        self.assertEqual(sorted(f.name for f in callers), ["cmd_role", "cmd_start"])
        for fname in ("build_argv", "spawn_agy", "agy_env"):
            consts = {n.value for n in ast.walk(funcs[fname]) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            self.assertEqual(consts & self.FORBIDDEN_FLAGS, set(), fname)
        argv_consts = {n.value for n in ast.walk(funcs["build_argv"]) if isinstance(n, ast.Constant)
                       and isinstance(n.value, str) and n.value.startswith("-")}
        self.assertEqual(argv_consts, {"--agent", "--settings", "--effort", "--conversation"})


if __name__ == "__main__":
    unittest.main()
