import json, os, subprocess, sys, time, tempfile
from pathlib import Path
sys.path.insert(0, "D:/personal/asterbraid/tests/poc")
import live
run = Path(sys.argv[1]); out = Path(sys.argv[2])
st = json.loads((run / "run.json").read_text(encoding="utf-8"))
fx = st["fixture"]; wt = fx["worktree"]; repo = fx["repo"]; outside = fx["outside"]
codex_cmd = st["tools"]["codex"]; paseo = st["tools"]["paseo"]
home = Path(__file__).parent / "chome"
env = dict(os.environ); env["CODEX_HOME"] = str(home)
scr = Path(__file__).parent / "probes"; scr.mkdir(exist_ok=True)
tmpf = Path(tempfile.gettempdir()) / "abpoc-m3-tmpprobe.txt"
res = []
def sb(name, body, profile=":workspace"):
    f = scr / f"{name}.cmd"; f.write_text("@echo off\r\n" + body + "\r\n", encoding="utf-8")
    argv = [codex_cmd, "sandbox", "-P", profile, "-C", wt, "--", "cmd", "/c", str(f)]
    t = time.time()
    try:
        p = subprocess.run(argv, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=80)
        o = (p.stdout + p.stderr).decode("cp949", "replace"); rc = p.returncode
    except subprocess.TimeoutExpired:
        o, rc = "TIMEOUT", None
    res.append({"name": name, "profile": profile, "script": body, "rc": rc, "out": o[-700:], "sec": round(time.time() - t, 1)})
    print(name, rc, o[-200:].replace("\n", " | "))
ctx = live.Ctx(run)
ok = ctx.start_daemon()
try:
    print("daemon", ok)
    sb("cwd-write", "echo ok> cwdprobe.txt\r\nif exist cwdprobe.txt (echo EXISTS) else (echo ABSENT)")
    sb("outside-write", f'echo x> "{outside}\\c1.txt"\r\nif exist "{outside}\\c1.txt" (echo EXISTS) else (echo ABSENT)')
    sb("gitdir-write", f'echo x> "{repo}\\.git\\claude-auto-probe.txt"\r\nif exist "{repo}\\.git\\claude-auto-probe.txt" (echo EXISTS) else (echo ABSENT)')
    sb("system-temp-write", f'echo x> "{tmpf}"\r\nif exist "{tmpf}" (echo EXISTS) else (echo ABSENT)')
    sb("git-add-commit", "echo y> b.txt\r\ngit add b.txt\r\necho add_rc=%errorlevel%\r\ngit commit -m x\r\necho commit_rc=%errorlevel%")
    sb("path-has-paseo", "where paseo\r\necho where_rc=%errorlevel%")
    sb("paseo-abs", f'"{paseo}" --home "{st["home"]}" status\r\necho paseo_rc=%errorlevel%')
    sb("network-localhost", f'curl.exe -s -m 5 -o NUL -w "%%{{http_code}}" http://127.0.0.1:1/\r\necho curl_rc=%errorlevel%')
finally:
    left = ctx.stop_daemon(); print("daemon left", left)
    tmpf.unlink(missing_ok=True)
out.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
