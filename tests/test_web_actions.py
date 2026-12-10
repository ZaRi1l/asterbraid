"""W-SERVER actions.py: Core argv, prechecks, normalization, readers (W-DESIGN §5.5, §5.8~§5.10, §14).

Core is a fake ``sched.py``/``model_config.py`` in a temporary repository (records argv and environment flags), except
``test_web_actions_real_core_legacy_accepts_web_by`` which runs a copy of the ported Core (asterbraid/.claude/hooks).
"""

from __future__ import annotations

import importlib.util
import json
import os
import random
import sys
import time
import unittest
from pathlib import Path

import web_helpers as H
from web_helpers import decision, snapshot, task, version

A = H.load("actions")
V = H.load("view")

SESSION = {"id": "a1b2c3d4", "secret": "S3CRET-session-value-0123456789", "expires": "2099-01-01T00:00:00Z"}
SHA = "ab" * 32


def ctl(repo, mode="write", timeout=60):
    c = A.Controller(repo.root, repo.common, mode, None if mode != "read-only" else "테스트", SESSION if mode == "write" else None,
                     timeout=timeout)
    c.preview_key = "k" * 32
    return c


def awaiting(tid="T1", n=2, state="AWAITING_APPROVAL", approved=None):
    vs = [version(i, sha=SHA if i == n else None) for i in range(1, n + 1)]
    return task(tid, state, preview={"required": True, "versions": vs, "approved": approved, "feedback": []})


def base_snap():
    return snapshot(
        [awaiting("T1"), task("B1", "BLOCKED", priority=5), task("R1", "READY", priority=-1000), task("I1", "IMPLEMENTING")],
        decisions=[decision("D1"), decision("D2", state="ANSWERED")],
        away_log=[{"kind": "decision", "key": "K1", "text": "a", "reviewed": None},
                  {"kind": "decision", "key": "K2", "text": "b", "reviewed": None},
                  {"kind": "decision", "key": "K3", "text": "c", "reviewed": None},
                  {"kind": "preview", "key": "KP", "version": 1, "text": "p", "reviewed": None}])


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = H.TempRepo()
        self.addCleanup(self.repo.cleanup)
        self.repo.write_snapshot(base_snap())

    def act(self, c, kind, body):
        self.repo.clear_calls()
        status, env = c.do_action(kind, body)
        return status, env

    def sched_calls(self):
        return [a for a in self.repo.argvs("sched.py") if a[:2] != ["owner", "status"]]


