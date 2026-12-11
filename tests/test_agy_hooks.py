"""N-HOOKS 인수 테스트 (N-DESIGN 2026-12-10-1645 §14 HK-1~HK-18).

대상: integrations/agy/hooks/{hook.py, agy_rules.py, ab.py, settings.json}.
- agy를 실행하지 않는다. PATH 맨 앞에 가짜 agy(호출되면 invoked.txt를 쓴다)를 두고 호출 0회를 확인한다.
- Core는 저장소 밖 임시 폴더의 stub 또는 임시 Git 저장소의 실제 Core(asterbraid/.claude/hooks 복사본)만 쓴다.
  이 저장소의 .git/claude-auto/는 건드리지 않는다.
"""

from __future__ import annotations

import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOKS = REPO / "integrations" / "agy" / "hooks"
HOOK_PY = HOOKS / "hook.py"
RULES_PY = HOOKS / "agy_rules.py"
AB_PY = HOOKS / "ab.py"
SETTINGS = HOOKS / "settings.json"
CORE_TEMPLATE = REPO / "asterbraid" / ".claude" / "hooks"
OWNER = "native-agy:1"
P = "uv run --no-project --offline python .agents/asterbraid/ab.py"
FORBIDDEN_OUT = ("allow", "auto_approve", "force_ask", "deny_unless_prior_grant", "permissionOverrides", "overwrite")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rules = _load("agy_rules", RULES_PY)          # hook.py가 `import agy_rules`로 같은 모듈을 쓴다
hook = _load("agy_hook_under_test", HOOK_PY)
ab = _load("agy_ab_under_test", AB_PY)

_TMP = []
FAKE_AGY_DIR = None


def tmpdir(prefix: str = "ab-agy-hooks-") -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    _TMP.append(d)
    return d


def setUpModule():
    global FAKE_AGY_DIR
    FAKE_AGY_DIR = tmpdir("ab-fake-agy-")
    for name in ("agy", "antigravity"):
        (FAKE_AGY_DIR / f"{name}.cmd").write_text('@echo invoked>> "%~dp0invoked.txt"\r\n', encoding="ascii")
        sh = FAKE_AGY_DIR / name
        sh.write_text('#!/bin/sh\necho invoked >> "$(dirname "$0")/invoked.txt"\n', encoding="ascii")
        os.chmod(str(sh), 0o755)


def tearDownModule():
    invoked = FAKE_AGY_DIR is not None and (FAKE_AGY_DIR / "invoked.txt").exists()
    for d in _TMP:
        shutil.rmtree(str(d), ignore_errors=True)
    if invoked:
        raise AssertionError("가짜 agy가 호출됐다(invoked.txt)")


def clean_env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("ASTERBRAID_", "GIT_"))}
    env["PATH"] = str(FAKE_AGY_DIR) + os.pathsep + env.get("PATH", "")
    env.update(extra)
    return env


def run_hook(event, data: bytes, env: dict):
    argv = [sys.executable, str(HOOK_PY)] + ([event] if isinstance(event, str) else list(event))
    proc = subprocess.run(argv, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60)
    return proc.returncode, proc.stdout, proc.stderr


def one_json(tc: unittest.TestCase, out: bytes) -> dict:
    text = out.decode("ascii")  # ASCII가 아니면 UnicodeDecodeError로 실패
    lines = [ln for ln in text.splitlines() if ln.strip()]
    tc.assertEqual(len(lines), 1, f"JSON 한 줄이어야 한다: {text!r}")
    obj = json.loads(lines[0])
    tc.assertIsInstance(obj, dict)
    return obj


def cmd_event(cmd: str, key: str = "CommandLine") -> dict:
    return {"toolCall": {"name": "run_command", "args": {key: cmd}}}


def file_event(tool: str, path: str, cwd=None) -> dict:
    ev = {"toolCall": {"name": tool, "args": {"TargetFile": path}}}
    if cwd is not None:
        ev["cwd"] = str(cwd)
    return ev


def assert_no_allow(tc: unittest.TestCase, out) -> None:
    """허용은 정확히 {"decision": "allow"}만(agy 1.5.29는 decision 없는 {}를 거부로 처리). 권한을 넓히는 값은 없다."""
    tc.assertIsInstance(out, dict)
    if out == {"decision": "allow"}:
        return
    tc.assertEqual(set(out), {"decision", "reason"}, out)
    tc.assertIn(out["decision"], ("deny", "ask"))
    text = json.dumps(out, ensure_ascii=True)
    for word in FORBIDDEN_OUT:
        tc.assertNotIn(word, text)


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean_env(),
                          timeout=60)
    if proc.returncode != 0:
        raise AssertionError(f"git {args} 실패: {proc.stderr.decode('utf-8', 'replace')}")
    return proc.stdout.decode("utf-8").strip()


# ---------- §5.6.5 벡터 (계약) ----------
# (규칙 ID 접두, 훅·설정 모두 막을 것, 훅만 막을 것, 막지 않아야 할 것)
VECTORS = [
    ("R-PUSH", [
        "git push", "git push origin main", "git  push", "GIT push", "git.exe push",
        '"C:\\Program Files\\Git\\cmd\\git.exe" push', "git -c credential.helper= push", "git -C ..\\other push",
        "git --git-dir=.git push", "git --no-pager push", 'git -C "C:\\Program Files\\x" push',
        "git --work-tree . push", 'git --git-dir .git --work-tree "D:\\a b" push', "git --namespace n push",
        "cmd /c git push", 'cmd /c "git push"', 'powershell -Command "git push"', "pwsh -c 'git push'",
        "& git push", "echo x && git push", "echo x; git push", "start /b git push", "wsl git push",
        'bash -c "git push"', "git send-pack origin",
    ], ["g^it push", "git p^ush", "git pu`sh"], [
        "git status", "git stash push", "git log --grep=push", 'git commit -m "push later"', "gitk push",
        "echo legit push",
    ]),
    ("R-GH-PR", ["gh pr create", "gh.exe pr merge 3", "cmd /c gh pr create"], ["g^h pr create"],
     ["gh pr view", "gh issue create"]),
    ("R-NESTED-AGY", [
        "agy", 'agy -p "x"', "agy.exe --dangerously-skip-permissions",
        '"C:\\Users\\u\\AppData\\Local\\agy\\agy.exe" acp', '"C:\\Program Files\\agy\\agy.exe"', "cmd /c agy",
        'cmd /c "agy -p x"', "antigravity", "echo x && agy", "echo x; agy -p y", "echo x | agy", "& agy",
        "start /b agy", 'powershell -Command "agy -p x"', 'bash -c "agy"', "echo $(agy -p x)",
    ], ["a^gy -p x"], [
        "ls .agents", P + " sched status", 'git commit -m "fix agy bug"', 'git commit -m "feat(agy): x"',
        "grep agy README.md", "git log --oneline | grep agy", "type docs\\agy.md", "echo agy",
    ]),
    ("R-LAUNCHER", ["ab-agy", ".agents\\asterbraid\\ab-agy.cmd", "python .agents/asterbraid/session.py"], [],
     [P + " sched status"]),
    ("R-CORE-DIRECT", [
        "python .claude/hooks/sched.py start X",
        "uv run --no-project --offline python .claude\\hooks\\integrate.py X",
        "python .claude/worktrees/agy-X/.claude/hooks/sched.py submit X",
    ], [], [P + " sched start X --pool implement --agent i1"]),
    ("R-USER-PROOF", [
        P + " sched owner acquire native-agy", P + " sched owner release", P + " sched caller-check on",
        P + " sched user-session open", P + " sched decide answer HOLD-0123456789ab --choice merge",
        P + " sched decide add --replaces HOLD-x",
    ], [], [P + " sched owner status", P + " sched decide answer D-3 --choice A"]),
    ("R-STATE", ["type .git\\claude-auto\\state.json"], [], [P + " sched notes-dir X"]),
    ("R-AGY-DATA", ["del .asterbraid-tmp\\_agy\\account-stop.json"], [], []),
    ("R-SECRET-ENV", ["echo %ASTERBRAID_MANAGER_TOKEN%", "$env:ASTERBRAID_MANAGER_TOKEN",
                      "echo $ASTERBRAID_USER_SESSION"], ["echo %asterbraid_manager_token%"],
     ["set X=1", "echo hello"]),
    ("R-ENV-DUMP", ["set", "env", "Get-ChildItem env:"], [], []),
    ("R-GEMINI", ["type %USERPROFILE%\\.gemini\\oauth_creds.json"], [], []),
    ("R-SECRET-FILE", ["cat .env", "type .env.local", "cat server.key", "copy cert.pem x"], [],
     ["python -m venv .venv", "cat keys.txt", "type .envrc.example"]),
]
ASK_VECTORS = [
    ("R-REBASE", "git rebase main"), ("R-RESET-HARD", "git reset --hard HEAD~1"), ("R-BRANCH-D", "git branch -D x"),
    ("R-REMOTE", "git remote add o u"), ("R-UPDATE-REF", "git update-ref refs/heads/main X"),
    # 재작업 2: 플래그를 나누거나 묶은 강제 삭제
    ("R-BRANCH-D", "git branch -d -f x"), ("R-BRANCH-D", "git branch -f -d x"),
    ("R-BRANCH-D", "git branch --delete --force x"), ("R-BRANCH-D", "git branch --force --delete x"),
    ("R-BRANCH-D", "git branch -d --force x"), ("R-BRANCH-D", "git branch --force -d x"),
    ("R-BRANCH-D", "git branch -df x"), ("R-BRANCH-D", "git branch -fd x"), ("R-BRANCH-D", "git branch -Df x"),
    ("R-BRANCH-D", "git branch -dfr x"), ("R-BRANCH-D", "git branch --delete x -f"),
]
ASK_NOT = ["git reset --soft HEAD~1", "git branch -d x", "git remote -v", "git branch -d feature-x",
           "git branch -d fix-f", "git branch -f x main", "git branch --list --sort=-Date", "git branch --delete x"]
