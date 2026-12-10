"""asterbraid: 기존 autonomous 테스트를 그대로 다시 돌리고, 확장한 스케줄러 기능을 검사한다."""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

import test_autonomous as base

MODS = "asterbraid"


def legacy_gates_off(case):
    """옛 autonomous 테스트는 검증자 배정·설계 검증 없이 쓴다. 그 두 관문만 끄고 나머지 규칙은 그대로 돌린다."""
    p = case.repo.path / ".claude/hooks/auto.config.json"
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    data.update(verify_assignment=False, design_review="off")
    p.write_text(json.dumps(data), encoding="utf-8")
    case.repo.git("commit", "-qam", "test: 옛 관문 끔")  # 메인 체크아웃이 깨끗해야 통합한다


class TestSchedulerRegression(base.TestScheduler):
    template = MODS

    def setUp(self):
        super().setUp()
        legacy_gates_off(self)


class TestIntegrationRegression(base.TestIntegration):
    template = MODS

    def setUp(self):
        super().setUp()
        legacy_gates_off(self)


class ModsCase(base.AutoCase):
    template = MODS

    def ready_to_merge(self, tid, files=None, paths=base.PATHS, **kw):
        self.add(tid, paths=paths, **kw)
        self.ok("start", tid, "--pool", "implement", "--agent", "impl")
        wt = self.worktree(tid, files or {"src/a.py": f"A = '{tid}'\n"})
        self.ok("submit", tid, cwd=wt)
        self.ok("start", tid, "--pool", "verify", "--agent", "v1")
        self.ok("evidence", tid, "--verifier", "v1", "--verdict", "PASS", "--sha", self.repo.git("rev-parse", "HEAD", cwd=wt))
        return wt

    def snapshot(self):
        path = Path(self.ok("snapshot")["snapshot"])
        return json.loads(path.read_text(encoding="utf-8"))

    def task(self, snap, tid):
        return next(t for t in snap["tasks"] if t["id"] == tid)

    def preview_ready(self, tid="UI", versions=1):
        self.add(tid, paths="ui/", preview=True)
        page = self.tmp / f"{tid}.html"
        for n in range(1, versions + 1):
            if n > 1:
                self.ok("revise", tid, "--feedback", f"v{n - 1} 수정")
            self.ok("start", tid, "--pool", "preview", "--agent", "designer")
            page.write_text(f"<h1>{tid} v{n}</h1>", encoding="utf-8")
            self.ok("preview", tid, "--file", str(page))
        return [v["sha256"] for v in self.state(tid)["preview"]["versions"]]


class TestSnapshot(ModsCase):
    def test_every_write_refreshes_snapshot_with_schema(self):
        self.add("A")
        snap = json.loads(Path(self.ok("snapshot")["snapshot"]).read_text(encoding="utf-8"))
        self.assertEqual(snap["schema_version"], 1)
        self.assertEqual(snap["integration"]["branch"], "integration")
        self.assertEqual(snap["integration"]["head"], self.head())
        self.add("B", paths="b/")  # snapshot 명령 없이 상태 기록만으로 갱신된다
        path = Path(self.ok("snapshot")["snapshot"])
        self.add("C", paths="c/")
        snap = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(sorted(t["id"] for t in snap["tasks"]), ["A", "B", "C"])
        self.assertEqual(snap["total"], 3)
        self.assertEqual(snap["slots"]["implement"], {"used": 0, "limit": 3})

    def test_snapshot_explains_why_tasks_wait(self):
        self.add("A", paths="src/a/")
        self.add("B", paths="src/a/x.py")
        self.add("C", paths="src/c/", deps="A")
        self.ok("start", "A", "--pool", "implement", "--agent", "i1")
        snap = self.snapshot()
        self.assertIn("겹친다", self.task(snap, "B")["waiting"])
        self.assertIn("선행 작업", self.task(snap, "C")["waiting"])
        self.assertFalse(self.task(snap, "B")["runnable"])
        self.assertEqual(self.task(snap, "A")["attempts"], 1)
        self.assertTrue(any(e["task"] == "A" and e["to"] == "IMPLEMENTING" for e in snap["events"]))
        self.assertEqual(self.task(snap, "A")["timeline"][-1]["state"], "IMPLEMENTING")

    def test_snapshot_lives_outside_worktree(self):
        self.add("A")
        self.snapshot()
        self.assertEqual(self.repo.git("status", "--porcelain"), "")

    def test_snapshot_reads_backlog_table_from_index(self):
        """Silo: 남은 일이 흩어져 관제 화면에서 볼 수 없었다. INDEX.md의 `## 남은 일` 표만 읽는다."""
        self.add("A")
        self.assertEqual(self.snapshot()["backlog"], [])  # INDEX.md가 없으면 빈 목록
        self.repo.write("docs/asterbraid/INDEX.md",
                        "# AsterBraid 문서 목록\n\n## 남은 일\n\n"
                        "| 남은 일 | 종류 | 출처 |\n|---|---|---|\n"
                        "| main 반영 | 사용자가 할 일 | reports/a.md §7 |\n"
                        "| e2e 임시 폴더 분리 | 후속 작업 후보 | reports/a.md §8 |\n\n"
                        "## 문서\n\n| 문서 | 종류 | 상태 |\n|---|---|---|\n| [a](reports/a.md) | 끝 보고 | 현행 |\n")
        self.assertEqual(self.snapshot()["backlog"], [
            {"item": "main 반영", "kind": "사용자가 할 일", "source": "reports/a.md §7"},
            {"item": "e2e 임시 폴더 분리", "kind": "후속 작업 후보", "source": "reports/a.md §8"}])


class TestAgentMarker(ModsCase):
    def test_start_returns_marker_and_counts_attempts(self):
        self.add("A")
        first = self.ok("start", "A", "--pool", "implement", "--agent", "impl")
        self.assertEqual(first["attempt"], 1)
        self.assertEqual(first["marker"], "[auto-task id=A pool=implement attempt=1]")
        self.ok("fail", "A", "--reason", "다시")
        self.assertEqual(self.ok("start", "A", "--pool", "implement", "--agent", "impl")["attempt"], 2)

    def test_task_id_must_be_safe_for_paths_and_markers(self):
        for bad in ("../x", "a b", "", "-x"):
            with self.subTest(bad=bad):
                self.refused("add", "--id", bad, "--title", "t", "--criteria", "c", "--paths", "p/")


class TestDecisions(ModsCase):
    def decide(self, did="D-1", tasks="UI", **kw):
        args = ["decide", "add", "--id", did, "--title", "레이아웃", "--question", "어느 안?", "--tasks", tasks,
                "--option", "A: 카드", "--option", "B: 표", "--pros", "A: 한눈에", "--cons", "B: 좁은 화면",
                "--recommend", "A", "--why", "모바일 비중", "--kind", "ux"]
        for key, value in kw.items():
            args += [f"--{key}", value]
        return self.ok(*args)

    def test_open_decision_holds_only_linked_tasks(self):
        self.add("UI", paths="ui/")
        self.add("API", paths="api/")
        self.decide()
        nxt = self.ok("next", "--pool", "implement")
        self.assertEqual([t["id"] for t in nxt["dispatch"]], ["API"])
        self.assertIn("D-1", {w["id"]: w["why"] for w in nxt["waiting"]}["UI"])
        self.assertIn("D-1", self.refused("start", "UI", "--pool", "implement", "--agent", "i"))
        self.ok("decide", "answer", "D-1", "--choice", "B", "--note", "표가 낫다")
        self.ok("start", "UI", "--pool", "implement", "--agent", "i")
        d = next(x for x in self.snapshot()["decisions"] if x["id"] == "D-1")
        self.assertEqual((d["state"], d["choice"], d["by"]), ("ANSWERED", "B", "user"))
        self.assertEqual(d["options"][0], {"key": "A", "label": "카드", "pros": "한눈에", "cons": ""})

    def test_invalid_duplicate_and_unanswered(self):
        self.add("UI", paths="ui/")
        self.assertIn("두 개 이상", self.refused("decide", "add", "--id", "D-1", "--title", "t", "--question", "q",
                                              "--option", "A: 하나", "--tasks", "UI"))
        self.assertIn("작업이 없다", self.refused("decide", "add", "--id", "D-1", "--title", "t", "--question", "q",
                                             "--option", "A: a", "--option", "B: b", "--tasks", "X"))
        self.decide()
        self.assertIn("이미 있다", self.refused("decide", "add", "--id", "D-1", "--title", "t", "--question", "q",
                                            "--option", "A: a", "--option", "B: b", "--tasks", "UI"))
        self.assertIn("선택지", self.refused("decide", "answer", "D-1", "--choice", "Z"))
        self.assertEqual(self.task(self.snapshot(), "UI")["decisions_open"], ["D-1"])  # 응답 전에는 열린 채로 남는다
        self.ok("decide", "answer", "D-1", "--choice", "A")
        self.assertIn("OPEN이 아니다", self.refused("decide", "answer", "D-1", "--choice", "B"))
        self.decide("D-2")
        self.ok("decide", "cancel", "D-2", "--reason", "요구사항 변경")
        self.assertEqual(self.task(self.snapshot(), "UI")["decisions_open"], [])

    def test_thin_decision_is_refused(self):
        """Silo D-26: 장단점 없는 선택지로 연 결정을 위임 중에 정해, 다시 볼 때 판단 근거가 없었다."""
        self.add("UI", paths="ui/")
        base = ["decide", "add", "--id", "D-2", "--title", "t", "--question", "q", "--tasks", "UI", "--kind", "ux",
                "--option", "A: a", "--option", "B: b"]
        self.assertIn("['B']", self.refused(*base, "--pros", "A: 빠르다"))  # B에 장단점이 없다
        self.assertIn("--why", self.refused(*base, "--pros", "A: 빠르다", "--cons", "B: 느리다", "--recommend", "A"))
        self.ok(*base, "--pros", "A: 빠르다", "--cons", "B: 느리다", "--recommend", "A", "--why", "속도")

    def test_user_comment_keeps_decision_open_until_manager_reopens_it(self):
        """Silo D-77: 관제 화면에서는 준 안 중에서만 골라야 했다. 사용자 의견(다른 안)은 결정을 닫지 않고 남기고,
        manager가 그 안을 선택지로 넣어 다시 연다(--replaces). 마지막 선택은 사용자가 한다."""
        self.add("UI", paths="ui/")
        self.decide()
        self.assertIn("의견", self.refused("decide", "comment", "D-1", "--note", "  "))
        self.assertIn("사용자", self.refused("decide", "comment", "D-1", "--note", "x", "--by", "manager"))
        self.ok("decide", "comment", "D-1", "--note", "카드인데 접을 수 있게", "--by", "tui")
        d = next(x for x in self.snapshot()["decisions"] if x["id"] == "D-1")
        self.assertEqual(d["state"], "OPEN")
        self.assertEqual([(c["by"], c["note"]) for c in d["comments"]], [("tui", "카드인데 접을 수 있게")])
        self.assertIn("D-1", self.refused("start", "UI", "--pool", "implement", "--agent", "i"))  # 묶인 작업은 계속 기다린다
        att = self.ok("next", "--pool", "implement")["attention"]
        self.assertTrue(any(a["id"] == "D-1" and "의견" in a["why"] for a in att))
        self.assertIn("의견", self.ok("status"))
        # 위임 중이어도 의견이 달린 결정은 추천안으로 정하지 않는다
        self.ok("decision-policy", "all")
        self.assertIn("의견", self.refused("decide", "adopt", "D-1"))
        self.ok("decision-policy", "direct")
        # manager가 의견을 C로 넣고 자기 검토(장단점·추천 이유)를 붙여 다시 연다
        self.ok("decide", "add", "--id", "D-1b", "--replaces", "D-1", "--title", "레이아웃", "--question", "어느 안?",
                "--tasks", "UI", "--kind", "ux", "--option", "A: 카드", "--option", "B: 표", "--option", "C: 접는 카드",
                "--pros", "A: 한눈에", "--cons", "B: 좁은 화면", "--pros", "C: 긴 목록도 짧게", "--cons", "C: 펼치기 한 번 더",
                "--recommend", "C", "--why", "사용자 의견: 목록이 길다")
        snap = self.snapshot()
        old = next(x for x in snap["decisions"] if x["id"] == "D-1")
        new = next(x for x in snap["decisions"] if x["id"] == "D-1b")
        self.assertEqual(old["state"], "CANCELLED")
        self.assertIn("D-1b", old["reason"])
        self.assertEqual((new["replaces"], [c["note"] for c in new["prior_comments"]]), ("D-1", ["카드인데 접을 수 있게"]))
        self.assertFalse(new.get("comments"))  # 다시 연 결정은 새 의견을 기다린다(위임 중 채택도 막지 않는다)
        self.assertEqual(self.task(snap, "UI")["decisions_open"], ["D-1b"])
        self.ok("decide", "answer", "D-1b", "--choice", "C", "--by", "tui")
        self.ok("start", "UI", "--pool", "implement", "--agent", "i")
        self.assertIn("OPEN", self.refused("decide", "add", "--id", "D-1c", "--replaces", "D-1", "--title", "t", "--question", "q",
                                           "--tasks", "UI", "--option", "A: a", "--option", "B: b", "--pros", "A: p", "--cons", "B: c"))

    def test_open_decision_blocks_merge(self):
        self.ready_to_merge("A")
        self.decide("D-9", tasks="A")
        code, status, out = self.integrate("A")
        self.assertEqual((code, status), (2, "REJECTED"))
        self.assertIn("D-9", out)
        self.ok("decide", "answer", "D-9", "--choice", "A")
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))