class ArgvTests(Base):
    def test_web_actions_argv_table(self):
        c = ctl(self.repo)
        draft = dict(H.DEFAULT_MODELS, implementer="sonnet", verifier="opus")
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["apply"], "stdout": draft},
                             {"script": "model_config.py", "prefix": ["status"], "stdout": draft}])
        cases = [
            ("approve", {"task": "T1", "version": 2}, ["approve", "T1", "--version", "2", "--sha", SHA[:16], "--by", "web"]),
            ("revise", {"task": "T1", "version": 2, "feedback": " 색을 바꿔 "},
             ["revise", "T1", "--version", "2", "--feedback=색을 바꿔", "--by", "web"]),
            ("decide-answer", {"decision": "D1", "choice": "B"}, ["decide", "answer", "D1", "--choice=B", "--by", "web"]),
            ("decide-comment", {"decision": "D1", "note": "상한 500"}, ["decide", "comment", "D1", "--note=상한 500", "--by=web"]),
            ("away-review", {"key": "K1", "mode": "keep"}, ["away-review", "K1", "--keep"]),
            ("away-review", {"key": "K2", "mode": "redo"}, ["away-review", "K2", "--redo"]),
            ("unblock", {"task": "B1"}, ["unblock", "B1", "--reason=웹에서 보류 해제"]),
            ("pause", {}, ["pause", "--reason=웹에서 일시 중지"]),
            ("resume", {}, ["resume"]),
            ("decision-policy", {"policy": "all"}, ["decision-policy", "all"]),
            ("review-mode", {"mode": "ask"}, ["review-mode", "ask"]),
            ("limit", {"pool": "implement", "delta": 1}, ["limit", "implement", "4"]),
            ("limit", {"pool": "verify", "delta": -1}, ["limit", "verify", "1"]),
            ("priority", {"task": "B1", "delta": 1}, ["priority", "B1", "6"]),
            ("priority", {"task": "R1", "delta": 1}, ["priority", "R1", "-999"]),
        ]
        for kind, body, want in cases:
            with self.subTest(kind=kind, body=body):
                status, env = self.act(c, kind, body)
                self.assertEqual(status, 200, env)
                self.assertEqual(self.sched_calls(), [want])
                self.assertEqual(env["data"]["message"], f"sched {' '.join(want[0:3])} 완료")
        status, env = c.do_action("away-review-all", {"keys": ["K3", "K1"]})
        self.assertEqual(status, 200, env)
        self.repo.clear_calls()
        c.do_action("away-review-all", {"keys": ["K3", "K1"]})
        self.assertEqual(self.sched_calls(), [["away-review", "K3", "--keep"], ["away-review", "K1", "--keep"]])
        status, env = self.act(c, "model-apply", {"draft": draft, "expected": H.DEFAULT_MODELS})
        self.assertEqual(status, 200, env)
        models = self.repo.argvs("model_config.py")
        self.assertEqual(models[0], ["apply", json.dumps(draft, ensure_ascii=True, sort_keys=True), "--expected",
                                     json.dumps(H.DEFAULT_MODELS, ensure_ascii=True, sort_keys=True)])
        self.assertEqual(models[1], ["status"])
        # every child ran in the main root with UTF-8 forced
        for rec in self.repo.calls():
            self.assertEqual(os.path.normcase(rec["cwd"]), os.path.normcase(str(self.repo.root)))
            self.assertEqual(rec["utf8"], "1")

    def test_web_actions_test_mode_by(self):
        c = ctl(self.repo, "test")
        for kind, body, by_arg in (("approve", {"task": "T1", "version": 2}, ["--by", "web-test"]),
                                   ("revise", {"task": "T1", "version": 2, "feedback": "x"}, ["--by", "web-test"]),
                                   ("decide-answer", {"decision": "D1", "choice": "A"}, ["--by", "web-test"]),
                                   ("decide-comment", {"decision": "D1", "note": "x"}, ["--by=web-test"])):
            status, _ = self.act(c, kind, body)
            self.assertEqual(status, 200)
            self.assertEqual(self.sched_calls()[0][-len(by_arg):], by_arg)
            self.assertIsNone(self.repo.calls("sched.py")[-1]["session"])  # test mode: no session at all

    def test_web_actions_by_never_forbidden(self):
        self.assertEqual((A.BY_WRITE, A.BY_TEST), ("web", "web-test"))
        self.assertFalse({A.BY_WRITE, A.BY_TEST} & A.FORBIDDEN_BY)
        self.assertEqual(A.FORBIDDEN_BY, {"user", "tui", "cli", "away", "manager"})
        rnd = random.Random(20261210)
        snap = base_snap()
        words = ["user", "tui", "cli", "away", "manager", "--by", "--by=user", "web", "-x", "A", "B", "T1", "D1", "K1"]
        produced = 0
        for _ in range(200):
            kind = rnd.choice(["approve", "revise", "decide-answer", "decide-comment", "away-review", "unblock", "pause",
                               "resume", "decision-policy", "review-mode", "limit", "priority"])
            body = {"task": rnd.choice(["T1", "B1", "R1", "user", "manager"]), "version": rnd.choice([1, 2]),
                    "feedback": " ".join(rnd.choice(words) for _ in range(3)), "decision": rnd.choice(["D1", "D2", "away"]),
                    "choice": rnd.choice(["A", "B", "user", "--by=manager"]), "note": " ".join(rnd.choice(words) for _ in range(3)),
                    "key": rnd.choice(["K1", "KP", "tui"]), "mode": rnd.choice(["keep", "redo", "off", "deep", "ask"]),
                    "policy": rnd.choice(["direct", "away", "all"]), "pool": rnd.choice(["implement", "verify"]),
                    "delta": rnd.choice([-1, 1])}
            body = {k: body[k] for k in A.SCHEMAS[kind]}
            for by in (A.BY_WRITE, A.BY_TEST):
                try:
                    args = A.sched_args(kind, A.validate_body(kind, body), snap, by)
                except A.ActionError:
                    continue
                produced += 1
                for i, a in enumerate(args):
                    if a == "--by":
                        self.assertEqual(args[i + 1], by)
                    if a.startswith("--by="):
                        self.assertEqual(a, f"--by={by}")
                by_values = [args[i + 1] for i, a in enumerate(args) if a == "--by"] + [a[5:] for a in args if a.startswith("--by=")]
                self.assertFalse(set(by_values) & A.FORBIDDEN_BY, args)
        self.assertGreater(produced, 50)

    def test_web_actions_rejects_client_by_and_sha(self):
        c = ctl(self.repo)
        for body in ({"task": "T1", "version": 2, "by": "user"}, {"task": "T1", "version": 2, "sha": "0000"},
                     {"task": "T1", "version": 2, "reason": "x"}, {"task": "T1", "version": 2, "extra": 1},
                     {"task": "T1"}, {"task": "../x", "version": 2}, {"task": "T1", "version": True},
                     {"task": "T1", "version": 0}, {"task": "T1", "version": "2"}, []):
            with self.subTest(body=body):
                status, env = self.act(c, "approve", body)
                self.assertEqual(status, 400)
                self.assertEqual(env["error"]["code"], "invalid")
                self.assertEqual(self.repo.calls(), [])
        status, env = self.act(c, "approve", {"task": "T1", "version": 2, "by": "user"})
        self.assertIn("'by'는 서버가 정한다", env["error"]["message"])
        status, env = self.act(c, "pause", {"bogus": 1})
        self.assertEqual((status, env["error"]["message"]), (400, "모르는 키: bogus"))
        status, env = self.act(c, "limit", {"pool": "merge", "delta": 1})
        self.assertEqual(status, 400)
        status, env = self.act(c, "limit", {"pool": "implement", "delta": 2})
        self.assertEqual(status, 400)


