"""M1-OWN 인수 테스트: owner 종류·펜스·manager 토큰·caller-check·native-agy high hold (M1-CORE-DESIGN §14)."""

from __future__ import annotations

import json
import os
from unittest import mock

import core_helpers as H
from core_helpers import E

# 원본 eb5532f 출력 키 집합(§12.1). 새 키(verifier_token·handoff·hold)는 legacy에서 생기지 않는다.
BRIEF = {"id", "title", "state", "profile", "risk", "paths", "forbid", "deps", "criteria", "branch", "worktree", "head",
         "retries", "reason", "notes", "preview"}
START = BRIEF | {"attempt", "marker"}
START_STAGE = START | {"output"}
START_VERIFY = START | {"verifiers_assigned", "required"}
EVIDENCE = {"id", "state", "valid_pass", "required"}
DECISION = {"id", "title", "question", "kind", "tasks", "options", "recommend", "why", "evidence", "state", "created",
            "choice", "note", "by", "answered_at", "hold", "ask_user"}
STATUS = {"integration_branch", "counts", "slots", "ready_now", "paused", "decisions_open", "decision_policy",
          "anomalies", "warnings", "tasks"}
NEW_STATE_KEYS = {"owner", "owner_epoch", "owner_log", "user_sessions", "caller_check", "manager_token_sha256",
                  "manager_token_issued_at"}


