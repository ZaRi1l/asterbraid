#!/usr/bin/env python3
"""User-driven model configuration. Agent Markdown is the only source of truth."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

sys.dont_write_bytecode = True
from sched_store import Busy, FileLock, Refused, main_root, state_dir

ROLES = ("implementer", "verifier", "architect", "researcher", "designer", "Explore")
FILES = {r: ".claude/agents/" + ("asterbraid-explore" if r == "Explore" else r) + ".md" for r in ROLES}
MODELS = ("haiku", "sonnet", "opus", "fable")
PRESETS = {
    "default": dict(zip(ROLES, ("opus", "sonnet", "fable", "sonnet", "sonnet", "haiku"))),
    "economy": dict(zip(ROLES, ("haiku", "sonnet", "fable", "haiku", "haiku", "haiku"))),
    "balanced": dict(zip(ROLES, ("sonnet", "opus", "fable", "sonnet", "sonnet", "haiku"))),
    "performance": dict(zip(ROLES, ("opus", "fable", "fable", "opus", "opus", "sonnet"))),
}
FRONT = re.compile(rb"\A---\r?\n(.*?)^---[ \t]*\r?(?:\n|$)", re.M | re.S)
MODEL = re.compile(rb"^model:[ \t]*(haiku|sonnet|opus|fable)[ \t]*\r?$", re.M)


def model_span(data):
    front = FRONT.match(data)
    if not front:
        raise Refused("YAML frontmatter가 없다")
    body = front.group(1)
    matches = list(MODEL.finditer(body))
    if len(matches) != 1 or len(re.findall(rb"^model[ \t]*:", body, re.M)) != 1:
        raise Refused("지원되는 model 항목 하나가 필요하다")
    m = matches[0]
    return front.start(1) + m.start(1), front.start(1) + m.end(1)


def get_model(data):
    a, b = model_span(data)
    return data[a:b].decode("ascii")


def with_model(data, model):
    if model not in MODELS:
        raise Refused("지원하지 않는 모델")
    a, b = model_span(data)
    return data[:a] + model.encode("ascii") + data[b:]


def validate(models):
    if not isinstance(models, dict) or set(models) != set(ROLES) or any(m not in MODELS for m in models.values()):
        raise Refused("지원하지 않는 역할 또는 모델")
    if models["implementer"] == models["verifier"]:
        raise Refused("Implementer와 Verifier는 서로 다른 모델이어야 한다")


def agent_paths(root):
    root = root.resolve()
    result = {role: root / rel for role, rel in FILES.items()}
    for role, p in result.items():
        if p.resolve() != p or not p.is_file():
            raise Refused(f"{FILES[role]}: 실제 파일이 없거나 링크다. install/update를 확인한다")
    return result


def atomic_bytes(path, data):
    fd, name = tempfile.mkstemp(prefix=".asterbraid-model-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(name, stat.S_IMODE(path.stat().st_mode))
        os.replace(name, str(path))
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name)


def configure(root, command, value=None, model=None):
    root = root.resolve()
    if main_root(root).resolve() != root:
        raise Refused("메인 체크아웃에서만 모델을 바꾼다")
    folder = state_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    with FileLock(folder / "models.lock", timeout=5, stale=120):
        paths = agent_paths(root)
        originals = {r: p.read_bytes() for r, p in paths.items()}
        current = {r: get_model(data) for r, data in originals.items()}
        if command == "status":
            return current
        if command == "preset":
            models = dict(PRESETS[value])
        elif command == "apply":
            if model is not None and current != model:
                raise Refused("다른 세션에서 모델 파일이 바뀌었다. 선택 취소 후 다시 읽는다")
            models = value
        elif command == "set":
            models = {**current, value: model}
        else:
            raise Refused("지원하지 않는 명령")
        validate(models)
        revised = {r: with_model(data, models[r]) for r, data in originals.items() if models[r] != current[r]}
        # Validate every file before changing any; rollback successful writes if a later write fails.
        if any(paths[r].read_bytes() != data for r, data in originals.items()):
            raise Refused("다른 편집기가 파일을 변경했다. 다시 시도한다")
        written = []
        try:
            for r, data in revised.items():
                atomic_bytes(paths[r], data)
                written.append(r)
            actual = {r: get_model(p.read_bytes()) for r, p in paths.items()}
            if actual != models:
                raise Refused("MD 파일 재확인 실패")
        except (OSError, Refused) as err:
            for r in reversed(written):
                atomic_bytes(paths[r], originals[r])
            raise Refused(f"모델 파일 수정 실패(되돌림): {err}")
        return actual


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    p = sub.add_parser("preset")
    p.add_argument("value", choices=tuple(PRESETS))
    s = sub.add_parser("set")
    s.add_argument("value", choices=ROLES)
    s.add_argument("model", choices=MODELS)
    a = sub.add_parser("apply")
    a.add_argument("value", help="전체 역할의 모델 JSON")
    a.add_argument("--expected", help="선택 시작 시 읽은 모델 JSON")
    args = ap.parse_args()
    try:
        value = getattr(args, "value", None)
        model = getattr(args, "model", None)
        if args.command == "apply":
            value = json.loads(value)
            model = json.loads(args.expected) if args.expected is not None else None
        result = configure(Path.cwd(), args.command, value, model)
        print(json.dumps(result, ensure_ascii=True))
    except (Refused, Busy, OSError, ValueError) as err:
        print(str(err), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