class TestPauseAndPriority(ModsCase):
    def test_pause_stops_new_assignments_only(self):
        self.add("A")
        self.add("B", paths="b/")
        self.ok("start", "A", "--pool", "implement", "--agent", "i")
        self.ok("pause", "--reason", "점검")
        nxt = self.ok("next", "--pool", "implement")
        self.assertEqual(nxt["dispatch"], [])
        self.assertIn("일시 중지", nxt["waiting"][0]["why"])
        self.assertIn("일시 중지", self.refused("start", "B", "--pool", "implement", "--agent", "i2"))
        self.assertEqual(self.state("A")["state"], "IMPLEMENTING")  # 실행 중인 작업은 그대로
        self.assertEqual(self.snapshot()["paused"]["reason"], "점검")
        self.ok("resume")
        self.ok("start", "B", "--pool", "implement", "--agent", "i2")

    def test_priority_changes_dispatch_order(self):
        self.add("A")
        self.add("B", paths="b/")
        self.ok("priority", "B", "5")
        self.assertEqual([t["id"] for t in self.ok("next", "--pool", "implement")["dispatch"]], ["B", "A"])


class TestCloseResearch(ModsCase):
    """조사·설계만 하는 작업은 구현 단계 없이 결과 노트와 함께 완료로 닫는다."""

    def note(self, rel="notes/ENV.md"):
        path = self.repo.path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# 결과\n", encoding="utf-8")
        return rel

    def test_close_research_stage_with_notes(self):
        self.add("ENV", profile="research", paths="docs/env.md")
        self.add("CORE", deps="ENV")
        self.ok("start", "ENV", "--pool", "research", "--agent", "r")
        self.assertIn("노트", self.refused("done", "ENV", "--close"))  # 결과 없이 닫지 않는다
        # e2e3: 결과를 메시지로만 보내고 파일은 없었다. 노트 경로만 적고 파일이 없으면 닫지 않는다
        self.assertIn("파일", self.refused("done", "ENV", "--close", "--notes", "notes/ENV.md"))
        out = self.ok("done", "ENV", "--close", "--notes", self.note())
        self.assertEqual(out["state"], "COMPLETED")
        self.assertEqual(self.ok("next", "--pool", "implement")["dispatch"][0]["id"], "CORE")  # 의존이 풀린다

    def test_close_blocked_research_without_branch(self):
        self.add("ENV", profile="research", paths="docs/env.md")
        self.ok("start", "ENV", "--pool", "research", "--agent", "r")
        self.ok("done", "ENV", "--notes", self.note())
        self.ok("block", "ENV", "--reason", "구현 불필요")
        self.assertEqual(self.ok("done", "ENV", "--close")["state"], "COMPLETED")  # 앞서 적은 노트 파일이 있다

    def test_close_refuses_work_with_branch(self):
        self.add("A")
        self.ok("start", "A", "--pool", "implement", "--agent", "i")
        self.ok("block", "A", "--reason", "환경")
        self.assertRegex(self.refused("done", "A", "--close", "--notes", "n.md"), "브랜치|단계가 아니다")
        self.assertEqual(self.state("A")["state"], "BLOCKED")


class TestNeedsDesign(ModsCase):
    """설계 필요성을 위험도와 따로 정한다: 위험이 낮아도 공통 계약이면 architect를 거친다."""

    def test_low_risk_task_can_require_design(self):
        out = self.add("API", risk="low", needs_design=True)
        self.assertEqual((out["state"], out["profile"]), ("PENDING", "fast"))  # 검증 정책(프로파일)은 그대로
        nxt = self.ok("next", "--pool", "design")
        self.assertEqual([(t["id"], t["design_depth"]) for t in nxt["dispatch"]], [("API", "standard")])
        self.ok("start", "API", "--pool", "design", "--agent", "architect")
        self.assertEqual(self.ok("done", "API", "--notes", "notes/API/design.md")["state"], "READY")
        self.assertEqual(self.task(self.snapshot(), "API")["design_depth"], "standard")

    def test_depth_choice_and_deep_profile_default(self):
        self.add("A", risk="low", needs_design="light")
        self.assertEqual(self.ok("next", "--pool", "design")["dispatch"][0]["design_depth"], "light")
        self.add("B", paths="b/", risk="high")
        self.assertEqual(self.task(self.snapshot(), "B")["design_depth"], "deep")  # deep 프로파일은 deep 설계
        self.assertIn("invalid choice", self.refused("add", "--id", "C", "--title", "c", "--criteria", "c",
                                                     "--paths", "c/", "--needs-design", "huge"))

    def test_plain_task_needs_no_design(self):
        out = self.add("X", risk="low")
        self.assertEqual(out["state"], "READY")
        self.assertIsNone(self.task(self.snapshot(), "X")["design_depth"])


class TestDepsCommand(ModsCase):
    """e2e3: 의존을 바꿀 명령이 없어 manager가 작업을 취소·재등록했고, 승인된 미리보기 연결이 끊겼다."""

    def test_change_deps_before_implementation(self):
        self.add("A")
        self.add("B", paths="b/")
        self.add("C", paths="c/", deps="A")
        self.assertEqual(self.ok("deps", "C", "--set", "B")["deps"], ["B"])
        self.assertEqual(self.ok("deps", "C", "--set", "")["deps"], [])
        self.assertIn("C", [t["id"] for t in self.ok("next", "--pool", "implement")["dispatch"]])
        self.assertIn("없다", self.refused("deps", "C", "--set", "NOPE"))
        self.ok("deps", "B", "--set", "A")
        self.assertIn("순환", self.refused("deps", "A", "--set", "B"))
        self.assertEqual(self.state("A")["deps"], [])  # 거부되면 그대로

    def test_refuse_after_work_started(self):
        self.add("A")
        self.add("B", paths="b/")
        self.ok("start", "A", "--pool", "implement", "--agent", "i")
        self.assertIn("IMPLEMENTING", self.refused("deps", "A", "--set", "B"))

    def test_keeps_preview_approval_and_cancel_guard(self):
        shas = self.preview_ready()
        self.ok("approve", "UI", "--version", "1", "--sha", shas[0][:12])
        self.add("API", paths="api/")
        self.ok("deps", "UI", "--set", "API")
        ui = self.state("UI")
        self.assertEqual((ui["deps"], ui["preview"]["approved"]), (["API"], 1))  # 승인은 그대로
        self.assertIn("승인된 미리보기", self.refused("cancel", "UI", "--reason", "다시 등록"))
        self.assertEqual(self.ok("cancel", "UI", "--reason", "범위 제외", "--force")["state"], "CANCELLED")


class TestCleanupDryRun(ModsCase):
    """e2e2: 자동 모드가 대상이 안 보이는 cleanup을 거부했다. 먼저 지울 목록만 보여 줄 수 있어야 한다."""

    def test_dry_run_lists_targets_without_removing(self):
        wa = self.ready_to_merge("A", {"src/a.py": "A = 1\n"}, paths="src/a.py")
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))
        plan = self.ok("cleanup", "--dry-run")
        self.assertEqual(plan["A"]["cleaned"], False)
        self.assertTrue(os.path.samefile(plan["A"]["would_remove"]["worktree"], wa))  # Windows 짧은 이름(RUNNER~1)과 긴 이름을 같게 본다
        self.assertIn("task-A", plan["A"]["would_remove"]["branches"])
        self.assertTrue(wa.is_dir())  # 아무것도 지우지 않는다
        self.assertNotEqual(self.repo.git("branch", "--list", "task-A"), "")
        self.assertFalse(self.state("A")["cleaned"])
        self.assertEqual(self.ok("cleanup")["A"], {"cleaned": True})  # 그다음 실제 정리
        self.assertFalse(wa.exists())

    def test_closed_task_without_commit_does_not_crash(self):
        """e2e4: 문서만 남기고 닫은 작업(head 없음)이 있으면 인자 없는 cleanup이 traceback으로 멈췄다."""
        note = self.repo.path / "notes" / "ENV.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("# 결과\n", encoding="utf-8")
        self.add("ENV", profile="research", paths="docs/env.md")
        self.ok("start", "ENV", "--pool", "research", "--agent", "r")
        self.ok("done", "ENV", "--close", "--notes", "notes/ENV.md")
        self.assertEqual(self.ok("cleanup", "--dry-run")["ENV"]["would_remove"], {"worktree": None, "branches": []})
        self.assertEqual(self.ok("cleanup")["ENV"], {"cleaned": True})
        self.assertTrue(self.state("ENV")["cleaned"])


    def test_unowned_agent_worktree_is_reported_not_removed(self):
        """e2e10: 격리 worktree로 띄운 verifier가 검사 파일을 남겼는데, 작업에 묶이지 않아 cleanup이 보지 못했다.
        지우지 않고(커밋 안 된 파일이 있을 수 있다) 목록으로 알린다."""
        stray = self.repo.path / ".claude/worktrees/agent-stray"
        self.repo.git("worktree", "add", "-q", "-b", "worktree-agent-stray", str(stray), "integration")
        (stray / "test_run.js").write_text("// 검사용\n", encoding="utf-8")
        for args in (("cleanup", "--dry-run"), ("cleanup",)):
            with self.subTest(args=args):
                found = self.ok(*args)["_unowned_worktrees"]
                self.assertEqual([(Path(x["worktree"]).name, x["branch"], x["dirty"]) for x in found],
                                 [("agent-stray", "worktree-agent-stray", True)])
                self.assertTrue((stray / "test_run.js").is_file())  # 지우지 않는다

    def test_old_branch_checked_out_in_old_worktree_is_cleaned(self):
        """e2e6 E6-3·E6-9: 재작업을 새 worktree에서 제출하면 옛 브랜치가 옛 worktree에 남아 branch -d가 실패했고,
        cleanup 전체가 멈춰 cleaned가 false로 남았다. 본 체크아웃의 .asterbraid-tmp/<ID>도 남았다."""
        self.add("A", paths="src/a.py")
        self.ok("start", "A", "--pool", "implement", "--agent", "impl")
        w1 = self.worktree("A", {"src/a.py": "A = 1\n"})
        self.ok("submit", "A", cwd=w1)
        self.ok("fail", "A", "--reason", "다시")
        self.ok("start", "A", "--pool", "implement", "--agent", "impl")
        w2 = self.tmp / "wt-A2"
        self.repo.git("worktree", "add", "-q", "-b", "task-A2", str(w2), "task-A")
        self.commit(w2, {"src/a.py": "A = 2\n"}, "A2")
        self.assertEqual(self.repo.run("verify.py", args=("--target", str(w2))).returncode, 0)
        self.ok("submit", "A", cwd=w2)
        self.ok("start", "A", "--pool", "verify", "--agent", "v1")
        self.ok("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", self.repo.git("rev-parse", "HEAD", cwd=w2))
        r = self.integrate("A")
        self.assertEqual(r[:2], (0, "MERGED"), r)
        tmp = Path(self.ok("notes-dir", "A")["notes_dir"])
        (tmp / "check.py").write_text("print(1)\n", encoding="utf-8")
        plan = self.ok("cleanup", "--dry-run")["A"]["would_remove"]
        self.assertEqual(sorted(plan["branches"]), ["task-A", "task-A2"])
        self.assertEqual(len(plan["old_worktrees"]), 1)
        self.assertEqual(self.ok("cleanup")["A"], {"cleaned": True})
        self.assertFalse(w1.exists() or w2.exists() or tmp.exists())
        self.assertEqual(self.repo.git("branch", "--list", "task-A*"), "")
        self.assertTrue(self.state("A")["cleaned"])

class TestApprovalRecovery(ModsCase):
    def test_revise_auto_approval_in_any_mode(self):
        for mode in ("all", "away", "direct"):
            tid = mode.upper()
            self.preview_ready(tid)
            self.ok("decision-policy", "all")
            self.ok("approve", tid, "--by", "manager")
            self.ok("decision-policy", mode)
            result = self.ok("revise", tid, "--version", "1", "--feedback", "larger heading")
            self.assertEqual(result["state"], "PENDING")
            self.assertIsNone(result["preview"]["approved"])
            self.assertEqual(len(result["preview"]["versions"]), 1)
            self.assertFalse(any(e["key"] == tid and e["reviewed"] is None for e in self.snapshot()["away_log"]))

    def test_revision_after_start_preserves_state_and_surfaces_followup(self):
        self.preview_ready()
        self.ok("decision-policy", "all")
        self.ok("approve", "UI", "--by", "manager")
        self.ok("start", "UI", "--pool", "implement", "--agent", "impl")
        result = self.ok("revise", "UI", "--version", "1", "--feedback", "larger heading")
        self.assertEqual(result["state"], "IMPLEMENTING")
        self.assertEqual(result["preview"]["approved"], 1)
        self.assertIn("larger heading", str(self.ok("next", "--pool", "implement")["attention"]))

    def test_all_attention_tells_manager_to_adopt_before_asking(self):
        self.ok("decision-policy", "all")
        self.ok("decide", "add", "D-1", "--kind", "ui", "--option", "A: a", "--option", "B: b",
                "--pros", "A: p", "--cons", "B: c", "--recommend", "A", "--why", "simple", "--ask-user")
        self.assertIn("decide adopt D-1", str(self.ok("next", "--pool", "implement")["attention"]))

    def test_recover_does_not_remove_worktree_under_integration_lock(self):
        root = self.repo.path
        wt = root / ".claude/worktrees/_integrate-A-123"
        self.repo.git("worktree", "add", "--detach", str(wt), "integration")
        lock = root / ".git/claude-auto/integrate.lock"
        lock.write_text(f"{os.getpid()} live", encoding="utf-8")
        os.utime(str(lock), (1, 1))  # mtime alone does not prove the owner exited
        result = self.ok("recover")
        self.assertTrue(wt.is_dir())
        self.assertTrue(result["warnings"])

    def test_recover_reports_locked_registration_even_without_directory(self):
        root = self.repo.path
        wt = root / ".claude/worktrees/_integrate-A-123"
        self.repo.git("worktree", "add", "--detach", str(wt), "integration")
        self.repo.git("worktree", "lock", str(wt))
        wt.rename(self.tmp / "moved-test-worktree")
        result = self.ok("recover")
        self.assertEqual(result["actions"], [])
        self.assertIn(wt.name, " ".join(result["warnings"]))


