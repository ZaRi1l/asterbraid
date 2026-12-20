#!/usr/bin/env python3
"""AsterBraid Paseo user helper: attach / release / status.

Contract: docs/asterbraid/design/2026-12-10-1714-M2-DESIGN.md §5.4.1, §5.4.2, §5.4.4 (M2-ATTACH) and
docs/asterbraid/design/2026-12-10-2313-M2-DESIGN-REV2.md §R2-D (revision 2.1).

  ab_paseo.py attach  --project PATH [--paseo EXE] [--confirm-stopped]
  ab_paseo.py release --project PATH [--confirm-stopped]
  ab_paseo.py status  --project PATH

attach  (terminal only) takes Core ownership for paseo (`owner acquire paseo`, or `owner token` when
        paseo already owns the project; the user types the Core confirmation code), hands the manager
        token to the bridge through a one-shot attach file, creates the Manager agent with `paseo run`
        and waits for the bridge's ack.
        Check order (fixed, REV2 §R2-D.2 #4): (1) terminal (2) project: git toplevel, main checkout,
        Core present (3) role setting manager (4) paseo executable (absolute PATH entries only, not inside
        the project root or cwd; a .cmd/.bat target gets no argument with a cmd metacharacter)
        (5) `owner status` (6) `owner
        acquire`/`owner token` (7) attach file (8) `paseo run` (9) ack. A refusal in (1)-(5) leaves the
        owner unchanged. After (7) every exit path deletes the attach file.
release (terminal only) gives ownership back with `owner release` after checking the bridge ledger.
status  prints `owner status` and a ledger summary (no secrets).

The manager token is written to the attach file only. It never goes to stdout, stderr, logs or the
environment of a child process; every message passes through `redact()` as a last safety net.
Limit (D-43): PASEO_* (and ASTERBRAID_*, CLAUDE_*, secret-named variables) are removed from the Core
and `paseo` child environments, so the helper only reaches the Paseo daemon of the default home. A
daemon started with PASEO_HOME is not supported. If `paseo run` times out, the helper ends its process
tree (taskkill /T on Windows, killpg on POSIX); if `paseo run` started the daemon as its own child, the
daemon may end with it [unverified, M2-LIVE L-P1].
Exit codes: 0 ok, 2 refused or failed. Standard library only, Python 3.8 compatible.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROLES = ("manager", "implementer", "verifier")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")
PROVIDER_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
ALLOWED_PROVIDERS = ("claude",)
AGENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
TOKEN_RE = re.compile(r"^[^\s\x00-\x1f\x7f]{1,256}$")
SECRET_RUN_RE = re.compile(r"[A-Za-z0-9_\-]{16,}")
NONTERMINAL_PHASES = ("RESERVED", "CREATED", "PROMPT_PENDING", "RUNNING", "ATTENTION", "UNKNOWN")

MANAGER_TITLE = "AsterBraid Manager"
MANAGER_PROMPT = "AsterBraid Manager로 시작한다. ab_status 도구를 한 번 호출하고 결과를 요약한다."
ATTACH_LABEL = "asterbraid_attach"
CORE_TIMEOUT_S = 30
CORE_INTERACTIVE_TIMEOUT_S = 300   # the user types the Core confirmation code (Core waits 120 s)
PASEO_RUN_TIMEOUT_S = 120
ACK_TIMEOUT_S = 60.0
ACK_POLL_S = 0.5

MSG_TTY = "터미널에서 실행한다(소유권 전환은 확인 코드 입력이 필요하다)"
MSG_FORMAT = ("Core 출력 형식이 예상과 다르다(owner는 이미 바뀌었을 수 있다. ab_paseo.py status로 확인한 뒤 "
              "attach를 다시 하면 토큰이 새로 발급된다)")
MSG_NO_ACK = ("bridge가 응답하지 않았다(플러그인 꺼짐·데몬 꺼짐 확인). 다시 attach하면 토큰을 새로 발급해 "
              "이전 것은 무효가 된다")

_SECRETS = []  # values that must never be printed (filled as soon as they are seen)


class Refused(Exception):
    """A user-facing refusal: printed (redacted) to stderr, exit 2."""


# ---------------------------------------------------------------- output

def _register_secret(value):
    if isinstance(value, str) and value and value not in _SECRETS:
        _SECRETS.append(value)
        _SECRETS.sort(key=len, reverse=True)


def _register_raw(text):
    """Treat every long opaque run in untrusted Core output as a possible secret."""
    for m in SECRET_RUN_RE.finditer(text or ""):
        _register_secret(m.group(0))


def redact(text):
    s = str(text)
    for v in _SECRETS:
        s = s.replace(v, "[REDACTED]")
    return s


def say(msg):
    sys.stderr.write(redact(msg) + "\n")
    sys.stderr.flush()


def out(msg):
    sys.stdout.write(redact(msg) + "\n")
    sys.stdout.flush()


def _is_tty():
    return bool(sys.stdin and sys.stdin.isatty() and sys.stderr and sys.stderr.isatty())


# ---------------------------------------------------------------- environment, paths

_DROP_EXACT = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
               "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"}
_DROP_PREFIX = ("ASTERBRAID_", "CLAUDE_", "PASEO_")
_DROP_PARTS = ("TOKEN", "SECRET", "PASSWORD", "PASSWD", "APIKEY", "API_KEY", "ACCESS_KEY", "PRIVATE_KEY",
               "CREDENTIAL", "COOKIE")


def child_env(base=None):
    """§5.2.3 childEnv in Python, without ASTERBRAID_OWNER (the helper is the user, not an owner)."""
    base = os.environ if base is None else base
    env = {}
    for name, value in base.items():
        if value is None:
            continue
        up = name.upper()
        if up.startswith(_DROP_PREFIX) or up in _DROP_EXACT:
            continue
        if up.startswith("VERIFY_") and up != "VERIFY_TIMEOUT":
            continue
        if any(p in up for p in _DROP_PARTS):
            continue
        env[name] = value
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", GIT_TERMINAL_PROMPT="0")
    return env


def norm_path(p):
    """§5.3.1 normPath: resolve, real path, lower case on win32, forward slashes, no trailing slash."""
    try:
        s = os.path.realpath(os.path.abspath(str(p)))
    except OSError:
        s = os.path.abspath(str(p))
    if os.name == "nt":
        s = s.lower()
    s = s.replace("\\", "/")
    while len(s) > 1 and s.endswith("/") and not re.fullmatch(r"[a-z]:/", s, re.I):
        s = s[:-1]
    return s


def _git(project, *args):
    try:
        r = subprocess.run(["git", "-C", str(project)] + list(args), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=child_env(), timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return r.stdout.decode("utf-8", "replace").strip()


class Project:
    def __init__(self, root, common_dir):
        self.root = root                      # Path, native
        self.common_dir = common_dir          # Path, native
        self.core_dir = root / ".claude" / "hooks"
        self.sched = self.core_dir / "sched.py"
        self.bridge_dir = common_dir / "claude-auto" / "paseo-bridge"
        self.attach_dir = self.bridge_dir / "attach"
        self.ledger = self.bridge_dir / "ledger.json"


def project_context(project):
    """git toplevel + main checkout condition (§5.3.1) + Core present. Refused otherwise."""
    if not Path(project).is_dir():
        raise Refused("프로젝트 폴더가 없다: {}".format(project))
    top = _git(project, "rev-parse", "--show-toplevel")
    paths = _git(project, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    if not top or not paths or len(paths.splitlines()) != 2:
        raise Refused("Git 저장소가 아니다: {}".format(project))
    git_dir, common = paths.splitlines()
    root = Path(top)
    if norm_path(git_dir) != norm_path(common) or norm_path(os.path.dirname(common)) != norm_path(root):
        raise Refused("메인 체크아웃이 아니다(worktree·bare·separate git dir·submodule은 지원하지 않는다): {}"
                      .format(project))
    ctx = Project(Path(os.path.normpath(str(root))), Path(os.path.normpath(common)))
    if not ctx.sched.is_file():
        raise Refused("Core가 없다: .claude/hooks/sched.py")
    return ctx


# ---------------------------------------------------------------- role config (§5.4.1)

def load_role_config(root):
    """{ok: True, config, revision} | {ok: False, message}. A missing file is ok with no roles set."""
    path = Path(root) / ".asterbraid" / "paseo.json"
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return {"ok": True, "config": {"schemaVersion": 1, "roles": {}}, "revision": None}
    except OSError:
        return {"ok": False, "message": ".asterbraid/paseo.json을 읽지 못했다"}
    revision = hashlib.sha256(data).hexdigest()
    try:
        cfg = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {"ok": False, "message": ".asterbraid/paseo.json: JSON이 아니다"}
    if not isinstance(cfg, dict) or set(cfg) != {"schemaVersion", "roles"}:
        return {"ok": False, "message": ".asterbraid/paseo.json: 키는 schemaVersion, roles다"}
    if cfg["schemaVersion"] != 1 or isinstance(cfg["schemaVersion"], bool):
        return {"ok": False, "message": ".asterbraid/paseo.json schemaVersion: 1이어야 한다"}
    roles = cfg["roles"]
    if not isinstance(roles, dict):
        return {"ok": False, "message": ".asterbraid/paseo.json roles: 객체여야 한다"}
    for role, entry in roles.items():
        where = ".asterbraid/paseo.json roles.{}".format(role) if role in ROLES else ".asterbraid/paseo.json roles"
        if role not in ROLES:
            return {"ok": False, "message": "{}: 모르는 역할".format(where)}
        if not isinstance(entry, dict) or set(entry) != {"provider", "model"}:
            return {"ok": False, "message": "{}: 키는 provider, model이다".format(where)}
        if not isinstance(entry["provider"], str) or not PROVIDER_RE.fullmatch(entry["provider"]):
            return {"ok": False, "message": "{}.provider: 형식이 맞지 않다".format(where)}
        if not isinstance(entry["model"], str) or not MODEL_RE.fullmatch(entry["model"]):
            return {"ok": False, "message": "{}.model: 형식이 맞지 않다".format(where)}
    imp, ver = roles.get("implementer"), roles.get("verifier")
    if imp and ver and imp["model"] == ver["model"]:
        return {"ok": False, "message": ".asterbraid/paseo.json: implementer와 verifier는 서로 다른 모델이다"}
    return {"ok": True, "config": cfg, "revision": revision}


def manager_model(root):
    """The manager model id, or Refused (setting error, missing role, provider other than claude)."""
    res = load_role_config(root)
    if not res["ok"]:
        raise Refused(res["message"])
    entry = res["config"]["roles"].get("manager")
    if entry is None:
        raise Refused("설정 필요: .asterbraid/paseo.json roles.manager")
    if entry["provider"] not in ALLOWED_PROVIDERS:
        raise Refused("지원하지 않는 공급자다(V0.1 Paseo는 claude만): roles.manager.provider")
    return entry["model"]


# ---------------------------------------------------------------- Core

def _core(ctx, args, interactive):
    """Run Core sched.py. interactive: stdin/stderr inherited (the user types the confirmation code),
    stdout piped only. Otherwise stdin closed and both streams piped. Returns (exit code, stdout text)."""
    argv = [os.path.abspath(sys.executable), str(ctx.sched)] + list(args)
    kw = dict(cwd=str(ctx.root), env=child_env(), stdout=subprocess.PIPE,
              timeout=CORE_INTERACTIVE_TIMEOUT_S if interactive else CORE_TIMEOUT_S)
    if not interactive:
        kw.update(stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        r = subprocess.run(argv, **kw)
    except subprocess.TimeoutExpired:
        raise Refused("owner 명령 시간 초과")
    except OSError:
        raise Refused("Core를 실행하지 못했다")
    return r.returncode, (r.stdout or b"").decode("utf-8", "replace")


def _parse_object(stdout):
    """The whole stdout (trimmed) must be one JSON object. Never echoes the text."""
    text = stdout.strip()
    try:
        obj = json.loads(text) if text.startswith("{") and text.endswith("}") else None
    except ValueError:
        obj = None
    if not isinstance(obj, dict):
        raise Refused(MSG_FORMAT)
    return obj


def owner_status(ctx):
    code, stdout = _core(ctx, ["owner", "status"], interactive=False)
    if code != 0:
        raise Refused("owner 명령 실패(exit {})".format(code))
    st = _parse_object(stdout)
    if not isinstance(st.get("kind"), str):
        raise Refused(MSG_FORMAT)
    return st


def _owner_secret_call(ctx, args):
    """owner acquire/token: interactive, stdout parsed strictly. Returns (object, token)."""
    code, stdout = _core(ctx, args, interactive=True)
    _register_raw(stdout)
    if code != 0:
        raise Refused("owner 명령 실패(exit {})".format(code))
    obj = _parse_object(stdout)
    token = obj.get("manager_token")
    _register_secret(token)
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        raise Refused(MSG_FORMAT)
    return obj, token


def _epoch_fence(epoch, fence):
    if isinstance(epoch, bool) or not isinstance(epoch, int) or epoch < 1 or fence != "paseo:{}".format(epoch):
        raise Refused(MSG_FORMAT)
    return epoch, fence


# ---------------------------------------------------------------- attach file, ack

def write_attach_file(attach_dir, nonce, payload):
    """Create <attach_dir>/<nonce>.json exclusively (0o600 file in a 0o700 folder). Returns the path.
    Raises FileExistsError if that name exists, Refused if the POSIX mode/owner check fails."""
    attach_dir = Path(attach_dir)
    os.makedirs(str(attach_dir), mode=0o700, exist_ok=True)
    final = attach_dir / "{}.json".format(nonce)
    tmp = attach_dir / "{}.json.tmp".format(nonce)
    if final.exists():
        raise FileExistsError(str(final))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        if final.exists():
            raise FileExistsError(str(final))
        os.replace(str(tmp), str(final))
    finally:
        if tmp.exists():
            tmp.unlink()
    if os.name != "nt":
        st = os.stat(str(final))
        if (st.st_mode & 0o777) != 0o600 or st.st_uid != os.getuid():
            _unlink(final)
            raise Refused("attach 파일 권한이 0o600·현재 사용자 소유가 아니다")
    return final


def _unlink(path):
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        say("파일을 지우지 못했다: {}".format(Path(path).name))


def wait_ack(ack_path):
    deadline = time.monotonic() + ACK_TIMEOUT_S
    while True:
        if ack_path.exists():
            try:
                data = json.loads(ack_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None  # still being written
            if isinstance(data, dict):
                _unlink(ack_path)
                return data
        if time.monotonic() >= deadline:
            return None
        time.sleep(ACK_POLL_S)


# ---------------------------------------------------------------- paseo

CMD_META = set('&|^%<>!"()\r\n')


def _env_get(environ, name, default=None):
    """Environment lookup by name, case-insensitive (Windows variable names)."""
    if name in environ:
        return environ[name]
    for key, value in environ.items():
        if key.upper() == name.upper():
            return value
    return default


def resolve_executable(name, environ):
    """Find `name` on PATH without ever looking in the current folder (unlike shutil.which on Windows).

    Only absolute PATH entries are searched, in order, with PATHEXT on Windows. An empty or relative
    entry is not searched; if it would supply `name` (resolved against the cwd) the lookup is refused."""
    exts = [""]
    if os.name == "nt":
        pathext = _env_get(environ, "PATHEXT") or ".COM;.EXE;.BAT;.CMD"
        listed = [e.lower() for e in pathext.split(os.pathsep) if e]
        exts = [""] if os.path.splitext(name)[1].lower() in listed else listed

    def candidate(folder):
        for ext in exts:
            path = os.path.join(folder, name + ext)
            if os.path.isfile(path) and (os.name == "nt" or os.access(path, os.X_OK)):
                return path
        return None

    for entry in (_env_get(environ, "PATH") or "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry or not os.path.isabs(entry):
            found = candidate(entry or os.curdir)
            if found:
                raise Refused("{} 실행 파일이 상대 PATH 항목({})에서 나온다: {}".format(
                    name, entry or "빈 항목", os.path.abspath(found)))
            continue
        found = candidate(entry)
        if found:
            return found
    return None


def _strip_win_prefix(text):
    if text.startswith("\\\\?\\UNC\\") or text.startswith("\\\\?\\unc\\"):
        return "\\\\" + text[8:]
    if text.startswith("\\\\?\\") or text.startswith("\\\\.\\"):
        return text[4:]
    return text


def _path_forms(path):
    """Normalized spellings of one path: absolute, resolved, and `\\\\?\\`-stripped variants (H-3)."""
    text = str(path)
    forms = set()
    for item in (text, _strip_win_prefix(text)):
        ab = os.path.abspath(item)
        forms.add(os.path.normcase(ab))
        forms.add(os.path.normcase(_strip_win_prefix(ab)))
        try:
            rp = os.path.realpath(item)
            forms.add(os.path.normcase(rp))
            forms.add(os.path.normcase(_strip_win_prefix(rp)))
        except (OSError, ValueError):
            pass
    return forms


def _inside(path_forms, base_forms):
    for p in path_forms:
        for b in base_forms:
            try:
                if os.path.commonpath([p, b]) == b:
                    return True
            except ValueError:  # different drives
                continue
    return False


def check_paseo_location(paseo, root):
    """Fail closed when the paseo executable could be a file the repository (or the cwd) put there."""
    paseo = str(paseo)
    if not os.path.isabs(paseo):
        raise Refused("paseo 실행 파일 경로가 상대 경로다: {}".format(paseo))
    forms = _path_forms(paseo)
    if _inside(forms, _path_forms(root)):
        raise Refused("paseo 실행 파일이 프로젝트 루트 안에 있다: {}".format(paseo))
    if _inside(forms, _path_forms(os.getcwd())):
        raise Refused("paseo 실행 파일이 현재 폴더(cwd) 안에 있다: {}".format(paseo))
    return paseo


def resolve_paseo(given, root):
    """④: --paseo (absolute only) or the first `paseo` on the absolute PATH entries; never inside root/cwd."""
    if given:
        if not os.path.isabs(given):
            raise Refused("--paseo는 절대 경로로 준다: {}".format(given))
        if not os.path.isfile(given):
            raise Refused("paseo 실행 파일이 없다: {}".format(given))
        return check_paseo_location(os.path.abspath(given), root)
    found = resolve_executable("paseo", os.environ)
    if not found:
        raise Refused("paseo를 찾지 못했다(--paseo로 지정한다)")
    return check_paseo_location(os.path.abspath(found), root)


def check_cmd_args(argv):
    """A .cmd/.bat target runs through cmd.exe, which interprets & | ^ % < > ! " ( ) and line breaks in
    arguments. Refuse (no escaping) when any argument has one; only the offending path is named."""
    if os.path.splitext(str(argv[0]))[1].lower() not in (".cmd", ".bat"):
        return
    for arg in argv:
        if CMD_META & set(str(arg)):
            raise Refused("cmd 메타문자(& | ^ % < > ! \" ( ) 줄바꿈)가 든 값은 paseo(.cmd)로 넘기지 않는다: {}"
                          .format(arg))


def paseo_run_argv(paseo, root, model, nonce):
    """`paseo run` for the Manager. Flags checked against Paseo 0.20.3 `addRunOptions` (see the test
    module docstring): --cwd, --provider provider/model, --mode, --label key=value, --title exist;
    --no-wait returns right after creation (default waits for the turn to finish, no limit) and --json
    is a root option copied to every subcommand (output {agentId, status, provider, cwd, title})."""
    return [paseo, "run", "--cwd", str(root), "--provider", "claude/{}".format(model), "--mode", "default",
            "--label", "{}={}".format(ATTACH_LABEL, nonce), "--title", MANAGER_TITLE, "--no-wait", "--json",
            MANAGER_PROMPT]


def _agent_id_from(stdout):
    """Pick only an agentId out of `paseo run` stdout; the rest (possibly a model reply) is dropped."""
    for line in [stdout.strip()] + stdout.splitlines():
        line = line.strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        aid = obj.get("agentId") if isinstance(obj, dict) else None
        if isinstance(aid, str) and AGENT_ID_RE.fullmatch(aid):
            return aid
    return None


def _kill_tree(proc):
    """End the process tree of our own child `proc` (REV2 §R2-D.1). True if it is still running after 10 s."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # started with start_new_session: pgid == pid
        except OSError:
            pass
    try:
        proc.wait(timeout=10)
        return False
    except subprocess.TimeoutExpired:
        return True


