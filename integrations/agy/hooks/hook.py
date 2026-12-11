#!/usr/bin/env python3
"""AsterBraid agy 실험판 훅 (N-DESIGN §5.4·§5.5).

    hook.py pretool|stop        (stdin: agy 훅 입력 JSON, stdout: JSON 객체 하나)

- 항상 exit 0이고 stdout에 ASCII JSON 객체 정확히 하나를 쓴다. stderr에는 쓰지 않는다.
- PreToolUse: 규칙에 맞으면 deny 또는 ask, 맞지 않으면 명시 허용 ALLOW(agy 1.5.29 live: `{}`는 사유 없는 거부로 처리됐다).
  출력 decision은 deny·ask 둘뿐이고 권한을 넓히는 값은 어떤 경로로도 내지 않는다. 내부 오류는 deny.
- Stop: 제출됐는데(VERIFYING) 그 커밋의 전체 테스트 보고서가 없는 작업이 있으면 대화별 상한(3) 안에서
  continue. 계정 오류·사용자 중단·오류 종료에서는 계속시키지 않는다.
- 명령 문자열·오류 본문·비밀을 파일에 쓰지 않는다. 카운터·표식에는 규칙 이름과 숫자만 쓴다.

표준 라이브러리만, Python 3.8 호환. 같은 폴더의 agy_rules만 import한다.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    import agy_rules
    _RULES_ERROR = None
except BaseException as _exc:  # noqa: BLE001  import 실패도 내부 오류(deny)로 처리한다
    agy_rules = None
    _RULES_ERROR = _exc

EVENTS = ("pretool", "stop")
MAX_INPUT = 1 << 20
STOP_CONTINUE_LIMIT = 3
CORE_TIMEOUT = 8
PENDING_MAX = 5
OWNER_PREFIX = "native-agy:"
REPORT_NAME = "claude-verify-report.json"
PRETOOL_DECISIONS = ("deny", "ask")
AB = "uv run --no-project --offline python .agents/asterbraid/ab.py"

ACCOUNT_PATTERNS = (
    ("http-403", r"\b403\b"),
    ("service-disabled", r"service[ _-]?disabled"),
    ("terms-of-service", r"terms of service"),
    ("permission-denied", r"permission[ _-]?denied"),
    ("quota", r"quota|resource[ _-]?exhausted|\b429\b|rate[ -]?limit"),
    ("auth", r"unauthenticated|authentication required|\b401\b|invalid[ _-]?grant|login required"),
    ("suspended", r"suspend"),
)
_ACCOUNT_RES = tuple((name, re.compile(rx, re.I)) for name, rx in ACCOUNT_PATTERNS)
_REASON_TOKEN = re.compile(r"^[A-Za-z_]{1,64}$")

UNKNOWN_EVENT = {"decision": "deny", "reason": "AsterBraid(agy) 훅 설정 오류: 모르는 이벤트"}


class InputError(Exception):
    """훅 입력이 계약과 다르다."""


class CoreResponseError(Exception):
    """Core 상태 조회 실패(비0·timeout·JSON 아님·tasks 아님)."""


def find_root(environ) -> Path:
    override = environ.get("ASTERBRAID_AGY_ROOT")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2]


def parse_input(data) -> dict:
    if not isinstance(data, (bytes, bytearray)):
        raise InputError("입력 없음")
    if len(data) > MAX_INPUT:
        raise InputError("입력이 1 MiB를 넘는다")
    obj = json.loads(bytes(data).decode("utf-8-sig"))
    if not isinstance(obj, dict):
        raise InputError("최상위가 객체가 아니다")
    return obj


def _agy_dir(root: Path) -> Path:
    return root / ".asterbraid-tmp" / "_agy"


def _write_atomic(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        os.replace(str(tmp), str(path))
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


# ---------- PreToolUse ----------

def internal_pretool(exc_name: str, shape: str = "") -> dict:
    return {"decision": "deny",
            "reason": f"AsterBraid(agy) 훅 내부 오류로 막았다({exc_name}){shape}. install.py check로 설치를 확인한다"}


def _key_names(obj) -> str:
    """키 이름만(값은 절대 넣지 않는다), 정렬, 최대 20개·각 40자."""
    names = sorted(str(k)[:40] for k in obj)[:20]
    return "[" + ",".join(names) + "]"


def input_shape(event) -> str:
    """진단용: 내부 오류 사유에 붙일 입력 모양(키 이름만)."""
    try:
        if not isinstance(event, dict):
            return ""
        tool_call = event.get("toolCall")
        if not isinstance(tool_call, dict):
            return " event-keys=" + _key_names(event)
        args = tool_call.get("args")
        if not isinstance(args, dict):
            return " toolCall-keys=" + _key_names(tool_call)
        return " keys=" + _key_names(args)
    except BaseException:  # noqa: BLE001
        return ""


_COMMAND_KEYS = ("commandline", "command", "cmd")


def command_of(args: dict) -> str:
    """run_command 명령 문자열. 알려진 키(대소문자 무시)가 먼저, 없으면 문자열 인자가 정확히 하나일 때 그것."""
    lowered = {}
    for k, v in args.items():
        if isinstance(k, str):
            lowered.setdefault(k.lower(), v)
    for key in _COMMAND_KEYS:
        if key in lowered:
            cmd = lowered[key]
            if not isinstance(cmd, str):
                raise InputError("명령 문자열이 없다")
            return cmd
    strings = [v for v in args.values() if isinstance(v, str)]
    if len(strings) == 1:
        return strings[0]
    raise InputError("명령 문자열이 없다")


def _base(event: dict, root: Path) -> Path:
    base = None
    cwd = event.get("cwd")
    if isinstance(cwd, str) and cwd:
        base = cwd
    else:
        wps = event.get("workspacePaths")
        if isinstance(wps, list) and wps and isinstance(wps[0], str) and wps[0]:
            base = wps[0]
    if base is None:
        return root
    return Path(base) if os.path.isabs(base) else root / base


# agy 1.5.29 live: `decision` 없는 `{}`를 사유 없는 거부로 처리했다(문서상 decision 필수).
# 규칙에 안 걸리면 명시 allow를 낸다. auto_approve·permissionOverrides는 내지 않는다(권한을 넓히지 않음).
ALLOW = {"decision": "allow"}


def _verdict(hit) -> dict:
    if hit is None:
        return dict(ALLOW)
    decision, rule = hit
    if decision == "deny":
        return {"decision": "deny", "reason": f"AsterBraid(agy) 거부 [{rule.id}]: {rule.why} {rule.instead}".rstrip()}
    if decision == "ask":
        return {"decision": "ask", "reason": f"AsterBraid(agy) 확인 [{rule.id}]: {rule.why}"}
    raise ValueError("규칙 판정 값이 deny·ask가 아니다")


def decide_pretool(event: dict, root: Path, environ) -> dict:
    """순수 판정. 입력이 계약과 다르면 예외(호출자가 내부 오류 deny로 바꾼다)."""
    if _RULES_ERROR is not None:
        raise _RULES_ERROR
    tool_call = event.get("toolCall")
    if not isinstance(tool_call, dict):
        raise InputError("toolCall이 객체가 아니다")
    name, args = tool_call.get("name"), tool_call.get("args")
    if not isinstance(name, str) or not isinstance(args, dict):
        raise InputError("toolCall.name·args 형식이 아니다")
    if name.lower() == "run_command":
        hit = agy_rules.match_command(command_of(args))
    else:
        hit = agy_rules.match_file(name, agy_rules.extract_paths(args, _base(event, root)), root)
    return _verdict(hit)


def _checked_pretool(out) -> dict:
    """출력 불변 조건: ALLOW(명시 허용) 또는 decision이 deny·ask인 {decision, reason}뿐이다."""
    if out == ALLOW:
        return dict(ALLOW)
    if (isinstance(out, dict) and set(out) == {"decision", "reason"} and out["decision"] in PRETOOL_DECISIONS
            and isinstance(out["reason"], str)):
        return out
    raise ValueError("PreToolUse 출력이 불변 조건을 어겼다")


# ---------- Stop ----------

def report_ok(worktree: Path, head: str, read_file=None) -> bool:
    """integrate와 같은 기준: PASS(또는 cached SKIP)이고 scope full이고 commit이 head."""
    read_file = read_file or (lambda p: Path(p).read_bytes())
    try:
        gitfile = Path(worktree) / ".git"
        if gitfile.is_file():
            first = read_file(gitfile).decode("utf-8-sig").splitlines()[0].strip()
            if not first.startswith("gitdir:"):
                return False
            gitdir = Path(first[len("gitdir:"):].strip())
            if not gitdir.is_absolute():
                gitdir = Path(worktree) / gitdir
        elif gitfile.is_dir():
            gitdir = gitfile
        else:
            return False
        rep = json.loads(read_file(gitdir / REPORT_NAME).decode("utf-8-sig"))
        if not isinstance(rep, dict):
            return False
        status = rep.get("status")
        return ((status == "PASS" or (status == "SKIP" and rep.get("cached") is True))
                and rep.get("scope") == "full" and rep.get("commit") == head)
    except Exception:  # noqa: BLE001  읽지 못하면 보고서가 없는 것으로 본다
        return False


def _owner_ok(environ) -> bool:
    return str(environ.get("ASTERBRAID_OWNER", "")).startswith(OWNER_PREFIX)


def conversation_key(event) -> str:
    conv = None
    if isinstance(event, dict):
        conv = event.get("conversationId") or event.get("conversation_id")
    if not conv:
        conv = "unknown"
    if not isinstance(conv, str):
        conv = json.dumps(conv, ensure_ascii=True, sort_keys=True)
    return hashlib.sha256(conv.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def counter_path(root: Path, key: str) -> Path:
    return _agy_dir(root) / "stop" / f"{key}.json"


def counter_allow(root: Path, key: str) -> bool:
    """상한 안이면 count+1을 쓰고, 쓰기에 성공했을 때만 True."""
    path = counter_path(root, key)
    count = 0
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
        c = data.get("count") if isinstance(data, dict) else None
        if isinstance(c, int) and not isinstance(c, bool) and c >= 0:
            count = c
    except Exception:  # noqa: BLE001  없거나 깨졌으면 0
        count = 0
    if count >= STOP_CONTINUE_LIMIT:
        return False
    try:
        _write_atomic(path, {"count": count + 1})
        return True
    except Exception:  # noqa: BLE001  상한을 셀 수 없으면 계속시키지 않는다
        return False


def counter_clear(root: Path, key: str) -> None:
    try:
        counter_path(root, key).unlink()
    except OSError:
        pass


def account_pattern(err: str):
    for name, rx in _ACCOUNT_RES:
        if rx.search(err):
            return name
    return None


def write_account_stop(root: Path, pattern: str, reason_t, now: datetime) -> None:
    reason = reason_t if isinstance(reason_t, str) and _REASON_TOKEN.match(reason_t) else None
    try:
        _write_atomic(_agy_dir(root) / "account-stop.json",
                      {"at": now.isoformat(timespec="seconds"), "pattern": pattern, "termination_reason": reason})
    except Exception:  # noqa: BLE001  쓰기 실패는 무시(정지는 어차피 허용)
        pass


def run_core_status(root: Path):
    """[sys.executable, sched.py, status, --json] → (종료 코드, stdout 바이트). timeout은 CoreResponseError."""
    try:
        proc = subprocess.run([sys.executable, str(root / ".claude" / "hooks" / "sched.py"), "status", "--json"],
                              cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=CORE_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise CoreResponseError("timeout") from None
    return proc.returncode, proc.stdout


def core_tasks(root: Path, run_core) -> list:
    try:
        rc, out = run_core(root)
        if rc != 0:
            raise CoreResponseError("exit")
        data = json.loads(out.decode("utf-8-sig"))
    except CoreResponseError:
        raise
    except Exception:  # noqa: BLE001
        raise CoreResponseError("응답") from None
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise CoreResponseError("tasks")
    return data["tasks"]


def find_pending(tasks: list, read_file=None) -> list:
    pending = []
    for t in tasks:
        if not isinstance(t, dict) or t.get("state") != "VERIFYING":
            continue
        head, wt = t.get("head"), t.get("worktree")
        if not isinstance(head, str) or not isinstance(wt, str) or not wt or not Path(wt).is_dir():
            continue
        if not report_ok(Path(wt), head, read_file):
            pending.append((str(t.get("id")), head))
    pending.sort()
    return pending[:PENDING_MAX]


def _pending_reason(pending: list) -> str:
    ids = ", ".join(f"{tid}({head[:10]})" for tid, head in pending)
    return ("AsterBraid(agy): 제출됐지만 그 커밋의 전체 테스트 보고서(PASS, scope full)가 없는 작업이 있다: "
            f"{ids}. 각 작업에 '{AB} verify --target \"<worktree>\" --force'를 실행하고, FAIL이면 고쳐 커밋한 뒤 "
            "다시 submit한다. verifier 배정과 통합은 이 보고서가 없으면 Core가 거부한다")


def stop_internal(root, environ, key: str, label: str) -> dict:
    """내부 오류 경로: launcher 세션이고 상한 안이면 continue로 확인을 재촉한다."""
    try:
        if root is None or not _owner_ok(environ):
            return {}
        if counter_allow(root, key):
            return {"decision": "continue",
                    "reason": f"AsterBraid(agy) Stop 훅이 작업 상태를 확인하지 못했다({label}). "
                              f"'{AB} sched status'로 확인하고, 제출한 작업이 있으면 verify --target을 실행한다"}
    except Exception:  # noqa: BLE001
        pass
    return {}


def _label(exc: BaseException) -> str:
    return "Core 응답 오류" if isinstance(exc, CoreResponseError) else type(exc).__name__


def decide_stop(event: dict, root: Path, environ, now: datetime, run_core=None, read_file=None) -> dict:
    """결과는 `{}`(정지 허용) 또는 {"decision": "continue", "reason": ...}뿐이다."""
    run_core = run_core or run_core_status
    key = conversation_key(None)
    try:
        if not isinstance(event, dict):
            raise InputError("최상위가 객체가 아니다")
        reason_t = event.get("terminationReason") or event.get("termination_reason")
        err = event.get("error")
        if err is None:
            err = ""
        elif not isinstance(err, str):
            err = json.dumps(err, ensure_ascii=False)
        # continuationActive·continuation_active는 판정에 쓰지 않는다(재진입 수는 자체 카운터가 센다).
        pattern = account_pattern(err)
        if pattern:
            write_account_stop(root, pattern, reason_t, now)
            return {}
        if reason_t in ("USER_CANCELED", "ERROR") or err != "":
            return {}
        if not _owner_ok(environ):
            return {}
        key = conversation_key(event)
        pending = find_pending(core_tasks(root, run_core), read_file)
        if not pending:
            counter_clear(root, key)
            return {}
        if counter_allow(root, key):
            return {"decision": "continue", "reason": _pending_reason(pending)}
        return {}
    except BaseException as exc:  # noqa: BLE001
        return stop_internal(root, environ, key, _label(exc))


# ---------- 진입점 ----------

def handle(event_name: str, data, environ, root=None, now=None, run_core=None, read_file=None) -> dict:
    if event_name == "pretool":
        event = None
        try:
            event = parse_input(data)
            return _checked_pretool(decide_pretool(event, root or find_root(environ), environ))
        except BaseException as exc:  # noqa: BLE001
            return internal_pretool(type(exc).__name__, input_shape(event))
    if event_name == "stop":
        try:
            root = root or find_root(environ)
        except BaseException:  # noqa: BLE001
            return {}
        try:
            event = parse_input(data)
        except BaseException as exc:  # noqa: BLE001
            return stop_internal(root, environ, conversation_key(None), type(exc).__name__)
        try:
            out = decide_stop(event, root, environ, now or datetime.now().astimezone(), run_core, read_file)
            if out == {} or (isinstance(out, dict) and out.get("decision") == "continue"):
                return out
        except BaseException:  # noqa: BLE001
            pass
        return {}
    return dict(UNKNOWN_EVENT)


def _emit(obj: dict) -> None:
    try:
        sys.stdout.buffer.write((json.dumps(obj, ensure_ascii=True) + "\n").encode("ascii"))
        sys.stdout.buffer.flush()
    except BaseException:  # noqa: BLE001  출력할 곳이 없으면 할 수 있는 것이 없다
        pass


def main(argv=None) -> int:
    event_name = None
    try:
        args = list(sys.argv[1:] if argv is None else argv)
        if len(args) == 1 and args[0] in EVENTS:
            event_name = args[0]
        if event_name is None:
            out = dict(UNKNOWN_EVENT)
        else:
            try:
                data = sys.stdin.buffer.read(MAX_INPUT + 1)
            except BaseException:  # noqa: BLE001  읽기 실패는 입력 오류로 판정한다
                data = None
            out = handle(event_name, data, os.environ)
    except BaseException as exc:  # noqa: BLE001
        out = {} if event_name == "stop" else internal_pretool(type(exc).__name__)
    _emit(out)
    return 0


if __name__ == "__main__":
    main()
    sys.exit(0)
