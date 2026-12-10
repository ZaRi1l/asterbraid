"""M1-OWN 인수 테스트: 사용자 확인(TTY 확인 코드·사용자 세션)과 사용자 채널 (M1-CORE-DESIGN §5.4·§14)."""

from __future__ import annotations

import json
from unittest import mock

import core_helpers as H
from core_helpers import E


class TestUserProof(H.CoreCase):
    def proof(self, lines=(), stdin_tty=True, stderr_tty=True, code="ABC234", reader=None):
        mod = H.load_hooks_module(self, "sched")
        err = H.FakeTTY(tty=stderr_tty)
        gen = mock.Mock(return_value=code)
        patches = [mock.patch.object(mod, "new_confirm_code", gen),
                   mock.patch.object(mod.sys, "stdin", H.FakeTTY(lines, tty=stdin_tty)),
                   mock.patch.object(mod.sys, "stderr", err)]
        if reader is not None:
            patches.append(mock.patch.object(mod, "read_confirmation", reader))
        with H.in_repo(self):
            for p in patches:
                p.start()
            try:
                try:
                    return mod.obtain_user_proof(self.repo.path, "sched test"), None, err.getvalue(), gen
                except mod.Refused as e:
                    return None, str(e), err.getvalue(), gen
            finally:
                for p in reversed(patches):
                    p.stop()

    def test_core_user_proof_tty_accepts_code(self):
        result, error, err, _ = self.proof(["abc234\n"])
        self.assertEqual(result, "tty", error)
        self.assertIn("ABC234", err)
        self.assertIn("sched test", err)

    def test_core_user_proof_tty_wrong_code(self):
        result, error, _, _ = self.proof(["XXXXXX\n"])
        self.assertIsNone(result)
        self.assertIn(E["USR-2"], error)

    def test_core_user_proof_tty_timeout(self):
        result, error, _, _ = self.proof(reader=mock.Mock(return_value=None))
        self.assertIsNone(result)
        self.assertIn(E["USR-3"], error)

    def test_core_user_proof_requires_tty(self):
        result, error, _, gen = self.proof(["ABC234\n"], stdin_tty=False)
        self.assertIsNone(result)
        self.assertIn(E["USR-1"], error)
        gen.assert_not_called()

    def test_core_user_proof_code_shape(self):
        mod = H.load_hooks_module(self, "sched")
        for _ in range(50):
            code = mod.new_confirm_code()
            self.assertEqual(len(code), 6)
            self.assertTrue(set(code) <= set("ABCDEFGHJKLMNPQRSTUVWXYZ23456789"), code)


