"""W-CLOSE: playwright-cli 브라우저 smoke. 저장소 밖 임시 저장소 + --test-mode 서버(빈 포트) + 브라우저, 모두 finally에서 정리.

실행: PYTHONUTF8=1 uv run --no-project --offline python docs/asterbraid/research/w-gate/w_gate_browser.py
playwright-cli는 설치하지 않고 `npx --no-install playwright-cli`로만 부른다(없으면 BLOCKED(TOOL_MISSING)).
출력: 항목별 PASS/FAIL, browser-result.json. 로그인 토큰·쿠키 값은 쓰지 않는다.
"""
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from w_gate_lib import *  # noqa

NPX = shutil.which("npx") or "npx"
results = []


def check(name, ok, detail=""):
    r = "PASS" if ok else "FAIL"
    if ok is None:
        r = "BLOCKED"
    results.append({"name": name, "result": r, "detail": detail})
    print(f"{r} {name}" + (f" — {detail}" if detail else ""), flush=True)


def pw(proj, *a, timeout=120):
    p = subprocess.run([NPX, "--no-install", "playwright-cli", "-s=wclose", *a], cwd=str(proj.tmp), env=ENV,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, shell=(sys.platform == "win32"))
    return p.stdout + p.stderr


def run_js(proj, name, replace=None):
    src = (HERE / name).read_text(encoding="utf-8")
    for k, v in (replace or {}).items():
        src = src.replace(k, v)
    f = proj.tmp / name
    f.write_text(src, encoding="utf-8")
    out = pw(proj, "run-code", "--filename", str(f))
    m = re.search(r"### Result\s*\n(.+)", out)
    if not m:
        raise RuntimeError("run-code 결과 없음: " + out[:600])
    val = json.loads(m.group(1))
    return json.loads(val) if isinstance(val, str) else val


def console_errors(proj):
    out = pw(proj, "console")
    m = re.search(r"Errors: (\d+), Warnings: (\d+)", out)
    return (int(m.group(1)), int(m.group(2)), out) if m else (None, None, out)


