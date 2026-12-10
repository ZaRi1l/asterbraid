"""Core 인수 테스트 공통 도구 (M1-CORE-DESIGN §13.1). 미러 안에서 `import core_helpers`로 쓴다.

모든 실행은 원본 `test_asterbraid.ModsCase`가 만든 임시 저장소(개발 저장소 밖)에서 한다. 자식 프로세스 환경에서는
`CLEAN`의 호출자 확인 변수와 인코딩 변수를 지우고, stdin은 DEVNULL(TTY 아님)이다.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import secrets
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import test_asterbraid

CLEAN = ("ASTERBRAID_OWNER", "ASTERBRAID_MANAGER_TOKEN", "ASTERBRAID_USER_SESSION", "ASTERBRAID_VERIFIER_TOKEN")
HOOK_MODULES = ("verify", "sched_store", "sched_rules", "sched_view", "sched", "integrate", "finalize", "model_config")

# §5.10 오류 문구의 핵심 구(assertIn용). 같은 묶음 안에서 서로 구별되게 고른다.
E = {
    "OWN-1": "소유자 선언(ASTERBRAID_OWNER=",
    "OWN-2": "호출자는",
    "OWN-4": "소유자다",
    "OWN-5": "실행 중인 작업이 있다",
    "OWN-6": "통합이 진행 중이다",
    "OWN-7": "이미 legacy-claude",
    "OWN-8": "종류",
    "OWN-9": "--id",
    "MGR-1": "manager 토큰이 필요하다",
    "MGR-2": "manager 토큰이 맞지 않다",
    "MGR-3": "호출자 확인이 꺼져 있다",
    "USR-1": "사용자 확인이 필요하다",
    "USR-2": "맞지 않다. 기록하지 않았다",
    "USR-3": "입력이 없다",
    "USR-4": "사용자 세션",
    "USR-5": "대화형 터미널에서만",
    "USR-6": "4개",
    "USR-7": "--minutes",
    "USR-8": "user_only",
    "HO-1": "인계 노트",
    "HO-2": "64KiB",
    "HO-3": "UTF-8",
    "HO-4": "필요한 절",
    "HO-5": "비밀로 보이는 값",
    "HO-6": "인계 노트 파일이 없다",
    "HO-7": "기록과 다르다",
    "HO-8": "보관 범위",
}


def child_env(env: dict | None = None) -> dict:
    full = {k: v for k, v in os.environ.items() if k not in CLEAN and k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    full.update(env or {})
    return full


def run(case, script: str, *args, env=None, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(case.repo.path / ".claude/hooks" / script), *map(str, args)],
                          capture_output=True, cwd=str(cwd or case.repo.path), env=child_env(env),
                          stdin=subprocess.DEVNULL)


def ok(case, *args, env=None, cwd=None):
    p = run(case, "sched.py", *args, env=env, cwd=cwd)
    out, err = p.stdout.decode("utf-8"), p.stderr.decode("utf-8")
    case.assertEqual(p.returncode, 0, f"sched {args}: {err}")
    return json.loads(out) if out.strip().startswith("{") else out


def refused(case, *args, env=None, cwd=None) -> str:
    p = run(case, "sched.py", *args, env=env, cwd=cwd)
    case.assertEqual(p.returncode, 2, f"sched {args}는 거부되어야 한다: {p.stdout.decode('utf-8')}")
    return p.stderr.decode("utf-8")


def state_path(case) -> Path:
    return case.repo.path / ".git/claude-auto/state.json"


def read_state(case) -> dict:
    return json.loads(state_path(case).read_text(encoding="utf-8"))


def state_bytes(case) -> bytes:
    return state_path(case).read_bytes()


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def grant_session(case, minutes: int = 60) -> str:
    """상태 파일을 직접 고쳐 활성 사용자 세션을 넣는다(§9.2 #4의 한계를 쓰는 테스트 전용 경로). engine은 건드리지 않는다."""
    path = state_path(case)
    st = json.loads(path.read_text(encoding="utf-8"))
    secret = secrets.token_urlsafe(32)
    at = datetime.now().astimezone()
    st.setdefault("user_sessions", []).append({
        "id": secrets.token_hex(4), "sha256": sha256(secret), "created": at.isoformat(timespec="seconds"),
        "expires": (at + timedelta(minutes=minutes)).isoformat(timespec="seconds"), "closed": None, "proof": "tty"})
    path.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    return secret


def session_id(case, secret: str) -> str:
    return next(s["id"] for s in read_state(case).get("user_sessions", []) if s["sha256"] == sha256(secret))


def session_env(secret: str) -> dict:
    return {"ASTERBRAID_USER_SESSION": secret}


def owner_env(fence: str) -> dict:
    return {"ASTERBRAID_OWNER": fence}


def manager_env(fence: str, token: str) -> dict:
    env = {"ASTERBRAID_MANAGER_TOKEN": token}
    if fence:
        env["ASTERBRAID_OWNER"] = fence
    return env


def verifier_env(env: dict | None, start_out: dict) -> dict:
    """M1-EVID: enforced 배정(`start --pool verify`)이 돌려준 verifier 토큰을 증거 호출 환경에 더한다(legacy는 그대로)."""
    full = dict(env or {})
    if "verifier_token" in start_out:
        full["ASTERBRAID_VERIFIER_TOKEN"] = start_out["verifier_token"]
    return full


def acquire(case, kind: str, secret: str, *extra) -> tuple:
    out = ok(case, "owner", "acquire", kind, *extra, env=session_env(secret))
    return out["fence"], out["manager_token"]


def caller_check_on(case, secret: str) -> str:
    return ok(case, "caller-check", "on", env=session_env(secret))["manager_token"]


def load_hooks_module(case, name: str):
    """저장소의 hook 모듈(sched·integrate)을 in-process로 불러온다. 다른 테스트 저장소의 모듈이 섞이지 않게
    hook 모듈 이름을 sys.modules에서 잠시 빼고, 테스트가 끝나면 되돌린다."""
    saved = {m: sys.modules.pop(m) for m in HOOK_MODULES if m in sys.modules}
    saved_path = list(sys.path)

    def restore():
        for m in HOOK_MODULES:
            sys.modules.pop(m, None)
        sys.modules.update(saved)
        sys.path[:] = saved_path

    case.addCleanup(restore)
    hooks = case.repo.path / ".claude/hooks"
    sys.path.insert(0, str(hooks))
    spec = importlib.util.spec_from_file_location(name, hooks / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeTTY(io.StringIO):
    """isatty()가 True인 입출력. stdin이면 readline이 정해 둔 줄을 돌려준다."""

    def __init__(self, lines=(), tty=True):
        super().__init__()
        self.lines, self.tty = list(lines), tty

    def isatty(self):
        return self.tty

    def readline(self, *a):
        return self.lines.pop(0) if self.lines else ""


@contextlib.contextmanager
def in_repo(case, env=None):
    """in-process 실행 환경: cwd = 저장소, 호출자 확인 변수는 env만."""
    before = os.getcwd()
    clean = {k: v for k, v in os.environ.items() if k not in CLEAN}
    clean.update(env or {})
    with mock.patch.dict(os.environ, clean, clear=True):
        os.chdir(str(case.repo.path))
        try:
            yield
        finally:
            os.chdir(before)


def run_main(case, mod, *args, env=None, stdin=None, stderr_tty=False):
    """sched.main()을 in-process로 부른다. (종료 코드, stdout, stderr)."""
    out = io.StringIO()
    err = FakeTTY(tty=stderr_tty)
    with in_repo(case, env), mock.patch.object(sys, "argv", ["sched.py", *map(str, args)]), \
            mock.patch.object(sys, "stdin", stdin or FakeTTY(tty=False)), \
            mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
        code = mod.main()
    return code, out.getvalue(), err.getvalue()


NOTE = "## 핵심 결정\n결정 하나\n## 진행\n절반\n## 다음 할 일\n시험\n## 막힌 점\n없음\n"


class CoreCase(test_asterbraid.ModsCase):
    """원본 ModsCase 위에서, 모든 자식 실행의 호출자 확인 변수를 지우고 stdin을 TTY가 아니게 한다."""

    def script(self, name, *args, cwd=None, env=None):
        return run(self, name, *args, env=env, cwd=cwd)

    # env를 받는 흐름 도구 (owner가 있을 때 펜스를 넘긴다)
    def c_ok(self, *args, env=None, cwd=None):
        return ok(self, *args, env=env, cwd=cwd)

    def c_refused(self, *args, env=None, cwd=None) -> str:
        return refused(self, *args, env=env, cwd=cwd)

    def c_add(self, tid, env=None, paths=None, **kw):
        args = ["add", "--id", tid, "--title", f"작업 {tid}", "--criteria", "테스트 통과", "--paths", paths or f"src/{tid}/"]
        for key, value in kw.items():
            args += [f"--{key.replace('_', '-')}"] + ([] if value is True else [str(value)])
        return self.c_ok(*args, env=env)

    def c_submitted(self, tid, env=None, files=None, **kw):
        """작업을 추가·구현·제출한다(VERIFYING). worktree 경로를 돌려준다."""
        self.c_add(tid, env=env, **kw)
        self.c_ok("start", tid, "--pool", "implement", "--agent", "impl", env=env)
        wt = self.worktree(tid, files or {f"src/{tid}/a.py": f"A = '{tid}'\n"})
        self.last_submit = self.c_ok("submit", tid, cwd=wt, env=env)
        return wt

    def c_ready(self, tid, env=None, files=None, verifiers=None, **kw):
        """READY_TO_MERGE까지(필요한 verifier 수만큼 배정·PASS)."""
        wt = self.c_submitted(tid, env=env, files=files, **kw)
        sha = self.repo.git("rev-parse", "HEAD", cwd=wt)
        n = verifiers or (2 if kw.get("risk") == "high" else 1)
        for i in range(1, n + 1):
            out = self.c_ok("start", tid, "--pool", "verify", "--agent", f"v{i}", env=env)
            self.c_ok("evidence", tid, "--verifier", f"v{i}", "--verdict", "PASS", "--sha", sha,
                      env=verifier_env(env, out))
        self.assertEqual(self.state(tid)["state"], "READY_TO_MERGE")
        return wt

    def c_preview_awaiting(self, tid, env=None):
        """미리보기 작업을 AWAITING_APPROVAL로."""
        self.c_add(tid, env=env, paths=f"ui/{tid}/", preview=True)
        self.c_ok("start", tid, "--pool", "preview", "--agent", "designer", env=env)
        page = self.tmp / f"{tid}.html"
        page.write_text(f"<h1>{tid}</h1>", encoding="utf-8")
        self.c_ok("preview", tid, "--file", str(page), env=env)

    def c_decision(self, did, env=None, tasks="", kind="other", recommend="", ask_user=False, hold=""):
        args = ["decide", "add", did, "--title", f"결정 {did}", "--question", "어느 쪽?", "--kind", kind,
                "--option", "A: 가", "--option", "B: 나", "--pros", "A: 빠름", "--pros", "B: 단순"]
        if tasks:
            args += ["--tasks", tasks]
        if recommend:
            args += ["--recommend", recommend, "--why", "근거"]
        if ask_user:
            args.append("--ask-user")
        if hold:
            args += ["--hold", hold]
        return self.c_ok(*args, env=env)

    def owner_status(self, env=None) -> dict:
        return self.c_ok("owner", "status", env=env)

    def decision(self, did) -> dict:
        return read_state(self)["decisions"][did]

    def assertUnchanged(self, before: bytes, msg=""):
        self.assertEqual(state_bytes(self), before, msg or "거부는 상태를 바꾸지 않는다")