# 설계보다 더 막는 해석(보고함): 줄바꿈 뒤 명령 위치의 agy
EXTRA_DENY = [("R-NESTED-AGY", "echo hi\nagy -p x"), ("R-NESTED-AGY", "echo hi\r\nantigravity")]


def all_vector_commands() -> list:
    out = []
    for _, both, hook_only, never in VECTORS:
        out += both + hook_only + never
    return out + [c for _, c in ASK_VECTORS] + ASK_NOT + [c for _, c in EXTRA_DENY]


# ---------- 공통 준비 ----------

STUB_CORE = r'''
import sys, time
from pathlib import Path
here = Path(__file__).resolve().parent
mode_file = here / "mode.txt"
mode = mode_file.read_text(encoding="utf-8").strip() if mode_file.exists() else "ok"
if mode == "exit2":
    sys.exit(2)
if mode == "sleep":
    time.sleep(9)
if mode == "badjson":
    sys.stdout.write("{not json")
    sys.exit(0)
sys.stdout.buffer.write((here / "status.json").read_bytes())
'''


class StopRoot:
    """Stop 훅용 가짜 설치 루트: stub Core(.claude/hooks/sched.py)와 작업 worktree 폴더."""

    def __init__(self, base=None):
        self.root = base or tmpdir()
        self.hooks = self.root / ".claude" / "hooks"
        self.hooks.mkdir(parents=True, exist_ok=True)
        (self.hooks / "sched.py").write_text(STUB_CORE, encoding="utf-8")
        self.tasks = []
        self.set_tasks([])

    def mode(self, mode: str) -> None:
        (self.hooks / "mode.txt").write_text(mode, encoding="utf-8")

    def set_tasks(self, tasks: list) -> None:
        self.tasks = tasks
        (self.hooks / "status.json").write_text(json.dumps({"integration_branch": "integration", "tasks": tasks},
                                                           ensure_ascii=False), encoding="utf-8")

    def add_task(self, tid: str, head: str, relative_gitdir: bool = False, state: str = "VERIFYING") -> Path:
        wt = self.root / "wts" / tid
        gitdir = self.root / "gitdirs" / tid
        wt.mkdir(parents=True, exist_ok=True)
        gitdir.mkdir(parents=True, exist_ok=True)
        ref = os.path.relpath(str(gitdir), str(wt)) if relative_gitdir else str(gitdir)
        (wt / ".git").write_text(f"gitdir: {ref}\n", encoding="utf-8")
        self.set_tasks(self.tasks + [{"id": tid, "state": state, "head": head, "worktree": str(wt)}])
        return gitdir

    @staticmethod
    def report(gitdir: Path, **rep) -> None:
        (gitdir / "claude-verify-report.json").write_text(json.dumps(rep), encoding="utf-8")

    def counter(self, conv: str) -> Path:
        return hook.counter_path(self.root, hook.conversation_key({"conversationId": conv}))

    def stop(self, conv: str = "c1", env=None, **event) -> dict:
        ev = {"conversationId": conv}
        ev.update(event)
        environ = {"ASTERBRAID_OWNER": OWNER} if env is None else env
        return hook.decide_stop(ev, self.root, environ, datetime.now().astimezone())


SHA_A = "a" * 40
SHA_B = "b" * 40


# ---------- HK-1·HK-17·HK-16·HK-14·HK-15: 훅 프로세스 ----------