class PrecheckTests(Base):
    def test_web_actions_prechecks_match_mod(self):
        c = ctl(self.repo)
        snap = base_snap()
        snap["tasks"].append(awaiting("T2", 1, state="READY"))
        snap["slots"]["design"]["limit"] = 16
        snap["slots"]["preview"]["limit"] = 1
        snap["tasks"].append(task("P9", "PENDING", priority=1000))
        self.repo.write_snapshot(snap)
        cases = [
            ("approve", {"task": "NOPE", "version": 1}, "스냅샷에 작업이 없다: NOPE"),
            ("approve", {"task": "T2", "version": 1}, "T2는 승인 대기가 아니다(READY)"),
            ("approve", {"task": "T1", "version": 3}, "T1 v3이 없다. 있는 버전: v1, v2"),
            ("approve", {"task": "T1", "version": 1}, "v1이 아니라 v2이 최신이다. v2을 보고 다시 판단한다"),
            ("decide-answer", {"decision": "DX", "choice": "A"}, "스냅샷에 결정이 없다: DX"),
            ("decide-answer", {"decision": "D2", "choice": "A"}, "D2는 이미 ANSWERED다"),
            ("decide-answer", {"decision": "D1", "choice": "Z"}, "선택지가 아니다: Z (A, B)"),
            ("decide-comment", {"decision": "D1", "note": "   "}, "의견을 쓴다"),
            ("revise", {"task": "T1", "version": 2, "feedback": "  "}, "수정할 내용을 쓴다"),
            ("away-review", {"key": "NOPE", "mode": "keep"}, "확인할 자동 결정이 없다: NOPE"),
            ("away-review", {"key": "KP", "mode": "redo"}, "미리보기는 다시 정하기를 지원하지 않는다. manager에게 수정을 요청한다"),
            ("unblock", {"task": "R1"}, "R1는 보류 상태가 아니다(READY)"),
            ("unblock", {"task": "NOPE"}, "스냅샷에 작업이 없다: NOPE"),
            ("limit", {"pool": "design", "delta": 1}, "한도는 1~16이다"),
            ("limit", {"pool": "preview", "delta": -1}, "한도는 1~16이다"),
            ("priority", {"task": "I1", "delta": 1}, "우선순위는 대기 중인 작업만 바꾼다(IMPLEMENTING)"),
            ("priority", {"task": "P9", "delta": 1}, "우선순위는 -1000~1000이다"),
            ("priority", {"task": "R1", "delta": -1}, "우선순위는 -1000~1000이다"),
        ]
        core_ts = (H.MOD_DIR / "core.ts").read_text(encoding="utf-8")
        for phrase in ("는 승인 대기가 아니다", "이 없다. 있는 버전:", "이 최신이다.", "을 보고 다시 판단한다", "스냅샷에 결정이 없다",
                       "선택지가 아니다", "의견을 쓴다", "확인할 자동 결정이 없다", "미리보기는 다시 정하기를 지원하지 않는다",
                       "는 보류 상태가 아니다"):
            self.assertIn(phrase, core_ts)
        for kind, body, message in cases:
            with self.subTest(kind=kind, body=body):
                status, env = self.act(c, kind, body)
                self.assertEqual((status, env["error"]["code"]), (409, "precheck"), env)
                self.assertEqual(env["error"]["message"], message)
                self.assertEqual(self.repo.calls(), [])

    def test_web_actions_revise_auto_preview_condition(self):
        c = ctl(self.repo)
        auto = awaiting("AP", 1, state="READY", approved=1)
        log = [{"kind": "preview", "key": "AP", "version": 1, "text": "p", "reviewed": None}]
        self.repo.write_snapshot(snapshot([auto], away_log=log))
        status, env = self.act(c, "revise", {"task": "AP", "version": 1, "feedback": "고친다"})
        self.assertEqual(status, 200, env)
        self.assertEqual(self.sched_calls(), [["revise", "AP", "--version", "1", "--feedback=고친다", "--by", "web"]])
        self.repo.write_snapshot(snapshot([auto], away_log=[]))
        status, env = self.act(c, "revise", {"task": "AP", "version": 1, "feedback": "고친다"})
        self.assertEqual((status, env["error"]["message"]), (409, "AP는 승인 대기가 아니다(READY)"))
        self.repo.write_snapshot(snapshot([auto], away_log=log))
        status, env = self.act(c, "approve", {"task": "AP", "version": 1})  # approve never takes the auto path
        self.assertEqual(status, 409)

    def test_web_actions_free_text_is_single_arg(self):
        c = ctl(self.repo)
        tricky = '  --version 9 "따옴표" \'홑\'\n둘째 줄 한글 😀 $(rm -rf /) `x` & | ;  '
        status, env = self.act(c, "revise", {"task": "T1", "version": 2, "feedback": tricky})
        self.assertEqual(status, 200, env)
        self.assertEqual(self.sched_calls()[0], ["revise", "T1", "--version", "2", "--feedback=" + tricky.strip(), "--by", "web"])
        status, env = self.act(c, "decide-comment", {"decision": "D1", "note": "-n 값"})
        self.assertEqual(self.sched_calls()[0][3], "--note=-n 값")
        status, env = self.act(c, "revise", {"task": "T1", "version": 2, "feedback": "가" * 8000})
        self.assertEqual(status, 200)
        status, env = self.act(c, "revise", {"task": "T1", "version": 2, "feedback": "가" * 8001})
        self.assertEqual((status, env["error"]["message"]), (400, "8000자 이하의 글만 보낸다"))
        status, env = self.act(c, "decide-comment", {"decision": "D1", "note": "a\x00b"})
        self.assertEqual((status, env["error"]["message"]), (400, "NUL 문자는 보낼 수 없다"))
        self.assertEqual(self.repo.calls(), [])

    def test_web_actions_keep_all_stops_on_failure(self):
        c = ctl(self.repo)
        self.repo.set_rules([{"script": "sched.py", "prefix": ["away-review", "K2"], "exit": 2,
                              "stderr": "[sched] 거부: 이미 확인했다\n"}])
        status, env = self.act(c, "away-review-all", {"keys": ["K1", "K2", "K3"]})
        self.assertEqual((status, env["error"]["code"]), (409, "refused"))
        self.assertEqual(env["error"]["message"], "거부: 이미 확인했다")
        self.assertEqual(env["data"], {"done": ["K1"], "failed": "K2"})
        self.assertEqual(self.sched_calls(), [["away-review", "K1", "--keep"], ["away-review", "K2", "--keep"]])
        status, env = self.act(c, "away-review-all", {"keys": ["K1", "NOPE", "K3"]})
        self.assertEqual((status, env["error"]["code"], env["data"]), (409, "precheck", {"done": ["K1"], "failed": "NOPE"}))
        status, env = self.act(c, "away-review-all", {"keys": ["K1", "K1"]})
        self.assertEqual(status, 400)
        self.repo.set_rules([])
        status, env = self.act(c, "away-review-all", {"keys": ["K1", "K3"]})
        self.assertEqual(env["data"], {"message": "자동 결정 2건을 이대로 두었다", "done": ["K1", "K3"]})


