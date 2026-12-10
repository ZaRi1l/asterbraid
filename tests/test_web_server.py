"""W-SERVER server.py: CLI, lifecycle, HTTP, auth, Host/Origin/CSRF, previews (W-DESIGN §5.1~§5.4, §6, §9, §14).

Every server is started by the test itself on port 0 and stopped in ``finally``/``with``: child processes through their
own Popen handle (terminate → wait → kill), in-process servers through ``request_stop``. Core is a fake sched in a
temporary repository outside this checkout; TTY and the user-session opener are swapped in-process by name.
"""

from __future__ import annotations

import io
import json
import os
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import web_helpers as H
from web_helpers import decision, snapshot, task, version

S = H.load("server")
A = H.load("actions")

SECRET = "S3CRET-user-session-value-0123456789"
SESSION_OK = {"id": "a1b2c3d4", "session": SECRET, "expires": "2099-01-01T00:00:00Z"}


def snap_with_preview(repo):
    f = repo.add_preview("T1", 1)
    t = task("T1", "AWAITING_APPROVAL", preview={"required": True, "versions": [version(1, sha="ab" * 32, file=str(f))],
                                               "approved": None, "feedback": []})
    return snapshot([t, task("B1", "BLOCKED")], decisions=[decision("D1")])


def sessions(*attempts):
    """A fake ``open_user_session`` returning the given SessionAttempts in order; counts calls."""
    calls = []

    def fake(root, minutes):
        calls.append(minutes)
        return attempts[min(len(calls) - 1, len(attempts) - 1)]

    return fake, calls


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = H.TempRepo()
        self.addCleanup(self.repo.cleanup)
        self.repo.write_snapshot(snap_with_preview(self.repo))
        self.static = H.static_dir(self.repo.tmp)

    def argv(self, *extra, max_seconds=30):
        return ["--project", str(self.repo.root), "--port", "0", "--max-seconds", str(max_seconds), *extra]

    def inproc(self, *extra, tty=False, opener=None, **kw):
        patches = [mock.patch.object(S, "stdio_is_tty", lambda: tty)]
        if opener is not None:
            patches.append(mock.patch.object(S, "open_user_session", opener))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        srv = H.InProcess(S, self.argv(*extra, **kw), static=self.static)
        self.addCleanup(srv.stop)
        return srv

    def write_server(self, **kw):
        fake, calls = sessions(S.SessionAttempt(SESSION_OK, 0, None))
        return self.inproc(tty=True, opener=fake, **kw), calls

    def change_calls(self):
        return [c for c in self.repo.calls("sched.py") if c["argv"][:2] not in (["owner", "status"], ["snapshot"])
                and c["argv"][:1] != ["user-session"]]