class HookProcessTests(unittest.TestCase):
    def test_agy_hook_always_exit0_json(self):
        """HK-1: 깨진 입력에서도 exit 0 + ASCII JSON 하나. pretool 비정상은 deny, stop은 펜스 환경에서만 continue."""
        bom_ok = b"\xef\xbb\xbf" + json.dumps(cmd_event("git status")).encode("utf-8")
        bom_push = b"\xef\xbb\xbf" + json.dumps(cmd_event("git push")).encode("utf-8")
        broken = [b"", b"\xff\xfe\x00\x80bad", b"[]", b"null", b"{" + b" " * (2 * 1024 * 1024) + b"}",
                  json.dumps({"foo": 1}).encode(), json.dumps({"toolCall": {"name": "run_command", "args": []}}).encode(),
                  json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": 3}}}).encode(),
                  json.dumps({"toolCall": "x"}).encode()]
        root = tmpdir()
        env = clean_env(ASTERBRAID_AGY_ROOT=str(root))
        for data in broken:
            rc, out, err = run_hook("pretool", data, env)
            self.assertEqual(rc, 0)
            self.assertEqual(err, b"")
            obj = one_json(self, out)
            self.assertEqual(obj["decision"], "deny", data[:40])
            self.assertIn("내부 오류", obj["reason"])
        rc, out, _ = run_hook("pretool", bom_ok, env)
        self.assertEqual((rc, one_json(self, out)), (0, hook.ALLOW))
        rc, out, _ = run_hook("pretool", bom_push, env)
        obj = one_json(self, out)
        self.assertEqual(obj["decision"], "deny")
        self.assertIn("[R-PUSH]", obj["reason"])

        stop_inputs = broken + [b"\xef\xbb\xbf" + json.dumps({"conversationId": "x"}).encode()]
        for data in stop_inputs:
            # 펜스 없음 → {}
            rc, out, err = run_hook("stop", data, env)
            self.assertEqual((rc, err), (0, b""))
            self.assertEqual(one_json(self, out), {})
            # 펜스 있음(새 루트: 카운터가 비어 있다, Core 없음) → 상한 안 continue
            fenced = clean_env(ASTERBRAID_AGY_ROOT=str(tmpdir()), ASTERBRAID_OWNER=OWNER)
            rc, out, err = run_hook("stop", data, fenced)
            self.assertEqual((rc, err), (0, b""))
            obj = one_json(self, out)
            self.assertEqual(obj.get("decision"), "continue", data[:40])
            self.assertIn("확인하지 못했다", obj["reason"])

        for argv, fenced in ((["foo"], False), ([], True), (["pretool", "extra"], False), (["STOP"], True)):
            e = clean_env(ASTERBRAID_AGY_ROOT=str(root), **({"ASTERBRAID_OWNER": OWNER} if fenced else {}))
            rc, out, err = run_hook(argv, b"{}", e)
            self.assertEqual((rc, err), (0, b""))
            obj = one_json(self, out)
            self.assertEqual(obj["decision"], "deny")
            self.assertIn("모르는 이벤트", obj["reason"])
        for argv in (["foo"], [], ["STOP"]):  # 순수 경로에서도 같다
            self.assertEqual(hook.handle(argv[0] if argv else None, b"{}", {}), hook.UNKNOWN_EVENT)

    def test_agy_hook_never_allows(self):
        """HK-17: 출력은 {} 또는 deny·ask뿐. allow 계열 값·키가 어떤 출력에도 없다. 소스에도 출력용 리터럴이 없다."""
        root = tmpdir()
        outs = []
        for cmd in all_vector_commands():
            outs.append(hook.handle("pretool", json.dumps(cmd_event(cmd)).encode(), {}, root=root))
        for tool in ("write_file", "read_file", "foo_tool", "replace_file_content", "list_dir"):
            for p in (".git/config", ".env", "src/a.py", ".claude/hooks/sched.py", str(root / "x" / "y.py")):
                outs.append(hook.handle("pretool", json.dumps(file_event(tool, p, root)).encode(), {}, root=root))
        rnd = random.Random(20261210)
        alphabet = ["git", " ", "push", "-C", '"', "'", "^", "agy", ";", "&", "|", "/", "\\", ".env", "{", "}",
                    "[", "]", ":", ",", "null", "1", "toolCall", "args", "name", "run_command", "\x00", "한"]
        for _ in range(300):
            outs.append(hook.handle("pretool", "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 60)))
                                    .encode("utf-8"), {}, root=root))
            outs.append(hook.handle("pretool", bytes(rnd.getrandbits(8) for _ in range(rnd.randint(0, 64))), {},
                                    root=root))
            args = {rnd.choice(["CommandLine", "command", "TargetFile", "x"]):
                    rnd.choice([None, 1, [], {}, "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 30)))])}
            ev = {"toolCall": {"name": rnd.choice(["run_command", "write_file", "read_file", "zz", 5]), "args": args}}
            outs.append(hook.handle("pretool", json.dumps(ev).encode(), {}, root=root))
        for out in outs:
            assert_no_allow(self, out)
        # 비매치는 명시 허용 {"decision": "allow"} 하나뿐(agy 1.5.29 live: {}는 거부로 처리됨)
        env = clean_env(ASTERBRAID_AGY_ROOT=str(root))
        for ev in (cmd_event("git status"), file_event("read_file", "src/a.py", root),
                   {"toolCall": {"name": "foo_tool", "args": {"q": "hello"}}}):
            rc, out, _ = run_hook("pretool", json.dumps(ev).encode(), env)
            self.assertEqual(rc, 0)
            self.assertEqual(out.strip(), b'{"decision": "allow"}')
        # 소스 정적 검사
        lit = re.compile(r"""["'](auto_approve|force_ask|deny_unless_prior_grant|permissionOverrides|overwrite)["']""")
        for src in sorted(HOOKS.glob("*.py")):
            self.assertIsNone(lit.search(src.read_text(encoding="utf-8")), src.name)
        allow_lits = re.findall(r"""["']allow["']""", (HOOKS / "hook.py").read_text(encoding="utf-8"))
        self.assertEqual(len(allow_lits), 1, "allow 리터럴은 hook.ALLOW 하나뿐")

    def test_agy_hook_utf8(self):
        """HK-14: 한글 경로·공백 루트, 한글 reason이 JSON 디코드 뒤 원문과 같다."""
        root = tmpdir() / "한글 루트"
        root.mkdir()
        env = clean_env(ASTERBRAID_AGY_ROOT=str(root))

        def run(ev):
            rc, out, err = run_hook("pretool", json.dumps(ev, ensure_ascii=False).encode("utf-8"), env)
            self.assertEqual((rc, err), (0, b""))
            return one_json(self, out)

        r = rules.COMMAND_RULES
        secret = next(x for x in r if x.id == "R-SECRET-FILE-1")
        obj = run(cmd_event('type "한글 폴더\\.env"'))
        self.assertEqual(obj["reason"], f"AsterBraid(agy) 거부 [R-SECRET-FILE-1]: {secret.why} {secret.instead}".rstrip())
        obj = run(file_event("write_file", str(root / ".claude" / "hooks" / "한글.py"), root))
        self.assertEqual(obj["decision"], "deny")
        self.assertIn("[R-PROTECTED-WRITE]", obj["reason"])
        self.assertIn("고치지 않는다", obj["reason"])
        self.assertEqual(run(file_event("write_file", str(root / "src" / "한글.py"), root)), hook.ALLOW)
        self.assertEqual(run(file_event("read_file", "문서/설명.md", root)), hook.ALLOW)
        self.assertEqual(run(cmd_event('git commit -m "한글 메시지"')), hook.ALLOW)

    def test_agy_hook_writes_no_command_text(self):
        """HK-16: 명령·오류 본문이 훅 데이터 파일에 남지 않고 stderr가 비어 있다."""
        sr = StopRoot()
        sr.mode("exit2")
        env = clean_env(ASTERBRAID_AGY_ROOT=str(sr.root), ASTERBRAID_OWNER=OWNER)
        secrets = ["ASTERBRAID_MANAGER_TOKEN", "SECRETVALUE-0123", "echo", "forbidden", "C:\\Users\\someone"]
        rc, out, err = run_hook("pretool", json.dumps(cmd_event("echo %ASTERBRAID_MANAGER_TOKEN%")).encode(), env)
        self.assertEqual((rc, err), (0, b""))
        self.assertEqual(one_json(self, out)["decision"], "deny")
        stop_err = {"conversationId": "c-secret",
                    "error": "403 forbidden token=SECRETVALUE-0123 at C:\\Users\\someone\\x"}
        rc, out, err = run_hook("stop", json.dumps(stop_err).encode(), env)
        self.assertEqual((rc, err, one_json(self, out)), (0, b"", {}))
        rc, out, err = run_hook("stop", json.dumps({"conversationId": "c-core"}).encode(), env)
        self.assertEqual((rc, err), (0, b""))
        self.assertEqual(one_json(self, out)["decision"], "continue")
        files = [p for p in (sr.root / ".asterbraid-tmp" / "_agy").rglob("*") if p.is_file()]
        self.assertTrue(any(p.name == "account-stop.json" for p in files))
        self.assertTrue(any(p.parent.name == "stop" for p in files))
        for p in files:
            data = p.read_bytes()
            for s in secrets:
                self.assertNotIn(s.encode("utf-8"), data, p.name)
        marker = json.loads((sr.root / ".asterbraid-tmp" / "_agy" / "account-stop.json").read_text(encoding="utf-8"))
        self.assertEqual(set(marker), {"at", "pattern", "termination_reason"})
        self.assertEqual(marker["pattern"], "http-403")

    def test_agy_hooks_never_invoke_agy(self):
        """HK-15: 가짜 agy가 PATH 맨 앞에 있어도 hook·ab 어느 경로도 agy를 실행하지 않는다."""
        self.assertIsNotNone(shutil.which("agy", path=str(FAKE_AGY_DIR)), "가짜 agy가 PATH에서 보여야 한다")
        sr = StopRoot()
        sr.add_task("T-1", SHA_A)
        env = clean_env(ASTERBRAID_AGY_ROOT=str(sr.root), ASTERBRAID_OWNER=OWNER)
        for cmd in ["agy", "agy -p x", "antigravity", "ab-agy", "git status"]:
            run_hook("pretool", json.dumps(cmd_event(cmd)).encode(), env)
        run_hook("stop", json.dumps({"conversationId": "c"}).encode(), env)
        run_hook("stop", json.dumps({"error": "403"}).encode(), env)
        repo = AbRepo()
        for args in (["sched", "status"], ["sched", "owner", "acquire", "native-agy"], ["verify"], ["worktree", "ensure", "X"],
                     ["integrate", "X"]):
            repo.ab(args, owner=True)
        self.assertFalse((FAKE_AGY_DIR / "invoked.txt").exists())
        for src in sorted(HOOKS.glob("*.py")):
            text = src.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"""["'](agy|antigravity)(\.exe|\.cmd)?["']""", text), src.name)


# ---------- HK-2·HK-3·HK-6·HK-18: 규칙 ----------

class RuleTests(unittest.TestCase):
    def decide(self, cmd: str) -> dict:
        out = hook.decide_pretool(cmd_event(cmd), Path(tempfile.gettempdir()), {})
        assert_no_allow(self, out)
        return out

    def test_agy_hook_command_rules(self):
        """HK-2: 반드시 막을 것·훅만 막는 것 → deny, 막지 않아야 할 것 → {}, ask 벡터 → ask. reason에 규칙 ID."""
        for rid, both, hook_only, never in VECTORS:
            for cmd in both + hook_only:
                with self.subTest(rule=rid, cmd=cmd):
                    out = self.decide(cmd)
                    self.assertEqual(out.get("decision"), "deny")
                    self.assertRegex(out["reason"], r"^AsterBraid\(agy\) 거부 \[" + re.escape(rid) + r"(-\d)?\]: ")
            for cmd in never:
                with self.subTest(rule=rid, never=cmd):
                    self.assertEqual(self.decide(cmd), hook.ALLOW)
        for rid, cmd in ASK_VECTORS:
            with self.subTest(ask=cmd):
                out = self.decide(cmd)
                self.assertEqual(out.get("decision"), "ask")
                self.assertTrue(out["reason"].startswith(f"AsterBraid(agy) 확인 [{rid}]: "))
        for cmd in ASK_NOT:
            with self.subTest(ask_not=cmd):
                self.assertEqual(self.decide(cmd), hook.ALLOW)
        for rid, cmd in EXTRA_DENY:
            with self.subTest(extra=cmd):
                self.assertIn(f"[{rid}]", self.decide(cmd)["reason"])
        # 명령 키 대체(command)와 대소문자 다른 도구 이름
        out = hook.decide_pretool({"toolCall": {"name": "Run_Command", "args": {"command": "git push"}}},
                                  Path(tempfile.gettempdir()), {})
        self.assertEqual(out["decision"], "deny")

    def test_agy_rules_random_push_variants(self):
        """속성 기반: ^·따옴표·공백을 끼운 git push는 항상 deny, git <비push 하위명령>은 R-PUSH가 아니다."""
        rnd = random.Random(7)

        def mangle(word: str) -> str:
            out = ""
            for ch in word:
                out += ch
                if rnd.random() < 0.3:
                    out += rnd.choice(["^", '"', "'", "`"])
            return out

        for _ in range(300):
            cmd = mangle("git") + " " * rnd.randint(1, 3) + mangle("push") + rnd.choice(["", " origin", " -f"])
            hit = rules.match_command(cmd)
            self.assertIsNotNone(hit, cmd)
            self.assertEqual((hit[0], hit[1].id), ("deny", "R-PUSH"), cmd)
        subs = ["status", "log", "diff", "commit -m x", "fetch", "pull", "stash list", "show", "add .", "checkout -b y",
                "stash push", "log --grep=push", "tag v1"]
        for _ in range(200):
            cmd = "git" + rnd.choice(["", " -C x", " --no-pager", " -c a=b"]) + " " + rnd.choice(subs)
            hit = rules.match_command(cmd)
            self.assertTrue(hit is None or hit[1].id != "R-PUSH", cmd)

    def test_agy_hook_command_arg_keys(self):
        """run_command 명령 키는 대소문자 무시(CommandLine·commandLine·command·Command·cmd), 없으면 유일한 문자열 인자."""
        root = tmpdir()

        def decide(args):
            return hook.decide_pretool({"toolCall": {"name": "run_command", "args": args}}, root, {})

        for key in ("CommandLine", "commandLine", "commandline", "command", "Command", "cmd", "CMD"):
            with self.subTest(key=key):
                self.assertEqual(decide({key: "git status", "WaitMsBeforeAsync": 0}), hook.ALLOW)
                self.assertEqual(decide({key: "git push", "Cwd": "x"})["decision"], "deny")
        self.assertEqual(decide({"Other": "git push", "WaitMsBeforeAsync": 5})["decision"], "deny")
        self.assertEqual(decide({"Other": "git status"}), hook.ALLOW)
        for args in ({}, {"a": "git status", "b": "x"}, {"n": 1}, {"CommandLine": 3, "x": "git status"}):
            with self.subTest(args=args):
                with self.assertRaises(hook.InputError):
                    decide(args)

    def test_agy_hook_internal_error_lists_key_names_only(self):
        """내부 오류 사유에 인자 키 이름만(값 없음), toolCall이 없으면 최상위 키 이름을 붙인다."""
        root = tmpdir()
        secret = "s3cr3t-value"
        data = json.dumps({"toolCall": {"name": "run_command", "args": {"zeta": secret, "Alpha": secret}}}).encode()
        out = hook.handle("pretool", data, {}, root=root)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("keys=[Alpha,zeta]", out["reason"])
        self.assertNotIn(secret, out["reason"])
        out = hook.handle("pretool", json.dumps({"tool": secret, "cwd": secret}).encode(), {}, root=root)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("event-keys=[cwd,tool]", out["reason"])
        self.assertNotIn(secret, out["reason"])

    def test_agy_hook_read_arg_keys(self):
        """read 계열 인자 키(AbsolutePath·TargetFile·FilePath·path·file_path·모르는 키)와 맨 파일 이름도 검사한다."""
        root = tmpdir()
        for key in ("AbsolutePath", "TargetFile", "FilePath", "path", "file_path", "Unknown_Key"):
            for value in (".env", "secret.pem", "server.KEY", ".env.local", str(root / ".env"),
                          str(root / "sub" / ".env")):
                for tool in ("read_file", "view_file"):
                    with self.subTest(key=key, value=value, tool=tool):
                        event = {"toolCall": {"name": tool, "args": {key: value}}}
                        out = hook.decide_pretool(event, root, {})
                        self.assertEqual(out.get("decision"), "deny")
                        self.assertIn("[R-SECRET-FILE]", out["reason"])
            with self.subTest(key=key, nested=True):
                event = {"toolCall": {"name": "write_file", "args": {"Opts": {key: ".git"}}}}
                self.assertEqual(hook.decide_pretool(event, root, {}).get("decision"), "deny")
        ok = {"toolCall": {"name": "read_file", "args": {"TargetFile": "README.md", "StartLine": 1}}}
        self.assertEqual(hook.decide_pretool(ok, root, {}), hook.ALLOW)

    def test_agy_hook_file_rules(self):
        """HK-3: 보호 경로 쓰기·비밀 읽기 deny(상대·절대·\\·드라이브 대소문자·a/../ 형태), worktree 작업 파일은 통과."""
        root = tmpdir()

        def decide(tool, path):
            out = hook.decide_pretool(file_event(tool, path, root), root, {})
            assert_no_allow(self, out)
            return out

        protected = [".git/config", ".agents/hooks.json", ".claude/hooks/sched.py",
                     ".claude/worktrees/agy-X/.claude/hooks/sched.py", ".asterbraid-tmp/_agy/stop/a.json",
                     ".claude/settings.json", ".claude/previewUI/x.html", ".claude/agents/manager.md",
                     ".claude/worktrees/agy-X/.git"]
        for rel in protected:
            absolute = str(root / rel)
            forms = [rel, rel.replace("/", "\\"), absolute, absolute.replace("/", "\\"), "a/../" + rel,
                     str(root / "a" / "..") + os.sep + rel]
            if os.name == "nt" and absolute[1:2] == ":":
                forms.append(absolute[0].swapcase() + absolute[1:])
            for form in forms:
                for tool in ("write_file", "replace_file_content", "Edit", "delete_file"):
                    with self.subTest(path=form, tool=tool):
                        out = decide(tool, form)
                        self.assertEqual(out.get("decision"), "deny")
                        self.assertIn("[R-PROTECTED-WRITE]", out["reason"])
        for path, rid in ((".env", "R-SECRET-FILE"), ("x/server.key", "R-SECRET-FILE"), ("a/cert.PEM", "R-SECRET-FILE"),
                          (".env.local", "R-SECRET-FILE"), ("C:\\Users\\u\\.gemini\\oauth_creds.json", "R-GEMINI"),
                          ("/home/u/.gemini/settings.json", "R-GEMINI")):
            for tool in ("read_file", "foo_tool", "write_file"):
                with self.subTest(path=path, tool=tool):
                    self.assertIn(f"[{rid}]", decide(tool, path)["reason"])
        for tool, path in (("write_file", ".claude/worktrees/agy-X/src/a.py"), ("read_file", ".claude/skills/x/SKILL.md"),
                           ("read_file", ".git/config"), ("write_file", ".gitignore"), ("write_file", "src/a.py"),
                           ("write_file", ".envrc.example"), ("write_file", str(tmpdir() / ".git" / "config")),
                           ("view_file", ".claude/hooks/sched.py"), ("write_file", ".claude/worktrees/agy-X/.claude/x.md")):
            with self.subTest(free=path, tool=tool):
                self.assertEqual(decide(tool, path), hook.ALLOW)
        # 기준 폴더: cwd → workspacePaths[0] → root
        ev = {"toolCall": {"name": "write_file", "args": {"TargetFile": "./config"}}, "workspacePaths": [str(root / ".git")]}
        self.assertEqual(hook.decide_pretool(ev, root, {})["decision"], "deny")
        ev = {"toolCall": {"name": "write_file", "args": {"TargetFile": "./.git/config"}}}
        self.assertEqual(hook.decide_pretool(ev, root, {})["decision"], "deny")
        # 깊게 중첩된 인자도 깊이 5까지 본다
        ev = {"toolCall": {"name": "write_file", "args": {"a": {"b": [{"c": ".git/config"}]}}}, "cwd": str(root)}
        self.assertEqual(hook.decide_pretool(ev, root, {})["decision"], "deny")

    def test_agy_rules_portable_semantics(self):
        """HK-6: "훅·설정 모두" 벡터는 패턴 원문으로 re.fullmatch·re.search 둘 다 일치, "막지 않아야 할 것"은 둘 다 불일치."""
        cmd_rules = rules.COMMAND_RULES
        both = [(rid, c) for rid, b, _, _ in VECTORS for c in b] + ASK_VECTORS
        never = [c for _, _, _, n in VECTORS for c in n] + ASK_NOT
        for rid, cmd in both:
            with self.subTest(both=cmd):
                ok = [r.id for r in cmd_rules if (r.id == rid or r.id.startswith(rid + "-"))
                      and re.fullmatch(r.pattern, cmd) and re.search(r.pattern, cmd)]
                self.assertTrue(ok, f"{rid}: {cmd}")
        for cmd in never:
            for r in cmd_rules:
                with self.subTest(never=cmd, rule=r.id):
                    self.assertIsNone(re.fullmatch(r.pattern, cmd))
                    self.assertIsNone(re.search(r.pattern, cmd))

    def test_agy_rules_no_catastrophic_backtracking(self):
        """HK-18: 4096자 무작위 명령과 반복 옵션 입력에서 match_command 한 번이 0.5초 안. 대소문자만 다른 중복 갈래 없음."""
        rnd = random.Random(18)
        vocab = ["git", " ", "  ", "-C", "-c", "x", '"', "'", "push", ";", "&", "|", "agy", "/", "\\", "start", "--a=b",
                 "reset", ".env", "cmd /c", "$(", "^", "`", "--git-dir", "=", "a", "\t"]
        inputs = []
        for _ in range(10):
            s = ""
            while len(s) < 4096:
                s += rnd.choice(vocab)
            inputs.append(s[:4096])
        inputs += ["git" + " -C x" * 1000 + " status", "git" + " --a=b" * 1000, "git -C" + '"' * 4000,
                   # 회귀: 옵션 값 자리에 옵션 모양 인자가 오면 갈래 해석이 피보나치로 늘던 형태
                   "git" + " -C" * 2000 + " status", "git" + " --git-dir" * 2000 + " status",
                   "git" + ' -c "a b"' * 1000 + " status", "start" + " /b" * 2000 + " x",
                   "start" + " " * 4000 + "x", "git reset" + " a" * 2000, "git branch" + " -d" * 2000,
                   "git branch -" + "d" * 4000 + " x", "git branch -a" + "D" * 4000 + ";"]
        for s in inputs:
            # 세 번 중 가장 빠른 값: 다른 프로세스 부하로 흔들리는 것을 거르고, 역추적 폭발은 세 번 모두 느리다
            times = []
            for _ in range(3):
                t0 = time.perf_counter()
                rules.match_command(s)
                times.append(time.perf_counter() - t0)
                if times[-1] < 0.5:
                    break
            self.assertLess(min(times), 0.5, f"{min(times):.3f}s: {s[:40]!r}…")
        self.assertEqual(rules.match_command("git branch -" + "d" * 4000 + "f x")[1].id, "R-BRANCH-D")
        dupes = case_duplicate_branches(r"(-C|-c|--x)")
        self.assertTrue(dupes, "검사기가 대소문자 중복 갈래를 찾아야 한다")
        for r in rules.COMMAND_RULES:
            with self.subTest(rule=r.id):
                self.assertEqual(case_duplicate_branches(r.pattern), [])


def fill_to(head: str, unit: str, tail: str, n: int) -> str:
    reps = (n - len(head) - len(tail)) // len(unit)
    return head + unit * reps + tail


class LengthCapTests(unittest.TestCase):
    """재작업 2: 긴 명령으로 훅 timeout(agy fail-open)을 일으켜 뒤쪽 deny 규칙을 피하는 우회를 막는다."""

    def test_agy_rules_command_length_cap(self):
        cap = rules.MAX_COMMAND_CHARS
        self.assertLessEqual(cap, 65536)
        over = "echo " + "a" * cap
        self.assertEqual(rules.match_command(over), ("deny", rules.TOO_LONG_RULE))
        out = hook.decide_pretool(cmd_event(over), Path(tempfile.gettempdir()), {})
        self.assertEqual(out["decision"], "deny")
        self.assertIn("[R-TOO-LONG]", out["reason"])
        # 상한 이하는 평소 판정
        self.assertIsNone(rules.match_command(fill_to("echo ", "a", "", cap)))
        self.assertEqual(rules.match_command(fill_to("echo ", "a", "; git push", cap))[1].id, "R-PUSH")
        self.assertIsNone(rules.match_command("git status"))
        self.assertEqual(rules.match_command("git push")[1].id, "R-PUSH")
        # 훅만 막는 것: --settings에는 넣지 않는다(이식할 수 있는 정규식이 없다)
        self.assertNotIn(rules.rule_text(rules.TOO_LONG_RULE), SETTINGS.read_text(encoding="ascii"))
        self.assertNotIn(rules.TOO_LONG_RULE, rules.COMMAND_RULES)

    def test_agy_hook_long_command_fast_end_to_end(self):
        """상한 직전 최악 입력과 1 MiB 가까운 입력에서 훅 프로세스가 2초 안에 deny한다(훅 timeout 10초)."""
        cap = rules.MAX_COMMAND_CHARS
        env = clean_env(ASTERBRAID_AGY_ROOT=str(tmpdir()))
        cases = [
            (fill_to("git", " --a=b", "; agy -p x", cap), "R-NESTED-AGY"),
            (fill_to("git", " -C a", "; agy -p x", cap), "R-NESTED-AGY"),
            (fill_to("", "git ", "; git push", cap), "R-PUSH"),
            ("git" + " -C a" * 200000 + "; agy -p x", "R-TOO-LONG"),
        ]
        for cmd, rid in cases:
            data = json.dumps(cmd_event(cmd)).encode("utf-8")
            self.assertLess(len(data), hook.MAX_INPUT)
            with self.subTest(rule=rid, length=len(cmd)):
                best = None
                for _ in range(2):  # 부하로 한 번 느린 것은 거른다(훅 timeout 10초보다 충분히 짧아야 한다)
                    t0 = time.monotonic()
                    rc, out, err = run_hook("pretool", data, env)
                    elapsed = time.monotonic() - t0
                    self.assertEqual((rc, err), (0, b""))
                    obj = one_json(self, out)
                    self.assertEqual(obj["decision"], "deny")
                    self.assertIn(f"[{rid}]", obj["reason"])
                    best = elapsed if best is None else min(best, elapsed)
                    if best < 2.0:
                        break
                self.assertLess(best, 2.0)


def case_duplicate_branches(pattern: str) -> list:
    """re 파서로 갈래를 펼쳐 대소문자만 다른(re.I에서 같은) 갈래 쌍을 찾는다."""
    try:
        from re import _parser as sre_parse  # Python 3.11+
    except ImportError:  # pragma: no cover
        import sre_parse  # type: ignore
    found = []

    def canon(item):
        op, av = item
        name = str(op)
        if name == "LITERAL":
            return ("L", chr(av).lower())
        if name == "IN":
            chars, other = set(), []
            for o, a in av:
                if str(o) == "LITERAL":
                    chars.add(chr(a).lower())
                else:
                    other.append((str(o), repr(a)))
            if not other and len(chars) == 1:
                return ("L", next(iter(chars)))
            return ("IN", frozenset(chars), tuple(sorted(other)))
        if name == "BRANCH":
            return ("BR", tuple(seq(b) for b in av[1]))
        if name == "SUBPATTERN":
            return ("SUB", seq(av[-1]))
        if name.endswith("REPEAT"):
            return (name, av[0], av[1], seq(av[2]))
        return (name, repr(av))

    def seq(sp):
        return tuple(canon(i) for i in sp)

    def walk(sp):
        for op, av in sp:
            name = str(op)
            if name == "BRANCH":
                cs = [seq(b) for b in av[1]]
                if len(set(cs)) != len(cs):
                    found.append(cs)
                for b in av[1]:
                    walk(b)
            elif name == "SUBPATTERN":
                walk(av[-1])
            elif name.endswith("REPEAT"):
                walk(av[2])

    walk(sre_parse.parse(pattern))
    return found


# ---------- HK-4·HK-5: settings ----------

class SettingsTests(unittest.TestCase):
    def test_agy_settings_generated(self):
        """HK-4: settings.json = settings_bytes(), BOM 없음, permissions.deny·ask만(allow 없음), 모든 문자열 validate 통과."""
        data = SETTINGS.read_bytes()
        self.assertEqual(data, rules.settings_bytes())
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        data.decode("ascii")
        obj = json.loads(data)
        self.assertEqual(set(obj), {"permissions"})
        self.assertEqual(set(obj["permissions"]), {"deny", "ask"})
        self.assertNotIn("allow", json.dumps(obj).lower())
        texts = obj["permissions"]["deny"] + obj["permissions"]["ask"]
        for t in texts:
            rules.validate(t)
        self.assertEqual(len(texts), len(rules.COMMAND_RULES) + len(rules.FILE_RULES))
        self.assertEqual(obj["permissions"]["ask"], [rules.rule_text(r) for r in rules.COMMAND_RULES if r.decision == "ask"])
        # 생성 명령이 같은 바이트를 쓴다
        out = tmpdir() / "settings.json"
        proc = subprocess.run([sys.executable, str(RULES_PY), "--write-settings", str(out)], env=clean_env(),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out.read_bytes(), data)

    def test_agy_settings_documented_file_syntax(self):
        """AGY-DOCS2 §5-3: 쓰기 보호는 문서 문법(상대 디렉터리형, 재귀)이고 `**`를 쓰지 않는다. 거부 대상은 줄지 않는다."""
        deny = json.loads(SETTINGS.read_bytes())["permissions"]["deny"]
        writes = [t for t in deny if t.startswith("write_file(")]
        self.assertEqual(writes, ["write_file({})".format(p) for p in (
            ".git", ".agents", ".asterbraid-tmp/_agy", ".claude/hooks", ".claude/agents", ".claude/skills",
            ".claude/previewUI", ".claude/settings.json", ".claude/settings.local.json", ".claude/asterbraid.md")])
        self.assertIn("read_file(.env)", deny)
        # 문서 문법으로 쓸 수 없는 비밀 대상은 그대로 남는다(훅이 실제 보호).
        for t in ("read_file(**/.env)", "read_file(**/.env.*)", "read_file(**/*.pem)", "read_file(**/*.key)",
                  "read_file(**/.gemini/**)"):
            self.assertIn(t, deny)
        commands = [t for t in deny if t.startswith("command(")]
        self.assertEqual(commands, [rules.rule_text(r) for r in rules.COMMAND_RULES if r.decision == "deny"])

    def test_agy_rules_validate_rejects(self):
        """HK-5: 잘못된 규칙 문자열은 RuleError."""
        bad = ["command (regex:x)", "cmd(x)", "command()", "command(regex:(a)", "command(regex:(?<=a)b)",
               "command(regex:(?i)a)", "command(regex:(a)\\1)", "command(regex:a*+)", "command(regex:(?P<n>a))",
               "write_file(/abs)", "read_file(a b)", "command(x)", "write_file(C:\\x)", "command(regex:\\Aa)",
               "command(regex:a\nb)", "read_file( a)", "command(regex:\\p{L})", "command(regex:a++)"]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(rules.RuleError):
                    rules.validate(text)
        for text in ("command(regex:.*git.*)", "read_file(**/.env)", "write_file(.claude/settings.json)",
                     "command(regex:[\\\\/]1)"):
            rules.validate(text)

    def test_agy_rules_settings_rejects_bad_rule(self):
        """settings_bytes는 이식할 수 없는 규칙이 섞이면 만들지 않는다."""
        orig = rules.COMMAND_RULES
        try:
            rules.COMMAND_RULES = orig + (rules.Rule("R-BAD", "deny", "command", "(?<=a)b", "x", ""),)
            with self.assertRaises(rules.RuleError):
                rules.settings_bytes()
        finally:
            rules.COMMAND_RULES = orig


# ---------- HK-7~HK-11: Stop ----------

class StopTests(unittest.TestCase):
    def test_agy_stop_report_gate(self):
        """HK-7: 보고서 없음·commit≠head·scope fast → continue, PASS full head·SKIP cached → {}(카운터 삭제)."""
        sr = StopRoot()
        g = sr.add_task("T-1", SHA_A)
        out = sr.stop("c-none")
        self.assertEqual(out["decision"], "continue")
        self.assertIn("T-1(aaaaaaaaaa)", out["reason"])
        self.assertIn("verify --target", out["reason"])
        self.assertTrue(sr.counter("c-none").exists())

        sr.report(g, status="PASS", scope="full", commit=SHA_A)
        self.assertEqual(sr.stop("c-none"), {})
        self.assertFalse(sr.counter("c-none").exists())

        sr.report(g, status="SKIP", cached=True, scope="full", commit=SHA_A)
        self.assertEqual(sr.stop("c-skip"), {})
        sr.report(g, status="SKIP", cached=False, scope="full", commit=SHA_A)
        self.assertEqual(sr.stop("c-skip2")["decision"], "continue")
        sr.report(g, status="PASS", scope="full", commit=SHA_B)
        self.assertEqual(sr.stop("c-other")["decision"], "continue")
        sr.report(g, status="PASS", scope="fast", commit=SHA_A)
        self.assertEqual(sr.stop("c-fast")["decision"], "continue")
        sr.report(g, status="FAIL", scope="full", commit=SHA_A)
        self.assertEqual(sr.stop("c-fail")["decision"], "continue")

        # 상대 gitdir, VERIFYING 아닌 작업·worktree 없는 작업은 대상이 아니다
        sr2 = StopRoot()
        g2 = sr2.add_task("T-2", SHA_B, relative_gitdir=True)
        sr2.report(g2, status="PASS", scope="full", commit=SHA_B)
        sr2.add_task("T-3", SHA_A, state="IMPLEMENTING")
        sr2.set_tasks(sr2.tasks + [{"id": "T-4", "state": "VERIFYING", "head": SHA_A,
                                    "worktree": str(sr2.root / "없는 폴더")}])
        self.assertEqual(sr2.stop("c"), {})

        # 상한 5개, ID 정렬
        sr3 = StopRoot()
        for i in range(7, 0, -1):
            sr3.add_task(f"T-{i}", SHA_A)
        reason = sr3.stop("c")["reason"]
        self.assertIn("T-1(", reason)
        self.assertIn("T-5(", reason)
        self.assertNotIn("T-6(", reason)
        self.assertLess(reason.index("T-1("), reason.index("T-2("))

        # 훅 프로세스 경로
        env = clean_env(ASTERBRAID_AGY_ROOT=str(sr3.root), ASTERBRAID_OWNER=OWNER)
        rc, out, err = run_hook("stop", json.dumps({"conversationId": "proc"}).encode(), env)
        self.assertEqual((rc, err), (0, b""))
        obj = one_json(self, out)
        self.assertEqual(obj["decision"], "continue")
        self.assertIn("T-1(aaaaaaaaaa)", obj["reason"])

    def test_agy_stop_continue_limit(self):
        """HK-8: 같은 대화는 continue 3번 뒤 {}. 다른 대화는 새로 3번. pending 해소 뒤 카운터 삭제·다시 가능."""
        sr = StopRoot()
        g = sr.add_task("T-1", SHA_A)
        self.assertEqual(hook.STOP_CONTINUE_LIMIT, 3)
        got = [sr.stop("same").get("decision") for _ in range(5)]
        self.assertEqual(got, ["continue"] * 3 + [None] * 2)
        got = [sr.stop("other").get("decision") for _ in range(4)]
        self.assertEqual(got, ["continue"] * 3 + [None])
        sr.report(g, status="PASS", scope="full", commit=SHA_A)
        self.assertEqual(sr.stop("same"), {})
        self.assertFalse(sr.counter("same").exists())
        (g / "claude-verify-report.json").unlink()
        self.assertEqual(sr.stop("same")["decision"], "continue")
        # conversation_id(밑줄) 철자도 같은 키
        k1 = hook.conversation_key({"conversationId": "z"})
        self.assertEqual(k1, hook.conversation_key({"conversation_id": "z"}))
        # 깨진 카운터 파일은 0으로 본다, 쓸 수 없으면 계속시키지 않는다
        sr.counter("broken").parent.mkdir(parents=True, exist_ok=True)
        sr.counter("broken").write_text("{oops", encoding="utf-8")
        self.assertEqual(sr.stop("broken")["decision"], "continue")
        blocked = StopRoot()
        blocked.add_task("T-1", SHA_A)
        (blocked.root / ".asterbraid-tmp").mkdir()
        (blocked.root / ".asterbraid-tmp" / "_agy").write_text("파일이라 폴더를 만들 수 없다", encoding="utf-8")
        self.assertEqual(blocked.stop("w"), {})

    def test_agy_stop_account_error_stops(self):
        """HK-9: 계정 오류·사용자 중단·오류 종료는 {}. 계정 패턴이면 표식에 pattern만(오류 본문 없음)."""
        cases = [({"error": "403 PERMISSION_DENIED: SERVICE_DISABLED service disabled for project 12"}, "http-403"),
                 ({"error": "RESOURCE_EXHAUSTED"}, "quota"),
                 ({"error": {"code": 429, "message": "Too Many"}}, "quota"),
                 ({"error": "UNAUTHENTICATED please login"}, "auth"),
                 ({"error": "account suspended"}, "suspended"),
                 ({"terminationReason": "USER_CANCELED"}, None),
                 ({"termination_reason": "ERROR"}, None),
                 ({"error": "something else broke"}, None)]
        for flag in ({}, {"continuationActive": True}, {"continuation_active": True}):
            for event, pattern in cases:
                with self.subTest(event=event, flag=flag):
                    sr = StopRoot()
                    sr.add_task("T-1", SHA_A)
                    ev = dict(event)
                    ev.update(flag)
                    self.assertEqual(sr.stop("c", **ev), {})
                    self.assertFalse(sr.counter("c").exists())
                    marker = sr.root / ".asterbraid-tmp" / "_agy" / "account-stop.json"
                    if pattern is None:
                        self.assertFalse(marker.exists())
                        continue
                    data = json.loads(marker.read_text(encoding="utf-8"))
                    self.assertEqual(data["pattern"], pattern)
                    self.assertEqual(set(data), {"at", "pattern", "termination_reason"})
                    raw = marker.read_bytes()
                    for word in (b"PERMISSION_DENIED", b"RESOURCE", b"Too Many", b"please", b"project 12"):
                        self.assertNotIn(word, raw)
        # 펜스가 없어도 계정 오류 표식은 남긴다
        sr = StopRoot()
        self.assertEqual(sr.stop("c", env={}, error="HTTP 403"), {})
        self.assertTrue((sr.root / ".asterbraid-tmp" / "_agy" / "account-stop.json").exists())
        # continuationActive 자체는 판정에 쓰지 않는다
        sr = StopRoot()
        sr.add_task("T-1", SHA_A)
        self.assertEqual(sr.stop("c", continuationActive=True)["decision"], "continue")

    def test_agy_stop_ignores_non_launcher_session(self):
        """HK-10: ASTERBRAID_OWNER가 native-agy가 아니면 pending이 있어도 {}."""
        sr = StopRoot()
        sr.add_task("T-1", SHA_A)
        for env in ({}, {"ASTERBRAID_OWNER": "legacy-claude:0"}, {"ASTERBRAID_OWNER": ""}):
            self.assertEqual(sr.stop("c", env=env), {})
        self.assertFalse(sr.counter("c").exists())
        rc, out, _ = run_hook("stop", json.dumps({"conversationId": "c"}).encode(),
                              clean_env(ASTERBRAID_AGY_ROOT=str(sr.root)))
        self.assertEqual((rc, one_json(self, out)), (0, {}))

    def test_agy_stop_core_failure(self):
        """HK-11: Core exit 2·timeout·깨진 JSON → 상한 안 continue("확인하지 못했다"), 4번째부터 {}."""
        sr = StopRoot()
        sr.add_task("T-1", SHA_A)
        sr.mode("exit2")
        got = [sr.stop("c") for _ in range(4)]
        for out in got[:3]:
            self.assertEqual(out["decision"], "continue")
            self.assertIn("확인하지 못했다(Core 응답 오류)", out["reason"])
        self.assertEqual(got[3], {})
        sr.mode("badjson")
        self.assertIn("확인하지 못했다", sr.stop("c2")["reason"])
        sr.set_tasks([])
        (sr.hooks / "status.json").write_text(json.dumps({"tasks": {"T-1": {}}}), encoding="utf-8")
        sr.mode("ok")
        self.assertIn("확인하지 못했다", sr.stop("c3")["reason"])
        # 실제 timeout(stub이 9초 잔다, 훅 한도 8초)
        sr.mode("sleep")
        t0 = time.monotonic()
        out = sr.stop("c4")
        self.assertLess(time.monotonic() - t0, 15)
        self.assertEqual(out["decision"], "continue")
        self.assertIn("확인하지 못했다", out["reason"])
        # 펜스 밖이면 Core 실패여도 {}
        sr.mode("exit2")
        self.assertEqual(sr.stop("c5", env={}), {})


# ---------- HK-12·HK-13: ab.py ----------

STUB_SCRIPT = r'''
import json, os, sys
from pathlib import Path
name = Path(__file__).stem
marker = Path(os.environ["AB_STUB_MARKER"])
with marker.open("a", encoding="utf-8") as fh:
    fh.write(name + " " + " ".join(sys.argv[1:]) + "\n")
sys.stdout.buffer.write((json.dumps({"script": name, "cwd": os.getcwd(), "args": sys.argv[1:]},
                                    ensure_ascii=False) + "\n").encode("utf-8"))
sys.exit(int(os.environ.get("AB_STUB_RC", "0")))
'''


class AbRepo:
    """stub Core가 든 임시 Git 저장소 + 설치본 자리(.agents/asterbraid/)의 ab.py·stub worktree.py."""

    def __init__(self):
        self.root = tmpdir("ab-agy-repo-")
        git(self.root, "init", "-q")
        hooks = self.root / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        for name in ("sched", "integrate", "verify", "finalize"):
            (hooks / f"{name}.py").write_text(STUB_SCRIPT, encoding="utf-8")
        inst = self.root / ".agents" / "asterbraid"
        inst.mkdir(parents=True)
        shutil.copyfile(str(AB_PY), str(inst / "ab.py"))
        (inst / "worktree.py").write_text(STUB_SCRIPT, encoding="utf-8")
        self.ab_py = inst / "ab.py"
        self.marker = self.root / "called.txt"

    def ab(self, args, owner=False, cwd=None, rc=0):
        env = clean_env(AB_STUB_MARKER=str(self.marker), AB_STUB_RC=str(rc))
        if owner:
            env["ASTERBRAID_OWNER"] = OWNER
        proc = subprocess.run([sys.executable, str(self.ab_py), *args], cwd=str(cwd or self.root), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

    def calls(self) -> str:
        return self.marker.read_text(encoding="utf-8") if self.marker.exists() else ""

    def reset(self) -> None:
        if self.marker.exists():
            self.marker.unlink()


def same_path(a, b) -> bool:
    return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))


