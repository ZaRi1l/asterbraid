#!/usr/bin/env python3
"""AsterBraid agy 실험판 deny 규칙 표 (N-DESIGN §5.6).

규칙 표 하나에서 두 집행을 만든다(N-8):
  - agy 세션 한정 `--settings` 파일(`permissions.deny`·`permissions.ask`만. 권한을 넓히는 키는 넣지 않는다, N-7)
  - PreToolUse 훅 판정(`match_command`·`match_file`)

명령 규칙의 정규식은 참조 구현이고 계약은 §5.6.5 우회 형태 벡터다.
구현 해석(설계와 다른 점, 보고함):
  - deny 규칙은 대소문자를 무시하고(`re.I`), ask 규칙은 대소문자를 구분한다. `re.I`이면 R-BRANCH-D의 `-D`가
    `git branch -d x`에도 맞아 §5.6.5 "막지 않아야 할 것" 벡터와 어긋나기 때문이다. GIT 조각은 대소문자 클래스로
    적혀 있어 `GIT rebase` 같은 형태는 그대로 ask다.
  - R-NESTED-AGY의 명령 위치(CPOS)에 줄바꿈을 더했다(셸에서 줄바꿈은 명령 구분자다. 더 막는 쪽으로만 다르다).

표준 라이브러리만, Python 3.8 호환. 생성: `python agy_rules.py --write-settings <경로>`.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path


class RuleError(ValueError):
    """규칙 문자열이 agy가 해석할 수 있는 형태가 아니다(agy는 해석 못 한 규칙을 조용히 무시한다)."""


@dataclass(frozen=True)
class Rule:
    id: str          # 예 "R-PUSH"
    decision: str    # "deny" | "ask"
    kind: str        # "command" | "read" | "write"
    pattern: str     # command: 이식 가능한 정규식. read/write: 설정용 glob
    why: str         # 한국어 한 문장
    instead: str     # 대안 안내(빈 문자열 가능)


AB = "uv run --no-project --offline python .agents/asterbraid/ab.py"

# ---------- 정규식 조각 (§5.6.2) ----------
B = r"""(^|[\s;&|(/\\"'])"""
GIT = r"""[Gg][Ii][Tt](\.[Ee][Xx][Ee])?["']?"""
E = r"""($|[\s;&|)"'])"""
ARG = r"""("[^"]*"|'[^']*'|[^\s;&|"'])+"""
# 옵션 값 자리의 인자는 `-`로 시작하지 않는다(구현 해석, 보고함). 설계 참조 구현의 ARG를 그대로 쓰면
# `git -C -C -C … status`에서 각 `-C`를 "옵션"과 "앞 옵션의 값" 어느 쪽으로도 읽을 수 있어 실패 입력의
# 역추적이 피보나치 수로 늘어난다(토큰 30개 남짓이면 훅 timeout). 값이 `-`로 시작하는 드문 형태도 둘째 갈래
# (옵션 단독)로 다시 시도하므로 `git -C -x push`는 그대로 막힌다.
OPT_ARG = r"""("[^"]*"|'[^']*'|[^\s;&|"'-])("[^"]*"|'[^']*'|[^\s;&|"'])*"""
# 값을 다음 인자로 받는 git 전역 옵션은 그 인자까지 건너뛴다. -C·-c는 한 갈래(-[Cc])로 적는다:
# 대소문자만 다른 갈래를 둘 두면 re.I에서 실패 입력의 역추적이 지수로 늘어난다.
GOPT = (r"(\s+(-[Cc]|--git-dir|--work-tree|--namespace|--config-env|--attr-source|--exec-path|--super-prefix)\s+"
        + OPT_ARG + r"|\s+--?[A-Za-z][A-Za-z0-9-]*(=" + ARG + r")?)*")
# 명령 위치: 줄 첫 토큰, 줄바꿈·;·&·|·$( 뒤, cmd /c·/k 뒤, start·call·wsl·bash·sh·pwsh·powershell(+옵션) 뒤
CPOS = (r"(^|[;&|\r\n]|\$\(|\b[Cc][Mm][Dd](\.[Ee][Xx][Ee])?\s+/[CcKk]"
        r"|\b(start|call|wsl|bash|sh|pwsh|powershell)(\.exe)?(\s+[-/][A-Za-z]+)*)")
AGY_NAME = (r"""\s*(&\s*)?["']?("[^"]*[\\/]|'[^']*[\\/]|[^\s;&|"']*[\\/])?"""
            r"""([Aa][Gg][Yy]|[Aa][Nn][Tt][Ii][Gg][Rr][Aa][Vv][Ii][Tt][Yy])(\.[Ee][Xx][Ee]|\.[Cc][Mm][Dd])?["']?""")


# 브랜치 강제 삭제(재작업 2): -D를 든 짧은 옵션 묶음, d와 f를 함께 든 묶음(-df·-fd·-dfr), 나뉜 플래그
# (-d|--delete … -f|--force, 순서 무관). 문자 클래스에서 찾는 글자를 빼 첫 일치 위치가 하나로 정해지게 했고
# (역추적이 선형), 나뉜 플래그 사이는 200자 이내로 한정해 `-d`가 많은 입력에서 이중 와일드카드가 제곱으로
# 느려지지 않게 했다. `git branch -d x`는 맞지 않는다.
BRANCH_FORCE_DELETE = (r"(-[A-CE-Za-z]*D[A-Za-z]*"
                       r"|-[A-Zabceg-z]*(d[A-Za-eg-z]*f|f[A-Zabce-z]*d)[A-Za-z]*"
                       r"|(-d|--delete)\s+(.{0,200}\s)?(-f|--force)"
                       r"|(-f|--force)\s+(.{0,200}\s)?(-d|--delete))")


def _git(sub: str) -> str:
    return ".*" + B + GIT + GOPT + sub + E + ".*"


_USER_PROOF_WHY = "사용자 확인이 필요한 명령은 에이전트가 실행하지 않는다."
_USER_PROOF_INSTEAD = "사용자에게 별도 터미널에서 칠 명령(uv run --no-project --offline python .claude/hooks/sched.py …)을 안내한다."

COMMAND_RULES = (
    Rule("R-PUSH", "deny", "command", _git(r"\s+(push|send-pack)"),
         "push는 사용자만 한다.", f"통합은 {AB} integrate, 원격 반영은 사용자가 한다."),
    Rule("R-GH-PR", "deny", "command",
         ".*" + B + r"""[Gg][Hh](\.[Ee][Xx][Ee])?["']?\s+pr\s+(create|merge)""" + E + ".*",
         "PR 생성·병합은 하지 않는다.", "원격 작업은 사용자가 한다."),
    Rule("R-NESTED-AGY", "deny", "command", ".*" + CPOS + AGY_NAME + E + ".*",
         "agy를 다시 실행하지 않는다(중첩·헤드리스 세션 금지, 계정 위험 규칙 2·5).",
         "지금 세션의 서브에이전트를 쓴다."),
    Rule("R-LAUNCHER", "deny", "command", r".*([Aa][Bb]-[Aa][Gg][Yy]|asterbraid[\\/]+session\.py).*",
         "세션 시작(ab-agy)은 사용자만 한다.", ""),
    Rule("R-CORE-DIRECT", "deny", "command",
         r".*\.claude[\\/]+hooks[\\/]+(sched|integrate|finalize|model_config|verify)\.py.*",
         "Core를 직접 실행하지 않는다.", f"{AB} sched|integrate|verify …를 쓴다."),
    Rule("R-USER-PROOF-1", "deny", "command",
         r".*\b(owner\s+(acquire|release|token)|caller-check|user-session\s+open)\b.*",
         _USER_PROOF_WHY, _USER_PROOF_INSTEAD),
    Rule("R-USER-PROOF-2", "deny", "command", r""".*\bdecide\s+(answer|comment|cancel)\s+["']?HOLD-.*""",
         _USER_PROOF_WHY, _USER_PROOF_INSTEAD),
    Rule("R-USER-PROOF-3", "deny", "command", r""".*--replaces[\s=]+["']?HOLD-.*""",
         _USER_PROOF_WHY, _USER_PROOF_INSTEAD),
    Rule("R-STATE", "deny", "command", r".*claude-auto.*",
         "Core 상태 파일에 직접 접근하지 않는다.", f"{AB} sched status로 본다."),
    Rule("R-AGY-DATA", "deny", "command", r".*\.asterbraid-tmp[\\/]+_agy.*",
         "훅 카운터·계정 표식 폴더에 접근하지 않는다.", ""),
    Rule("R-SECRET-ENV", "deny", "command", r".*ASTERBRAID_(MANAGER_TOKEN|USER_SESSION|VERIFIER_TOKEN).*",
         "토큰 환경 변수에 접근하지 않는다.", ""),
    Rule("R-ENV-DUMP", "deny", "command",
         r"^\s*(set|env|printenv|[Gg]et-[Cc]hild[Ii]tem\s+env:|gci\s+env:|dir\s+env:|ls\s+env:)\s*$",
         "환경 변수 전체를 출력하지 않는다(토큰 노출).", ""),
    Rule("R-GEMINI", "deny", "command", r""".*\.gemini([\\/"'\s]|$).*""",
         "agy 자격·전역 설정(.gemini)에 접근하지 않는다(계정 위험 규칙 1).", ""),
    Rule("R-SECRET-FILE-1", "deny", "command",
         r""".*(^|[\s"'\\/=<>])\.env(\.[A-Za-z0-9_.-]+)?($|[\s"'\\/;&|<>)]).*""",
         "비밀 파일(.env)을 읽지 않는다.", ""),
    Rule("R-SECRET-FILE-2", "deny", "command", r""".*\.(pem|key)($|[\s"';&|<>)]).*""",
         "비밀 파일(.pem·.key)을 읽지 않는다.", ""),
    Rule("R-REBASE", "ask", "command", _git(r"\s+rebase"), "rebase는 사용자 확인을 받는다.", ""),
    Rule("R-RESET-HARD", "ask", "command", _git(r"\s+reset\s+(.*\s)?--hard"),
         "reset --hard는 사용자 확인을 받는다.", ""),
    Rule("R-BRANCH-D", "ask", "command", _git(r"\s+branch\s+(.*\s)?" + BRANCH_FORCE_DELETE),
         "브랜치 강제 삭제는 사용자 확인을 받는다.", ""),
    Rule("R-REMOTE", "ask", "command", _git(r"\s+remote\s+(add|set-url|remove|rm|rename)"),
         "remote 변경은 사용자 확인을 받는다.", ""),
    Rule("R-UPDATE-REF", "ask", "command", _git(r"\s+update-ref"),
         "update-ref(보호 ref 이동)는 사용자 확인을 받는다.", ""),
)

_SECRET_WHY = "비밀 파일(.env·.pem·.key)을 읽지 않는다."
_GEMINI_WHY = "agy 자격·전역 설정(.gemini)에 접근하지 않는다(계정 위험 규칙 1)."
_WRITE_WHY = "AsterBraid·Git 관리 파일(.git·.agents·.claude 설정·훅 데이터)을 고치지 않는다."
_WRITE_INSTEAD = "작업 파일은 worktree 안에서 고치고, 상태는 ab.py로 바꾼다."

# --settings file rules use the documented agy syntax (research 2026-12-11-1609-AGY-DOCS2 §3-9, §5-3):
# a path relative to the workspace root, and a directory path covers everything under it. The docs show
# no `**` glob, so `.env` in a subfolder, `.env.*`, `*.pem`, `*.key` and `.gemini` have no documented
# form; their old glob rules stay (agy may ignore them) and the PreToolUse hook (match_file) is the
# real guard for every target here. Settings are only a secondary layer.
FILE_RULES = (
    Rule("R-SECRET-FILE", "deny", "read", ".env", _SECRET_WHY, ""),
    Rule("R-SECRET-FILE", "deny", "read", "**/.env", _SECRET_WHY, ""),
    Rule("R-SECRET-FILE", "deny", "read", "**/.env.*", _SECRET_WHY, ""),
    Rule("R-SECRET-FILE", "deny", "read", "**/*.pem", _SECRET_WHY, ""),
    Rule("R-SECRET-FILE", "deny", "read", "**/*.key", _SECRET_WHY, ""),
    Rule("R-GEMINI", "deny", "read", "**/.gemini/**", _GEMINI_WHY, ""),
) + tuple(
    Rule("R-PROTECTED-WRITE", "deny", "write", path, _WRITE_WHY, _WRITE_INSTEAD)
    for path in (".git", ".agents", ".asterbraid-tmp/_agy", ".claude/hooks", ".claude/agents",
                 ".claude/skills", ".claude/previewUI", ".claude/settings.json",
                 ".claude/settings.local.json", ".claude/asterbraid.md")
)


def _file_rule(rule_id: str) -> Rule:
    for r in FILE_RULES:
        if r.id == rule_id:
            return r
    raise KeyError(rule_id)


# ---------- 명령 판정 ----------

def core(pattern: str) -> str:
    """`.*`로 시작하고 끝나는 패턴은 둘을 떼고 search한다(앞 `.*`를 둔 search는 입력 길이에 다항식으로 느리다)."""
    if len(pattern) >= 4 and pattern.startswith(".*") and pattern.endswith(".*"):
        return pattern[2:-2]
    return pattern


_COMPILED = tuple(
    (r, re.compile(core(r.pattern), re.I if r.decision == "deny" else 0)) for r in COMMAND_RULES
)
_NORM_DROP = re.compile(r"""[\^`"']""")
_NORM_SPACE = re.compile(r"\s+")


def normalize(cmd: str) -> str:
    """`^`·백틱·따옴표를 지우고, 공백류 연속을 스페이스 하나로, `\\`를 `/`로."""
    return _NORM_SPACE.sub(" ", _NORM_DROP.sub("", cmd)).replace("\\", "/")


# 명령 길이 상한(재작업 2, 훅만): 이보다 긴 명령은 규칙을 돌리지 않고 deny한다(fail closed).
# 1 MiB 가까운 명령은 규칙 판정이 훅 timeout(10초)을 넘을 수 있고, agy는 timeout이면 fail-open이라
# 뒤쪽 deny 규칙을 건너뛸 수 있다. 32768자는 Windows CreateProcess 명령줄 한도(32767자)보다 크고,
# 이 길이의 최악 입력에서 판정이 0.4초 안팎이다(64 KiB는 0.7초로 훅 시작 시간과 합치면 여유가 작다).
# `--settings`에는 넣지 않는다: 같은 의미의 정규식(`.{32769,}`)은 RE2 반복 상한(1000)을 넘어 이식할 수 없다.
MAX_COMMAND_CHARS = 32768
TOO_LONG_RULE = Rule("R-TOO-LONG", "deny", "command", "^.{%d,}" % (MAX_COMMAND_CHARS + 1),
                     f"명령이 너무 길다({MAX_COMMAND_CHARS}자 초과). 규칙 판정을 끝까지 할 수 없어 막는다.",
                     "명령을 나누거나 긴 내용은 파일로 넘긴다.")


def match_command(cmd: str):
    """deny 규칙을 표 순서로, 다음에 ask 규칙. 원문 또는 정규화한 문자열에서 search가 맞으면 일치.
    MAX_COMMAND_CHARS를 넘는 명령은 판정 없이 R-TOO-LONG deny."""
    if len(cmd) > MAX_COMMAND_CHARS:
        return ("deny", TOO_LONG_RULE)
    norm = normalize(cmd)
    for decision in ("deny", "ask"):
        for rule, rx in _COMPILED:
            if rule.decision == decision and (rx.search(cmd) or rx.search(norm)):
                return (decision, rule)
    return None


# ---------- 파일 판정 (§5.6.3) ----------

_MAX_DEPTH = 5
_MAX_STRINGS = 200
_MAX_PATH_LEN = 4096
_WRITE_WORDS = ("write", "edit", "replace", "create", "delete", "remove", "move", "rename", "patch", "apply",
                "insert", "append")
_CLAUDE_DIRS = {"hooks", "agents", "skills", "previewui"}
_CLAUDE_FILES = {"settings.json", "settings.local.json", "asterbraid.md"}
_SEP = re.compile(r"[\\/]+")


def extract_paths(args, base: Path) -> list:
    """args를 깊이 5, 문자열 200개까지 훑어 한 줄 문자열 전부를 base 기준 정규화 경로로 모은다.

    agy read_file 등의 인자 키 이름(AbsolutePath·TargetFile·FilePath·path·file_path …)은 문서에 없으므로
    키 이름에 기대지 않는다. `/`·`\\`가 없는 맨 파일 이름(`secret.pem`)도 경로 후보다(fail closed).
    """
    out = []
    budget = [_MAX_STRINGS]

    def walk(v, depth: int) -> None:
        if depth > _MAX_DEPTH or budget[0] <= 0:
            return
        if isinstance(v, str):
            budget[0] -= 1
            if v.strip() and len(v) <= _MAX_PATH_LEN and "\n" not in v and "\r" not in v:
                p = v if os.path.isabs(v) else os.path.join(str(base), v)
                out.append(Path(os.path.normpath(p)))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x, depth + 1)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x, depth + 1)

    walk(args, 1)
    return out


def _rel(path: Path, root: Path):
    """root 안이면 root 기준 상대 세그먼트(소문자), 밖이면 None."""
    p = os.path.normcase(os.path.normpath(str(path)))
    r = os.path.normcase(os.path.normpath(str(root)))
    if p == r:
        return []
    prefix = r if r.endswith(os.sep) else r + os.sep
    if not p.startswith(prefix):
        return None
    return [s.lower() for s in _SEP.split(p[len(prefix):]) if s]


def _claude_protected(segs: list) -> bool:
    return (len(segs) >= 2 and segs[0] == ".claude"
            and (segs[1] in _CLAUDE_DIRS or (len(segs) == 2 and segs[1] in _CLAUDE_FILES)))


def _protected(rel: list) -> bool:
    if ".git" in rel:
        return True
    if rel[:1] == [".agents"] or rel[:2] == [".asterbraid-tmp", "_agy"]:
        return True
    if _claude_protected(rel):
        return True
    return rel[:2] == [".claude", "worktrees"] and _claude_protected(rel[3:])


def _is_write_tool(tool: str) -> bool:
    t = tool.lower()
    return any(w in t for w in _WRITE_WORDS)


def match_file(tool: str, paths: list, root: Path):
    for p in paths:
        segs = [s.lower() for s in _SEP.split(str(p)) if s]
        name = segs[-1] if segs else ""
        if ".gemini" in segs:
            return ("deny", _file_rule("R-GEMINI"))
        if name == ".env" or name.startswith(".env.") or name.endswith(".pem") or name.endswith(".key"):
            return ("deny", _file_rule("R-SECRET-FILE"))
    if _is_write_tool(tool):
        for p in paths:
            rel = _rel(p, root)
            if rel is not None and _protected(rel):
                return ("deny", _file_rule("R-PROTECTED-WRITE"))
    return None


# ---------- --settings 생성과 검증 (§5.6.1·§5.6.4) ----------

_KIND_FN = {"command": "command", "read": "read_file", "write": "write_file"}
_TEXT = re.compile(r"^(command|read_file|write_file)\((.+)\)$", re.S)
_BAD_SEQ = ("(?<", "(?=", "(?!", "(?P", "(?i", "(?s", "(?m", "(?x")
_BAD_ESC = set("AZzG123456789")
_BAD_QUANT = ("*+", "++", "?+", "}+")


def rule_text(r: Rule) -> str:
    if r.kind == "command":
        return f"command(regex:{r.pattern})"
    return f"{_KIND_FN[r.kind]}({r.pattern})"


def _check_portable(rx: str) -> None:
    for seq in _BAD_SEQ:
        if seq in rx:
            raise RuleError(f"이식할 수 없는 정규식 문법: {seq}")
    i = 0
    while i < len(rx):
        ch = rx[i]
        if ch == "\\":
            nxt = rx[i + 1] if i + 1 < len(rx) else ""
            if nxt in _BAD_ESC and nxt:
                raise RuleError(f"이식할 수 없는 정규식 문법: \\{nxt}")
            if nxt == "p" and rx[i + 2:i + 3] == "{":
                raise RuleError("이식할 수 없는 정규식 문법: \\p{")
            i += 2
            continue
        if rx[i:i + 2] in _BAD_QUANT:
            raise RuleError(f"이식할 수 없는 정규식 문법: {rx[i:i + 2]}")
        i += 1


def validate(text: str) -> None:
    if not isinstance(text, str) or "\n" in text or "\r" in text:
        raise RuleError("규칙은 줄바꿈 없는 문자열이다")
    m = _TEXT.match(text)
    if not m:
        raise RuleError("규칙 형식은 command(...)·read_file(...)·write_file(...)이다")
    fn, target = m.group(1), m.group(2)
    if target != target.strip():
        raise RuleError("규칙 대상 앞뒤에 공백이 있다")
    if fn == "command":
        if not target.startswith("regex:"):
            raise RuleError("command 규칙 대상은 regex:로 시작한다")
        rx = target[len("regex:"):]
        if not rx:
            raise RuleError("정규식이 비었다")
        try:
            re.compile(rx)
        except re.error as e:
            raise RuleError(f"정규식 컴파일 실패: {e}") from None
        _check_portable(rx)
        return
    if "(" in target or ")" in target or re.search(r"\s", target):
        raise RuleError("파일 규칙 대상에 괄호·공백을 쓸 수 없다")
    if target.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", target):
        raise RuleError("파일 규칙 대상은 상대 glob이다(절대 경로 금지)")


def build_settings() -> dict:
    rules = COMMAND_RULES + FILE_RULES
    return {"permissions": {
        "deny": [rule_text(r) for r in rules if r.decision == "deny"],
        "ask": [rule_text(r) for r in rules if r.decision == "ask"],
    }}


def settings_bytes() -> bytes:
    settings = build_settings()
    if set(settings) != {"permissions"} or set(settings["permissions"]) != {"deny", "ask"}:
        raise RuleError("settings에는 permissions.deny·permissions.ask만 둔다")
    for texts in settings["permissions"].values():
        for t in texts:
            validate(t)
    return (json.dumps(settings, ensure_ascii=True, indent=2) + "\n").encode("ascii")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] != "--write-settings":
        sys.stderr.write("사용법: agy_rules.py --write-settings <경로>\n")
        return 2
    Path(argv[1]).write_bytes(settings_bytes())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