class StartupTests(Base):
    def test_web_server_binds_loopback_only(self):
        with H.Spawned(self.argv("--test-mode")) as sp:
            info = sp.wait_start()
            self.assertGreater(info["port"], 0)
            self.assertTrue(info["login_url"].startswith(f"http://127.0.0.1:{info['port']}/login?t="))
            self.assertEqual((info["mode"], info["by"]), ("test", "web-test"))
            self.assertEqual(os.path.normcase(info["root"]), os.path.normcase(str(self.repo.root)))
            r = H.request(info["port"], "GET", "/static/app.js")
            self.assertIn(r.status, (200, 404))  # served from the real static dir; only the socket matters here
        srv = self.inproc("--test-mode")
        self.assertEqual(srv.app.httpd.server_address[0], "127.0.0.1")
        self.assertEqual(S.HOST, "127.0.0.1")
        out = srv.out.getvalue().splitlines()
        self.assertTrue(out[0].startswith("ASTERBRAID-WEB {"))
        self.assertEqual(out[1], f"[web] 웹 관제: {self.repo.root}")
        self.assertTrue(out[2].startswith("[web] 접속 주소(한 번만 쓸 수 있다): http://127.0.0.1:"))
        self.assertEqual(out[3], "[web] 모드: 테스트 모드(기록 이름 web-test)")
        self.assertEqual(out[4], "[web] 자동 종료: 30s 뒤 또는 30m00s 동안 요청이 없을 때. 끄려면 Ctrl+C")
        src = (H.WEB_DIR / "server.py").read_text(encoding="utf-8")
        self.assertNotIn("0.0.0.0", src)
        self.assertNotRegex(src, r"environ\.get\(\s*['\"]ASTERBRAID_WEB")

    def test_web_server_option_bounds(self):
        bad = [["--port", "80"], ["--port", "70000"], ["--max-seconds", "0"], ["--max-seconds", "43201"],
               ["--idle-seconds", "0"], ["--read-only", "--test-mode"], ["--project", str(self.repo.tmp / "없음")],
               ["--project", str(self.repo.tmp)], ["--bogus"]]
        for extra in bad:
            with self.subTest(extra=extra):
                err = io.StringIO()
                code = S.run(["--project", str(self.repo.root), *extra], out=io.StringIO(), err=err)
                self.assertEqual(code, 2)
                self.assertTrue(err.getvalue().startswith("[web] 시작 거부:"), err.getvalue())
        (self.repo.hooks / "sched.py").unlink()
        err = io.StringIO()
        self.assertEqual(S.run(["--project", str(self.repo.root), "--read-only"], out=io.StringIO(), err=err), 2)
        self.assertIn("sched.py를 프로젝트 안(.claude/hooks/)에서 찾지 못했다", err.getvalue())
        with H.Spawned(["--project", str(self.repo.root), "--port", "80"]) as sp:
            self.assertEqual(sp.wait(30), 2)
        time.sleep(0.2)
        self.assertTrue(any(x.startswith("[web] 시작 거부:") for x in sp.stderr_lines), sp.stderr_lines)

    def test_web_server_non_tty_read_only(self):
        with H.Spawned(self.argv()) as sp:
            info = sp.wait_start()
            self.assertEqual((info["mode"], info["by"]), ("read-only", None))
            c = sp.client()
            self.assertEqual(c.session["mode"], "read-only")
            self.assertTrue(c.session["read_only_reason"].startswith("대화형 터미널에서 띄운 서버가 아니다"))
            if os.name == "nt":
                self.assertTrue(c.session["read_only_reason"].endswith(S.WINDOWS_HINT))
            r = c.post("/api/actions/approve", {"task": "T1", "version": 1})
            self.assertEqual((r.status, r.json["error"]["code"]), (403, "read_only"))
            r = c.post("/api/actions/pause", {})
            self.assertEqual(r.status, 403)
            self.assertEqual(c.get("/api/view?tab=decisions").status, 200)
        argvs = self.repo.argvs("sched.py")
        self.assertTrue(argvs)
        self.assertTrue(all(a[:2] == ["owner", "status"] or a == ["snapshot"] for a in argvs), argvs)

    def test_web_server_read_only_flag_skips_session(self):
        fake, calls = sessions(S.SessionAttempt(SESSION_OK, 0, None))
        srv = self.inproc("--read-only", tty=True, opener=fake)
        self.assertEqual(calls, [])
        c = srv.client()
        self.assertEqual((c.session["mode"], c.session["read_only_reason"]), ("read-only", "--read-only 옵션"))
        self.assertIn("새 접속 주소는 Enter", srv.out.getvalue())

    def test_web_server_session_env_only_for_changes(self):
        leaked = {"ASTERBRAID_OWNER": "native-agy:2", "ASTERBRAID_MANAGER_TOKEN": "MGR-token-x",
                  "ASTERBRAID_VERIFIER_TOKEN": "VER-token-x", "ASTERBRAID_USER_SESSION": "OTHER-session"}
        with mock.patch.dict(os.environ, leaked):
            srv, calls = self.write_server()
            self.assertEqual(calls, [30 // 60 + 1])  # ceil(30 s / 60)
            c = srv.client()
            self.assertEqual((c.session["mode"], c.session["by"], c.session["session_id"]), ("write", "web", "a1b2c3d4"))
            self.assertEqual(c.session["session_expires"], "2099-01-01T00:00:00Z")
            self.assertEqual(c.post("/api/actions/approve", {"task": "T1", "version": 1}).status, 200)
            self.assertEqual(c.post("/api/actions/pause", {}).status, 200)
            self.assertEqual(c.post("/api/refresh", {}).status, 200)
            c.get("/api/models")
            srv.stop()
        records = self.repo.calls()
        change = [r for r in records if r["argv"][:1] in (["approve"], ["pause"])]
        self.assertEqual(len(change), 2)
        for r in change:
            self.assertEqual(r["session"], SECRET)
        for r in records:
            if r not in change:
                self.assertIsNone(r["session"], r["argv"])
            self.assertIsNone(r["owner"])
            self.assertIsNone(r["manager_token"])
            self.assertIsNone(r["verifier_token"])
        self.assertNotIn(SECRET, os.environ.get("ASTERBRAID_USER_SESSION", ""))

    def test_web_server_session_open_retries(self):
        code_err = "[sched] 거부: 확인 코드가 맞지 않다. 기록하지 않았다"
        cases = [
            ((S.SessionAttempt(None, 2, code_err), S.SessionAttempt(None, 2, code_err), S.SessionAttempt(SESSION_OK, 0, None)),
             "write", None, 3),
            ((S.SessionAttempt(None, 2, code_err),), "read-only", "사용자 세션을 열지 못했다: 확인 코드가 맞지 않다. 기록하지 않았다", 3),
            ((S.SessionAttempt(None, 2, "usage: sched.py: error: argument cmd: invalid choice: 'user-session'"),),
             "read-only", S.NO_USER_SESSION, 1),
            ((S.SessionAttempt(None, 2, "[sched] 거부: 열린 사용자 세션이 4개다"),), "read-only",
             "사용자 세션을 열지 못했다: 열린 사용자 세션이 4개다", 1),
            ((S.SessionAttempt(None, 2, None),), "read-only", None, 3),  # real opener: stderr went to the terminal
        ]
        for attempts, mode, reason, n in cases:
            with self.subTest(mode=mode, reason=reason, n=n):
                fake, calls = sessions(*attempts)
                args = S.parse_args(["--project", str(self.repo.root)])
                err = io.StringIO()
                with mock.patch.object(S, "stdio_is_tty", lambda: True), mock.patch.object(S, "open_user_session", fake):
                    got_mode, got_reason, session = S.establish_mode(args, self.repo.root, self.repo.common, err)
                self.assertEqual(len(calls), n)
                self.assertEqual(got_mode, mode)
                if reason is not None:
                    self.assertEqual(got_reason, reason)
                if mode == "write":
                    self.assertEqual(session, {"id": "a1b2c3d4", "secret": SECRET, "expires": "2099-01-01T00:00:00Z"})
                    self.assertEqual(err.getvalue().count("다시 시도한다"), 2)
                else:
                    self.assertIsNone(session)
        self.assertEqual(S.parse_args([]).max_seconds, 28800)
        self.assertEqual(S.parse_args([]).idle_seconds, 1800)

    def test_web_server_real_opener_detects_missing_command(self):
        self.repo.set_rules([{"script": "sched.py", "prefix": ["user-session", "list"], "exit": 2,
                              "stderr": "usage: sched.py [-h]\nsched.py: error: argument cmd: invalid choice: 'user-session'"}])
        got = S.open_user_session(self.repo.root, 30)
        self.assertIsNone(got.info)
        self.assertIn("invalid choice", got.stderr)
        self.assertEqual(self.repo.argvs("sched.py"), [["user-session", "list"]])  # never prompted
        self.assertTrue(S.valid_session(SESSION_OK))
        for bad in ({"id": "xyz", "session": "s", "expires": "e"}, dict(SESSION_OK, session=""), {"id": "a1b2c3d4"}, []):
            self.assertFalse(S.valid_session(bad))

    def test_web_server_session_lost_goes_read_only(self):
        srv, _ = self.write_server()
        self.repo.set_rules([{"script": "sched.py", "prefix": ["pause"], "exit": 2,
                              "stderr": "[sched] 거부: 사용자 세션이 없거나 닫혔거나 만료됐다. 웹 관제를 다시 열거나 터미널에서 직접 실행한다\n"}])
        c = srv.client()
        r = c.post("/api/actions/pause", {})
        self.assertEqual((r.status, r.json["error"]["code"]), (409, "refused"))
        s = c.get("/api/session").json["data"]
        self.assertEqual((s["mode"], s["read_only_reason"], s["by"]), ("read-only", A.SESSION_LOST_REASON, None))
        self.repo.clear_calls()
        r = c.post("/api/actions/resume", {})
        self.assertEqual((r.status, r.json["error"]["code"]), (403, "read_only"))
        self.assertEqual(self.change_calls(), [])
        view = c.get("/api/view?tab=commands").json["data"]
        self.assertEqual(view["server"]["mode"], "read-only")

    def test_web_server_session_expiry_goes_read_only(self):
        fake, _ = sessions(S.SessionAttempt(dict(SESSION_OK, expires="2000-01-01T00:00:00Z"), 0, None))
        srv = self.inproc(tty=True, opener=fake)
        c = srv.client()
        self.assertEqual(c.get("/api/view").json["data"]["server"]["mode"], "read-only")
        self.assertEqual(c.post("/api/actions/pause", {}).status, 403)

    def test_web_server_closes_session_on_stop(self):
        srv, _ = self.write_server()
        srv.client().get("/api/view")
        srv.stop()
        closes = [a for a in self.repo.argvs("sched.py") if a[:1] == ["user-session"]]
        self.assertEqual(closes, [["user-session", "close", "--id", "a1b2c3d4"]])
        self.assertIn("[web] 종료: 테스트 종료", srv.out.getvalue())
        self.repo.set_rules([{"script": "sched.py", "prefix": ["user-session", "close"], "exit": 2,
                              "stderr": f"[sched] 거부: 세션 {SECRET} 없음"}])
        srv2, _ = self.write_server()
        srv2.stop()
        self.assertIn("[web] 경고: 사용자 세션을 닫지 못했다: 세션 *** 없음", srv2.err.getvalue())
        self.assertNotIn(SECRET, srv2.err.getvalue())

    def test_web_server_test_mode_conditions(self):
        self.assertTrue(S.test_mode_allowed(self.repo.root, self.repo.common))
        fake, calls = sessions(S.SessionAttempt(SESSION_OK, 0, None))
        srv = self.inproc("--test-mode", tty=True, opener=fake)
        c = srv.client()
        self.assertEqual((c.session["mode"], c.session["by"]), ("test", "web-test"))
        self.assertEqual(calls, [])
        srv.stop()
        other = Path(tempfile.mkdtemp(prefix="ab web other ")).resolve()
        self.addCleanup(lambda: H.shutil.rmtree(str(other), ignore_errors=True))
        with mock.patch("tempfile.gettempdir", lambda: str(other)):
            self.assertFalse(S.test_mode_allowed(self.repo.root, self.repo.common))
            err = io.StringIO()
            self.assertEqual(S.run(self.argv("--test-mode"), out=io.StringIO(), err=err), 2)
            self.assertIn("[web] 시작 거부: 테스트 모드는 시스템 임시 폴더 안의 저장소에서만 켠다", err.getvalue())
            # worktree inside the swapped temp folder, git common folder outside it
            wt = other / "wt 한글"
            H.git(self.repo.root, "worktree", "add", "-q", "--detach", str(wt))
            self.assertFalse(S.test_mode_allowed(wt, self.repo.common))
            err = io.StringIO()
            self.assertEqual(S.run(["--project", str(wt), "--test-mode", "--port", "0"], out=io.StringIO(), err=err), 2)
            self.assertIn("테스트 모드는 시스템 임시 폴더 안의 저장소에서만 켠다", err.getvalue())
        H.git(self.repo.root, "worktree", "remove", "--force", str(wt))
        with H.Spawned(self.argv("--test-mode")) as sp:
            self.assertEqual(sp.wait_start()["mode"], "test")
        # the real dev checkout is never a test-mode project
        self.assertFalse(S.test_mode_allowed(H.ROOT, H.dev_state_dir().parent))


class HttpTests(Base):
    def test_web_server_rejects_bad_host(self):
        srv = self.inproc("--test-mode")
        p = srv.port
        for host in ("evil.example:%d" % p, "127.0.0.1:%d" % (p + 1 if p < 65535 else p - 1), None, "127.0.0.1", "[::1]:%d" % p):
            for path in ("/static/app.js", "/", "/api/view", f"/login?t={srv.app.launch_token}"):
                with self.subTest(host=host, path=path):
                    r = H.request(p, "GET", path, host=host)
                    self.assertEqual((r.status, r.json["error"]["code"]), (403, "host"))
        self.assertTrue(srv.app.launch_token)  # the login with a bad Host did not burn the token

    def test_web_server_accepts_localhost_host(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        p = srv.port
        for host in (f"localhost:{p}", f"LOCALHOST:{p}"):
            r = H.request(p, "GET", "/api/view", headers={"Cookie": c.cookie}, host=host)
            self.assertEqual(r.status, 200)
            r = H.request(p, "POST", "/api/actions/pause", body={}, host=host,
                          headers={"Cookie": c.cookie, "Origin": f"http://{host.lower()}", "X-AsterBraid-CSRF": c.csrf,
                                   "Content-Type": "application/json"})
            self.assertEqual(r.status, 200, r.body)

    def test_web_server_requires_cookie(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        for path in ("/api/view", "/api/session", "/api/models", "/api/doc?task=T1"):
            for cookie in (None, f"ab_web_{srv.port}=wrong", f"ab_web_{srv.port + 1}={c.cookie.split('=', 1)[1]}", "garbage\x7f"):
                with self.subTest(path=path, cookie=cookie):
                    r = H.request(srv.port, "GET", path, headers={"Cookie": cookie})
                    self.assertEqual((r.status, r.json["error"]["code"]), (401, "auth"))
        r = H.request(srv.port, "GET", "/api/view")
        self.assertEqual(r.json["error"]["message"], "접속이 끊겼다. 서버를 다시 띄운다")
        self.assertEqual(c.get("/api/view").status, 200)

    def test_web_server_login_token_single_use(self):
        srv = self.inproc("--test-mode")
        token = srv.app.launch_token
        r = H.request(srv.port, "GET", f"/login?t={token}")
        self.assertEqual((r.status, r.header("Location")), (303, "/"))
        cookie = r.header("Set-Cookie")
        self.assertRegex(cookie, rf"^ab_web_{srv.port}=[A-Za-z0-9_-]{{43}}; Path=/; HttpOnly; SameSite=Strict$")
        self.assertNotIn("Max-Age", cookie)
        self.assertNotIn("Expires", cookie)
        again = H.request(srv.port, "GET", f"/login?t={token}")
        self.assertEqual(again.status, 403)
        self.assertEqual(again.header("Content-Type"), "text/plain; charset=utf-8")
        self.assertEqual(again.body.decode("utf-8"), "접속 주소가 맞지 않거나 이미 쓰였다. 서버를 다시 띄운다")
        self.assertEqual(H.request(srv.port, "GET", "/login?t=wrong").status, 403)
        self.assertEqual(H.request(srv.port, "GET", "/login").status, 403)
        # Enter on the terminal: a new single-use address replaces the unused one
        url = srv.app.new_launch_token()
        old = srv.app.launch_token
        newer = srv.app.new_launch_token()
        self.assertEqual(H.request(srv.port, "GET", f"/login?t={old}").status, 403)
        self.assertEqual(H.request(srv.port, "GET", newer.split(str(srv.port), 1)[1]).status, 303)
        self.assertNotEqual(url, newer)

    def test_web_server_stdin_enter_prints_new_address(self):
        with mock.patch.object(S, "stdio_is_tty", lambda: True), mock.patch.object(S, "open_user_session",
                                                                                   sessions(S.SessionAttempt(SESSION_OK, 0, None))[0]):
            srv = H.InProcess(S, self.argv(), static=self.static, stdin_text="\n\n")
            try:
                deadline = time.monotonic() + 10
                while srv.out.getvalue().count("[web] 새 접속 주소") < 2 and time.monotonic() < deadline:
                    time.sleep(0.05)
                lines = [x for x in srv.out.getvalue().splitlines() if x.startswith("[web] 새 접속 주소(한 번만 쓸 수 있다): ")]
                self.assertEqual(len(lines), 2)
                self.assertEqual(H.request(srv.port, "GET", lines[-1].split(str(srv.port), 1)[1]).status, 303)
            finally:
                srv.stop()

    def post_raw(self, srv, c, path, body, **headers):
        h = {"Cookie": c.cookie, "Origin": f"http://127.0.0.1:{srv.port}", "X-AsterBraid-CSRF": c.csrf,
             "Content-Type": "application/json"}
        h.update(headers)
        return H.request(srv.port, "POST", path, body=body, headers=h)

    def test_web_server_rejects_bad_origin(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        self.repo.clear_calls()
        for origin in (None, "http://evil", "null", f"http://localhost:{srv.port}", f"https://127.0.0.1:{srv.port}"):
            with self.subTest(origin=origin):
                r = self.post_raw(srv, c, "/api/actions/pause", b"{}", Origin=origin)
                self.assertEqual((r.status, r.json["error"]["code"]), (403, "origin"))
        self.assertEqual(self.change_calls(), [])

    def test_web_server_rejects_missing_csrf(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        self.repo.clear_calls()
        for value in (None, "", "wrong", c.csrf + "x"):
            r = self.post_raw(srv, c, "/api/actions/pause", b"{}", **{"X-AsterBraid-CSRF": value})
            self.assertEqual((r.status, r.json["error"]["code"]), (403, "csrf"))
        for path in ("/api/refresh", "/api/shutdown"):
            r = self.post_raw(srv, c, path, b"{}", **{"X-AsterBraid-CSRF": None})
            self.assertEqual(r.status, 403)
        self.assertEqual(self.repo.calls(), [])

    def test_web_server_rejects_bad_bodies(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        self.repo.clear_calls()
        cases = [
            (b"{}", {"Content-Type": "text/plain"}, 415, "content_type"),
            (b"{}", {"Content-Type": "application/json; charset=latin-1"}, 415, "content_type"),
            (b"{" + b" " * 65535 + b"}", {}, 413, "too_large"),
            (b"{", {}, 400, "invalid"),
            (b"\xff\xfe{}", {}, 400, "invalid"),
            (json.dumps({"task": "T1", "version": 1, "x": 1}).encode(), {}, 400, "invalid"),
            (json.dumps({"task": "T1", "version": 1, "by": "user"}).encode(), {}, 400, "invalid"),
            (json.dumps({"task": "T1", "version": 1, "sha": "0000"}).encode(), {}, 400, "invalid"),
        ]
        for body, headers, status, code in cases:
            with self.subTest(status=status, size=len(body)):
                r = self.post_raw(srv, c, "/api/actions/approve", body, **headers)
                self.assertEqual((r.status, r.json["error"]["code"]), (status, code))
        r = self.post_raw(srv, c, "/api/actions/approve", b"{}", **{"Content-Type": "application/json; charset=UTF-8"})
        self.assertEqual(r.status, 400)  # accepted content type, then the schema says what is missing
        self.assertEqual(self.repo.calls(), [])
        self.assertEqual(self.post_raw(srv, c, "/api/actions/nope", b"{}").status, 404)
        self.assertEqual(self.post_raw(srv, c, "/api/shutdown", b'{"x": 1}').status, 400)
        # a request with no Content-Length at all
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        try:
            conn.putrequest("POST", "/api/actions/pause", skip_host=True)
            for k, v in (("Host", f"127.0.0.1:{srv.port}"), ("Cookie", c.cookie), ("Origin", f"http://127.0.0.1:{srv.port}"),
                         ("X-AsterBraid-CSRF", c.csrf), ("Content-Type", "application/json")):
                conn.putheader(k, v)
            conn.endheaders()
            r = conn.getresponse()
            self.assertEqual(r.status, 413)
        finally:
            conn.close()

    def test_web_server_no_cors(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        for method, path in (("OPTIONS", "/api/actions/approve"), ("PUT", "/api/view"), ("DELETE", "/api/view"),
                             ("GET", "/api/actions/approve"), ("POST", "/api/view"), ("HEAD", "/")):
            with self.subTest(method=method, path=path):
                r = H.request(srv.port, method, path, headers={"Cookie": c.cookie, "Origin": "http://evil",
                                                               "Access-Control-Request-Method": "POST"})
                self.assertEqual(r.status, 405)
                self.assertFalse([k for k, _ in r.headers if k.lower().startswith("access-control-")])

    def test_web_server_busy_lock(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        self.repo.set_rules([{"script": "sched.py", "prefix": ["pause"], "sleep": 2}])
        first = {}
        t = threading.Thread(target=lambda: first.update(r=c.post("/api/actions/pause", {})))
        t.start()
        deadline = time.monotonic() + 10
        while not [x for x in self.repo.argvs() if x[:1] == ["pause"]] and time.monotonic() < deadline:
            time.sleep(0.05)
        r = c.post("/api/actions/resume", {})
        self.assertEqual((r.status, r.json["error"]["code"]), (409, "busy"))
        self.assertEqual(r.json["error"]["message"], "다른 요청을 처리하는 중이다. 끝난 뒤 다시 누른다")
        t.join(30)
        self.assertEqual(first["r"].status, 200)
        self.assertNotIn(["resume"], self.repo.argvs())

    def test_web_server_security_headers(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        common = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                  "X-Frame-Options": "DENY"}
        csp = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
               "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        for path, ctype, app in (("/", "text/html; charset=utf-8", True), ("/static/app.js", "text/javascript; charset=utf-8", True),
                                 ("/api/view", "application/json; charset=utf-8", False)):
            r = c.get(path)
            self.assertEqual(r.status, 200)
            for k, v in common.items():
                self.assertEqual(r.header(k), v, (path, k))
            self.assertEqual(r.header("Content-Type"), ctype)
            self.assertEqual(r.header("Content-Length"), str(len(r.body)))
            self.assertEqual(r.header("Content-Security-Policy"), csp if app else None)
        env = c.get("/api/view").json
        self.assertTrue(env["ok"])
        self.assertEqual(set(env["data"]), {"now", "server", "snapshot", "owner", "tabs", "view", "header", "blocks"})
        bad = c.get("/api/doc?task=../x").json
        self.assertEqual(set(bad), {"ok", "error", "data"})
        self.assertEqual((bad["ok"], bad["error"]["code"]), (False, "invalid"))

    def test_web_server_preview_sandboxed(self):
        srv = self.inproc("--test-mode")
        key = srv.app.preview_key
        self.assertRegex(key, r"^[0-9a-f]{32}$")
        raw = (self.repo.previews / "T1" / "v1.html").read_bytes()
        r = H.request(srv.port, "GET", f"/previews/{key}/T1/v1.html")  # no cookie
        self.assertEqual(r.status, 200)
        self.assertEqual(r.body, raw)
        self.assertEqual(r.header("Content-Security-Policy"), "sandbox allow-scripts")
        self.assertEqual(r.header("Content-Type"), "text/html; charset=utf-8")
        self.assertIsNone(r.header("X-Frame-Options"))
        self.assertEqual((r.header("Referrer-Policy"), r.header("Cache-Control")), ("no-referrer", "no-store"))
        # the decisions tab links to this exact path
        view = srv.client().get("/api/view?tab=decisions").json["data"]
        self.assertIn(f'"/previews/{key}/T1/v1.html"', json.dumps(view))
        # a sandboxed document has an opaque origin: its POSTs carry Origin "null" and no cookie
        r = H.request(srv.port, "POST", "/api/actions/pause", body={}, headers={"Origin": "null", "Content-Type": "application/json"})
        self.assertEqual(r.status, 401)

    def test_web_server_preview_path_escape(self):
        srv = self.inproc("--test-mode")
        key = srv.app.preview_key
        (self.repo.state_dir / "outside.html").write_text("secret", encoding="utf-8")
        (self.repo.previews / "T1" / "x.js").write_text("js", encoding="utf-8")
        paths = [f"/previews/{'0' * 32}/T1/v1.html", f"/previews/{key}/../outside.html", f"/previews/{key}/%2e%2e/outside.html",
                 f"/previews/{key}/T1/%2e%2e/%2e%2e/outside.html", f"/previews/{key}/T1%5cv1.html", f"/previews/{key}/C:/x.html",
                 f"/previews/{key}/T1/x.js", f"/previews/{key}/T1//v1.html", f"/previews/{key}/T1/v1.html%00",
                 f"/previews/{key}/", f"/previews/{key}/T1/none.html"]
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(H.request(srv.port, "GET", path).status, 404)
        link = self.repo.previews / "link"
        target = self.repo.state_dir / "outdir"
        target.mkdir()
        (target / "a.html").write_text("outside", encoding="utf-8")
        made = False
        try:
            import _winapi  # type: ignore
            _winapi.CreateJunction(str(target), str(link))
            made = True
        except (ImportError, OSError, AttributeError):
            try:
                os.symlink(str(target), str(link), target_is_directory=True)
                made = True
            except (OSError, NotImplementedError):
                made = False
        if not made:
            self.skipTest("이 환경에서 링크·junction을 만들 수 없다(권한). 다른 탈출 경로는 위에서 확인했다")
        self.assertEqual(H.request(srv.port, "GET", f"/previews/{key}/link/a.html").status, 404)

    def test_web_server_static_files(self):
        srv = self.inproc("--test-mode")
        r = H.request(srv.port, "GET", "/static/app.js")
        self.assertEqual((r.status, r.header("Content-Type")), (200, "text/javascript; charset=utf-8"))
        self.assertEqual(H.request(srv.port, "GET", "/static/app.css").header("Content-Type"), "text/css; charset=utf-8")
        for path in ("/static/../server.py", "/static/sub/x.js", "/static/%2e%2e/server.py", "/static/none.js",
                     "/static/index.html", "/static/app.js.map"):
            with self.subTest(path=path):
                self.assertEqual(H.request(srv.port, "GET", path).status, 404)
        self.assertEqual(H.request(srv.port, "GET", "/nope").status, 404)

    def test_web_server_doc_and_models_routes(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        docs = self.repo.root / "docs" / "asterbraid"
        docs.mkdir(parents=True)
        (docs / "d.md").write_text("# 제목\n본문\n", encoding="utf-8")
        snap = snap_with_preview(self.repo)
        snap["tasks"].append(task("N1", notes=["docs/asterbraid/d.md"]))
        self.repo.write_snapshot(snap)
        r = c.get("/api/doc?task=N1")
        self.assertEqual(r.json["data"], {"task": "N1", "path": "docs/asterbraid/d.md", "lines": ["# 제목", "본문"], "more": 0})
        self.assertEqual(c.get("/api/doc?task=T1").status, 404)
        self.assertEqual(c.get("/api/doc").status, 400)
        m = c.get("/api/models").json["data"]
        self.assertEqual(m["roles"], list(H.ROLES))
        self.assertEqual(m["current"], H.DEFAULT_MODELS)
        self.assertTrue(m["can_apply"])
        self.assertEqual(m["effort"]["support_label"], "미지원(적용 확인 안 됨)")


class LifecycleTests(Base):
    def test_web_server_lifecycle_max_seconds(self):
        with H.Spawned(self.argv("--test-mode", max_seconds=3)) as sp:
            sp.wait_start()
            start = time.monotonic()
            self.assertEqual(sp.wait(10), 0)
            self.assertLess(time.monotonic() - start, 10)
            time.sleep(0.2)
            self.assertIn("[web] 종료: 최대 실행 시간", sp.stdout_lines)
        self.assertEqual(self.repo.calls(finished=True), [])

    def test_web_server_lifecycle_idle(self):
        with H.Spawned(self.argv("--test-mode", "--idle-seconds", "2")) as sp:
            sp.wait_start()
            self.assertEqual(sp.wait(10), 0)
            time.sleep(0.2)
            self.assertIn("[web] 종료: 유휴", sp.stdout_lines)
        with H.Spawned(self.argv("--test-mode", "--idle-seconds", "2")) as sp:
            sp.wait_start()
            c = sp.client()
            end = time.monotonic() + 5
            while time.monotonic() < end:
                self.assertEqual(c.get("/api/session").status, 200)
                self.assertIsNone(sp.proc.poll())
                time.sleep(1)
            self.assertIsNone(sp.proc.poll())

    def test_web_server_lifecycle_shutdown_endpoint(self):
        with H.Spawned(self.argv("--test-mode")) as sp:
            sp.wait_start()
            c = sp.client()
            r = c.post("/api/shutdown", {})
            self.assertEqual((r.status, r.json["data"]["message"]), (200, "서버를 끈다"))
            self.assertEqual(sp.wait(15), 0)
            time.sleep(0.2)
            self.assertIn("[web] 종료: 화면에서 끔", sp.stdout_lines)

    def test_web_server_stop_waits_for_action(self):
        srv = self.inproc("--test-mode")
        c = srv.client()
        self.repo.set_rules([{"script": "sched.py", "prefix": ["pause"], "sleep": 3}])
        result = {}

        t = threading.Thread(target=lambda: result.update(r=c.post("/api/actions/pause", {})))
        t.start()
        deadline = time.monotonic() + 10
        while not [x for x in self.repo.argvs() if x[:1] == ["pause"]] and time.monotonic() < deadline:
            time.sleep(0.05)
        srv.app.request_stop("테스트 종료")
        time.sleep(1.0)
        # the Core call (3 s) is still running: the server waits for it instead of finishing
        self.assertTrue(srv.thread.is_alive())
        self.assertEqual(self.repo.calls(finished=True), [])
        self.assertNotIn("[web] 종료", srv.out.getvalue())
        srv.thread.join(60)
        self.assertFalse(srv.thread.is_alive())
        self.assertEqual(len(self.repo.calls(finished=True)), 1)  # the change finished before the server did
        t.join(30)
        self.assertEqual(result["r"].status, 200)  # and its reply was written before the server closed
        self.assertIn("[web] 종료: 테스트 종료", srv.out.getvalue())


class SafetyTests(Base):
    def test_web_server_secrets_not_in_outputs(self):
        self.repo.set_rules([{"script": "sched.py", "prefix": ["resume"], "exit": 2,
                              "stderr": f"[sched] 거부: env had {SECRET} and Bearer abcdefghijklmnopqrstu"}])
        srv, _ = self.write_server()
        c = srv.client()
        bodies = []
        for path in ("/api/session", "/api/view", "/api/view?tab=decisions", "/api/view?tab=activity", "/api/models",
                     "/api/view?tab=commands"):
            bodies.append(c.get(path).body)
        for path, body in (("/api/actions/pause", {}), ("/api/actions/resume", {}), ("/api/refresh", {}),
                           ("/api/actions/approve", {"task": "T1", "version": 1})):
            bodies.append(c.post(path, body).body)
        bodies.append(c.get("/api/view?tab=activity").body)
        log = list(srv.app.controller.action_log)
        srv.stop()
        text = b"\n".join(bodies).decode("utf-8") + srv.out.getvalue() + srv.err.getvalue() + json.dumps(log, ensure_ascii=False)
        cookie_value = c.cookie.split("=", 1)[1]
        self.assertNotIn(SECRET, text)
        self.assertNotIn(cookie_value, text)
        self.assertIn("***", json.dumps(log, ensure_ascii=False))
        token_lines = [ln for ln in srv.out.getvalue().splitlines() if srv.app.login_url.split("t=")[0] in ln]
        self.assertEqual(len(token_lines), 2)  # the machine line and the human line only
        first_token = re.search(r"t=([A-Za-z0-9_-]+)", srv.out.getvalue()).group(1)
        without_start = "\n".join(srv.out.getvalue().splitlines()[3:]) + srv.err.getvalue() + b"\n".join(bodies).decode("utf-8")
        self.assertNotIn(first_token, without_start)

    def test_web_server_does_not_touch_dev_state(self):
        before = H.dev_state_mark()
        srv = self.inproc("--test-mode")
        c = srv.client()
        c.get("/api/view")
        c.post("/api/actions/pause", {})
        c.post("/api/refresh", {})
        root = os.path.normcase(str(srv.app.controller.root))
        srv.stop()
        self.assertNotEqual(root, os.path.normcase(str(H.ROOT)))
        self.assertFalse(os.path.normcase(str(srv.app.controller.state_dir)).startswith(
            os.path.normcase(str(H.dev_state_dir()))))
        for rec in self.repo.calls():
            self.assertEqual(os.path.normcase(rec["cwd"]), os.path.normcase(str(self.repo.root)))
        self.assertEqual(H.dev_state_mark(), before)

    def test_web_server_windows_paths(self):
        wt = self.repo.tmp / "작업 트리 wt"
        H.git(self.repo.root, "worktree", "add", "-q", "--detach", str(wt))
        self.addCleanup(lambda: H.git(self.repo.root, "worktree", "remove", "--force", str(wt), check=False))
        root, common = S.resolve_project(str(wt))
        self.assertEqual(os.path.normcase(str(root)), os.path.normcase(str(self.repo.root)))
        self.assertEqual(os.path.normcase(str(common)), os.path.normcase(str(self.repo.common)))
        if os.name == "nt":
            swapped = str(wt)[0].swapcase() + str(wt)[1:]
            self.assertEqual(os.path.normcase(str(S.resolve_project(swapped)[0])), os.path.normcase(str(self.repo.root)))
        with H.Spawned(["--project", str(wt), "--port", "0", "--test-mode", "--max-seconds", "30"]) as sp:
            info = sp.wait_start()
            self.assertEqual(os.path.normcase(info["root"]), os.path.normcase(str(self.repo.root)))
            c = sp.client()
            self.assertEqual(c.session["project_name"], "repo 공백 한글")
            view = c.get("/api/view?tab=decisions")
            self.assertEqual(view.status, 200)
            self.assertIn("T1 제목", view.body.decode("utf-8"))
            self.assertEqual(c.post("/api/actions/approve", {"task": "T1", "version": 1}).status, 200)
        approve = [r for r in self.repo.calls() if r["argv"][:1] == ["approve"]]
        self.assertEqual(os.path.normcase(approve[0]["cwd"]), os.path.normcase(str(self.repo.root)))


if __name__ == "__main__":
    unittest.main()
