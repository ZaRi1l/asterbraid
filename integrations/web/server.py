#!/usr/bin/env python3
"""AsterBraid web dashboard server (W-DESIGN §5.1~§5.4, §6~§9).

    python integrations/web/server.py [--project PATH] [--port N] [--max-seconds N] [--idle-seconds N]
                                      [--read-only | --test-mode]

Local only: binds 127.0.0.1, checks Host, hands out a one-time login URL on the terminal, then works with an
HttpOnly SameSite=Strict cookie; every POST also needs the Origin and an X-AsterBraid-CSRF header. Changes go
through Core (``sched.py``/``model_config.py``) only, and only when the server was started from an interactive
terminal that opened a Core user session (or ``--test-mode`` inside the system temp folder). It stops on
Ctrl+C, after ``--max-seconds``, after ``--idle-seconds`` without requests, or from the screen.

Standard library only, Python 3.8+.
"""

from __future__ import annotations

import argparse
import hmac
import http.cookies
import importlib.util
import json
import math
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.dont_write_bytecode = True


def _sibling(name: str):
    """Load a sibling module under a unique name (W-11: never ``import view``/``import actions``)."""
    full = "asterbraid_web_" + name
    mod = sys.modules.get(full)
    if mod is None:
        spec = importlib.util.spec_from_file_location(full, str(Path(__file__).resolve().with_name(name + ".py")))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
    return mod


A = _sibling("actions")
V = _sibling("view")

HOST = "127.0.0.1"
MAX_BODY = 65536
DRAIN_LIMIT = 1 << 20
SOCKET_TIMEOUT = 30
DEFAULT_MAX_SECONDS = 28800
DEFAULT_IDLE_SECONDS = 1800
SECONDS_LIMIT = 43200
STOP_WAIT = 70
SESSION_OPEN_TIMEOUT = 150
SESSION_CLOSE_TIMEOUT = 15
SESSION_TRIES = 3
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(js|css|svg|png|ico)$")
MIME = {"js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8", "svg": "image/svg+xml",
        "png": "image/png", "ico": "image/x-icon"}
APP_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
           "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
PREVIEW_CSP = "sandbox allow-scripts"
NOT_TTY_REASON = "대화형 터미널에서 띄운 서버가 아니다"
WINDOWS_HINT = " (Windows Git Bash면 Windows Terminal이나 PowerShell에서 띄운다)"
NO_USER_SESSION = "이 프로젝트의 sched.py에 user-session이 없다. asterbraid.py update로 하네스를 갱신한다"
GET_ROUTES = ("/", "/login", "/api/session", "/api/view", "/api/models", "/api/doc")
POST_ROUTES = ("/api/refresh", "/api/dashboard", "/api/comparison", "/api/shutdown")


class StartError(Exception):
    """Start refused: ``[web] 시작 거부: <reason>``, exit 2."""


# ---------------------------------------------------------------- start-up pieces (tests swap these by name)

def stdio_is_tty() -> bool:
    """Same rule as Core: both stdin and stderr are interactive terminals."""
    try:
        return bool(sys.stdin and sys.stdin.isatty() and sys.stderr and sys.stderr.isatty())
    except (AttributeError, ValueError, OSError):
        return False


class SessionAttempt:
    """Result of one ``sched user-session open``. ``stderr`` is None when it went to the terminal (unreadable)."""

    def __init__(self, info, code, stderr):
        self.info, self.code, self.stderr = info, code, stderr


def valid_session(data) -> bool:
    return (isinstance(data, dict) and isinstance(data.get("id"), str) and re.match(r"^[0-9a-f]{8}$", data["id"]) is not None
            and isinstance(data.get("session"), str) and bool(data["session"]) and isinstance(data.get("expires"), str)
            and bool(data["expires"]))


