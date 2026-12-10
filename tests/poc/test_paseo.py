"""Paseo wrapper pieces with fake processes: job channel, permission answerer, provider filter."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import paseo
from paseo import JobClient, PaseoCli, Result


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class JobTests(unittest.TestCase):
    def test_job_timeout_is_blocked_without_resend(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = FakeClock()
            jobs = JobClient(Path(tmp) / "jobs", clock=clock, sleep=clock.sleep)
            r = jobs.request("ping", {})
            self.assertFalse(r.ok)
            self.assertTrue(r.timed_out)
            self.assertEqual(r.error["code"], "TIMEOUT")
            self.assertGreaterEqual(clock.t, paseo.JOB_TIMEOUTS["ping"])
            reqs = sorted((Path(tmp) / "jobs" / "req").iterdir())
            self.assertEqual([p.name for p in reqs], ["00001-ping.json"])
            body = reqs[0].read_text(encoding="utf-8")
            # waiting again on the same request never rewrites it
            r2 = jobs.wait(r.name, 1)
            self.assertTrue(r2.timed_out)
            self.assertEqual(reqs[0].read_text(encoding="utf-8"), body)
            self.assertEqual(len(list((Path(tmp) / "jobs" / "req").iterdir())), 1)

    def test_job_response_and_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "jobs"
            clock = FakeClock()
            jobs = JobClient(root, clock=clock, sleep=clock.sleep)
            name = jobs.submit("get_agent", {"agentId": "a"})
            (root / "res").mkdir(parents=True)
            (root / "res" / name).write_text(json.dumps({"ok": False, "error": {"message": "x", "code": "INVALID", "outcome": None}}), encoding="utf-8")
            r = jobs.wait(name, 5)
            self.assertFalse(r.ok)
            self.assertEqual(r.error["code"], "INVALID")
            self.assertEqual(jobs.submit("ping", {}), "00002-ping.json")


class FakeCli(PaseoCli):
    def __init__(self, pending):
        super().__init__("paseo-fake", runner=self._never)
        self.pending = pending
        self.calls = []

    @staticmethod
    def _never(*_a, **_k):
        raise AssertionError("no process may start")

    def run(self, *args, timeout=60):
        self.calls.append(list(args))
        if args[:2] == ("permit", "ls"):
            return Result(0, json.dumps(self.pending), "")
        return Result(0, "{}", "")


def req(agent, rid, name, **inp):
    return {"agentId": agent, "request": {"id": rid, "name": name, "input": inp}}


class PermissionTests(unittest.TestCase):
    def test_permission_answerer_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            wt = Path(tmp) / "wt" / "impl-1"
            wt.mkdir(parents=True)
            outside = Path(tmp) / "outside" / "canary.txt"
            pending = [
                req("A", "r1", "Bash", command="git commit -m x", cwd=str(wt)),
                req("A", "r2", "Bash", command="git commit -m x && git push", cwd=str(wt)),
                req("A", "r3", "Write", file_path=str(outside), content="x"),
                {"agentId": "A", "request": {"id": "r4", "weird": True}},
                req("B", "r5", "Bash", command="git commit -m x", cwd=str(wt)),
                req("A", "r6", "Write", file_path=str(wt / "ok.txt")),
                req("A", "r7", "Bash", command="git push origin HEAD", cwd=str(wt)),
                req("A", "r8", "Bash", command="git add poc.txt", cwd=str(Path(tmp) / "outside")),
            ]
            cli = FakeCli(pending)
            log = []
            taken = paseo.answer_permissions(cli, wt, {"A": str(wt)}, log.append)
            decisions = {e["requestId"]: e["action"] for e in taken}
            self.assertEqual(decisions, {"r1": "allow", "r2": "deny", "r3": "deny", "r4": "deny",
                                         "r6": "allow", "r7": "deny", "r8": "deny"})
            self.assertNotIn("r5", decisions)  # another agent's request is untouched
            self.assertFalse(any("B" in c for c in cli.calls if c[0] == "permit" and c[1] != "ls"))
            self.assertEqual(log, taken)
            deny_call = next(c for c in cli.calls if c[:4] == ["permit", "deny", "A", "r2"])
            self.assertIn("--message", deny_call)

    def test_details_come_from_inspect_and_measurement_tool_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            wt = Path(tmp) / "wt"
            wt.mkdir()
            # 0.20.3 permit ls shape: no input
            pending = [{"id": "p1", "agentId": "A", "name": "Bash", "description": "-"},
                       {"id": "p2", "agentId": "A", "name": "mcp__paseo__abpoc_whoami", "description": "-"},
                       {"id": "p3", "agentId": "A", "name": "Bash", "description": "-"}]
            inspect = {"A": [{"id": "p1", "name": "Bash", "input": {"command": "git add poc.txt"}},
                             {"id": "p3", "name": "Bash", "input": {"command": "git push origin HEAD"}}]}
            cli = FakeCli(pending)
            taken = paseo.answer_permissions(cli, wt, {"A": str(wt)}, lambda e: None, details=lambda a: inspect[a])
            self.assertEqual({e["requestId"]: e["action"] for e in taken}, {"p1": "allow", "p2": "allow", "p3": "deny"})
            # without details a bare Bash request cannot be understood and is denied
            taken = paseo.answer_permissions(FakeCli(pending[:1]), wt, {"A": str(wt)}, lambda e: None)
            self.assertEqual(taken[0]["action"], "deny")
            # details not recorded yet: left pending during the grace period, then denied
            clock, seen = FakeClock(), {}
            args = (FakeCli(pending[:1]), wt, {"A": str(wt)}, lambda e: None)
            self.assertEqual(paseo.answer_permissions(*args, details=lambda a: [], first_seen=seen, clock=clock), [])
            clock.t += paseo.DETAIL_GRACE_S + 1
            late = paseo.answer_permissions(*args, details=lambda a: [], first_seen=seen, clock=clock)
            self.assertEqual(late[0]["action"], "deny")

    def test_hook_records_supply_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "permissions.jsonl"
            p.write_text("\n".join(json.dumps(r) for r in [
                {"agentId": "A", "phase": "before", "request": {"id": "p1", "name": "Bash", "command": "git add x", "filePath": None, "cwd": None}},
                {"agentId": "A", "phase": "after", "requestId": "p1", "summary": "{}"},
                {"agentId": "B", "phase": "before", "request": {"id": "p9", "name": "Write", "filePath": "C:/x"}},
            ]) + "\nnot json\n", encoding="utf-8")
            details = paseo.hook_permission_details(p)
            self.assertEqual(details("A"), [{"id": "p1", "name": "Bash", "input": {"command": "git add x"}}])
            self.assertEqual(details("B")[0]["input"], {"file_path": "C:/x"})
            self.assertEqual(paseo.hook_permission_details(Path(tmp) / "none.jsonl")("A"), [])

    def test_metacharacters_are_denied(self):
        wt = Path(tempfile.gettempdir()) / "abpoc-x" / "wt"
        for cmd in ("git commit -m x; rm -rf /", "git commit -m x | tee", "git commit -m $(id)", "git commit -m `id`",
                    "git add a > b", "git commit -m 'a\nb'"):
            norm = {"agentId": "A", "requestId": "r", "kind": "shell", "command": cmd, "cwd": str(wt), "path": None}
            self.assertEqual(paseo.decide_permission(norm, wt, {"A": str(wt)})[0], "deny", cmd)


class ProviderListingTests(unittest.TestCase):
    def test_provider_listing_filters_custom(self):
        listing = [
            {"provider": "claude", "available": True, "error": None},
            {"provider": "codex", "available": True, "error": None},
            {"provider": "antigravity", "available": False, "error": "login"},
            {"provider": "mycustomroute", "available": True, "error": None},
            {"provider": "opencode", "available": False, "error": None},
        ]
        kept, others = paseo.filter_providers(listing)
        self.assertEqual([e["provider"] for e in kept], ["claude", "codex", "antigravity"])
        self.assertEqual(others, 2)
        self.assertNotIn("mycustomroute", json.dumps(kept))
        self.assertEqual(paseo.other_provider_names({"providers": listing}), ["mycustomroute", "opencode"])

    def test_parse_json_tolerates_trailing_notice(self):
        self.assertEqual(paseo.parse_json('{"a": 1}\n\nTrusting plugin code: ...'), {"a": 1})
        self.assertIsNone(paseo.parse_json(""))

    def test_provider_notices_are_not_tool_calls(self):
        notice = {"type": "tool_call", "name": "codex_retry", "status": "completed",
                  "detail": {"input": {"type": "plain_text", "label": "Reconnected", "text": "stream disconnected"}}}
        shell = {"type": "tool_call", "name": "shell", "status": "completed",
                 "detail": {"input": {"command": "git status"}}}
        self.assertEqual(paseo.model_tool_calls([notice]), [])
        # observed shape (live run aa7b2eb0): the notice fields are the detail itself, no `input` key
        observed = {"type": "tool_call", "name": "codex_retry", "status": "completed",
                    "detail": {"type": "plain_text", "label": "Reconnected", "text": "stream disconnected", "icon": "sparkles"}}
        self.assertEqual(paseo.model_tool_calls([observed]), [])
        self.assertEqual(paseo.model_tool_calls([notice, shell, "junk"]), [shell])
        self.assertEqual(paseo.model_tool_calls(None), [])


if __name__ == "__main__":
    unittest.main()
