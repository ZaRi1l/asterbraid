"""M1-PUB 인수 테스트: publish hardening(검증 변수 거부·자식 환경·publish 재검사·finalize 사용자 확인) (M1-CORE-DESIGN §5.7, §14).

모든 실행은 원본 ModsCase가 만든 임시 저장소(개발 저장소 밖)에서 한다. "enforced"는 사용자 세션으로 `caller-check on`을 켜서 만든다.
작업은 legacy에서 READY_TO_MERGE까지 만든 뒤 enforced로 바꾼다(통합 경로만 시험하고, 증거 쪽 hardening(M1-EVID)과 섞지 않는다).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import types
from pathlib import Path
from unittest import mock

import core_helpers as H
from helpers import GOOD

PUB_1 = "publish 재검사: 통합 중 작업 상태가"
PUB_2 = "통합 중 작업 기록(증거·배정·기준·결정·소유자)이 바뀌었다"
PUB_3 = "publish 재검사: 사용자 결정 대기"
PUB_4 = "검증 방식을 바꾸는 변수"
OVERRIDES = ("VERIFY_CONFIG", "VERIFY_PYTHON", "VERIFY_GIT", "VERIFY_TARGET_DIR", "VERIFY_BASE_REF")

ALWAYS_FAIL = "import unittest\n\nclass Forged(unittest.TestCase):\n    def test(self):\n        self.fail('시험이 실패하는 코드')\n"

# 병합 tree 시험(임시 통합 worktree)에서만 환경을 확인한다. 작업 worktree의 보고서 생성 때는 그냥 통과한다.
ENV_CHECK = (
    "import os, unittest\n\n"
    "class Env(unittest.TestCase):\n"
    "    def test_env(self):\n"
    "        if '_integrate-' not in os.getcwd():\n"
    "            return\n"
    "        for name in ('FAKE_API_TOKEN', 'MY_SECRET', 'ASTERBRAID_USER_SESSION', 'CLAUDE_PROJECT_DIR', 'GIT_DIR'):\n"
    "            self.assertNotIn(name, os.environ)\n"
    "        self.assertEqual(os.environ.get('VERIFY_TIMEOUT'), '200')\n"
    "        self.assertTrue(os.environ.get('PATH'))\n"
)

# 병합 tree 시험이 메인 체크아웃의 state.json에서 이 작업의 증거를 고친다(같은 OS 사용자의 시험 코드).
TAMPER = (
    "import json, os, subprocess, unittest\n"
    "from pathlib import Path\n\n"
    "class Tamper(unittest.TestCase):\n"
    "    def test_tamper(self):\n"
    "        if '_integrate-' not in os.getcwd():\n"
    "            return\n"
    "        common = subprocess.run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],\n"
    "                                capture_output=True, text=True, encoding='utf-8').stdout.strip()\n"
    "        path = Path(common) / 'claude-auto' / 'state.json'\n"
    "        st = json.loads(path.read_text(encoding='utf-8'))\n"
    "        t = st['tasks']['{tid}']\n"
    "        e = dict(t['evidence'][-1], verdict='FAIL', verifier='tamper')\n"
    "        t['evidence'].append(e)\n"
    "        path.write_text(json.dumps(st, ensure_ascii=False), encoding='utf-8')\n"
)


class PubCase(H.CoreCase):
    def enforce(self) -> str:
        """사용자 세션으로 caller-check on(owner 없는 enforced). 세션 비밀을 돌려준다."""
        secret = H.grant_session(self)
        H.caller_check_on(self, secret)
        self.assertTrue(self.owner_status()["enforced"])
        return secret

    def tstate(self, tid) -> str:
        return H.read_state(self)["tasks"][tid]["state"]

    def lock_path(self) -> Path:
        return H.state_path(self).parent / "integrate.lock"

    def log_path(self, tid) -> Path:
        return H.state_path(self).parent / f"integrate-{tid}.log"

    def merges(self) -> str:
        return self.repo.git("rev-list", "--count", "--merges", "integration")

    def is_ancestor(self, sha, ref="integration") -> bool:
        return subprocess.run(["git", "-C", str(self.repo.path), "merge-base", "--is-ancestor", sha, ref],
                              capture_output=True).returncode == 0

    def direct_commit(self, rel, text):
        """manager 문서 커밋처럼 통합 브랜치(메인 체크아웃)에 바로 커밋한다."""
        self.repo.write(rel, text)
        self.repo.git("add", "--", rel)  # -A는 시험 중인 임시 통합 worktree까지 담는다
        self.repo.git("commit", "-qm", f"direct {rel}")
        return self.head()

    def set_state(self, tid, state):
        path = H.state_path(self)
        st = json.loads(path.read_text(encoding="utf-8"))
        st["tasks"][tid]["state"] = state
        path.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")

    def tamper_evidence(self, tid):
        path = H.state_path(self)
        st = json.loads(path.read_text(encoding="utf-8"))
        t = st["tasks"][tid]
        t["evidence"].append(dict(t["evidence"][-1], verdict="FAIL", verifier="tamper"))
        path.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")

    def inprocess(self, tid, during=None, env=None, use_main=False):
        """integrate를 in-process로 부르고, 병합 tree 시험 subprocess 실행 직전에 during(n)을 부른다(n = 몇 번째 시험).
        결과: attempt면 (status, message, extra), main이면 (종료 코드, stdout). 그리고 시험마다 넘긴 env 목록."""
        integ = H.load_hooks_module(self, "integrate")
        real = subprocess.run
        calls = []

        def wrapped(*args, **kw):
            calls.append(kw.get("env"))
            if during:
                during(len(calls))
            return real(*args, **kw)

        out = io.StringIO()
        with H.in_repo(self, env), mock.patch.object(integ, "subprocess", types.SimpleNamespace(run=wrapped)):
            if use_main:
                with mock.patch.object(sys, "argv", ["integrate.py", tid]), mock.patch.object(sys, "stdout", out):
                    result = (integ.main(), out.getvalue())
            else:
                result = integ.attempt(integ.S.main_root(), integ.S.config(), tid)
        return result, calls


class TestPublishGate(PubCase):
    def test_core_ab015_temp_merge_failure_keeps_integration(self):
        """병합 tree 시험 실패·충돌: 통합 브랜치 불변, RETRY, 실패 로그 보존. legacy와 enforced 둘 다."""
        for n in ("1", "2"):
            self.c_ready(f"A{n}", files={f"src/flag{n}.py": "ON = True\n"}, paths=f"src/flag{n}.py")
            self.c_ready(f"B{n}", files={f"tests/test_b{n}.py": (
                "import os, unittest\n\nclass B(unittest.TestCase):\n"
                f"    def test(self):\n        self.assertFalse(os.path.exists('src/flag{n}.py'))\n")},
                paths=f"tests/test_b{n}.py")
            self.c_ready(f"Y{n}", files={f"src/y{n}.py": "Y = 'task'\n"}, paths=f"src/y{n}.py")
        for n, mode in (("1", "legacy"), ("2", "enforced")):
            with self.subTest(mode=mode):
                if mode == "enforced":
                    self.enforce()
                self.assertEqual(self.integrate(f"A{n}")[:2], (0, "MERGED"))
                before = self.head()
                code, status, out = self.integrate(f"B{n}")
                self.assertEqual((code, status), (2, "FAIL"), out)
                self.assertEqual((self.head(), self.tstate(f"B{n}")), (before, "RETRY"))
                self.assertTrue(self.log_path(f"B{n}").is_file())
                before = self.direct_commit(f"src/y{n}.py", "Y = 'integration'\n")  # 같은 파일을 따로 추가: add/add 충돌
                code, status, out = self.integrate(f"Y{n}")
                self.assertEqual((code, status), (2, "CONFLICT"), out)
                self.assertEqual((self.head(), self.tstate(f"Y{n}")), (before, "RETRY"))
                self.assertEqual(self.repo.git("status", "--porcelain", "--untracked-files=no"), "")
                self.assertEqual(list((self.repo.path / ".claude/worktrees").glob("_integrate-*")), [])

    def test_core_ab016_publish_gate_rechecks(self):
        for tid in ("A", "B", "C"):
            self.c_ready(tid)
        self.enforce()
        before = self.head()

        (status, message, _), _ = self.inprocess("A", during=lambda n: self.c_decision("H1", tasks="A", hold="merge"))
        self.assertEqual(status, "REJECTED", message)
        self.assertIn(PUB_3, message)
        self.assertIn("H1", message)
        self.assertEqual((self.head(), self.tstate("A")), (before, "READY_TO_MERGE"))

        (status, message, _), _ = self.inprocess("B", during=lambda n: self.tamper_evidence("B"))
        self.assertEqual(status, "REJECTED", message)
        self.assertIn(PUB_2, message)
        self.assertEqual((self.head(), self.tstate("B")), (before, "READY_TO_MERGE"))

        wt_c = self.tmp / "wt-C"
        (status, message, _), _ = self.inprocess("C", during=lambda n: self.commit(wt_c, {"src/C/a.py": "C = 2\n"}, "later"))
        self.assertEqual(status, "REJECTED", message)
        self.assertEqual((self.head(), self.tstate("C")), (before, "RETRY"))

        # 상태가 바뀐 경우(E-PUB-1): 시험 중 상태 파일에서 MERGING이 READY_TO_MERGE로 바뀌었다
        self.c_ready("D")
        (status, message, _), _ = self.inprocess("D", during=lambda n: self.set_state("D", "READY_TO_MERGE"))
        self.assertEqual(status, "REJECTED", message)
        self.assertIn(PUB_1, message)
        self.assertEqual((self.head(), self.tstate("D")), (before, "READY_TO_MERGE"))

        # 같은 흐름에서 아무것도 바뀌지 않으면 통합된다
        (status, message, _), calls = self.inprocess("D")
        self.assertEqual(status, "MERGED", message)
        self.assertIsNotNone(calls[0], "enforced에서는 병합 tree 시험에 정리한 환경을 넘긴다")

    def test_core_ab016_legacy_publish_unchanged(self):
        """의도한 차이: legacy는 시험 중 연 merge hold를 publish에서 다시 보지 않는다(원본 의미)."""
        self.c_ready("A")
        (status, message, _), calls = self.inprocess("A", during=lambda n: self.c_decision("H1", tasks="A", hold="merge"))
        self.assertEqual(status, "MERGED", message)
        self.assertEqual(self.tstate("A"), "COMPLETED")
        self.assertEqual(self.decision("H1")["state"], "OPEN")
        self.assertEqual(calls, [None], "legacy는 원본처럼 부모 환경을 그대로 상속한다(env 인자 없음)")

    def test_core_ab016_state_lock_not_held_during_tests(self):
        self.c_ready("A")
        self.enforce()
        seen = []

        def during(n):
            p = H.run(self, "sched.py", "status")
            q = H.run(self, "sched.py", "add", "--id", "Z", "--title", "다른 작업", "--criteria", "c", "--paths", "z/")
            seen.append((p.returncode, q.returncode))

        (status, message, _), _ = self.inprocess("A", during=during)
        self.assertEqual(seen, [(0, 0)])
        self.assertEqual(status, "MERGED", message)
        self.assertIn("Z", H.read_state(self)["tasks"])  # 시험 중 다른 프로세스의 쓰기가 기록됐다

    def test_core_ab017_crash_recovery_enforced(self):
        self.c_ready("A")
        self.c_ready("B")
        self.enforce()
        before = self.head()
        code, _, _ = self.integrate("A", env={"CLAUDE_AUTO_FAULT": "after_temp_merge"})
        self.assertEqual(code, 9)
        self.assertEqual((self.head(), self.tstate("A")), (before, "MERGING"))
        os.utime(str(self.lock_path()), (1, 1))
        actions = self.c_ok("recover", "--reset-running")["actions"]
        self.assertTrue(any("READY_TO_MERGE" in a for a in actions), actions)
        self.assertEqual(list((self.repo.path / ".claude/worktrees").glob("_integrate-*")), [])
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))
        self.assertEqual(self.merges(), "1")

        code, _, _ = self.integrate("B", env={"CLAUDE_AUTO_FAULT": "after_publish"})
        self.assertEqual(code, 9)
        self.assertEqual(self.tstate("B"), "MERGING")  # 반영은 됐는데 상태 기록 전에 죽었다
        self.assertFalse((H.state_path(self).parent / "state.lock").exists(), "after_publish는 state lock 밖이다")
        os.utime(str(self.lock_path()), (1, 1))
        self.c_ok("recover")
        self.assertEqual(self.tstate("B"), "COMPLETED")
        self.assertEqual(self.merges(), "2")
        self.assertEqual(self.integrate("B")[:2], (0, "MERGED"))
        self.assertEqual(self.merges(), "2")  # 두 번 병합하지 않는다

    def test_core_ab018_unexpected_integration_move(self):
        for tid in ("A", "B", "C"):
            self.c_ready(tid)
        shas = {tid: H.read_state(self)["tasks"][tid]["head"] for tid in ("A", "B", "C")}

        def always(tag):
            return lambda n: self.direct_commit(f"docs/{tag}{n}.md", f"{tag} {n}\n")

        # legacy: 시험할 때마다 통합 브랜치가 움직이면 STALE 반복 뒤 BLOCKED
        (code, out), calls = self.inprocess("C", during=always("c"), use_main=True)
        self.assertEqual(code, 2, out)
        self.assertIn("BLOCKED", out)
        self.assertEqual(len(calls), 3, out)
        self.assertFalse(self.is_ancestor(shas["C"]))
        self.assertEqual(self.tstate("C"), "READY_TO_MERGE")

        self.enforce()
        (code, out), calls = self.inprocess("B", during=always("b"), use_main=True)
        self.assertEqual(code, 2, out)
        self.assertIn("BLOCKED", out)
        self.assertEqual(len(calls), 3, out)
        self.assertFalse(self.is_ancestor(shas["B"]))
        self.assertEqual(self.tstate("B"), "READY_TO_MERGE")

        # 한 번만 움직이면 새 기준에서 다시 시험하고 통합한다(시험 2회)
        moved = []
        (code, out), calls = self.inprocess(
            "A", during=lambda n: moved.append(self.direct_commit("docs/once.md", "once\n")) if n == 1 else None,
            use_main=True)
        self.assertEqual(code, 0, out)
        self.assertIn("MERGED", out)
        self.assertEqual(len(calls), 2)
        self.assertTrue(self.is_ancestor(moved[0]) and self.is_ancestor(shas["A"]))
        self.assertEqual(self.tstate("A"), "COMPLETED")


class TestPublishEnvironment(PubCase):
    def test_core_ab020_child_env_scrubbed(self):
        self.c_ready("L", files={"src/L/a.py": "L = 1\n", "tests/test_env_l.py": ENV_CHECK},
                     paths="src/L/,tests/test_env_l.py")
        self.c_ready("A", files={"src/A/a.py": "A = 1\n", "tests/test_env_a.py": ENV_CHECK},
                     paths="src/A/,tests/test_env_a.py")
        parent = {"FAKE_API_TOKEN": "fake-value-1", "MY_SECRET": "fake-value-2", "ASTERBRAID_USER_SESSION": "not-a-session",
                  "CLAUDE_PROJECT_DIR": str(self.repo.path), "VERIFY_TIMEOUT": "200"}
        # 의도한 차이: legacy는 부모 환경을 그대로 상속한다(원본)
        before = self.head()
        code, status, out = self.integrate("L", env=parent)
        self.assertEqual((code, status), (2, "FAIL"), out)
        self.assertEqual(self.head(), before)
        self.enforce()
        code, status, out = self.integrate("A", env=parent)
        self.assertEqual((code, status), (0, "MERGED"), out)

    def test_core_ab020_child_env_rules(self):
        """`child_env` 단위 시험: §5.7 P-2 표의 규칙 전부(이름은 대문자로 바꿔 비교)."""
        integ = H.load_hooks_module(self, "integrate")
        keep = {"PATH": "p", "SYSTEMROOT": "s", "TEMP": "t", "USERPROFILE": "u", "APPDATA": "a", "VERIFY_TIMEOUT": "9",
                "verify_timeout": "9", "GIT_AUTHOR_NAME": "n", "GIT_COMMITTER_EMAIL": "e", "GIT_DIR_EXTRA": "x",
                "PYTHONUTF8": "1", "HOME": "h"}
        drop = {"ASTERBRAID_OWNER", "asterbraid_x", "ASTERBRAID_USER_SESSION", "CLAUDE_PROJECT_DIR", "claude_code_x",
                "GIT_DIR", "git_dir", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES", "VERIFY_CONFIG", "VERIFY_PYTHON", "VERIFY_GIT", "VERIFY_TARGET_DIR",
                "VERIFY_BASE_REF", "VERIFY_ANYTHING", "verify_config", "FAKE_API_TOKEN", "github_token", "TOKENIZER",
                "MY_SECRET", "DB_PASSWORD", "X_PASSWD", "OPENAI_APIKEY", "MY_API_KEY", "AWS_ACCESS_KEY_ID",
                "SSH_PRIVATE_KEY", "GOOGLE_CREDENTIALS", "session_cookie"}
        environ = dict(keep, **{name: "v" for name in drop})
        snapshot = dict(environ)
        self.assertEqual(integ.child_env(environ), keep)
        self.assertEqual(environ, snapshot, "입력을 바꾸지 않는다")

    def test_core_ab020_verify_override_refused(self):
        self.c_ready("L")
        self.c_ready("A")
        config = str(self.repo.path / ".claude/hooks/verify.config.json")
        # legacy: 원본처럼 진행한다
        self.assertEqual(self.integrate("L", env={"VERIFY_CONFIG": config})[:2], (0, "MERGED"))
        self.enforce()
        before = self.head()
        values = {"VERIFY_CONFIG": config, "VERIFY_PYTHON": sys.executable, "VERIFY_GIT": "git",
                  "VERIFY_TARGET_DIR": str(self.repo.path), "VERIFY_BASE_REF": "main"}
        for name in OVERRIDES:
            with self.subTest(name=name):
                code, status, out = self.integrate("A", env={name: values[name]})
                self.assertEqual((code, status), (2, "BLOCKED"), out)
                self.assertIn(PUB_4, out)
                self.assertIn(name, out)
                self.assertEqual((self.head(), self.tstate("A")), (before, "READY_TO_MERGE"))
        self.assertEqual(self.integrate("A", env={"VERIFY_TIMEOUT": "200"})[:2], (0, "MERGED"))

    def test_core_ab020_state_tamper_during_test(self):
        self.c_ready("A", files={"src/A/a.py": "A = 1\n", "tests/test_tamper_a.py": TAMPER.replace("{tid}", "A")},
                     paths="src/A/,tests/test_tamper_a.py")
        self.enforce()
        before = self.head()
        code, status, out = self.integrate("A")
        self.assertEqual((code, status), (2, "REJECTED"), out)
        self.assertIn(PUB_2, out)
        self.assertEqual((self.head(), self.tstate("A")), (before, "READY_TO_MERGE"))
        self.assertTrue(any(e["verifier"] == "tamper" for e in H.read_state(self)["tasks"]["A"]["evidence"]))


class TestFinalizeProof(PubCase):
    def finalize(self, *args, env=None):
        p = H.run(self, "finalize.py", "--target", "main", *args, env=env)
        return p.returncode, p.stdout.decode("utf-8", errors="replace") + p.stderr.decode("utf-8", errors="replace")

    def test_core_finalize_apply_requires_user_proof(self):
        self.c_ready("A")
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))
        code, out = self.finalize("--apply")  # legacy: 원본 반영
        self.assertEqual(code, 0, out)
        self.assertNotIn("사용자 확인", out)
        self.assertEqual(self.head("main"), self.head())

        self.c_ready("B")
        self.assertEqual(self.integrate("B")[:2], (0, "MERGED"))
        secret = self.enforce()
        main = self.head("main")
        code, out = self.finalize()  # --apply 없음: 원본 미리보기
        self.assertEqual(code, 0, out)
        self.assertIn("PREVIEW", out)
        self.assertEqual(self.head("main"), main)
        for flag in ("--apply", "--yes"):
            code, out = self.finalize(flag)  # TTY 없음, 세션 없음
            self.assertEqual(code, 2, out)
            self.assertIn("[finalize] BLOCKED", out)
            self.assertIn(H.E["USR-1"], out)
            self.assertEqual(self.head("main"), main)
        # 펜스·manager 토큰으로는 통과하지 않는다(증명 전용)
        token = H.ok(self, "owner", "token", env=H.session_env(secret))["manager_token"]
        code, out = self.finalize("--apply", env=H.manager_env("", token))
        self.assertEqual(code, 2, out)
        self.assertIn(H.E["USR-1"], out)
        self.assertEqual(self.head("main"), main)
        code, out = self.finalize("--apply", env=H.session_env("wrong-secret"))
        self.assertEqual(code, 2, out)
        self.assertIn(H.E["USR-4"], out)
        self.assertEqual(self.head("main"), main)
        code, out = self.finalize("--apply", env=H.session_env(secret))
        self.assertEqual(code, 0, out)
        self.assertIn(f"사용자 확인됨(session:{H.session_id(self, secret)})", out)
        self.assertEqual(self.head("main"), self.head())


class TestHooklessPublish(PubCase):
    def forged(self, tid):
        """시험이 실패하는 코드를 제출하고, 훅 없이 worktree 보고서를 PASS·full·commit=head로 직접 써 넣고 증거를 기록한다."""
        name = f"tests/test_forged_{tid.lower()}.py"
        self.c_add(tid, paths=f"src/{tid}/,{name}")
        self.c_ok("start", tid, "--pool", "implement", "--agent", "impl")
        wt = self.worktree(tid, {f"src/{tid}/a.py": "X = 1\n", name: ALWAYS_FAIL}, verify=False)
        sha = self.repo.git("rev-parse", "HEAD", cwd=wt)
        report = Path(self.repo.git("rev-parse", "--path-format=absolute", "--git-path", "claude-verify-report.json", cwd=wt))
        report.write_text(json.dumps({"status": "PASS", "scope": "full", "commit": sha}), encoding="utf-8")
        self.c_ok("submit", tid, cwd=wt)
        self.c_ok("start", tid, "--pool", "verify", "--agent", "v1")
        self.c_ok("evidence", tid, "--verifier", "v1", "--verdict", "PASS", "--sha", sha)
        self.assertEqual(self.tstate(tid), "READY_TO_MERGE")

    def test_core_hookless_forged_report_cannot_publish(self):
        self.forged("F")
        self.forged("G")
        for tid, mode in (("F", "legacy"), ("G", "enforced")):
            with self.subTest(mode=mode):
                if mode == "enforced":
                    self.enforce()
                before = self.head()
                code, status, out = self.integrate(tid)
                self.assertEqual((code, status), (2, "FAIL"), out)
                self.assertEqual((self.head(), self.tstate(tid)), (before, "RETRY"))

    def test_core_hookless_main_checkout_conditions(self):
        self.c_ready("A")
        self.enforce()
        before = self.head()
        self.repo.write("src/m.py", GOOD + "# dirty\n")
        code, status, out = self.integrate("A")
        self.assertEqual((code, status), (2, "BLOCKED"), out)
        self.assertEqual((self.head(), self.tstate("A")), (before, "READY_TO_MERGE"))
        self.repo.git("checkout", "-q", "--", "src/m.py")
        self.repo.git("switch", "-q", "main")
        main = self.head("main")
        code, status, out = self.integrate("A")
        self.assertEqual((code, status), (2, "BLOCKED"), out)
        self.assertEqual((self.head("main"), self.head(), self.tstate("A")), (main, before, "READY_TO_MERGE"))
        self.repo.git("switch", "-q", "integration")
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))
