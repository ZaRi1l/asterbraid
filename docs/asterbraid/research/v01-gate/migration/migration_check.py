"""V01-GATE migration check: original AsterBraid (eb5532f) project -> this repo's asterbraid/ update/rollback.
Runs only in a temp Git repo outside the dev repo. Never writes to the original repo (git archive reads only).
Usage: python migration_check.py <orig-repo> <new-template-dir(asterbraid/)> <log-file>
"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, tarfile, io
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
ORIG, NEWT, LOG = sys.argv[1], Path(sys.argv[2]).resolve(), sys.argv[3]
SHA = "eb5532f144d9846573f9a095877ea028d880ca11"
out = []
def log(s=""):
    print(s); out.append(s)
def mask(s):
    h = os.path.expanduser("~")
    return s.replace(h, "%USERPROFILE%").replace(h.replace("\\", "/"), "%USERPROFILE%")
def run(args, cwd, tag, ok=(0,), env=None):
    e = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"); e.update(env or {})
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=e, timeout=300)
    log(f"$ [{tag}] {' '.join(a for a in args)[:200]} -> exit {r.returncode}")
    body = mask((r.stdout + r.stderr).strip())
    for l in body.splitlines()[:25]: log("    " + l)
    return r
def sched(proj, *a, tag=None, cwd=None):
    return run(["uv","run","--no-project","--offline","python",".claude/hooks/sched.py",*a], cwd or proj, tag or "sched " + a[0])
def git(proj, *a):
    return run(["git",*a], proj, "git " + a[0])
def state(proj):
    p = Path(proj)/".git"/"claude-auto"/"state.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
def summ(s):
    return {"tasks": {k: v.get("status") or v.get("state") for k, v in s["tasks"].items()},
            "decisions": {k: (v.get("state")) for k, v in s["decisions"].items()}}

root = Path(tempfile.mkdtemp(prefix="abmig 한글 "))
log(f"temp root: {mask(str(root))}")
try:
    # 1. original template copy (git archive: read-only on ORIG)
    tpl = root/"orig-template"; tpl.mkdir()
    data = subprocess.run(["git","-C",ORIG,"archive",SHA,"asterbraid"], capture_output=True, check=True).stdout
    tarfile.open(fileobj=io.BytesIO(data)).extractall(tpl)
    log(f"[1] archive {SHA[:7]} asterbraid/ -> {len(list(tpl.rglob('*')))} entries (original repo untouched)")
    proj = root/"proj"; proj.mkdir()
    git(proj,"init","-q","-b","main"); git(proj,"config","user.email","t@example.invalid"); git(proj,"config","user.name","t")
    (proj/"README.md").write_text("x\n"); (proj/"tests").mkdir(); (proj/"tests"/"__init__.py").write_text(""); (proj/"tests"/"test_ok.py").write_text("import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n"); (proj/"src").mkdir(); (proj/"src"/"__init__.py").write_text(""); git(proj,"add","-A"); git(proj,"commit","-q","-m","init"); git(proj,"checkout","-q","-b","integration")
    # 2. install original + work
    run(["uv","run","--no-project","--offline","python",str(tpl/"asterbraid"/"asterbraid.py"),"install",str(proj),"--yes"], proj, "orig install")
    git(proj,"add","-A"); git(proj,"commit","-q","-m","chore: asterbraid install (orig eb5532f)")
    sched(proj,"init")
    sched(proj,"add","--id","T-A","--title","task a","--criteria","a.txt exists","--paths","src/a")
    sched(proj,"add","--id","T-B","--title","task b","--criteria","b","--paths","src/b")
    sched(proj,"add","--id","T-C","--title","task c","--criteria","c","--paths","src/c","--deps","T-A")
    sched(proj,"decide","add","--id","D-1","--title","pick","--question","which?","--option","A: first","--option","B: second","--pros","A: p1","--pros","B: p2","--recommend","A","--why","simple","--tasks","T-B")
    r = sched(proj,"start","T-A","--pool","implement","--agent","impl-1")
    sched(proj,"note","--kind","plan","--text","pre-update note")
    s0 = state(proj); log("before update: " + json.dumps(summ(s0), ensure_ascii=False))
    w = root/"wt-T-A"
    git(proj,"worktree","add","-q","-b","task-T-A",str(w),"integration")
    (w/"src"/"a").mkdir(parents=True, exist_ok=True); (w/"src"/"a"/"a.py").write_text("A = 1\n")
    git(w,"add","-A"); git(w,"commit","-q","-m","feat: a")
    run(["uv","run","--no-project","--offline","python",".claude/hooks/verify.py","--target",str(w)], proj, "orig verify.py on worktree")
    sched(proj,"submit","T-A",cwd=w, tag="sched submit (orig engine, in worktree)")
    wtp=[w]
    s1 = state(proj); log("before update (after submit): " + json.dumps(summ(s1), ensure_ascii=False))
    h_before = hashlib.sha256((proj/".git/claude-auto/state.json").read_bytes()).hexdigest()
    # 3. check + update
    run(["uv","run","--no-project","--offline","python",str(NEWT/"asterbraid.py"),"check",str(proj)], proj, "new check (before update)")
    sched(proj,"pause","--reason","migration")
    ru = run(["uv","run","--no-project","--offline","python",str(NEWT/"asterbraid.py"),"update",str(proj),"--yes"], proj, "new update")
    run(["uv","run","--no-project","--offline","python",str(NEWT/"asterbraid.py"),"check",str(proj)], proj, "new check (after update)")
    git(proj,"status","--short")
    s2 = state(proj)
    log("state.json after update: sha changed=%s (pause recorded before update)" % (hashlib.sha256((proj/'.git/claude-auto/state.json').read_bytes()).hexdigest()!=h_before))
    # 4. status
    st = sched(proj,"status")
    log("tasks/decisions after update == before: %s" % (summ(s2)==summ(s1)))
    log("extra top-level keys vs before: " + str(sorted(set(s2)-set(s1))) + " removed: " + str(sorted(set(s1)-set(s2))))
    sched(proj,"owner","status")
    # 4b. rollback right after update (no new-engine write yet) then update again
    run(["uv","run","--no-project","--offline","python",str(NEWT/"asterbraid.py"),"rollback",str(proj),"--yes"], proj, "new rollback (immediately after update)")
    sched(proj,"status", tag="orig sched status after immediate rollback")
    log("tasks/decisions after immediate rollback == before: %s" % (summ(state(proj))==summ(s1)))
    run(["uv","run","--no-project","--offline","python",str(NEWT/"asterbraid.py"),"update",str(proj),"--yes"], proj, "new update (again)")
    # 5. continue transitions
    git(proj,"add","-A"); git(proj,"commit","-q","-m","chore: asterbraid update")
    sched(proj,"resume")
    sha = subprocess.run(["git","rev-parse","HEAD"],cwd=wtp[0],capture_output=True,text=True).stdout.strip() if wtp else ""
    sched(proj,"decide","add","--id","D-2","--title","t2","--question","q2","--option","A: x","--option","B: y","--pros","A: p","--pros","B: p","--recommend","A","--why","simple","--tasks","T-C")
    sched(proj,"start","T-A","--pool","verify","--agent","ver-1")
    sched(proj,"evidence","T-A","--verifier","ver-1","--verdict","PASS","--sha",sha)
    sched(proj,"start","T-B","--pool","implement","--agent","impl-0", tag="start T-B while D-1 open (expect refusal)")
    sched(proj,"decide","answer","D-1","--choice","A","--by","user")
    sched(proj,"decide","answer","D-2","--choice","B","--by","user")
    sched(proj,"start","T-B","--pool","implement","--agent","impl-2")
    sched(proj,"priority","T-C","3")
    s3 = state(proj); log("after continuing: " + json.dumps(summ(s3), ensure_ascii=False))
    sched(proj,"cancel","T-C")
    # 6. rollback
    rr = run(["uv","run","--no-project","--offline","python",str(NEWT/"asterbraid.py"),"rollback",str(proj),"--yes"], proj, "new rollback")
    run(["uv","run","--no-project","--offline","python",str(tpl/"asterbraid"/"asterbraid.py"),"check",str(proj)], proj, "orig check after rollback")
    # compare harness files with orig template
    d = subprocess.run(["git","diff","--stat","HEAD~1","--","."],cwd=proj,capture_output=True,text=True)
    log("hooks equal to original after rollback: " + str(all(
        (proj/".claude/hooks"/f.name).exists() and (proj/".claude/hooks"/f.name).read_bytes()==f.read_bytes()
        for f in (tpl/"asterbraid/.claude/hooks").glob("*.py"))))
    sched(proj,"status")
    s4 = state(proj); log("state after rollback: " + json.dumps(summ(s4), ensure_ascii=False))
finally:
    shutil.rmtree(root, onerror=lambda f,p,e: (os.chmod(p,0o700), f(p)))
    log("temp removed: %s" % (not root.exists()))
    Path(LOG).write_text("\n".join(out)+"\n", encoding="utf-8")