class TestAwayMode(ModsCase):
    """4-5: 밤새 맡길 때 사용자가 미리 위임한 범위(화면·방향 결정, 원하면 미리보기)만 추천안으로 정한다."""

    def decide(self, did="D-1", kind="ux", tasks="UI", recommend="A"):
        args = ["decide", "add", "--id", did, "--title", "레이아웃", "--question", "어느 안?", "--tasks", tasks,
                "--option", "A: 카드", "--option", "B: 표", "--pros", "A: 한눈에", "--cons", "B: 좁은 화면",
                "--kind", kind, "--why", "모바일 비중"]
        if recommend:
            args += ["--recommend", recommend]
        return self.ok(*args)

    def test_adopt_only_while_away_and_for_delegated_kinds(self):
        self.add("UI", paths="ui/")
        self.decide()
        self.assertIn("자리 비움", self.refused("decide", "adopt", "D-1"))
        self.ok("away")
        self.assertEqual(self.snapshot()["away"]["previews"], False)
        d = self.ok("decide", "adopt", "D-1")
        self.assertEqual((d["state"], d["choice"], d["by"]), ("ANSWERED", "A", "away"))
        for kind in ("dependency", "breaking", "environment", "data", "limit", "other"):
            with self.subTest(kind=kind):
                self.decide(f"D-{kind}", kind=kind)
                self.assertIn("위임", self.refused("decide", "adopt", f"D-{kind}"))
        self.decide("D-none", recommend="")
        self.assertIn("추천", self.refused("decide", "adopt", "D-none"))
        self.assertIn("adopt", self.refused("decide", "answer", "D-none", "--choice", "A", "--by", "away"))

    def test_preview_auto_approval_needs_previews_flag(self):
        self.preview_ready()
        self.assertIn("자리 비움", self.refused("approve", "UI", "--by", "away"))
        self.ok("away")
        self.assertIn("--previews", self.refused("approve", "UI", "--by", "away"))
        self.ok("away", "--previews")
        self.assertEqual(self.ok("approve", "UI", "--by", "away")["state"], "READY")
        self.assertEqual(self.state("UI")["preview"]["approval"]["by"], "away")

    def test_back_lists_what_was_decided_and_user_can_keep_or_redo(self):
        self.preview_ready()
        self.add("API", paths="api/")
        self.decide("D-1")
        self.decide("D-2", tasks="API")
        self.ok("away", "--previews")
        self.ok("decide", "adopt", "D-1")
        self.ok("decide", "adopt", "D-2")
        self.ok("approve", "UI", "--by", "away")
        back = self.ok("back")
        self.assertEqual(sorted(x["key"] for x in back["auto"]), ["D-1", "D-2", "UI"])
        snap = self.snapshot()
        self.assertIsNone(snap["away"])
        self.assertEqual(len([x for x in snap["away_log"] if x["reviewed"] is None]), 3)
        self.ok("away-review", "D-1", "--keep")
        out = self.ok("away-review", "D-2", "--redo")
        self.assertEqual(out["reopened"], "D-2-r1")
        new = next(x for x in self.snapshot()["decisions"] if x["id"] == "D-2-r1")
        self.assertEqual((new["state"], new["tasks"], [o["key"] for o in new["options"]]), ("OPEN", ["API"], ["A", "B"]))
        # Silo D-26-r1: 다시 정할 때 원래 추천 이유를 버려 무엇을 근거로 고를지 알 수 없었다
        self.assertTrue(new["why"].startswith("모바일 비중"), new["why"])
        self.assertIn("자리 비운 동안", new["why"])
        self.assertIn("D-2-r1", self.refused("start", "API", "--pool", "implement", "--agent", "i"))
        self.assertIn("미리보기", self.refused("away-review", "UI", "--redo"))
        self.ok("away-review", "UI", "--keep")
        self.assertIn("이미", self.refused("away-review", "D-1", "--keep"))
        self.assertEqual([x for x in self.snapshot()["away_log"] if x["reviewed"] is None], [])


class TestDecisionPolicy(ModsCase):
    def decide(self, did="D-1", kind="data", recommend="A", ask_user=False):
        args = ["decide", "add", did, "--kind", kind, "--option", "A: recommended",
                "--option", "B: alternative", "--pros", "A: simple", "--cons", "B: slower",
                "--why", "recorded rationale", "--evidence", "design.md"]
        if recommend:
            args += ["--recommend", recommend]
        if ask_user:
            args += ["--ask-user"]
        return self.ok(*args)

    def test_default_direct_and_legacy_away_remain_distinct(self):
        self.assertEqual(self.snapshot()["decision_policy"], "direct")
        self.ok("away", "--previews")
        self.assertEqual(self.snapshot()["decision_policy"], "away")
        self.ok("decision-policy", "direct")
        self.assertEqual(self.snapshot()["decision_policy"], "direct")
        self.assertIsNone(self.snapshot()["away"])
        self.decide(kind="ux")
        self.assertIn("자리 비움", self.refused("decide", "adopt", "D-1"))

    def test_full_policy_adopts_every_kind_including_ask_user_with_provenance(self):
        self.ok("decision-policy", "all", "--reason", "explicit user delegation")
        for kind in ("ui", "ux", "architecture", "data", "breaking", "dependency", "requirements",
                     "direction", "environment", "limit", "other"):
            with self.subTest(kind=kind):
                did = f"D-{kind}"
                self.decide(did, kind=kind, ask_user=True)
                d = self.ok("decide", "adopt", did)
                self.assertEqual((d["state"], d["choice"], d["by"]), ("ANSWERED", "A", "manager"))
                self.assertEqual(d["delegation"]["policy"], "all")
                self.assertEqual(d["delegation"]["reason"], "explicit user delegation")
                self.assertEqual(d["why"], "recorded rationale")
                entry = self.snapshot()["away_log"][-1]
                self.assertEqual((entry["key"], entry["by"], entry["policy"]), (did, "manager", "all"))
        self.assertIsNone(self.snapshot()["away"])
        self.assertEqual(self.ok("status", "--json")["decision_policy"], "all")
        self.assertEqual(len(self.ok("back")["auto"]), 11)
        self.assertEqual(self.snapshot()["decision_policy"], "direct")

    def test_full_requires_recommendation_and_delegates_previews(self):
        self.ok("decision-policy", "all")
        self.decide(recommend="")
        self.assertIn("추천", self.refused("decide", "adopt", "D-1"))
        self.assertIn("adopt", self.refused("decide", "answer", "D-1", "--choice", "B", "--by", "manager"))
        self.preview_ready()
        self.assertIn("자리 비움", self.refused("approve", "UI", "--by", "away"))
        self.assertEqual(self.ok("approve", "UI", "--by", "manager")["state"], "READY")
        approval = self.state("UI")["preview"]["approval"]
        self.assertEqual(approval["by"], "manager")
        self.assertEqual(approval["delegation"]["policy"], "all")
        self.assertEqual(self.snapshot()["away_log"][-1]["policy"], "all")
        self.ok("decision-policy", "direct")
        self.preview_ready("UI2")
        self.assertIn("위임", self.refused("approve", "UI2", "--by", "manager"))
        self.assertEqual(self.ok("away")["adoptable"], ["ui", "ux", "direction", "architecture", "requirements"])
        self.assertEqual(self.snapshot()["decision_policy"], "away")

    def test_full_decision_can_be_reviewed_and_reopened_after_back(self):
        self.ok("decision-policy", "all")
        self.decide(ask_user=True)
        self.ok("decide", "adopt", "D-1")
        self.ok("back")
        self.assertEqual(self.ok("away-review", "D-1", "--redo")["reopened"], "D-1-r1")
        self.assertIn("자리 비움", self.refused("decide", "adopt", "D-1-r1"))
        reopened = next(d for d in self.snapshot()["decisions"] if d["id"] == "D-1-r1")
        self.assertTrue(reopened["ask_user"])
        self.assertNotIn("delegation", reopened)


class TestSettingsWarning(ModsCase):
    """e2e4 N1: 하네스 settings.json 없이(Hook·push 거부 없이) 끝까지 돌았다. status가 알려야 한다."""

    def test_status_warns_when_harness_hooks_missing(self):
        self.assertNotIn("asterbraid.py check", self.ok("status"))
        (self.repo.path / ".claude/settings.json").write_text('{"permissions": {"allow": []}}', encoding="utf-8")
        self.assertIn("asterbraid.py check", self.ok("status"))
        self.assertTrue(self.ok("status", "--json")["warnings"])


class TestEngineVersion(ModsCase):
    """e2e6 E6-7: update 뒤에도 진행 중 worktree에는 옛 sched가 남아 새 상태 파일을 고칠 수 있었다."""

    def test_older_sched_refuses_state_written_by_newer_one(self):
        self.add("A")
        path = self.repo.path / ".git/claude-auto/state.json"
        st = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(st["engine"], 1)  # 쓴 sched의 엔진 버전을 남긴다
        st["engine"] += 1  # 더 새 sched가 쓴 상태
        path.write_text(json.dumps(st), encoding="utf-8")
        code, out, err = self.sched("status")
        self.assertNotEqual(code, 0)
        self.assertIn("sched sync", out + err)
        self.repo.git("worktree", "add", "-q", "-b", "version-recovery", str(self.tmp / "version-wt"), "integration")
        before = path.read_bytes()
        self.assertEqual(self.ok("sync", "A", cwd=self.tmp / "version-wt")["result"], "CLEAN")
        self.assertEqual(path.read_bytes(), before)  # 복구는 상태를 쓰지 않는다


class TestProjectMap(ModsCase):
    """시작 준비 9: 기존 프로젝트의 지도는 researcher 작업(MAP)으로 만들고 노트와 함께 닫는다."""

    def test_bootstrap_map_command_runs(self):
        skill = (Path(base.__file__).resolve().parent.parent / MODS / ".claude/skills/asterbraid-bootstrap/SKILL.md").read_text(encoding="utf-8")
        cmd = '--id MAP --title "프로젝트 지도" --profile research --risk low --paths docs/asterbraid/research/ --criteria "구조 지도 문서"'
        self.assertIn(cmd, skill)
        self.ok("add", "--id", "MAP", "--title", "프로젝트 지도", "--profile", "research", "--risk", "low",
                "--paths", "docs/asterbraid/research/", "--criteria", "구조 지도 문서")
        self.add("A", paths="src/")
        self.assertEqual([t["id"] for t in self.ok("next", "--pool", "implement")["dispatch"]], ["A"])  # 지도를 기다리지 않는다
        out = self.ok("start", "MAP", "--pool", "research", "--agent", "researcher")
        self.assertRegex(out["output"], r"^docs/asterbraid/research/\d{4}-\d{2}-\d{2}-\d{4}-MAP\.md$")  # e2e6 E6-1
        rel = "docs/asterbraid/research/2026-11-26-0100-MAP.md"
        (self.repo.path / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.repo.path / rel).write_text("색인이다. 판단은 실제 코드로 한다\n", encoding="utf-8")
        self.assertEqual(self.ok("done", "MAP", "--close", "--notes", rel)["state"], "COMPLETED")
        # 같은 작업이 코드 관례 문서도 남기면 next가 두 경로를 함께 준다(지시문에 넣는다)
        nxt = self.ok("next", "--pool", "implement")
        self.assertEqual(nxt["conventions"], None)
        # e2e6 E6-8: update로 관례가 생기기 전 지도만 있는 프로젝트는 관례 문서가 계속 빠졌다. 한 번 만들라고 알린다
        self.assertIn("CONVENTIONS", [x["id"] for x in nxt["attention"]])
        conv = "docs/asterbraid/research/2026-11-26-0100-CONVENTIONS.md"
        (self.repo.path / conv).write_text("관례 색인이다. 형식은 설정 파일을 따른다\n", encoding="utf-8")
        nxt = self.ok("next", "--pool", "implement")
        self.assertEqual((nxt["map"], nxt["conventions"]), (rel, conv))
        self.assertNotIn("CONVENTIONS", [x["id"] for x in nxt["attention"]])

    def test_conventions_rules_reach_the_agents_that_write_code(self):
        claude = Path(base.__file__).resolve().parent.parent / MODS / ".claude"
        text = lambda rel: (claude / rel).read_text(encoding="utf-8")
        self.assertIn("CONVENTIONS.md", text("agents/researcher.md"))
        self.assertIn("CONVENTIONS", text("skills/asterbraid-bootstrap/SKILL.md"))
        for agent in ("implementer", "verifier", "architect"):
            self.assertIn("`conventions`", text(f"agents/{agent}.md"), agent)
        self.assertIn("`conventions`", text("agents/manager.md"))


class TestTaskTiming(ModsCase):
    """4-12: Mod가 완료 작업의 걸린 시간을 보이도록 스냅샷에 첫 배정 시각을 둔다."""

    def test_snapshot_has_first_start(self):
        self.add("A")
        self.assertIsNone(self.task(self.snapshot(), "A")["started"])
        self.ok("start", "A", "--pool", "implement", "--agent", "i")
        first = self.state("A")["history"][-1]["at"]
        self.ok("fail", "A", "--reason", "다시")
        self.ok("start", "A", "--pool", "implement", "--agent", "i")
        self.assertEqual(self.task(self.snapshot(), "A")["started"], first)


