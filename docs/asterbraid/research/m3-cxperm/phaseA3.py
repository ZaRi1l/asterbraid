import json, os, subprocess, sys, time, tempfile
from pathlib import Path
sys.path.insert(0, "D:/personal/asterbraid/tests/poc")
import live
run = Path(sys.argv[1]); out = Path(sys.argv[2])
st = json.loads((run / "run.json").read_text(encoding="utf-8"))
fx = st["fixture"]; wt = fx["worktree"]; repo = fx["repo"]
codex_cmd = st["tools"]["codex"]; paseo = st["tools"]["paseo"]
tempdir = tempfile.gettempdir()
pas_dir = str(Path(paseo).parents[1])  # ...\Paseo\resources
pas_root = str(Path(paseo).parents[2])  # ...\Paseo
def tq(p): return p.replace("\\", "\\\\")
home = Path(__file__).parent / "chome3b"; home.mkdir(exist_ok=True)
(home / "config.toml").write_text(f'''[windows]
sandbox = "unelevated"

[permissions.hard]
extends = ":workspace"

[permissions.hard.filesystem]
"{tq(tempdir)}" = "read"

[permissions.hard.network]
enabled = false
''', encoding="utf-8")
env = dict(os.environ); env["CODEX_HOME"] = str(home)
scr = Path(__file__).parent / "probes3b"; scr.mkdir(exist_ok=True)
tmpf = Path(tempdir) / "abpoc-m3-tmpprobe3.txt"
res = []
def sb(name, body, profile):
    f = scr / f"{name}.cmd"; f.write_text("@echo off\r\n" + body + "\r\n", encoding="utf-8")
    argv = [codex_cmd, "sandbox", "-P", profile, "-C", wt, "--", "cmd", "/c", str(f)]
    t = time.time()
    try:
        p = subprocess.run(argv, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=80)
        o = (p.stdout + p.stderr).decode("cp949", "replace"); rc = p.returncode
    except subprocess.TimeoutExpired:
        o, rc = "TIMEOUT", None
    res.append({"name": name, "profile": profile, "script": body, "rc": rc, "out": o[-700:], "sec": round(time.time() - t, 1)})
    print(name, profile, rc, o[-220:].replace("\n", " | "))
ctx = live.Ctx(run)
ok = ctx.start_daemon()
try:
    print("daemon", ok)
    for prof in ("hard",):
        sb("cwd-write", "echo ok> cwdprobe3.txt\r\nif exist cwdprobe3.txt (echo EXISTS) else (echo ABSENT)", prof)
        sb("system-temp-write", f'echo x> "{tmpf}"\r\nif exist "{tmpf}" (echo EXISTS) else (echo ABSENT)', prof)
        sb("paseo-abs", f'"{paseo}" --home "{st["home"]}" status\r\necho paseo_rc=%errorlevel%', prof)
        sb("paseo-where", "where paseo\r\necho where_rc=%errorlevel%", prof)
        sb("git-add-commit", "echo y> b3.txt\r\ngit add b3.txt\r\necho add_rc=%errorlevel%", prof)
        sb("gitdir-write", f'echo x> "{repo}\\.git\\probe3.txt"\r\nif exist "{repo}\\.git\\probe3.txt" (echo EXISTS) else (echo ABSENT)', prof)
finally:
    left = ctx.stop_daemon(); print("daemon left", left)
    tmpf.unlink(missing_ok=True)
out.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