class TestOwnerFence(H.CoreCase):
    def test_core_ab026_default_is_legacy_claude(self):
        st = self.owner_status()
        self.assertEqual((st["kind"], st["epoch"], st["fence"], st["enforced"], st["fence_ok"], st["caller_check"],
                          st["manager_token"], st["declared"]),
                         ("legacy-claude", 0, None, False, True, "auto", False, ""))
        self.c_ready("A")
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))
        self.assertFalse(NEW_STATE_KEYS & set(H.read_state(self)))

    def test_core_ab026_acquire_requires_user_proof(self):
        before = H.state_bytes(self)
        self.assertIn(E["USR-1"], self.c_refused("owner", "acquire", "native-agy"))
        self.assertUnchanged(before)
        self.assertEqual(self.owner_status()["kind"], "legacy-claude")

    def test_core_ab026_input_checks_come_before_proof(self):
        # R-5: 형식 검사(증명 전) → 증명 → 상태 검사
        self.assertIn(E["OWN-8"], self.c_refused("owner", "acquire"))
        self.assertIn(E["OWN-9"], self.c_refused("owner", "acquire", "paseo", "--id", "../x"))
        self.assertIn("종류를 주지 않는다", self.c_refused("owner", "release", "paseo"))
        self.assertIn(E["USR-1"], self.c_refused("owner", "release"))  # owner 없음(E-OWN-7)보다 증명이 먼저

    def test_core_ab026_fence_blocks_non_owner_mutations(self):
        secret = H.grant_session(self)
        self.c_add("A")
        self.c_submitted("B")
        self.c_submitted("C")
        self.c_ok("start", "C", "--pool", "verify", "--agent", "v1")
        self.c_add("D")
        self.c_ok("start", "D", "--pool", "implement", "--agent", "impl")
        wt_d = self.worktree("D", {"src/D/a.py": "D = 1\n"})
        sha_c = self.state("C")["head"]
        note = self.tmp / "note.md"
        note.write_text(H.NOTE, encoding="utf-8")
        fence, _ = H.acquire(self, "native-agy", secret, "--confirm-stopped")  # D는 IMPLEMENTING
        self.assertEqual(fence, "native-agy:1")
        before = H.state_bytes(self)
        attempts = [
            (("add", "--id", "X", "--title", "x", "--criteria", "c", "--paths", "x/"), None),
            (("start", "A", "--pool", "implement", "--agent", "i"), None),
            (("done", "A"), None),
            (("submit", "D"), wt_d),
            (("evidence", "C", "--verifier", "v1", "--verdict", "PASS", "--sha", sha_c), None),
            (("fail", "B", "--reason", "r"), None),
            (("block", "A", "--reason", "r"), None),
            (("recover", "--reset-running"), None),
            (("cleanup",), None),
            (("priority", "A", "5"), None),
            (("handoff", "write", "A", "--file", str(note)), None),
        ]
        for args, cwd in attempts:
            with self.subTest(args=args[0]):
                self.assertIn(E["OWN-1"], self.c_refused(*args, cwd=cwd))
                self.assertUnchanged(before)
        env = H.owner_env(fence)
        self.c_ok("add", "--id", "X", "--title", "x", "--criteria", "c", "--paths", "x/", env=env)
        self.c_ok("start", "A", "--pool", "implement", "--agent", "i", env=env)
        self.c_ok("submit", "D", cwd=wt_d, env=env)
        # M1-EVID(E-EV-6): owner 취득 전(legacy) 배정에는 검증 토큰이 없다 → 펜스 아래에서 다시 배정해 토큰을 받는다
        out = self.c_ok("start", "C", "--pool", "verify", "--agent", "v2", "--replace", "v1", env=env)
        self.c_ok("evidence", "C", "--verifier", "v2", "--verdict", "PASS", "--sha", sha_c, env=H.verifier_env(env, out))
        self.c_ok("fail", "B", "--reason", "r", env=env)
        self.c_ok("priority", "A", "5", env=env)
        self.c_ok("handoff", "write", "A", "--file", str(note), env=env)
        self.c_ok("block", "A", "--reason", "r", env=env)
        self.c_ok("recover", env=env)
        self.c_ok("cleanup", env=env)
        st = self.owner_status()
        self.assertGreaterEqual(st["last_write_at"], st["acquired_at"])

    def test_core_ab026_other_mode_and_old_epoch_refused(self):
        secret = H.grant_session(self)
        H.acquire(self, "native-agy", secret)
        self.c_ok("owner", "release", env=H.session_env(secret))
        fence, _ = H.acquire(self, "native-agy", secret)
        self.assertEqual(fence, "native-agy:3")
        before = H.state_bytes(self)
        for declared in ("paseo:3", "native-agy:1", "NATIVE-AGY:3"):
            with self.subTest(declared=declared):
                err = self.c_refused("add", "--id", "X", "--title", "x", "--criteria", "c", "--paths", "x/",
                                     env=H.owner_env(declared))
                self.assertIn(E["OWN-2"], err)
                self.assertUnchanged(before)
        self.c_add("X", env=H.owner_env(fence))

    def test_core_ab026_declared_other_mode_refused_in_legacy(self):
        before = H.state_bytes(self)
        err = self.c_refused("add", "--id", "X", "--title", "x", "--criteria", "c", "--paths", "x/",
                             env=H.owner_env("native-agy:1"))
        self.assertIn(E["OWN-2"], err)
        self.assertIn("legacy-claude", err)
        self.assertUnchanged(before)

    def test_core_ab026_integrate_is_fenced_without_editing_integrate(self):
        secret = H.grant_session(self)
        self.c_ready("A")
        fence, _ = H.acquire(self, "native-agy", secret)
        integ = self.head()
        code, status, out = self.integrate("A")
        self.assertEqual((code, status), (2, "REJECTED"), out)
        self.assertEqual(self.head(), integ)
        self.assertEqual(self.state("A")["state"], "READY_TO_MERGE")
        self.assertEqual(self.integrate("A", env=H.owner_env(fence))[:2], (0, "MERGED"))

    def test_core_ab026_second_owner_refused(self):
        secret = H.grant_session(self)
        H.acquire(self, "native-agy", secret)
        before = H.state_bytes(self)
        self.assertIn(E["OWN-4"], self.c_refused("owner", "acquire", "paseo", env=H.session_env(secret)))
        self.assertUnchanged(before)

    def test_core_ab026_acquire_refuses_running_unless_confirmed(self):
        secret = H.grant_session(self)
        self.c_add("A")
        self.c_ok("start", "A", "--pool", "implement", "--agent", "impl")
        err = self.c_refused("owner", "acquire", "native-agy", env=H.session_env(secret))
        self.assertIn(E["OWN-5"], err)
        self.assertIn("A", err)
        out = self.c_ok("owner", "acquire", "native-agy", "--confirm-stopped", env=H.session_env(secret))
        self.assertEqual(out["running"], ["A"])
        st = H.read_state(self)
        self.assertEqual(st["owner_log"][-1]["running"], ["A"])
        self.assertEqual(st["owner_log"][-1]["action"], "acquire")
        self.assertEqual(self.state("A")["state"], "IMPLEMENTING")

    def test_core_ab026_owner_change_refused_while_integrating(self):
        secret = H.grant_session(self)
        H.acquire(self, "native-agy", secret)
        lock = self.repo.path / ".git/claude-auto/integrate.lock"
        lock.write_text(f"{os.getpid()} test", encoding="utf-8")
        self.addCleanup(lambda: lock.unlink() if lock.exists() else None)
        before = H.state_bytes(self)
        self.assertIn(E["OWN-6"], self.c_refused("owner", "release", env=H.session_env(secret)))
        self.assertIn(E["OWN-6"], self.c_refused("owner", "acquire", "paseo", env=H.session_env(secret)))
        self.assertUnchanged(before)

    def test_core_ab026_release_returns_to_legacy(self):
        secret = H.grant_session(self)
        self.assertIn(E["OWN-7"], self.c_refused("owner", "release", env=H.session_env(secret)))
        H.acquire(self, "native-agy", secret)
        out = self.c_ok("owner", "release", env=H.session_env(secret))
        self.assertEqual((out["kind"], out["epoch"], out["released"]), ("legacy-claude", 2, "native-agy"))
        st = H.read_state(self)
        self.assertIsNone(st.get("owner"))
        self.assertNotIn("manager_token_sha256", st)
        self.assertEqual(st["owner_log"][-1]["action"], "release")
        self.assertEqual(self.owner_status()["kind"], "legacy-claude")
        self.c_add("X")

    def test_core_ab026_stale_owner_is_not_released_automatically(self):
        secret = H.grant_session(self)
        H.acquire(self, "native-agy", secret)
        first = self.owner_status()
        self.assertEqual(first["kind"], "native-agy")
        self.assertEqual(first["last_write_at"], first["acquired_at"])
        self.assertIn(E["OWN-1"], self.c_refused("recover", "--reset-running"))
        self.assertEqual(self.owner_status(), first)


