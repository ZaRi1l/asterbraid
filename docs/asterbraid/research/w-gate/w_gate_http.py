"""W-CLOSE: HTTP negative·행동 기록·수명 검사. 저장소 밖 임시 저장소에서 서버를 띄우고 finally에서 끈다.

실행: uv run --no-project --offline python docs/asterbraid/research/w-gate/w_gate_http.py
출력: 항목별 PASS/FAIL 줄(JSON 결과는 같은 폴더 http-result.json). 로그인 토큰·쿠키·CSRF 값은 쓰지 않는다.
"""
import json
import socket
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from w_gate_lib import *  # noqa

results = []


def check(name, ok, detail=""):
    results.append({"name": name, "result": "PASS" if ok else "FAIL", "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (" — " + detail if detail else ""), flush=True)


def code(r):
    try:
        return r.json["error"]["code"]
    except Exception:
        return None


def port_closed(port):
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def dev_mark():
    d = DEV / ".git" / "claude-auto"
    return {n: ((d / n).stat().st_mtime_ns if (d / n).exists() else None) for n in ("state.json", "dashboard.json")}


def hdr(cookie, port, csrf=None, origin="default", ctype="application/json"):
    h = {"Cookie": cookie, "Content-Type": ctype}
    if origin == "default":
        h["Origin"] = f"http://127.0.0.1:{port}"
    elif origin is not None:
        h["Origin"] = origin
    if csrf:
        h["X-AsterBraid-CSRF"] = csrf
    return h


def main():
    import subprocess
    print("python", sys.version.split()[0], "| playwright-cli n/a here | server", SERVER.relative_to(DEV))
    print("git", git(DEV, "log", "-1", "--format=%h"), "branch", git(DEV, "branch", "--show-current"))
    mark0 = dev_mark()
    proj = Project()
    servers = []
    ports = []
    try:
        proj.prepare()
        print("임시 저장소 준비 완료(경로에 공백·한글, 개발 저장소 밖)")

        # ---- A. 테스트 모드 서버: negative + 행동
        srv = Server(proj, "--test-mode", "--max-seconds", "120", "--idle-seconds", "120")
        servers.append(srv)
        info = srv.wait_start()
        port = srv.port
        ports.append(port)
        check("서버 빈 포트·loopback", port not in (8000, 80) and info["login_url"].startswith("http://127.0.0.1:"),
              f"port={port} mode={info['mode']} by={info['by']}")
        check("정적 화면 쿠키 없이 로드", request(port, "GET", "/").status == 200)
        h0 = proj.state_hash()

        # token 없음
        r = request(port, "GET", "/login")
        check("N 토큰 없음: /login", r.status == 403 and code(r) in (None, "login"), f"status={r.status}")
        r = request(port, "GET", "/login?t=wrong")
        check("N 틀린 토큰: /login?t=wrong", r.status == 403, f"status={r.status}")
        r = request(port, "GET", "/api/view")
        check("N 쿠키 없음: /api/view", r.status == 401 and code(r) == "auth", f"status={r.status} code={code(r)}")
        r = request(port, "GET", "/api/view", headers={"Cookie": f"ab_web_{port}=wrong"})
        check("N 틀린 쿠키: /api/view", r.status == 401, f"status={r.status}")
        r = request(port, "POST", "/api/actions/pause", body={}, headers={"Origin": f"http://127.0.0.1:{port}",
                    "Content-Type": "application/json", "X-AsterBraid-CSRF": "x"})
        check("N 토큰·쿠키 없이 변경 POST", r.status == 401, f"status={r.status} code={code(r)}")

        cookie, csrf, sess, login_resp = srv.login()
        sc = login_resp.header("Set-Cookie")
        check("로그인 쿠키 속성(HttpOnly, SameSite=Strict, 만료 없음)",
              "HttpOnly" in sc and "SameSite=Strict" in sc and "Max-Age" not in sc and "Expires" not in sc, sc.split("=")[0])
        path = info["login_url"].split(f":{port}", 1)[1]
        r = request(port, "GET", path)
        check("N 일회용 주소 재사용 거부", r.status == 403, f"status={r.status}")
        check("세션: test 모드, by web-test", sess["mode"] == "test" and sess["by"] == "web-test", f"mode={sess['mode']} by={sess['by']}")

        # Host
        for host in (f"evil.example:{port}", f"127.0.0.1:{port + 1}", "evil.example", None):
            r = request(port, "GET", "/api/view", host=host, headers={"Cookie": cookie})
            check(f"N 비loopback Host {host!r}: /api/view", r.status == 403 and code(r) == "host", f"status={r.status} code={code(r)}")
        r = request(port, "GET", "/", host=f"evil.example:{port}")
        check("N 비loopback Host: 정적 /", r.status == 403, f"status={r.status}")
        r = request(port, "POST", "/api/actions/pause", body={}, host=f"evil.example:{port}",
                    headers=hdr(cookie, port, csrf, origin=f"http://evil.example:{port}"))
        check("N 비loopback Host: 변경 POST", r.status == 403 and code(r) == "host", f"status={r.status}")
        r = request(port, "GET", "/api/view", host=f"localhost:{port}", headers={"Cookie": cookie})
        check("localhost Host는 허용(대조)", r.status == 200, f"status={r.status}")

        # CSRF
        r = request(port, "POST", "/api/actions/pause", body={}, headers=hdr(cookie, port, None))
        check("N CSRF 없음", r.status == 403 and code(r) == "csrf", f"status={r.status} code={code(r)}")
        r = request(port, "POST", "/api/actions/pause", body={}, headers=hdr(cookie, port, "wrong"))
        check("N CSRF 틀림", r.status == 403 and code(r) == "csrf", f"status={r.status} code={code(r)}")
        # Origin
        for o in (None, "http://evil.example", "null", f"http://127.0.0.1:{port + 1}"):
            r = request(port, "POST", "/api/actions/pause", body={}, headers=hdr(cookie, port, csrf, origin=o))
            check(f"N 잘못된 Origin {o!r}", r.status == 403 and code(r) == "origin", f"status={r.status} code={code(r)}")
        # CORS preflight
        r = request(port, "OPTIONS", "/api/actions/approve", headers={"Origin": "http://evil.example",
                    "Access-Control-Request-Method": "POST"})
        check("N CORS preflight 거부(405, Access-Control 헤더 없음)", r.status == 405 and not any(
            k.lower().startswith("access-control") for k, _ in r.headers), f"status={r.status}")
        # 본문
        for name, body, ctype, exp in (("by 키", {"task": "T-APR", "version": 1, "by": "user"}, "application/json", 400),
                                        ("sha 키", {"task": "T-APR", "version": 1, "sha": "0" * 16}, "application/json", 400),
                                        ("text/plain", b"{}", "text/plain", 415)):
            r = request(port, "POST", "/api/actions/approve", body=body, headers=hdr(cookie, port, csrf, ctype=ctype))
            check(f"N 본문 거부: {name}", r.status == exp, f"status={r.status} code={code(r)}")
        # 최신 아닌 미리보기 승인
        r = request(port, "POST", "/api/actions/approve", body={"task": "T-STALE", "version": 1}, headers=hdr(cookie, port, csrf))
        check("N 최신이 아닌 미리보기 승인(T-STALE v1, 최신 v2)", r.status == 409 and code(r) == "precheck",
              f"status={r.status} message={r.json['error']['message']}")
        r = request(port, "POST", "/api/actions/approve", body={"task": "T-STALE", "version": 9}, headers=hdr(cookie, port, csrf))
        check("N 없는 버전 승인(T-STALE v9)", r.status == 409 and code(r) == "precheck", f"message={r.json['error']['message']}")
        check("negative 전체 뒤 Core state.json 해시 불변", proj.state_hash() == h0, "sha256 앞 12자 " + (h0 or "")[:12])

        # 미리보기 샌드박스
        v = request(port, "POST", "/api/dashboard", body={}, headers=hdr(cookie, port, csrf))
        href = v.json["data"]["href"] if v.status == 200 else None
        if href:
            pr = request(port, "GET", href)
            csp = pr.header("Content-Security-Policy")
            check("미리보기 대시보드 CSP sandbox, 쿠키 없이 열림", pr.status == 200 and csp and csp.startswith("sandbox"), f"csp={csp}")
        else:
            check("미리보기 대시보드 CSP sandbox", False, f"status={v.status}")
        r = request(port, "GET", "/previews/" + "0" * 32 + "/T-APR/v1.html")
        check("N 틀린 미리보기 키 404", r.status == 404, f"status={r.status}")

        # 행동(긍정): 기록과 by
        r = request(port, "POST", "/api/actions/approve", body={"task": "T-APR", "version": 1}, headers=hdr(cookie, port, csrf))
        check("행동 승인(T-APR v1, 최신)", r.status == 200, f"status={r.status}")
        r = request(port, "POST", "/api/actions/decide-answer", body={"decision": "D1", "choice": "B"}, headers=hdr(cookie, port, csrf))
        check("행동 결정 답(D1→B)", r.status == 200, f"status={r.status}")
        r = request(port, "POST", "/api/actions/decide-comment", body={"decision": "D2", "note": "다른 안도 보고 싶다 ✎"}, headers=hdr(cookie, port, csrf))
        check("행동 결정 의견(D2)", r.status == 200, f"status={r.status}")
        r = request(port, "POST", "/api/actions/revise", body={"task": "T-REV", "version": 1, "feedback": "제목을 크게"}, headers=hdr(cookie, port, csrf))
        check("행동 수정 요청(T-REV v1)", r.status == 200, f"status={r.status}")
        st = json.loads((proj.state / "state.json").read_text(encoding="utf-8"))
        t = st["tasks"]
        check("Core 기록 by: approval.by == web-test", t["T-APR"]["preview"]["approval"]["by"] == "web-test",
              f"approval.by={t['T-APR']['preview']['approval']['by']}")
        check("Core 기록 by: decision.by == web-test", st["decisions"]["D1"]["by"] == "web-test", f"by={st['decisions']['D1']['by']} choice={st['decisions']['D1']['choice']}")
        cm = st["decisions"]["D2"]["comments"][-1]
        check("Core 기록 by: comment.by == web-test, 결정은 열린 채", cm["by"] == "web-test" and st["decisions"]["D2"]["state"] == "OPEN", f"by={cm['by']} state={st['decisions']['D2']['state']}")
        fb = t["T-REV"]["preview"]["feedback"][-1]
        check("Core 기록 by: feedback.by == web-test", fb["by"] == "web-test", f"by={fb['by']}")
        r = request(port, "POST", "/api/actions/approve", body={"task": "T-APR", "version": 1}, headers=hdr(cookie, port, csrf))
        check("N 이미 승인된 것 다시 승인 거부", r.status == 409, f"status={r.status} message={r.json['error']['message']}")
        # 화면 모델에 기록이 보인다
        v = request(port, "GET", "/api/view?tab=activity", headers={"Cookie": cookie})
        check("활동 탭에 결정 기록(web-test) 표시", "web-test" in v.body.decode("utf-8"))
        # 끄기: 화면에서 끔
        r = request(port, "POST", "/api/shutdown", body={}, headers=hdr(cookie, port, csrf))
        try:
            rc = srv.proc.wait(15)
        except subprocess.TimeoutExpired:
            rc = None
        check("shutdown 엔드포인트: 응답 200 뒤 exit 0", r.status == 200 and rc == 0, f"status={r.status} exit={rc}")
        check("shutdown 뒤 종료 줄", any("종료: 화면에서 끔" in l for l in srv.out), "; ".join(l for l in srv.out if "종료" in l))
        check("shutdown 뒤 포트 닫힘", port_closed(port))

        # ---- B. 비TTY(기본 모드): 읽기 전용
        srv2 = Server(proj)
        servers.append(srv2)
        info2 = srv2.wait_start()
        ports.append(srv2.port)
        c2, csrf2, sess2, _ = srv2.login()
        check("비TTY(stdin 파이프) 서버는 read-only", info2["mode"] == "read-only" and sess2["mode"] == "read-only" and sess2["by"] is None,
              f"mode={info2['mode']} reason={sess2['read_only_reason']}")
        h1 = proj.state_hash()
        for kind, body in (("approve", {"task": "T-STALE", "version": 2}), ("pause", {}), ("decide-answer", {"decision": "D2", "choice": "X"})):
            r = request(srv2.port, "POST", f"/api/actions/{kind}", body=body, headers=hdr(c2, srv2.port, csrf2))
            check(f"N 비TTY 변경 시도 {kind}", r.status == 403 and code(r) == "read_only", f"status={r.status} code={code(r)}")
        check("비TTY 변경 시도 뒤 state.json 해시 불변", proj.state_hash() == h1)
        v = request(srv2.port, "GET", "/api/view?tab=decisions", headers={"Cookie": c2})
        check("비TTY에서 읽기(view)는 됨", v.status == 200)
        r = request(srv2.port, "POST", "/api/shutdown", body={}, headers=hdr(c2, srv2.port, csrf2))
        check("읽기 전용도 shutdown 가능", r.status == 200 and srv2.proc.wait(15) == 0)

        # ---- C. --max-seconds 자기 종료
        srv3 = Server(proj, "--test-mode", "--max-seconds", "5")
        servers.append(srv3)
        srv3.wait_start()
        ports.append(srv3.port)
        t0 = time.monotonic()
        try:
            rc = srv3.proc.wait(20)
        except subprocess.TimeoutExpired:
            rc = None
        check("--max-seconds 5: 스스로 종료 exit 0", rc == 0, f"exit={rc} {time.monotonic() - t0:.1f}s")
        check("--max-seconds 종료 줄", any("종료: 최대 실행 시간" in l for l in srv3.out), "; ".join(l for l in srv3.out if "종료" in l))
        # ---- D. 옵션 거부
        for args, label in ((["--port", "80"], "--port 80"), (["--read-only", "--test-mode"], "--read-only+--test-mode"),
                            (["--max-seconds", "0"], "--max-seconds 0")):
            p = subprocess.run([sys.executable, str(SERVER), "--project", str(proj.root), *args], env=ENV, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            check(f"옵션 거부 {label}", p.returncode == 2 and "시작 거부" in p.stderr, f"exit={p.returncode}")
        # 제품 Core: 비TTY에서 사용자 세션 열기는 거부(웹이 읽기 전용으로 내려가는 근거)
        p = proj.sched("user-session", "open", "--minutes", "1", check=False)
        check("제품 Core: 비TTY에서 user-session open 거부(exit 2)", p.returncode == 2, f"exit={p.returncode} stderr={p.stderr.strip()[:120]}")
        p = proj.sched("owner", "status", check=False)
        try:
            own = json.loads(p.stdout)
        except ValueError:
            own = {}
        check("제품 Core: owner status가 legacy-claude를 돌려줌(화면 에이전트 탭 표시의 원천)", p.returncode == 0 and own.get("kind") == "legacy-claude", f"exit={p.returncode} kind={own.get('kind')}")
        # 임시 폴더 밖 저장소에서 --test-mode 거부: 개발 저장소 자체는 임시 폴더 밖이다(읽기만, 상태 안 건드림)
        p = subprocess.run([sys.executable, str(SERVER), "--project", str(DEV), "--test-mode"], env=ENV, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        check("--test-mode는 임시 폴더 밖 저장소에서 시작 거부", p.returncode == 2 and "임시 폴더" in p.stderr, f"exit={p.returncode} {p.stderr.strip()[:80]}")
    finally:
        for s in servers:
            s.stop()
        left = [s.proc.pid for s in servers if s.proc.poll() is None]
        open_ports = [p for p in ports if not port_closed(p)]
        proj.cleanup()
        check("남은 서버 프로세스 없음, 남은 열린 포트 없음", not left and not open_ports, f"left={left} open={open_ports}")
        check("임시 저장소 삭제됨", not proj.tmp.exists())
        same = dev_mark() == mark0
        results.append({"name": "개발 저장소 .git/claude-auto state.json·dashboard.json mtime", "result": "INFO",
                        "detail": "변경 없음" if same else "변경됨: 동시에 도는 개발 하네스 작업의 쓰기로 추정(이 검사의 프로세스는 모두 임시 저장소만 대상), 귀속 증명 불가"})
        print("INFO 개발 저장소 state mtime:", "변경 없음" if same else "변경됨(동시 개발 하네스 쓰기로 추정)")
        (HERE / "http-result.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"합계 PASS {sum(r['result'] == 'PASS' for r in results)} / FAIL {sum(r['result'] == 'FAIL' for r in results)}")


main()