def open_user_session(root: Path, minutes: int) -> SessionAttempt:
    """Run ``sched user-session open`` with the user's terminal (stdin and stderr inherited, C1).

    Core needs a real TTY on stderr to ask for the confirmation code, so stderr cannot be captured here. An old Core
    without the command is detected first with the read-only ``user-session list`` (captured, argparse error)."""
    core = A.core_script(root)
    probe = A.run_child([sys.executable, str(core), "user-session", "list"], root, A.base_env(), SESSION_CLOSE_TIMEOUT)
    if probe.code != 0 and "invalid choice" in (probe.stderr or ""):
        return SessionAttempt(None, probe.code, probe.stderr)
    try:
        p = subprocess.run([sys.executable, str(core), "user-session", "open", "--minutes", str(minutes)],
                           cwd=str(root), env=A.base_env(), shell=False, stdout=subprocess.PIPE,
                           timeout=SESSION_OPEN_TIMEOUT)
    except subprocess.TimeoutExpired:
        return SessionAttempt(None, None, f"{SESSION_OPEN_TIMEOUT}초 안에 끝나지 않았다")
    try:
        data = json.loads(p.stdout.decode("utf-8", errors="replace"))
    except ValueError:
        data = None
    return SessionAttempt(data if p.returncode == 0 and valid_session(data) else None, p.returncode, None)


def close_user_session(root: Path, sid: str):
    """``sched user-session close --id ID`` (P). Returns None on success or a normalized error."""
    try:
        r = A.run_child([sys.executable, str(A.core_script(root)), "user-session", "close", "--id", sid], root,
                        A.base_env(), SESSION_CLOSE_TIMEOUT)
    except A.ActionError as e:
        return e.message
    return None if r.code == 0 else (A.normalize_message(r.stderr or r.stdout) or f"exit {r.code}")


