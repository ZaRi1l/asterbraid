"""ab-agy: AsterBraid launcher for the official Antigravity CLI (native-agy, experimental).

N-DESIGN 2026-12-10-1645 §5.7. Installed as <project>/.agents/asterbraid/session.py and started through
.agents/asterbraid/ab-agy(.cmd).

  session.py [start] [--effort {low,medium,high,xhigh}] [--conversation ID] [--confirm-stopped]
                     [--ack-account-error] [--dry-run]
  session.py role ROLE --task ID [--effort {low,medium,high,xhigh}] [--dry-run]
  session.py release [--confirm-stopped]
  session.py status

What it guarantees (the rest is Core's job):
- agy is started in exactly one place (spawn_agy), interactively, with a fixed argument list
  (build_argv). There is no way to pass other agy flags (-p, --model, --settings, ...).
- Ownership changes go through Core (`sched owner acquire|token|release`); the user types the Core
  confirmation code in this terminal. The launcher never relaxes permissions or the sandbox.
- The manager token and the owner fence reach agy only as environment variables. They are never put
  on a command line, printed, logged or written to a file. User-session and verifier secrets are
  removed from agy's environment.
- Every refusal happens before agy is started: stderr `[ab-agy] 거부: <사유>`, exit 2.

Python 3.8 compatible, standard library only. Does not import the other AsterBraid agy modules except
capabilities.py from its own folder (display only).
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

TOOL = "ab-agy"
EFFORTS = ("low", "medium", "high", "xhigh")
ROLE_CHOICES = ("implementer", "verifier", "architect", "researcher", "designer")
MANAGER_ROLES = ("manager", "asterbraid-explore")
AGENT_ROLES = ("manager", "implementer", "verifier", "architect", "researcher", "designer", "asterbraid-explore")

MANIFEST = ".agents/asterbraid/manifest.json"
SETTINGS = ".agents/asterbraid/settings.json"
AGY_DIR = ".asterbraid-tmp/_agy"
ACK_FILE = AGY_DIR + "/ack.json"
ACCOUNT_STOP = AGY_DIR + "/account-stop.json"
TMP_LINE = ".asterbraid-tmp/"
SCHED = ".claude/hooks/sched.py"

# Installed files whose hashes must match manifest.json (N-DESIGN §5.2.3, OWNED minus the manifest).
INSTALLED_FILES = tuple(".agents/agents/{}.md".format(r) for r in AGENT_ROLES) + (
    ".agents/rules/asterbraid.md",
    ".agents/hooks.json",
    ".agents/asterbraid/hook.py",
    ".agents/asterbraid/agy_rules.py",
    ".agents/asterbraid/ab.py",
    ".agents/asterbraid/settings.json",
    ".agents/asterbraid/session.py",
    ".agents/asterbraid/worktree.py",
    ".agents/asterbraid/capabilities.py",
    ".agents/asterbraid/capabilities.json",
    ".agents/asterbraid/ab-agy.cmd",
    ".agents/asterbraid/ab-agy",
)
# Originals the overlay was built from (manifest "sources").
SOURCE_FILES = tuple(".claude/agents/{}.md".format(r) for r in AGENT_ROLES) + (".claude/asterbraid.md",)

# Secrets and owner variables never inherited by agy (compared case-insensitively: Windows env names).
STRIP_ENV = ("ASTERBRAID_USER_SESSION", "ASTERBRAID_VERIFIER_TOKEN", "ASTERBRAID_MANAGER_TOKEN",
             "ASTERBRAID_OWNER", "ASTERBRAID_AGY_ROOT")
GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX")
# A root path with these characters could be re-parsed by cmd.exe or a shell when agy is a script shim.
UNSAFE_ROOT_CHARS = ('"', "%", "$", "`", "\n", "\r", "!", "^", "&", "|", "<", ">")
FENCE_RE = re.compile(r"^native-agy:[1-9][0-9]{0,17}$")
CONVERSATION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")

NOTICE = "\n".join([
    "[ab-agy] 처음 실행 전 확인",
    "- native-agy는 실험적 기능이다. Antigravity에서 계정 정지 사례가 있었고 원인은 공개되지 않았다.",
    "- 비중요 계정으로, 소량만, 사용자가 자리에 있을 때만 쓴다. 헤드리스·무인 반복 실행은 하지 않는다.",
    "- 신뢰 근거는 Core 게이트(검증 증거·통합·소유권 펜스·high HOLD)이고, agy 훅과 --settings deny는 조기 차단 보조다.",
    "- 할 수 없는 것은 integrations/agy/README.md의 표를 본다. 한 저장소에 ab-agy 세션은 하나만 띄운다.",
    "동의하면 yes를 입력한다: ",
])
NO_TABLE_LABEL = "미지원(표를 읽지 못함)"


class Refused(Exception):
    pass


# ---------- small helpers ----------

def _norm(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _sha256_file(path: Path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _clean(text, limit=120) -> str:
    """Printable, short form of a value read from a file (never secrets: only marker fields)."""
    text = str(text)
    return "".join(c if c.isprintable() else " " for c in text)[:limit]


def _out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def _err(text) -> None:
    print(text, file=sys.stderr)


def _git_env(environ) -> dict:
    env = dict(environ)
    for key in list(env):
        if key.upper() in GIT_LOCATION_VARS:
            del env[key]
    return env


def _git(cwd: Path, environ, *args) -> str:
    try:
        proc = subprocess.run(["git", "-C", str(cwd)] + list(args), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_git_env(environ), timeout=30)
    except (OSError, subprocess.SubprocessError):
        raise Refused("git을 실행하지 못했다")
    if proc.returncode != 0:
        first = (proc.stderr.decode("utf-8", "replace").strip().splitlines() or [""])[0]
        raise Refused("git 실패: {}".format(_clean(first, 200)))
    return proc.stdout.decode("utf-8", "replace").strip()


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("{}.{}.tmp".format(path.name, os.getpid()))
    try:
        with open(str(tmp), "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


# ---------- root and install checks ----------

def find_root(environ) -> Path:
    override = environ.get("ASTERBRAID_AGY_ROOT")
    if override:
        return Path(override).resolve()
    return Path(__file__).resolve().parents[2]


def check_main_checkout(root: Path, environ) -> Path:
    """Step 1: root is the main checkout of a git repository and has the AsterBraid Core.
    Returns the git common dir (= root/.git)."""
    bad = [c for c in UNSAFE_ROOT_CHARS if c in str(root)]
    if bad:
        raise Refused("설치 경로에 쓸 수 없는 문자가 있다: {}".format(repr(bad[0])))
    if not root.is_dir():
        raise Refused("프로젝트 폴더가 없다: {}".format(root))
    lines = _git(root, environ, "rev-parse", "--show-toplevel", "--path-format=absolute",
                 "--git-common-dir").splitlines()
    if len(lines) != 2 or _norm(lines[0]) != _norm(root) or _norm(lines[1]) != _norm(root / ".git"):
        raise Refused("메인 체크아웃이 아니다(작업 worktree·하위 폴더에서는 시작하지 않는다): {}".format(root))
    if not (root / SCHED).is_file():
        raise Refused("AsterBraid Core가 없다: {}".format(SCHED))
    return Path(lines[1])


def install_problems(root: Path) -> list:
    """Problems with the installed overlay, [] when manifest, files and sources all match."""
    path = root / MANIFEST
    if not path.is_file():
        return [{"kind": "not-installed", "path": MANIFEST}]
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        data = None
    if not (isinstance(data, dict) and isinstance(data.get("root"), str) and isinstance(data.get("files"), dict)
            and isinstance(data.get("sources"), dict)):
        return [{"kind": "manifest", "path": MANIFEST}]
    problems = []
    if _norm(data["root"]) != _norm(root):
        problems.append({"kind": "root-moved", "path": MANIFEST})
    for rel in INSTALLED_FILES:
        target = root / rel
        if not target.is_file():
            problems.append({"kind": "missing", "path": rel})
        elif data["files"].get(rel) != _sha256_file(target):
            problems.append({"kind": "modified", "path": rel})
    for rel in SOURCE_FILES:
        if data["sources"].get(rel) != _sha256_file(root / rel):
            problems.append({"kind": "stale", "path": rel})
    return problems


def check_install(root: Path) -> None:
    problems = install_problems(root)
    if problems:
        kinds = sorted({p["kind"] for p in problems})
        raise Refused("설치가 맞지 않다({}): install.py install --target {}를 다시 실행한다".format(
            ", ".join(kinds), root))


def read_account_stop(root: Path):
    path = root / ACCOUNT_STOP
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return {"pattern": "?", "at": "?", "termination_reason": None}
    if not isinstance(data, dict):
        return {"pattern": "?", "at": "?", "termination_reason": None}
    return {"at": _clean(data.get("at", "?"), 40), "pattern": _clean(data.get("pattern", "?"), 40),
            "termination_reason": (None if data.get("termination_reason") is None
                                   else _clean(data.get("termination_reason"), 40))}


def ensure_exclude(common: Path) -> None:
    """Step 9: the same `.asterbraid-tmp/` line Core's notes-dir adds to <common>/info/exclude."""
    exclude = common / "info" / "exclude"
    try:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        data = exclude.read_bytes() if exclude.exists() else b""
        if TMP_LINE not in data.decode("utf-8", "replace").splitlines():
            sep = b"" if not data or data.endswith(b"\n") else b"\n"
            with open(str(exclude), "ab") as fh:
                fh.write(sep + TMP_LINE.encode("utf-8") + b"\n")
    except OSError as e:
        raise Refused("git exclude 파일을 쓰지 못했다({})".format(type(e).__name__))