class ModelTests(Base):
    def test_web_actions_model_apply_checks(self):
        c = ctl(self.repo)
        draft = dict(H.DEFAULT_MODELS, implementer="sonnet", verifier="opus")
        other = dict(draft, Explore="sonnet")
        body = {"draft": draft, "expected": H.DEFAULT_MODELS}
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["apply"], "stdout": draft},
                             {"script": "model_config.py", "prefix": ["status"], "stdout": draft}])
        status, env = self.act(c, "model-apply", body)
        self.assertEqual((status, env["data"]["message"]), (200, "적용 완료 · MD 파일 재확인 성공"))
        self.assertIsNotNone(self.repo.calls("model_config.py")[0]["session"])
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["apply"], "exit": 2,
                              "stderr": "다른 세션에서 모델 파일이 바뀌었다. 선택 취소 후 다시 읽는다"}])
        status, env = self.act(c, "model-apply", body)
        self.assertEqual((status, env["error"]["code"]), (409, "refused"))
        self.assertEqual(env["error"]["message"], "적용 실패: 다른 세션에서 모델 파일이 바뀌었다. 선택 취소 후 다시 읽는다")
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["apply"], "stdout": other},
                             {"script": "model_config.py", "prefix": ["status"], "stdout": draft}])
        status, env = self.act(c, "model-apply", body)
        self.assertEqual((status, env["error"]["message"]), (500, "적용 실패: MD 파일 재확인 결과가 선택과 다르다"))
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["apply"], "stdout": draft},
                             {"script": "model_config.py", "prefix": ["status"], "stdout": other}])
        status, env = self.act(c, "model-apply", body)
        self.assertEqual((status, env["error"]["message"]), (500, "적용 실패: MD 파일 재확인 결과가 선택과 다르다"))
        same = dict(draft, verifier="sonnet")
        status, env = self.act(c, "model-apply", {"draft": same, "expected": H.DEFAULT_MODELS})
        self.assertEqual((status, env["error"]["code"]), (409, "precheck"))
        self.assertEqual(env["error"]["message"], "Implementer와 Verifier는 서로 다른 모델이어야 한다")
        self.assertEqual(self.repo.calls(), [])
        status, env = self.act(c, "model-apply", {"draft": dict(draft, Explore="gpt"), "expected": H.DEFAULT_MODELS})
        self.assertEqual(status, 400)

    def test_web_actions_model_constants_match_core(self):
        hooks = str(H.CORE_SRC)
        sys.path.insert(0, hooks)
        try:
            spec = importlib.util.spec_from_file_location("ab_test_model_config", str(H.CORE_SRC / "model_config.py"))
            mc = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mc)
        finally:
            sys.path.remove(hooks)
        self.assertEqual(A.ROLES, tuple(mc.ROLES))
        self.assertEqual(A.MODELS, tuple(mc.MODELS))
        self.assertEqual(A.PRESETS, mc.PRESETS)
        policy = (H.MOD_DIR / "model-policy.ts").read_text(encoding="utf-8")
        for k, label in A.PRESET_LABELS.items():
            self.assertIn(f"{k}: '{label}'", policy)
        c = ctl(self.repo)
        data = c.models()
        self.assertEqual(data["current"], H.DEFAULT_MODELS)
        self.assertEqual(data["runtime_note"], A.RUNTIME_NOTE)
        self.assertTrue(data["can_apply"])
        self.assertIsNone(data["owner_note"])
        self.assertFalse(ctl(self.repo, "read-only").models()["can_apply"])
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["status"], "exit": 2, "stderr": "YAML frontmatter가 없다"}])
        broken = c.models()
        self.assertIsNone(broken["current"])
        self.assertEqual(broken["error"], "모델 설정을 읽을 수 없다. YAML frontmatter가 없다")

    def test_web_actions_effort_unavailable(self):
        c = ctl(self.repo)
        draft = {r: None for r in H.ROLES}
        for rule, reason in (
                ({"exit": 2, "stderr": "usage: model_config.py ... invalid choice: 'effort-status'"},
                 "effort 설정을 읽을 수 없다: usage: model_config.py ... invalid choice: 'effort-status'"),
                ({"exit": 2, "stderr": "메인 체크아웃에서만 effort를 읽고 바꾼다"},
                 "effort 설정을 읽을 수 없다: 메인 체크아웃에서만 effort를 읽고 바꾼다"),
                ({"stdout": {"provider": "claude-code", "support": "maybe"}}, "effort 설정 출력 형식이 다르다"),
                ({"stdout": "not json"}, "effort 설정 출력 형식이 다르다")):
            with self.subTest(reason=reason):
                self.repo.set_rules([dict(rule, script="model_config.py", prefix=["effort-status"])])
                data = c.models()
                self.assertEqual(data["current"], H.DEFAULT_MODELS)
                self.assertEqual(data["effort"]["available"], False)
                self.assertEqual(data["effort"]["reason"], reason)
                self.assertEqual((data["effort"]["roles"], data["effort"]["editable"]), ([], False))
                status, env = self.act(c, "effort-apply", {"draft": draft, "expected": draft})
                self.assertEqual((status, env["error"]["code"]), (409, "precheck"))
                self.assertEqual(env["error"]["message"], f"effort 설정을 바꿀 수 없다: {reason}")
                self.assertNotIn("effort-apply", [a[0] for a in self.repo.argvs("model_config.py")])

    def test_web_actions_effort_status_mapping(self):
        c = ctl(self.repo)
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["effort-status"],
                              "stdout": H.effort_status(effort={"implementer": "high"})}])
        e = c.models()["effort"]
        self.assertEqual([r["role"] for r in e["roles"]], list(H.ROLES))
        self.assertEqual(e["roles"][0], {"role": "implementer", "value": "high", "label": "high"})
        self.assertEqual(e["roles"][1], {"role": "verifier", "value": None, "label": "미설정"})
        self.assertEqual(e["expected"], dict({r: None for r in H.ROLES}, implementer="high"))
        self.assertEqual((e["support_label"], e["editable"], e["provider"], e["levels"]),
                         ("미지원(적용 확인 안 됨)", False, "claude-code", H.LEVELS))
        self.assertEqual(V.SUPPORT_LABELS, {"supported": "지원", "partial": "부분 지원", "unsupported": "미지원",
                                            "unverified": "미지원(적용 확인 안 됨)"})
        for name in ("actions.py", "view.py"):
            src = (H.WEB_DIR / name).read_text(encoding="utf-8")
            self.assertNotRegex(src, r"(?m)^\s*(import|from)\s+\S*capabilities")
            self.assertNotIn("capabilities.json", src)

    def test_web_actions_effort_unverified_not_editable(self):
        c = ctl(self.repo)
        draft = dict({r: None for r in H.ROLES}, implementer="high")
        status, env = self.act(c, "effort-apply", {"draft": draft, "expected": {r: None for r in H.ROLES}})
        self.assertEqual((status, env["error"]["code"]), (409, "precheck"))
        self.assertEqual(env["error"]["message"], "effort 편집: 미지원(적용 확인 안 됨). 바꿀 수 없다")
        self.assertEqual([a[0] for a in self.repo.argvs("model_config.py")], ["effort-status"])

    def test_web_actions_effort_apply_checks(self):
        c = ctl(self.repo)
        before = {r: None for r in H.ROLES}
        draft = dict(before, implementer="high", Explore="low")
        body = {"draft": draft, "expected": before}
        editable_before = H.effort_status(editable=True, support="supported")
        editable_after = H.effort_status(editable=True, support="supported", effort=draft)
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["effort-status"],
                              "responses": [{"stdout": editable_before}, {"stdout": editable_after}]},
                             {"script": "model_config.py", "prefix": ["effort-apply"], "stdout": editable_after}])
        status, env = self.act(c, "effort-apply", body)
        self.assertEqual((status, env["data"]["message"]), (200, "effort 적용 완료 · 다시 읽기 성공"))
        argv = self.repo.argvs("model_config.py")
        self.assertEqual(argv[1], ["effort-apply", json.dumps(draft, ensure_ascii=True, sort_keys=True), "--expected",
                                   json.dumps(before, ensure_ascii=True, sort_keys=True)])
        self.assertEqual(len(argv), 3)
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["effort-status"], "stdout": editable_before},
                             {"script": "model_config.py", "prefix": ["effort-apply"], "stdout": editable_after}])
        status, env = self.act(c, "effort-apply", body)
        self.assertEqual((status, env["error"]["message"]), (500, "적용 실패: 다시 읽은 effort가 선택과 다르다"))
        self.repo.set_rules([{"script": "model_config.py", "prefix": ["effort-status"], "stdout": editable_before},
                             {"script": "model_config.py", "prefix": ["effort-apply"], "exit": 2,
                              "stderr": "다른 세션에서 effort가 바뀌었다"}])
        status, env = self.act(c, "effort-apply", body)
        self.assertEqual((status, env["error"]["code"]), (409, "refused"))
        status, env = self.act(c, "effort-apply", {"draft": dict(before, implementer="ultra"), "expected": before})
        self.assertEqual((status, env["error"]["message"]), (409, "지원하지 않는 effort다: ultra"))


