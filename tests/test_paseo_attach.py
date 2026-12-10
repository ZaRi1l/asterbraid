"""ab_paseo.py helper tests (M2-ATTACH, AH-1..AH-22 and RC-* Python).

Contract: docs/asterbraid/design/2026-12-10-1714-M2-DESIGN.md §5.4.1, §5.4.2, §5.4.4, §16 (M2-ATTACH) and
docs/asterbraid/design/2026-12-10-2313-M2-DESIGN-REV2.md §R2-D, §R2-H (M2-ATTACH rows), revision 2.1.
Every test works in a temporary Git repository outside this repository. Most tests use a fake Core
(`.claude/hooks/sched.py` answering `owner status|acquire|token|release` from a scenario file and logging
its argv). TestRealCore copies the real Core (`asterbraid/.claude/hooks`) into the temporary repository and
simulates only the terminal user proof (fixed confirmation code, D-37 style); the Core logic is unchanged.
`paseo` is a fake executable named fake-paseo (`.cmd` on Windows, sh on POSIX; not named paseo because the
tests/poc spawn guard blocks that name) that plays the bridge: it reads and deletes the attach file, writes
the ack and prints an agentId. No real Paseo, daemon, agy or Codex runs. All token values are fake.

`paseo run` flags (design §5.4.2 marked them [unverified]): this task was not allowed to run `paseo`, so
they were checked by reading the installed Paseo 0.20.3 CLI bundle (read only, app.asar
`node_modules/@getpaseo/cli/dist/chunks/chunk-IU2U62WU.js`, `addRunOptions`/`runRunCommand`, and
`chunk-OQHC5X32.js` root options) instead of `paseo run --help`:
  run <prompt>, --cwd <path>, --provider <provider or provider/model>, --mode <mode>,
  --label <key=value> (repeatable), --title <title>, --no-wait (return right after creation; the
  default waits for the agent to finish with no limit), --json (root option copied to subcommands,
  output {agentId, status, provider, cwd, title}). Without --workspace, `run` creates a local workspace
  on --cwd and honours PASEO_WORKSPACE_ID (the helper strips PASEO_* from the child environment).
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
AB = REPO / "integrations" / "paseo" / "ab_paseo.py"
CORE_SRC = REPO / "asterbraid" / ".claude" / "hooks"


def load_ab():
    spec = importlib.util.spec_from_file_location("ab_paseo_under_test", str(AB))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ab = load_ab()
REAL_RUN = subprocess.run
REAL_POPEN = subprocess.Popen
TOKEN = "fAkEmGrToKeN_0123456789abcdefABCDEF-xyz"   # fake, shaped like token_urlsafe(32)
AGENT = "0f3c9a8e-1111-4222-8333-444455556666"
MODEL = "claude-test-model"
GOOD_CFG = {"schemaVersion": 1, "roles": {"manager": {"provider": "claude", "model": MODEL},
                                          "implementer": {"provider": "claude", "model": "m-impl"},
                                          "verifier": {"provider": "claude", "model": "m-ver"}}}

FAKE_CORE = r'''
import json, os, sys
SCEN = {scen!r}
LOG = {log!r}
args = sys.argv[1:]
names = sorted(k for k in os.environ if k.upper().startswith(("ASTERBRAID_", "PASEO_", "CLAUDE_"))
               or "TOKEN" in k.upper() or k.upper() == "GIT_DIR")
with open(LOG, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": args, "cwd": os.getcwd(), "env": names}}) + "\n")
with open(SCEN, encoding="utf-8") as f:
    scen = json.load(f)
resp = scen.get(" ".join(args[:2]), {{"stdout": "", "exit": 1}})
sys.stderr.write(resp.get("stderr", ""))
sys.stdout.buffer.write(resp["stdout"].encode("utf-8"))
sys.exit(resp.get("exit", 0))
'''

# Test fixture only: runs the real Core copied next to it (sched_core.py) and answers its terminal
# confirmation with a fixed code. Nothing else in Core is changed.
REAL_CORE_WRAPPER = r'''
import importlib.util, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
CODE = "ABCDEF"
class _In:
    def isatty(self): return True
    def readline(self): return CODE + "\n"
class _Err:
    def __init__(self, inner): self._inner = inner
    def isatty(self): return True
    def __getattr__(self, name): return getattr(self._inner, name)
spec = importlib.util.spec_from_file_location("sched", str(HERE / "sched_core.py"))
mod = importlib.util.module_from_spec(spec)
sys.modules["sched"] = mod
spec.loader.exec_module(mod)
mod.new_confirm_code = lambda: CODE
sys.stdin = _In()
sys.stderr = _Err(sys.stderr)
sys.exit(mod.main())
'''

FAKE_PASEO = r'''
import hashlib, json, os, subprocess, sys, time
from pathlib import Path
SCEN = {scen!r}
LOG = {log!r}
argv = sys.argv[1:]
with open(SCEN, encoding="utf-8") as f:
    scen = json.load(f)
names = sorted(k for k in os.environ if k.upper().startswith(("ASTERBRAID_", "PASEO_", "CLAUDE_"))
               or "TOKEN" in k.upper())
rec = {{"argv": argv, "cwd": os.getcwd(), "env": names, "attach": None, "grandchild": None}}
def log(r):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
if scen.get("hang"):
    # a grandchild that would outlive us, then hang (each ends by itself within 30 s)
    g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    rec["grandchild"] = g.pid
    log(rec)
    time.sleep(30)
    sys.exit(0)
label = argv[argv.index("--label") + 1] if "--label" in argv else ""
nonce = label.split("=", 1)[1] if "=" in label else ""
attach = Path(scen["attach_dir"]) / (nonce + ".json")
if attach.is_file():
    data = json.loads(attach.read_text(encoding="utf-8"))
    tok = data.pop("managerToken", None)
    data["managerTokenSha256"] = hashlib.sha256(tok.encode("utf-8")).hexdigest() if tok else None
    rec["attach"] = data
    if scen["ack"] != "none":
        attach.unlink()
        ack = {{"status": "ok" if scen["ack"] == "ok" else "refused",
               "managerAgentId": scen.get("ack_agent", scen["agent"]), "message": scen.get("ack_message", "")}}
        (Path(scen["attach_dir"]) / (nonce + ".ack.json")).write_text(json.dumps(ack), encoding="utf-8")
log(rec)
body = "" if scen.get("no_agent") else json.dumps({{"agentId": scen["agent"], "status": "created"}}) + "\n"
sys.stdout.buffer.write((scen.get("noise", "") + body).encode("utf-8"))
sys.stderr.buffer.write(scen.get("stderr", "").encode("utf-8"))
sys.exit(scen.get("exit", 0))
'''


def owner_status(kind="legacy-claude", epoch=2, fence=None):
    return {"kind": kind, "id": None, "epoch": epoch, "acquired_at": None, "last_write_at": None,
            "fence": fence, "declared": "", "fence_ok": True, "enforced": kind != "legacy-claude",
            "caller_check": "auto", "manager_token": kind != "legacy-claude", "manager_token_issued_at": None}


def resp(obj, exit_code=0, stderr=""):
    return {"stdout": obj if isinstance(obj, str) else json.dumps(obj), "exit": exit_code, "stderr": stderr}


ACQUIRE_OK = {"kind": "paseo", "id": "paseo", "epoch": 3, "fence": "paseo:3", "acquired_at": "2026-12-10T20:00:00+09:00",
              "running": [], "holds_opened": [], "manager_token": TOKEN}


class Fixture:
    """A temporary main checkout with a (fake or real) Core, a role config and a fake paseo."""

    def __init__(self, base, name="proj", real_core=False):
        self.base = Path(base)
        self.fx = self.base / "fx"            # fake programs, scenarios, logs (holds the fake token)
        self.fx.mkdir(parents=True, exist_ok=True)
        self.root = self.base / name
        self.root.mkdir(parents=True)
        self.git("init", "-q")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "init")
        hooks = self.root / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        self.core_scen = self.fx / "core.json"
        self.core_log = self.fx / "core.log"
        self.paseo_scen = self.fx / "paseo.json"
        self.paseo_log = self.fx / "paseo.log"
        if real_core:
            for f in CORE_SRC.iterdir():
                if f.is_file():
                    shutil.copy(str(f), str(hooks / ("sched_core.py" if f.name == "sched.py" else f.name)))
            (hooks / "sched.py").write_text(REAL_CORE_WRAPPER, encoding="utf-8")
        else:
            (hooks / "sched.py").write_text(FAKE_CORE.format(scen=str(self.core_scen), log=str(self.core_log)),
                                            encoding="utf-8")
        script = self.fx / "fake_paseo.py"
        script.write_text(FAKE_PASEO.format(scen=str(self.paseo_scen), log=str(self.paseo_log)), encoding="utf-8")
        if os.name == "nt":
            self.paseo = self.fx / "fake-paseo.cmd"
            self.paseo.write_text('@echo off\r\n"{}" "{}" %*\r\nexit /b %ERRORLEVEL%\r\n'.format(
                sys.executable, script), encoding="mbcs")
        else:
            self.paseo = self.fx / "fake-paseo"
            self.paseo.write_text('#!/bin/sh\nexec "{}" "{}" "$@"\n'.format(sys.executable, script), encoding="utf-8")
            self.paseo.chmod(0o755)
        self.set_config(GOOD_CFG)
        self.common = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        self.attach_dir = self.common / "claude-auto" / "paseo-bridge" / "attach"
        self.ledger = self.common / "claude-auto" / "paseo-bridge" / "ledger.json"
        self.core({"owner status": resp(owner_status()), "owner acquire": resp(ACQUIRE_OK)})
        self.bridge()

    def git(self, *args):
        r = REAL_RUN(["git", "-C", str(self.root)] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                     env=clean_env(), check=True)
        return r.stdout.decode("utf-8").strip()

    def set_config(self, cfg):
        d = self.root / ".asterbraid"
        d.mkdir(exist_ok=True)
        (d / "paseo.json").write_text(cfg if isinstance(cfg, str) else json.dumps(cfg), encoding="utf-8")

    def core(self, scen):
        self.core_scen.write_text(json.dumps(scen), encoding="utf-8")

    def bridge(self, ack="ok", **extra):
        scen = {"attach_dir": str(self.attach_dir), "ack": ack, "agent": AGENT}
        scen.update(extra)
        self.paseo_scen.write_text(json.dumps(scen), encoding="utf-8")

    def core_calls(self):
        return read_log(self.core_log)

    def paseo_calls(self):
        return read_log(self.paseo_log)

    def core_state(self):
        """The real Core's state object (the one holding owner data)."""
        for p in sorted((self.common / "claude-auto").glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if isinstance(data, dict) and "owner_epoch" in data:
                return data
        return None


def read_log(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.upper().startswith("GIT_") and not k.upper().startswith("ASTERBRAID_")}


def norm(p):
    return ab.norm_path(p)


def pid_alive(pid):
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        k32.GetExitCodeProcess(handle, ctypes.byref(code))
        k32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)  # signal 0: existence probe only
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def all_bytes_contain(folder, needle):
    """Files under folder whose bytes contain needle."""
    hits = []
    for dirpath, _, files in os.walk(str(folder)):
        for name in files:
            p = Path(dirpath) / name
            try:
                if needle.encode("utf-8") in p.read_bytes():
                    hits.append(str(p))
            except OSError:
                pass
    return hits