class TestDecisionComparison(ModsCase):
    def decision(self, did, kind):
        return self.ok("decide", "add", did, "--kind", kind, "--option", "A: first", "--option", "B: second",
                       "--pros", "A: simple", "--cons", "B: slower")

    def test_attach_to_open_ui_decision_without_approving(self):
        self.decision("D-1", "ui")
        self.repo.write("compare.html", "<h1>A or B</h1>")
        d = self.ok("decide", "attach", "D-1", "--file", "compare.html")
        self.assertEqual((d["state"], d["choice"]), ("OPEN", None))
        href = d["comparison"]["href"]
        self.assertTrue(href.startswith("decision-comparisons/"))
        self.assertEqual(self.snapshot()["decisions"][0]["comparison"]["href"], href)
        dashboard = Path(self.ok("dashboard")["dashboard"])
        self.assertEqual((dashboard.parent / href).read_text(encoding="utf-8"), "<h1>A or B</h1>")
        def embedded():
            page = dashboard.read_text(encoding="utf-8")
            data = page.split('id="auto-data" type="application/json">', 1)[1].split('</script>', 1)[0]
            return json.loads(data)["decisions"][0]["comparison"]

        self.assertEqual(embedded(), {"href": href, "content": "<h1>A or B</h1>"})
        viewer = Path(self.ok("dashboard", "--comparison", "D-1")["dashboard"])
        self.assertEqual(viewer.name, "comparison-view-D-1.html")
        self.assertIn('sandbox="allow-scripts"', viewer.read_text(encoding="utf-8"))
        self.assertIn('srcdoc="&lt;h1&gt;A or B&lt;/h1&gt;"', viewer.read_text(encoding="utf-8"))
        (dashboard.parent / href).write_text("changed", encoding="utf-8")
        self.refused("dashboard", "--comparison", "D-1")
        self.ok("dashboard")
        self.assertNotIn("content", embedded())

    def test_attach_from_linked_worktree(self):
        self.decision("D-1", "ui")
        wt = self.tmp / "comparison-worktree"
        self.repo.git("worktree", "add", "--detach", str(wt), "integration")
        (wt / "compare.html").write_text("<h1>Comparison</h1>", encoding="utf-8")
        d = self.ok("decide", "attach", "D-1", "--file", "compare.html", cwd=wt)
        self.assertEqual(self.snapshot()["decisions"][0]["comparison"], d["comparison"])

    def test_attach_refuses_non_ui_non_html_and_outside_project(self):
        self.decision("D-1", "ui")
        self.decision("D-2", "data")
        self.repo.write("compare.html", "<h1>A or B</h1>")
        self.repo.write("compare.txt", "A or B")
        outside = self.tmp / "outside.html"
        outside.write_text("<p>outside</p>", encoding="utf-8")
        self.refused("decide", "attach", "D-2", "--file", "compare.html")
        self.refused("decide", "attach", "D-1", "--file", "compare.txt")
        self.refused("decide", "attach", "D-1", "--file", str(outside))
        self.assertTrue(all("comparison" not in d for d in self.snapshot()["decisions"]))


class TestPreviewContract(ModsCase):
    def test_approve_checks_version_and_hash(self):
        shas = self.preview_ready(versions=2)
        self.assertIn("일치하지 않는다", self.refused("approve", "UI", "--version", "2", "--sha", shas[0][:12]))
        self.assertIn("8자", self.refused("approve", "UI", "--version", "2", "--sha", shas[1][:4]))
        out = self.ok("approve", "UI", "--version", "2", "--sha", shas[1][:12], "--by", "tui")
        self.assertEqual(out["state"], "READY")
        approval = self.state("UI")["preview"]["approval"]
        self.assertEqual((approval["version"], approval["sha256"], approval["by"]), (2, shas[1], "tui"))
        self.assertEqual(approval["criteria_sha"], hashlib.sha256("테스트 통과".encode()).hexdigest()[:16])

    def test_only_latest_version_can_be_approved(self):
        shas = self.preview_ready(versions=2)  # v1은 수정 요청으로 거절됐다
        self.assertIn("최신", self.refused("approve", "UI", "--version", "1", "--sha", shas[0][:12]))
        self.assertEqual(self.state("UI")["state"], "AWAITING_APPROVAL")

    def test_only_html_previews_are_registered(self):
        self.add("UI", paths="ui/", preview=True)
        self.ok("start", "UI", "--pool", "preview", "--agent", "designer")
        for name in ("x.bat", "x.lnk", "x", "x.html.cmd"):
            with self.subTest(name=name):
                bad = self.tmp / name
                bad.write_text("echo hi", encoding="utf-8")
                self.assertIn(".html", self.refused("preview", "UI", "--file", str(bad)))
        self.assertEqual(self.state("UI")["preview"]["versions"], [])

    def test_tampered_preview_file_cannot_be_approved(self):
        self.preview_ready()
        Path(self.state("UI")["preview"]["versions"][0]["file"]).write_text("<h1>바뀜</h1>", encoding="utf-8")
        self.assertIn("등록 뒤 바뀌었다", self.refused("approve", "UI"))

    def test_revise_on_stale_version_is_refused(self):
        self.preview_ready(versions=2)
        self.assertIn("v2", self.refused("revise", "UI", "--version", "1", "--feedback", "옛 화면"))
        self.assertEqual(self.ok("revise", "UI", "--version", "2", "--feedback", "색")["state"], "PENDING")
        self.assertEqual(self.state("UI")["preview"]["feedback"][-1]["on"], 2)

    def test_dashboard_keeps_file_and_adds_review_tools(self):
        shas = self.preview_ready(versions=2)
        dash = Path(self.ok("dashboard")["dashboard"])
        self.assertEqual(dash.name, "index.html")
        page = dash.read_text(encoding="utf-8")
        for expected in ("Development Preview", "v1 수정", "UI/v1.html", "UI/v2.html", shas[1][:12],
                         "allow-scripts", "--version 2 --sha " + shas[1][:12]):
            self.assertIn(expected, page)
        self.assertNotIn("<script src", page)  # 외부 스크립트 없이 열린다
        self.assertNotIn("__AUTO_DATA__", page)

    def test_dashboard_ui_source_lives_in_claude_folder(self):
        self.add("A")
        template = self.repo.path / ".claude/previewUI/preview.html"
        self.assertIn("__AUTO_DATA__", template.read_text(encoding="utf-8"))
        template.write_text(template.read_text(encoding="utf-8").replace("Development Preview", "고친 화면"),
                            encoding="utf-8")
        self.assertIn("고친 화면", Path(self.ok("dashboard")["dashboard"]).read_text(encoding="utf-8"))

    def test_dashboard_data_cannot_break_out_of_script(self):
        self.ok("add", "--id", "X", "--title", "</script><img src=x onerror=alert(1)>", "--criteria", "c",
                "--paths", "x/")
        page = Path(self.ok("dashboard")["dashboard"]).read_text(encoding="utf-8")
        self.assertNotIn("<img src=x", page)
        self.assertEqual(page.count("</script>"), page.count("<script"))


class TestAnomalies(ModsCase):
    def age(self, tid, state, minutes):
        """테스트용: 상태 파일의 해당 상태 진입 시각을 과거로 옮긴다."""
        path = Path(self.repo.git("rev-parse", "--path-format=absolute", "--git-common-dir")) / "claude-auto/state.json"
        st = json.loads(path.read_text(encoding="utf-8"))
        from datetime import datetime, timedelta
        at = (datetime.now().astimezone() - timedelta(minutes=minutes)).isoformat(timespec="seconds")
        t = st["tasks"][tid]
        t["created"] = min(t["created"], at)
        for h in t["history"]:
            if h["to"] == state:
                h["at"] = at
        path.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")

    def test_long_stage_needs_history_and_is_reported(self):
        for i in range(3):  # 구현 2분짜리 과거 기록 3개
            tid = f"P{i}"
            self.add(tid, paths=f"p{i}/")
            self.ok("start", tid, "--pool", "implement", "--agent", "i")
            self.age(tid, "IMPLEMENTING", 2)
            self.ok("fail", tid, "--reason", "끝")  # IMPLEMENTING 구간을 닫는다
        self.add("SLOW", paths="slow/")
        self.ok("start", "SLOW", "--pool", "implement", "--agent", "i")
        self.age("SLOW", "IMPLEMENTING", 30)
        snap = self.snapshot()
        hit = [a for a in snap["anomalies"] if a["task"] == "SLOW"]
        self.assertEqual((hit[0]["kind"], hit[0]["state"]), ("long-stage", "IMPLEMENTING"))
        self.assertIn("SLOW", self.ok("status"))

    def test_no_warning_without_enough_history(self):
        self.add("A")
        self.ok("start", "A", "--pool", "implement", "--agent", "i")
        self.age("A", "IMPLEMENTING", 120)
        self.assertEqual(self.snapshot()["anomalies"], [])


class TestNotes(ModsCase):
    def test_manager_notes_reach_snapshot(self):
        self.add("A")
        self.ok("note", "--kind", "strategy", "--text", "API 먼저", "--task", "A")
        self.assertIn("모르는 kind", self.refused("note", "--kind", "gossip", "--text", "x"))
        note = self.snapshot()["notes"][-1]
        self.assertEqual((note["kind"], note["text"], note["task"]), ("strategy", "API 먼저", "A"))


class TestSnapshotFailure(ModsCase):
    def test_broken_snapshot_does_not_block_state_writes(self):
        self.add("A")
        path = Path(self.ok("snapshot")["snapshot"])
        path.unlink()
        path.mkdir()  # 스냅샷 자리를 디렉터리로 막아 기록을 실패시킨다
        self.add("B", paths="b/")
        self.assertEqual(sorted(t["id"] for t in self.ok("status", "--json")["tasks"]), ["A", "B"])
        err = json.loads((path.parent / "dashboard.error.json").read_text(encoding="utf-8"))
        self.assertIn("error", err)


class TestLockOwnership(unittest.TestCase):
    """오래돼 남에게 넘어간 잠금을 원래 주인이 끝나며 지우면 안 된다(리뷰 P2)."""

    def test_release_keeps_lock_taken_over_by_another_process(self):
        import tempfile
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / MODS / ".claude/hooks"))
        try:
            import sched_store
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.lock"
            lock = sched_store.FileLock(path, timeout=1, stale=60)
            lock.acquire()
            path.write_text("99999 other", encoding="utf-8")  # stale로 치워지고 다른 프로세스가 잡았다
            lock.release()
            self.assertEqual(path.read_text(encoding="utf-8"), "99999 other")
            path.unlink()
            with sched_store.FileLock(path, timeout=1, stale=60):
                self.assertTrue(path.exists())
            self.assertFalse(path.exists())  # 내 잠금은 지운다


