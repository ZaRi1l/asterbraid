#!/usr/bin/env python3
"""AsterBraid agy 실험판 Core 호출 래퍼 (N-DESIGN §5.3).

    ab.py [--cwd DIR] {sched|integrate|verify|worktree} [ARGS...]

- 맨 앞의 `--cwd DIR`(또는 `--cwd=DIR`)만 ab.py 옵션이고, 다음 토큰이 명령, 나머지는 해석·변형 없이 넘긴다.
- 메인 체크아웃의 Core(`.claude/hooks/sched.py`·`integrate.py`·`verify.py`) 또는 같은 폴더의 `worktree.py`를
  `[sys.executable, 스크립트, *ARGS]`(cwd=DIR)로 실행하고 그 종료 코드를 돌려준다. `finalize`는 노출하지 않는다.
- 거부(Core를 부르지 않고 exit 2, stderr 한 줄 `[ab] 거부: …`):
  AB-S 사용자 확인이 필요한 명령(owner acquire/release/token, caller-check, user-session open, HOLD- 결정)
  AB-O ab-agy 세션(ASTERBRAID_OWNER=native-agy:…) 밖에서 상태를 바꾸는 sched 명령과 integrate
- 구현 해석(보고함): AB-S의 HOLD- 판정은 셋째 토큰뿐 아니라 decide 뒤의 모든 인자(`--id=HOLD-…`,
  옵션 뒤에 온 위치 인자, argparse 약어 `--repl HOLD-…`)를 본다. owner·user-session도 뒤 인자 어디에 동작이
  있어도 거부한다. 계약보다 더 막는 쪽으로만 다르다(Core가 사용자 증명으로 다시 막는다).

표준 라이브러리만, Python 3.8 호환. 다른 AsterBraid 모듈을 import하지 않는다.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

COMMANDS = ("sched", "integrate", "verify", "worktree")
READ_ONLY = frozenset({"status", "next", "metrics", "snapshot", "dashboard", "notes-dir", "sync", "-h", "--help"})
READ_ONLY_PAIRS = frozenset({("owner", "status"), ("handoff", "show"), ("user-session", "list")})
OWNER_PREFIX = "native-agy:"
USER_SCHED = "uv run --no-project --offline python .claude/hooks/sched.py"
GIT_TIMEOUT = 30
_HOLD_ARG = re.compile(r"""^(--?[A-Za-z][A-Za-z0-9-]*=)?["']?HOLD-\S*$""")


class Refused(Exception):
    pass


def parse_argv(argv: list):
    """→ (cwd 또는 None, 명령 또는 None, 넘길 인수)."""
    argv = list(argv)
    cwd = None
    if argv and argv[0] == "--cwd":
        if len(argv) < 2:
            raise Refused("--cwd 값이 없다")
        cwd, argv = argv[1], argv[2:]
    elif argv and argv[0].startswith("--cwd="):
        cwd, argv = argv[0][len("--cwd="):], argv[1:]
    if not argv:
        return cwd, None, []
    return cwd, argv[0], argv[1:]


def needs_user_proof(args: list) -> bool:
    """AB-S: sched ARGS가 사용자 확인(TTY·세션 증명)이 필요한 명령인가."""
    sub = args[0] if args else None
    rest = list(args[1:])
    act = rest[0] if rest else None
    tgt = rest[1] if len(rest) > 1 else ""
    if sub == "owner" and ({"acquire", "release", "token"} & set(rest)):
        return True
    if sub == "caller-check":
        return True
    if sub == "user-session" and "open" in rest:
        return True
    if sub == "decide":
        if act in ("answer", "comment", "cancel") and tgt.startswith("HOLD-"):
            return True
        if act == "add" and any(a.startswith("--replaces=HOLD-")
                                or (a == "--replaces" and i + 1 < len(rest) and rest[i + 1].startswith("HOLD-"))
                                for i, a in enumerate(rest)):
            return True
        if any(_HOLD_ARG.match(a) for a in rest[1:]):
            return True
    return False


def is_read_only(args: list) -> bool:
    sub = args[0] if args else None
    act = args[1] if len(args) > 1 else None
    return sub in READ_ONLY or (sub, act) in READ_ONLY_PAIRS


def refusal(command: str, args: list, environ) -> str:
    """거부 사유(없으면 빈 문자열)."""
    if command == "sched" and needs_user_proof(args):
        return ("사용자 확인이 필요한 명령은 에이전트가 실행하지 않는다. 사용자에게 별도 터미널에서 실행하도록 안내한다: "
                f"{USER_SCHED} {' '.join(args)}")
    owner_ok = str(environ.get("ASTERBRAID_OWNER", "")).startswith(OWNER_PREFIX)
    if not owner_ok and ((command == "sched" and not is_read_only(args)) or command == "integrate"):
        return ("ab-agy로 시작한 세션이 아니다(ASTERBRAID_OWNER 없음). "
                "상태를 바꾸는 명령은 ab-agy 세션에서만 한다")
    return ""


def find_main(cwd: Path) -> Path:
    try:
        proc = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=GIT_TIMEOUT)
        common = Path(proc.stdout.decode("utf-8").strip()) if proc.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        common = None
    if common is None or not str(common) or common.name != ".git":
        raise Refused("AsterBraid 저장소(메인 .git)를 찾지 못했다")
    return common.parent


def script_for(command: str, main: Path) -> Path:
    if command == "worktree":
        return Path(__file__).with_name("worktree.py")
    return main / ".claude" / "hooks" / f"{command}.py"


def run(argv: list, environ=None) -> int:
    environ = os.environ if environ is None else environ
    cwd_arg, command, args = parse_argv(argv)
    if command not in COMMANDS:
        raise Refused("명령은 sched|integrate|verify|worktree다")
    cwd = Path(cwd_arg) if cwd_arg is not None else Path(os.getcwd())
    if cwd_arg == "" or not cwd.is_dir():
        raise Refused(f"폴더가 없다: {cwd_arg if cwd_arg is not None else cwd}")
    main = find_main(cwd)
    script = script_for(command, main)
    if not script.is_file():
        raise Refused(f"스크립트가 없다: {command}")
    why = refusal(command, args, environ)
    if why:
        raise Refused(why)
    return subprocess.call([sys.executable, str(script), *args], cwd=str(cwd))


def main(argv=None) -> int:
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except Refused as e:
        sys.stderr.write(f"[ab] 거부: {e}\n")
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"[ab] 거부: 내부 오류({type(e).__name__})\n")
    sys.stderr.flush()
    return 2


if __name__ == "__main__":
    sys.exit(main())