def run_paseo(argv, root):
    """Run `paseo run`; returns the agentId read from its --json output, or None."""
    check_cmd_args(argv)
    kw = dict(cwd=str(root), env=child_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
              stderr=subprocess.PIPE)
    if os.name != "nt":
        kw["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, **kw)
    except OSError:
        raise Refused("paseo를 실행하지 못했다")
    try:
        stdout, stderr = proc.communicate(timeout=PASEO_RUN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        if _kill_tree(proc):
            say("paseo 프로세스가 남았을 수 있다(pid {})".format(proc.pid))
        raise Refused("paseo run 시간 초과({}초). Manager가 만들어졌을 수 있다. ab_paseo.py status로 확인한다"
                      .format(PASEO_RUN_TIMEOUT_S))
    if proc.returncode != 0:
        tail = (stderr or b"").decode("utf-8", "replace").splitlines()[-5:]
        say("paseo run 실패(exit {})".format(proc.returncode))
        for line in tail:
            say("  " + line[:300])
        raise Refused("Manager 에이전트를 만들지 못했다")
    return _agent_id_from((stdout or b"").decode("utf-8", "replace"))


# ---------------------------------------------------------------- commands

def cmd_attach(a):
    if not _is_tty():
        raise Refused(MSG_TTY)
    ctx = project_context(a.project)
    model = manager_model(ctx.root)
    paseo = resolve_paseo(a.paseo, ctx.root)
    check_cmd_args(paseo_run_argv(paseo, ctx.root, model, "0" * 32))  # before any owner change
    st = owner_status(ctx)
    kind = st["kind"]
    if kind == "legacy-claude":
        args = ["owner", "acquire", "paseo", "--id", "paseo", "--reason", "paseo attach"]
        if a.confirm_stopped:
            args.append("--confirm-stopped")
        obj, token = _owner_secret_call(ctx, args)
        epoch, fence = _epoch_fence(obj.get("epoch"), obj.get("fence"))
    elif kind == "paseo":
        epoch, fence = _epoch_fence(st.get("epoch"), st.get("fence"))
        _, token = _owner_secret_call(ctx, ["owner", "token"])
    else:
        raise Refused("실행 소유자가 {}다. 먼저 그 모드를 놓는다".format(kind))

    nonce = secrets.token_hex(16)
    payload = {"schema": 1, "nonce": nonce, "fence": fence, "epoch": epoch, "managerToken": token,
               "python": os.path.abspath(sys.executable), "coreDir": str(ctx.core_dir), "root": str(ctx.root),
               "createdAt": datetime.now().astimezone().isoformat(timespec="seconds")}
    attach_path = ctx.attach_dir / "{}.json".format(nonce)
    ack_path = ctx.attach_dir / "{}.ack.json".format(nonce)
    write_attach_file(ctx.attach_dir, nonce, payload)
    try:
        run_id = run_paseo(paseo_run_argv(paseo, ctx.root, model, nonce), ctx.root)
        ack = wait_ack(ack_path)
    finally:
        _unlink(attach_path)  # the bridge deletes it on consumption; it never outlives the helper
    if ack is None:
        raise Refused(MSG_NO_ACK)
    if ack.get("status") != "ok":
        msg = ack.get("message") if isinstance(ack.get("message"), str) else ""
        raise Refused("bridge가 attach를 거부했다: {}".format(msg[:500] or "사유 없음"))
    agent = ack.get("managerAgentId")
    if not isinstance(agent, str) or not AGENT_ID_RE.fullmatch(agent):
        raise Refused("bridge ack 형식이 맞지 않다")
    if run_id is None:  # D-44: --json fixes the output; not reading it means the format changed
        raise Refused("Manager 에이전트 ID를 확인하지 못했다. ab_paseo.py status로 확인한다")
    if run_id != agent:
        raise Refused("bridge가 묶은 Manager가 이 attach가 만든 에이전트와 다르다. ab_paseo.py status로 확인한다")
    out("attach 완료: Manager {}, 소유 {}".format(agent, fence))
    return 0


def read_ledger(ctx):
    """(state, ledger): state is "absent" | "ok" | "corrupt". Read only; integrity is the bridge's job."""
    try:
        data = json.loads(ctx.ledger.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "absent", None
    except (OSError, ValueError):
        return "corrupt", None
    if not isinstance(data, dict) or not isinstance(data.get("dispatches", {}), dict):
        return "corrupt", None
    return "ok", data


def _running_dispatches(ledger):
    rows = []
    for did, b in sorted((ledger.get("dispatches") or {}).items()):
        if isinstance(b, dict) and b.get("phase") in NONTERMINAL_PHASES:
            rows.append("{} {}({}, {})".format(str(did)[:8], b.get("taskId"), b.get("role"), b.get("phase")))
    return rows


def cmd_release(a):
    if not _is_tty():
        raise Refused(MSG_TTY)
    ctx = project_context(a.project)
    state, ledger = read_ledger(ctx)
    if not a.confirm_stopped:
        if state == "corrupt":
            raise Refused("bridge ledger를 읽지 못했다. 에이전트를 멈춘 것을 확인했으면 --confirm-stopped")
        rows = _running_dispatches(ledger) if ledger else []
        if rows:
            raise Refused("실행 중일 수 있는 dispatch가 있다: {}. 에이전트를 멈춘 뒤 다시 하거나, 멈춘 것을 확인했으면 "
                          "--confirm-stopped".format(", ".join(rows)))
    args = ["owner", "release"] + (["--confirm-stopped"] if a.confirm_stopped else [])
    code, stdout = _core(ctx, args, interactive=True)
    _register_raw(stdout)
    if code != 0:
        raise Refused("owner 명령 실패(exit {})".format(code))
    obj = _parse_object(stdout)
    out("release 완료: 소유 {} (epoch {})".format(obj.get("kind"), obj.get("epoch")))
    return 0


_OWNER_KEYS = ("kind", "id", "epoch", "fence", "acquired_at", "last_write_at", "enforced", "manager_token",
               "manager_token_issued_at")


def cmd_status(a):
    ctx = project_context(a.project)
    st = owner_status(ctx)
    owner = {k: st.get(k) for k in _OWNER_KEYS}
    owner["manager_token"] = bool(owner["manager_token"])
    state, ledger = read_ledger(ctx)
    summary = {"owner": owner, "ledger": state, "attach": None, "dispatches": {}}
    if ledger:
        att = ledger.get("attach")
        if isinstance(att, dict):
            summary["attach"] = {"epoch": att.get("epoch"), "managerAgentId": att.get("managerAgentId"),
                                 "attachedAt": att.get("attachedAt")}
        for b in (ledger.get("dispatches") or {}).values():
            phase = b.get("phase") if isinstance(b, dict) else None
            if isinstance(phase, str):
                summary["dispatches"][phase] = summary["dispatches"].get(phase, 0) + 1
    out(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(prog="ab_paseo.py", description="AsterBraid Paseo helper (attach/release/status)")
    sub = ap.add_subparsers(dest="command")
    sub.required = True
    p = sub.add_parser("attach", help="소유권을 paseo로 잡고 Manager 에이전트를 만든다(터미널 전용)")
    p.add_argument("--project", required=True)
    p.add_argument("--paseo", default="")
    p.add_argument("--confirm-stopped", action="store_true")
    p = sub.add_parser("release", help="소유권을 legacy-claude로 돌린다(터미널 전용)")
    p.add_argument("--project", required=True)
    p.add_argument("--confirm-stopped", action="store_true")
    p = sub.add_parser("status", help="owner 상태와 bridge ledger 요약")
    p.add_argument("--project", required=True)
    return ap


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    a = build_parser().parse_args(argv)
    handler = {"attach": cmd_attach, "release": cmd_release, "status": cmd_status}[a.command]
    try:
        return handler(a)
    except Refused as e:
        say("[ab_paseo] 거부: {}".format(e))
        return 2
    except KeyboardInterrupt:
        say("[ab_paseo] 중단")
        return 2
    except Exception as e:  # never print a traceback: it could carry Core output
        say("[ab_paseo] 내부 오류: {}: {}".format(type(e).__name__, e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