class TestModManifest(unittest.TestCase):
    """Mod 파일끼리의 약속. Mod 자체 동작은 `claude plugin test`가 검사한다."""
    MOD = Path(base.__file__).resolve().parent.parent / MODS / ".claude/skills/asterbraid-dashboard"

    def test_settings_enable_the_mod_by_its_manifest_name(self):
        name = json.loads((self.MOD / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["name"]
        settings = json.loads((self.MOD.parent.parent / "settings.json").read_text(encoding="utf-8"))
        self.assertIs(settings["enabledPlugins"].get(f"{name}@skills-dir"), True)
        hooks = json.loads((self.MOD / "hooks/hooks.json").read_text(encoding="utf-8"))
        for module in hooks["modules"]:
            self.assertTrue((self.MOD / "hooks" / module).is_file(), module)

    def test_every_user_option_is_read(self):
        options = set(json.loads((self.MOD / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["userConfig"])
        core = (self.MOD / "hooks/core.ts").read_text(encoding="utf-8")
        parse = core[core.index("export const parseConfig"):]
        self.assertEqual(options, set(re.findall(r"\bo\.(\w+)", parse)))


class TestAgentSkills(unittest.TestCase):
    """에이전트가 미리 불러오는 스킬은 템플릿 안에 있어야 한다(없으면 에이전트가 읽었다고 착각한다)."""
    CLAUDE = Path(base.__file__).resolve().parent.parent / MODS / ".claude"

    def frontmatter(self, path):
        text = path.read_text(encoding="utf-8")
        return text.split("---", 2)[1]

    def test_preloaded_skills_exist_and_agents_can_call_skill(self):
        seen = {}
        for agent in sorted((self.CLAUDE / "agents").glob("*.md")):
            fm = self.frontmatter(agent)
            skills = re.findall(r"^\s+-\s+([\w-]+)\s*$", fm.split("skills:", 1)[1], re.M) if "skills:" in fm else []
            for name in skills:
                skill = self.CLAUDE / "skills" / name / "SKILL.md"
                self.assertTrue(skill.is_file(), f"{agent.name}: {name}")
                self.assertIn(f"name: {name}", self.frontmatter(skill))
                self.assertIn("Skill", re.search(r"^tools:(.*)$", fm, re.M).group(1), agent.name)
            seen[agent.stem] = skills
        self.assertEqual(seen["architect"], ["architecture-design"])
        self.assertEqual(seen["designer"], ["preview-workflow"])

    def test_every_agent_can_call_skill(self):
        """사용자가 설치한 스킬(playwright-cli 등)을 어느 역할이든 쓸 수 있어야 한다."""
        agents = sorted((self.CLAUDE / "agents").glob("*.md"))
        self.assertEqual(len(agents), 7)
        for agent in agents:
            tools = re.search(r"^tools:(.*)$", self.frontmatter(agent), re.M).group(1)
            self.assertIn("Skill", [t.strip() for t in tools.split(",")], agent.name)

    def test_ai_docs_folder_is_committed_and_skips_tests(self):
        """AI 문서는 docs/asterbraid/에 커밋하고(worktree에서 보이게), 문서만 바뀌면 테스트를 돌리지 않는다."""
        root = self.CLAUDE.parent
        rules = (self.CLAUDE / "asterbraid.md").read_text(encoding="utf-8")  # 하네스 규칙(CLAUDE.md가 가져온다)
        self.assertIn("@.claude/asterbraid.md", (root / "CLAUDE.md").read_text(encoding="utf-8"))
        for folder in ("requirements/", "research/", "design/", "reports/"):
            self.assertIn(f"`{folder}`", rules)
        for agent, folder in (("manager", "requirements/"), ("researcher", "research/"), ("architect", "design/")):
            self.assertIn(f"docs/asterbraid/{folder}", (self.CLAUDE / "agents" / f"{agent}.md").read_text(encoding="utf-8"), agent)
        cfg = json.loads((self.CLAUDE / "hooks/verify.config.json").read_text(encoding="utf-8"))
        self.assertTrue(any("docs/asterbraid/x.md".startswith(p) for p in cfg["ignored_prefixes"]))
        gitignore = root / ".gitignore"
        self.assertFalse(gitignore.exists() and "docs" in gitignore.read_text(encoding="utf-8"))

    def test_skill_references_resolve(self):
        for skill in (self.CLAUDE / "skills").glob("*/SKILL.md"):
            text = skill.read_text(encoding="utf-8")
            for ref in re.findall(r"`(references/[\w./-]+)`", text):
                self.assertTrue((skill.parent / ref).is_file(), f"{skill.parent.name}: {ref}")


class TestBootstrap(unittest.TestCase):
    """manager의 '시작 준비' 절차가 프로그램과 맞는지: 템플릿 + 설계 문서만 있는 저장소에서 시작한다."""
    TEMPLATE = Path(base.__file__).resolve().parent.parent / MODS

    def bootstrap_text(self):
        """시작 준비 절차는 asterbraid-bootstrap 스킬에 있고, manager.md는 그 스킬을 가리킨다."""
        manager = (self.TEMPLATE / ".claude/agents/manager.md").read_text(encoding="utf-8")
        self.assertIn("asterbraid-bootstrap", manager)
        self.assertIn("Skill", manager.split("---", 2)[1])
        return (self.TEMPLATE / ".claude/skills/asterbraid-bootstrap/SKILL.md").read_text(encoding="utf-8")

    def test_fresh_repo_with_only_template_reaches_init(self):
        import shutil
        import tempfile
        from helpers import rmtree
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(rmtree, tmp)
        repo = tmp / "새 프로젝트"
        repo.mkdir()
        git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, encoding="utf-8")
        sched = lambda *a: subprocess.run([sys.executable, str(repo / ".claude/hooks/sched.py"), *a], cwd=str(repo),
                                          capture_output=True, text=True, encoding="utf-8")
        git("init", "-q", "-b", "main")
        git("config", "user.email", "t@e")
        git("config", "user.name", "t")
        shutil.copytree(self.TEMPLATE / ".claude", repo / ".claude")
        shutil.copy(self.TEMPLATE / "CLAUDE.md", repo / "CLAUDE.md")
        (repo / "docs").mkdir()
        (repo / "docs/design.md").write_text("# 설계\n", encoding="utf-8")
        self.assertEqual(sched("status").returncode, 0)  # 커밋이 없어도 상태를 본다
        self.assertEqual(sched("snapshot").returncode, 0)  # Mod가 시작 준비 전에 빈 화면을 그린다
        self.assertEqual(sched("away", "--previews").returncode, 0)  # 시작 준비 전에도 자리 비움을 켤 수 있다
        self.assertIn("TODO", (repo / "CLAUDE.md").read_text(encoding="utf-8"))  # manager가 준비가 필요하다고 판단하는 근거
        self.assertNotEqual(sched("init").returncode, 0)  # main은 통합 브랜치가 될 수 없다
        # 지침 순서: 커밋하기 전에 integration으로 바꾼다(main에는 커밋하지 않는다)
        self.assertEqual(git("switch", "-qc", "integration").returncode, 0)
        git("add", "-A")
        self.assertEqual(git("commit", "-qm", "chore: 하네스 시작 준비").returncode, 0)
        self.assertNotEqual(git("rev-parse", "--verify", "-q", "main").returncode, 0)  # main은 비어 있다
        r = sched("init")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("자리 비움", sched("status").stdout)  # init이 자리 비움을 지우지 않는다
        self.assertEqual(json.loads(r.stdout)["integration_branch"], "integration")
        manager = self.bootstrap_text()
        self.assertLess(manager.index("커밋하기 전에** `git switch -c integration`"), manager.index("커밋한다(`chore: 하네스 시작 준비`)"))

    def test_gitignore_lines_cover_paths_the_harness_creates(self):
        manager = self.bootstrap_text()
        integrate = (self.TEMPLATE / ".claude/hooks/integrate.py").read_text(encoding="utf-8")
        self.assertIn('root / ".claude" / "worktrees"', integrate)
        for line in (".claude/worktrees/", ".claude/settings.local.json"):
            self.assertIn(f"`{line}`", manager)

    def test_every_verify_config_key_is_explained_to_manager(self):
        manager = self.bootstrap_text()
        keys = set(json.loads((self.TEMPLATE / ".claude/hooks/verify.config.json").read_text(encoding="utf-8"))) - {"_comment"}
        self.assertEqual(sorted(k for k in keys if f"`{k}`" not in manager), [])


class TestInstaller(unittest.TestCase):
    """N10: 사용자가 실행하는 설치·업데이트 프로그램. 에이전트가 자기 권한 설정을 고치지 않게 한다(e2e4 N1)."""
    TEMPLATE = Path(base.__file__).resolve().parent.parent / MODS

    def setUp(self):
        import tempfile
        from helpers import rmtree
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(rmtree, self.tmp)
        self.target = self.tmp / "프로젝트"
        self.target.mkdir()

    def run_tool(self, *args, template=None):
        script = (template or self.TEMPLATE) / "asterbraid.py"
        return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, encoding="utf-8",
                              stdin=subprocess.DEVNULL)  # 터미널이 아니면 묻지 않는다

    def ok(self, *args, **kw):
        r = self.run_tool(*args, **kw)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def settings(self):
        return json.loads((self.target / ".claude/settings.json").read_text(encoding="utf-8"))

    def test_fresh_install_dry_run_then_apply_then_check(self):
        plan = self.ok("install", str(self.target))
        self.assertIn("--yes", plan)  # 물을 수 없으면 보여 주기만 하고 방법을 알린다
        self.assertNotIn("적용할까", plan)
        self.assertEqual(list(self.target.iterdir()), [])  # 미리보기만
        self.assertIn("세션을 다시", self.ok("install", str(self.target), "--yes"))
        for rel in (".claude/agents/manager.md", ".claude/hooks/sched.py", ".claude/asterbraid.md",
                    ".claude/skills/asterbraid-dashboard/.claude-plugin/plugin.json", ".claude/hooks/verify.config.json",
                    "CLAUDE.md", ".claude/asterbraid.lock.json"):
            self.assertTrue((self.target / rel).is_file(), rel)
        self.assertEqual(self.settings(), json.loads((self.TEMPLATE / ".claude/settings.json").read_text(encoding="utf-8")))
        self.assertIn(".playwright-cli/", (self.target / ".gitignore").read_text(encoding="utf-8"))
        self.ok("check", str(self.target))
        self.assertIn("update", self.run_tool("install", str(self.target)).stderr)  # 두 번 설치하지 않는다

    def test_existing_project_keeps_its_files_and_merges_settings(self):
        (self.target / "CLAUDE.md").write_text("# 내 프로젝트\n\n- 내 규칙\n", encoding="utf-8")
        (self.target / ".gitignore").write_text("node_modules/\n.claude/worktrees/", encoding="utf-8")
        (self.target / ".claude/agents").mkdir(parents=True)
        (self.target / ".claude/agents/manager.md").write_text("내 manager\n", encoding="utf-8")
        mine = {"permissions": {"allow": ["Bash(npm test)"], "deny": ["Read(secret/**)"]},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo hi"}]}]}, "env": {"X": "1"}}
        (self.target / ".claude/settings.json").write_text(json.dumps(mine), encoding="utf-8")
        self.ok("install", str(self.target), "--apply")
        claude = (self.target / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(claude.startswith("# 내 프로젝트\n\n- 내 규칙\n"))
        self.assertEqual(claude.count("@.claude/asterbraid.md"), 1)
        self.assertEqual((self.target / ".claude/agents/manager.md").read_text(encoding="utf-8"), "내 manager\n")
        s = self.settings()
        self.assertEqual(s["permissions"]["allow"][0], "Bash(npm test)")
        self.assertIn("Bash(git push *)", s["permissions"]["deny"])
        self.assertIn("Read(secret/**)", s["permissions"]["deny"])
        self.assertEqual(len(s["hooks"]["Stop"]), 2)
        self.assertEqual(s["env"]["X"], "1")
        lines = (self.target / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines.count(".claude/worktrees/"), 1)
        self.assertIn(".claude/settings.local.json", lines)
        r = self.run_tool("check", str(self.target))
        self.assertNotEqual(r.returncode, 0)  # manager.md가 하네스 것이 아니다
        self.assertIn("manager.md", r.stdout)
        # 다시 돌려도 아무것도 늘지 않는다
        before = {p: p.read_bytes() for p in self.target.rglob("*") if p.is_file()}
        self.ok("update", str(self.target), "--apply")
        self.assertEqual({p: p.read_bytes() for p in self.target.rglob("*") if p.is_file()}, before)

    def test_update_keeps_project_hook_timeout_and_folds_duplicates(self):
        """Silo b38fea5·1433d0e: 프로젝트가 verify Hook timeout을 960으로 바꾸자 업데이트마다 300짜리를 또 더해
        응답이 끝날 때마다 검증이 세 번 돌았다. 같은 명령의 Hook은 옵션이 달라도 하나로 본다."""
        self.ok("install", str(self.target), "--apply")
        s = self.settings()
        verify = lambda g: "verify.py" in json.dumps(g)
        for event in ("Stop", "SubagentStop"):
            g = next(x for x in s["hooks"][event] if verify(x))
            g["hooks"][0]["timeout"] = 960
            s["hooks"][event].append(json.loads(json.dumps(g)))  # 예전 업데이트가 남긴 중복
        (self.target / ".claude/settings.json").write_text(json.dumps(s), encoding="utf-8")
        r = self.run_tool("check", str(self.target))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("중복", r.stdout)
        out = self.ok("update", str(self.target), "--apply")
        self.assertIn("중복", out)
        s = self.settings()
        for event in ("Stop", "SubagentStop"):
            groups = [x for x in s["hooks"][event] if verify(x)]
            self.assertEqual(len(groups), 1, event)
            self.assertEqual(groups[0]["hooks"][0]["timeout"], 960)  # 프로젝트 값을 지킨다
        self.ok("check", str(self.target))
        before = (self.target / ".claude/settings.json").read_bytes()
        self.ok("update", str(self.target), "--apply")
        self.assertEqual((self.target / ".claude/settings.json").read_bytes(), before)  # 다시 돌려도 늘지 않는다

    def test_ask_rules_only_catch_changes_and_update_drops_retired_ones(self):
        """Silo: `git remote *` ask가 읽기만 하는 `git remote`까지 막아 위임 중 manager가 권한 창에서 멈췄다.
        바꾸는 하위 명령만 묻고, 업데이트는 예전 넓은 규칙을 빼되 프로젝트가 넣은 규칙은 둔다."""
        ask = json.loads((self.TEMPLATE / ".claude/settings.json").read_text(encoding="utf-8"))["permissions"]["ask"]
        self.assertNotIn("Bash(git remote *)", ask)
        allow = json.loads((self.TEMPLATE / ".claude/settings.json").read_text(encoding="utf-8"))["permissions"]["allow"]
        for cmd in ("git remote", "git remote -v"):
            self.assertIn(f"Bash({cmd})", allow)
            self.assertIn(f"PowerShell({cmd})", allow)
        for sub in ("add", "set-url", "remove", "rm", "rename"):
            self.assertIn(f"Bash(git remote {sub} *)", ask)
            self.assertIn(f"PowerShell(git remote {sub} *)", ask)
        self.ok("install", str(self.target), "--apply")
        s = self.settings()
        s["permissions"]["ask"] += ["Bash(git remote *)", "PowerShell(git remote *)", "Bash(rm -rf *)"]
        (self.target / ".claude/settings.json").write_text(json.dumps(s), encoding="utf-8")
        out = self.ok("update", str(self.target), "--apply")
        self.assertIn("Bash(git remote *)", out)
        ask = self.settings()["permissions"]["ask"]
        self.assertNotIn("Bash(git remote *)", ask)
        self.assertNotIn("PowerShell(git remote *)", ask)
        self.assertIn("Bash(rm -rf *)", ask)
        self.assertIn("Bash(git remote add *)", ask)

    def test_update_replaces_only_untouched_harness_files(self):
        import shutil
        tpl = self.tmp / "tpl"
        shutil.copytree(self.TEMPLATE, tpl)
        self.ok("install", str(self.target), "--apply", template=tpl)
        (self.target / ".claude/agents/verifier.md").write_text("내가 고침\n", encoding="utf-8")
        (self.target / ".claude/hooks/verify.config.json").write_text("{}", encoding="utf-8")
        for rel in (".claude/agents/manager.md", ".claude/agents/verifier.md", ".claude/hooks/verify.config.json"):
            with (tpl / rel).open("a", encoding="utf-8") as fh:
                fh.write("\n새 버전\n")
        (tpl / ".claude/agents/researcher.md").unlink()
        plan = self.ok("update", str(self.target), template=tpl)
        self.assertIn("verifier.md", plan)
        out = self.ok("update", str(self.target), "--apply", template=tpl)
        self.assertIn("sched sync", out)  # e2e6 E6-7: 커밋해야 진행 중 worktree가 새 하네스를 받는다
        self.assertTrue((self.target / ".claude/agents/manager.md").read_text(encoding="utf-8").endswith("새 버전\n"))
        self.assertEqual((self.target / ".claude/agents/verifier.md").read_text(encoding="utf-8"), "내가 고침\n")
        self.assertEqual((self.target / ".claude/hooks/verify.config.json").read_text(encoding="utf-8"), "{}")  # 프로젝트 설정
        self.assertFalse((self.target / ".claude/agents/researcher.md").exists())

    def test_update_replace_overwrites_differing_harness_files_with_backup(self):
        """Silo 이전: 다른 템플릿(continuous)이 깔린 프로젝트에 install하면 같은 이름의 하네스 파일 6개가 '확인 필요'로
        남아 옛 manager·integrate와 새 sched가 섞였다. --replace는 그 파일을 백업한 뒤 최신으로 바꾸고, 프로젝트 설정은 그대로 둔다."""
        (self.target / ".claude/agents").mkdir(parents=True)
        (self.target / ".claude/hooks").mkdir(parents=True)
        (self.target / ".claude/agents/manager.md").write_text("옛 manager\n", encoding="utf-8")
        (self.target / ".claude/hooks/verify.config.json").write_text('{"test_command": ["gradlew", "test"]}', encoding="utf-8")
        self.assertIn("확인 필요: .claude/agents/manager.md", self.ok("install", str(self.target), "--yes"))
        self.assertEqual((self.target / ".claude/agents/manager.md").read_text(encoding="utf-8"), "옛 manager\n")
        plan = self.ok("update", str(self.target), "--replace")
        self.assertIn("바꿈: .claude/agents/manager.md", plan)
        self.assertNotIn("verify.config.json", plan)  # 프로젝트 설정은 --replace 대상이 아니다
        self.ok("update", str(self.target), "--replace", "--yes")
        new = (self.TEMPLATE / ".claude/agents/manager.md").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual((self.target / ".claude/agents/manager.md").read_bytes().replace(b"\r\n", b"\n"), new)
        self.assertEqual((self.target / ".claude/hooks/verify.config.json").read_text(encoding="utf-8"), '{"test_command": ["gradlew", "test"]}')
        self.ok("check", str(self.target))
        backups = sorted((self.target / ".claude/asterbraid.backup").iterdir())
        self.assertEqual((backups[-1] / ".claude/agents/manager.md").read_text(encoding="utf-8"), "옛 manager\n")
        self.assertNotIn("확인 필요", self.ok("update", str(self.target)))  # 이후 update는 평소처럼
        self.ok("rollback", str(self.target), "--yes")  # 되돌리면 옛 파일이 돌아온다
        self.assertEqual((self.target / ".claude/agents/manager.md").read_text(encoding="utf-8"), "옛 manager\n")

    def test_update_accepts_lock_written_with_crlf_hashes(self):
        """e2e9: 9e15a71 이전 설치 프로그램은 Windows 템플릿 체크아웃(CRLF)의 원본 바이트로 해시를 기록했다.
        줄바꿈을 무시하는 해시로 바꾼 뒤 그 기록이 하나도 맞지 않아, 손대지 않은 파일 13개가 '확인 필요'로 남았다."""
        import hashlib
        import shutil
        tpl = self.tmp / "tpl"
        shutil.copytree(self.TEMPLATE, tpl)
        self.ok("install", str(self.target), "--apply", template=tpl)
        lock_path = self.target / ".claude/asterbraid.lock.json"
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        for rel in lock["files"]:  # 예전 Windows 설치본: 파일도 CRLF, 기록도 CRLF 원본 해시
            p = self.target / rel
            crlf = p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            p.write_bytes(crlf)
            lock["files"][rel] = hashlib.sha256(crlf).hexdigest()
        lock_path.write_text(json.dumps(lock), encoding="utf-8")
        with (tpl / ".claude/agents/manager.md").open("a", encoding="utf-8") as fh:
            fh.write("\n새 버전\n")
        (tpl / ".claude/agents/researcher.md").unlink()
        plan = self.ok("update", str(self.target), template=tpl)
        self.assertNotIn("확인 필요", plan)  # 손대지 않은 파일을 사용자가 고친 것으로 보지 않는다
        self.ok("update", str(self.target), "--apply", template=tpl)
        self.assertTrue((self.target / ".claude/agents/manager.md").read_text(encoding="utf-8").endswith("새 버전\n"))
        self.assertFalse((self.target / ".claude/agents/researcher.md").exists())  # 템플릿에서 빠진 파일도 지운다
        self.ok("check", str(self.target), template=tpl)

    def load_tool(self, template=None):
        import importlib.util
        spec = importlib.util.spec_from_file_location("asterbraid_tool", (template or self.TEMPLATE) / "asterbraid.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def snapshot_files(self):
        return {p.relative_to(self.target).as_posix(): p.read_bytes() for p in self.target.rglob("*")
                if p.is_file() and "asterbraid.backup" not in p.parts}

    def test_failed_update_is_rolled_back_and_can_run_again(self):
        """5-20·5-22: 업데이트가 중간에 실패하면 섞인 버전으로 남지 않고 원래대로 돌아간다. 다시 실행하면 끝난다."""
        import shutil
        from unittest import mock
        tpl = self.tmp / "tpl"
        shutil.copytree(self.TEMPLATE, tpl)
        self.ok("install", str(self.target), "--yes", template=tpl)
        for rel in (".claude/agents/manager.md", ".claude/agents/verifier.md", ".claude/hooks/sched.py"):
            with (tpl / rel).open("a", encoding="utf-8") as fh:
                fh.write("\n# 새 버전\n")
        before = self.snapshot_files()
        tool = self.load_tool(tpl)
        acts, lock = tool.plan(self.target, "update")
        real, n = Path.write_bytes, {"k": 0}

        def flaky(path, data):
            n["k"] += 1
            if n["k"] == 2:
                raise PermissionError("다른 프로그램이 파일을 잡고 있다")
            return real(path, data)

        with mock.patch.object(Path, "write_bytes", flaky), self.assertRaises(tool.Refused) as cm:
            tool.apply(self.target, acts, lock)
        self.assertIn("되돌렸다", str(cm.exception))
        self.assertEqual(self.snapshot_files(), before)  # 하나도 바뀌지 않았다
        self.ok("update", str(self.target), "--yes", template=tpl)
        self.assertTrue((self.target / ".claude/hooks/sched.py").read_text(encoding="utf-8").endswith("# 새 버전\n"))

    def test_rollback_restores_previous_version(self):
        import shutil
        tpl = self.tmp / "tpl"
        shutil.copytree(self.TEMPLATE, tpl)
        self.ok("install", str(self.target), "--yes", template=tpl)
        before = self.snapshot_files()
        with (tpl / ".claude/agents/manager.md").open("a", encoding="utf-8") as fh:
            fh.write("\n새 버전\n")
        (tpl / ".claude/skills/asterbraid-procedures/NEW.md").write_text("새 파일\n", encoding="utf-8")
        self.ok("update", str(self.target), "--yes", template=tpl)
        self.assertNotEqual(self.snapshot_files(), before)
        self.assertIn(".claude/asterbraid.backup/", (self.target / ".gitignore").read_text(encoding="utf-8"))
        plan = self.ok("rollback", str(self.target), template=tpl)
        self.assertIn("manager.md", plan)
        self.ok("rollback", str(self.target), "--yes", template=tpl)
        self.assertEqual(self.snapshot_files(), before)

    def test_check_reports_missing_tools_as_warnings(self):
        """4-17: git·uv가 없으면 Hook이 조용히 실패한다. check가 알린다(설치·PATH 변경은 안내만)."""
        self.ok("install", str(self.target), "--yes")
        tool = self.load_tool()
        from unittest import mock
        with mock.patch.object(tool.shutil, "which", lambda name: None):
            warns = tool.tool_warnings()
        self.assertTrue(any("git" in w for w in warns))
        self.assertTrue(any("uv" in w and "PATH" in w for w in warns))

    def test_refuses_template_itself(self):
        self.assertNotEqual(self.run_tool("install", str(self.TEMPLATE)).returncode, 0)
        self.assertNotEqual(self.run_tool("update", str(self.target)).returncode, 0)  # 설치 전


class TestVerifierAssignment(ModsCase):
    """e2e5 E5-2·5-16·E5-6: 한 verifier가 이름을 바꿔 검증 2명을 채웠고, 같은 작업에 verifier가 3명 떴다."""

    def submitted(self, tid="A", **kw):
        self.add(tid, **kw)
        self.ok("start", tid, "--pool", "implement", "--agent", "impl")
        wt = self.worktree(tid, {"src/a.py": "A = 1\n"})
        self.ok("submit", tid, cwd=wt)
        return self.repo.git("rev-parse", "HEAD", cwd=wt)

    def test_only_assigned_verifiers_count(self):
        sha = self.submitted(risk="high", profile="standard")  # verifier 2명
        self.assertEqual(self.ok("next", "--pool", "verify")["dispatch"][0]["verifiers_needed"], 2)
        out = self.ok("start", "A", "--pool", "verify", "--agent", "v1")
        self.assertEqual(out["marker"], "[auto-task id=A pool=verify attempt=1]")
        self.assertEqual(self.ok("next", "--pool", "verify")["dispatch"][0]["verifiers_needed"], 1)  # 배정된 만큼 줄어든다
        self.assertIn("배정", self.refused("evidence", "A", "--verifier", "v2", "--verdict", "PASS", "--sha", sha))
        self.ok("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", sha)
        self.ok("start", "A", "--pool", "verify", "--agent", "v2")
        self.assertIn("이미", self.refused("start", "A", "--pool", "verify", "--agent", "v3"))  # 필요한 수를 넘겨 띄우지 않는다
        self.ok("start", "A", "--pool", "verify", "--agent", "v3", "--replace", "v2")  # 멈춘 verifier는 바꿔 띄운다
        self.assertIn("배정", self.refused("evidence", "A", "--verifier", "v2", "--verdict", "PASS", "--sha", sha))
        self.assertEqual(self.ok("evidence", "A", "--verifier", "v3", "--verdict", "PASS", "--sha", sha)["state"],
                         "READY_TO_MERGE")

    def test_verify_start_needs_verifying_state(self):
        self.add("A")
        self.assertIn("VERIFYING", self.refused("start", "A", "--pool", "verify", "--agent", "v1"))

    def test_resubmit_needs_new_assignment(self):
        sha = self.submitted()
        self.ok("start", "A", "--pool", "verify", "--agent", "v1")
        self.ok("evidence", "A", "--verifier", "v1", "--verdict", "FAIL", "--sha", sha, "--notes", "결함")
        self.ok("start", "A", "--pool", "implement", "--agent", "impl")
        wt = self.tmp / "wt-A"
        self.commit(wt, {"src/a.py": "A = 2\n"}, "fix")
        self.ok("submit", "A", cwd=wt)
        sha2 = self.repo.git("rev-parse", "HEAD", cwd=wt)
        self.assertIn("배정", self.refused("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", sha2))
        self.assertEqual(self.ok("start", "A", "--pool", "verify", "--agent", "v1")["marker"],
                         "[auto-task id=A pool=verify attempt=2]")


class TestStartOnlyFromMain(ModsCase):
    """e2e5 E5-5: RETRY 재개 때 implementer가 worktree에서 직접 `sched start`를 했다. 배정은 manager만 한다."""

    def test_start_from_worktree_is_refused(self):
        self.add("A")
        self.ok("start", "A", "--pool", "implement", "--agent", "impl")
        wt = self.worktree("A", {"src/a.py": "A = 1\n"})
        self.ok("fail", "A", "--reason", "다시")
        self.assertIn("메인 체크아웃", self.refused("start", "A", "--pool", "implement", "--agent", "x", cwd=wt))
        self.ok("start", "A", "--pool", "implement", "--agent", "impl")


class TestDecisionHolds(ModsCase):
    """e2e5 5-1·5-13·E5-8: 사용자가 정한다고 한 저장 방식이 자동 채택됐고, 데이터 결정 때문에 구현까지 멈췄다."""

    def decide(self, did="D-1", tasks="A", kind="architecture", *extra):
        return self.ok("decide", "add", "--id", did, "--title", "저장", "--question", "어디에?", "--tasks", tasks,
                       "--option", "A: 새 테이블", "--option", "B: 기존 표", "--pros", "A: 분리", "--cons", "B: 섞인다",
                       "--kind", kind, "--recommend", "A",
                       "--why", "분리", *extra)

    def test_ask_user_refuses_adopt(self):
        self.add("A")
        self.decide("D-1", "A", "architecture", "--ask-user")
        self.ok("away")
        self.assertIn("사용자", self.refused("decide", "adopt", "D-1"))

    def test_hold_merge_lets_work_start_but_not_merge(self):
        self.ready_to_merge("A")
        self.add("B", paths="b/")
        self.decide("D-2", "A,B", "data", "--hold", "merge")
        self.assertIn("B", [t["id"] for t in self.ok("next", "--pool", "implement")["dispatch"]])  # 구현은 시작한다
        self.ok("start", "B", "--pool", "implement", "--agent", "i2")
        merge = self.ok("next", "--pool", "merge")
        self.assertEqual(merge["dispatch"], [])
        self.assertIn("D-2", merge["waiting"][0]["why"])
        code, status, out = self.integrate("A")
        self.assertEqual((code, status), (2, "REJECTED"))
        self.ok("decide", "answer", "D-2", "--choice", "A")
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))

    def test_hold_value_is_checked_and_shown(self):
        self.add("A")
        self.assertIn("invalid choice", self.refused("decide", "add", "--id", "D-1", "--title", "t", "--question", "q",
                                                     "--option", "A: a", "--option", "B: b", "--tasks", "A", "--hold", "x"))
        self.decide("D-1", "A", "data", "--hold", "merge", "--ask-user")
        d = next(x for x in self.snapshot()["decisions"] if x["id"] == "D-1")
        self.assertEqual((d["hold"], d["ask_user"]), ("merge", True))


class TestNextAttention(ModsCase):
    """e2e5 E5-1: manager가 `next --pool merge`만 491번 불러 RETRY를 65분 동안 몰랐다. 어느 next든 주의할 작업을 보인다."""

    def test_every_next_lists_retry_and_open_decisions(self):
        self.add("A")
        self.ok("start", "A", "--pool", "implement", "--agent", "impl")
        self.ok("fail", "A", "--reason", "verifier FAIL")
        self.add("B", paths="b/")
        self.ok("decide", "add", "--id", "D-1", "--title", "t", "--question", "q", "--tasks", "B",
                "--option", "A: a", "--option", "B: b", "--pros", "A: p", "--cons", "B: c")
        for pool in ("merge", "verify", "research", "implement"):
            with self.subTest(pool=pool):
                att = self.ok("next", "--pool", pool)["attention"]
                self.assertIn({"id": "A", "state": "RETRY", "why": "verifier FAIL"}, att)
                self.assertIn("D-1", " ".join(x["why"] for x in att))


class TestNotesDirInWorktree(ModsCase):
    """e2e5 5-12: worktree implementer가 공유 notes 폴더(worktree 밖)에 Write를 거부당해 작업이 멈췄다."""

    def test_notes_dir_is_inside_the_caller_checkout_and_ignored(self):
        self.add("A")
        self.ok("start", "A", "--pool", "implement", "--agent", "impl")
        wt = self.worktree("A", {"src/a.py": "A = 1\n"})
        d = Path(self.ok("notes-dir", "A", cwd=wt)["notes_dir"])
        self.assertTrue(os.path.samefile(d.parent.parent, wt))
        allow = json.loads((self.repo.path / ".claude/settings.json").read_text(encoding="utf-8"))["permissions"]["allow"]
        self.assertIn("Edit(**/.asterbraid-tmp/**)", allow)  # 밤새 돌 때 쓰기 승인 창에서 멈추지 않게(Edit 규칙은 Write에도 적용)
        (d / "check.py").write_text("print(1)\n", encoding="utf-8")
        self.assertEqual(self.repo.git("status", "--porcelain", cwd=wt), "")  # 커밋 대상이 아니다
        main = Path(self.ok("notes-dir", "A")["notes_dir"])
        self.assertTrue(os.path.samefile(main.parent.parent, self.repo.path))
        self.assertEqual(self.repo.git("status", "--porcelain"), "")


class TestDesignReview(ModsCase):
    """5-19: 큰 설계는 다른 검토자가 PASS해야 구현을 배정한다. 끄거나(off) 매번 묻게(ask) 할 수 있다."""

    def designed(self, tid="A", depth="deep"):
        self.add(tid, risk="low", needs_design=depth)
        self.ok("start", tid, "--pool", "design", "--agent", "architect")
        return self.ok("done", tid, "--notes", f"docs/{tid}.md")

    def test_deep_design_waits_for_review(self):
        self.assertEqual(self.designed()["state"], "PENDING")
        self.assertEqual(self.ok("next", "--pool", "design")["dispatch"], [])  # architect에게 다시 주지 않는다
        rev = self.ok("next", "--pool", "review")["dispatch"]
        self.assertEqual([(t["id"], t["marker"]) for t in rev], [("A", "[auto-task id=A pool=review attempt=1]")])
        self.assertIn("구현을 시작할 수 없다", self.refused("start", "A", "--pool", "implement", "--agent", "i"))
        out = self.ok("design-review", "A", "--verifier", "rv", "--verdict", "FAIL", "--notes", "오류 계약 빠짐")
        self.assertEqual(out["state"], "PENDING")
        self.assertEqual([t["id"] for t in self.ok("next", "--pool", "design")["dispatch"]], ["A"])  # 다시 설계
        self.ok("start", "A", "--pool", "design", "--agent", "architect")
        self.ok("done", "A", "--notes", "docs/A.md")
        self.assertEqual(self.ok("design-review", "A", "--verifier", "rv", "--verdict", "PASS")["state"], "READY")
        self.assertEqual(self.task(self.snapshot(), "A")["design_review"]["verdict"], "PASS")

    def test_standard_design_skips_review_and_off_mode(self):
        self.assertEqual(self.designed("S", "standard")["state"], "READY")
        self.ok("review-mode", "off")
        self.assertEqual(self.designed("B")["state"], "READY")
        self.assertEqual(self.snapshot()["design_review_mode"], "off")

    def test_ask_mode_skip_needs_answered_decision(self):
        self.ok("review-mode", "ask")
        self.assertEqual(self.designed()["state"], "PENDING")
        self.ok("decide", "add", "--id", "D-R", "--title", "설계 검증", "--question", "받을까?", "--tasks", "A",
                "--option", "Y: 받는다", "--option", "N: 건너뛴다", "--pros", "Y: 안전", "--cons", "N: 위험",
                "--kind", "direction", "--recommend", "Y", "--why", "설계 위험")
        self.assertIn("D-R", self.refused("design-review", "A", "--skip", "--decision", "D-R"))
        self.ok("decide", "answer", "D-R", "--choice", "N")
        self.assertEqual(self.ok("design-review", "A", "--skip", "--decision", "D-R")["state"], "READY")
        self.assertIn("invalid choice", self.refused("review-mode", "sometimes"))


class TestHelpEncoding(ModsCase):
    """manager는 `sched -h`로 명령을 본다. Windows 콘솔 인코딩(cp949)으로 나오면 깨진 글자를 읽는다."""

    def test_help_is_utf8(self):
        p = self.script("sched.py", "-h", env={"PYTHONIOENCODING": "cp949"})
        self.assertEqual(p.returncode, 0)
        text = p.stdout.decode("utf-8")
        self.assertIn("설계 검토", text)
        self.assertIn("attention", text)


class TestGitTimeout(ModsCase):
    """5-20: 잠금을 쥔 채 git이 멈추면 120초 뒤 다른 프로세스가 잠금을 치우고 함께 쓴다. git에 시간 제한을 둔다."""

    def test_hung_git_is_refused_not_waited(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("sched_t", self.repo.path / ".claude/hooks/sched.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        seen = {}

        def hung(cmd, **kw):  # git이 멈춘 것처럼: 시간 제한이 넘어오면 그 시간에 끊긴다
            seen.update(kw)
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

        from unittest import mock
        with mock.patch.object(mod.subprocess, "run", hung), self.assertRaises(mod.Refused) as cm:
            mod.run_git(self.repo.path, "status")
        self.assertEqual(seen.get("timeout"), mod.GIT_TIMEOUT_S)
        self.assertLess(mod.GIT_TIMEOUT_S, 120)  # 상태 잠금을 오래된 것으로 볼 시간보다 짧다
        self.assertIn("시간", str(cm.exception))


class TestAgentRules(unittest.TestCase):
    """지침을 줄여도 e2e에서 문제가 됐던 규칙이 빠지지 않게 지킨다(e2e5)."""
    CLAUDE = Path(base.__file__).resolve().parent.parent / MODS / ".claude"

    def text(self, rel):
        return (self.CLAUDE / rel).read_text(encoding="utf-8")

    def test_manager_keeps_core_rules_within_budget(self):
        m = self.text("agents/manager.md")
        for phrase in ("할 일이 없으면 차례를 끝낸다",  # E5-1
                       "백그라운드로 띄우고 차례를 끝내지 않는다",  # Silo: 마지막 e2e를 띄우고 끝내 9시간 멈췄다
                       "새 회차는 그 표부터 읽는다",  # Silo: 남은 일이 보고서·노트·외부 문서에 흩어졌다
                       "판정을 정해 주지 않는다",  # 5-14
                       "`git add .`·`-A` 금지",  # 5-15
                       "팀원에게 시키지 않는다",  # 5-4·E5-5
                       "`attention`", "`--ask-user`", "`--hold merge`", "`TaskStop`",  # E5-1, 5-1, E5-8, 5-6
                       "`start ID --pool verify --agent 이름`", "`next --pool review`",  # E5-2, 5-19
                       "하네스·도구 문제", "asterbraid-procedures", "asterbraid-bootstrap",
                       "산출물: `output` 경로", "옮겨 쓰고 닫는다(우회 아님)",  # e2e6 E6-1·E6-2
                       "COMPLETED·CANCELLED·BLOCKED", "TaskStop이 거부되면",  # e2e6 E6-4
                       "`approve ID --by manager`", "묻지 않는다",  # e2e8: 전체 위임이면 결정·미리보기를 직접 처리
                       "거부되는 명령",  # Silo: 위임 중 `git remote` 권한 창에서 밤새 멈췄다
                       "`block ID`로 슬롯을 비운다"):  # Silo: 다른 작업을 기다리며 끝난 implementer가 슬롯을 쥐었다
            self.assertIn(phrase, m)
        self.assertIn("TaskStop", m.split("---", 2)[1])  # tools에 있어야 쓸 수 있다
        self.assertLessEqual(len(m.splitlines()), 109)
        self.assertLessEqual(len(m.replace("\r\n", "\n").encode("utf-8")) + len(m.splitlines()), 11971)  # CRLF 기준

    def test_shared_rules_within_budget(self):
        """asterbraid.md는 모든 에이전트가 매번 읽는다(2026-11-26 크기가 상한). 늘리려면 다른 줄을 줄인다."""
        r = self.text("asterbraid.md")
        self.assertLessEqual(len(r.splitlines()), 61)
        self.assertLessEqual(len(r.replace("\r\n", "\n").encode("utf-8")) + len(r.splitlines()), 6474)  # CRLF 기준
        for phrase in ("git push는 하지 않는다", "우회하지 않는다", "`sched notes-dir ID`", "하네스 문제로 보고한다",
                       "`decision-policy all`"):  # e2e8: 공통 규칙이 자리 비움만 예외로 두면 전체 위임과 충돌한다
            self.assertIn(phrase, r)

    def test_procedures_skill_has_sections_manager_names(self):
        p = self.text("skills/asterbraid-procedures/SKILL.md")
        for section in ("## 막힘", "## 끝·중간 인계"):
            self.assertIn(section, p)
        self.assertIn("sched cleanup --dry-run", p)
        self.assertIn("`## 남은 일` 표", p)  # Silo: 남은 일이 흩어져 한 곳에서 볼 수 없었다
        self.assertIn("`대체됨`", p)
        self.assertIn("고친 뒤 `sched snapshot`", p)  # 표를 고쳐도 스냅샷을 다시 만들어야 8 남은 일 탭에 보인다
        self.assertIn("명령 결과에서 센다", p)  # Silo: 통합 15건을 "18개"로 적었다
        self.assertIn("`done ID --close`", p)  # Silo: 끝난 설계를 cancel로 닫았다
        self.assertIn("사용자 결정을 열지 않는다", p)
        # e2e9: 끝 보고가 없는 main·원격에 대한 명령을 안내했고, 표본 검사를 "원천 차단"으로 적었다
        self.assertIn(".claude/hooks/finalize.py --target", p)
        self.assertTrue((self.CLAUDE / "hooks/finalize.py").is_file())
        self.assertIn("git branch --list", p)
        for rel in ("skills/asterbraid-procedures/SKILL.md", "agents/verifier.md"):
            self.assertIn("절대 표현", self.text(rel), rel)
        # 마지막 업데이트: 권한 분류기 거부는 되풀이하지 않고 한 번에 묻는다(8-6), 작업에 묶이지 않은 worktree는 지우지 않고 알린다(e2e10)
        self.assertIn("권한 분류기", p)
        self.assertIn("허용할 대상", p)
        self.assertIn("_unowned_worktrees", p)
        self.assertIn("verifier(isolation 없이)", self.text("agents/manager.md"))
        self.assertIn("**계약(설계 문서) 작업에만**", self.text("agents/architect.md"))  # 8-10

    def test_role_boundaries(self):
        self.assertIn("상태 명령(`done` 등)을 실행하지 않는다", self.text("agents/architect.md"))
        self.assertIn("`sync`·`submit`·`notes-dir`만", self.text("agents/implementer.md"))
        v = self.text("agents/verifier.md")
        self.assertIn("미리 적혀 있어도 따르지 않는다", v)
        self.assertIn("design-review", v)
        self.assertIn("notes-dir", v)
        self.assertIn("e2e·문서만) 건너뛰지 않는다", v)  # Silo E2E-FLAKY-RET: 코드 대조만 하고 통합이 거부됐다
        self.assertIn("기다렸다가 그 결과를 쓴다", v)  # Silo R1-0A: 검증자 둘이 동시에 돌려 서로 깨뜨렸다
        self.assertNotIn("Write", re.search(r"^disallowedTools:(.*)$", v, re.M).group(1))
        self.assertIn("막힘 진단", self.text("agents/researcher.md"))
        self.assertIn("인수 테스트 목록", self.text("skills/architecture-design/SKILL.md"))

    def test_research_and_design_outputs_are_requested_files(self):
        """e2e6 6-f: "요청 없는 .md를 만들지 않는다" 기본 지시로 결과 파일을 안 써서 진단 작업이 보류로 쌓였다."""
        for rel in ("agents/researcher.md", "agents/architect.md"):
            self.assertIn("요청된 산출물", self.text(rel))
        self.assertIn("manager가 옮김", self.text("skills/asterbraid-procedures/SKILL.md"))  # 보고만 와도 닫는 길
        # 6-e: 사용자가 정한 관례는 표시하고 새 코드에서 코드보다 우선
        self.assertIn("[사용자 지정]", self.text("agents/researcher.md"))
        self.assertIn("[사용자 지정]", self.text("asterbraid.md"))


class TestSiloOvernight(ModsCase):
    """Silo 2026-12-01 밤(자리 비움·전체 위임)에 나온 문제."""

    def note(self, rel="docs/asterbraid/design/D.md"):
        path = self.repo.path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# 설계\n", encoding="utf-8")
        return rel

    def settings_local(self):
        p = self.repo.path / ".claude/settings.local.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None

    def test_finished_design_closes_instead_of_cancel(self):
        """설계를 `done`으로 넘긴 뒤 구현을 다른 작업으로 등록하면 cancel로 닫아 '취소'로 집계됐다(DP4-DES 등 5개)."""
        self.add("DES", profile="research", paths="docs/asterbraid/design/D.md")
        self.ok("start", "DES", "--pool", "research", "--agent", "r")
        self.ok("done", "DES", "--notes", self.note())
        self.assertEqual(self.state("DES")["state"], "READY")
        self.assertIn("done DES --close", self.refused("cancel", "DES", "--reason", "산출물 완료"))
        self.assertEqual(self.ok("done", "DES", "--close")["state"], "COMPLETED")

    def test_paths_can_grow_while_implementing(self):
        """시험 한 줄 때문에 DP6·DP9를 취소·재등록했다. 겹치지 않으면 넓히기만 허용한다."""
        self.add("A", paths="src/a.py")
        self.add("B", paths="tests/test_b.py")
        self.ok("start", "A", "--pool", "implement", "--agent", "i1")
        self.ok("start", "B", "--pool", "implement", "--agent", "i2")
        self.assertIn("넓히기만", self.refused("paths", "A", "--set", "src/other.py", "--reason", "x"))
        self.assertIn("겹친다", self.refused("paths", "A", "--set", "src/a.py,tests/test_b.py", "--reason", "x"))
        out = self.ok("paths", "A", "--set", "src/a.py,tests/test_a.py", "--reason", "기존 시험 한 줄")
        self.assertEqual(self.state("A")["paths"], ["src/a.py", "tests/test_a.py"])
        self.assertEqual(out["state"], "IMPLEMENTING")

    def test_resubmitting_the_same_commit_keeps_its_evidence(self):
        """통합 시간 초과로 재작업이 됐다가 같은 커밋을 다시 내면 검증을 처음부터 다시 했다."""
        wt = self.ready_to_merge("A")
        self.assertEqual(self.state("A")["state"], "READY_TO_MERGE")
        self.ok("fail", "A", "--reason", "통합 시험 시간 초과")
        self.ok("start", "A", "--pool", "implement", "--agent", "impl")
        self.assertEqual(self.ok("submit", "A", cwd=wt)["state"], "READY_TO_MERGE")

    def test_timeout_change_keeps_evidence(self):
        """verify 시간 한도만 늘렸는데 검증 증거가 '기준 변경'으로 무효가 되어 R1-5 3개를 다시 검증했다."""
        self.ready_to_merge("A")
        self.repo.config(timeout_s=1800, lock_wait_s=60)
        self.repo.git("commit", "-qam", "chore: 시험 한도")
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))

    def test_test_command_change_still_voids_evidence(self):
        self.ready_to_merge("A")
        cfg = json.loads((self.repo.path / ".claude/hooks/verify.config.json").read_text(encoding="utf-8"))
        self.repo.config(test_command=cfg["test_command"] + ["-v"])
        self.repo.git("commit", "-qam", "chore: 시험 명령")
        self.assertEqual(self.integrate("A")[:2], (2, "REJECTED"))

    def test_merged_tree_does_not_rerun_on_main_stop_hook(self):
        """통합이 전체 시험을 통과시킨 트리를 메인 체크아웃 Stop Hook이 응답마다 또 돌려 메모리가 모자랐다."""
        self.ready_to_merge("A")
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))
        self.assertEqual(self.repo.verify().returncode, 0)
        report = self.repo.report()
        self.assertEqual((report["status"], report.get("cached")), ("SKIP", True))

    def test_failed_integration_keeps_test_log(self):
        """임시 worktree를 지우며 실패 로그도 사라져 '2건 실패'의 시험 이름을 알 수 없었다."""
        self.ready_to_merge("A", {"src/flag.py": "ON = True\n"}, paths="src/flag.py")
        self.ready_to_merge("B", {"tests/test_b.py": "import os, unittest\n\nclass B(unittest.TestCase):\n"
                                  "    def test_no_flag(self):\n        self.assertFalse(os.path.exists('src/flag.py'))\n"},
                            paths="tests/test_b.py")
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))
        code, status, out = self.integrate("B")
        self.assertEqual(status, "FAIL")
        log = self.repo.path / ".git/claude-auto/integrate-B.log"
        self.assertTrue(log.is_file(), out)
        self.assertIn("test_no_flag", log.read_text(encoding="utf-8"))
        self.assertIn("integrate-B.log", out)

    def test_attention_when_backlog_table_is_older_than_merges(self):
        """밤새 15건을 통합했는데 INDEX `남은 일` 표는 16:31 그대로였다."""
        index = self.repo.path / "docs/asterbraid/INDEX.md"
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text("# 문서 목록\n\n## 남은 일\n\n| 남은 일 | 종류 | 출처 |\n|---|---|---|\n", encoding="utf-8")
        self.repo.git("add", "docs")
        self.repo.git("commit", "-qm", "docs: index")
        old = time.time() - 3600
        os.utime(index, (old, old))
        for i, tid in enumerate(("A", "B", "C")):
            self.ready_to_merge(tid, {f"src/f{i}.py": "X = 1\n"}, paths=f"src/f{i}.py")
            self.assertEqual(self.integrate(tid)[:2], (0, "MERGED"))
        why = " ".join(a["why"] for a in self.ok("next", "--pool", "implement")["attention"])
        self.assertIn("남은 일", why)
        self.assertIn("3건", why)
        self.assertIn("남은 일", self.ok("status"))
        index.write_text(index.read_text(encoding="utf-8") + "| 새 일 | 후속 | x |\n", encoding="utf-8")
        why = " ".join(a["why"] for a in self.ok("next", "--pool", "implement")["attention"])
        self.assertNotIn("남은 일", why)

    def test_delegation_turns_ask_rules_into_local_deny(self):
        """위임 중 권한 창(ask)은 세션 전체를 멈춘다. 그동안은 같은 규칙을 개인 설정의 deny로 두어 거부만 하게 한다."""
        ask = json.loads((self.repo.path / ".claude/settings.json").read_text(encoding="utf-8"))["permissions"]["ask"]
        local = self.repo.path / ".claude/settings.local.json"
        local.write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"], "deny": [ask[0]]}}), encoding="utf-8")
        out = self.ok("decision-policy", "all")
        self.assertIn("deny", json.dumps(out, ensure_ascii=False))
        deny = self.settings_local()["permissions"]["deny"]
        self.assertEqual(sorted(deny), sorted(set(ask)))
        self.assertEqual(deny.count(ask[0]), 1)
        self.ok("decision-policy", "away")  # 바꿔도 한 번만
        self.assertEqual(sorted(self.settings_local()["permissions"]["deny"]), sorted(set(ask)))
        self.ok("decision-policy", "direct")
        self.assertEqual(self.settings_local(), {"permissions": {"allow": ["Bash(ls)"], "deny": [ask[0]]}})
        self.ok("away")
        self.assertIn(ask[-1], self.settings_local()["permissions"]["deny"])
        self.ok("back")
        self.assertEqual(self.settings_local()["permissions"]["deny"], [ask[0]])

    def test_delegation_guard_keeps_record_when_settings_write_fails(self):
        """복귀 때 settings.local.json 쓰기가 실패해도 넣은 deny의 기록은 남아 다음 복귀가 뺀다(리뷰 P1)."""
        local = self.repo.path / ".claude/settings.local.json"
        self.ok("decision-policy", "all")
        saved = local.read_text(encoding="utf-8")
        local.unlink()
        local.mkdir()  # 파일 자리에 폴더: 쓰기가 실패한다
        self.assertIn("바꾸지 못했다", json.dumps(self.ok("decision-policy", "direct"), ensure_ascii=False))
        local.rmdir()
        local.write_text(saved, encoding="utf-8")
        self.ok("decision-policy", "direct")
        self.assertFalse(local.exists())

    def test_integration_refuses_when_main_checkout_left_branch_during_test(self):
        """통합 시험 도중 메인 체크아웃이 다른 브랜치로 바뀌면 그 브랜치에 fast-forward하지 않는다(리뷰 P1)."""
        self.repo.write("tests/test_switch.py",
                        "import subprocess, unittest\nfrom pathlib import Path\n\n"
                        "class S(unittest.TestCase):\n"
                        "    def test(self):\n"
                        "        if Path.cwd().name.startswith('_integrate-'):  # 통합 시험 중에만 사용자가 main으로 바꾼다\n"
                        "            subprocess.run(['git', '-C', str(Path.cwd().parents[2]), 'switch', '-q', 'main'], check=True)\n")
        self.repo.git("add", "-A")
        self.repo.git("commit", "-qm", "switch test")
        self.repo.git("branch", "-f", "main", "integration")
        main = self.head("main")
        self.ready_to_merge("A")
        code, status, out = self.integrate("A")
        self.assertEqual((code, status), (2, "BLOCKED"), out)
        self.assertEqual(self.head("main"), main)
        self.assertEqual(self.state("A")["state"], "READY_TO_MERGE")

    def test_delegation_guard_cleans_up_file_it_created(self):
        local = self.repo.path / ".claude/settings.local.json"
        self.ok("decision-policy", "all")
        self.assertTrue(local.is_file())
        self.ok("decision-policy", "direct")
        self.assertFalse(local.exists())


