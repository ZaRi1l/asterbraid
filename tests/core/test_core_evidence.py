"""M1-EVID 인수 테스트: 증거 hardening(배정 전 보고서·구현자 이름·교체 제한·verifier 토큰·FAIL 뒤 PASS 무효)
(M1-CORE-DESIGN §5.6, §5.10 E-EV, §9.3 I-1·I-2, §14).

모든 실행은 원본 ModsCase가 만든 임시 저장소(개발 저장소 밖)에서 한다. "enforced"는 사용자 세션으로 `caller-check on`을 켜서
만든다(owner 없는 enforced, 펜스는 빈 선언). hook 모드의 verify.py(stdin JSON)는 부르지 않는다(CLI만).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import core_helpers as H
from test_asterbraid import legacy_gates_off

# §5.10 E-EV 핵심 구(assertIn용)
EV = {
    "1": "전체 테스트 보고서",
    "2": "구현자",
    "3": "이미 증거",
    "4": "검증 토큰이 필요하다",
    "5": "맞지 않다",
    "6": "검증 토큰이 없다",
}
NOT_ASSIGNED = "배정된 verifier가 아니다"
TOKEN_FILE_UNREADABLE = "검증 토큰 파일을 읽지 못했다"


def vtok(token: str) -> dict:
    return {"ASTERBRAID_VERIFIER_TOKEN": token}


class EvidenceCase(H.CoreCase):
    def enforce(self) -> str:
        secret = H.grant_session(self)
        H.caller_check_on(self, secret)
        self.assertTrue(self.owner_status()["enforced"])
        return secret

    def task(self, tid) -> dict:
        return H.read_state(self)["tasks"][tid]

    def sha(self, wt) -> str:
        return self.repo.git("rev-parse", "HEAD", cwd=wt)

    def report_path(self, wt) -> Path:
        return Path(self.repo.git("rev-parse", "--path-format=absolute", "--git-path", "claude-verify-report.json", cwd=wt))

    def assign(self, tid, agent, *extra) -> str | None:
        return self.c_ok("start", tid, "--pool", "verify", "--agent", agent, *extra).get("verifier_token")

    def pass_with(self, tid, agent, sha, token, verdict="PASS") -> dict:
        return self.c_ok("evidence", tid, "--verifier", agent, "--verdict", verdict, "--sha", sha, env=vtok(token))

    def e_ready(self, tid, **kw):
        """enforced에서 READY_TO_MERGE까지(배정 토큰을 써서 증거를 남긴다)."""
        wt = self.c_submitted(tid, **kw)
        n = 2 if kw.get("risk") == "high" else 1
        for i in range(1, n + 1):
            self.pass_with(tid, f"v{i}", self.sha(wt), self.assign(tid, f"v{i}"))
        self.assertEqual(self.task(tid)["state"], "READY_TO_MERGE")
        return wt


class TestSubmit(EvidenceCase):
    def test_core_ab010_submit_refusals(self):
        def implementing(tid, **kw):
            self.c_add(tid, **kw)
            self.c_ok("start", tid, "--pool", "implement", "--agent", "impl")

        self.c_ok("limit", "implement", "10")
        # tracked dirty
        implementing("D")
        wt = self.worktree("D", {"src/D/a.py": "A = 1\n"})
        (wt / "src/D/a.py").write_text("A = 2\n", encoding="utf-8")
        self.assertIn("커밋 안 된 변경", self.c_refused("submit", "D", cwd=wt))
        # 메인 체크아웃(통합 브랜치)에서
        implementing("M")
        self.assertIn("메인 체크아웃", self.c_refused("submit", "M"))
        # 통합 브랜치·보호 브랜치·분리된 HEAD를 체크아웃한 worktree에서
        for name, extra in (("I", ("-f", "integration")), ("P", ("main",)), ("H", ("--detach", "integration"))):
            with self.subTest(branch=name):
                wt_x = self.tmp / f"wt-x-{name}"
                self.repo.git("worktree", "add", "-q", *extra[:-1], str(wt_x), extra[-1])
                self.assertIn("작업 브랜치가 아니다", self.c_refused("submit", "M", cwd=wt_x))
        # 담당 경로 밖
        implementing("O")
        wt = self.worktree("O", {"src/elsewhere.py": "X = 1\n"}, verify=False)
        self.assertIn("담당 경로 밖", self.c_refused("submit", "O", cwd=wt))
        # 수정 금지 경로
        implementing("F", forbid="src/F/secret/")
        wt = self.worktree("F", {"src/F/secret/k.py": "K = 1\n"}, verify=False)
        self.assertIn("담당 경로 밖", self.c_refused("submit", "F", cwd=wt))
        # 커밋 없음
        implementing("N")
        wt = self.tmp / "wt-N"
        self.repo.git("worktree", "add", "-q", "-b", "task-N", str(wt), "integration")
        self.assertIn("커밋이 없다", self.c_refused("submit", "N", cwd=wt))
        for tid in ("D", "M", "O", "F", "N"):
            self.assertEqual(self.task(tid)["state"], "IMPLEMENTING", tid)
        # untracked 파일만 남긴 worktree: 제출은 되고, 통합 결과에는 그 파일이 없다
        implementing("U")
        wt = self.worktree("U", {"src/U/a.py": "A = 1\n"})
        (wt / "src/U/scratch.txt").write_text("임시\n", encoding="utf-8")
        self.assertEqual(self.c_ok("submit", "U", cwd=wt)["state"], "VERIFYING")
        self.assign("U", "v1")
        self.c_ok("evidence", "U", "--verifier", "v1", "--verdict", "PASS", "--sha", self.sha(wt))
        self.assertEqual(self.integrate("U")[:2], (0, "MERGED"))
        files = self.repo.git("ls-tree", "-r", "--name-only", "integration").splitlines()
        self.assertIn("src/U/a.py", files)
        self.assertNotIn("src/U/scratch.txt", files)


class TestVerifierAssignment(EvidenceCase):
    def test_core_ab011_verify_requires_full_report(self):
        # legacy: 보고서 없이 배정 성공(원본 의미)
        wt = self.c_submitted("L")
        self.report_path(wt).unlink()
        out = self.c_ok("start", "L", "--pool", "verify", "--agent", "v1")
        self.assertNotIn("verifier_token", out)
        self.enforce()
        wt = self.c_submitted("A")
        head = self.sha(wt)
        path = self.report_path(wt)
        cases = {
            "없음": None,
            "손상": "{not json",
            "FAIL": {"status": "FAIL", "scope": "full", "commit": head},
            "scope": {"status": "PASS", "scope": "scoped", "commit": head},
            "commit": {"status": "PASS", "scope": "full", "commit": "0" * 40},
            "SKIP 캐시 아님": {"status": "SKIP", "scope": "full", "commit": head},
        }
        for name, report in cases.items():
            with self.subTest(case=name):
                if report is None:
                    if path.exists():
                        path.unlink()
                else:
                    path.write_text(report if isinstance(report, str) else json.dumps(report), encoding="utf-8")
                err = self.c_refused("start", "A", "--pool", "verify", "--agent", "v1")
                self.assertIn(EV["1"], err)
                self.assertIn(head[:10], err)
                self.assertEqual(self.task("A").get("verifiers", []), [])
        p = self.repo.run("verify.py", args=("--target", str(wt), "--force"))
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8"))
        out = self.c_ok("start", "A", "--pool", "verify", "--agent", "v1")
        self.assertEqual(out["verifiers_assigned"], ["v1"])
        # 캐시된 SKIP(full, 같은 커밋)도 integrate와 같은 판정으로 받는다
        wt = self.c_submitted("S")
        path = self.report_path(wt)
        path.write_text(json.dumps({"status": "SKIP", "cached": True, "scope": "full", "commit": self.sha(wt)}),
                        encoding="utf-8")
        self.assertIn("verifier_token", self.c_ok("start", "S", "--pool", "verify", "--agent", "v1"))

    def test_core_ab012_evidence_identity(self):
        self.enforce()
        wt = self.c_submitted("A")
        sha = self.sha(wt)
        before = H.state_bytes(self)
        self.assertIn(EV["2"], self.c_refused("start", "A", "--pool", "verify", "--agent", "impl"))
        self.assertUnchanged(before)
        t1 = self.assign("A", "v1")
        # 미배정 이름
        err = self.c_refused("evidence", "A", "--verifier", "v9", "--verdict", "PASS", "--sha", sha, env=vtok(t1))
        self.assertIn(NOT_ASSIGNED, err)
        # 교체된 이름(자기 토큰을 줘도)
        self.assign("A", "v2", "--replace", "v1")
        err = self.c_refused("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", sha, env=vtok(t1))
        self.assertIn(NOT_ASSIGNED, err)
        # 이전 SHA에 배정된 이름: 재작업 뒤 새 커밋에는 배정이 없다
        self.c_ok("fail", "A", "--reason", "다시")
        self.c_ok("start", "A", "--pool", "implement", "--agent", "impl")
        self.commit(wt, {"src/A/a.py": "A = 2\n"}, "v2")
        self.assertEqual(self.repo.run("verify.py", args=("--target", str(wt))).returncode, 0)
        self.c_ok("submit", "A", cwd=wt)
        err = self.c_refused("evidence", "A", "--verifier", "v2", "--verdict", "PASS", "--sha", self.sha(wt))
        self.assertIn(NOT_ASSIGNED, err)
        self.assertEqual(self.task("A")["evidence"], [])

    def test_core_ab012_caller_token(self):
        # legacy: start verify 출력에 verifier_token 없음, 증거에 token 표시 없음
        wt = self.c_submitted("L")
        out = self.c_ok("start", "L", "--pool", "verify", "--agent", "v1")
        self.assertNotIn("verifier_token", out)
        self.c_ok("evidence", "L", "--verifier", "v1", "--verdict", "PASS", "--sha", self.sha(wt))
        self.assertNotIn("token", self.task("L")["evidence"][-1])
        self.assertNotIn("token_sha256", self.task("L")["verifiers"][-1])

        self.enforce()
        wt = self.c_submitted("A", risk="high", profile="standard")
        sha = self.sha(wt)
        t1, t2 = self.assign("A", "v1"), self.assign("A", "v2")
        self.assertEqual(len(t1), 43)
        self.assertNotEqual(t1, t2)
        st = H.state_bytes(self)
        self.assertNotIn(t1.encode(), st)
        self.assertEqual([v["token_sha256"] for v in self.task("A")["verifiers"]], [H.sha256(t1), H.sha256(t2)])
        args = ("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", sha)
        before = H.state_bytes(self)
        self.assertIn(EV["4"], self.c_refused(*args))
        self.assertIn(EV["5"], self.c_refused(*args, env=vtok("x" + t1)))
        err = self.c_refused(*args, env=vtok(t2))  # 다른 verifier의 토큰
        self.assertIn(EV["5"], err)
        self.assertIn(f"v1, {sha[:10]}", err)
        self.assertNotIn(t2, err)
        missing = self.tmp / "없는 토큰.txt"
        self.assertIn(TOKEN_FILE_UNREADABLE, self.c_refused(*args, "--token-file", str(missing), env=vtok(t1)))
        # 값 인자(--token VALUE)는 없다: argparse 접두어로 --token-file이 되어 파일 읽기 거부가 될 수 있다(문구는 보지 않는다)
        p = H.run(self, "sched.py", *args, "--token", t1)
        self.assertEqual(p.returncode, 2)
        self.assertUnchanged(before)
        # 교체된 verifier의 토큰
        t3 = self.assign("A", "v3", "--replace", "v1")
        self.assertIn(NOT_ASSIGNED, self.c_refused(*args, env=vtok(t1)))
        # 환경 변수로 성공
        out = self.pass_with("A", "v3", sha, t3)
        self.assertEqual(out["valid_pass"], 1)
        self.assertEqual(self.task("A")["evidence"][-1]["token"], "ok")
        # --token-file(공백·한글 경로, 끝 줄바꿈)로 성공. 파일이 있으면 환경 변수보다 앞선다
        tf = self.tmp / "토큰 폴더" / "검증 토큰.txt"
        tf.parent.mkdir()
        tf.write_text(t2 + "\r\n", encoding="utf-8")
        out = self.c_ok("evidence", "A", "--verifier", "v2", "--verdict", "PASS", "--sha", sha, "--token-file", str(tf),
                        env=vtok("wrong"))
        self.assertEqual((out["state"], out["valid_pass"]), ("READY_TO_MERGE", 2))
        self.assertEqual(self.task("A")["evidence"][-1]["token"], "ok")
        data = H.state_bytes(self) + (self.repo.path / ".git/claude-auto/dashboard.json").read_bytes()
        for tok in (t1, t2, t3):
            self.assertNotIn(tok.encode(), data)

    def test_core_ab012_tokenless_assignment_after_enforce(self):
        wt = self.c_submitted("A")
        sha = self.sha(wt)
        self.assign("A", "v1")  # legacy 배정: 토큰 없음
        self.enforce()
        err = self.c_refused("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", sha, env=vtok("x"))
        self.assertIn(EV["6"], err)
        self.assertIn("--replace v1", err)
        t2 = self.assign("A", "v2", "--replace", "v1")
        self.assertEqual(self.pass_with("A", "v2", sha, t2)["state"], "READY_TO_MERGE")

    def test_core_ab013_distinct_verifiers(self):
        # legacy high: 같은 이름 PASS 두 번은 하나로 센다
        wt = self.c_submitted("L", risk="high", profile="standard")
        self.assign("L", "v1")
        for _ in range(2):
            out = self.c_ok("evidence", "L", "--verifier", "v1", "--verdict", "PASS", "--sha", self.sha(wt))
        self.assertEqual((out["valid_pass"], out["state"]), (1, "VERIFYING"))
        # enforced high: 같은 이름 두 번 → 유효 1. 증거 낸 verifier는 바꾸지 못한다(E-EV-3)
        self.enforce()
        wt = self.c_submitted("A", risk="high", profile="standard")
        t1 = self.assign("A", "v1")
        for _ in range(2):
            out = self.pass_with("A", "v1", self.sha(wt), t1)
        self.assertEqual((out["valid_pass"], out["state"]), (1, "VERIFYING"))
        before = H.state_bytes(self)
        err = self.c_refused("start", "A", "--pool", "verify", "--agent", "v3", "--replace", "v1")
        self.assertIn(EV["3"], err)
        self.assertIn("v1", err)
        self.assertUnchanged(before)
        # 증거를 아직 안 낸 verifier는 바꿀 수 있다
        self.assign("A", "v2")
        self.assertIsNotNone(self.assign("A", "v4", "--replace", "v2"))


class TestStaleEvidence(EvidenceCase):
    def fail_then_resubmit(self, tid, enforced_mode: bool):
        """high: v1 PASS·v2 FAIL → 같은 SHA 재제출 → v2가 PASS를 다시 낸 출력."""
        wt = self.c_submitted(tid, risk="high", profile="standard")
        sha = self.sha(wt)
        t1, t2 = self.assign(tid, "v1"), self.assign(tid, "v2")
        if enforced_mode:
            self.pass_with(tid, "v1", sha, t1)
            self.assertEqual(self.pass_with(tid, "v2", sha, t2, verdict="FAIL")["state"], "RETRY")
        else:
            self.c_ok("evidence", tid, "--verifier", "v1", "--verdict", "PASS", "--sha", sha)
            self.c_ok("evidence", tid, "--verifier", "v2", "--verdict", "FAIL", "--sha", sha)
        self.assertEqual(self.task(tid)["state"], "RETRY")
        self.c_ok("start", tid, "--pool", "implement", "--agent", "impl")
        self.assertEqual(self.c_ok("submit", tid, cwd=wt)["state"], "VERIFYING")
        return sha, t2

    def test_core_ab014_stale_evidence(self):
        # legacy: 같은 SHA 재제출 뒤 옛 v1 PASS가 다시 유효(원본 의미, 유효 1 → v2 PASS로 2)
        sha, _ = self.fail_then_resubmit("L", False)
        self.assertNotIn("void", self.task("L")["evidence"][0])
        out = self.c_ok("evidence", "L", "--verifier", "v2", "--verdict", "PASS", "--sha", sha)
        self.assertEqual((out["valid_pass"], out["state"]), (2, "READY_TO_MERGE"))
        # 수동 fail 뒤 같은 SHA 재제출은 증거 유지(legacy)
        wt = self.c_ready("K")
        self.c_ok("fail", "K", "--reason", "통합 시험 시간 초과")
        self.c_ok("start", "K", "--pool", "implement", "--agent", "impl")
        self.assertEqual(self.c_ok("submit", "K", cwd=wt)["state"], "READY_TO_MERGE")

        self.enforce()
        # enforced: FAIL이 같은 SHA의 앞선 PASS를 무효로 한다(재제출해도 유효 0)
        sha, t2 = self.fail_then_resubmit("A", True)
        ev = self.task("A")["evidence"]
        self.assertEqual([(e["verifier"], e["verdict"], e.get("void")) for e in ev],
                         [("v1", "PASS", True), ("v2", "FAIL", None)])
        out = self.pass_with("A", "v2", sha, t2)
        self.assertEqual((out["valid_pass"], out["state"]), (1, "VERIFYING"))
        # 수동 fail 뒤 같은 SHA 재제출은 증거 유지(enforced)
        wt = self.e_ready("E")
        self.c_ok("fail", "E", "--reason", "통합 시험 시간 초과")
        self.c_ok("start", "E", "--pool", "implement", "--agent", "impl")
        self.assertEqual(self.c_ok("submit", "E", cwd=wt)["state"], "READY_TO_MERGE")
        self.assertFalse(any(e.get("void") for e in self.task("E")["evidence"]))
        # 기준 변경(verify.config 커밋) 뒤 integrate → VERIFYING으로 REJECTED
        cfg = json.loads((self.repo.path / ".claude/hooks/verify.config.json").read_text(encoding="utf-8"))
        self.repo.config(test_command=cfg["test_command"] + ["-v"])
        self.repo.git("commit", "-qam", "검증 설정 변경")
        before = self.head()
        self.assertEqual(self.integrate("E")[:2], (2, "REJECTED"))
        self.assertEqual((self.task("E")["state"], self.head()), ("VERIFYING", before))

    def test_core_ab014_new_pass_after_void_counts(self):
        self.enforce()
        wt = self.c_submitted("A", risk="high", profile="standard")
        sha = self.sha(wt)
        t1, t2 = self.assign("A", "v1"), self.assign("A", "v2")
        self.pass_with("A", "v1", sha, t1)
        self.pass_with("A", "v2", sha, t2, verdict="FAIL")
        self.c_ok("start", "A", "--pool", "implement", "--agent", "impl")
        self.c_ok("submit", "A", cwd=wt)
        self.pass_with("A", "v1", sha, t1)
        out = self.pass_with("A", "v2", sha, t2)
        self.assertEqual((out["valid_pass"], out["state"]), (2, "READY_TO_MERGE"))


class TestEscapes(EvidenceCase):
    def test_core_ab019_verifier_and_path_escape(self):
        for enforce in (False, True):
            tid = "E" if enforce else "L"
            if enforce:
                self.enforce()
            with self.subTest(enforced=enforce):
                wt = self.c_submitted(tid)
                sha = self.sha(wt)
                token = self.assign(tid, "v1") or ""
                self.commit(wt, {f"src/{tid}/a.py": "A = 'verifier'\n"}, "verifier가 고침")
                before = H.state_bytes(self)
                err = self.c_refused("evidence", tid, "--verifier", "v1", "--verdict", "PASS", "--sha", sha,
                                     env=vtok(token))
                self.assertIn("다시 submit", err)
                err = self.c_refused("evidence", tid, "--verifier", "v1", "--verdict", "PASS", "--sha", self.sha(wt),
                                     env=vtok(token))
                self.assertIn("다시 submit", err)
                self.assertUnchanged(before)
                for raw in ("../x", "/abs", "C:/x", "a//b"):
                    with self.subTest(path=raw):
                        self.c_refused("add", "--id", f"P{tid}", "--title", "p", "--criteria", "c", "--paths", raw)
                self.assertNotIn(f"P{tid}", H.read_state(self)["tasks"])

    def test_core_enforced_ignores_verify_assignment_off(self):
        legacy_gates_off(self)
        wt = self.c_submitted("L")
        self.c_ok("evidence", "L", "--verifier", "anyone", "--verdict", "PASS", "--sha", self.sha(wt))  # 원본: 끄면 받는다
        self.enforce()
        wt = self.c_submitted("A")
        before = H.state_bytes(self)
        err = self.c_refused("evidence", "A", "--verifier", "anyone", "--verdict", "PASS", "--sha", self.sha(wt),
                             env=vtok("x"))
        self.assertIn(NOT_ASSIGNED, err)
        self.assertUnchanged(before)
        token = self.assign("A", "v1")
        self.assertEqual(self.pass_with("A", "v1", self.sha(wt), token)["state"], "READY_TO_MERGE")


class TestHookless(EvidenceCase):
    """§9.3 I-1·I-2: hook을 부르지 않고 Core CLI만으로 지켜지는 불변식(legacy·enforced 모두)."""

    def test_core_hookless_evidence_bound_to_sha_and_criteria(self):
        for enforce in (False, True):
            tid = "E" if enforce else "L"
            if enforce:
                self.enforce()
            with self.subTest(enforced=enforce):
                wt = self.c_submitted(tid)
                sha = self.sha(wt)
                token = self.assign(tid, "v1") or ""
                before = H.state_bytes(self)
                err = self.c_refused("evidence", tid, "--verifier", "v1", "--verdict", "PASS", "--sha", self.head(),
                                     env=vtok(token))
                self.assertIn("제출된 커밋", err)
                self.assertUnchanged(before)
                self.c_ok("evidence", tid, "--verifier", "v1", "--verdict", "PASS", "--sha", sha, env=vtok(token))
                self.assertEqual(self.task(tid)["state"], "READY_TO_MERGE")
                self.commit(wt, {f"src/{tid}/a.py": "A = 'moved'\n"}, "PASS 뒤 이동")
                before = H.state_bytes(self)
                for target in (sha, self.sha(wt)):
                    self.c_refused("evidence", tid, "--verifier", "v1", "--verdict", "PASS", "--sha", target,
                                   env=vtok(token))
                self.assertUnchanged(before)
                integ = self.head()
                self.assertEqual(self.integrate(tid)[:2], (2, "REJECTED"))
                self.assertEqual((self.task(tid)["state"], self.head()), ("RETRY", integ))

    def test_core_hookless_only_assigned_verifier(self):
        for enforce in (False, True):
            tid = "E" if enforce else "L"
            if enforce:
                self.enforce()
            with self.subTest(enforced=enforce):
                wt = self.c_submitted(tid)
                before = H.state_bytes(self)
                err = self.c_refused("evidence", tid, "--verifier", "v1", "--verdict", "PASS", "--sha", self.sha(wt),
                                     env=vtok("x"))
                self.assertIn(NOT_ASSIGNED, err)
                self.assertUnchanged(before)
                self.assertEqual(self.task(tid)["evidence"], [])