class HelperCase(unittest.TestCase):
    REAL_CORE = False

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="abpaseo-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        ab._SECRETS.clear()
        self.fx = Fixture(self.tmp, real_core=self.REAL_CORE)
        self.spawned = []

    def run_helper(self, *argv, tty=True, ack_timeout=5.0, run_timeout=None, env=None):
        """In-process main() with a TTY stand-in; returns (code, stdout, stderr)."""
        def spy(cmd, *a, **kw):
            self.spawned.append({"argv": [str(x) for x in cmd], "kw": dict(kw)})
            return REAL_POPEN(cmd, *a, **kw)
        o, e = io.StringIO(), io.StringIO()
        base_env = clean_env()
        base_env.update(env or {})
        with mock.patch.object(ab, "_is_tty", return_value=tty), \
                mock.patch.object(ab, "ACK_TIMEOUT_S", ack_timeout), \
                mock.patch.object(ab, "ACK_POLL_S", 0.05), \
                mock.patch.object(ab, "PASEO_RUN_TIMEOUT_S", run_timeout or ab.PASEO_RUN_TIMEOUT_S), \
                mock.patch.object(ab.subprocess, "Popen", side_effect=spy), \
                mock.patch.dict(os.environ, base_env, clear=True), \
                contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            code = ab.main(list(argv))
        return code, o.getvalue(), e.getvalue()

    def attach(self, *extra, **kw):
        return self.run_helper("attach", "--project", str(self.fx.root), "--paseo", str(self.fx.paseo), *extra, **kw)

    def spawned_core(self, action):
        return [s for s in self.spawned if s["argv"][2:4] == ["owner", action]]

    def spawned_paseo(self):
        return [s for s in self.spawned if Path(s["argv"][0]).name.lower().startswith("fake-paseo")]

    def assert_no_token(self, *texts):
        for t in texts:
            self.assertNotIn(TOKEN, t)
        self.assertEqual(all_bytes_contain(self.fx.root, TOKEN), [])
        for log in (self.fx.core_log, self.fx.paseo_log):
            if log.exists():
                self.assertNotIn(TOKEN, log.read_text(encoding="utf-8"))

    def attach_files(self):
        return sorted(p.name for p in self.fx.attach_dir.iterdir()) if self.fx.attach_dir.exists() else []


