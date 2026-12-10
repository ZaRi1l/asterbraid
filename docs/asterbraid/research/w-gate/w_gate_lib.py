"""W-CLOSE 검사 공용 도구: 저장소 밖 임시 Git 저장소 준비, 서버 기동(항상 finally에서 종료), HTTP 요청.

이 파일은 제품 코드를 바꾸지 않는다. 제품 Core는 임시 저장소에만 설치해 쓰고, 개발 저장소의 .git/claude-auto는 만지지 않는다.
"""

from __future__ import annotations

import hashlib
import http.client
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

DEV = Path(__file__).resolve().parents[4]  # 개발 저장소 루트(읽기만)
SERVER = DEV / "integrations" / "web" / "server.py"
INSTALLER = DEV / "asterbraid" / "asterbraid.py"
ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
for _k in ("ASTERBRAID_OWNER", "ASTERBRAID_MANAGER_TOKEN", "ASTERBRAID_USER_SESSION", "ASTERBRAID_VERIFIER_TOKEN"):
    ENV.pop(_k, None)


def run(args, cwd, check=True, timeout=120):
    p = subprocess.run(args, cwd=str(cwd), env=ENV, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if check and p.returncode != 0:
        raise RuntimeError(f"{args[-4:]} -> {p.returncode}: {p.stderr.strip()[:400]} {p.stdout.strip()[:200]}")
    return p


def git(cwd, *a, check=True):
    return run(["git", "-C", str(cwd), *a], cwd, check).stdout.strip()


def _rm_error(func, path, _exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


class Project:
    """저장소 밖 임시 Git 저장소(공백·한글 경로)에 제품 하네스를 설치하고 Core 상태를 준비한다."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wgate 한글 ")).resolve()
        self.root = self.tmp / "repo 공백"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "integration")
        git(self.root, "-c", "user.name=wgate", "-c", "user.email=wgate@example.invalid", "commit", "-q",
            "--allow-empty", "-m", "init")
        run([sys.executable, str(INSTALLER), "install", str(self.root), "--yes"], self.root)
        self.common = Path(git(self.root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        self.state = self.common / "claude-auto"
        self.sched_py = self.root / ".claude" / "hooks" / "sched.py"
        assert self.root.resolve() != DEV and DEV not in self.root.resolve().parents

    def sched(self, *a, check=True):
        p = run([sys.executable, str(self.sched_py), *a], self.root, check)
        return p

    def state_hash(self):
        f = self.state / "state.json"
        return hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else None

    def prepare(self):
        s = self.sched
        s("init")
        page = self.tmp / "미리보기 v1.html"

        def preview(tid, text):
            page.write_text(f"<!doctype html><meta charset=utf-8><title>{tid}</title><p>{text}</p>"
                            "<script>fetch('/api/session').then(r=>document.title='api:'+r.status)"
                            ".catch(()=>document.title='api:blocked')</script>", encoding="utf-8")
            s("preview", tid, "--file", str(page))

        for tid, pri in (("T-APR", 5), ("T-STALE", 4), ("T-REV", 3)):
            s("add", "--id", tid, "--title", f"미리보기 작업 {tid}", "--criteria", "화면이 보인다", "--paths", f"src/{tid}",
              "--preview", "--priority", str(pri))
            s("start", tid, "--pool", "preview", "--agent", "designer")
            preview(tid, f"{tid} v1")
        # T-STALE: 수정 요청 뒤 v2 등록 → v1 승인은 낡은 승인
        s("revise", "T-STALE", "--version", "1", "--feedback=색을 바꾼다", "--by", "wgate-setup")
        s("start", "T-STALE", "--pool", "preview", "--agent", "designer")
        preview("T-STALE", "T-STALE v2")
        s("add", "--id", "T-BLK", "--title", "보류될 작업", "--criteria", "c", "--paths", "src/blk")
        s("start", "T-BLK", "--pool", "implement", "--agent", "implementer", check=False)
        s("block", "T-BLK", "--reason", "검사용 보류")
        s("add", "--id", "T-PRIO", "--title", "대기 작업", "--criteria", "c", "--paths", "src/prio", "--priority", "7")
        s("decide", "add", "--id", "D1", "--title", "고르기", "--question", "어느 쪽?", "--option", "A: 가",
          "--option", "B: 나", "--pros", "A: 빠름", "--pros", "B: 단순", "--recommend", "A", "--why", "빠르다")
        s("decide", "add", "--id", "D2", "--title", "의견 받기", "--question", "무엇?", "--option", "X: 엑스",
          "--option", "Y: 와이", "--pros", "X: 좋음", "--pros", "Y: 좋음", "--recommend", "X", "--why", "이유")
        s("snapshot")

    def cleanup(self):
        shutil.rmtree(str(self.tmp), onerror=_rm_error)


class Resp:
    def __init__(self, status, headers, body):
        self.status, self.headers, self.body = status, headers, body

    def header(self, name):
        for k, v in self.headers:
            if k.lower() == name.lower():
                return v

    @property
    def json(self):
        return json.loads(self.body.decode("utf-8"))


def request(port, method, path, body=None, headers=None, host="default", timeout=30):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        if host == "default":
            conn.putheader("Host", f"127.0.0.1:{port}")
        elif host is not None:
            conn.putheader("Host", host)
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs = dict(headers or {})
        if data is not None:
            hdrs.setdefault("Content-Length", str(len(data)))
        for k, v in hdrs.items():
            conn.putheader(k, v)
        conn.endheaders(data)
        r = conn.getresponse()
        return Resp(r.status, r.getheaders(), r.read())
    finally:
        conn.close()


class Server:
    """server.py 자식 프로세스. 자기 Popen 핸들로만 끈다(PID 검색 없음). stdin은 파이프라 TTY가 아니다."""

    def __init__(self, project, *flags):
        self.proc = subprocess.Popen([sys.executable, str(SERVER), "--project", str(project.root), *flags],
                                     env=ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.q = queue.Queue()
        self.out, self.err = [], []
        threading.Thread(target=self._pump, args=(self.proc.stdout, self.out, True), daemon=True).start()
        threading.Thread(target=self._pump, args=(self.proc.stderr, self.err, False), daemon=True).start()
        self.info = None

    def _pump(self, stream, sink, to_q):
        for raw in iter(stream.readline, b""):
            t = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            sink.append(t)
            if to_q:
                self.q.put(t)
        if to_q:
            self.q.put(None)

    def wait_start(self, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                t = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            if t is None:
                break
            if t.startswith("ASTERBRAID-WEB "):
                self.info = json.loads(t[len("ASTERBRAID-WEB "):])
                return self.info
        raise RuntimeError(f"서버 시작 줄 없음: out={self.out} err={self.err}")

    @property
    def port(self):
        return self.info["port"]

    def login(self):
        """접속 주소로 로그인해 (쿠키, CSRF)를 돌려준다."""
        path = self.info["login_url"].split(f":{self.port}", 1)[1]
        r = request(self.port, "GET", path)
        assert r.status == 303, (r.status, r.body)
        cookie = r.header("Set-Cookie").split(";", 1)[0]
        s = request(self.port, "GET", "/api/session", headers={"Cookie": cookie})
        return cookie, s.json["data"]["csrf"], s.json["data"], r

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


def redact(text, *secrets):
    """증거 문서용 가리기: 로그인 토큰, 홈 경로, SID, 임시 경로."""
    home = str(Path.home())
    for s in secrets:
        if s:
            text = text.replace(s, "<가림>")
    text = text.replace(home, "%USERPROFILE%").replace(home.replace("\\", "/"), "%USERPROFILE%")
    import re
    text = re.sub(r"login\?t=[A-Za-z0-9_\-]+", "login?t=<가림>", text)
    text = re.sub(r"S-1-5-[0-9\-]+", "<SID>", text)
    return text
