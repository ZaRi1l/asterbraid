"""AsterBraid web dashboard: Core calls and server-side state (W-DESIGN §5.5, §5.7~§5.10).

Everything that runs a process or reads a file lives here: argv for every action, input checks and snapshot
prechecks (Mod ``schedArgs`` wording), the child environment, output normalization, snapshot loading, owner
status, model/effort adapters and the design-document reader. The web never writes Core state itself; every
change is one ``sched.py``/``model_config.py`` call with a fixed ``--by`` and a sha taken from the snapshot.

Standard library only, Python 3.8+.
"""

from __future__ import annotations

import collections
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

sys.dont_write_bytecode = True


def _sibling(name: str):
    """Load a sibling module under a unique name (W-11: never ``import view``)."""
    full = "asterbraid_web_" + name
    mod = sys.modules.get(full)
    if mod is None:
        spec = importlib.util.spec_from_file_location(full, str(Path(__file__).resolve().with_name(name + ".py")))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
    return mod


V = _sibling("view")

# ---------------------------------------------------------------- constants

BY_WRITE = "web"
BY_TEST = "web-test"
FORBIDDEN_BY = frozenset(("user", "tui", "cli", "away", "manager"))
if {BY_WRITE, BY_TEST} & FORBIDDEN_BY:  # checked at import, also under python -O
    raise AssertionError("web record names must not be a forbidden --by value")

REASON_PAUSE = "웹에서 일시 중지"
REASON_UNBLOCK = "웹에서 보류 해제"
SESSION_LOST_MARK = "사용자 세션"
SESSION_LOST_REASON = "사용자 세션이 닫혔거나 만료됐다. 서버를 다시 띄운다"
CORE_MISSING = "sched.py를 프로젝트 안(.claude/hooks/)에서 찾지 못했다"
MODEL_MISSING = "model_config.py를 프로젝트 안(.claude/hooks/)에서 찾지 못했다"
CORE_TIMEOUT = 60
OWNER_TIMEOUT = 10
TEXT_MAX = 8000
SNAPSHOT_MAX_AGE = 10.0
DOC_LINES = 60
DROP_ENV = ("ASTERBRAID_OWNER", "ASTERBRAID_MANAGER_TOKEN", "ASTERBRAID_USER_SESSION", "ASTERBRAID_VERIFIER_TOKEN")

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

ROLES = ("implementer", "verifier", "architect", "researcher", "designer", "Explore")
MODELS = ("haiku", "sonnet", "opus", "fable")
PRESETS = {
    "default": dict(zip(ROLES, ("opus", "sonnet", "fable", "sonnet", "sonnet", "haiku"))),
    "economy": dict(zip(ROLES, ("haiku", "sonnet", "fable", "haiku", "haiku", "haiku"))),
    "balanced": dict(zip(ROLES, ("sonnet", "opus", "fable", "sonnet", "sonnet", "haiku"))),
    "performance": dict(zip(ROLES, ("opus", "fable", "fable", "opus", "opus", "sonnet"))),
}
PRESET_LABELS = {"default": "기존 기본값 복원", "economy": "절약", "balanced": "균형", "performance": "고성능"}
RUNTIME_NOTE = "실행 모델(Claude Code 보고)은 Claude 런타임 값이라 웹 관제에서 보이지 않는다(미지원)."
SUPPORTS = ("supported", "partial", "unsupported", "unverified")

STEPS = {"approve": 1, "revise": 2, "decide-answer": 1, "decide-comment": 2, "away-review": 1, "away-review-all": 1,
         "unblock": 1, "pause": 1, "resume": 1, "decision-policy": 2, "review-mode": 1, "limit": 1, "priority": 1,
         "model-apply": 2, "effort-apply": 2}
KINDS = tuple(STEPS)
NEEDS_SNAPSHOT = frozenset(("approve", "revise", "decide-answer", "decide-comment", "away-review", "away-review-all",
                            "unblock", "limit", "priority"))


class ActionError(Exception):
    """An HTTP-level failure: status, code and a Korean message (W-DESIGN §5.2 table)."""

    def __init__(self, status: int, code: str, message: str, data=None):
        super().__init__(message)
        self.status, self.code, self.message, self.data = status, code, message, data


# ---------------------------------------------------------------- paths and environment

def _inside(child: str, parent: str) -> bool:
    c, p = os.path.normcase(child), os.path.normcase(parent)
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:  # different drives
        return False


def _checked_script(root: Path, name: str, missing: str) -> Path:
    p = Path(root) / ".claude" / "hooks" / name
    try:
        real = p.resolve(strict=True)
        base = Path(root).resolve(strict=True)
    except (OSError, RuntimeError):
        raise ActionError(500, "failed", missing)
    if not _inside(str(real), str(base)) or not real.is_file():
        raise ActionError(500, "failed", missing)
    return real


def core_script(root: Path) -> Path:
    """``<main root>/.claude/hooks/sched.py`` resolved inside the root (C9)."""
    return _checked_script(root, "sched.py", CORE_MISSING)


def model_script(root: Path) -> Path:
    return _checked_script(root, "model_config.py", MODEL_MISSING)