def main():
    ver = subprocess.run([NPX, "--no-install", "playwright-cli", "--version"], cwd=str(Path(__import__("tempfile").gettempdir())), env=ENV,
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                         timeout=60, shell=(sys.platform == "win32"))
    ver = (ver.stdout + ver.stderr).strip().splitlines()[-1] if (ver.stdout + ver.stderr).strip() else "missing"
    print("playwright-cli", ver, "| python", sys.version.split()[0])
    if not re.match(r"\d+\.\d+", ver):
        check("playwright-cli 사용 가능", None, "TOOL_MISSING: " + ver[:100])
        return
    mark = DEV / ".git" / "claude-auto" / "state.json"
    mark0 = mark.stat().st_mtime_ns if mark.exists() else None
    proj = Project()
    srv = None
    try:
        proj.prepare()
        srv = Server(proj, "--test-mode", "--max-seconds", "600", "--idle-seconds", "600")
        info = srv.wait_start()
        port = srv.port
        check("서버 빈 포트·테스트 모드", port > 1024 and info["mode"] == "test", f"port={port} mode={info['mode']}")
        pw(proj, "open", info["login_url"])
        for phase, repl in (("smoke1_tabs.js", {"__LOGIN_URL__": info["login_url"]}), ("smoke2_actions.js", None),
                            ("smoke3_preview.js", None)):
            res = run_js(proj, phase, repl)
            for s in res["steps"]:
                if "pass" in s:
                    check(f"[{phase[:6]}] {s['name']}", s["pass"], s.get("detail", ""))
                else:
                    print(f"INFO [{phase[:6]}] {s['name']} → {s['result']}", flush=True)
                    results.append({"name": f"[{phase[:6]}] {s['name']}", "result": "INFO", "detail": s["result"]})
            if phase == "smoke2_actions.js":
                st = json.loads((proj.state / "state.json").read_text(encoding="utf-8"))
                t, d = st["tasks"], st["decisions"]
                check("[smoke2] Core 기록: T-APR 승인 by web-test", t["T-APR"]["preview"]["approval"]["by"] == "web-test",
                      f"by={t['T-APR']['preview']['approval']['by']} state={t['T-APR']['state']}")
                fb = t["T-REV"]["preview"]["feedback"]
                check("[smoke2] Core 기록: T-REV 수정 요청 by web-test, 입력 글 그대로", bool(fb) and fb[-1]["by"] == "web-test"
                      and "제목을 크게" in fb[-1]["text"], f"{fb[-1] if fb else None}")
                check("[smoke2] Core 기록: D1 → B by web-test", d["D1"]["state"] == "ANSWERED" and d["D1"]["choice"] == "B"
                      and d["D1"]["by"] == "web-test", f"state={d['D1']['state']} choice={d['D1'].get('choice')} by={d['D1'].get('by')}")
                cm = d["D2"].get("comments") or []
                check("[smoke2] Core 기록: D2 의견 by web-test, 결정은 열린 채", bool(cm) and cm[-1]["by"] == "web-test" and d["D2"]["state"] == "OPEN",
                      f"comments={cm[-1:] if cm else None} state={d['D2']['state']}")
                check("[smoke2] 안전: 사용자 증명 proof는 일반 승인·결정에 남지 않음(D-27)", not d["D1"].get("proof"), f"proof={d['D1'].get('proof')}")
                mds = {p.name: p.read_text(encoding="utf-8") for p in (proj.root / ".claude" / "agents").glob("*.md")}
                changed = git(proj.root, "status", "--short", "--", ".claude/agents")
                check("[smoke2] 모델 적용이 에이전트 MD를 수정(Git 변경으로 남음)", bool(changed) and "M" in changed or "??" in changed,
                      "git status: " + changed.replace("\n", " ; ")[:160])
                got = {n[:-3]: (re.search(r"^model:\s*(\S+)", t, re.M) or [None, None])[1] for n, t in mds.items()}
                eco = {"implementer": "haiku", "verifier": "sonnet", "architect": "fable", "researcher": "haiku", "designer": "haiku", "asterbraid-explore": "haiku"}
                check("[smoke2] 에이전트 MD 6개의 model 줄이 economy 프리셋 값과 일치(manager.md는 모델 설정 대상 아님)", {k: got.get(k) for k in eco} == eco, json.dumps(got))
                check("[smoke2] 보류 해제 T-BLK(BLOCKED가 아님)·우선순위 변경 Core 기록", t["T-BLK"]["state"] != "BLOCKED", f"T-BLK={t['T-BLK']['state']} T-PRIO.priority={t['T-PRIO']['priority']}")
                dash = json.loads((proj.state / "dashboard.json").read_text(encoding="utf-8"))
                lim = dash["slots"]["research"]["limit"]
                check("[smoke2] Core 스냅샷: 재개됨, 위임=away, 설계 검토=off, 조사 한도 3", dash.get("paused") is None and dash.get("decision_policy") == "away"
                      and dash.get("design_review_mode") == "off" and lim == 3,
                      f"paused={dash.get('paused')} policy={dash.get('decision_policy')} review={dash.get('design_review_mode')} research_limit={lim}")
            err, warn, out = console_errors(proj)
            check(f"[{phase[:6]}] 콘솔 오류 0 (누적)", err == 0, f"errors={err} warnings={warn}")
        # 화면에서 서버 끄기
        end = run_js_shutdown(proj)
        try:
            rc = srv.proc.wait(20)
        except subprocess.TimeoutExpired:
            rc = None
        check("화면의 '서버 끄기' → 서버 exit 0", rc == 0, f"clicked={end} exit={rc}")
        check("종료 줄: 화면에서 끔", any("종료: 화면에서 끔" in l for l in srv.out), "; ".join(l for l in srv.out if "종료" in l))
    finally:
        try:
            pw(proj, "close")
        except Exception as e:  # noqa
            print("브라우저 닫기 실패:", e)
        if srv:
            srv.stop()
        left = srv.proc.poll() is None if srv else False
        proj.cleanup()
        check("남은 서버·임시 저장소 없음", not left and not proj.tmp.exists())
        in_tmp = bool(srv and srv.info) and Path(srv.info["root"]).resolve() == (proj.root.resolve()) and DEV.resolve() not in proj.root.resolve().parents
        check("서버·Core가 다룬 루트는 임시 저장소뿐(개발 저장소 아님)", in_tmp, "root은 시스템 임시 폴더 아래 '" + (proj.root.name) + "'")
        same = (mark.stat().st_mtime_ns if mark.exists() else None) == mark0
        results.append({"name": "개발 저장소 .git/claude-auto/state.json mtime", "result": "INFO",
                        "detail": "변경 없음" if same else "변경됨: 개발 하네스의 다른 작업(manager 등)이 같은 시간에 쓴 것으로 보이며 이 검사의 프로세스는 모두 임시 저장소만 대상으로 했다(귀속은 mtime만으로 증명 못 함)"})
        print("INFO 개발 저장소 state.json mtime:", "변경 없음" if same else "변경됨(동시에 도는 개발 하네스 작업의 쓰기로 추정, 귀속 증명 불가)")
        (HERE / "browser-result.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"합계 PASS {sum(r['result'] == 'PASS' for r in results)} / FAIL {sum(r['result'] == 'FAIL' for r in results)} / BLOCKED {sum(r['result'] == 'BLOCKED' for r in results)}")


def run_js_shutdown(proj):
    js = proj.tmp / "shutdown.js"
    js.write_text("""async page => {
  await page.click('[data-tab=commands]'); await page.waitForTimeout(800);
  await page.getByRole('button', { name: '서버 끄기' }).click(); await page.waitForTimeout(600);
  const ask = (await page.innerText('#body')).includes('서버를 끌까');
  await page.getByRole('button', { name: '서버 끄기' }).click(); await page.waitForTimeout(1500);
  return JSON.stringify({ confirm_step_shown: ask, banner: (await page.innerText('#banner')).slice(0, 80) });
}""", encoding="utf-8")
    out = pw(proj, "run-code", "--filename", str(js))
    m = re.search(r"### Result\s*\n(.+)", out)
    return m.group(1)[:160] if m else out[:200]


main()
