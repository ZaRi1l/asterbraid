"""Shared tools for the web dashboard tests (W-DESIGN §12·§14).

- ``load(name)``: the web modules under their unique names (``asterbraid_web_<name>``), like server.py does.
- ``TempRepo``: a git repository outside this checkout (system temp folder, path with spaces and Hangul) with either a
  fake Core (records argv and environment flags, answers from rules) or a copy of the ported Core.
- snapshot builders, an HTTP client that can send any Host header, and server starters that always stop the server
  they started (``finally``: terminate → wait → kill on the Popen handle, or ``request_stop`` in-process).
"""

from __future__ import annotations

import http.client
import importlib.util
import io
import json
import os
import queue
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "integrations" / "web"
CORE_SRC = ROOT / "asterbraid" / ".claude" / "hooks"
MOD_DIR = ROOT / "asterbraid" / ".claude" / "skills" / "asterbraid-dashboard" / "hooks"


def load(name: str):
    full = "asterbraid_web_" + name
    mod = sys.modules.get(full)
    if mod is None:
        spec = importlib.util.spec_from_file_location(full, str(WEB_DIR / (name + ".py")))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
    return mod


def git(cwd, *args, check=True) -> str:
    p = subprocess.run(["git", "-C", str(cwd), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {p.stderr.strip()}")
    return p.stdout.strip()


def dev_state_dir() -> Path:
    """This checkout's ``<git common dir>/claude-auto`` (the tests must never touch it)."""
    return Path(git(ROOT, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "claude-auto"


def dev_state_mark():
    """Existence and mtimes of this checkout's state files. The folder's own mtime is left out on purpose: the live
    harness creates and removes lock files there for every sched command, including read-only ones."""
    d = dev_state_dir()
    out = {"exists": d.exists()}
    for name in ("state.json", "dashboard.json", "dashboard.error.json"):
        try:
            out[name] = (d / name).stat().st_mtime_ns
        except OSError:
            out[name] = None
    return out


# ---------------------------------------------------------------- fake Core

FAKE_CORE = r'''
import json, os, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent
name = Path(__file__).name
argv = sys.argv[1:]
rec = {"script": name, "argv": argv, "session": os.environ.get("ASTERBRAID_USER_SESSION"),
       "owner": os.environ.get("ASTERBRAID_OWNER"), "manager_token": os.environ.get("ASTERBRAID_MANAGER_TOKEN"),
       "verifier_token": os.environ.get("ASTERBRAID_VERIFIER_TOKEN"), "cwd": os.getcwd(),
       "utf8": os.environ.get("PYTHONUTF8")}
with open(here / "fake-calls.jsonl", "a", encoding="utf-8") as fh:
    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
rules = json.loads((here / "fake-rules.json").read_text(encoding="utf-8"))
for i, r in enumerate(rules):
    if r.get("script") not in (None, name):
        continue
    p = r.get("prefix", [])
    if argv[:len(p)] != p:
        continue
    resp = r
    if "responses" in r:
        cf = here / "fake-count.json"
        counts = json.loads(cf.read_text(encoding="utf-8")) if cf.exists() else {}
        n = counts.get(str(i), 0)
        counts[str(i)] = n + 1
        cf.write_text(json.dumps(counts), encoding="utf-8")
        resp = r["responses"][min(n, len(r["responses"]) - 1)]
    if resp.get("sleep"):
        time.sleep(resp["sleep"])
        with open(here / "fake-calls.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"finished": argv}, ensure_ascii=False) + "\n")
    out = resp.get("stdout", "")
    if not isinstance(out, str):
        out = json.dumps(out, ensure_ascii=False)
    sys.stdout.buffer.write(out.encode("utf-8"))
    sys.stderr.buffer.write(resp.get("stderr", "").encode("utf-8"))
    sys.stdout.flush()
    sys.stderr.flush()
    sys.exit(resp.get("exit", 0))
sys.stdout.write("{}")
sys.exit(0)
'''

ROLES = ("implementer", "verifier", "architect", "researcher", "designer", "Explore")
DEFAULT_MODELS = dict(zip(ROLES, ("opus", "sonnet", "fable", "sonnet", "sonnet", "haiku")))
LEVELS = ["low", "medium", "high", "xhigh", "max"]
LEGACY_OWNER = {"kind": "legacy-claude", "id": None, "epoch": 0, "acquired_at": None, "last_write_at": None,
                "fence": None, "declared": "", "fence_ok": True, "enforced": False, "caller_check": "auto",
                "manager_token": False, "manager_token_issued_at": None}


def effort_status(editable=False, support="unverified", effort=None):
    e = {r: None for r in ROLES}
    e.update(effort or {})
    return {"provider": "claude-code", "support": support, "editable": editable, "levels": list(LEVELS), "effort": e}


DEFAULT_RULES = [
    {"script": "sched.py", "prefix": ["owner", "status"], "stdout": LEGACY_OWNER},
    {"script": "model_config.py", "prefix": ["status"], "stdout": DEFAULT_MODELS},
    {"script": "model_config.py", "prefix": ["effort-status"], "stdout": effort_status()},
]


def _rm_error(func, path, _exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


class TempRepo:
    """A throwaway repository in the system temp folder. Use as a context manager (it deletes itself)."""

    def __init__(self, core="fake", commit=True):
        self.tmp = Path(tempfile.mkdtemp(prefix="ab web 테스트 ")).resolve()
        self.root = self.tmp / "repo 공백 한글"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "integration")
        self.hooks = self.root / ".claude" / "hooks"
        self.hooks.mkdir(parents=True)
        if core == "fake":
            for name in ("sched.py", "model_config.py"):
                (self.hooks / name).write_text(FAKE_CORE, encoding="utf-8")
            self.set_rules([])
        elif core == "real":
            for f in CORE_SRC.iterdir():
                if f.is_file():
                    shutil.copy2(str(f), str(self.hooks / f.name))
        (self.root / "README.md").write_text("temp\n", encoding="utf-8")
        if commit:
            git(self.root, "add", "-A")
            git(self.root, "-c", "user.name=web-test", "-c", "user.email=web-test@example.invalid", "commit", "-qm",
                "init")
        self.common = Path(git(self.root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        self.state_dir = self.common / "claude-auto"
        self.state_dir.mkdir(exist_ok=True)
        self.previews = self.state_dir / "previews"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cleanup()

    def cleanup(self):
        shutil.rmtree(str(self.tmp), onerror=_rm_error)

    # fake Core
    def set_rules(self, rules):
        (self.hooks / "fake-rules.json").write_text(json.dumps(list(rules) + DEFAULT_RULES, ensure_ascii=False),
                                                     encoding="utf-8")
        cf = self.hooks / "fake-count.json"
        if cf.exists():
            cf.unlink()

    def calls(self, script=None, finished=False) -> list:
        p = self.hooks / "fake-calls.jsonl"
        if not p.exists():
            return []
        out = []
        for ln in p.read_text(encoding="utf-8").splitlines():
            rec = json.loads(ln)
            if ("finished" in rec) != finished:
                continue
            if script and rec.get("script") != script:
                continue
            out.append(rec)
        return out

    def argvs(self, script="sched.py") -> list:
        return [c["argv"] for c in self.calls(script)]

    def clear_calls(self):
        p = self.hooks / "fake-calls.jsonl"
        if p.exists():
            p.unlink()

    def write_snapshot(self, snap):
        (self.state_dir / "dashboard.json").write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")

    def add_preview(self, task, n, content=b"<!doctype html><p>preview</p>"):
        f = self.previews / task / f"v{n}.html"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(content)
        return f

    def sched(self, *args):
        """Run the copied real Core (core="real")."""
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        for k in ("ASTERBRAID_OWNER", "ASTERBRAID_MANAGER_TOKEN", "ASTERBRAID_USER_SESSION", "ASTERBRAID_VERIFIER_TOKEN"):
            env.pop(k, None)
        p = subprocess.run([sys.executable, str(self.hooks / "sched.py"), *args], cwd=str(self.root), env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            raise AssertionError(f"sched {' '.join(args)} → {p.returncode}: {p.stderr.strip()}")
        return json.loads(p.stdout) if p.stdout.strip() else None


# ---------------------------------------------------------------- snapshot builders

NOW_MS = 1_765_000_000_000  # fixed clock for the view tests


def iso(ms_value: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms_value / 1000))


def task(tid, state="PENDING", **kw):
    t = {"id": tid, "title": f"{tid} 제목", "state": state, "priority": 0, "risk": "medium", "profile": "standard",
         "paths": ["src"], "forbid": [], "deps": [], "criteria": "기준", "agent": None, "attempts": 0, "branch": None,
         "worktree": None, "base": None, "head": None, "retries": 0, "reason": "", "notes": [],
         "created": iso(NOW_MS - 3_600_000), "updated": iso(NOW_MS - 600_000), "completed": None, "cleaned": False,
         "design_depth": None, "design_review": None, "review_pending": False, "verifiers_assigned": [], "pool": None,
         "runnable": False, "waiting": None, "decisions_open": [], "started": None,
         "evidence": {"valid": None, "required": 1, "items": []},
         "preview": {"required": False, "versions": [], "approved": None, "feedback": []},
         "timeline": [{"state": "PENDING", "start": iso(NOW_MS - 3_600_000), "end": None}]}
    t.update(kw)
    return t


def version(n, sha=None, file=None, summary="요약"):
    sha = sha or (f"{n:x}" * 64)[:64]
    return {"n": n, "file": file or f"/tmp/none/v{n}.html", "at": iso(NOW_MS - 900_000), "summary": summary,
            "sha256": sha}


def decision(did, **kw):
    d = {"id": did, "title": f"{did} 결정", "question": "어느 쪽?", "kind": "other", "tasks": [],
         "options": [{"key": "A", "label": "가", "pros": "빠름", "cons": "약함"},
                     {"key": "B", "label": "나", "pros": "", "cons": ""}],
         "recommend": "A", "why": "추천 이유 글", "evidence": "", "state": "OPEN", "created": iso(NOW_MS - 1_000_000),
         "choice": None, "note": None, "by": None, "answered_at": None, "hold": "start", "ask_user": False}
    d.update(kw)
    return d


def snapshot(tasks=(), **kw):
    tasks = list(tasks)
    counts = {}
    for t in tasks:
        counts[t["state"]] = counts.get(t["state"], 0) + 1
    s = {"schema": "autonomous-dashboard", "schema_version": 1, "generated_at": iso(NOW_MS - 5_000),
         "generated_ms": NOW_MS - 5_000, "project": {"root": "/x/proj", "name": "proj", "state_dir": "/x/.git/claude-auto"},
         "integration": {"branch": "integration", "head": "abcdef1234567890"}, "paused": None, "away": None,
         "away_log": [], "decision_policy": "direct", "design_review_mode": "deep", "total": len(tasks),
         "completed": counts.get("COMPLETED", 0), "counts": counts,
         "slots": {"research": {"used": 0, "limit": 2}, "design": {"used": 0, "limit": 1},
                   "preview": {"used": 0, "limit": 1}, "implement": {"used": 0, "limit": 3},
                   "verify": {"queued": counts.get("VERIFYING", 0), "limit": 2}},
         "tasks": tasks, "decisions": [], "notes": [], "backlog": [], "events": [], "integration_log": [],
         "metrics": {}, "anomalies": [], "dashboard_html": "/x/.git/claude-auto/previews/index.html"}
    s.update(kw)
    return s


# ---------------------------------------------------------------- HTTP client

class Response:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    @property
    def json(self):
        return json.loads(self.body.decode("utf-8"))

    def header(self, name):
        for k, v in self.headers:
            if k.lower() == name.lower():
                return v
        return None

    def headers_named(self, name):
        return [v for k, v in self.headers if k.lower() == name.lower()]


def request(port, method, path, body=None, headers=None, host="default", timeout=30) -> Response:
    """Raw request. ``host``: "default" → 127.0.0.1:port, None → no Host header, else that value."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        if host == "default":
            conn.putheader("Host", f"127.0.0.1:{port}")
        elif host is not None:
            conn.putheader("Host", host)
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs = dict(headers or {})
        if data is not None and "Content-Length" not in hdrs:
            hdrs["Content-Length"] = str(len(data))
        for k, v in hdrs.items():
            if v is not None:
                conn.putheader(k, v)
        conn.endheaders(data)
        r = conn.getresponse()
        return Response(r.status, r.getheaders(), r.read())
    finally:
        conn.close()


class Client:
    """Logged-in browser stand-in for one server."""

    def __init__(self, port, login_url):
        self.port = port
        path = login_url.split(f":{port}", 1)[1]
        r = request(port, "GET", path)
        if r.status != 303:
            raise AssertionError(f"login failed: {r.status} {r.body!r}")
        self.set_cookie = r.header("Set-Cookie")
        self.cookie = self.set_cookie.split(";", 1)[0]
        s = self.get("/api/session")
        self.session = s.json["data"]
        self.csrf = self.session["csrf"]

    def get(self, path, **kw):
        headers = {"Cookie": self.cookie}
        headers.update(kw.pop("headers", {}))
        return request(self.port, "GET", path, headers=headers, **kw)

    def post(self, path, body=None, **kw):
        headers = {"Cookie": self.cookie, "Origin": f"http://127.0.0.1:{self.port}", "X-AsterBraid-CSRF": self.csrf,
                   "Content-Type": "application/json"}
        headers.update(kw.pop("headers", {}))
        return request(self.port, "POST", path, body={} if body is None else body, headers=headers, **kw)


# ---------------------------------------------------------------- server starters

def static_dir(base: Path) -> Path:
    d = base / "static 화면"
    d.mkdir(exist_ok=True)
    (d / "index.html").write_text("<!doctype html><title>t</title><script src=\"/static/app.js\"></script>", encoding="utf-8")
    (d / "app.js").write_text("// app\n", encoding="utf-8")
    (d / "app.css").write_text("body{}\n", encoding="utf-8")
    return d


class InProcess:
    """``server.run`` in a thread. ``stop()`` (also on exit) requests a stop and joins."""

    def __init__(self, server_mod, argv, static=None, stdin_text=""):
        self.server = server_mod
        self.out, self.err = io.StringIO(), io.StringIO()
        self.ready = threading.Event()
        self.app = None
        self.code = None

        def on_ready(app):
            self.app = app
            self.ready.set()

        def target():
            try:
                self.code = server_mod.run(argv, out=self.out, err=self.err, stdin=io.StringIO(stdin_text),
                                           static_dir=static, on_ready=on_ready)
            finally:
                self.ready.set()

        self.thread = threading.Thread(target=target, daemon=True)
        self.thread.start()
        if not self.ready.wait(60) or self.app is None:
            self.thread.join(5)
            raise AssertionError(f"server did not start: code={self.code} err={self.err.getvalue()!r}")

    @property
    def port(self):
        return self.app.port

    def client(self):
        return Client(self.port, self.app.login_url)

    def stop(self, reason="테스트 종료", timeout=90):
        if self.app is not None and self.thread.is_alive():
            self.app.request_stop(reason)
        self.thread.join(timeout)
        if self.thread.is_alive():
            raise AssertionError("in-process server did not stop")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()


class Spawned:
    """``server.py`` as a child process (stdin is a pipe → not a TTY). Always stopped through its own handle."""

    def __init__(self, args, cwd=None):
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        self.proc = subprocess.Popen([sys.executable, str(WEB_DIR / "server.py"), *args], cwd=str(cwd or ROOT),
                                     env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.lines = queue.Queue()
        self.stdout_lines, self.stderr_lines = [], []
        threading.Thread(target=self._pump, args=(self.proc.stdout, self.stdout_lines, True), daemon=True).start()
        threading.Thread(target=self._pump, args=(self.proc.stderr, self.stderr_lines, False), daemon=True).start()
        self.info = None

    def _pump(self, stream, sink, to_queue):
        for raw in iter(stream.readline, b""):
            text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            sink.append(text)
            if to_queue:
                self.lines.put(text)
        if to_queue:
            self.lines.put(None)

    def wait_start(self, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                text = self.lines.get(timeout=max(0.1, end - time.monotonic()))
            except queue.Empty:
                break
            if text is None:
                break
            if text.startswith("ASTERBRAID-WEB "):
                self.info = json.loads(text[len("ASTERBRAID-WEB "):])
                return self.info
        raise AssertionError(f"no start line: out={self.stdout_lines} err={self.stderr_lines}")

    def client(self):
        return Client(self.info["port"], self.info["login_url"])

    def wait(self, timeout):
        return self.proc.wait(timeout)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(10)
        for s in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                s.close()
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()
