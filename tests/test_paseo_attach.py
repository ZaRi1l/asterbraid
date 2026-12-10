"""ab_paseo.py helper tests (M2-ATTACH, AH-1..AH-14 and RC-* Python).

Contract: docs/asterbraid/design/2026-12-10-1714-M2-DESIGN.md §5.4.1, §5.4.2, §5.4.4 and §16 (M2-ATTACH).
Every test works in a temporary Git repository outside this repository. Core is a fake
`.claude/hooks/sched.py` that answers `owner status|acquire|token|release` from a scenario file and logs
its argv; `paseo` is a fake executable (`.cmd` on Windows, sh on POSIX) that plays the bridge: it reads
and deletes the attach file, writes the ack and prints an agentId. No real Paseo, daemon or Core runs.
All token values are fake.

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
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
AB = REPO / "integrations" / "paseo" / "ab_paseo.py"


def load_ab():
    spec = importlib.util.spec_from_file_location("ab_paseo_under_test", str(AB))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ab = load_ab()
REAL_RUN = subprocess.run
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

FAKE_PASEO = r'''
import hashlib, json, os, sys
from pathlib import Path
SCEN = {scen!r}
LOG = {log!r}
argv = sys.argv[1:]
with open(SCEN, encoding="utf-8") as f:
    scen = json.load(f)
names = sorted(k for k in os.environ if k.upper().startswith(("ASTERBRAID_", "PASEO_", "CLAUDE_"))
               or "TOKEN" in k.upper())
rec = {{"argv": argv, "cwd": os.getcwd(), "env": names, "attach": None}}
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
with open(LOG, "a", encoding="utf-8") as f:
    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
sys.stdout.buffer.write((scen.get("noise", "") + json.dumps({{"agentId": scen["agent"], "status": "created"}})
                         + "\n").encode("utf-8"))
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
    """A temporary main checkout with a fake Core, a role config and a fake paseo."""

    def __init__(self, base, name="proj"):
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
        (hooks / "sched.py").write_text(FAKE_CORE.format(scen=str(self.core_scen), log=str(self.core_log)),
                                        encoding="utf-8")
        script = self.fx / "fake_paseo.py"
        script.write_text(FAKE_PASEO.format(scen=str(self.paseo_scen), log=str(self.paseo_log)), encoding="utf-8")
        if os.name == "nt":
            # not named "paseo": tests/poc's spawn guard (active in the default suite) blocks that name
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
        (d / "paseo.json").write_text(json.dumps(cfg), encoding="utf-8")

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


def read_log(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.upper().startswith("GIT_") and not k.upper().startswith("ASTERBRAID_")}


def norm(p):
    return ab.norm_path(p)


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
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="abpaseo-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        ab._SECRETS.clear()
        self.fx = Fixture(self.tmp)
        self.spawned = []

    def run_helper(self, *argv, tty=True, ack_timeout=5.0, env=None):
        """In-process main() with a TTY stand-in; returns (code, stdout, stderr)."""
        def spy(cmd, *a, **kw):
            self.spawned.append({"argv": list(cmd), "kw": dict(kw)})
            return REAL_RUN(cmd, *a, **kw)
        o, e = io.StringIO(), io.StringIO()
        base_env = clean_env()
        base_env.update(env or {})
        with mock.patch.object(ab, "_is_tty", return_value=tty), \
                mock.patch.object(ab, "ACK_TIMEOUT_S", ack_timeout), \
                mock.patch.object(ab, "ACK_POLL_S", 0.05), \
                mock.patch.object(ab.subprocess, "run", side_effect=spy), \
                mock.patch.dict(os.environ, base_env, clear=True), \
                contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            code = ab.main(list(argv))
        return code, o.getvalue(), e.getvalue()

    def attach(self, *extra, **kw):
        return self.run_helper("attach", "--project", str(self.fx.root), "--paseo", str(self.fx.paseo), *extra, **kw)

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
        acq = [s for s in self.spawned if s["argv"][2:4] == ["owner", "acquire"]][0]
        self.assertIsNone(acq["kw"].get("stdin"))
        self.assertIsNone(acq["kw"].get("stderr"))
        self.assertEqual(acq["kw"].get("stdout"), subprocess.PIPE)
        self.assertNotIn("ASTERBRAID_OWNER", acq["kw"]["env"])
        st = [s for s in self.spawned if s["argv"][2:4] == ["owner", "status"]][0]
        self.assertEqual(st["kw"].get("stdin"), subprocess.DEVNULL)

        (p,) = self.fx.paseo_calls()
        argv = p["argv"]
        nonce = argv[argv.index("--label") + 1].split("=", 1)[1]
        self.assertRegex(nonce, r"^[0-9a-f]{32}$")
        self.assertEqual(argv[:2], ["run", "--cwd"])
        self.assertEqual(norm(argv[2]), norm(self.fx.root))
        self.assertEqual(argv[3:], ["--provider", "claude/" + MODEL, "--mode", "default",
                                    "--label", "asterbraid_attach=" + nonce, "--title", "AsterBraid Manager",
                                    "--no-wait", "--json", ab.MANAGER_PROMPT])
        self.assertEqual(p["env"], [])
        pz = [s for s in self.spawned if Path(s["argv"][0]).name.lower().startswith("fake-paseo")][0]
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
        tok = [s for s in self.spawned if s["argv"][2:4] == ["owner", "token"]][0]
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

    def test_ack_for_another_agent_is_refused(self):
        self.fx.bridge(ack_agent="aaaaaaaa-1111-4222-8333-444455556666")
        code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("Manager가 이 attach가 만든 에이전트와 다르다", err)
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

    def test_ah10_linked_worktree_is_refused(self):
        wt = Path(self.tmp) / "wt 작업"
        self.fx.git("worktree", "add", "-q", "--detach", str(wt))
        (wt / ".claude" / "hooks").mkdir(parents=True)
        shutil.copy(str(self.fx.root / ".claude" / "hooks" / "sched.py"), str(wt / ".claude" / "hooks" / "sched.py"))
        code, out, err = self.run_helper("attach", "--project", str(wt), "--paseo", str(self.fx.paseo))
        self.assertEqual(code, 2)
        self.assertIn("메인 체크아웃이 아니다", err)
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

    def test_ah11_token_with_space_is_refused(self):
        bad = dict(ACQUIRE_OK, manager_token="fake tok with spaces")
        self.fx.core({"owner status": resp(owner_status()), "owner acquire": resp(bad)})
        code, out, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("Core 출력 형식이 예상과 다르다", err)
        self.assertNotIn("fake tok with spaces", out + err)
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

    def test_missing_manager_config_refused_before_core(self):
        (self.fx.root / ".asterbraid" / "paseo.json").unlink()
        code, _, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("설정 필요: .asterbraid/paseo.json roles.manager", err)
        self.assertEqual(self.fx.core_calls(), [])

    def test_non_claude_manager_refused_before_core(self):
        self.fx.set_config({"schemaVersion": 1, "roles": {"manager": {"provider": "codex", "model": "gpt-x"}}})
        code, _, err = self.attach()
        self.assertEqual(code, 2)
        self.assertIn("claude만", err)
        self.assertEqual(self.fx.core_calls(), [])

    def test_missing_paseo_refused_before_core(self):
        code, _, err = self.run_helper("attach", "--project", str(self.fx.root), "--paseo", str(Path(self.tmp) / "nope"))
        self.assertEqual(code, 2)
        self.assertIn("paseo 실행 파일이 없다", err)
        self.assertEqual(self.fx.core_calls(), [])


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
        rel = [s for s in self.spawned if s["argv"][2:4] == ["owner", "release"]][0]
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

    def test_release_corrupt_ledger_needs_confirm(self):
        self.write_ledger({}, raw="{not json")
        code, _, err = self.release()
        self.assertEqual(code, 2)
        self.assertIn("ledger를 읽지 못했다", err)
        self.assertEqual(self.fx.core_calls(), [])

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
        self.write({"schemaVersion": 1, "roles": {"manager": {"provider": "Claude", "model": "m"}}})
        self.assertFalse(ab.load_role_config(self.root)["ok"])

    def test_rc4_model_rule(self):
        for model in ("", "-m", "m m", "a" * 101, "m/x"):
            self.write({"schemaVersion": 1, "roles": {"manager": {"provider": "claude", "model": model}}})
            self.assertFalse(ab.load_role_config(self.root)["ok"], model)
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
        with self.assertRaises(ab.Refused) as cm:
            ab.manager_model(self.root)
        self.assertIn("설정 필요: .asterbraid/paseo.json roles.manager", str(cm.exception))

    def test_role_missing_and_bad_json(self):
        self.write({"schemaVersion": 1, "roles": {"implementer": {"provider": "claude", "model": "a"}}})
        with self.assertRaises(ab.Refused):
            ab.manager_model(self.root)
        self.write("{not json")
        self.assertFalse(ab.load_role_config(self.root)["ok"])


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