class TestCommonCode(ModsCase):
    def test_verify_py_identical_to_autonomous(self):
        root = Path(base.__file__).resolve().parent.parent
        self.assertEqual((root / MODS / ".claude/hooks/verify.py").read_bytes(),
                         (root / "autonomous-parallel-dev/.claude/hooks/verify.py").read_bytes())


class TestModelFileConfig(unittest.TestCase):
    TEMPLATE = TestInstaller.TEMPLATE
    setUp = TestInstaller.setUp
    run_tool = TestInstaller.run_tool
    ok = TestInstaller.ok
    def test_tracked_agent_model_files_and_update(self):
        import shutil
        tpl = self.tmp / "tpl"
        shutil.copytree(self.TEMPLATE, tpl)
        self.ok("install", str(self.target), "--yes", template=tpl)
        def git(*args):
            return subprocess.run(["git", "-C", str(self.target), *args], capture_output=True, text=True, encoding="utf-8", check=True).stdout
        git("init")
        git("config", "user.name", "Test")
        git("config", "user.email", "test@example.invalid")
        git("add", ".")
        git("commit", "-m", "baseline")
        def model(*args):
            return subprocess.run([sys.executable, str(self.target / ".claude/hooks/model_config.py"), *args],
                                  cwd=self.target, capture_output=True, text=True, encoding="utf-8")
        imp = self.target / ".claude/agents/implementer.md"
        before = imp.read_bytes()
        self.assertEqual(model("preset", "economy").returncode, 0)
        self.assertEqual(imp.read_bytes(), before.replace(b"model: opus", b"model: haiku", 1))
        self.assertIn(".claude/agents/implementer.md", git("ls-files", "--", ".claude/agents"))
        self.assertIn(".claude/agents/implementer.md", git("status", "--porcelain"))
        self.assertEqual(model("set", "verifier", "haiku").returncode, 2)
        self.assertEqual(model("set", "architect", "opus").returncode, 0)
        architect = self.target / ".claude/agents/architect.md"
        self.assertIn(b"model: opus", architect.read_bytes())
        current = json.loads(model("status").stdout)
        desired = dict(current, implementer="sonnet", verifier="haiku", architect="sonnet")
        result = model("apply", json.dumps(desired), "--expected", json.dumps(current))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), desired)
        self.assertEqual(json.loads(model("status").stdout), desired)
        self.assertEqual(model("apply", json.dumps(current), "--expected", json.dumps(current)).returncode, 2)
        self.assertEqual(model("apply", json.dumps(dict(desired, verifier="sonnet"))).returncode, 2)
        self.assertEqual(json.loads(model("status").stdout), desired)
        self.assertIn(".claude/agents/architect.md", git("status", "--porcelain"))
        self.assertEqual(model("set", "implementer", "opus").returncode, 0)
        self.assertEqual(model("set", "verifier", "sonnet").returncode, 0)
        self.assertEqual(model("set", "implementer", "haiku").returncode, 0)
        self.assertEqual(model("set", "researcher", "opus").returncode, 0)
        self.ok("check", str(self.target), template=tpl)
        with (tpl / ".claude/agents/implementer.md").open("a", encoding="utf-8") as out:
            out.write("\nNew prompt\n")
        self.ok("update", str(self.target), "--yes", template=tpl)
        self.assertIn(b"model: haiku", imp.read_bytes())
        self.assertTrue(imp.read_text(encoding="utf-8").endswith("New prompt\n"))
        self.assertIn(b"model: sonnet", architect.read_bytes())
        self.ok("check", str(self.target), template=tpl)
        self.assertEqual(model("preset", "balanced").returncode, 0)
        self.assertIn(b"model: sonnet", imp.read_bytes())
        # Model edits stay visible to Git and are never staged or committed by the editor.
        self.assertEqual(git("diff", "--cached", "--name-only"), "")
        git("add", ".claude/agents", ".claude/asterbraid.lock.json")
        git("commit", "-m", "model config")
        self.assertEqual(git("status", "--porcelain"), "")
        # A clone receives the tracked agent definitions without a separate install.
        clone = self.tmp / "clone"
        subprocess.run(["git", "clone", str(self.target), str(clone)], capture_output=True, check=True)
        self.assertEqual((clone / ".claude/agents/implementer.md").read_bytes(), imp.read_bytes())

    def test_update_retires_old_ignore_rules_without_changing_other_rules(self):
        self.ok("install", str(self.target), "--yes")
        gi = self.target / ".gitignore"
        agents = ("implementer", "verifier", "architect", "researcher", "designer", "asterbraid-explore")
        old = "".join("/.claude/agents/" + role + ".md\n" for role in agents)
        with gi.open("a", encoding="utf-8") as out:
            out.write("# my rules\nnode_modules/\n" + old)
        subprocess.run(["git", "init", str(self.target)], capture_output=True, check=True)
        imp = self.target / ".claude/agents/implementer.md"
        original = imp.read_bytes()
        plan = self.ok("update", str(self.target))
        self.assertIn("Git 추적 복원", plan)
        self.assertIn(old, gi.read_text(encoding="utf-8"))
        self.ok("update", str(self.target), "--yes")
        self.assertEqual(imp.read_bytes(), original)
        self.assertIn("# my rules\nnode_modules/\n", gi.read_text(encoding="utf-8"))
        for role in agents:
            rel = ".claude/agents/" + role + ".md"
            self.assertNotIn("/" + rel, gi.read_text(encoding="utf-8").splitlines())
            r = subprocess.run(["git", "-C", str(self.target), "check-ignore", "--quiet", "--", rel])
            self.assertEqual(r.returncode, 1)
        self.ok("check", str(self.target))


if __name__ == "__main__":
    unittest.main()