def base_env() -> dict:
    """Child environment without owner/manager/verifier/session values, forced to UTF-8 (§5.7)."""
    env = dict(os.environ)
    for k in DROP_ENV:
        env.pop(k, None)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    return env


# ---------------------------------------------------------------- normalization (§5.8)

def normalize_message(raw, secrets=(), limit=600) -> str:
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else ("" if raw is None else str(raw))
    stripped = text.lstrip()
    if stripped.startswith("[sched] 거부: "):
        text = stripped[len("[sched] 거부: "):]
    text = ANSI_RE.sub("", text)
    text = CONTROL_RE.sub("", text)
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    text = V.redact(text).strip()
    return text[:limit] + "…" if len(text) > limit else text


def parse_snapshot(data: bytes):
    """Mod ``parseSnapshot``: (snapshot, None) or (None, error text)."""
    try:
        obj = json.loads(data.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as e:
        return None, f"스냅샷 JSON이 손상됐다: {e}"
    if not isinstance(obj, dict) or obj.get("schema") != "autonomous-dashboard":
        return None, "스냅샷 형식이 아니다"
    if obj.get("schema_version") != V.SCHEMA_VERSION or isinstance(obj.get("schema_version"), bool):
        return None, (f"스냅샷 스키마 v{obj.get('schema_version')}를 이 화면(v{V.SCHEMA_VERSION})이 모른다. "
                      "sched.py와 웹 관제를 같은 버전으로 맞춘다")
    if not isinstance(obj.get("tasks"), list) or not obj.get("project") or not obj.get("slots"):
        return None, "스냅샷 필수 필드가 없다"
    for k in ("decisions", "notes", "backlog", "events", "integration_log", "anomalies", "away_log"):
        if not isinstance(obj.get(k), list):
            obj[k] = []
    return obj, None


# ---------------------------------------------------------------- process calls

class CoreResult:
    def __init__(self, code: int, stdout: str, stderr: str):
        self.code, self.stdout, self.stderr = code, stdout, stderr

    def json(self):
        try:
            return json.loads(self.stdout)
        except ValueError:
            return None


def run_child(argv, root: Path, env: dict, timeout: float) -> CoreResult:
    """One synchronous child: no shell, stdin closed, output captured. Timeout → 504 (the child is killed)."""
    try:
        p = subprocess.run(argv, cwd=str(root), env=env, shell=False, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ActionError(504, "timeout", f"sched가 {timeout:g}초 안에 끝나지 않았다. 상태를 새로 읽어 결과를 확인한다")
    except OSError as e:
        raise ActionError(500, "failed", f"실행하지 못했다: {type(e).__name__}")
    return CoreResult(p.returncode, p.stdout.decode("utf-8", errors="replace"), p.stderr.decode("utf-8", errors="replace"))


# ---------------------------------------------------------------- body checks

def _bad(message):
    return ActionError(400, "invalid", message)


def check_id(value):
    if not isinstance(value, str) or not ID_RE.match(value):
        raise _bad(f"식별자 형식이 아니다: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}")
    return value


def check_int(value, lo, hi, name):
    if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
        raise _bad(f"{name}는 {lo}~{hi} 정수다")
    return value


def check_text(value):
    """Free text: string, NUL-free, ≤8000 chars after trimming. Empty is the precheck's job."""
    if not isinstance(value, str):
        raise _bad("글은 문자열로 보낸다")
    if "\x00" in value:
        raise _bad("NUL 문자는 보낼 수 없다")
    value = value.strip()
    if len(value) > TEXT_MAX:
        raise _bad(f"{TEXT_MAX}자 이하의 글만 보낸다")
    return value


def check_choice(value, allowed, name):
    if value not in allowed:
        raise _bad(f"{name}는 {'|'.join(str(a) for a in allowed)} 중 하나다")
    return value


def check_delta(value):
    if value not in (-1, 1) or isinstance(value, bool):
        raise _bad("delta는 -1 또는 1이다")
    return value


def check_models(value, name):
    if not isinstance(value, dict) or set(value) != set(ROLES) or any(value[r] not in MODELS for r in ROLES):
        raise _bad(f"{name}는 6개 역할({', '.join(ROLES)})의 모델({', '.join(MODELS)})이다")
    return {r: value[r] for r in ROLES}


def check_efforts(value, name):
    if (not isinstance(value, dict) or set(value) != set(ROLES)
            or any(not (value[r] is None or (isinstance(value[r], str) and 0 < len(value[r]) <= 32)) for r in ROLES)):
        raise _bad(f"{name}는 6개 역할({', '.join(ROLES)})의 effort(문자열 또는 null)다")
    return {r: value[r] for r in ROLES}


SCHEMAS = {
    "approve": ("task", "version"), "revise": ("task", "version", "feedback"),
    "decide-answer": ("decision", "choice"), "decide-comment": ("decision", "note"),
    "away-review": ("key", "mode"), "away-review-all": ("keys",), "unblock": ("task",), "pause": (), "resume": (),
    "decision-policy": ("policy",), "review-mode": ("mode",), "limit": ("pool", "delta"), "priority": ("task", "delta"),
    "model-apply": ("draft", "expected"), "effort-apply": ("draft", "expected"),
}


def validate_body(kind: str, body) -> dict:
    """Schema check (400). Every key is required, unknown keys and by/sha/reason are refused."""
    if not isinstance(body, dict):
        raise _bad("본문은 JSON 객체다")
    for k in ("by", "sha", "reason"):
        if k in body:
            raise _bad(f"'{k}'는 서버가 정한다. 보내지 않는다")
    want = SCHEMAS[kind]
    extra = sorted(set(body) - set(want))
    if extra:
        raise _bad(f"모르는 키: {', '.join(extra)}")
    missing = [k for k in want if k not in body]
    if missing:
        raise _bad(f"빠진 키: {', '.join(missing)}")
    b = dict(body)
    if "task" in b:
        check_id(b["task"])
    if "decision" in b:
        check_id(b["decision"])
    if kind == "away-review":
        check_id(b["key"])
        check_choice(b["mode"], ("keep", "redo"), "mode")
    if "version" in b:
        check_int(b["version"], 1, 1000000, "version")
    if "feedback" in b:
        b["feedback"] = check_text(b["feedback"])
    if "note" in b:
        b["note"] = check_text(b["note"])
    if kind == "decide-answer":
        c = b["choice"]
        if not isinstance(c, str) or not 1 <= len(c) <= 64 or "\x00" in c:
            raise _bad("choice는 1~64자 문자열이다")
    if kind == "away-review-all":
        keys = b["keys"]
        if not isinstance(keys, list) or not 1 <= len(keys) <= 30:
            raise _bad("keys는 1~30개 목록이다")
        for k in keys:
            check_id(k)
        if len(set(keys)) != len(keys):
            raise _bad("keys에 중복이 있다")
    if kind == "decision-policy":
        check_choice(b["policy"], V.DECISION_MODES, "policy")
    if kind == "review-mode":
        check_choice(b["mode"], V.REVIEW_MODES, "mode")
    if kind == "limit":
        check_choice(b["pool"], V.LIMIT_POOLS, "pool")
    if "delta" in b:
        check_delta(b["delta"])
    if kind == "model-apply":
        b["draft"] = check_models(b["draft"], "draft")
        b["expected"] = check_models(b["expected"], "expected")
    if kind == "effort-apply":
        b["draft"] = check_efforts(b["draft"], "draft")
        b["expected"] = check_efforts(b["expected"], "expected")
    return b


# ---------------------------------------------------------------- prechecks → Core args (Mod schedArgs)

def _precheck(message):
    return ActionError(409, "precheck", message)


def preview_args(kind, b, snap, by):
    t = V.task_by_id(snap, b["task"])
    if not t:
        raise _precheck(f"스냅샷에 작업이 없다: {b['task']}")
    n = b["version"]
    auto = (kind == "revise" and V.can_revise_auto_preview(t, n) and any(
        isinstance(x, dict) and x.get("kind") == "preview" and x.get("key") == t.get("id") and x.get("version") == n
        for x in V.listof(snap.get("away_log"))))
    if t.get("state") != "AWAITING_APPROVAL" and not auto:
        raise _precheck(f"{b['task']}는 승인 대기가 아니다({t.get('state')})")
    versions = V.versions_of(t)
    v = next((x for x in versions if x.get("n") == n), None)
    if not v:
        raise _precheck(f"{b['task']} v{n}이 없다. 있는 버전: {', '.join('v' + str(x.get('n')) for x in versions)}")
    latest = versions[-1]
    if v.get("n") != latest.get("n"):
        raise _precheck(f"v{n}이 아니라 v{latest.get('n')}이 최신이다. v{latest.get('n')}을 보고 다시 판단한다")
    if kind == "approve":
        sha = v.get("sha256")
        if not isinstance(sha, str) or len(sha) < 16:
            raise _precheck(f"{b['task']} v{n}의 해시가 스냅샷에 없다")
        return ["approve", b["task"], "--version", str(n), "--sha", sha[:16], "--by", by]
    if not b["feedback"]:
        raise _precheck("수정할 내용을 쓴다")
    return ["revise", b["task"], "--version", str(n), f"--feedback={b['feedback']}", "--by", by]


def open_decision(snap, did):
    d = V.decision_by_id(snap, did)
    if not d:
        raise _precheck(f"스냅샷에 결정이 없다: {did}")
    if d.get("state") != "OPEN":
        raise _precheck(f"{did}는 이미 {d.get('state')}다")
    return d


def away_args(snap, key, mode):
    e = next((x for x in V.pending_away(snap) if x.get("key") == key), None)
    if not e:
        raise _precheck(f"확인할 자동 결정이 없다: {key}")
    if mode == "redo" and e.get("kind") != "decision":
        raise _precheck("미리보기는 다시 정하기를 지원하지 않는다. manager에게 수정을 요청한다")
    return ["away-review", key, "--redo" if mode == "redo" else "--keep"]


def sched_args(kind: str, b: dict, snap, by: str) -> list:
    """Core args for one sched action after the snapshot precheck (409 precheck on failure)."""
    if kind in ("approve", "revise"):
        return preview_args(kind, b, snap, by)
    if kind == "decide-answer":
        d = open_decision(snap, b["decision"])
        keys = [V.text_of(o.get("key")) for o in V.options_of(d)]
        if b["choice"] not in keys:
            raise _precheck(f"선택지가 아니다: {b['choice']} ({', '.join(keys)})")
        return ["decide", "answer", b["decision"], f"--choice={b['choice']}", "--by", by]
    if kind == "decide-comment":
        open_decision(snap, b["decision"])
        if not b["note"]:
            raise _precheck("의견을 쓴다")
        return ["decide", "comment", b["decision"], f"--note={b['note']}", f"--by={by}"]
    if kind == "away-review":
        return away_args(snap, b["key"], b["mode"])
    if kind == "unblock":
        t = V.task_by_id(snap, b["task"])
        if not t:
            raise _precheck(f"스냅샷에 작업이 없다: {b['task']}")
        if t.get("state") != "BLOCKED":
            raise _precheck(f"{b['task']}는 보류 상태가 아니다({t.get('state')})")
        return ["unblock", b["task"], f"--reason={REASON_UNBLOCK}"]
    if kind == "pause":
        return ["pause", f"--reason={REASON_PAUSE}"]
    if kind == "resume":
        return ["resume"]
    if kind == "decision-policy":
        return ["decision-policy", b["policy"]]
    if kind == "review-mode":
        return ["review-mode", b["mode"]]
    if kind == "limit":
        sl = V.slots(snap).get(b["pool"])
        lim = sl.get("limit") if isinstance(sl, dict) else None
        if not isinstance(lim, int) or isinstance(lim, bool):
            raise _precheck(f"스냅샷에 풀 한도가 없다: {b['pool']}")
        n = min(16, max(1, lim + b["delta"]))
        if n == lim:
            raise _precheck("한도는 1~16이다")
        return ["limit", b["pool"], str(n)]
    if kind == "priority":
        t = V.task_by_id(snap, b["task"])
        if not t:
            raise _precheck(f"스냅샷에 작업이 없다: {b['task']}")
        if t.get("state") not in V.PRIORITY_STATES:
            raise _precheck(f"우선순위는 대기 중인 작업만 바꾼다({t.get('state')})")
        n = V._priority(t) + b["delta"]
        if abs(n) > 1000:
            raise _precheck("우선순위는 -1000~1000이다")
        return ["priority", b["task"], str(n)]
    raise ActionError(404, "not_found", f"모르는 행동이다: {kind}")


def action_target(kind, b):
    for k in ("task", "decision", "key", "pool", "policy", "mode"):
        if k in b and isinstance(b[k], str):
            return b[k]
    if kind == "away-review-all":
        return f"{len(b.get('keys', []))}건"
    return None


# ---------------------------------------------------------------- owner / models / effort readers

def owner_view(result: CoreResult | None, error: str | None = None) -> dict:
    unknown = {"known": False, "kind": None, "label": "확인 못 함", "epoch": None, "id": None, "acquired_at": None,
               "last_write_at": None, "enforced": None, "caller_check": None, "error": error}
    if result is None:
        return unknown
    data = result.json() if result.code == 0 else None
    if not isinstance(data, dict) or not isinstance(data.get("kind"), str):
        if result.code != 0:
            unknown["error"] = normalize_message(result.stderr or result.stdout) or f"exit {result.code}"
        else:
            unknown["error"] = "owner status 출력이 JSON 객체가 아니다"
        return unknown
    return {"known": True, "kind": data["kind"], "label": V.owner_label(data["kind"]), "epoch": data.get("epoch"),
            "id": data.get("id"), "acquired_at": data.get("acquired_at"), "last_write_at": data.get("last_write_at"),
            "enforced": bool(data.get("enforced")), "caller_check": data.get("caller_check"), "error": None}


def effort_unavailable(reason: str) -> dict:
    return {"available": False, "reason": reason, "provider": None, "support": None, "support_label": None,
            "editable": False, "levels": None, "roles": [], "expected": None}


def effort_from_result(result: CoreResult) -> dict:
    if result.code != 0:
        return effort_unavailable("effort 설정을 읽을 수 없다: " + (normalize_message(result.stderr or result.stdout)
                                                                   or f"exit {result.code}"))
    data = result.json()
    ok = (isinstance(data, dict) and isinstance(data.get("provider"), str) and data.get("support") in SUPPORTS
          and isinstance(data.get("editable"), bool) and isinstance(data.get("levels"), list)
          and all(isinstance(x, str) for x in data["levels"]) and isinstance(data.get("effort"), dict)
          and set(data["effort"]) == set(ROLES)
          and all(v is None or (isinstance(v, str) and v in data["levels"]) for v in data["effort"].values()))
    if not ok:
        return effort_unavailable("effort 설정 출력 형식이 다르다")
    effort = data["effort"]
    return {"available": True, "reason": None, "provider": data["provider"], "support": data["support"],
            "support_label": V.SUPPORT_LABELS[data["support"]], "editable": data["editable"],
            "levels": list(data["levels"]),
            "roles": [{"role": r, "value": effort[r], "label": effort[r] if effort[r] is not None else "미설정"} for r in ROLES],
            "expected": {r: effort[r] for r in ROLES}}


def valid_models(value) -> bool:
    return isinstance(value, dict) and set(value) == set(ROLES) and all(value[r] in MODELS for r in ROLES)


# ---------------------------------------------------------------- controller

def utc_now_iso() -> str:
    return V.iso_utc(time.time() * 1000)


class Controller:
    """Server-side state (§5.10) and every Core call. Thread-safe; one change at a time (W-9)."""

    def __init__(self, root, common, mode, read_only_reason=None, session=None, timeout=CORE_TIMEOUT, secrets=None):
        self.root = Path(root)
        self.common = Path(common)
        self.state_dir = self.common / "claude-auto"
        self.previews_dir = self.state_dir / "previews"
        self.mode = mode
        self.read_only_reason = read_only_reason
        self.session = session  # {"id", "secret", "expires"} in write mode only
        self.timeout = timeout
        self.secrets = secrets if secrets is not None else []  # shared list: server adds its own secrets
        if session and session.get("secret"):
            self.secrets.append(session["secret"])
        self.preview_key = None  # set by the server
        self.snap = None
        self.snap_sig = None
        self.snap_hash = None
        self.snap_read_at = 0.0
        self.snap_error = None
        self.snap_checked = None
        self.snapshot_tried = False
        self.owner = owner_view(None, "아직 읽지 않았다")
        self.owner_stale = True
        self.action_log = collections.deque(maxlen=100)
        self.action_lock = threading.Lock()
        self.state_lock = threading.Lock()

    # ------------------------------------------------ mode

    @property
    def by(self):
        return {"write": BY_WRITE, "test": BY_TEST}.get(self.mode)

    def server_info(self) -> dict:
        self.check_session_expiry()
        with self.state_lock:
            return {"mode": self.mode, "read_only_reason": self.read_only_reason, "by": self.by,
                    "session_id": self.session["id"] if self.session and self.mode == "write" else None}

    def to_read_only(self, reason):
        with self.state_lock:
            if self.mode == "write":
                self.mode = "read-only"
                self.read_only_reason = reason

    def check_session_expiry(self):
        if self.mode != "write" or not self.session:
            return
        expires = V.ms(self.session.get("expires"))
        if expires is not None and time.time() * 1000 >= expires:
            self.to_read_only(SESSION_LOST_REASON)

    def child_env(self, change: bool) -> dict:
        env = base_env()
        if change and self.mode == "write" and self.session:
            env["ASTERBRAID_USER_SESSION"] = self.session["secret"]
        return env

    def norm(self, raw, limit=600) -> str:
        return normalize_message(raw, self.secrets, limit)

    # ------------------------------------------------ raw calls

    def sched(self, args, change=False, timeout=None) -> CoreResult:
        argv = [sys.executable, str(core_script(self.root)), *args]
        return run_child(argv, self.root, self.child_env(change), self.timeout if timeout is None else timeout)

    def model_config(self, args, change=False) -> CoreResult:
        argv = [sys.executable, str(model_script(self.root)), *args]
        return run_child(argv, self.root, self.child_env(change), self.timeout)

    # ------------------------------------------------ snapshot (§5.10)

    def _sig(self, path: Path):
        try:
            st = path.stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def load_snapshot(self, force=False) -> bool:
        """Re-read dashboard.json when it changed, when forced or after 10 s. True when this call read it fine."""
        path = self.state_dir / "dashboard.json"
        sig = self._sig(path)
        if sig is None and not self.snapshot_tried:
            self.snapshot_tried = True
            try:
                self.sched(["snapshot"])
            except ActionError:
                pass
            sig = self._sig(path)
        now = time.monotonic()
        fresh = False
        with self.state_lock:
            self.snap_checked = utc_now_iso()
            need = force or sig != self.snap_sig or now - self.snap_read_at >= SNAPSHOT_MAX_AGE
        if sig is None:
            with self.state_lock:
                self.snap_sig = None
                if self.snap is not None:
                    self.snap_error = "스냅샷 파일이 없다"
            return False
        if need:
            try:
                data = path.read_bytes()
            except OSError as e:
                snap, err, data = None, f"스냅샷을 읽지 못했다: {type(e).__name__}", b""
            else:
                snap, err = parse_snapshot(data)
            digest = hashlib.sha256(data).hexdigest()
            with self.state_lock:
                self.snap_sig = sig
                self.snap_read_at = now
                if snap is not None:
                    self.snap = snap
                    self.snap_error = None
                    if digest != self.snap_hash:
                        self.owner_stale = True
                    self.snap_hash = digest
                    fresh = True
                else:
                    self.snap_error = err
        err_path = self.state_dir / "dashboard.error.json"
        err_sig = self._sig(err_path)
        if err_sig is not None and err_sig[0] > sig[0]:
            try:
                content = err_path.read_bytes()
            except OSError:
                content = b""
            with self.state_lock:
                self.snap_error = "스냅샷 생성 실패: " + self.norm(content, limit=300)
        return fresh

    def snapshot_meta(self) -> dict:
        with self.state_lock:
            state = "missing" if self.snap is None else "stale" if self.snap_error else "ok"
            return {"state": state, "generated_at": (self.snap or {}).get("generated_at"),
                    "checked_at": self.snap_checked or utc_now_iso(), "error": self.snap_error}

    # ------------------------------------------------ owner

    def refresh_owner(self):
        try:
            r = self.sched(["owner", "status"], timeout=OWNER_TIMEOUT)
        except ActionError as e:
            view = owner_view(None, self.norm(e.message))
        else:
            view = owner_view(r)
            if view["error"]:
                view["error"] = self.norm(view["error"])
        with self.state_lock:
            self.owner = view
            self.owner_stale = False

    def owner_now(self) -> dict:
        if self.owner_stale:
            self.refresh_owner()
        with self.state_lock:
            return dict(self.owner)

    # ------------------------------------------------ previews

    def preview_link(self, file_str: str) -> dict:
        """{"href"} for a managed preview file, or {"error"} with the Mod R-3 wording."""
        if not re.search(r"\.html?$", file_str, re.I):
            return {"error": f".html/.htm 미리보기만 연다(OS 기본 프로그램으로 다른 형식을 실행하지 않는다): {file_str}"}
        outside = {"error": f"등록된 미리보기 폴더 밖의 파일이라 열지 않는다: {file_str}"}
        try:
            base = self.previews_dir.resolve(strict=True)
            real = Path(file_str).resolve(strict=True)
            if not _inside(str(real), str(base)):
                return outside
            parts = os.path.relpath(str(real), str(base)).replace("\\", "/").split("/")
        except (OSError, ValueError, RuntimeError):
            return outside
        if self.resolve_preview(parts) is None:
            return outside
        return {"href": f"/previews/{self.preview_key}/" + "/".join(quote(p, safe="") for p in parts)}

    def resolve_preview(self, parts):
        """§5.4.1: the file under previews/ only when resolve() lands exactly there (no links/junctions)."""
        if not parts or any(p in ("", ".", "..") or "\\" in p or ":" in p or "\x00" in p or "/" in p for p in parts):
            return None
        if not parts[-1].lower().endswith((".html", ".htm")):
            return None
        try:
            base = self.previews_dir.resolve(strict=True)
            p = self.previews_dir.joinpath(*parts)
            real = p.resolve(strict=True)
        except (OSError, RuntimeError):
            return None
        expected = os.path.normcase(str(base.joinpath(*parts)))
        if os.path.normcase(str(real)) != expected or not _inside(str(real), str(base)) or not real.is_file():
            return None
        return real

    # ------------------------------------------------ view

    def view(self, opts, now_ms=None) -> dict:
        self.load_snapshot()
        owner = self.owner_now()
        with self.state_lock:
            snap = self.snap
            log = list(self.action_log)
        links = {}
        if snap is not None:
            for f in V.preview_files_needed(snap):
                links[f] = self.preview_link(f)
        return V.build_view(snap, self.snapshot_meta(), owner, self.server_info(), opts,
                            int(time.time() * 1000) if now_ms is None else now_ms, log, links)

    # ------------------------------------------------ activity log

    def log(self, kind, target, ok, message):
        with self.state_lock:
            self.action_log.append({"at": utc_now_iso(), "kind": kind, "target": target, "ok": bool(ok),
                                    "message": self.norm(message, limit=300)})

    # ------------------------------------------------ change actions (§5.5)

    def do_action(self, kind, body, respond=None):
        """Run one change action. Returns (status, envelope) and, when ``respond`` is given, calls it with the
        same values while the change lock is still held (so a stopping server waits for the reply)."""
        if kind not in STEPS:
            result = (404, envelope_error("not_found", f"모르는 행동이다: {kind}"))
            return _reply(respond, result)
        try:
            b = validate_body(kind, body)
        except ActionError as e:
            return _reply(respond, (e.status, envelope_error(e.code, e.message, e.data)))
        self.check_session_expiry()
        if self.mode not in ("write", "test"):
            return _reply(respond, (403, envelope_error("read_only", f"읽기 전용이다: {self.read_only_reason or '-'}")))
        if not self.action_lock.acquire(blocking=False):
            return _reply(respond, (409, envelope_error("busy", "다른 요청을 처리하는 중이다. 끝난 뒤 다시 누른다")))
        try:
            target = action_target(kind, b)
            try:
                data = self._run_action(kind, b)
                result = (200, {"ok": True, "data": data})
                self.log(kind, target, True, data.get("message", ""))
            except ActionError as e:
                result = (e.status, envelope_error(e.code, e.message, e.data))
                self.log(kind, target, False, e.message)
            except Exception as e:  # noqa: BLE001 - never leak a stack trace
                msg = self.norm(f"내부 오류: {type(e).__name__}: {e}")
                result = (500, envelope_error("failed", msg))
                self.log(kind, target, False, msg)
            with self.state_lock:
                self.owner_stale = True
            return _reply(respond, result)
        finally:
            self.action_lock.release()

    def _fresh_snapshot(self):
        ok = self.load_snapshot(force=True)
        with self.state_lock:
            snap = self.snap
        if not ok or snap is None:
            raise ActionError(503, "no_snapshot", "스케줄러 스냅샷이 없다")
        return snap

    def _core_change(self, args) -> dict:
        r = self.sched(args, change=True)
        if r.code == 0:
            return {"message": f"sched {' '.join(args[0:3])} 완료", "result": r.json()}
        msg = self.norm(r.stderr or r.stdout)
        if r.code == 2:
            if SESSION_LOST_MARK in msg:
                self.to_read_only(SESSION_LOST_REASON)
            raise ActionError(409, "refused", f"거부: {msg}")
        raise ActionError(500, "failed", f"실패(exit {r.code}): {msg}")

    def _run_action(self, kind, b) -> dict:
        if kind == "model-apply":
            return self._model_apply(b)
        if kind == "effort-apply":
            return self._effort_apply(b)
        snap = self._fresh_snapshot() if kind in NEEDS_SNAPSHOT else None
        if kind == "away-review-all":
            return self._keep_all(b, snap)
        return self._core_change(sched_args(kind, b, snap, self.by))

    def _keep_all(self, b, snap) -> dict:
        done = []
        for key in b["keys"]:
            try:
                args = away_args(snap, key, "keep")
                self._core_change(args)
            except ActionError as e:
                raise ActionError(e.status, e.code, e.message, {"done": done, "failed": key})
            done.append(key)
        return {"message": f"자동 결정 {len(done)}건을 이대로 두었다", "done": done}

    def _model_apply(self, b) -> dict:
        draft, expected = b["draft"], b["expected"]
        if draft["implementer"] == draft["verifier"]:
            raise _precheck("Implementer와 Verifier는 서로 다른 모델이어야 한다")
        r = self.model_config(["apply", _json(draft), "--expected", _json(expected)], change=True)
        if r.code == 2:
            raise ActionError(409, "refused", f"적용 실패: {self.norm(r.stderr or r.stdout)}")
        if r.code != 0:
            raise ActionError(500, "failed", f"실패(exit {r.code}): {self.norm(r.stderr or r.stdout)}")
        reported = r.json()
        again = self.model_config(["status"])
        current = again.json() if again.code == 0 else None
        if not (valid_models(reported) and reported == draft and valid_models(current) and current == draft):
            raise ActionError(500, "failed", "적용 실패: MD 파일 재확인 결과가 선택과 다르다")
        return {"message": "적용 완료 · MD 파일 재확인 성공", "result": reported}

    def _effort_apply(self, b) -> dict:
        draft, expected = b["draft"], b["expected"]
        view = self.effort_view()
        if not view["available"]:
            raise _precheck(f"effort 설정을 바꿀 수 없다: {view['reason']}")
        if not view["editable"]:
            raise _precheck(f"effort 편집: {view['support_label']}. 바꿀 수 없다")
        for value in draft.values():
            if value is not None and value not in view["levels"]:
                raise _precheck(f"지원하지 않는 effort다: {value}")
        r = self.model_config(["effort-apply", _json(draft), "--expected", _json(expected)], change=True)
        if r.code == 2:
            raise ActionError(409, "refused", f"거부: {self.norm(r.stderr or r.stdout)}")
        if r.code != 0:
            raise ActionError(500, "failed", f"실패(exit {r.code}): {self.norm(r.stderr or r.stdout)}")
        reported = r.json()
        again = self.effort_view()
        if not (isinstance(reported, dict) and reported.get("effort") == draft and again["available"]
                and again["expected"] == draft):
            raise ActionError(500, "failed", "적용 실패: 다시 읽은 effort가 선택과 다르다")
        return {"message": "effort 적용 완료 · 다시 읽기 성공", "result": reported}

    # ------------------------------------------------ read actions (R-1, R-2, R-4, R-5)

    def _read_call(self, args, fail_prefix):
        try:
            r = self.sched(args)
        except ActionError as e:
            raise ActionError(e.status, e.code, f"{fail_prefix}{e.message}")
        if r.code == 0:
            return r
        msg = self.norm(r.stderr or r.stdout)
        raise ActionError(409 if r.code == 2 else 500, "refused" if r.code == 2 else "failed", f"{fail_prefix}{msg}")

    def read_action(self, name, body) -> tuple:
        """POST /api/refresh, /api/dashboard, /api/comparison. Returns (status, envelope)."""
        target = None
        try:
            if not isinstance(body, dict):
                raise _bad("본문은 JSON 객체다")
            want = ("decision",) if name == "comparison" else ()
            extra = sorted(set(body) - set(want))
            if extra:
                raise _bad(f"모르는 키: {', '.join(extra)}")
            if name == "refresh":
                self._read_call(["snapshot"], "스냅샷을 만들지 못했다: ")
                self.load_snapshot(force=True)
                with self.state_lock:
                    self.owner_stale = True
                data = {"message": "스냅샷을 다시 만들고 읽었다"}
            elif name == "dashboard":
                self._read_call(["dashboard"], "대시보드를 만들지 못했다: ")
                data = {"message": "미리보기 대시보드를 만들었다", "href": f"/previews/{self.preview_key}/index.html"}
            elif name == "comparison":
                if "decision" not in body:
                    raise _bad("빠진 키: decision")
                did = target = check_id(body["decision"])
                self.load_snapshot()
                with self.state_lock:
                    snap = self.snap
                d = V.decision_by_id(snap, did) if snap else None
                if not d or d.get("state") != "OPEN" or not V.comparison_href(d):
                    raise ActionError(404, "not_found", "등록된 비교 화면이 없다")
                self._read_call(["dashboard", "--comparison", did], "비교 화면을 열지 못했다: ")
                data = {"message": "비교 화면을 만들었다", "href": f"/previews/{self.preview_key}/comparison-view-{did}.html"}
            else:
                raise ActionError(404, "not_found", "모르는 경로다")
        except ActionError as e:
            self.log(name, target, False, e.message)
            return e.status, envelope_error(e.code, e.message, e.data)
        self.log(name, target, True, data["message"])
        return 200, {"ok": True, "data": data}

    def read_doc(self, task) -> dict:
        """R-5: the task's last note under docs/asterbraid, first 60 lines."""
        check_id(task)
        self.load_snapshot()
        with self.state_lock:
            snap = self.snap
        t = V.task_by_id(snap, task) if snap else None
        if not t:
            raise ActionError(404, "not_found", f"스냅샷에 작업이 없다: {task}")
        notes = V.listof(t.get("notes"))
        if not notes or not isinstance(notes[-1], str) or not notes[-1]:
            raise ActionError(404, "not_found", "문서를 찾지 못했다")
        rel = notes[-1]
        shown = rel.replace("\\", "/")
        outside = ActionError(404, "not_found", f"docs/asterbraid 밖이거나 .md가 아니라 열지 않는다: {shown}")
        docs = os.path.abspath(str(self.root / "docs" / "asterbraid"))
        full = Path(os.path.abspath(str(self.root / rel)))
        if "\x00" in rel or not rel.lower().endswith(".md") or not _inside(str(full), docs) or full.is_symlink():
            raise outside
        try:
            real = full.resolve(strict=True)
            docs_real = Path(docs).resolve(strict=True)
        except (OSError, RuntimeError):
            raise ActionError(404, "not_found", "문서를 찾지 못했다")
        # A link or junction anywhere on the way would make the resolved path differ from the lexical one.
        if os.path.normcase(str(real)) != os.path.normcase(str(docs_real / os.path.relpath(str(full), docs))):
            raise outside
        if not real.is_file():
            raise ActionError(404, "not_found", "문서를 찾지 못했다")
        try:
            text = real.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            raise ActionError(500, "failed", "읽지 못했다")
        lines = text.split("\n")
        if text.endswith("\n"):
            lines.pop()
        lines = [CONTROL_RE.sub("", ln) for ln in lines]  # keeps \t; \r and other controls go
        try:
            path = os.path.relpath(str(full), os.path.abspath(str(self.root))).replace("\\", "/")
        except ValueError:
            path = shown
        return {"task": task, "path": path, "lines": lines[:DOC_LINES], "more": max(0, len(lines) - DOC_LINES)}

    # ------------------------------------------------ models (§5.9)

    def effort_view(self) -> dict:
        try:
            return effort_from_result(self.model_config(["effort-status"]))
        except ActionError as e:
            return effort_unavailable("effort 설정을 읽을 수 없다: " + self.norm(e.message))

    def models(self) -> dict:
        current, error = None, None
        try:
            r = self.model_config(["status"])
        except ActionError as e:
            error = "모델 설정을 읽을 수 없다. " + self.norm(e.message)
        else:
            data = r.json() if r.code == 0 else None
            if r.code == 0 and valid_models(data):
                current = {k: data[k] for k in ROLES}
            else:
                error = "모델 설정을 읽을 수 없다. " + (self.norm(r.stderr or r.stdout) or f"exit {r.code}")
        owner = self.owner_now()
        note = None
        if owner.get("known") and owner.get("kind") != "legacy-claude":
            note = (f"현재 실행 소유자는 {owner.get('label')}이다. 이 모델 설정은 Claude Code 에이전트 파일(.claude/agents)에만 "
                    "적용된다")
        return {"roles": list(ROLES), "models": list(MODELS), "presets": {k: dict(v) for k, v in PRESETS.items()},
                "preset_labels": dict(PRESET_LABELS), "current": current, "error": error, "owner_note": note,
                "runtime_note": RUNTIME_NOTE, "can_apply": self.server_info()["mode"] in ("write", "test"),
                "effort": self.effort_view()}


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True)


def envelope_error(code, message, data=None) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}, "data": data}


def _reply(respond, result):
    if respond is not None:
        respond(*result)
    return result
