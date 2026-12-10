"""N-CLOSE: overlay install and launcher dry-run in a throwaway Git repo outside the dev repo.

agy is NEVER executed. A fake agy (tiny .cmd that writes a marker) is the only agy on PATH; every launcher call is
--dry-run or refused before spawn, and the injected runner raises if the spawn path is reached.
Prints one result line per check and a JSON summary. Run: uv run --no-project --offline python n_gate_install.py
"""
import contextlib, importlib.util, io, json, os, shutil, stat, subprocess, sys, tempfile
from pathlib import Path

DEV = Path(__file__).resolve().parents[4]
ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
for k in ("ASTERBRAID_OWNER", "ASTERBRAID_MANAGER_TOKEN", "ASTERBRAID_USER_SESSION", "ASTERBRAID_VERIFIER_TOKEN"):
    ENV.pop(k, None)
RES = []


def mask(s):
    for v in (os.environ.get("USERPROFILE"), os.path.expanduser("~")):
        if v:
            s = s.replace(v, "%USERPROFILE%").replace(v.replace("\\", "/"), "%USERPROFILE%")
    return s


def rec(name, ok, detail=""):
    RES.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": mask(str(detail))[:300]})
    print(("PASS" if ok else "FAIL"), name, mask(str(detail))[:200])


def run(args, cwd, env=ENV):
    return subprocess.run(args, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=180)


def rm_err(f, p, e):
    try:
        os.chmod(p, stat.S_IWRITE); f(p)
    except OSError:
        pass


