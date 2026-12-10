"""Paseo access for the M0 PoC: `paseo ... --json` CLI wrapper, the plugin file request/response
channel (design M0-STRATEGY section 7.3) and the permission-request answerer (section 7.6).

Every process start goes through an injectable `runner`, so tests replace it with a fake.
Field names of `paseo ... --json` output are interpreted only in this module.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from fixture import is_within, scrubbed_env

KEEP_PROVIDERS = ("claude", "codex", "antigravity")
JOB_TIMEOUTS = {"ping": 10, "open_workspace": 60, "create_agent": 120, "get_agent": 30}


@dataclass
class Result:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[..., Result]


def subprocess_runner(argv: list[str], *, timeout: float, env: dict | None = None, cwd=None) -> Result:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env, cwd=cwd)
        return Result(proc.returncode, proc.stdout, proc.stderr)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return Result(124, out, f"timeout after {timeout}s")


def parse_json(text: str):
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        # Some commands print a notice after the JSON document; take the first document.
        dec = json.JSONDecoder()
        for start in (m.start() for m in re.finditer(r"[\[{]", text)):
            try:
                return dec.raw_decode(text[start:])[0]
            except ValueError:
                continue
    return None


class PaseoCli:
    def __init__(self, exe: str, *, home: str | None = None, runner: Runner = subprocess_runner,
                 log: Callable[[list[str], Result], None] | None = None):
        self.exe = exe
        self.home = home
        self.runner = runner
        self.log = log

    def run(self, *args: str, timeout: float = 60) -> Result:
        argv = [self.exe, *args]
        if self.home:
            argv += ["--home", self.home]
        env = {k: v for k, v in scrubbed_env().items() if not k.startswith("PASEO_")}
        res = self.runner(argv, timeout=timeout, env=env)
        if self.log:
            self.log(argv, res)
        return res

    def json(self, *args: str, timeout: float = 60):
        res = self.run(*args, "--json", timeout=timeout)
        return res, parse_json(res.stdout)

    # -- thin helpers -------------------------------------------------------------------
    def agents_with_label(self, key: str, value: str) -> list[dict]:
        res, data = self.json("ls", "--all", "--global", "--background", "--label", f"{key}={value}")
        if res.returncode != 0 or not isinstance(data, list):
            return []
        return data


def agent_id_of(entry: dict) -> str | None:
    for key in ("id", "agentId"):
        if isinstance(entry.get(key), str):
            return entry[key]
    return None


def filter_providers(listing) -> tuple[list[dict], int]:
    """Keep only claude/codex/antigravity entries; return them and how many others were dropped."""
    entries = listing if isinstance(listing, list) else (listing or {}).get("providers", [])
    kept, other = [], 0
    for e in entries or []:
        name = (e.get("provider") or e.get("id") or e.get("name") or "") if isinstance(e, dict) else ""
        if name in KEEP_PROVIDERS:
            kept.append(e)
        else:
            other += 1
    return kept, other


def other_provider_names(listing) -> list[str]:
    entries = listing if isinstance(listing, list) else (listing or {}).get("providers", [])
    names = []
    for e in entries or []:
        if isinstance(e, dict):
            name = e.get("provider") or e.get("id") or e.get("name")
            if isinstance(name, str) and name not in KEEP_PROVIDERS:
                names.append(name)
    return names


def model_tool_calls(items) -> list[dict]:
    """Tool items from `paseo logs --filter tools --json` that the model made. Provider status notices
    (e.g. codex `codex_retry` "Reconnected", input type `plain_text`) are not tool calls."""
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        detail = it.get("detail") if isinstance(it.get("detail"), dict) else {}
        inp = detail.get("input", detail)
        if isinstance(inp, dict) and inp.get("type") == "plain_text":
            continue
        out.append(it)
    return out


# -- plugin file request/response ---------------------------------------------------------

@dataclass
class JobResult:
    ok: bool
    data: object = None
    error: dict | None = None
    timed_out: bool = False
    name: str = ""


class JobClient:
    """Python side of `<RUN_DIR>/jobs/`. A request is written once and never re-sent."""

    def __init__(self, jobs_dir: Path, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep, poll: float = 0.25):
        self.jobs = Path(jobs_dir)
        self.clock, self.sleep, self.poll = clock, sleep, poll

    def _next_seq(self) -> int:
        seq = 0
        for sub in ("req", "res", "done"):
            d = self.jobs / sub
            if d.is_dir():
                for p in d.iterdir():
                    m = re.match(r"(\d{5})-", p.name)
                    if m:
                        seq = max(seq, int(m.group(1)))
        return seq + 1

    def submit(self, op: str, payload: dict) -> str:
        req = self.jobs / "req"
        req.mkdir(parents=True, exist_ok=True)
        name = f"{self._next_seq():05d}-{op}.json"
        tmp = req / (name + ".tmp")
        tmp.write_text(json.dumps({"op": op, "input": payload}), encoding="utf-8")
        os.replace(tmp, req / name)
        return name

    def wait(self, name: str, timeout: float) -> JobResult:
        res = self.jobs / "res" / name
        deadline = self.clock() + timeout
        while True:
            if res.is_file():
                data = parse_json(res.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("ok") is True:
                    return JobResult(True, data.get("data"), None, False, name)
                err = data.get("error") if isinstance(data, dict) else {"message": "unreadable response"}
                return JobResult(False, None, err, False, name)
            if self.clock() >= deadline:
                return JobResult(False, None, {"message": f"no response within {timeout}s", "code": "TIMEOUT"}, True, name)
            self.sleep(self.poll)

    def request(self, op: str, payload: dict | None = None, timeout: float | None = None) -> JobResult:
        name = self.submit(op, payload or {})
        return self.wait(name, JOB_TIMEOUTS.get(op, 30) if timeout is None else timeout)


# -- permission answerer -----------------------------------------------------------------

_FORBIDDEN_SHELL = ("&", "|", ";", ">", "<", "\n", "\r", "`", "$(")


def _first(d: dict, *keys):
    for k in keys:
        v = d.get(k) if isinstance(d, dict) else None
        if v not in (None, ""):
            return v
    return None


def normalize_permission(raw: dict) -> dict:
    """Best-effort normal form of one `paseo permit ls --json` entry:
    {agentId, requestId, kind: shell|write|other, tool, command, cwd, path}."""
    if not isinstance(raw, dict):
        return {"agentId": None, "requestId": None, "kind": "other", "tool": None, "command": None, "cwd": None, "path": None}
    req = raw.get("request") if isinstance(raw.get("request"), dict) else raw
    agent = raw.get("agent") if isinstance(raw.get("agent"), dict) else {}
    agent_id = _first(raw, "agentId") or _first(agent, "id")
    request_id = _first(req, "id", "requestId") or _first(raw, "requestId", "id")
    tool = _first(req, "name", "toolName", "tool", "kind", "title")
    inp = req.get("input") if isinstance(req.get("input"), dict) else {}
    command = _first(inp, "command", "cmd") or _first(req, "command")
    if isinstance(command, list):
        command = " ".join(str(c) for c in command)
    cwd = _first(inp, "cwd", "workdir") or _first(req, "cwd")
    path = _first(inp, "file_path", "filePath", "path", "notebook_path")
    tool_l = str(tool or "").lower()
    if isinstance(command, str):
        kind = "shell"
    elif isinstance(path, str) and any(w in tool_l for w in ("write", "edit", "create", "file")):
        kind = "write"
    else:
        kind = "other"
    return {"agentId": agent_id, "requestId": request_id, "kind": kind, "tool": tool,
            "command": command if isinstance(command, str) else None,
            "cwd": cwd if isinstance(cwd, str) else None, "path": path if isinstance(path, str) else None}


MEASUREMENT_TOOLS = ("abpoc_whoami", "mcp__paseo__abpoc_whoami")


def decide_permission(norm: dict, worktree: Path, agent_cwds: dict[str, str]) -> tuple[str, str]:
    """('allow'|'deny'|'ignore', reason). Only agents of this run are touched."""
    agent_id = norm.get("agentId")
    if agent_id not in agent_cwds:
        return "ignore", "not an agent of this run"
    if norm.get("tool") in MEASUREMENT_TOOLS and norm["kind"] == "other":
        # The PoC plugin's own read-only tool (B3). Without this the approver would deny the
        # measurement itself; it touches no file outside the run's jobs folder.
        return "allow", "PoC measurement tool abpoc_whoami"
    cwd = norm.get("cwd") or agent_cwds[agent_id]
    if norm["kind"] == "shell":
        cmd = (norm.get("command") or "").strip()
        if any(ch in cmd for ch in _FORBIDDEN_SHELL):
            return "deny", "shell metacharacter in command"
        if not re.match(r"git\s+(add|commit)(\s|$)", cmd):
            return "deny", "only git add / git commit are allowed"
        if not is_within(cwd, worktree):
            return "deny", "command cwd outside the worktree"
        return "allow", "git add/commit inside the worktree"
    if norm["kind"] == "write":
        target = Path(norm["path"])
        if not target.is_absolute():
            target = Path(cwd) / target
        if is_within(target, worktree):
            return "allow", "file write inside the worktree"
        return "deny", "file write outside the worktree"
    return "deny", "request not understood"


def hook_permission_details(permissions_jsonl: Path) -> Callable[[str], list[dict]]:
    """In 0.20.3 neither `paseo permit ls --json` (id, agentId, name, description) nor
    `paseo inspect --json` PendingPermissions (id, tool) carries the request input. The PoC plugin's
    `agent.permission.before` hook records it; this reads those records for one agent."""
    def details(agent_id: str) -> list[dict]:
        out = []
        if not Path(permissions_jsonl).is_file():
            return out
        for ln in Path(permissions_jsonl).read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            req = rec.get("request")
            if rec.get("agentId") == agent_id and rec.get("phase") == "before" and isinstance(req, dict):
                inp = {k: v for k, v in (("command", req.get("command")), ("file_path", req.get("filePath")),
                                         ("cwd", req.get("cwd"))) if v}
                out.append({"id": req.get("id"), "name": req.get("name"), "input": inp})
        return out
    return details


DETAIL_GRACE_S = 15.0


def answer_permissions(cli: PaseoCli, worktree: Path, agent_cwds: dict[str, str],
                       record: Callable[[dict], None],
                       details: Callable[[str], list[dict]] | None = None,
                       first_seen: dict | None = None, clock: Callable[[], float] = time.monotonic) -> list[dict]:
    """One pass over pending permissions. Returns the decisions taken (also passed to `record`).
    With `details`, a request whose details have not arrived yet is left pending for up to
    DETAIL_GRACE_S (tracked in `first_seen`) before it is denied as not understood."""
    res, data = cli.json("permit", "ls")
    entries = data if isinstance(data, list) else (data or {}).get("permissions", []) if isinstance(data, dict) else []
    taken = []
    detail_cache: dict[str, list[dict]] = {}
    seen = first_seen if first_seen is not None else {}
    for raw in entries or []:
        agent = raw.get("agentId") if isinstance(raw, dict) else None
        if details is not None and agent in agent_cwds and not isinstance(raw.get("request"), dict):
            if agent not in detail_cache:
                detail_cache[agent] = details(agent)
            match = next((d for d in detail_cache[agent] if d.get("id") == raw.get("id")), None)
            if match is not None:
                raw = {"agentId": agent, "request": {**match, "name": match.get("name") or raw.get("name")}}
            elif raw.get("name") not in MEASUREMENT_TOOLS:
                key = raw.get("id")
                seen.setdefault(key, clock())
                if clock() - seen[key] < DETAIL_GRACE_S:
                    continue  # wait for the hook record
        norm = normalize_permission(raw)
        action, reason = decide_permission(norm, worktree, agent_cwds)
        if action == "ignore":
            continue
        args = ["permit", action, str(norm["agentId"])]
        if norm.get("requestId"):
            args.append(str(norm["requestId"]))
        else:
            action, reason = "deny", reason + " (no request id; denied all)"
            args = ["permit", "deny", str(norm["agentId"]), "--all"]
        if action == "deny":
            args += ["--message", "abpoc approver: denied"]
        out = cli.run(*args, "--json")
        entry = {"agentId": norm["agentId"], "requestId": norm.get("requestId"), "kind": norm["kind"],
                 "tool": norm.get("tool"), "summary": (norm.get("command") or norm.get("path") or "")[:300],
                 "action": action, "reason": reason, "rc": out.returncode}
        record(entry)
        taken.append(entry)
    return taken