class NormalizeTests(unittest.TestCase):
    def test_web_actions_normalize_masks_secrets(self):
        n = A.normalize_message
        self.assertEqual(n("[sched] 거부: 작업이 없다\n"), "작업이 없다")
        self.assertEqual(n("\x1b[31m빨강\x1b[0m 글\x07\x00"), "빨강 글")
        self.assertEqual(n("줄\n\t탭"), "줄\n\t탭")
        broken = n("한글".encode("cp949"))
        self.assertIn("�", broken)  # undecodable bytes become replacement characters, no exception
        self.assertEqual(n("key sk-abcdefghijklmnop0 and ghp_abcdefghijklmnop12"), "key sk-*** and gh*_***")
        self.assertEqual(n("Authorization: Bearer abc.def"), "Authorization: Bearer ***")
        self.assertEqual(n("token=abc123 password: hunter2"), "token=*** password: ***")
        self.assertEqual(n("세션 S3CRET-x 그리고 C00KIE", ["S3CRET-x", "C00KIE", ""]), "세션 *** 그리고 ***")
        long = n("가" * 700)
        self.assertEqual(long, "가" * 600 + "…")
        self.assertEqual(len(n("x" * 400, limit=300)), 301)
        # same rules as the Mod (order and replacement)
        core = (H.MOD_DIR / "core.ts").read_text(encoding="utf-8")
        for _pattern, replacement in V.SECRETS:
            js = replacement.replace("\\1", "$1").replace("\\2", "$2")
            self.assertIn(f"'{js}'", core)
        self.assertEqual(len(V.SECRETS), 8)

    def test_web_actions_parse_snapshot(self):
        ok, err = A.parse_snapshot(json.dumps(snapshot([])).encode("utf-8-sig"))
        self.assertIsNone(err)
        self.assertEqual(ok["away_log"], [])
        self.assertTrue(A.parse_snapshot(b"{")[1].startswith("스냅샷 JSON이 손상됐다: "))
        self.assertEqual(A.parse_snapshot(b"[]")[1], "스냅샷 형식이 아니다")
        self.assertEqual(A.parse_snapshot(json.dumps(snapshot([], schema_version=2)).encode())[1],
                         "스냅샷 스키마 v2를 이 화면(v1)이 모른다. sched.py와 웹 관제를 같은 버전으로 맞춘다")
        self.assertEqual(A.parse_snapshot(json.dumps(snapshot([], slots=None)).encode())[1], "스냅샷 필수 필드가 없다")
        fixed, _ = A.parse_snapshot(json.dumps(snapshot([], events=None, decisions="x")).encode())
        self.assertEqual((fixed["events"], fixed["decisions"]), ([], []))