tmp = Path(tempfile.mkdtemp(prefix="ngate 한글 ")).resolve()
try:
    root = tmp / "repo 공백"; root.mkdir()
    binf = tmp / "fakebin"; binf.mkdir()
    marker = tmp / "AGY-INVOKED.txt"
    (binf / "agy.cmd").write_text('@echo invoked> "%s"\r\n' % marker, encoding="utf-8")
    env = dict(ENV, PATH=str(binf) + os.pathsep + ENV["PATH"])
    run(["git", "init", "-q", "-b", "integration"], root)
    run(["git", "-c", "user.name=n", "-c", "user.email=n@example.invalid", "commit", "-q", "--allow-empty", "-m", "init"], root)
    p = run([sys.executable, str(DEV / "asterbraid" / "asterbraid.py"), "install", str(root), "--yes"], root, env)
    rec("harness install(temp repo)", p.returncode == 0, p.stderr.strip()[-120:])
    inst = [sys.executable, str(DEV / "integrations" / "agy" / "install.py")]
    p = run(inst + ["install", "--target", str(root)], root, env)
    j = json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}
    rec("install.py install exit0", p.returncode == 0 and len(j.get("installed", [])) >= 20, "installed=%d" % len(j.get("installed", [])))
    p = run(inst + ["install", "--target", str(root)], root, env)
    j = json.loads(p.stdout)
    rec("install again is a no-op", p.returncode == 0 and j.get("installed") == [], "installed=%s" % j.get("installed"))
    p = run(inst + ["check", "--target", str(root)], root, env)
    rec("install.py check ok", p.returncode == 0 and json.loads(p.stdout).get("ok") is True, p.stdout.strip()[:120])
    for f in (".claude", "CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        pass
    tracked = run(["git", "ls-files", ".agents"], root, env).stdout.strip()
    rec("installed files not tracked/committed", tracked == "", tracked)
    st = run(["git", "status", "--porcelain"], root, env).stdout
    rec("git status hides overlay (exclude block)", ".agents" not in st, st.strip()[:120])
    hooks = json.loads((root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    rec("hooks.json has PreToolUse and Stop", "PreToolUse" in json.dumps(hooks) and "Stop" in json.dumps(hooks))
    agents = sorted(x.name for x in (root / ".agents" / "agents").glob("*.md"))
    rec("7 role agents", len(agents) == 7, ",".join(agents))
    # tamper -> check 1
    t = root / ".agents" / "rules" / "asterbraid.md"; orig = t.read_bytes()
    t.write_bytes(orig + b"\nx\n")
    p = run(inst + ["check", "--target", str(root)], root, env)
    rec("check detects modified file (exit 1)", p.returncode == 1 and "modified" in p.stdout, p.stdout.strip()[:160])
    t.write_bytes(orig)
    # launcher
    spec = importlib.util.spec_from_file_location("ab_session", str(root / ".agents" / "asterbraid" / "session.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

    def boom(*a, **k):
        raise AssertionError("spawn reached")

    def call(argv, tty, extra_env=None, which=None, stdin="yes\n", cwd=None):
        e = dict(env, ASTERBRAID_AGY_ROOT=str(root)); e.update(extra_env or {})
        old_in, old_cwd = sys.stdin, os.getcwd()
        sys.stdin = io.StringIO(stdin)
        out, err = io.StringIO(), io.StringIO()
        try:
            os.chdir(str(cwd or root))
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = mod.main(argv, runner=boom, isatty=lambda s: tty, environ=e, which=which)
        finally:
            sys.stdin = old_in; os.chdir(old_cwd)
        return rc, out.getvalue(), err.getvalue()

    rc, o, e = call(["--dry-run"], tty=False)
    rec("non-TTY (Git Bash-like) refused before agy", rc == 2 and "대화형 터미널" in e, e.strip()[:120])
    rc, o, e = call(["--dry-run"], tty=True)
    ok = rc == 0 and '"argv"' in o
    rec("dry-run with fake agy prints argv, no spawn", ok, (o.strip()[:200] if ok else e.strip()[:200]))
    if ok:
        argv = json.loads(o)["argv"]
        rec("argv = agy --agent manager --settings <root>/.agents/asterbraid/settings.json", argv[1:3] == ["--agent", "manager"] and argv[3] == "--settings" and len(argv) == 5, " ".join(argv[1:3]))
    rc, o, e = call(["--effort", "high", "--dry-run"], tty=True)
    rec("dry-run --effort high adds --effort high", rc == 0 and json.loads(o)["argv"][-2:] == ["--effort", "high"], "label=" + (json.loads(o).get("effort_label", "") if rc == 0 else e.strip()[:80]))
    rc, o, e = call(["--effort", "max"], tty=True)
    rec("invalid effort rejected by parser", rc == 2, "")
    rc, o, e = call(["--dry-run"], tty=True, which=lambda n: str(root / "agy.cmd") if n == "agy" else "x")
    rec("agy inside project root refused", rc == 2 and "프로젝트 루트 안" in e, e.strip()[:140])
    other = tmp / "elsewhere"; other.mkdir()
    rc, o, e = call(["--dry-run"], tty=True, which=lambda n: str(binf / "agy.cmd") if n == "agy" else "x", cwd=binf)
    rec("agy inside cwd refused (run from project folder)", rc == 2 and "현재 폴더" in e, e.strip()[:140])
    rc, o, e = call(["--dry-run"], tty=True, which=lambda n: None)
    rec("agy missing from PATH refused", rc == 2 and "PATH에서 찾지 못했다" in e, e.strip()[:140])
    rc, o, e = call(["--dry-run"], tty=True, extra_env={"PATH": "." + os.pathsep + env["PATH"]}, cwd=binf)
    rec("relative PATH entry supplying agy refused", rc == 2 and "상대 PATH" in e, e.strip()[:140])
    rc, o, e = call(["--dry-run"], tty=True, extra_env={"ASTERBRAID_OWNER": "native-agy:1"})
    rec("nested ab-agy refused", rc == 2 and "중첩" in e, e.strip()[:120])
    rc, o, e = call(["role", "manager", "--task", "X"], tty=True)
    rec("role manager refused", rc == 2, e.strip()[:120])
    rc, o, e = call(["status"], tty=True)
    rec("status runs (read-only)", rc == 0 and '"capabilities"' in o, "")
    # uninstall
    p = run(inst + ["uninstall", "--target", str(root)], root, env)
    rec("uninstall exit0", p.returncode == 0, p.stdout.strip()[:140])
    rec("uninstall left .claude intact", (root / ".claude" / "hooks" / "sched.py").is_file())
    rec("real agy path never invoked (marker absent)", not marker.exists(), "fake agy marker exists=%s" % marker.exists())
finally:
    shutil.rmtree(tmp, onerror=rm_err)
    print(json.dumps({"summary": {"pass": sum(r["result"] == "PASS" for r in RES), "fail": sum(r["result"] == "FAIL" for r in RES)}, "results": RES}, ensure_ascii=False))
