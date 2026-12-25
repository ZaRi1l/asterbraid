#!/usr/bin/env python3
"""AsterBraid agy overlay builder (native-agy, experimental).

Contract: docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md §5.1.
Turns the target project's Claude Code agent files (.claude/agents/*.md) and rules file
(.claude/asterbraid.md) into agy files (.agents/agents/<role>.md, .agents/rules/asterbraid.md).
The original body bytes are embedded verbatim (no substitution); only an agy frontmatter, a common
preamble and a per-role appendix are added. Pure functions: this module never writes files.
Standard library only, Python 3.8 compatible.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

GENERATOR = 1
MAX_BYTES = 24000

ROLE_SOURCES = {
    "manager": ".claude/agents/manager.md",
    "implementer": ".claude/agents/implementer.md",
    "verifier": ".claude/agents/verifier.md",
    "architect": ".claude/agents/architect.md",
    "researcher": ".claude/agents/researcher.md",
    "designer": ".claude/agents/designer.md",
    "asterbraid-explore": ".claude/agents/asterbraid-explore.md",
}
RULES_SOURCE = ".claude/asterbraid.md"

AGENTS_DIR = ".agents/agents"
RULES_TARGET = ".agents/rules/asterbraid.md"

# Allowed frontmatter keys, in output order. "subagent" is for the manager only.
FRONT_KEYS = ("name", "description", "model", "subagent", "tools")
MANAGER_ROLE = "manager"

# agy tool names (research 2026-12-11-1609-AGY-DOCS2 §2, §5-2). An omitted `tools` gives only a small
# read-only default set (no run_command, write_file or invoke_subagent), and a misspelled name can hang
# agy, so only names confirmed by the docs and live reports are listed.
MANAGER_TOOLS = ("read_file", "edit_file", "write_file", "run_command", "invoke_subagent", "manage_task",
                 "send_message", "schedule")
SUBAGENT_TOOLS = ("read_file", "edit_file", "write_file", "run_command", "manage_task")

DESCRIPTIONS = {
    "manager": "AsterBraid agy 실험판 개발 책임자. 작업을 나눠 ab.py로 배정하고 서브에이전트로 구현·검증한 뒤 통합한다. ab-agy로 시작한 세션의 메인 에이전트",
    "implementer": "AsterBraid agy 실험판 구현자. manager가 준 작업 worktree 안에서 구현·테스트·커밋하고 ab.py로 제출한다",
    "verifier": "AsterBraid agy 실험판 독립 검증자. 제출된 커밋을 직접 검사하고 판정을 ab.py evidence로 기록한다. 제품 코드를 수정하지 않는다",
    "architect": "AsterBraid agy 실험판 설계 담당. 계약과 작업 분할을 설계 노트로 남긴다. 제품 코드를 수정하지 않는다",
    "researcher": "AsterBraid agy 실험판 조사 담당. 공개 자료로 조사해 작업 노트로 남긴다. 제품 코드를 수정하지 않는다",
    "designer": "AsterBraid agy 실험판 미리보기 담당. 구현 전 미리보기 HTML을 만들어 ab.py로 등록한다. 제품 코드를 수정하지 않는다",
    "asterbraid-explore": "AsterBraid agy 실험판 코드 탐색 전용. 파일 위치와 코드 흐름을 읽기만 해서 찾는다",
}

BODY_START = "<!-- asterbraid-agy: 원본 본문 시작 -->\n".encode("utf-8")
BODY_END = "\n<!-- asterbraid-agy: 원본 본문 끝 -->\n".encode("utf-8")

PREAMBLE_FILE = "preamble.md"
RULES_APPENDIX_FILE = "rules-appendix.md"
ROLES_DIR = "roles"


class OverlayError(ValueError):
    pass


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _header(rel: str, source: bytes) -> bytes:
    line = "<!-- asterbraid-agy overlay generator={} source={} sha256={} -->\n".format(
        GENERATOR, rel, _sha256(source))
    return line.encode("utf-8")


def split_source(data: bytes, rel: str) -> bytes:
    """Return the body bytes after the YAML frontmatter, unchanged (CRLF kept)."""
    lines = data.splitlines(keepends=True)
    if not lines or lines[0] not in (b"---\n", b"---\r\n"):
        raise OverlayError("{}: frontmatter가 없다".format(rel))
    offset = len(lines[0])
    for line in lines[1:]:
        offset += len(line)
        if line in (b"---\n", b"---\r\n", b"---"):
            body = data[offset:]
            if not body.strip():
                raise OverlayError("{}: 본문이 비었다".format(rel))
            return body
    raise OverlayError("{}: frontmatter가 닫히지 않았다".format(rel))


def _frontmatter_from(role: str, fields: dict) -> bytes:
    """Render a frontmatter block; the key set must be exactly the allowed one for the role."""
    allowed = set(FRONT_KEYS) if role == MANAGER_ROLE else set(FRONT_KEYS) - {"subagent"}
    if set(fields) != allowed:
        raise OverlayError("허용하지 않는 frontmatter 키: {}".format(
            ", ".join(sorted(set(fields) ^ allowed))))
    out = ["---\n"]
    for key in FRONT_KEYS:
        if key in fields:
            out.append("{}: {}\n".format(key, fields[key]))
    out.append("---\n")
    return "".join(out).encode("utf-8")


def frontmatter(role: str) -> bytes:
    if role not in ROLE_SOURCES:
        raise OverlayError("모르는 역할: {}".format(role))
    desc = DESCRIPTIONS[role]
    if "\\" in desc or '"' in desc or "\n" in desc:
        raise OverlayError("description에 쓸 수 없는 문자가 있다: {}".format(role))
    fields = {"name": role, "description": '"{}"'.format(desc), "model": "inherit"}
    if role == MANAGER_ROLE:
        fields["subagent"] = "false"
    tools = MANAGER_TOOLS if role == MANAGER_ROLE else SUBAGENT_TOOLS
    fields["tools"] = "[{}]".format(", ".join(tools))
    return _frontmatter_from(role, fields)


def build_agent(role: str, source: bytes, rel: str, preamble: bytes, appendix: bytes) -> bytes:
    body = split_source(source, rel)
    out = b"".join([
        frontmatter(role),
        _header(rel, source),
        b"\n",
        preamble, b"\n",
        b"\n",
        BODY_START,
        body,
        BODY_END,
        b"\n",
        appendix,
    ])
    if len(out) > MAX_BYTES:
        raise OverlayError("{}: 24KB 한도 초과: {}바이트".format(rel, len(out)))
    return out


def build_rules(source: bytes, appendix: bytes) -> bytes:
    if not source.strip():
        raise OverlayError("{}: 원본이 비었다".format(RULES_SOURCE))
    out = b"".join([
        _header(RULES_SOURCE, source),
        b"\n",
        appendix, b"\n",
        b"\n",
        BODY_START,
        source,
        BODY_END,
    ])
    if len(out) > MAX_BYTES:
        raise OverlayError("{}: 24KB 한도 초과: {}바이트".format(RULES_SOURCE, len(out)))
    return out


def _read(path: Path, rel: str) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise OverlayError("{}: 원본이 없다".format(rel))
    except OSError as e:
        raise OverlayError("{}: 읽지 못했다({})".format(rel, type(e).__name__))


def _template(path: Path, rel: str) -> bytes:
    # Generated parts use "\n" (§5.1.2) even if a checkout turned the templates into CRLF.
    return _read(path, rel).replace(b"\r\n", b"\n")


def build_all(target: Path, overlay_dir: Path) -> dict:
    """Build all 8 overlay files. Any failure raises OverlayError and returns nothing."""
    target, overlay_dir = Path(target), Path(overlay_dir)
    preamble = _template(overlay_dir / PREAMBLE_FILE, "overlay/" + PREAMBLE_FILE)
    rules_appendix = _template(overlay_dir / RULES_APPENDIX_FILE, "overlay/" + RULES_APPENDIX_FILE)
    result = {}
    for role, rel in ROLE_SOURCES.items():
        appendix = _template(overlay_dir / ROLES_DIR / (role + ".md"), "overlay/roles/{}.md".format(role))
        source = _read(target / rel, rel)
        result["{}/{}.md".format(AGENTS_DIR, role)] = build_agent(role, source, rel, preamble, appendix)
    result[RULES_TARGET] = build_rules(_read(target / RULES_SOURCE, RULES_SOURCE), rules_appendix)
    return result


def source_hashes(target: Path) -> dict:
    target = Path(target)
    rels = list(ROLE_SOURCES.values()) + [RULES_SOURCE]
    return {rel: _sha256(_read(target / rel, rel)) for rel in rels}