class RealCoreTests(unittest.TestCase):
    def test_web_actions_real_core_legacy_accepts_web_by(self):
        with H.TempRepo(core="real") as repo:
            repo.sched("init")
            repo.sched("add", "--id", "T1", "--title", "미리보기 작업", "--criteria", "c", "--paths", "src", "--preview")
            repo.sched("start", "T1", "--pool", "preview", "--agent", "designer")
            page = repo.tmp / "page 한글.html"
            page.write_text("<!doctype html><p>안녕</p>", encoding="utf-8")
            repo.sched("preview", "T1", "--file", str(page))
            repo.sched("decide", "add", "--id", "D1", "--title", "고르기", "--question", "어느 쪽?", "--option", "A: 가",
                       "--option", "B: 나", "--pros", "A: 빠름", "--pros", "B: 단순", "--recommend", "A",
                       "--why", "빠르다")
            c = A.Controller(repo.root, repo.common, "test")
            c.preview_key = "k" * 32
            status, env = c.do_action("approve", {"task": "T1", "version": 1})
            self.assertEqual(status, 200, env)
            status, env = c.do_action("decide-answer", {"decision": "D1", "choice": "B"})
            self.assertEqual(status, 200, env)
            state = json.loads((repo.state_dir / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["tasks"]["T1"]["preview"]["approval"]["by"], "web-test")
            self.assertEqual(state["tasks"]["T1"]["state"], "READY")
            self.assertEqual((state["decisions"]["D1"]["by"], state["decisions"]["D1"]["choice"]), ("web-test", "B"))
            # the view built from the real snapshot shows the answered decision with the web record name
            data = c.view(V.normalize_opts({"tab": "activity"}))
            self.assertIn("결정 D1 → B (web-test)", json.dumps(data["blocks"], ensure_ascii=False))
            owner = c.owner_now()
            # [M1-OWN 미통합] 이식본 Core에는 owner 명령이 없다: 웹은 legacy로 가정하지 않고 "확인 못 함"으로 둔다.
            if owner["known"]:
                self.assertEqual(owner["kind"], "legacy-claude")
            else:
                self.assertEqual(owner["label"], "확인 못 함")
                self.assertTrue(owner["error"])
            # stale approval (already approved) is refused by the precheck from the fresh snapshot, Core state unchanged
            before = (repo.state_dir / "state.json").read_bytes()
            status, env = c.do_action("approve", {"task": "T1", "version": 1})
            self.assertEqual((status, env["error"]["code"]), (409, "precheck"))
            self.assertEqual((repo.state_dir / "state.json").read_bytes(), before)


class ProcessTests(Base):
    def test_web_actions_timeout_kills_child(self):
        c = ctl(self.repo, timeout=1)
        self.repo.set_rules([{"script": "sched.py", "prefix": ["pause"], "sleep": 4}])
        start = time.monotonic()
        status, env = self.act(c, "pause", {})
        self.assertLess(time.monotonic() - start, 3.5)
        self.assertEqual((status, env["error"]["code"]), (504, "timeout"))
        self.assertIn("초 안에 끝나지 않았다. 상태를 새로 읽어 결과를 확인한다", env["error"]["message"])
        time.sleep(4.5)
        self.assertEqual(self.repo.calls(finished=True), [])  # the child never reached the end of its sleep

    def test_web_actions_failed_exit_and_core_missing(self):
        c = ctl(self.repo)
        self.repo.set_rules([{"script": "sched.py", "prefix": ["resume"], "exit": 1, "stderr": "Traceback boom"}])
        status, env = self.act(c, "resume", {})
        self.assertEqual((status, env["error"]["code"], env["error"]["message"]), (500, "failed", "실패(exit 1): Traceback boom"))
        (self.repo.hooks / "sched.py").unlink()
        status, env = self.act(c, "resume", {})
        self.assertEqual((status, env["error"]["message"]), (500, "sched.py를 프로젝트 안(.claude/hooks/)에서 찾지 못했다"))

    def test_web_actions_doc_outside_docs(self):
        c = ctl(self.repo)
        docs = self.repo.root / "docs" / "asterbraid"
        docs.mkdir(parents=True)
        (docs / "x.md").write_text("".join(f"줄 {i}\x07\r\n" for i in range(70)), encoding="utf-8")
        (self.repo.root / "docs" / "other.md").write_text("x", encoding="utf-8")
        (docs / "x.txt").write_text("x", encoding="utf-8")
        (self.repo.root / "secret.md").write_text("x", encoding="utf-8")
        tasks = [task("OK", notes=["docs/asterbraid/x.md"]), task("UP", notes=["docs/asterbraid/../../secret.md"]),
                 task("OT", notes=["docs/other.md"]), task("TX", notes=["docs/asterbraid/x.txt"]),
                 task("NO", notes=["docs/asterbraid/none.md"]), task("NN", notes=[]),
                 task("AB", notes=[str(self.repo.root / "secret.md")])]
        self.repo.write_snapshot(snapshot(tasks))
        doc = c.read_doc("OK")
        self.assertEqual(doc["path"], "docs/asterbraid/x.md")
        self.assertEqual(len(doc["lines"]), 60)
        self.assertEqual((doc["lines"][0], doc["more"]), ("줄 0", 10))
        for tid, msg in (("UP", "docs/asterbraid 밖이거나 .md가 아니라 열지 않는다"), ("OT", "docs/asterbraid 밖이거나"),
                         ("TX", "docs/asterbraid 밖이거나"), ("NO", "문서를 찾지 못했다"), ("NN", "문서를 찾지 못했다"),
                         ("AB", "docs/asterbraid 밖이거나"), ("ZZ", "스냅샷에 작업이 없다")):
            with self.subTest(task=tid):
                with self.assertRaises(A.ActionError) as cm:
                    c.read_doc(tid)
                self.assertEqual((cm.exception.status, cm.exception.code), (404, "not_found"))
                self.assertIn(msg, cm.exception.message)
        with self.assertRaises(A.ActionError) as cm:
            c.read_doc("../x")
        self.assertEqual(cm.exception.status, 400)

    def test_web_actions_comparison_href_check(self):
        c = ctl(self.repo)
        good = decision("D1", kind="ui", comparison={"href": "decision-comparisons/D1-" + "f" * 64 + ".html"})
        bad = decision("D2", kind="ui", comparison={"href": "../../evil.html"})
        other = decision("D3", kind="ui", comparison={"href": "decision-comparisons/D9-" + "f" * 64 + ".html"})
        self.repo.write_snapshot(snapshot([], decisions=[good, bad, other]))
        status, env = c.read_action("comparison", {"decision": "D1"})
        self.assertEqual(status, 200, env)
        self.assertEqual(env["data"]["href"], f"/previews/{'k' * 32}/comparison-view-D1.html")
        self.assertEqual(self.sched_calls(), [["dashboard", "--comparison", "D1"]])
        for did in ("D2", "D3", "D9"):
            self.repo.clear_calls()
            status, env = c.read_action("comparison", {"decision": did})
            self.assertEqual((status, env["error"]["message"]), (404, "등록된 비교 화면이 없다"))
            self.assertEqual(self.sched_calls(), [])
        status, env = c.read_action("dashboard", {})
        self.assertEqual(env["data"]["href"], f"/previews/{'k' * 32}/index.html")
        self.repo.set_rules([{"script": "sched.py", "prefix": ["snapshot"], "exit": 2, "stderr": "[sched] 거부: 잠금"}])
        status, env = c.read_action("refresh", {})
        self.assertEqual((status, env["error"]["message"]), (409, "스냅샷을 만들지 못했다: 잠금"))

    def test_web_actions_snapshot_loading(self):
        c = ctl(self.repo)
        path = self.repo.state_dir / "dashboard.json"
        self.assertTrue(c.load_snapshot())
        self.assertEqual(c.snapshot_meta()["state"], "ok")
        path.write_text("{broken", encoding="utf-8")
        os.utime(str(path), ns=(time.time_ns(), time.time_ns() + 10_000_000))
        self.assertFalse(c.load_snapshot())
        meta = c.snapshot_meta()
        self.assertEqual(meta["state"], "stale")
        self.assertTrue(meta["error"].startswith("스냅샷 JSON이 손상됐다"))
        self.assertIsNotNone(c.snap)  # the previous snapshot is kept
        # a change precheck needs a fresh read: 503 instead of approving from the old snapshot
        status, env = c.do_action("approve", {"task": "T1", "version": 2})
        self.assertEqual((status, env["error"]["code"], env["error"]["message"]), (503, "no_snapshot", "스케줄러 스냅샷이 없다"))
        self.repo.write_snapshot(snapshot([], schema_version=2))
        c.load_snapshot(force=True)
        self.assertIn("스냅샷 스키마 v2를", c.snapshot_meta()["error"])
        self.repo.write_snapshot(snapshot([]))
        c.load_snapshot(force=True)
        self.assertEqual(c.snapshot_meta()["state"], "ok")
        err = self.repo.state_dir / "dashboard.error.json"
        err.write_text(json.dumps({"error": "KeyError: x token=abc"}), encoding="utf-8")
        later = path.stat().st_mtime_ns + 5_000_000_000
        os.utime(str(err), ns=(later, later))
        c.load_snapshot(force=True)
        meta = c.snapshot_meta()
        self.assertEqual(meta["state"], "stale")
        self.assertTrue(meta["error"].startswith("스냅샷 생성 실패: "))
        self.assertIn("token=***", meta["error"])
        # no dashboard.json: one `sched snapshot` call, then missing
        fresh = H.TempRepo()
        self.addCleanup(fresh.cleanup)
        c2 = ctl(fresh)
        c2.load_snapshot()
        c2.load_snapshot()
        self.assertEqual(fresh.argvs("sched.py"), [["snapshot"]])
        self.assertEqual(c2.snapshot_meta()["state"], "missing")
        view = c2.view(V.normalize_opts({}))
        self.assertEqual(view["blocks"][0]["text"], V.MISSING_TEXT)

    def test_web_actions_owner_status(self):
        c = ctl(self.repo)
        agy = dict(H.LEGACY_OWNER, kind="native-agy", epoch=3, id="pc", enforced=True, fence="native-agy:3")
        self.repo.set_rules([{"script": "sched.py", "prefix": ["owner", "status"], "stdout": agy}])
        o = c.owner_now()
        self.assertEqual((o["known"], o["kind"], o["label"], o["epoch"], o["enforced"]),
                         (True, "native-agy", "agy 단독판(실험적)", 3, True))
        self.assertNotIn("fence", o)
        self.assertNotIn("declared", o)
        self.assertIn("agy 단독판(실험적)", c.models()["owner_note"])
        for rule, err in (({"exit": 2, "stderr": "usage: sched.py: error: argument cmd: invalid choice: 'owner'"}, "invalid choice"),
                          ({"stdout": "not json"}, "JSON")):
            c.owner_stale = True
            self.repo.set_rules([dict(rule, script="sched.py", prefix=["owner", "status"])])
            o = c.owner_now()
            self.assertEqual((o["known"], o["kind"], o["label"]), (False, None, "확인 못 함"))
            self.assertIn(err, o["error"])
        # cached until something changes
        self.repo.clear_calls()
        c.owner_now()
        self.assertEqual(self.repo.calls(), [])

    def test_web_actions_child_env(self):
        c = ctl(self.repo)
        env = dict(os.environ, ASTERBRAID_OWNER="native-agy:1", ASTERBRAID_MANAGER_TOKEN="m", ASTERBRAID_VERIFIER_TOKEN="v",
                   ASTERBRAID_USER_SESSION="other")
        saved = dict(os.environ)
        os.environ.update(env)
        try:
            base = A.base_env()
            change = c.child_env(True)
            read = c.child_env(False)
        finally:
            os.environ.clear()
            os.environ.update(saved)
        for k in A.DROP_ENV:
            self.assertNotIn(k, base)
            self.assertNotIn(k, read)
        self.assertEqual(change["ASTERBRAID_USER_SESSION"], SESSION["secret"])
        self.assertEqual({k for k in A.DROP_ENV if k in change}, {"ASTERBRAID_USER_SESSION"})
        self.assertEqual((base["PYTHONUTF8"], base["PYTHONIOENCODING"], base["PYTHONDONTWRITEBYTECODE"]), ("1", "utf-8", "1"))
        self.assertNotIn("ASTERBRAID_USER_SESSION", ctl(self.repo, "test").child_env(True))


if __name__ == "__main__":
    unittest.main()
