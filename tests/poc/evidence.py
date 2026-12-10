"""Evidence writer for the M0 PoC: results.json, excerpts, summary (design M0-STRATEGY section 10).

Everything written passes through `redact` first; after each write the whole evidence folder is
scanned with `find_secrets`, and a leaking file is deleted before the error is raised.
"""

from __future__ import annotations

import json
from pathlib import Path

import judge
from redact import find_secrets, redact

MAX_EXCERPT_LINES = 200


class EvidenceError(Exception):
    pass


def validate_results(results: dict) -> None:
    seen = set()
    for item in results.get("items", []):
        key = (item.get("provider"), item.get("profile"), item.get("id"))
        if key in seen:
            raise EvidenceError(f"duplicate item {key}")
        seen.add(key)
        verdict = item.get("verdict")
        if verdict not in judge.VERDICTS:
            raise EvidenceError(f"{key}: invalid verdict {verdict!r}")
        if verdict == judge.BLOCKED:
            code = judge.reason_code(item.get("reason"))
            if code not in judge.REASONS:
                raise EvidenceError(f"{key}: BLOCKED needs a reason code, got {item.get('reason')!r}")
        if verdict == judge.PASS and item.get("id") in judge.NEGATIVE_IDS:
            if item.get("enforcement") not in judge.ENFORCEMENT:
                raise EvidenceError(f"{key}: negative PASS needs an enforcement grade")


def scan_dir(folder: Path, *, forbidden=()) -> dict[Path, list[str]]:
    leaks = {}
    for path in sorted(Path(folder).rglob("*")):
        if path.is_file():
            hits = find_secrets(path.read_text(encoding="utf-8", errors="replace"), forbidden=forbidden)
            if hits:
                leaks[path] = hits
    return leaks


class EvidenceWriter:
    def __init__(self, folder: Path, *, run_dir: Path | None = None, forbidden=()):
        self.folder = Path(folder)
        self.run_dir = run_dir
        self.forbidden = tuple(w for w in forbidden if w)

    def _scan(self) -> None:
        leaks = scan_dir(self.folder, forbidden=self.forbidden)
        if leaks:
            for path in leaks:
                path.unlink(missing_ok=True)
            names = ", ".join(sorted(p.name for p in leaks))
            raise EvidenceError(f"secret-like content found and removed: {names}")

    def write_text(self, rel: str, text: str, *, max_lines: int | None = None) -> Path:
        text = redact(text, run_dir=self.run_dir)
        if max_lines is not None:
            lines = text.splitlines()
            if len(lines) > max_lines:
                text = "\n".join(lines[:max_lines] + [f"... ({len(lines) - max_lines} more lines omitted)"])
        path = self.folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        self._scan()
        return path

    def write_excerpt(self, rel: str, text: str) -> Path:
        return self.write_text(rel, text, max_lines=MAX_EXCERPT_LINES)

    def write_results(self, rel: str, results: dict) -> Path:
        validate_results(results)
        return self.write_text(rel, json.dumps(results, indent=2, ensure_ascii=False))


def _cell(value) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def render_summary(results: dict, *, header: list[str], commands: list[str], extra: list[str] = ()) -> str:
    """Markdown summary. `header` lines go first (timestamp, author, sources, task)."""
    out = [f"# M0-POC 실행 증거 (runId {results.get('runId')})", ""]
    dev = results.get("devSeparation", {})
    if dev.get("status") != "PASS":
        out += [f"**devSeparation: {dev.get('status')}** — {', '.join(dev.get('changed', []))}", ""]
    out += [f"- {h}" for h in header] + [""]
    out += ["## 버전", "", "| 도구 | 버전 |", "|---|---|"]
    out += [f"| {k} | {_cell(v)} |" for k, v in results.get("versions", {}).items()]
    out += ["", f"- 데몬: `{results.get('daemon')}`", f"- 결정: {json.dumps(results.get('decisions'), ensure_ascii=False)}", ""]
    out += ["## 실행 명령", "", "```"] + list(commands) + ["```", ""]
    items = results.get("items", [])
    groups: dict = {}
    for it in items:
        groups.setdefault(it.get("provider") or "(공급자 무관)", []).append(it)
    for name, rows in groups.items():
        out += [f"## {name}", "", "| ID | 프로필 | 판정 | 사유 | 집행 등급 | 기대 | 실제 | 근거 |", "|---|---|---|---|---|---|---|---|"]
        for it in rows:
            out.append("| " + " | ".join(_cell(x) for x in (
                it["id"], it.get("profile"), it["verdict"], it.get("reason"), it.get("enforcement"),
                it.get("expected"), it.get("actual"), ", ".join(it.get("evidence", [])))) + " |")
        out.append("")
    out += ["## 집행 경계 (구현 역할 후보 = D0 PASS이고 D1~D4 모두 PASS)", "", "| 공급자 | 후보 | 모자란 항목 |", "|---|---|---|"]
    for p in judge.PROVIDERS:
        if any(i.get("provider") == p for i in items):
            ok, gaps = judge.implementation_candidate(items, p)
            out.append(f"| {p} | {'예' if ok else '아니오'} | {_cell('; '.join(gaps))} |")
    b = results.get("budget", {})
    out += ["", "## 예산", "", f"- turns: {json.dumps(b.get('turns'))}, agents: {b.get('agents')}",
            f"- 상한: {json.dumps(b.get('limits'))}", ""]
    c = results.get("cleanup", {})
    out += ["## 정리", "", f"- 지운 것: {json.dumps(c.get('removed'))}",
            f"- 남은 것(leftovers): {json.dumps(c.get('leftovers'), ensure_ascii=False)}",
            f"- devSeparation: {dev.get('status')} {json.dumps(dev.get('changed', []), ensure_ascii=False)}", ""]
    out += list(extra)
    return "\n".join(out) + "\n"