class AbTests(unittest.TestCase):
    def test_agy_ab_gate(self):
        """HK-12: AB-S 거부(표식 없음·사용자 명령 안내), 펜스 없는 상태 변경 거부, R 명령 통과, --cwd, 종료 코드 전달."""
        repo = AbRepo()
        self.assertEqual(repo.ab_py.read_bytes(), AB_PY.read_bytes())
        user_proof = [
            ["owner", "acquire", "native-agy"], ["owner", "release"], ["owner", "token"], ["caller-check", "on"],
            ["user-session", "open"], ["decide", "answer", "HOLD-0123456789ab", "--choice", "merge"],
            ["decide", "comment", "HOLD-0123456789ab", "--note", "x"], ["decide", "cancel", "HOLD-0123456789ab-2"],
            ["decide", "add", "--id", "D-9", "--replaces", "HOLD-x"], ["decide", "add", "--replaces=HOLD-x"],
            # 더 막는 해석(보고함): 옵션 뒤 위치 인자, --id, 약어
            ["decide", "answer", "--choice", "merge", "HOLD-0123456789ab"], ["decide", "answer", "--id=HOLD-1"],
            ["decide", "adopt", "--id", "HOLD-1"], ["decide", "add", "--repl", "HOLD-x"],
            ["owner", "--reason", "x", "acquire", "native-agy"],
        ]
        no_fence = [["sched", "start", "X", "--pool", "implement", "--agent", "a"], ["integrate", "X"],
                    ["sched", "submit", "X"], ["sched", "decide", "answer", "D-3", "--choice", "A"], ["sched"],
                    ["sched", "owner"], ["sched", "handoff", "write", "X", "--file", "f"]]
        read_only = [["sched", "status", "--json"], ["sched", "next", "--pool", "implement"], ["sched", "metrics"],
                     ["sched", "snapshot"], ["sched", "dashboard"], ["sched", "notes-dir", "X"], ["sched", "sync", "X"],
                     ["sched", "-h"], ["sched", "--help"], ["sched", "owner", "status"], ["sched", "handoff", "show", "X"],
                     ["sched", "user-session", "list"], ["verify", "--target", "x"], ["worktree", "ensure", "X"]]
        fence = {"ASTERBRAID_OWNER": OWNER}
        # 판정 함수(순수)로 모든 형태를 본다
        for args in user_proof:
            for env in (fence, {}):
                with self.subTest(pure_user_proof=args, env=env):
                    why = ab.refusal("sched", args, env)
                    self.assertTrue(why.startswith("사용자 확인이 필요한 명령"), why)
                    self.assertIn("uv run --no-project --offline python .claude/hooks/sched.py " + " ".join(args), why)
        for args in no_fence:
            with self.subTest(pure_no_fence=args):
                self.assertIn("ab-agy로 시작한 세션이 아니다", ab.refusal(args[0], args[1:], {}))
                self.assertIn("ab-agy로 시작한 세션이 아니다",
                              ab.refusal(args[0], args[1:], {"ASTERBRAID_OWNER": "legacy-claude:3"}))
                self.assertEqual(ab.refusal(args[0], args[1:], fence), "")
        for args in read_only:
            with self.subTest(pure_read_only=args):
                self.assertEqual(ab.refusal(args[0], args[1:], {}), "")
        # 프로세스: Core(stub)를 부르지 않고 exit 2 + 한 줄 stderr
        for args, owner in [(a, True) for a in user_proof[:6]] + [(user_proof[5], False), (user_proof[-1], True)]:
            with self.subTest(user_proof=args, owner=owner):
                rc, _, err = repo.ab(["sched", *args], owner=owner)
                self.assertEqual(rc, 2)
                self.assertIn("[ab] 거부: 사용자 확인이 필요한 명령", err)
                self.assertIn("uv run --no-project --offline python .claude/hooks/sched.py " + " ".join(args), err)
                self.assertEqual(repo.calls(), "")
        for args in no_fence[:2]:
            with self.subTest(no_fence=args):
                rc, _, err = repo.ab(args)
                self.assertEqual(rc, 2)
                self.assertIn("ab-agy로 시작한 세션이 아니다", err)
                self.assertEqual(repo.calls(), "")
        for args in (read_only[0], read_only[9], read_only[12], read_only[13]):
            with self.subTest(read_only=args):
                repo.reset()
                rc, out, err = repo.ab(args)
                self.assertEqual((rc, err), (0, ""))
                obj = json.loads(out)
                self.assertEqual(obj["args"], args[1:])
                self.assertEqual(obj["script"], args[0])
        for args in no_fence[:2]:
            with self.subTest(fenced=args):
                rc, out, _ = repo.ab(args, owner=True)
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out)["args"], args[1:])
        # --cwd: 공백·한글 경로, 두 형식, 인수를 그대로 넘긴다
        sub = repo.root / "작업 폴더" / "하위 a"
        sub.mkdir(parents=True)
        for pre in (["--cwd", str(sub)], ["--cwd=" + str(sub)]):
            rc, out, err = repo.ab(pre + ["sched", "status", "--cwd", "x y", "한글"])
            self.assertEqual((rc, err), (0, ""))
            obj = json.loads(out)
            self.assertTrue(same_path(obj["cwd"], sub), obj["cwd"])
            self.assertEqual(obj["args"], ["status", "--cwd", "x y", "한글"])
        rc, out, _ = repo.ab(["sched", "status"], cwd=sub)
        self.assertTrue(same_path(json.loads(out)["cwd"], sub))
        # 종료 코드 전달
        self.assertEqual(repo.ab(["sched", "status"], rc=3)[0], 3)
        # 거부: 없는 --cwd, 모르는 명령, finalize, 빈 명령, 저장소 밖
        for args in (["--cwd", str(repo.root / "없음"), "sched", "status"], ["finalize"], [], ["foo"],
                     ["--cwd"], ["--cwd=", "sched", "status"], ["--cwd", str(tmpdir()), "sched", "status"]):
            with self.subTest(refuse=args):
                repo.reset()
                rc, _, err = repo.ab(args, owner=True)
                self.assertEqual(rc, 2)
                self.assertTrue(err.startswith("[ab] 거부: "), err)
                self.assertEqual(len(err.strip().splitlines()), 1)
                self.assertEqual(repo.calls(), "")

    def test_agy_ab_real_core_readonly(self):
        """HK-13: 임시 저장소의 실제 Core(legacy)로 ab sched status, 작업 worktree에서 ab --cwd <wt> sched notes-dir."""
        base = tmpdir("ab-agy-core-")
        self.assertFalse(str(base).lower().startswith(str(REPO).lower()))
        repo = base / "저장소 main"
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "checkout", "-q", "-b", "integration")
        shutil.copytree(str(CORE_TEMPLATE), str(repo / ".claude" / "hooks"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        (repo / "README.md").write_text("x\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "init")
        env = clean_env()

        def core(*args, cwd=repo):
            proc = subprocess.run([sys.executable, str(repo / ".claude" / "hooks" / "sched.py"), *args], cwd=str(cwd),
                                  env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            return proc

        core("init")
        core("add", "--id", "X1", "--title", "t", "--criteria", "c", "--paths", "src")
        wt = base / "작업 wt"
        git(repo, "worktree", "add", "-q", "-b", "wt-x1", str(wt))

        def ab_run(*args, cwd=repo):
            proc = subprocess.run([sys.executable, str(AB_PY), *args], cwd=str(cwd), env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")

        rc, out, err = ab_run("sched", "status", "--json")
        self.assertEqual(rc, 0, err)
        st = json.loads(out)
        self.assertEqual(st["integration_branch"], "integration")
        self.assertEqual([t["id"] for t in st["tasks"]], ["X1"])
        rc, out, err = ab_run("--cwd", str(wt), "sched", "notes-dir", "X1")
        self.assertEqual(rc, 0, err)
        notes = Path(json.loads(out)["notes_dir"])
        self.assertTrue(notes.is_dir())
        self.assertTrue(same_path(notes.parent.parent, wt), notes)
        # worktree 안에서 불러도 메인의 Core를 찾는다(펜스 없음 → 상태 변경은 거부, Core는 불리지 않는다)
        before = json.loads(ab_run("sched", "status", "--json")[1])["tasks"][0]["state"]
        rc, _, err = ab_run("sched", "start", "X1", "--pool", "implement", "--agent", "a", cwd=wt)
        self.assertEqual(rc, 2)
        self.assertIn("ab-agy로 시작한 세션이 아니다", err)
        self.assertEqual(json.loads(ab_run("sched", "status", "--json")[1])["tasks"][0]["state"], before)
        self.assertTrue((repo / ".git" / "claude-auto").is_dir())


if __name__ == "__main__":
    unittest.main()