class TestAttach(HelperCase):
    def test_ah1_not_a_terminal(self):
        env = clean_env()
        env["PYTHONIOENCODING"] = "utf-8"
        r = REAL_RUN([sys.executable, str(AB), "attach", "--project", str(self.fx.root), "--paseo", str(self.fx.paseo)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("터미널에서 실행한다", r.stderr.decode("utf-8"))
        self.assertEqual(r.stdout, b"")
        self.assertEqual(self.fx.core_calls(), [])
        self.assertEqual(self.fx.paseo_calls(), [])

    def test_ah2_legacy_owner_acquire_attach_file_and_paseo_argv(self):
        code, out, err = self.attach(env={"ASTERBRAID_OWNER": "paseo:9", "ASTERBRAID_MANAGER_TOKEN": "old-fake",
                                          "GITHUB_TOKEN": "fake-gh", "PASEO_HOME": "x", "CLAUDE_X": "1"})
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "attach 완료: Manager {}, 소유 paseo:3\n".format(AGENT))
        calls = self.fx.core_calls()
        self.assertEqual([c["argv"] for c in calls],
                         [["owner", "status"], ["owner", "acquire", "paseo", "--id", "paseo", "--reason", "paseo attach"]])
        for c in calls:
            self.assertEqual(c["env"], [], "Core child env must not carry owner/token/PASEO_ names")
            self.assertEqual(norm(c["cwd"]), norm(self.fx.root))
        # acquire: stdin and stderr inherited (user types the Core code), stdout piped
        (acq,) = self.spawned_core("acquire")
        self.assertIsNone(acq["kw"].get("stdin"))
        self.assertIsNone(acq["kw"].get("stderr"))
        self.assertEqual(acq["kw"].get("stdout"), subprocess.PIPE)
        self.assertNotIn("ASTERBRAID_OWNER", acq["kw"]["env"])
        (st,) = self.spawned_core("status")
        self.assertEqual(st["kw"].get("stdin"), subprocess.DEVNULL)

        (p,) = self.fx.paseo_calls()
        argv = p["argv"]
        nonce = argv[argv.index("--label") + 1].split("=", 1)[1]
        self.assertRegex(nonce, r"^[0-9a-f]{32}$")
        self.assertEqual(argv[:2], ["run", "--cwd"])
        self.assertEqual(norm(argv[2]), norm(self.fx.root))
        # AH-2 (REV2 change): --no-wait and --json, order as §R2-D.1
        self.assertEqual(argv[3:], ["--provider", "claude/" + MODEL, "--mode", "default",
                                    "--label", "asterbraid_attach=" + nonce, "--title", "AsterBraid Manager",
                                    "--no-wait", "--json", ab.MANAGER_PROMPT])
        self.assertEqual(p["env"], [])
        (pz,) = self.spawned_paseo()
        self.assertNotIn(TOKEN, json.dumps(pz["kw"]["env"]))
        self.assertNotIn("shell", pz["kw"])

        att = p["attach"]
        self.assertEqual(sorted(att), sorted(["schema", "nonce", "fence", "epoch", "managerTokenSha256", "python",
                                              "coreDir", "root", "createdAt"]))
        self.assertEqual((att["schema"], att["nonce"], att["fence"], att["epoch"]), (1, nonce, "paseo:3", 3))
        self.assertEqual(att["managerTokenSha256"], hashlib.sha256(TOKEN.encode()).hexdigest())
        self.assertTrue(os.path.isabs(att["python"]) and os.path.isfile(att["python"]))
        self.assertEqual(norm(att["root"]), norm(self.fx.root))
        self.assertEqual(norm(att["coreDir"]), norm(self.fx.root / ".claude" / "hooks"))
        self.assertRegex(att["createdAt"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        self.assert_no_token(out, err)

    def test_ah2_confirm_stopped_is_passed_to_acquire(self):
        code, _, err = self.attach("--confirm-stopped")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.fx.core_calls()[1]["argv"][-1], "--confirm-stopped")

    def test_ah3_paseo_owner_reissues_token(self):
        self.fx.core({"owner status": resp(owner_status("paseo", 4, "paseo:4")),
                      "owner token": resp({"manager_token": TOKEN, "issued_at": "2026-12-10T20:00:00+09:00"})})
        code, out, err = self.attach()
        self.assertEqual(code, 0, err)
        self.assertEqual([c["argv"] for c in self.fx.core_calls()], [["owner", "status"], ["owner", "token"]])
        self.assertEqual(self.fx.paseo_calls()[0]["attach"]["fence"], "paseo:4")
        self.assertIn("소유 paseo:4", out)
        (tok,) = self.spawned_core("token")
        self.assertIsNone(tok["kw"].get("stdin"))
        self.assertIsNone(tok["kw"].get("stderr"))
        self.assert_no_token(out, err)

    def test_ah4_native_agy_owner_refused(self):
        self.fx.core({"owner status": resp(owner_status("native-agy", 5, "native-agy:5"))})
        code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("실행 소유자가 native-agy다", err)
        self.assertEqual([c["argv"] for c in self.fx.core_calls()], [["owner", "status"]])
        self.assertEqual(self.fx.paseo_calls(), [])
        self.assertEqual(out, "")

    def test_ah5_ack_ok_leaves_no_attach_or_ack_file(self):
        code, _, err = self.attach()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attach_files(), [])

    def test_ah6_ack_timeout_deletes_attach_file(self):
        self.fx.bridge(ack="none")
        code, out, err = self.attach(ack_timeout=0.5)
        self.assertEqual(code, 2)
        self.assertIn("bridge가 응답하지 않았다", err)
        self.assertIsNotNone(self.fx.paseo_calls()[0]["attach"], "attach file existed while paseo ran")
        self.assertEqual(self.attach_files(), [])
        self.assertEqual(out, "")
        self.assert_no_token(out, err)

    def test_ack_refused_is_reported(self):
        self.fx.bridge(ack="refused", ack_message="owner fence 불일치")
        code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("bridge가 attach를 거부했다: owner fence 불일치", err)
        self.assertEqual(self.attach_files(), [])
        self.assertEqual(out, "")

    def test_ah15_ack_for_another_agent_is_refused(self):
        self.fx.bridge(ack_agent="aaaaaaaa-1111-4222-8333-444455556666")
        code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("bridge가 묶은 Manager가 이 attach가 만든 에이전트와 다르다. ab_paseo.py status로 확인한다", err)
        self.assertEqual(self.attach_files(), [])
        self.assertEqual(out, "")

    def test_ah16_no_agent_id_in_run_output(self):
        self.fx.bridge(no_agent=True, noise="created\n")
        code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("Manager 에이전트 ID를 확인하지 못했다. ab_paseo.py status로 확인한다", err)
        self.assertEqual(self.attach_files(), [], "the ack was ok and is consumed; nothing stays")
        self.assertEqual(out, "")

    def test_paseo_run_failure_deletes_attach_file(self):
        self.fx.bridge(ack="none", exit=1, stderr="line1\nline2\nfail: " + TOKEN + "\n")
        code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("paseo run 실패(exit 1)", err)
        self.assertIn("[REDACTED]", err)
        self.assertEqual(self.attach_files(), [])
        self.assert_no_token(out, err)

    def test_ah7_token_appears_nowhere_but_the_attach_file(self):
        code, out, err = self.attach()
        self.assertEqual(code, 0, err)
        self.assert_no_token(out, err)
        self.assertEqual(all_bytes_contain(self.tmp, TOKEN), [str(self.fx.core_scen)],
                         "only the fake Core scenario (the Core side) may hold the token")

    def test_ah10_space_and_korean_path(self):
        fx = Fixture(Path(self.tmp) / "두 번째", name="공백 한글 프로젝트")
        self.fx = fx
        code, out, err = self.attach()
        self.assertEqual(code, 0, err)
        self.assertEqual(norm(fx.paseo_calls()[0]["argv"][2]), norm(fx.root))
        self.assertEqual(norm(fx.paseo_calls()[0]["attach"]["root"]), norm(fx.root))

    def test_ah10_ah19_linked_worktree_is_refused(self):
        wt = Path(self.tmp) / "wt 작업"
        self.fx.git("worktree", "add", "-q", "--detach", str(wt))
        (wt / ".claude" / "hooks").mkdir(parents=True)
        shutil.copy(str(self.fx.root / ".claude" / "hooks" / "sched.py"), str(wt / ".claude" / "hooks" / "sched.py"))
        code, out, err = self.run_helper("attach", "--project", str(wt), "--paseo", str(self.fx.paseo))
        self.assertEqual(code, 2)
        self.assertIn("메인 체크아웃이 아니다", err)
        self.assertEqual(self.fx.core_calls(), [])
        self.assertEqual(self.fx.paseo_calls(), [])

    def test_ah19_not_git_and_missing_paseo(self):
        plain = Path(self.tmp) / "plain"
        plain.mkdir()
        code, _, err = self.run_helper("attach", "--project", str(plain), "--paseo", str(self.fx.paseo))
        self.assertEqual(code, 2)
        self.assertIn("Git 저장소가 아니다", err)
        code, _, err = self.run_helper("attach", "--project", str(self.fx.root), "--paseo", str(Path(self.tmp) / "nope"))
        self.assertEqual(code, 2)
        self.assertIn("paseo 실행 파일이 없다", err)
        self.assertEqual(self.fx.core_calls(), [], "no owner command before (5)")
        self.assertEqual(self.fx.paseo_calls(), [])

    def test_ah18_role_setting_refused_before_core(self):
        cases = [(None, "설정 필요: .asterbraid/paseo.json roles.manager"),
                 ({"schemaVersion": 1, "roles": {"manager": {"provider": "codex", "model": "gpt-x"}}}, "claude만"),
                 ({"schemaVersion": 1, "roles": {"manager": {"provider": "claude", "model": "-bad"}}}, "model"),
                 ({"schemaVersion": 1, "roles": {"manager": {"provider": "claude", "model": "m1\n"}}}, "model")]
        cfg_file = self.fx.root / ".asterbraid" / "paseo.json"
        for cfg, phrase in cases:
            if cfg is None:
                cfg_file.unlink()
            else:
                self.fx.set_config(cfg)
            code, out, err = self.attach()
            self.assertEqual(code, 2, cfg)
            self.assertIn(phrase, err)
            self.assertEqual(self.fx.core_calls(), [])
            self.assertEqual(self.fx.paseo_calls(), [])

    def test_ah11_core_stdout_with_extra_text_is_refused(self):
        mixed = "[sched] 확인 코드 ABC123 RAWMARKER\n" + json.dumps(ACQUIRE_OK) + "\ntrailer RAWMARKER\n"
        self.fx.core({"owner status": resp(owner_status()), "owner acquire": resp(mixed)})
        code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("Core 출력 형식이 예상과 다르다", err)
        self.assertNotIn("RAWMARKER", out + err)
        self.assertEqual(self.attach_files(), [])
        self.assertEqual(self.fx.paseo_calls(), [])
        self.assert_no_token(out, err)

    def test_ah11_token_with_space_or_newline_is_refused(self):
        for bad_token in ("fake tok with spaces", "faketokenwithnewline\n"):
            bad = dict(ACQUIRE_OK, manager_token=bad_token)
            self.fx.core({"owner status": resp(owner_status()), "owner acquire": resp(bad)})
            code, out, err = self.attach()
            self.assertEqual(code, 2)
            self.assertIn("Core 출력 형식이 예상과 다르다", err)
            self.assertNotIn(bad_token.strip(), out + err)
            self.assertEqual(self.attach_files(), [])
            self.assertEqual(self.fx.paseo_calls(), [])

    def test_owner_command_failure_prints_exit_only(self):
        self.fx.core({"owner status": resp(owner_status()), "owner acquire": resp(json.dumps(ACQUIRE_OK), exit_code=2)})
        code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("owner 명령 실패(exit 2)", err)
        self.assertEqual(self.fx.paseo_calls(), [])
        self.assert_no_token(out, err)

    def test_ah13_paseo_reply_text_is_not_echoed(self):
        self.fx.bridge(noise="Manager reply NOISEMARKER 요약입니다\n{not json NOISEMARKER}\n")
        code, out, err = self.attach()
        self.assertEqual(code, 0, err)
        self.assertNotIn("NOISEMARKER", out + err)
        self.assertIn(AGENT, out)

    def test_ah14_malformed_core_json_with_token(self):
        for raw in ('{"manager_token": "%s", "fence": ' % TOKEN,
                    json.dumps(dict(ACQUIRE_OK, manager_token=[TOKEN])),
                    json.dumps(dict(ACQUIRE_OK, epoch="3"))):
            ab._SECRETS.clear()
            self.fx.core({"owner status": resp(owner_status()), "owner acquire": resp(raw)})
            code, out, err = self.attach()
            self.assertEqual(code, 2)
            self.assertNotIn("Traceback", err)
            self.assert_no_token(out, err)
            self.assertEqual(self.attach_files(), [])

    def test_ah14_internal_exception_is_redacted(self):
        with mock.patch.object(ab, "write_attach_file", side_effect=RuntimeError("boom " + TOKEN)):
            code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("내부 오류: RuntimeError: boom [REDACTED]", err)
        self.assertNotIn("Traceback", err)
        self.assert_no_token(out, err)

    def test_ah20_every_exit_after_attach_file_removes_it(self):
        paths = [("paseo failure", dict(ack="none", exit=1), {}, "paseo run 실패"),
                 ("paseo timeout", dict(ack="none", hang=True), dict(run_timeout=2), "paseo run 시간 초과(2초)"),
                 ("ack timeout", dict(ack="none"), dict(ack_timeout=0.3), "bridge가 응답하지 않았다"),
                 ("ack refused", dict(ack="refused"), {}, "bridge가 attach를 거부했다"),
                 ("agent mismatch", dict(ack_agent="bbbbbbbb-1111"), {}, "에이전트와 다르다")]
        for name, scen, kw, phrase in paths:
            with self.subTest(name):
                self.fx.bridge(**scen)
                code, out, err = self.attach(**kw)
                self.assertEqual(code, 2, err)
                self.assertIn(phrase, err)
                self.assertEqual(self.attach_files(), [], name)
        with self.subTest("internal exception"):
            self.fx.bridge()
            with mock.patch.object(ab, "run_paseo", side_effect=RuntimeError("boom")):
                code, out, err = self.attach()
            self.assertEqual(code, 2)
            self.assertIn("내부 오류: RuntimeError", err)
            self.assertEqual(self.attach_files(), [])

    def test_ah21_timeout_ends_the_process_tree(self):
        self.fx.bridge(ack="none", hang=True)
        started = time.monotonic()
        code, out, err = self.attach(run_timeout=3)
        self.assertEqual(code, 2)
        self.assertIn("paseo run 시간 초과(3초). Manager가 만들어졌을 수 있다. ab_paseo.py status로 확인한다", err)
        self.assertNotIn("프로세스가 남았을 수 있다", err)
        self.assertLess(time.monotonic() - started, 25, "kill wait is bounded")
        (rec,) = self.fx.paseo_calls()
        grandchild = rec["grandchild"]
        self.assertIsInstance(grandchild, int)
        deadline = time.monotonic() + 5
        while pid_alive(grandchild) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(pid_alive(grandchild), "grandchild of paseo run must be ended with the tree")
        (pz,) = self.spawned_paseo()
        if os.name != "nt":
            self.assertTrue(pz["kw"].get("start_new_session"))
        else:
            kills = [s for s in self.spawned if Path(s["argv"][0]).name.lower().startswith("taskkill")]
            self.assertEqual(len(kills), 1)
            self.assertEqual(kills[0]["argv"][1:], ["/PID", kills[0]["argv"][2], "/T", "/F"])
            self.assertNotIn("shell", kills[0]["kw"])
        self.assertEqual(self.attach_files(), [])

    def test_ah22_child_env_drops_paseo_and_secret_names(self):
        code, _, err = self.attach(env={"PASEO_HOME": "h", "PASEO_WORKSPACE_ID": "w", "ASTERBRAID_X": "x",
                                        "GITHUB_TOKEN": "fake-gh"})
        self.assertEqual(code, 0, err)
        for c in self.fx.core_calls() + self.fx.paseo_calls():
            self.assertEqual(c["env"], [])
        for s in self.spawned:
            for name in ("PASEO_HOME", "PASEO_WORKSPACE_ID", "ASTERBRAID_X", "GITHUB_TOKEN"):
                self.assertNotIn(name, s["kw"].get("env") or {})


class TestAttachFile(unittest.TestCase):
    def test_ah12_exclusive_create_and_mode(self):
        tmp = tempfile.mkdtemp(prefix="abpaseo-af-")
        self.addCleanup(shutil.rmtree, tmp, True)
        d = Path(tmp) / "claude-auto" / "paseo-bridge" / "attach"
        nonce = "ab" * 16
        p = ab.write_attach_file(d, nonce, {"schema": 1, "managerToken": "fake"})
        self.assertEqual(p, d / (nonce + ".json"))
        self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["schema"], 1)
        with self.assertRaises(FileExistsError):
            ab.write_attach_file(d, nonce, {"schema": 1})
        self.assertEqual(sorted(x.name for x in d.iterdir()), [nonce + ".json"], "no tmp file left behind")
        with self.assertRaises(FileExistsError):  # O_EXCL on the tmp name too
            (d / (nonce + "x.json.tmp")).write_text("", encoding="utf-8")
            ab.write_attach_file(d, nonce + "x", {"schema": 1})
        if os.name == "nt":
            # Windows: inherited ACL of the .git folder; check creation and removal only (§5.4.2)
            self.assertTrue(p.is_file())
            p.unlink()
            self.assertFalse(p.exists())
        else:
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            self.assertEqual(d.stat().st_mode & 0o777, 0o700)
            self.assertEqual(p.stat().st_uid, os.getuid())