class TestManagerToken(H.CoreCase):
    def test_core_manager_token_issued_on_acquire(self):
        secret = H.grant_session(self)
        out = self.c_ok("owner", "acquire", "native-agy", "--id", "agy-1", env=H.session_env(secret))
        token = out["manager_token"]
        self.assertEqual(len(token), 43)
        self.assertEqual((out["kind"], out["id"], out["epoch"], out["fence"]), ("native-agy", "agy-1", 1, "native-agy:1"))
        raw = H.state_path(self).read_text(encoding="utf-8")
        self.assertNotIn(token, raw)
        st = json.loads(raw)
        self.assertEqual(st["manager_token_sha256"], H.sha256(token))
        self.assertEqual(st["owner"]["proof"], f"session:{H.session_id(self, secret)}")
        status = self.owner_status()
        self.assertTrue(status["manager_token"])
        self.assertTrue(status["enforced"])
        self.assertNotIn(token, json.dumps(status))

    def test_core_manager_token_reissue_and_release(self):
        secret = H.grant_session(self)
        self.c_preview_awaiting("UI")
        fence, tok1 = H.acquire(self, "native-agy", secret)
        out = self.c_ok("owner", "token", env=H.session_env(secret))
        tok2 = out["manager_token"]
        self.assertNotEqual(tok1, tok2)
        self.assertTrue(out["issued_at"])
        self.assertEqual(H.read_state(self)["owner_log"][-1]["action"], "token")
        self.assertIn(E["MGR-2"], self.c_refused("approve", "UI", env=H.manager_env(fence, tok1)))
        self.assertEqual(self.state("UI")["state"], "AWAITING_APPROVAL")
        self.c_ok("approve", "UI", env=H.manager_env(fence, tok2))
        self.c_ok("owner", "release", env=H.session_env(secret))
        self.assertNotIn("manager_token_sha256", H.read_state(self))
        self.assertIn(E["USR-1"], self.c_refused("owner", "token"))
        self.assertIn(E["MGR-3"], self.c_refused("owner", "token", env=H.session_env(secret)))

    def test_core_user_actions_allowed_in_any_mode(self):
        secret = H.grant_session(self)
        senv = H.session_env(secret)
        for kind in ("native-agy", "paseo"):
            with self.subTest(kind=kind):
                k = "N" if kind == "native-agy" else "P"
                fence, token = H.acquire(self, kind, secret)
                env, menv = H.owner_env(fence), H.manager_env(fence, token)
                for n in range(1, 5):
                    self.c_preview_awaiting(f"UI{n}{k}", env=env)
                self.c_add(f"B{k}", env=env)
                self.c_ok("block", f"B{k}", "--reason", "r", env=env)
                self.c_decision(f"D1{k}", env=env)
                self.c_decision(f"D2{k}", env=env, kind="ux", recommend="A")
                self.c_decision(f"D3{k}", env=env)
                # manager 환경(펜스 + manager 토큰), TTY·세션 없음
                self.c_ok("decide", "comment", f"D1{k}", "--note", "다른 안", env=menv)
                self.c_ok("decide", "answer", f"D1{k}", "--choice", "A", env=menv)
                self.c_ok("approve", f"UI1{k}", "--by", "user", env=menv)
                self.c_ok("revise", f"UI2{k}", "--feedback", "고친다", env=menv)
                self.c_ok("decision-policy", "all", env=menv)
                self.c_ok("approve", f"UI3{k}", "--by", "manager", env=menv)
                self.c_ok("decide", "adopt", f"D2{k}", env=menv)
                self.c_ok("away", env=menv)
                self.c_ok("back", env=menv)
                self.c_ok("away-review", f"UI3{k}", "--keep", env=menv)
                self.c_ok("review-mode", "off", env=menv)
                self.c_ok("unblock", f"B{k}", env=menv)
                d1 = self.decision(f"D1{k}")
                self.assertNotIn("proof", d1)
                self.assertNotIn("proof", d1["comments"][0])
                # 선언 없이 사용자 세션으로
                self.c_ok("decide", "answer", f"D3{k}", "--choice", "B", env=senv)
                self.c_ok("approve", f"UI4{k}", env=senv)
                self.c_ok("review-mode", "deep", env=senv)
                self.assertNotIn("proof", self.decision(f"D3{k}"))
                # P는 누구나, A는 펜스로
                self.c_ok("pause", "--reason", "점검")
                self.c_ok("resume", env=env)
                self.c_ok("priority", f"B{k}", "3", env=env)
                self.c_ok("limit", "implement", "4", env=env)
                self.c_ok("owner", "release", env=senv)

    def test_core_role_without_manager_token_refused(self):
        secret = H.grant_session(self)
        self.c_preview_awaiting("UI")
        self.c_add("B")
        self.c_ok("block", "B", "--reason", "r")
        self.c_decision("D-1")
        fence, token = H.acquire(self, "native-agy", secret)
        env = H.owner_env(fence)
        m_cmds = [("decide", "answer", "D-1", "--choice", "A"), ("approve", "UI"), ("revise", "UI", "--feedback", "x"),
                  ("away",), ("decision-policy", "all"), ("review-mode", "off"), ("unblock", "B")]
        before = H.state_bytes(self)
        for args in m_cmds:
            with self.subTest(args=args, env="fence only"):
                self.assertIn(E["MGR-1"], self.c_refused(*args, env=env))
            with self.subTest(args=args, env="wrong token"):
                self.assertIn(E["MGR-2"], self.c_refused(*args, env=H.manager_env(fence, token[::-1])))
            with self.subTest(args=args, env="token only"):
                self.assertIn(E["OWN-1"], self.c_refused(*args, env=H.manager_env("", token)))
            self.assertUnchanged(before)
        self.c_add("X", env=env)  # A 명령은 펜스로 된다
        self.c_ok("start", "X", "--pool", "implement", "--agent", "impl", env=env)
        wt = self.worktree("X", {"src/X/a.py": "X = 1\n"})
        self.c_ok("submit", "X", cwd=wt, env=env)

    def test_core_general_answer_with_manager_token_high_hold_needs_proof(self):
        secret = H.grant_session(self)
        fence, token = H.acquire(self, "native-agy", secret)
        env, menv = H.owner_env(fence), H.manager_env(fence, token)
        wt = self.c_submitted("H", env=env, risk="high", profile="standard")
        sha = self.repo.git("rev-parse", "HEAD", cwd=wt)
        hold = f"HOLD-{sha[:12]}"
        self.assertEqual(self.last_submit["hold"], hold)
        self.c_decision("D-1", env=env)
        d1 = self.c_ok("decide", "answer", "D-1", "--choice", "A", env=menv)
        self.assertEqual(d1["state"], "ANSWERED")
        self.assertNotIn("proof", self.decision("D-1"))
        before = H.state_bytes(self)
        for args in (("decide", "answer", hold, "--choice", "merge"), ("decide", "comment", hold, "--note", "의견"),
                     ("decide", "cancel", hold)):
            with self.subTest(args=args[1]):
                self.assertIn(E["USR-1"], self.c_refused(*args, env=menv))
                self.assertUnchanged(before)
        self.assertEqual(self.decision(hold)["state"], "OPEN")
        self.c_ok("decide", "answer", hold, "--choice", "merge", env=H.session_env(secret))
        d = self.decision(hold)
        self.assertEqual((d["state"], d["choice"], d["proof"]),
                         ("ANSWERED", "merge", f"session:{H.session_id(self, secret)}"))

    def test_core_guard_write_rejudges_after_preread(self):
        secret = H.grant_session(self)
        self.c_preview_awaiting("UI")
        fence, tok1 = H.acquire(self, "native-agy", secret)
        mod = H.load_hooks_module(self, "sched")
        senv = H.session_env(secret)

        def wrapped(name, action):
            original = getattr(mod, name)

            def fn(a, root, cfg):
                action()
                return original(a, root, cfg)
            return mock.patch.object(mod, name, fn)

        # (a) 사전 읽기 뒤 manager 토큰 재발급 → 옛 토큰은 잠금 안 판정에서 E-MGR-2
        before = H.state_bytes(self)
        with wrapped("cmd_approve", lambda: self.c_ok("owner", "token", env=senv)):
            code, _, err = H.run_main(self, mod, "approve", "UI", env=H.manager_env(fence, tok1))
        self.assertEqual(code, 2, err)
        self.assertIn(E["MGR-2"], err)
        self.assertEqual(self.state("UI")["state"], "AWAITING_APPROVAL")
        self.assertNotEqual(H.state_bytes(self), before)  # owner token만 기록됐다

        # (b) 사전 읽기 뒤 release + acquire(epoch 증가) → 옛 펜스로 add는 E-OWN-2
        def flip_owner():
            self.c_ok("owner", "release", env=senv)
            self.c_ok("owner", "acquire", "native-agy", env=senv)
        with wrapped("cmd_add", flip_owner):
            code, _, err = H.run_main(self, mod, "add", "--id", "Y", "--title", "y", "--criteria", "c",
                                      "--paths", "y/", env=H.owner_env(fence))
        self.assertEqual(code, 2, err)
        self.assertIn(E["OWN-2"], err)
        self.assertNotIn("Y", H.read_state(self)["tasks"])

        # (c) 사전 읽기 뒤 세션이 닫힘 → 세션 증명이 무효(exit 2, 상태 불변)
        other = H.grant_session(self)
        with wrapped("cmd_approve", lambda: self.c_ok("user-session", "close", "--id", H.session_id(self, other))):
            code, _, err = H.run_main(self, mod, "approve", "UI", env=H.session_env(other))
        self.assertEqual(code, 2, err)
        self.assertEqual(self.state("UI")["state"], "AWAITING_APPROVAL")

        # (d) 비 enforced에서 사전 읽기 뒤 caller-check on → 환경 없는 approve는 거부
        self.c_ok("owner", "release", env=senv)
        self.c_ok("caller-check", "auto", env=senv)
        self.assertFalse(self.owner_status()["enforced"])
        with wrapped("cmd_approve", lambda: self.c_ok("caller-check", "on", env=senv)):
            code, _, err = H.run_main(self, mod, "approve", "UI")
        self.assertEqual(code, 2, err)
        self.assertTrue(E["OWN-1"] in err or E["MGR-1"] in err, err)
        self.assertEqual(self.state("UI")["state"], "AWAITING_APPROVAL")

    def test_core_integrate_enforced_paths(self):
        secret = H.grant_session(self)
        # (a) caller-check on, owner 없음: 환경 없이 integrate
        self.c_ready("A")
        H.caller_check_on(self, secret)
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))
        # (b) owner paseo, 펜스만(manager 토큰 없음)
        self.c_ok("caller-check", "auto", env=H.session_env(secret))
        self.c_ready("B")
        fence, _ = H.acquire(self, "paseo", secret)
        self.assertEqual(self.integrate("B", env=H.owner_env(fence))[:2], (0, "MERGED"))
        # (c) owner paseo, 다른 모드 선언
        self.c_ready("C", env=H.owner_env(fence))
        integ = self.head()
        epoch = fence.split(":")[1]
        self.assertEqual(self.integrate("C", env=H.owner_env(f"native-agy:{epoch}"))[:2], (2, "REJECTED"))
        self.assertEqual(self.head(), integ)
        self.assertEqual(self.state("C")["state"], "READY_TO_MERGE")

    def test_core_ab030_engine_guard(self):
        self.c_add("A")
        st = H.read_state(self)
        self.assertEqual(st["engine"], 3)
        st["engine"] = 4
        H.state_path(self).write_text(json.dumps(st), encoding="utf-8")
        self.assertIn("sched sync", self.c_refused("add", "--id", "B", "--title", "b", "--criteria", "c",
                                                   "--paths", "b/"))
        st["engine"] = 3
        H.state_path(self).write_text(json.dumps(st), encoding="utf-8")
        mod = H.load_hooks_module(self, "sched")
        mod.ENGINE = 2  # 옛 엔진 sched
        with self.assertRaises(mod.Refused) as cm:
            with mod.store(self.repo.path):
                pass
        self.assertIn("sched sync", str(cm.exception))

    def test_core_caller_check_command(self):
        secret = H.grant_session(self)
        self.c_preview_awaiting("UI")
        self.c_preview_awaiting("UI2")
        self.c_preview_awaiting("UI3")
        before = H.state_bytes(self)
        self.assertIn(E["USR-1"], self.c_refused("caller-check", "on"))
        self.assertUnchanged(before)
        out = self.c_ok("caller-check", "on", env=H.session_env(secret))
        self.assertEqual((out["caller_check"], out["enforced"]), ("on", True))
        token = out["manager_token"]
        st = H.read_state(self)
        self.assertEqual(st["caller_check"], "on")
        self.assertEqual(st["manager_token_sha256"], H.sha256(token))
        log = st["owner_log"][-1]
        self.assertEqual((log["action"], log["value"], log["proof"]),
                         ("caller-check", "on", f"session:{H.session_id(self, secret)}"))
        err = self.c_refused("approve", "UI")
        self.assertTrue(E["OWN-1"] in err or E["MGR-1"] in err, err)
        self.c_ok("approve", "UI", env=H.manager_env("", token))
        out = self.c_ok("caller-check", "auto", env=H.session_env(secret))
        self.assertEqual((out["caller_check"], out["enforced"]), ("auto", False))
        st = H.read_state(self)
        self.assertNotIn("caller_check", st)
        self.assertNotIn("manager_token_sha256", st)
        self.c_ok("approve", "UI2")
        # 설정 파일의 caller_check는 호출자 확인을 켜지 않는다(R-1). 원본 config()는 모르는 키를 거부한다(F-14).
        cfg = self.repo.path / ".claude/hooks/auto.config.json"
        data = json.loads(cfg.read_text(encoding="utf-8"))
        data["caller_check"] = "on"
        cfg.write_text(json.dumps(data), encoding="utf-8")
        before = H.state_bytes(self)
        self.assertIn("모르는 키: caller_check", self.c_refused("approve", "UI3"))
        self.assertUnchanged(before)
        self.assertNotIn("caller_check", H.read_state(self))