def resolve_project(project: str):
    """(main root, git common dir), like sched ``main_root``. Raises StartError."""
    p = Path(project)
    if not p.is_dir():
        raise StartError(f"폴더가 아니다: {project}")
    try:
        r = subprocess.run(["git", "-C", str(p), "rev-parse", "--path-format=absolute", "--git-common-dir",
                            "--is-bare-repository"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=10, env=A.base_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise StartError(f"git을 실행하지 못했다: {type(e).__name__}")
    out = r.stdout.decode("utf-8", errors="replace").splitlines()
    if r.returncode != 0 or len(out) < 2:
        raise StartError(f"git 저장소가 아니다: {project}")
    if out[1].strip() == "true":
        raise StartError(f"bare 저장소는 쓰지 않는다: {project}")
    common = Path(out[0].strip()).resolve()
    return common.parent, common


def _under(child: Path, parent: Path) -> bool:
    c = os.path.normcase(os.path.realpath(str(child)))
    p = os.path.normcase(os.path.realpath(str(parent)))
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:
        return False


def test_mode_allowed(root: Path, common: Path) -> bool:
    """Both the main root and the git common folder are inside the system temp folder (W-4)."""
    temp = Path(tempfile.gettempdir()).resolve()
    return _under(root, temp) and _under(common, temp)


def fmt_seconds(seconds: int) -> str:
    return V.fmt_dur(seconds * 1000)


def iso_at(epoch_seconds: float) -> str:
    return V.iso_utc(epoch_seconds * 1000)


# ---------------------------------------------------------------- arguments

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise StartError(message)


def _int_in(lo, hi, name, zero_ok=False):
    def conv(text):
        try:
            n = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{name}는 정수다: {text}")
        if not ((zero_ok and n == 0) or lo <= n <= hi):
            raise argparse.ArgumentTypeError(f"{name}는 {'0 또는 ' if zero_ok else ''}{lo}~{hi}다: {text}")
        return n
    return conv


def parse_args(argv):
    ap = _Parser(prog="server.py", description="AsterBraid 웹 관제 (127.0.0.1 전용)")
    ap.add_argument("--project", default=".")
    ap.add_argument("--port", type=_int_in(1024, 65535, "--port", zero_ok=True), default=0)
    ap.add_argument("--max-seconds", type=_int_in(1, SECONDS_LIMIT, "--max-seconds"), default=DEFAULT_MAX_SECONDS)
    ap.add_argument("--idle-seconds", type=_int_in(1, SECONDS_LIMIT, "--idle-seconds"), default=DEFAULT_IDLE_SECONDS)
    ap.add_argument("--read-only", action="store_true")
    ap.add_argument("--test-mode", action="store_true")
    args = ap.parse_args(argv)
    if args.read_only and args.test_mode:
        raise StartError("--read-only와 --test-mode는 함께 쓰지 않는다")
    return args


def establish_mode(args, root: Path, common: Path, err) -> tuple:
    """(mode, read_only_reason, session) per the §6.1 start rows."""
    if args.read_only:
        return "read-only", "--read-only 옵션", None
    if args.test_mode:
        if not test_mode_allowed(root, common):
            raise StartError("테스트 모드는 시스템 임시 폴더 안의 저장소에서만 켠다")
        return "test", None, None
    if not stdio_is_tty():
        return "read-only", NOT_TTY_REASON + (WINDOWS_HINT if os.name == "nt" else ""), None
    minutes = min(720, int(math.ceil(args.max_seconds / 60)))
    for attempt in range(1, SESSION_TRIES + 1):
        try:
            got = open_user_session(root, minutes)
        except A.ActionError as e:
            return "read-only", f"사용자 세션을 열지 못했다: {e.message}", None
        if got.info:
            info = got.info
            return "write", None, {"id": info["id"], "secret": info["session"], "expires": info["expires"]}
        text = got.stderr
        if text is not None and "invalid choice" in text:
            return "read-only", NO_USER_SESSION, None
        # Retry only a wrong/missing confirmation code. When Core wrote to the terminal (stderr not captured), the
        # refusal (exit 2) is what a wrong code gives; anything else stops at once.
        retry = ("확인 코드" in text) if text is not None else got.code == 2
        if not retry or attempt == SESSION_TRIES:
            if text is not None:
                why = A.normalize_message(text) or f"exit {got.code}"
            else:
                why = f"sched user-session open이 끝났다(exit {got.code}). 사유는 터미널의 [sched] 줄을 본다"
            return "read-only", f"사용자 세션을 열지 못했다: {why}", None
        print(f"[web] 사용자 세션을 열지 못했다. 다시 시도한다({attempt + 1}/{SESSION_TRIES})", file=err, flush=True)
    return "read-only", "사용자 세션을 열지 못했다", None  # pragma: no cover - loop always returns


# ---------------------------------------------------------------- HTTP server

class _HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # never share the port (Windows SO_REUSEADDR lets another process bind it too)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class WebApp:
    """One server run: tokens, lifecycle and request routing. The Controller holds Core-facing state."""

    def __init__(self, controller, *, port=0, max_seconds=DEFAULT_MAX_SECONDS, idle_seconds=DEFAULT_IDLE_SECONDS,
                 static_dir=None, tty=False, out=None, err=None, stdin=None):
        self.controller = controller
        self.static_dir = Path(static_dir) if static_dir else STATIC_DIR
        self.max_seconds, self.idle_seconds = max_seconds, idle_seconds
        self.tty = tty
        self.out = out if out is not None else sys.stdout
        self.err = err if err is not None else sys.stderr
        self.stdin = stdin if stdin is not None else sys.stdin
        self.secrets = controller.secrets
        self.cookie_value = self._secret(secrets.token_urlsafe(32))
        self.csrf = self._secret(secrets.token_urlsafe(32))
        self.preview_key = secrets.token_hex(16)
        controller.preview_key = self.preview_key
        self.token_lock = threading.Lock()
        self.launch_token = self._secret(secrets.token_urlsafe(32))
        self.stop_lock = threading.Lock()
        self.stop_reason = None
        self.stop_event = threading.Event()
        self.started_wall = time.time()
        self.started = time.monotonic()
        self.deadline = self.started + max_seconds
        self.last_activity = self.started
        try:
            self.httpd = _HTTPServer((HOST, port), self._handler_class())
        except OSError as e:
            raise StartError(f"포트 {port}을 쓸 수 없다: {e}")
        self.port = self.httpd.server_address[1]
        self.cookie_name = f"ab_web_{self.port}"

    def _secret(self, value):
        self.secrets.append(value)
        return value

    # ------------------------------------------------ lifecycle

    @property
    def login_url(self):
        return f"http://{HOST}:{self.port}/login?t={self.launch_token}"

    def new_launch_token(self):
        with self.token_lock:
            self.launch_token = self._secret(secrets.token_urlsafe(32))
            return self.login_url

    def touch(self):
        self.last_activity = time.monotonic()

    def request_stop(self, reason):
        with self.stop_lock:
            if self.stop_reason is not None:
                return
            self.stop_reason = reason
        self.stop_event.set()
        threading.Thread(target=self.httpd.shutdown, name="web-shutdown", daemon=True).start()

    def _watch(self):
        while not self.stop_event.wait(0.5):
            now = time.monotonic()
            if now >= self.deadline:
                self.request_stop("최대 실행 시간")
            elif now - self.last_activity >= self.idle_seconds:
                self.request_stop("유휴")

    def _read_stdin(self):
        try:
            for _line in iter(self.stdin.readline, ""):
                if self.stop_event.is_set():
                    return
                self._say(f"[web] 새 접속 주소(한 번만 쓸 수 있다): {self.new_launch_token()}")
        except (OSError, ValueError):
            return

    def _say(self, text, err=False):
        stream = self.err if err else self.out
        try:
            print(text, file=stream, flush=True)
        except (OSError, ValueError):
            pass

    def mode_line(self):
        c = self.controller
        if c.mode == "write":
            return f"[web] 모드: 변경 가능(사용자 세션 {c.session['id']}, 기록 이름 web)"
        if c.mode == "test":
            return "[web] 모드: 테스트 모드(기록 이름 web-test)"
        return f"[web] 모드: 읽기 전용({c.read_only_reason})"

    def announce(self):
        c = self.controller
        head = {"port": self.port, "mode": c.mode, "by": c.by, "login_url": self.login_url, "root": str(c.root),
                "deadline": iso_at(self.started_wall + self.max_seconds)}
        tail = ". 끄려면 Ctrl+C. 새 접속 주소는 Enter" if self.tty else ". 끄려면 Ctrl+C"
        self._say("ASTERBRAID-WEB " + json.dumps(head, ensure_ascii=False))
        self._say(f"[web] 웹 관제: {c.root}")
        self._say(f"[web] 접속 주소(한 번만 쓸 수 있다): {self.login_url}")
        self._say(self.mode_line())
        self._say(f"[web] 자동 종료: {fmt_seconds(self.max_seconds)} 뒤 또는 {fmt_seconds(self.idle_seconds)} 동안 "
                  f"요청이 없을 때{tail}")

    def serve(self) -> int:
        """Announce, serve until a stop reason, then wait for the change in flight and close the session."""
        self.announce()
        threading.Thread(target=self._watch, name="web-watch", daemon=True).start()
        if self.tty:
            threading.Thread(target=self._read_stdin, name="web-stdin", daemon=True).start()
        try:
            if not self.stop_event.is_set():
                self.httpd.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            self.request_stop("Ctrl+C")
        finally:
            self.request_stop("Ctrl+C")  # no-op when a reason is already recorded
            self.finish()
        return 0

    def finish(self):
        c = self.controller
        got = c.action_lock.acquire(timeout=STOP_WAIT)
        try:
            if c.mode == "write" and c.session:
                problem = close_user_session(c.root, c.session["id"])
                if problem:
                    self._say(f"[web] 경고: 사용자 세션을 닫지 못했다: {c.norm(problem)}", err=True)
        finally:
            if got:
                c.action_lock.release()
        self.httpd.server_close()
        self._say(f"[web] 종료: {self.stop_reason}")

    # ------------------------------------------------ HTTP plumbing

    def _handler_class(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "AsterBraidWeb"
            sys_version = ""
            timeout = SOCKET_TIMEOUT  # a stalled client cannot hold a handler thread forever

            def log_message(self, *args):  # quiet: no per-request terminal lines
                pass

            def do_GET(self):
                app.handle(self, "GET")

            def do_POST(self):
                app.handle(self, "POST")

            def do_OPTIONS(self):
                app.handle(self, "OPTIONS")

            def do_PUT(self):
                app.handle(self, "PUT")

            def do_DELETE(self):
                app.handle(self, "DELETE")

            def do_PATCH(self):
                app.handle(self, "PATCH")

            def do_HEAD(self):
                app.handle(self, "HEAD")

        return Handler

    def send(self, req, status, body=b"", ctype=None, headers=None, frame=True):
        try:
            req.send_response(status)
            if ctype:
                req.send_header("Content-Type", ctype)
            req.send_header("Content-Length", str(len(body)))
            req.send_header("Cache-Control", "no-store")
            req.send_header("X-Content-Type-Options", "nosniff")
            req.send_header("Referrer-Policy", "no-referrer")
            if frame:
                req.send_header("X-Frame-Options", "DENY")
            for k, v in (headers or {}).items():
                req.send_header(k, v)
            if req.close_connection:
                req.send_header("Connection", "close")
            req.end_headers()
            if req.command != "HEAD":
                req.wfile.write(body)
        except (OSError, ValueError):
            req.close_connection = True

    def send_json(self, req, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send(req, status, body, "application/json; charset=utf-8")

    def fail(self, req, status, code, message, data=None):
        self.drain(req)
        self.send_json(req, status, A.envelope_error(code, message, data))

    def drain(self, req):
        """Read and drop an unread request body before an early error reply. Closing a socket with unread data
        makes Windows reset the connection and the client would lose the reply. Bounded; bigger bodies just close."""
        if getattr(req, "ab_body_read", False):
            return
        req.ab_body_read = True
        try:
            n = int(req.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if 0 < n <= DRAIN_LIMIT:
            try:
                while n > 0:
                    chunk = req.rfile.read(min(n, 65536))
                    if not chunk:
                        break
                    n -= len(chunk)
            except (OSError, ValueError):
                pass
        req.close_connection = True

    def host_ok(self, req) -> bool:
        host = (req.headers.get("Host") or "").strip().lower()
        return host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}")

    def cookie_ok(self, req) -> bool:
        raw = req.headers.get("Cookie")
        if not raw:
            return False
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(raw)
        except http.cookies.CookieError:
            return False
        morsel = jar.get(self.cookie_name)
        return morsel is not None and hmac.compare_digest(morsel.value.encode("utf-8"), self.cookie_value.encode("utf-8"))

    def relogin_hint(self):
        return "서버 터미널에서 Enter를 눌러 새 접속 주소를 받는다" if self.tty else "서버를 다시 띄운다"

    def handle(self, req, method):
        try:
            self._route(req, method)
        except Exception as e:  # noqa: BLE001 - one summary line, no stack to the client or terminal
            self._say(f"[web] 내부 오류: {type(e).__name__}", err=True)
            req.close_connection = True
            self.fail(req, 500, "failed", self.controller.norm(f"내부 오류: {type(e).__name__}: {e}"))

    def _route(self, req, method):
        if not self.host_ok(req):
            req.close_connection = True
            return self.fail(req, 403, "host", "Host 헤더가 이 서버 주소가 아니다")
        url = urlsplit(req.path)
        path = url.path
        if path.startswith("/previews/"):
            return self._only(req, method, "GET") and self.preview(req, path)
        if path.startswith("/static/"):
            return self._only(req, method, "GET") and self.static(req, path[len("/static/"):])
        if path.startswith("/api/actions/"):
            return self._only(req, method, "POST") and self.post(req, path)
        if path in GET_ROUTES:
            return self._only(req, method, "GET") and self.get(req, path, url.query)
        if path in POST_ROUTES:
            return self._only(req, method, "POST") and self.post(req, path)
        req.close_connection = method != "GET"
        return self.fail(req, 404, "not_found", "모르는 경로다")

    def _only(self, req, method, allowed) -> bool:
        if method == allowed:
            return True
        req.close_connection = True
        self.fail(req, 405, "method", f"{allowed}만 받는다")
        return False

    # ------------------------------------------------ GET

    def get(self, req, path, query):
        if path == "/":
            return self.static_file(req, self.static_dir / "index.html", "text/html; charset=utf-8")
        if path == "/login":
            return self.login(req, query)
        if not self.cookie_ok(req):
            return self.fail(req, 401, "auth", f"접속이 끊겼다. {self.relogin_hint()}")
        self.touch()
        c = self.controller
        if path == "/api/session":
            info = c.server_info()
            data = {"csrf": self.csrf, "mode": info["mode"], "read_only_reason": info["read_only_reason"],
                    "by": info["by"], "session_id": info["session_id"],
                    "session_expires": c.session["expires"] if c.session and info["mode"] == "write" else None,
                    "root": str(c.root), "project_name": c.root.name, "port": self.port,
                    "started_at": iso_at(self.started_wall), "deadline_at": iso_at(self.started_wall + self.max_seconds),
                    "idle_seconds": self.idle_seconds}
            return self.send_json(req, 200, {"ok": True, "data": data})
        if path == "/api/view":
            opts = V.normalize_opts(parse_qs(query, keep_blank_values=True))
            return self.send_json(req, 200, {"ok": True, "data": c.view(opts)})
        if path == "/api/models":
            return self.send_json(req, 200, {"ok": True, "data": c.models()})
        if path == "/api/doc":
            task = parse_qs(query).get("task", [None])[0]
            if task is None:
                return self.fail(req, 400, "invalid", "task를 준다")
            try:
                return self.send_json(req, 200, {"ok": True, "data": c.read_doc(task)})
            except A.ActionError as e:
                return self.fail(req, e.status, e.code, e.message, e.data)
        return self.fail(req, 404, "not_found", "모르는 경로다")

    def login(self, req, query):
        token = parse_qs(query).get("t", [""])[0]
        with self.token_lock:
            ok = bool(token) and bool(self.launch_token) and hmac.compare_digest(
                token.encode("utf-8"), self.launch_token.encode("utf-8"))
            if ok:
                self.launch_token = ""  # single use
        if not ok:
            body = f"접속 주소가 맞지 않거나 이미 쓰였다. {self.relogin_hint()}".encode("utf-8")
            return self.send(req, 403, body, "text/plain; charset=utf-8")
        self.touch()
        cookie = f"{self.cookie_name}={self.cookie_value}; Path=/; HttpOnly; SameSite=Strict"
        return self.send(req, 303, b"", None, {"Location": "/", "Set-Cookie": cookie})

    def static(self, req, name):
        m = STATIC_RE.match(name)
        if not m:
            return self.fail(req, 404, "not_found", "모르는 파일이다")
        return self.static_file(req, self.static_dir / name, MIME[m.group(1)])

    def static_file(self, req, path: Path, ctype):
        try:
            real = path.resolve(strict=True)
            base = self.static_dir.resolve(strict=True)
            ok = real.parent == base and real.is_file()
            data = real.read_bytes() if ok else None
        except (OSError, RuntimeError):
            data = None
        if data is None:
            return self.fail(req, 404, "not_found", "모르는 파일이다")
        return self.send(req, 200, data, ctype, {"Content-Security-Policy": APP_CSP})

    def preview(self, req, path):
        rest = path[len("/previews/"):]
        key, _, rel = rest.partition("/")
        if not hmac.compare_digest(key.encode("utf-8"), self.preview_key.encode("utf-8")) or not rel:
            return self.fail(req, 404, "not_found", "미리보기가 없다")
        parts = unquote(rel, errors="strict").split("/")
        name = parts[-1].lower()
        if any(p in ("", ".", "..") or "\\" in p or ":" in p or "\x00" in p for p in parts):
            return self.fail(req, 404, "not_found", "미리보기가 없다")
        if not name.endswith((".html", ".htm")):
            return self.fail(req, 404, "not_found", ".html/.htm 미리보기만 연다")
        real = self.controller.resolve_preview(parts)
        try:
            data = real.read_bytes() if real is not None else None
        except OSError:
            data = None
        if data is None:
            return self.fail(req, 404, "not_found", "등록된 미리보기 폴더 밖의 파일이라 열지 않는다")
        return self.send(req, 200, data, "text/html; charset=utf-8", {"Content-Security-Policy": PREVIEW_CSP},
                         frame=False)

    # ------------------------------------------------ POST

    def read_json_body(self, req):
        """Cookie → Origin → CSRF → Content-Type → size → JSON. Returns the object or None after replying."""
        if not self.cookie_ok(req):
            req.close_connection = True
            self.fail(req, 401, "auth", f"접속이 끊겼다. {self.relogin_hint()}")
            return None
        self.touch()
        origin = (req.headers.get("Origin") or "").strip().lower()
        if origin != f"http://{(req.headers.get('Host') or '').strip().lower()}":
            req.close_connection = True
            self.fail(req, 403, "origin", "Origin이 이 서버가 아니다")
            return None
        csrf = req.headers.get("X-AsterBraid-CSRF") or ""
        if not hmac.compare_digest(csrf.encode("utf-8"), self.csrf.encode("utf-8")):
            req.close_connection = True
            self.fail(req, 403, "csrf", "CSRF 헤더가 없거나 맞지 않다. 화면을 새로 고친다")
            return None
        ctype = [p.strip().lower() for p in (req.headers.get("Content-Type") or "").split(";")]
        if ctype[0] != "application/json" or any(p not in ("charset=utf-8", "") for p in ctype[1:]):
            req.close_connection = True
            self.fail(req, 415, "content_type", "Content-Type은 application/json이다")
            return None
        length = req.headers.get("Content-Length")
        try:
            n = int(length) if length is not None else -1
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            req.close_connection = True
            self.fail(req, 413, "too_large", f"본문은 {MAX_BODY}바이트 이하이고 Content-Length가 있어야 한다")
            return None
        req.ab_body_read = True
        raw = req.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self.fail(req, 400, "invalid", "JSON 본문이 아니다(UTF-8 JSON만 받는다)")
            return None

    def post(self, req, path):
        kind = path[len("/api/actions/"):] if path.startswith("/api/actions/") else None
        if kind is not None and kind not in A.KINDS:
            req.close_connection = True
            return self.fail(req, 404, "not_found", f"모르는 행동이다: {kind}")
        body = self.read_json_body(req)
        if body is None:
            return None
        c = self.controller
        if kind is not None:
            return c.do_action(kind, body, respond=lambda status, payload: self.send_json(req, status, payload))
        if path == "/api/shutdown":
            if body != {}:
                return self.fail(req, 400, "invalid", "본문은 {}이다")
            self.send_json(req, 200, {"ok": True, "data": {"message": "서버를 끈다"}})
            return self.request_stop("화면에서 끔")
        status, payload = c.read_action(path[len("/api/"):], body)
        return self.send_json(req, status, payload)


# ---------------------------------------------------------------- entry points

def build(argv, out=None, err=None, stdin=None, static_dir=None):
    """Parse, resolve, pick the mode and bind. Raises StartError. Returns a WebApp ready to ``serve()``."""
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    args = parse_args(argv)
    root, common = resolve_project(args.project)
    try:
        A.core_script(root)
    except A.ActionError:
        raise StartError(A.CORE_MISSING)
    mode, reason, session = establish_mode(args, root, common, err)
    controller = A.Controller(root, common, mode, reason, session)
    controller.refresh_owner()  # OwnerView is read at start, then after snapshot changes and change actions
    try:
        return WebApp(controller, port=args.port, max_seconds=args.max_seconds, idle_seconds=args.idle_seconds,
                      static_dir=static_dir, tty=stdio_is_tty(), out=out, err=err, stdin=stdin)
    except StartError:
        if session:
            close_user_session(root, session["id"])
        raise


def run(argv=None, out=None, err=None, stdin=None, static_dir=None, on_ready=None) -> int:
    """Whole server run. ``on_ready(app)`` (tests) is called after binding, before serving."""
    err = err if err is not None else sys.stderr
    try:
        app = build(argv if argv is not None else sys.argv[1:], out, err, stdin, static_dir)
    except StartError as e:
        print(f"[web] 시작 거부: {e}", file=err, flush=True)
        return 2
    if on_ready is not None:
        on_ready(app)
    return app.serve()


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    return run()


if __name__ == "__main__":
    sys.exit(main())