class TestUserChannel(H.CoreCase):
    M_CMDS = [("decide", "answer", "D-1", "--choice", "A"), ("approve", "UI", "--by", "user"),
              ("approve", "UI", "--by", "tui"), ("approve", "UI", "--by", "web"), ("revise", "UI", "--feedback", "x"),
              ("decision-policy", "all"), ("away",), ("back",), ("away-review", "UI0", "--keep"),
              ("review-mode", "off"), ("unblock", "B")]

    def setup_targets(self, env=None):
        self.c_preview_awaiting("UI", env=env)
        self.c_preview_awaiting("UI2", env=env)
        self.c_add("B", env=env)
        self.c_ok("block", "B", "--reason", "r", env=env)
        self.c_decision("D-1", env=env)
        self.c_decision("D-2", env=env, kind="ux", recommend="A")

    def check_mode(self, mode):
        secret = H.grant_session(self)
        if mode == "caller-check":
            fence, token = "", H.caller_check_on(self, secret)
            variants = [(None, E["MGR-1"]), (H.owner_env("paseo:7"), E["OWN-2"]),
                        (H.manager_env("", token[::-1]), E["MGR-2"])]
            self.setup_targets()
            hold = None
        else:
            fence, token = H.acquire(self, "native-agy", secret)
            env = H.owner_env(fence)
            variants = [(None, E["OWN-1"]), (H.owner_env("paseo:" + fence.split(":")[1]), E["OWN-2"]),
                        (env, E["MGR-1"]), (H.manager_env(fence, token[::-1]), E["MGR-2"])]
            self.setup_targets(env)
            self.c_submitted("H", env=env, risk="high", profile="standard")
            hold = self.last_submit["hold"]
        menv = H.manager_env(fence, token)
        before = H.state_bytes(self)
        for args in self.M_CMDS:
            for venv, phrase in variants:
                with self.subTest(mode=mode, args=args, env=venv):
                    self.assertIn(phrase, self.c_refused(*args, env=venv))
        s_cmds = [("owner", "release"), ("owner", "token"), ("caller-check", "auto"), ("user-session", "open")]
        if hold:
            s_cmds.append(("decide", "answer", hold, "--choice", "merge"))
        for args in s_cmds:
            with self.subTest(mode=mode, args=args, env="manager"):
                self.assertIn(E["USR-1"], self.c_refused(*args, env=menv))
        self.assertUnchanged(before)
        # 그 모드의 manager(펜스 + manager 토큰)는 사용자 답을 기록한다(D-27)
        self.c_ok("decide", "answer", "D-1", "--choice", "A", env=menv)
        self.c_ok("approve", "UI", "--by", "user", env=menv)
        self.c_ok("revise", "UI2", "--feedback", "x", env=menv)
        self.c_ok("decision-policy", "all", env=menv)
        self.c_ok("decide", "adopt", "D-2", env=menv)
        self.c_ok("away", env=menv)
        self.c_ok("back", env=menv)
        self.c_ok("away-review", "D-2", "--keep", env=menv)
        self.c_ok("review-mode", "off", env=menv)
        self.c_ok("unblock", "B", env=menv)
        self.assertNotIn("proof", self.decision("D-1"))

    def test_core_user_channel_refuses_agent_recorded_answers(self):
        self.check_mode("caller-check")

    def test_core_user_channel_refuses_agent_recorded_answers_native_agy(self):
        self.check_mode("native-agy")

    def test_core_user_channel_records_proof(self):
        secret = H.grant_session(self)
        senv = H.session_env(secret)
        sid = f"session:{H.session_id(self, secret)}"
        self.c_preview_awaiting("UI")
        self.c_preview_awaiting("UI2")
        self.c_decision("D-1")
        fence, _ = H.acquire(self, "native-agy", secret)
        self.c_submitted("H", env=H.owner_env(fence), risk="high", profile="standard")
        hold = self.last_submit["hold"]
        self.c_ok("decide", "comment", hold, "--note", "diff를 보겠다", env=senv)
        self.c_ok("decide", "answer", hold, "--choice", "merge", env=senv)
        self.c_ok("owner", "token", env=senv)
        self.c_ok("caller-check", "on", env=senv)
        self.c_ok("decide", "answer", "D-1", "--choice", "A", env=senv)
        self.c_ok("approve", "UI", env=senv)
        self.c_ok("revise", "UI2", "--feedback", "고친다", env=senv)
        self.c_ok("owner", "release", env=senv)
        st = H.read_state(self)
        d = st["decisions"][hold]
        self.assertEqual(d["proof"], sid)
        self.assertEqual(d["comments"][0]["proof"], sid)
        self.assertEqual([(x["action"], x["proof"]) for x in st["owner_log"]],
                         [("acquire", sid), ("token", sid), ("caller-check", sid), ("release", sid)])
        self.assertNotIn("proof", st["decisions"]["D-1"])
        self.assertNotIn("proof", st["tasks"]["UI"]["preview"]["approval"])
        self.assertNotIn("proof", st["tasks"]["UI2"]["preview"]["feedback"][-1])

    def test_core_user_channel_legacy_unchanged(self):
        self.c_preview_awaiting("UI")
        self.c_decision("D-1")
        self.c_ok("decide", "answer", "D-1", "--choice", "A", "--by", "tui")
        self.c_ok("approve", "UI", "--by", "tui")
        self.c_ok("away")
        self.c_ok("decision-policy", "all")
        st = H.read_state(self)
        self.assertNotIn("proof", st["decisions"]["D-1"])
        self.assertEqual(st["decisions"]["D-1"]["by"], "tui")
        self.assertNotIn("proof", st["tasks"]["UI"]["preview"]["approval"])
        self.assertFalse({"owner", "owner_epoch", "user_sessions", "caller_check", "manager_token_sha256"} & set(st))

    def test_core_delegation_semantics_kept_when_enforced(self):
        secret = H.grant_session(self)
        token = H.caller_check_on(self, secret)
        menv = H.manager_env("", token)
        self.c_preview_awaiting("UI")
        self.c_decision("D-1", kind="ux", recommend="A")
        self.c_decision("D-2", kind="ux", recommend="A", ask_user=True)
        self.c_ok("away", env=menv)
        d = self.c_ok("decide", "adopt", "D-1", env=menv)
        self.assertEqual((d["state"], d["choice"], d["by"]), ("ANSWERED", "A", "away"))
        self.assertIn("--ask-user", self.c_refused("decide", "adopt", "D-2", env=menv))
        self.c_ok("decision-policy", "all", env=menv)
        self.assertEqual(self.c_ok("approve", "UI", "--by", "manager", env=menv)["state"], "READY")

    def test_core_user_session_open_requires_tty(self):
        before = H.state_bytes(self)
        self.assertIn(E["USR-1"], self.c_refused("user-session", "open"))
        self.assertUnchanged(before)
        secret = H.grant_session(self)
        before = H.state_bytes(self)
        self.assertIn(E["USR-5"], self.c_refused("user-session", "open", env=H.session_env(secret)))
        self.assertUnchanged(before)

    def test_core_user_session_lifecycle(self):
        s1 = H.grant_session(self)
        H.caller_check_on(self, s1)
        self.c_preview_awaiting("UI")
        listed = self.c_ok("user-session", "list")["sessions"]
        self.assertEqual(len(listed), 1)
        self.assertEqual(set(listed[0]), {"id", "created", "expires", "closed", "active"})
        self.assertTrue(listed[0]["active"])
        self.assertNotIn(H.sha256(s1), json.dumps(listed))
        s2 = H.grant_session(self)
        sid2 = H.session_id(self, s2)
        self.assertEqual(self.c_ok("user-session", "close", "--id", sid2)["closed"], [sid2])
        self.assertIn(E["USR-4"], self.c_refused("approve", "UI", env=H.session_env(s2)))
        self.assertFalse(next(s for s in self.c_ok("user-session", "list")["sessions"] if s["id"] == sid2)["active"])
        s3 = H.grant_session(self, minutes=-5)
        self.assertIn(E["USR-4"], self.c_refused("approve", "UI", env=H.session_env(s3)))
        self.assertIn("사용자 세션이 없다", self.c_refused("user-session", "close", "--id", "00000000"))
        self.assertEqual(self.state("UI")["state"], "AWAITING_APPROVAL")
        self.c_ok("approve", "UI", env=H.session_env(s1))
        self.assertEqual(self.c_ok("user-session", "close", env=H.session_env(s1))["closed"],
                         [H.session_id(self, s1)])  # 대상 없이: 자기 세션을 닫는다

    def test_core_user_session_limits(self):
        mod = H.load_hooks_module(self, "sched")
        stdin = H.FakeTTY(["ABC234\n"] * 20)

        def open_(*extra):
            with mock.patch.object(mod, "new_confirm_code", return_value="ABC234"):
                return H.run_main(self, mod, "user-session", "open", *extra, stdin=stdin, stderr_tty=True)
        for i in range(4):
            code, out, err = open_()
            self.assertEqual(code, 0, err)
            opened = json.loads(out)
            self.assertEqual(len(opened["session"]), 43)
            self.assertNotIn(opened["session"], H.state_path(self).read_text(encoding="utf-8"))
        code, _, err = open_()
        self.assertEqual(code, 2)
        self.assertIn(E["USR-6"], err)
        for minutes in ("0", "721"):
            code, _, err = open_("--minutes", minutes)
            self.assertEqual(code, 2)
            self.assertIn(E["USR-7"], err)
        self.assertEqual(sum(1 for s in H.read_state(self)["user_sessions"] if s["closed"] is None), 4)

    def test_core_secrets_not_persisted(self):
        secret = H.grant_session(self)
        secrets_seen = [secret]
        fence, token = H.acquire(self, "native-agy", secret)
        secrets_seen.append(token)
        secrets_seen.append(self.c_ok("owner", "token", env=H.session_env(secret))["manager_token"])
        env = H.owner_env(fence)
        wt = self.c_submitted("A", env=env)
        sha = self.repo.git("rev-parse", "HEAD", cwd=wt)
        out = self.c_ok("start", "A", "--pool", "verify", "--agent", "v1", env=env)
        venv = dict(env)
        if "verifier_token" in out:  # M1-EVID 뒤에만 생긴다
            secrets_seen.append(out["verifier_token"])
            venv["ASTERBRAID_VERIFIER_TOKEN"] = out["verifier_token"]
        self.c_ok("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", sha, env=venv)
        self.assertEqual(self.integrate("A", env=env)[:2], (0, "MERGED"))
        self.c_ok("user-session", "close", "--all")
        d = self.repo.path / ".git/claude-auto"
        for name in ("state.json", "dashboard.json", "integration-log.jsonl"):
            data = (d / name).read_bytes()
            for s in secrets_seen:
                with self.subTest(file=name):
                    self.assertNotIn(s.encode("utf-8"), data)