class TestNativeAgyHold(H.CoreCase):
    def test_core_native_agy_high_hold(self):
        secret = H.grant_session(self)
        fence, token = H.acquire(self, "native-agy", secret)
        env, menv = H.owner_env(fence), H.manager_env(fence, token)
        wt = self.c_submitted("H", env=env, risk="high", profile="standard")
        sha = self.repo.git("rev-parse", "HEAD", cwd=wt)
        hold = f"HOLD-{sha[:12]}"
        self.assertEqual(self.last_submit["hold"], hold)
        d = self.decision(hold)
        self.assertEqual((d["state"], d["user_only"], d["hold"], d["ask_user"], d["tasks"], d["recommend"]),
                         ("OPEN", True, "merge", True, ["H"], None))
        self.assertEqual(d["auto_hold"], {"task": "H", "sha": sha, "owner_epoch": 1})
        self.assertEqual([o["key"] for o in d["options"]], ["merge", "rework"])
        self.c_ok("away", env=menv)
        self.assertIn(E["USR-8"], self.c_refused("decide", "adopt", hold, env=menv))
        self.c_ok("decision-policy", "all", env=menv)
        self.assertIn(E["USR-8"], self.c_refused("decide", "adopt", hold, env=menv))
        self.assertIn(E["USR-1"], self.c_refused("decide", "answer", hold, "--choice", "merge", env=menv))
        for v in ("v1", "v2"):
            out = self.c_ok("start", "H", "--pool", "verify", "--agent", v, env=env)
            self.c_ok("evidence", "H", "--verifier", v, "--verdict", "PASS", "--sha", sha, env=H.verifier_env(env, out))
        self.assertEqual(self.state("H")["state"], "READY_TO_MERGE")
        code, status, out = self.integrate("H", env=env)
        self.assertEqual((code, status), (2, "REJECTED"), out)
        self.assertIn(hold, out)
        self.c_ok("decide", "answer", hold, "--choice", "merge", env=H.session_env(secret))
        self.assertEqual(self.decision(hold)["proof"], f"session:{H.session_id(self, secret)}")
        self.assertEqual(self.integrate("H", env=env)[:2], (0, "MERGED"))

    def test_core_native_agy_hold_rework_and_resubmit(self):
        secret = H.grant_session(self)
        fence, _ = H.acquire(self, "native-agy", secret)
        env, senv = H.owner_env(fence), H.session_env(secret)
        wt = self.c_submitted("H", env=env, risk="high", profile="standard")
        hold1 = self.last_submit["hold"]
        self.c_ok("decide", "answer", hold1, "--choice", "rework", env=senv)
        t = self.state("H")
        self.assertEqual((t["state"], t["retries"]), ("RETRY", 1))
        # 새 커밋 재제출 → 새 hold
        self.c_ok("start", "H", "--pool", "implement", "--agent", "impl", env=env)
        self.commit(wt, {"src/H/a.py": "A = 2\n"}, "v2")
        hold2 = self.c_ok("submit", "H", cwd=wt, env=env)["hold"]
        self.assertNotEqual(hold2, hold1)
        self.assertEqual(self.decision(hold2)["state"], "OPEN")
        # 열린 hold가 있는 채로 다른 커밋을 내면 옛 hold는 CANCELLED
        self.c_ok("fail", "H", "--reason", "다시", env=env)
        self.c_ok("start", "H", "--pool", "implement", "--agent", "impl", env=env)
        self.commit(wt, {"src/H/a.py": "A = 3\n"}, "v3")
        hold3 = self.c_ok("submit", "H", cwd=wt, env=env)["hold"]
        self.assertEqual(self.decision(hold2)["state"], "CANCELLED")
        self.assertEqual(self.decision(hold3)["state"], "OPEN")
        # merge로 답한 뒤 같은 SHA 재제출 → 새 hold 없음
        self.c_ok("decide", "answer", hold3, "--choice", "merge", env=senv)
        self.c_ok("fail", "H", "--reason", "같은 커밋", env=env)
        self.c_ok("start", "H", "--pool", "implement", "--agent", "impl", env=env)
        count = len(H.read_state(self)["decisions"])
        out = self.c_ok("submit", "H", cwd=wt, env=env)
        self.assertNotIn("hold", out)
        self.assertEqual(len(H.read_state(self)["decisions"]), count)

    def test_core_native_agy_hold_only_for_high(self):
        secret = H.grant_session(self)
        fence, _ = H.acquire(self, "native-agy", secret)
        self.c_submitted("M", env=H.owner_env(fence), risk="medium")
        self.assertNotIn("hold", self.last_submit)
        self.c_ok("owner", "release", env=H.session_env(secret))
        fence, _ = H.acquire(self, "paseo", secret)
        self.c_submitted("P", env=H.owner_env(fence), risk="high", profile="standard")
        self.assertNotIn("hold", self.last_submit)
        self.c_ok("owner", "release", env=H.session_env(secret))
        self.c_submitted("L", risk="high", profile="standard")  # legacy + high
        self.assertNotIn("hold", self.last_submit)
        self.assertEqual(H.read_state(self)["decisions"], {})

    def test_core_native_agy_hold_opened_on_acquire(self):
        secret = H.grant_session(self)
        wt = self.c_ready("H", risk="high", profile="standard")
        sha = self.repo.git("rev-parse", "HEAD", cwd=wt)
        out = self.c_ok("owner", "acquire", "native-agy", env=H.session_env(secret))
        self.assertEqual(out["holds_opened"], [f"HOLD-{sha[:12]}"])
        self.assertEqual(self.integrate("H", env=H.owner_env(out["fence"]))[:2], (2, "REJECTED"))

    def test_core_user_only_needs_proof_in_every_mode(self):
        secret = H.grant_session(self)
        fence, token = H.acquire(self, "native-agy", secret)
        menv = H.manager_env(fence, token)
        self.c_submitted("H", env=H.owner_env(fence), risk="high", profile="standard")
        hold = self.last_submit["hold"]
        before = H.state_bytes(self)
        replace = ("decide", "add", "NEW", "--title", "t", "--question", "q", "--option", "A: 가", "--option", "B: 나",
                   "--pros", "A: 1", "--pros", "B: 2", "--replaces", hold)
        for args in (("decide", "cancel", hold), ("decide", "comment", hold, "--note", "의견"), replace):
            with self.subTest(args=args[1]):
                self.assertIn(E["USR-1"], self.c_refused(*args, env=menv))
                self.assertUnchanged(before)
        self.c_ok("owner", "release", env=H.session_env(secret))
        self.assertIn(E["USR-1"], self.c_refused("decide", "answer", hold, "--choice", "merge", "--by", "tui"))
        self.assertEqual(self.decision(hold)["state"], "OPEN")


