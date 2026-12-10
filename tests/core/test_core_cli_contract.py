"""CLI contract of the existing scheduler (D-19: the existing CLI is the adapter; tests only, no product
change). Runs inside the legacy mirror (tests/legacy_mirror.py --set core).

Contract (docs/phase-6-contracts.md §1): success = exit 0 and stdout is exactly one UTF-8 JSON
document; refusal = exit 2 with nothing on stdout and the state unchanged; Korean arguments come back
unchanged. Each command of the Phase 6 §1 table that the original sched.py has gets one
test_core_cli_contract_<command>. The hooks run without PYTHONUTF8/PYTHONIOENCODING (AutoCase.script),
as a hook would. Python 3.8+, standard library only.
"""

from __future__ import annotations

import json
from pathlib import Path

from test_asterbraid import ModsCase

KO_TITLE = "한글 작업 · 공백 포함 ✓"
KO_CRITERIA = "테스트 통과(한글 경로 포함)"
POOLS = ("research", "design", "review", "preview", "approval", "implement", "verify", "merge")


class CliContractCase(ModsCase):
    def contract_ok(self, *args, cwd=None):
        proc = self.script("sched.py", *args, cwd=cwd)
        err = proc.stderr.decode("utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, f"{args}: {err}")
        text = proc.stdout.decode("utf-8")  # strict: stdout must be UTF-8
        value = json.loads(text)  # the whole stdout is one JSON document (extra data would fail)
        self.assertIsInstance(value, dict, text)
        return value

    def contract_refused(self, *args, cwd=None):
        before = self.ok("status", "--json")["tasks"]
        proc = self.script("sched.py", *args, cwd=cwd)
        self.assertEqual(proc.returncode, 2, f"{args} must be refused: {proc.stdout!r} {proc.stderr!r}")
        self.assertEqual(proc.stdout, b"", f"{args}: a refusal prints nothing on stdout")
        self.assertTrue(proc.stderr.decode("utf-8").strip(), f"{args}: a refusal says why on stderr")
        self.assertEqual(self.ok("status", "--json")["tasks"], before, f"{args}: refusal changed the state")
        return proc.stderr.decode("utf-8")

    def implementing(self, tid="A"):
        self.add(tid)
        self.contract_ok("start", tid, "--pool", "implement", "--agent", "impl")

    def submitted(self, tid="A"):
        self.implementing(tid)
        wt = self.worktree(tid, {"src/a.py": f"A = '{tid}'\n"})
        self.contract_ok("submit", tid, cwd=wt)
        return wt


class TestCoreCliContract(CliContractCase):
    def test_core_cli_contract_init(self):
        self.assertEqual(self.contract_ok("init"), {"integration_branch": "integration"})
        self.repo.git("switch", "-q", "main")
        self.contract_refused("init")  # a protected branch cannot be the integration branch
        self.repo.git("switch", "-q", "integration")

    def test_core_cli_contract_add(self):
        out = self.contract_ok("add", "--id", "KO", "--title", KO_TITLE, "--criteria", KO_CRITERIA,
                               "--paths", "src/한글 폴더/a.py")
        self.assertEqual(out["added"], ["KO"])
        task = self.state("KO")
        self.assertEqual((task["title"], task["criteria"], task["paths"]), (KO_TITLE, KO_CRITERIA, ["src/한글 폴더/a.py"]))
        self.contract_refused("add", "--id", "KO", "--title", "중복", "--criteria", "c", "--paths", "x/")
        self.contract_refused("add", "--id", "NOTITLE", "--criteria", "c", "--paths", "x/")  # usage error is 2 too
        self.contract_refused("add", "--id", "B", "--title", "t", "--criteria", "c", "--paths", "b/", "--deps", "NOPE")

    def test_core_cli_contract_load(self):
        good = self.tmp / "작업 목록.json"
        good.write_text(json.dumps([
            {"id": "L1", "title": KO_TITLE, "criteria": KO_CRITERIA, "paths": ["l1/"]},
            {"id": "L2", "title": "둘째", "criteria": "c", "paths": ["l2/"], "deps": ["L1"]},
        ], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.contract_ok("load", str(good)), {"added": ["L1", "L2"]})
        self.assertEqual(self.state("L1")["title"], KO_TITLE)
        cycle = self.tmp / "cycle.json"
        cycle.write_text(json.dumps([
            {"id": "C1", "title": "t", "criteria": "c", "paths": ["c1/"], "deps": ["C2"]},
            {"id": "C2", "title": "t", "criteria": "c", "paths": ["c2/"], "deps": ["C1"]},
        ]), encoding="utf-8")
        self.contract_refused("load", str(cycle))
        self.assertNotIn("C1", [t["id"] for t in self.ok("status", "--json")["tasks"]])

    def test_core_cli_contract_status(self):
        self.add("KO", title=KO_TITLE)
        out = self.contract_ok("status", "--json")
        for key in ("integration_branch", "counts", "slots", "ready_now", "paused", "decisions_open", "tasks"):
            self.assertIn(key, out)
        self.assertEqual(out["integration_branch"], "integration")
        self.assertEqual([t["title"] for t in out["tasks"]], [KO_TITLE])
        self.assertEqual(out["ready_now"], ["KO"])

    def test_core_cli_contract_next(self):
        self.add("A")
        for pool in POOLS:
            with self.subTest(pool=pool):
                out = self.contract_ok("next", "--pool", pool)
                self.assertEqual(out["pool"], pool)
                self.assertIsInstance(out["dispatch"], list)
        self.assertEqual([t["id"] for t in self.contract_ok("next", "--pool", "implement")["dispatch"]], ["A"])
        self.contract_refused("next", "--pool", "nope")

    def test_core_cli_contract_start(self):
        self.add("A")
        out = self.contract_ok("start", "A", "--pool", "implement", "--agent", "구현자")
        self.assertEqual((out["id"], out["state"], out["attempt"]), ("A", "IMPLEMENTING", 1))
        self.assertIn("A", out["marker"])
        self.assertEqual(self.state("A")["agent"], "구현자")
        self.contract_refused("start", "A", "--pool", "implement", "--agent", "other")  # duplicate assignment
        self.contract_refused("start", "NOPE", "--pool", "implement", "--agent", "x")

    def test_core_cli_contract_done(self):
        self.add("ENV", profile="research", paths="docs/env.md")
        self.contract_refused("done", "ENV")  # not researching yet
        self.contract_ok("start", "ENV", "--pool", "research", "--agent", "r")
        note = self.tmp / "조사 노트.md"
        note.write_text("# 결과\n", encoding="utf-8")
        self.contract_refused("done", "ENV", "--close")  # no notes
        out = self.contract_ok("done", "ENV", "--close", "--notes", str(note))
        self.assertEqual(out["state"], "COMPLETED")
        self.assertEqual(out["notes"], [str(note)])

    def test_core_cli_contract_preview(self):
        self.add("UI", paths="ui/", preview=True)
        self.contract_ok("start", "UI", "--pool", "preview", "--agent", "designer")
        bad = self.tmp / "page.txt"
        bad.write_text("x", encoding="utf-8")
        self.contract_refused("preview", "UI", "--file", str(bad))
        page = self.tmp / "미리보기 v1.html"
        page.write_text("<h1>한글</h1>", encoding="utf-8")
        out = self.contract_ok("preview", "UI", "--file", str(page), "--summary", "첫 안")
        self.assertEqual((out["id"], out["version"], out["state"]), ("UI", 1, "AWAITING_APPROVAL"))
        self.assertTrue(Path(out["file"]).is_file())
        self.assertEqual(self.state("UI")["preview"]["versions"][0]["summary"], "첫 안")

    def test_core_cli_contract_approve(self):
        sha = self.preview_ready("UI")[-1]
        self.contract_refused("approve", "UI", "--version", "1", "--sha", "0" * 64, "--by", "user")
        self.assertEqual(self.state("UI")["state"], "AWAITING_APPROVAL")
        out = self.contract_ok("approve", "UI", "--version", "1", "--sha", sha, "--by", "user")
        self.assertEqual(out["id"], "UI")
        self.assertEqual(self.state("UI")["preview"]["approved"], 1)

    def test_core_cli_contract_decide(self):
        self.add("UI", paths="ui/")
        add = ["decide", "add", "--id", "D-1", "--title", "레이아웃", "--question", "어느 안?", "--tasks", "UI",
               "--option", "A: 카드", "--option", "B: 표", "--pros", "A: 한눈에", "--cons", "B: 좁은 화면",
               "--recommend", "A", "--why", "모바일 비중", "--kind", "ux"]
        self.contract_refused("decide", "add", "--id", "D-0", "--title", "t", "--question", "q", "--tasks", "UI",
                              "--option", "A: 하나", "--pros", "A: 쉽다")  # fewer than two options
        out = self.contract_ok(*add)
        self.assertEqual((out["id"], out["state"]), ("D-1", "OPEN"))
        self.contract_refused("start", "UI", "--pool", "implement", "--agent", "i")  # held by the open decision
        self.contract_refused("decide", "answer", "D-1", "--choice", "Z")
        out = self.contract_ok("decide", "answer", "D-1", "--choice", "B", "--note", "표가 낫다")
        self.assertEqual((out["state"], out["choice"]), ("ANSWERED", "B"))
        d = self.snapshot()["decisions"][0]
        self.assertEqual((d["title"], d["options"][1]["label"], d["note"]), ("레이아웃", "표", "표가 낫다"))

    def test_core_cli_contract_submit(self):
        self.implementing("A")
        wt = self.worktree("A", {"src/a.py": "A = '한글'\n"})
        self.contract_refused("submit", "A")  # from the main checkout
        (wt / "src/a.py").write_text("A = 'dirty'\n", encoding="utf-8")
        self.contract_refused("submit", "A", cwd=wt)  # tracked change not committed
        self.repo.git("checkout", "--", "src/a.py", cwd=wt)
        out = self.contract_ok("submit", "A", cwd=wt)
        self.assertEqual((out["id"], out["state"]), ("A", "VERIFYING"))
        self.assertEqual(out["head"], self.repo.git("rev-parse", "HEAD", cwd=wt))

    def test_core_cli_contract_evidence(self):
        wt = self.submitted("A")
        sha = self.repo.git("rev-parse", "HEAD", cwd=wt)
        self.contract_ok("start", "A", "--pool", "verify", "--agent", "v1")
        self.contract_refused("evidence", "A", "--verifier", "v9", "--verdict", "PASS", "--sha", sha)  # not assigned
        out = self.contract_ok("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", sha,
                               "--scope", "full", "--notes", "한글 메모")
        self.assertEqual(out, {"id": "A", "state": "READY_TO_MERGE", "valid_pass": 1, "required": 1})
        self.assertEqual(self.state("A")["evidence"][-1]["notes"], "한글 메모")

    def test_core_cli_contract_fail(self):
        self.add("R")
        self.contract_refused("fail", "R", "--reason", "x")  # READY cannot be sent back
        self.contract_ok("start", "R", "--pool", "implement", "--agent", "i")
        out = self.contract_ok("fail", "R", "--reason", "다시 한다")
        self.assertEqual((out["id"], out["state"], out["retries"]), ("R", "RETRY", 1))

    def test_core_cli_contract_block(self):
        self.add("B")
        out = self.contract_ok("block", "B", "--reason", "환경 문제")
        self.assertEqual((out["state"], out["reason"]), ("BLOCKED", "환경 문제"))
        self.contract_refused("block", "NOPE", "--reason", "x")
        self.contract_refused("block", "B")  # --reason is required

    def test_core_cli_contract_pause_resume(self):
        self.add("A")
        out = self.contract_ok("pause", "--reason", "점심")
        self.assertEqual(out["paused"]["reason"], "점심")
        self.contract_refused("start", "A", "--pool", "implement", "--agent", "i")
        self.assertEqual(self.contract_ok("resume"), {"paused": None})
        self.contract_ok("start", "A", "--pool", "implement", "--agent", "i")

    def test_core_cli_contract_priority(self):
        self.add("A")
        self.assertEqual(self.contract_ok("priority", "A", "7")["id"], "A")
        self.assertEqual(self.state("A")["priority"], 7)
        self.contract_refused("priority", "A", "high")
        self.contract_refused("priority", "NOPE", "1")

    def test_core_cli_contract_limit(self):
        self.assertEqual(self.contract_ok("limit", "implement", "2")["limits"]["implement"], 2)
        self.contract_refused("limit", "implement", "0")
        self.contract_refused("limit", "nope", "1")

    def test_core_cli_contract_recover(self):
        self.implementing("A")
        out = self.contract_ok("recover")
        self.assertIsInstance(out.get("actions"), list)
        self.assertEqual(self.state("A")["state"], "IMPLEMENTING")

    def test_core_cli_contract_cleanup(self):
        self.add("A")
        state = self.state_file().read_bytes()
        out = self.contract_ok("cleanup", "--dry-run")
        self.assertEqual(out, {})
        self.assertEqual(self.state_file().read_bytes(), state)  # --dry-run does not write

    def state_file(self):
        common = Path(self.repo.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        return common / "claude-auto" / "state.json"
