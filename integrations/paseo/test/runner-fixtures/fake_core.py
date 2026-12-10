"""Fake Core for engine-client.test.ts (M2-DESIGN section 16 RU-*). Python 3.8, standard library only.

The test copies this file to <root>/.claude/hooks/{sched,verify,integrate}.py of a temporary folder.
- Every call appends one JSON line to <root>/calls.jsonl: script, argv, cwd, env, stdin isatty, stdin text.
- Behaviour comes from <root>/fake-core.json. Lookup key: "<script> <argv[0]>", then "<script>".
  A behaviour is {"exit": int, "stdout": str, "stderr": str, "sleep": seconds, "grandchild": bool,
  "report": object|null (verify only: written to `git -C <target> rev-parse --git-path claude-verify-report.json`)}.
  stdout "@echo" prints {"argv", "cwd"} as JSON (ensure_ascii False).
- With "sleep", pids (own and, with "grandchild", a sleeping child python) go to <root>/pids-<script>.json first.
No real Core, Paseo or network is used.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
NAME = HERE.stem
ARGV = sys.argv[1:]


def behaviour():
    path = ROOT / "fake-core.json"
    ctrl = json.loads(path.read_text("utf-8")) if path.exists() else {}
    if ARGV and f"{NAME} {ARGV[0]}" in ctrl:
        return ctrl[f"{NAME} {ARGV[0]}"]
    return ctrl.get(NAME, {})


def record():
    stdin_tty = sys.stdin.isatty() if sys.stdin is not None else None
    stdin_text = sys.stdin.read() if sys.stdin is not None else None
    line = json.dumps({"script": NAME, "argv": ARGV, "cwd": os.getcwd(), "env": dict(os.environ),
                       "stdin_isatty": stdin_tty, "stdin": stdin_text}, ensure_ascii=False)
    with open(ROOT / "calls.jsonl", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def write_report(report):
    target = ARGV[ARGV.index("--target") + 1]
    out = subprocess.run(["git", "-C", target, "rev-parse", "--git-path", "claude-verify-report.json"],
                         cwd=target, stdout=subprocess.PIPE, check=True, universal_newlines=True).stdout.strip()
    path = Path(target, out)
    if report is None:
        if path.exists():
            path.unlink()
    else:
        path.write_text(json.dumps(report), "utf-8")


def main():
    record()
    b = behaviour()
    if NAME == "verify" and "report" in b:
        write_report(b["report"])
    if b.get("sleep"):
        pids = {"self": os.getpid()}
        if b.get("grandchild"):
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            pids["grandchild"] = child.pid
        (ROOT / f"pids-{NAME}.json").write_text(json.dumps(pids), "utf-8")
        time.sleep(float(b["sleep"]))
    stdout = b.get("stdout", "{}")
    if stdout == "@echo":
        stdout = json.dumps({"argv": ARGV, "cwd": os.getcwd()}, ensure_ascii=False)
    sys.stdout.buffer.write(stdout.encode("utf-8"))
    sys.stdout.flush()
    sys.stderr.buffer.write(b.get("stderr", "").encode("utf-8"))
    sys.stderr.flush()
    return int(b.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