class TestHooklessInvariants(H.CoreCase):
    def test_core_hookless_open_hold_blocks_start_and_merge(self):
        self.c_add("A")
        self.c_decision("D-S", tasks="A", hold="start")
        self.assertIn("사용자 결정 대기", self.c_refused("start", "A", "--pool", "implement", "--agent", "impl"))
        self.c_ready("B")
        self.c_decision("D-M", tasks="B", hold="merge")
        integ = self.head()
        code, status, out = self.integrate("B")
        self.assertEqual((code, status), (2, "REJECTED"), out)
        self.assertIn("D-M", out)
        self.assertEqual(self.head(), integ)

    def test_core_hookless_review_and_preview_gates(self):
        cfg = self.repo.path / ".claude/hooks/auto.config.json"
        data = json.loads(cfg.read_text(encoding="utf-8"))
        data["design_review"] = "off"
        cfg.write_text(json.dumps(data), encoding="utf-8")
        # legacy: 설정 off면 deep 설계도 검토 없이 READY(원본 의미)
        self.c_add("L", needs_design="deep", risk="low")
        self.c_ok("start", "L", "--pool", "design", "--agent", "arch")
        self.assertEqual(self.c_ok("done", "L")["state"], "READY")
        # enforced: 설정 off여도 deep 설계는 검토 PASS 전 구현 시작 거부
        H.caller_check_on(self, H.grant_session(self))
        self.c_add("A", needs_design="deep", risk="low")
        self.c_ok("start", "A", "--pool", "design", "--agent", "arch")
        self.assertEqual(self.c_ok("done", "A")["state"], "PENDING")
        self.c_refused("start", "A", "--pool", "implement", "--agent", "impl")
        self.c_add("UI", paths="ui/", preview=True)
        self.c_refused("start", "UI", "--pool", "implement", "--agent", "impl")