class TestRelease(HelperCase):
    def write_ledger(self, dispatches, raw=None):
        self.fx.ledger.parent.mkdir(parents=True, exist_ok=True)
        if raw is not None:
            self.fx.ledger.write_text(raw, encoding="utf-8")
            return
        ledger = {"schema": 1, "projectKey": "k", "integrity": {}, "retiredManagers": [], "operations": {},
                  "events": [], "jobs": {},
                  "attach": {"epoch": 3, "fence": "paseo:3", "managerAgentId": AGENT, "attachedAt": "2026-12-10T20:00:00+09:00"},
                  "dispatches": {k: {"taskId": t, "role": "implementer", "phase": ph} for k, (t, ph) in dispatches.items()}}
        self.fx.ledger.write_text(json.dumps(ledger), encoding="utf-8")

    def release(self, *extra, **kw):
        return self.run_helper("release", "--project", str(self.fx.root), *extra, **kw)

    def test_ah8_running_binding_without_confirm_refused(self):
        self.write_ledger({"d-1111111": ("T-1", "RUNNING"), "d-2222222": ("T-2", "FINISHED")})
        code, out, err = self.release()
        self.assertEqual(code, 2)
        self.assertIn("T-1(implementer, RUNNING)", err)
        self.assertNotIn("T-2", err)
        self.assertEqual(self.fx.core_calls(), [])

    def test_release_with_confirm_stopped(self):
        self.write_ledger({"d-1111111": ("T-1", "UNKNOWN")})
        self.fx.core({"owner release": resp({"kind": "legacy-claude", "epoch": 4, "released": "paseo", "running": []})})
        code, out, err = self.release("--confirm-stopped")
        self.assertEqual(code, 0, err)
        self.assertEqual([c["argv"] for c in self.fx.core_calls()], [["owner", "release", "--confirm-stopped"]])
        (rel,) = self.spawned_core("release")
        self.assertIsNone(rel["kw"].get("stdin"))
        self.assertIsNone(rel["kw"].get("stderr"))
        self.assertIn("release 완료: 소유 legacy-claude (epoch 4)", out)
        self.assertTrue(self.fx.ledger.exists(), "helper never writes or deletes the ledger")

    def test_release_terminal_bindings_only(self):
        self.write_ledger({"d-1": ("T-1", "FINISHED"), "d-2": ("T-2", "ABANDONED"), "d-3": ("T-3", "INTENT")})
        self.fx.core({"owner release": resp({"kind": "legacy-claude", "epoch": 4, "released": "paseo", "running": []})})
        code, _, err = self.release()
        self.assertEqual(code, 0, err)
        self.assertEqual([c["argv"] for c in self.fx.core_calls()], [["owner", "release"]])

    def test_ah17_corrupt_ledger_needs_confirm(self):
        self.write_ledger({}, raw="{not json")
        code, _, err = self.release()
        self.assertEqual(code, 2)
        self.assertIn("ledger를 읽지 못했다", err)
        self.assertEqual(self.fx.core_calls(), [])
        self.fx.core({"owner release": resp({"kind": "legacy-claude", "epoch": 4, "released": "paseo", "running": []})})
        code, _, err = self.release("--confirm-stopped")
        self.assertEqual(code, 0, err)
        self.assertEqual([c["argv"] for c in self.fx.core_calls()], [["owner", "release", "--confirm-stopped"]])

    def test_release_requires_terminal(self):
        code, _, err = self.release(tty=False)
        self.assertEqual(code, 2)
        self.assertIn("터미널에서 실행한다", err)
        self.assertEqual(self.fx.core_calls(), [])

    def test_ah9_status_without_terminal(self):
        self.write_ledger({"d-1": ("T-1", "RUNNING"), "d-2": ("T-2", "RUNNING"), "d-3": ("T-3", "FINISHED")})
        self.fx.core({"owner status": resp(owner_status("paseo", 3, "paseo:3"))})
        env = clean_env()
        env.update(PYTHONIOENCODING="utf-8", ASTERBRAID_MANAGER_TOKEN=TOKEN)
        r = REAL_RUN([sys.executable, str(AB), "status", "--project", str(self.fx.root)], stdin=subprocess.DEVNULL,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8"))
        data = json.loads(r.stdout.decode("utf-8"))
        self.assertEqual(data["owner"]["kind"], "paseo")
        self.assertEqual(data["owner"]["fence"], "paseo:3")
        self.assertIs(data["owner"]["manager_token"], True)
        self.assertEqual(data["ledger"], "ok")
        self.assertEqual(data["attach"]["managerAgentId"], AGENT)
        self.assertEqual(data["dispatches"], {"RUNNING": 2, "FINISHED": 1})
        self.assertNotIn(TOKEN, r.stdout.decode("utf-8") + r.stderr.decode("utf-8"))
        self.assertEqual(self.fx.core_calls()[0]["env"], [], "Core child env carries no token")

    def test_status_without_ledger(self):
        code, out, err = self.run_helper("status", "--project", str(self.fx.root), tty=False)
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual((data["ledger"], data["attach"], data["dispatches"]), ("absent", None, {}))


class TestRealCore(HelperCase):
    """The real Core (M1-OWN) copied into the temporary repository; only the terminal proof is simulated."""
    REAL_CORE = True

    def core_status_raw(self):
        r = REAL_RUN([sys.executable, str(self.fx.root / ".claude" / "hooks" / "sched_core.py"), "owner", "status"],
                     cwd=str(self.fx.root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                     env=clean_env(), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8"))
        return json.loads(r.stdout.decode("utf-8"))

    def status(self):
        code, out, err = self.run_helper("status", "--project", str(self.fx.root), tty=False)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_real_core_attach_token_release(self):
        raw = self.core_status_raw()
        self.assertLessEqual(set(ab._OWNER_KEYS), set(raw), "helper status keys exist in the real Core output")
        st = self.status()
        self.assertEqual((st["owner"]["kind"], st["owner"]["epoch"], st["owner"]["fence"]), ("legacy-claude", 0, None))

        # legacy -> owner acquire paseo (real Core, simulated terminal proof)
        code, out, err = self.attach()
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "attach 완료: Manager {}, 소유 paseo:1\n".format(AGENT))
        att1 = self.fx.paseo_calls()[0]["attach"]
        self.assertEqual((att1["fence"], att1["epoch"]), ("paseo:1", 1))
        state = self.fx.core_state()
        self.assertEqual(state["owner"]["kind"], "paseo")
        self.assertEqual(state["manager_token_sha256"], att1["managerTokenSha256"],
                         "the token in the attach file is the one Core issued")
        st = self.status()
        self.assertEqual((st["owner"]["kind"], st["owner"]["fence"], st["owner"]["manager_token"]),
                         ("paseo", "paseo:1", True))

        # paseo -> owner token: new token, same epoch
        code, out, err = self.attach()
        self.assertEqual(code, 0, err)
        att2 = self.fx.paseo_calls()[1]["attach"]
        self.assertEqual((att2["fence"], att2["epoch"]), ("paseo:1", 1))
        self.assertNotEqual(att2["managerTokenSha256"], att1["managerTokenSha256"])
        self.assertEqual(self.fx.core_state()["manager_token_sha256"], att2["managerTokenSha256"])
        self.assertEqual(self.attach_files(), [])

        # release (no ledger) -> legacy, token hash dropped
        code, out, err = self.run_helper("release", "--project", str(self.fx.root))
        self.assertEqual(code, 0, err)
        self.assertIn("release 완료: 소유 legacy-claude (epoch 2)", out)
        st = self.status()
        self.assertEqual((st["owner"]["kind"], st["owner"]["epoch"], st["owner"]["manager_token"]),
                         ("legacy-claude", 2, False))
        self.assertNotIn("manager_token_sha256", self.fx.core_state())

    def test_real_core_release_when_legacy_fails_cleanly(self):
        code, out, err = self.run_helper("release", "--project", str(self.fx.root))
        self.assertEqual(code, 2)
        self.assertIn("owner 명령 실패(exit 2)", err)
        self.assertEqual(out, "")


def _make_exe(folder, name="paseo"):
    """A planted `paseo` that is never run by these tests (the guard would block it anyway)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        p = folder / (name + ".cmd")
        p.write_text("@echo off\r\nexit /b 0\r\n", encoding="ascii")
    else:
        p = folder / name
        p.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        p.chmod(0o755)
    return p


def _swap_drive_case(path):
    s = str(path)
    if len(s) > 1 and s[1] == ":":
        return (s[0].lower() if s[0].isupper() else s[0].upper()) + s[1:]
    return s


class TestCmdMetacharacters(HelperCase):
    """FAIL 1 (verifier-2): cmd.exe interprets metacharacters in arguments of a .cmd/.bat target."""

    def cmd_paseo(self, folder=None):
        if os.name == "nt" and folder is None:
            return self.fx.paseo
        target = Path(folder or self.fx.fx) / "fake-paseo.cmd"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(str(self.fx.paseo), str(target))
        if os.name != "nt":
            target.chmod(0o755)
        return target

    def test_check_cmd_args_rejects_every_metacharacter(self):
        for ch in '&|^%<>!"()\r\n':
            with self.subTest(ch=repr(ch)):
                with self.assertRaises(ab.Refused):
                    ab.check_cmd_args(["C:/x/paseo.cmd", "run", "--cwd", "C:/p" + ch + "q"])
                with self.assertRaises(ab.Refused):
                    ab.check_cmd_args(["C:/x" + ch + "y/paseo.BAT", "run"])
        # not a cmd.exe target, or no metacharacter: allowed
        ab.check_cmd_args(["C:/x/paseo.exe", "run", "--cwd", "C:/p&q"])
        ab.check_cmd_args(["C:/x/paseo.cmd", "run", "--cwd", "C:/공백 한글/프로젝트 a", ab.MANAGER_PROMPT])

    def test_metacharacter_in_project_root_is_refused_before_core(self):
        paseo = self.cmd_paseo()
        for i, ch in enumerate("&%^!()"):
            with self.subTest(ch=ch):
                fx = Fixture(Path(self.tmp) / "m{}".format(i), name="proj{}whoami x".format(ch))
                code, out, err = self.run_helper("attach", "--project", str(fx.root), "--paseo", str(paseo))
                self.assertEqual(code, 2)
                self.assertIn("cmd 메타문자", err)
                self.assertEqual(fx.core_calls(), [], "refused before owner status")
                self.assertEqual(fx.paseo_calls(), [])
                self.assertEqual(self.fx.paseo_calls(), [], "the fake .cmd never ran")

    def test_metacharacter_in_paseo_path_is_refused(self):
        paseo = self.cmd_paseo(Path(self.tmp) / "bin&dir")
        code, out, err = self.run_helper("attach", "--project", str(self.fx.root), "--paseo", str(paseo))
        self.assertEqual(code, 2)
        self.assertIn("cmd 메타문자", err)
        self.assertEqual(self.fx.core_calls(), [])
        self.assertEqual(self.fx.paseo_calls(), [])

    def test_positive_control_space_and_korean_through_cmd(self):
        fx = Fixture(Path(self.tmp) / "양성 대조", name="공백 한글 프로젝트")
        self.fx = fx
        code, out, err = self.run_helper("attach", "--project", str(fx.root), "--paseo", str(self.cmd_paseo()))
        self.assertEqual(code, 0, err)
        self.assertEqual(norm(fx.paseo_calls()[0]["argv"][2]), norm(fx.root))


class TestPaseoLocation(unittest.TestCase):
    """FAIL 2 (verifier-2): no cwd-first lookup; never a paseo inside the project root or the cwd."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="abpaseo-loc-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.root = self.tmp / "proj"
        self.root.mkdir()
        self.outside = self.tmp / "tools"
        self.neutral = self.tmp / "neutral"   # a cwd that contains none of the files under test
        self.neutral.mkdir()
        old = os.getcwd()
        self.addCleanup(os.chdir, old)

    def env(self, *entries):
        e = {"PATH": os.pathsep.join(str(x) for x in entries)}
        if os.name == "nt":
            e["PATHEXT"] = ".COM;.EXE;.BAT;.CMD"
        return e

    def test_absolute_entries_in_order(self):
        a = _make_exe(self.tmp / "a")
        _make_exe(self.tmp / "b")
        found = ab.resolve_executable("paseo", self.env(self.tmp / "missing", self.tmp / "a", self.tmp / "b"))
        self.assertEqual(os.path.normcase(found), os.path.normcase(str(a)))

    def test_cwd_is_never_searched(self):
        _make_exe(self.tmp / "cwd")
        os.chdir(str(self.tmp / "cwd"))
        self.assertIsNone(ab.resolve_executable("paseo", self.env(self.tmp / "empty")))

    def test_relative_or_empty_entry_supplying_paseo_is_refused(self):
        _make_exe(self.tmp / "cwd")
        a = _make_exe(self.tmp / "a")
        os.chdir(str(self.tmp / "cwd"))
        for entries in ((".", self.tmp / "a"), ("", self.tmp / "a")):
            with self.subTest(entries=entries[0]):
                with self.assertRaises(ab.Refused) as cm:
                    ab.resolve_executable("paseo", self.env(*entries))
                self.assertIn("상대 PATH 항목", str(cm.exception))
        # a relative entry without the file is skipped
        os.chdir(str(self.neutral))
        found = ab.resolve_executable("paseo", self.env("nothing-here", self.tmp / "a"))
        self.assertEqual(os.path.normcase(found), os.path.normcase(str(a)))

    def test_location_inside_root_or_cwd_or_relative_is_refused(self):
        inside = _make_exe(self.root / "bin")
        with self.assertRaises(ab.Refused) as cm:
            ab.check_paseo_location(inside, self.root)
        self.assertIn("프로젝트 루트 안", str(cm.exception))
        cwd_exe = _make_exe(self.tmp / "cwd")
        os.chdir(str(self.tmp / "cwd"))
        with self.assertRaises(ab.Refused) as cm:
            ab.check_paseo_location(cwd_exe, self.root)
        self.assertIn("현재 폴더(cwd) 안", str(cm.exception))
        with self.assertRaises(ab.Refused):
            ab.check_paseo_location(os.path.join("bin", "paseo"), self.root)
        os.chdir(str(self.neutral))
        ok = _make_exe(self.outside)
        self.assertEqual(ab.check_paseo_location(ok, self.root), str(ok))

    def test_drive_letter_case(self):
        if os.name != "nt":
            self.assertEqual(_swap_drive_case(self.root), str(self.root))  # no drive letters on POSIX
            return
        inside = _make_exe(self.root / "bin")
        os.chdir(str(self.neutral))
        for exe, root in ((_swap_drive_case(inside), self.root), (inside, _swap_drive_case(self.root))):
            with self.assertRaises(ab.Refused):
                ab.check_paseo_location(exe, root)

    def test_junction_into_root_is_refused(self):
        _make_exe(self.root / "bin")
        link = self.tmp / "link"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(self.root / "bin"), str(link))
            name = "paseo.cmd"
        else:
            os.symlink(str(self.root / "bin"), str(link))
            name = "paseo"
        os.chdir(str(self.neutral))
        with self.assertRaises(ab.Refused) as cm:
            ab.check_paseo_location(link / name, self.root)
        self.assertIn("프로젝트 루트 안", str(cm.exception))
        # found through PATH via the junction: still refused by resolve_paseo
        with mock.patch.dict(os.environ, self.env(link), clear=False):
            with self.assertRaises(ab.Refused):
                ab.resolve_paseo("", self.root)

    def test_given_paseo_relative_or_inside_root(self):
        inside = _make_exe(self.root / "bin")
        os.chdir(str(self.root))
        with self.assertRaises(ab.Refused) as cm:
            ab.resolve_paseo(os.path.join("bin", inside.name), self.root)
        self.assertIn("절대 경로", str(cm.exception))
        os.chdir(str(self.neutral))
        with self.assertRaises(ab.Refused) as cm:
            ab.resolve_paseo(str(inside), self.root)
        self.assertIn("프로젝트 루트 안", str(cm.exception))


class TestPaseoLocationAttach(HelperCase):
    def test_planted_paseo_in_root_on_path_refused_before_core(self):
        _make_exe(self.fx.root)
        env = {"PATH": str(self.fx.root) + os.pathsep + os.environ.get("PATH", "")}
        code, out, err = self.run_helper("attach", "--project", str(self.fx.root), env=env)
        self.assertEqual(code, 2)
        self.assertIn("프로젝트 루트 안", err)
        self.assertEqual(self.fx.core_calls(), [])
        self.assertEqual(self.spawned_paseo(), [])

    def test_planted_paseo_in_cwd_is_not_found(self):
        planted = Path(self.tmp) / "cwd"
        _make_exe(planted)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(str(planted))
        empty = Path(self.tmp) / "empty"
        empty.mkdir()
        sysdirs = [d for d in os.environ.get("PATH", "").split(os.pathsep)
                   if d and os.path.isabs(d) and not ab.resolve_executable("paseo", {"PATH": d})]
        code, out, err = self.run_helper("attach", "--project", str(self.fx.root),
                                         env={"PATH": os.pathsep.join([str(empty)] + sysdirs)})
        self.assertEqual(code, 2)
        self.assertIn("paseo를 찾지 못했다", err)
        self.assertEqual(self.fx.core_calls(), [])


class TestRoleConfig(unittest.TestCase):
    """RC-1..RC-6 (Python side of the shared table, §5.4.1)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="abpaseo-rc-"))
        self.addCleanup(shutil.rmtree, str(self.root), True)

    def write(self, cfg):
        d = self.root / ".asterbraid"
        d.mkdir(exist_ok=True)
        data = (cfg if isinstance(cfg, str) else json.dumps(cfg)).encode("utf-8")
        (d / "paseo.json").write_bytes(data)
        return data

    def test_rc1_valid(self):
        data = self.write(GOOD_CFG)
        res = ab.load_role_config(self.root)
        self.assertTrue(res["ok"])
        self.assertEqual(res["revision"], hashlib.sha256(data).hexdigest())
        self.assertEqual(ab.manager_model(self.root), MODEL)

    def test_rc2_unknown_keys(self):
        for cfg in (dict(GOOD_CFG, extra=1),
                    {"schemaVersion": 1, "roles": {"planner": {"provider": "claude", "model": "m"}}},
                    {"schemaVersion": 1, "roles": {"manager": {"provider": "claude", "model": "m", "mode": "auto"}}},
                    {"schemaVersion": 2, "roles": {}}):
            self.write(cfg)
            self.assertFalse(ab.load_role_config(self.root)["ok"], cfg)

    def test_rc3_provider_upper_case(self):
        for provider in ("Claude", "claude\n"):
            self.write({"schemaVersion": 1, "roles": {"manager": {"provider": provider, "model": "m"}}})
            self.assertFalse(ab.load_role_config(self.root)["ok"], repr(provider))

    def test_rc4_model_rule(self):
        for model in ("", "-m", "m m", "a" * 101, "m/x", "m1\n", "m1\r\n"):
            self.write({"schemaVersion": 1, "roles": {"manager": {"provider": "claude", "model": model}}})
            self.assertFalse(ab.load_role_config(self.root)["ok"], repr(model))
        self.write({"schemaVersion": 1, "roles": {"manager": {"provider": "claude", "model": "a" * 100}}})
        self.assertTrue(ab.load_role_config(self.root)["ok"])

    def test_rc5_implementer_equals_verifier(self):
        cfg = json.loads(json.dumps(GOOD_CFG))
        cfg["roles"]["verifier"]["model"] = cfg["roles"]["implementer"]["model"]
        self.write(cfg)
        res = ab.load_role_config(self.root)
        self.assertFalse(res["ok"])
        self.assertIn("서로 다른 모델", res["message"])

    def test_rc6_missing_file_means_roles_unset(self):
        res = ab.load_role_config(self.root)
        self.assertTrue(res["ok"])
        self.assertEqual(res["config"]["roles"], {})
        self.assertIsNone(res["revision"])
        with self.assertRaises(ab.Refused) as cm:
            ab.manager_model(self.root)
        self.assertIn("설정 필요: .asterbraid/paseo.json roles.manager", str(cm.exception))

    def test_role_missing_and_bad_json(self):
        self.write({"schemaVersion": 1, "roles": {"implementer": {"provider": "claude", "model": "a"}}})
        with self.assertRaises(ab.Refused):
            ab.manager_model(self.root)
        self.write("{not json")
        self.assertFalse(ab.load_role_config(self.root)["ok"])

    def test_anchors_reject_trailing_newline(self):
        """`$` matches before a final newline; every pattern check uses fullmatch (same as TS role-config.ts)."""
        for rx, good in ((ab.MODEL_RE, "m1"), (ab.PROVIDER_RE, "claude"), (ab.AGENT_ID_RE, AGENT), (ab.TOKEN_RE, "t0k")):
            self.assertTrue(rx.fullmatch(good))
            self.assertIsNone(rx.fullmatch(good + "\n"))
        self.assertIsNone(ab._agent_id_from(json.dumps({"agentId": AGENT + "\n"})))


class TestChildEnv(unittest.TestCase):
    def test_child_env_rules(self):
        base = {"ASTERBRAID_USER_SESSION": "s", "asterbraid_manager_token": "m", "GITHUB_TOKEN": "g",
                "PASEO_X": "p", "CLAUDE_Y": "c", "VERIFY_CONFIG": "v", "VERIFY_TIMEOUT": "9", "GIT_DIR": "d",
                "GIT_CONFIG_COUNT": "1", "MY_API_KEY": "k", "PATH": "/bin"}
        env = ab.child_env(base)
        self.assertEqual(env["PATH"], "/bin")
        self.assertEqual(env["VERIFY_TIMEOUT"], "9")
        for name in ("ASTERBRAID_USER_SESSION", "asterbraid_manager_token", "GITHUB_TOKEN", "PASEO_X", "CLAUDE_Y",
                     "VERIFY_CONFIG", "GIT_DIR", "GIT_CONFIG_COUNT", "MY_API_KEY"):
            self.assertNotIn(name, env)
        self.assertNotIn("ASTERBRAID_OWNER", env)
        self.assertEqual((env["PYTHONUTF8"], env["PYTHONIOENCODING"], env["GIT_TERMINAL_PROMPT"]), ("1", "utf-8", "0"))


if __name__ == "__main__":
    unittest.main()