# ---------- capability table (display only) ----------

def load_capabilities():
    """(module, rows) from capabilities.py next to this file, or (None, None) if unreadable."""
    path = Path(__file__).resolve().with_name("capabilities.py")
    try:
        spec = importlib.util.spec_from_file_location("asterbraid_agy_capabilities", str(path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        rows = mod.load(path.with_name("capabilities.json"))
        mod.lookup(rows, "native-agy", "agy", "*", "session-effort")
        return mod, rows
    except Exception:  # noqa: BLE001  the table is display only; anything wrong -> shown as unsupported
        return None, None


def capability_label(mod, rows, capability: str) -> str:
    if mod is None:
        return NO_TABLE_LABEL
    try:
        return mod.label(mod.lookup(rows, "native-agy", "agy", "*", capability)["value"])
    except Exception:  # noqa: BLE001
        return NO_TABLE_LABEL


# ---------- Core ----------

def run_core(root: Path, args: list, environ, interactive: bool):
    """Run Core sched.py with the launcher's own environment. Returns (exit code, parsed JSON or None).

    interactive=True (S commands): stdin and stderr are inherited so the user types the confirmation
    code; only stdout is captured. Read commands get stdin=DEVNULL."""
    cmd = [sys.executable, str(root / ".claude" / "hooks" / "sched.py")] + list(args)
    kwargs = {"cwd": str(root), "env": dict(environ), "stdout": subprocess.PIPE}
    if not interactive:
        kwargs["stdin"] = subprocess.DEVNULL
        kwargs["timeout"] = 120
    try:
        proc = subprocess.run(cmd, **kwargs)
    except (OSError, subprocess.SubprocessError):
        return None, None
    try:
        data = json.loads(proc.stdout.decode("utf-8"))
    except ValueError:
        data = None
    return proc.returncode, data


def owner_status(root: Path, environ) -> dict:
    rc, data = run_core(root, ["owner", "status"], environ, interactive=False)
    if rc != 0 or not isinstance(data, dict) or not isinstance(data.get("kind"), str):
        raise Refused("Core가 owner 명령을 모른다(M1 이전). asterbraid.py update로 Core를 먼저 올린다")
    return data


def plan_for(status: dict) -> str:
    kind = status["kind"]
    if kind == "paseo":
        raise Refused("Paseo가 소유자다. 사용자가 먼저 Paseo 쪽에서 release한다")
    if kind == "legacy-claude":
        return "acquire"
    if kind == "native-agy":
        return "token"
    raise Refused("모르는 소유자 종류다: {}".format(_clean(kind, 40)))


def take_ownership(root: Path, environ, status: dict, would: str, confirm_stopped: bool):
    """(fence, manager token) via Core S commands. The user answers Core's confirmation prompt."""
    if would == "acquire":
        args = ["owner", "acquire", "native-agy", "--id", "agy", "--reason", "ab-agy start"]
        if confirm_stopped:
            args.append("--confirm-stopped")
    else:
        args = ["owner", "token"]
    rc, data = run_core(root, args, environ, interactive=True)
    if rc != 0:
        raise Refused("소유권 처리가 거부됐다(사유는 위 Core 출력)")
    if not isinstance(data, dict):
        raise Refused("소유권 처리 결과를 읽지 못했다")
    token = data.get("manager_token")
    fence = data.get("fence") if would == "acquire" else status.get("fence")
    if not isinstance(token, str) or not token:
        raise Refused("Core 출력에 manager 토큰이 없다")
    if not isinstance(fence, str) or not FENCE_RE.match(fence):
        raise Refused("Core 출력에 native-agy 펜스가 없다")
    if would == "acquire":
        for key, what in (("running", "실행 중으로 기록된 작업"), ("holds_opened", "새로 열린 사용자 확인(HOLD)")):
            if data.get(key):
                _err("[ab-agy] {}: {}".format(what, ", ".join(_clean(x, 70) for x in data[key])))
    return fence, token


# ---------- agy ----------

def _env_get(environ, name, default=None):
    """Environment lookup by name, case-insensitive (Windows variable names)."""
    if name in environ:
        return environ[name]
    for key, value in environ.items():
        if key.upper() == name.upper():
            return value
    return default


def resolve_executable(name: str, environ):
    """Find `name` on PATH without ever looking in the current folder (unlike shutil.which on Windows).

    Only absolute PATH entries are searched, in order, with PATHEXT on Windows. An empty or relative
    entry ('.', '', 'bin') is not searched; if it would supply `name` (resolved against the cwd, as a
    shell would) the lookup is refused instead of silently skipping it."""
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


def _strip_win_prefix(text: str) -> str:
    if text.startswith("\\\\?\\UNC\\") or text.startswith("\\\\?\\unc\\"):
        return "\\\\" + text[8:]
    if text.startswith("\\\\?\\") or text.startswith("\\\\.\\"):
        return text[4:]
    return text


def _path_forms(path) -> set:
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


def _inside(path_forms: set, base_forms: set) -> bool:
    for p in path_forms:
        for b in base_forms:
            try:
                if os.path.commonpath([p, b]) == b:
                    return True
            except ValueError:  # different drives
                continue
    return False


def check_agy_location(agy, root: Path, label: str = "agy") -> str:
    """Fail closed when the resolved binary could be a file the repository (or the cwd) put there."""
    agy = str(agy)
    if not os.path.isabs(_strip_win_prefix(agy)):
        raise Refused("{} 실행 파일 경로가 상대 경로다(상대 PATH 항목): {}".format(label, agy))
    forms = _path_forms(agy)
    if _inside(forms, _path_forms(root)):
        raise Refused("{} 실행 파일이 프로젝트 루트 안에 있다: {}".format(label, agy))
    if _inside(forms, _path_forms(os.getcwd())):
        raise Refused("{} 실행 파일이 현재 폴더(cwd) 안에 있다: {}".format(label, agy))
    return agy


CMD_META_CHARS = frozenset('%!^&|<>()\r\n"')


def check_cmd_args(binary: str, args) -> None:
    """Reject cmd.exe metacharacters when invoking Windows `.cmd`/`.bat` shims (H-1)."""
    if os.name != "nt" or os.path.splitext(str(binary))[1].lower() not in (".cmd", ".bat"):
        return
    for arg in args:
        s = str(arg)
        for ch in s:
            if ch in CMD_META_CHARS:
                raise Refused("Windows .cmd/.bat 실행 파일 인수에 허용되지 않는 문자가 있다: {!r}".format(ch))


def agy_env(environ, fence: str, token=None) -> dict:
    """agy's environment: secrets and old owner variables removed, then the fence (and manager token)."""
    env = dict(environ)
    for key in list(env):
        if key.upper() in STRIP_ENV:
            del env[key]
    env["ASTERBRAID_OWNER"] = fence
    if token is not None:
        env["ASTERBRAID_MANAGER_TOKEN"] = token
    return env


def build_argv(agy_path: str, root: Path, agent: str, effort=None, conversation=None) -> list:
    """The only agy argument list (N-DESIGN §5.7.4). Nothing else is ever added."""
    argv = [agy_path, "--agent", agent, "--settings", str(root / ".agents" / "asterbraid" / "settings.json")]
    if effort:
        argv += ["--effort", effort]
    if conversation:
        argv += ["--conversation", conversation]
    return argv


def spawn_agy(runner, argv: list, root: Path, env: dict) -> int:
    """The single place agy is started."""
    check_cmd_args(argv[0], argv[1:])
    return runner(argv, cwd=str(root), env=env)


# ---------- commands ----------

def preflight(a, root: Path, environ, isatty, which):
    """Steps 1-9 shared by start and role. Returns (agy path, capabilities module, rows)."""
    common = check_main_checkout(root, environ)
    if not (isatty(sys.stdin) and isatty(sys.stdout)):
        raise Refused("대화형 터미널에서 실행한다")
    if "ASTERBRAID_OWNER" in environ:
        raise Refused("이미 AsterBraid agy 세션 안이다(중첩 실행 금지)")
    check_install(root)
    agy = which("agy")
    if not agy:
        raise Refused("agy를 PATH에서 찾지 못했다(Antigravity CLI 설치 확인)")
    agy = check_agy_location(agy, root)
    uv = which("uv")
    if not uv:
        raise Refused("uv를 PATH에서 찾지 못했다(훅 실행에 필요)")
    check_agy_location(uv, root, label="uv")
    stop = read_account_stop(root)
    if stop is not None:
        if not getattr(a, "ack_account_error", False):
            raise Refused("계정 오류가 기록됐다({}, {}). 계정이 정상인지 사용자가 확인한 뒤 --ack-account-error로 "
                          "시작한다".format(stop["pattern"], stop["at"]))
        try:
            (root / ACCOUNT_STOP).unlink()
        except OSError as e:
            raise Refused("계정 오류 표식을 지우지 못했다({})".format(type(e).__name__))
    ack = root / ACK_FILE
    if not ack.is_file():
        _err(NOTICE)
        sys.stderr.flush()
        line = sys.stdin.readline()
        if line.strip() != "yes":
            raise Refused("위험 고지에 동의하지 않았다")
        try:
            _atomic_write(ack, (json.dumps({"at": _now(), "notice": 1}) + "\n").encode("utf-8"))
        except OSError as e:
            raise Refused("동의 기록을 쓰지 못했다({})".format(type(e).__name__))
    mod, rows = load_capabilities()
    if mod is None:
        _err("[ab-agy] 경고: capability 표를 읽지 못해 모든 기능을 미지원으로 표시한다")
    ensure_exclude(common)
    return agy, mod, rows


WEB_LINE = "[ab-agy] 웹 관제: 프로젝트 폴더에서 ab-web (브라우저, 127.0.0.1)"
WEB_INSTALL_LINE = ("[ab-agy] 웹 관제: ab-web이 없다. 설치: uv run --no-project python "
                    "<AsterBraid 폴더>\\integrations\\web\\launcher.py install --target \"{}\"")


def web_line(root: Path) -> str:
    """One start-banner line: how to open the web dashboard, or how to install ab-web."""
    launcher = root / ("ab-web.cmd" if os.name == "nt" else "ab-web")
    return WEB_LINE if launcher.is_file() else WEB_INSTALL_LINE.format(root)


def effort_line(effort, label: str) -> str:
    return "[ab-agy] 세션 effort: {} — capability session-effort: {}".format(effort or "agy 기본", label)


def cmd_start(a, root, environ, runner, isatty, which) -> int:
    agy, mod, rows = preflight(a, root, environ, isatty, which)
    label = capability_label(mod, rows, "session-effort")
    argv = build_argv(agy, root, "manager", a.effort, a.conversation)
    status = owner_status(root, environ)
    would = plan_for(status)
    if a.dry_run:
        _out({"owner": status, "would": would, "argv": argv, "effort_label": label})
        return 0
    fence, token = take_ownership(root, environ, status, would, a.confirm_stopped)
    env = agy_env(environ, fence, token)
    _err("[ab-agy] 실행: {}".format(" ".join(argv)))
    _err(effort_line(a.effort, label))
    _err(web_line(root))
    rc = spawn_agy(runner, argv, root, env)
    _err("[ab-agy] 소유권은 native-agy로 남아 있다. Claude로 돌아가려면 진행 중 작업의 인계 노트를 남긴 뒤 ab-agy release")
    return rc


def cmd_role(a, root, environ, runner, isatty, which) -> int:
    if a.role in MANAGER_ROLES:
        raise Refused("역할별 세션은 manager가 아닌 역할만({})".format(", ".join(ROLE_CHOICES)))
    if a.role not in ROLE_CHOICES:
        raise Refused("모르는 역할이다: {}".format(_clean(a.role, 40)))
    agy, mod, rows = preflight(a, root, environ, isatty, which)
    label = capability_label(mod, rows, "session-effort")
    rc, data = run_core(root, ["status", "--json"], environ, interactive=False)
    if rc != 0 or not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise Refused("Core 상태를 읽지 못했다")
    task = next((t for t in data["tasks"] if isinstance(t, dict) and t.get("id") == a.task), None)
    if task is None:
        raise Refused("작업이 없다: {}".format(a.task))
    if task.get("risk") == "high":
        raise Refused("high 위험 작업은 역할별 세션을 쓰지 않는다. 단일 세션에서 진행하고 통합은 사용자 확인(HOLD)을 받는다")
    status = owner_status(root, environ)
    fence = status.get("fence")
    if status.get("kind") != "native-agy" or not isinstance(fence, str) or not FENCE_RE.match(fence):
        raise Refused("먼저 ab-agy로 소유권을 가져온다(지금 소유자: {})".format(_clean(status.get("kind"), 40)))
    argv = build_argv(agy, root, a.role, a.effort)
    if a.dry_run:
        _out({"owner": status, "would": "role", "argv": argv, "effort_label": label})
        return 0
    env = agy_env(environ, fence)
    _err("[ab-agy] 실행: {}".format(" ".join(argv)))
    _err(effort_line(a.effort, label))
    _err("[ab-agy] manager가 준 지시문(첫 줄 marker)을 이 세션에 붙여 넣는다. 이 세션에는 manager 토큰이 없다")
    return spawn_agy(runner, argv, root, env)


def cmd_release(a, root, environ, runner, isatty, which) -> int:
    check_main_checkout(root, environ)
    if not (isatty(sys.stdin) and isatty(sys.stdout)):
        raise Refused("대화형 터미널에서 실행한다")
    if not which("uv"):
        raise Refused("uv를 PATH에서 찾지 못했다")
    status = owner_status(root, environ)
    kind = status["kind"]
    if kind == "legacy-claude":
        _out({"kind": "legacy-claude", "released": None})
        return 0
    if kind != "native-agy":
        raise Refused("소유자가 native-agy가 아니다({}). 그쪽에서 release한다".format(_clean(kind, 40)))
    _err("[ab-agy] 진행 중 작업의 인계 노트를 남겼는지 확인한다")
    args = ["owner", "release", "--reason", "ab-agy release"]
    if a.confirm_stopped:
        args.append("--confirm-stopped")
    rc, data = run_core(root, args, environ, interactive=True)
    if rc is None:
        raise Refused("Core를 실행하지 못했다")
    if data is not None:
        _out(data)
    return rc


def cmd_status(a, root, environ, runner, isatty, which) -> int:
    check_main_checkout(root, environ)
    try:
        owner = owner_status(root, environ)
    except Refused as e:
        owner = {"error": str(e)}
    problems = install_problems(root)
    mod, rows = load_capabilities()
    if mod is None:
        caps = [{"capability": "*", "role": "*", "label": NO_TABLE_LABEL, "note": "capability 표를 읽지 못했다"}]
    else:
        caps = [{"capability": r["capability"], "role": r["role"], "label": mod.label(r["value"]), "note": r["note"]}
                for r in rows if r["mode"] == "native-agy"]
    _out({"owner": owner, "install": {"ok": not problems, "problems": problems}, "capabilities": caps,
          "account_stop": read_account_stop(root)})
    return 0


def _conversation(text):
    if not CONVERSATION_RE.match(text):
        raise argparse.ArgumentTypeError("대화 ID는 영문·숫자로 시작하는 영문·숫자·._:- 128자 이하다")
    return text


def _task_id(text):
    if not SAFE_ID.match(text):
        raise argparse.ArgumentTypeError("작업 ID 형식이 아니다")
    return text


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog=TOOL, allow_abbrev=False,
                                 description="AsterBraid launcher for Antigravity (native-agy, experimental)")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    st = sub.add_parser("start", allow_abbrev=False, help="manager 단일 세션 시작(기본)")
    st.add_argument("--effort", choices=EFFORTS)
    st.add_argument("--conversation", type=_conversation)
    st.add_argument("--confirm-stopped", action="store_true")
    st.add_argument("--ack-account-error", action="store_true")
    st.add_argument("--dry-run", action="store_true")
    ro = sub.add_parser("role", allow_abbrev=False, help="역할별 세션(선택, high 위험 작업 거부)")
    ro.add_argument("role")
    ro.add_argument("--task", required=True, type=_task_id)
    ro.add_argument("--effort", choices=EFFORTS)
    ro.add_argument("--dry-run", action="store_true")
    rel = sub.add_parser("release", allow_abbrev=False, help="소유권을 legacy-claude로 돌려준다")
    rel.add_argument("--confirm-stopped", action="store_true")
    sub.add_parser("status", allow_abbrev=False, help="소유권·설치·capability 상태(읽기 전용)")
    return ap


COMMANDS = {"start": cmd_start, "role": cmd_role, "release": cmd_release, "status": cmd_status}


def _default_isatty(stream) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError, OSError):
        return False


def main(argv, *, runner=subprocess.call, isatty=None, environ=None, which=None) -> int:
    argv = list(argv)
    if not argv or argv[0].startswith("-"):
        argv = ["start"] + argv
    try:
        a = build_parser().parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    environ = dict(os.environ if environ is None else environ)
    isatty = isatty or _default_isatty
    if which is None:
        def which(name):
            return resolve_executable(name, environ)
    try:
        root = find_root(environ)
        return COMMANDS[a.cmd](a, root, environ, runner, isatty, which)
    except Refused as e:
        _err("[{}] 거부: {}".format(TOOL, e))
        return 2


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main(sys.argv[1:]))