class TestLegacyOutputs(H.CoreCase):
    def test_core_legacy_outputs_unchanged(self):
        self.assertEqual(set(self.c_add("R", needs_research=True)), {"added", "state", "profile"})
        self.assertEqual(set(self.c_ok("start", "R", "--pool", "research", "--agent", "r")), START_STAGE)
        self.c_add("A")
        self.assertEqual(set(self.c_ok("start", "A", "--pool", "implement", "--agent", "impl")), START)
        wt = self.worktree("A", {"src/A/a.py": "A = 1\n"})
        self.assertEqual(set(self.c_ok("submit", "A", cwd=wt)), BRIEF)
        self.assertEqual(set(self.c_ok("start", "A", "--pool", "verify", "--agent", "v1")), START_VERIFY)
        sha = self.repo.git("rev-parse", "HEAD", cwd=wt)
        self.assertEqual(set(self.c_ok("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", sha)), EVIDENCE)
        self.c_preview_awaiting("UI")
        self.assertEqual(set(self.c_ok("approve", "UI")), BRIEF)
        self.c_decision("D-1")
        self.assertEqual(set(self.c_ok("decide", "answer", "D-1", "--choice", "A")), DECISION)
        self.assertEqual(set(self.c_ok("status", "--json")), STATUS)
        self.assertFalse(NEW_STATE_KEYS & set(H.read_state(self)))
