"""W-SERVER view.py: screen model blocks (W-DESIGN §5.6, §14 test_web_view_*). Pure functions, no server."""

from __future__ import annotations

import json
import re
import time
import unittest

import web_helpers as H
from web_helpers import NOW_MS, decision, iso, snapshot, task, version

V = H.load("view")

WRITE = {"mode": "write", "read_only_reason": None, "by": "web", "session_id": "a1b2c3d4"}
TEST = {"mode": "test", "read_only_reason": None, "by": "web-test", "session_id": None}
READ_ONLY = {"mode": "read-only", "read_only_reason": "대화형 터미널에서 띄운 서버가 아니다", "by": None, "session_id": None}
LEGACY = {"known": True, "kind": "legacy-claude", "label": "Claude Code(legacy)", "epoch": 0, "id": None,
          "acquired_at": None, "last_write_at": None, "enforced": False, "caller_check": "auto", "error": None}
OK_META = {"state": "ok", "generated_at": iso(NOW_MS - 5000), "checked_at": iso(NOW_MS), "error": None}


def build(snap, tab="overview", server=WRITE, owner=LEGACY, meta=None, log=(), links=None, now=NOW_MS, **q):
    query = {"tab": tab}
    query.update({k: str(v) for k, v in q.items()})
    return V.build_view(snap, meta or dict(OK_META, generated_at=snap.get("generated_at") if snap else None), owner,
                        server, V.normalize_opts(query), now, log, links or {})


def texts(blocks) -> list:
    """Every visible text of a block list, one string per line-like thing (depth-first)."""
    out = []
    for b in blocks:
        t = b["type"]
        if t == "section":
            out.append(b["title"])
        elif t == "line":
            out.append("".join(s["text"] for s in b["segs"]))
        elif t == "notice":
            out.append(b["text"])
        elif t == "item":
            out.append("".join(s["text"] for s in b["segs"]))
            out.extend("".join(s["text"] for s in sub) for sub in b["sub"])
            out.extend(texts(b["detail"]))
        elif t == "group":
            out.append("".join(s["text"] for s in b["title"]))
            out.extend(texts(b["blocks"]))
        elif t == "bars":
            out.extend(f"{i['label']} {i['text']}" for i in b["items"])
    return out


def all_actions(blocks) -> list:
    out = []
    for b in blocks:
        if b["type"] == "actions":
            out.extend(b["actions"])
        elif b["type"] == "item":
            out.extend(b["actions"])
            out.extend(all_actions(b["detail"]))
        elif b["type"] == "group":
            out.extend(all_actions(b["blocks"]))
    return out


def find_segs(blocks, needle):
    for b in blocks:
        segs = b.get("segs") or b.get("title") if b["type"] in ("line", "item", "group") else None
        if isinstance(segs, list):
            for s in segs:
                if needle in s["text"]:
                    return s
        for key in ("detail", "blocks"):
            if isinstance(b.get(key), list):
                found = find_segs(b[key], needle)
                if found:
                    return found
    return None


def awaiting_task(tid, n=2, feedback=None):
    vs = [version(i, file=f"/p/{tid}/v{i}.html") for i in range(1, n + 1)]
    return task(tid, "AWAITING_APPROVAL", preview={"required": True, "versions": vs, "approved": None,
                                                   "feedback": feedback or []})


class TabsTests(unittest.TestCase):
    def test_web_view_tabs_and_badges(self):
        core = (H.MOD_DIR / "core.ts").read_text(encoding="utf-8")
        tabs = re.findall(r"'(\w+)'", re.search(r"export const TABS[^=]*= \[([^\]]*)\]", core).group(1))
        labels = dict(re.findall(r"(\w+): '([^']*)'", re.search(r"export const TAB_LABEL[^{]*\{([^}]*)\}", core).group(1)))
        self.assertEqual(list(V.TABS), tabs)
        snap = snapshot([awaiting_task("T1"), task("T2")], decisions=[decision("D1"), decision("D2", comments=[{"note": "x"}])],
                        backlog=[{"item": "a", "kind": "기타", "source": ""}] * 3)
        data = build(snap)
        self.assertEqual([t["id"] for t in data["tabs"]], tabs)
        self.assertEqual([t["label"] for t in data["tabs"]], [labels[t] for t in tabs])
        badges = {t["id"]: t["badge"] for t in data["tabs"]}
        self.assertEqual(badges["decisions"], 2)  # 1 awaiting + 1 open (the commented one is manager's turn)
        self.assertEqual(badges["backlog"], 3)
        self.assertTrue(all(badges[t] is None for t in tabs if t not in ("decisions", "backlog")))
        empty = build(snapshot([]))
        self.assertTrue(all(t["badge"] is None for t in empty["tabs"]))

    def test_web_view_missing_snapshot(self):
        data = build(None, meta={"state": "missing", "generated_at": None, "checked_at": iso(NOW_MS), "error": None})
        self.assertEqual(texts(data["blocks"]), [V.MISSING_TEXT])
        self.assertEqual(build(None, tab="models", meta={"state": "missing"})["blocks"], [])
        self.assertEqual(data["header"][0]["type"], "notice")


class HeaderTests(unittest.TestCase):
    def test_web_view_header_matches_mod(self):
        anomalies = [{"kind": "long-stage", "task": f"T{i}", "text": f"T{i} IMPLEMENTING 40분째"} for i in range(3)]
        away_log = [{"kind": "decision", "key": "D9", "text": "x", "reviewed": None}]
        snap = snapshot([task("T1", "BLOCKED", reason="막힘"), awaiting_task("T2")], paused={"reason": "점검"},
                        away_log=away_log, anomalies=anomalies, decision_policy="all", decisions=[decision("D1")])
        meta = dict(OK_META, state="stale", error="스냅샷 JSON이 손상됐다: x")
        header = build(snap, meta=meta)["header"]
        lines = texts(header)
        expected_order = ["✦ ASTERBRAID", "진행", "배정 0 · 검증 0 · 통합 대기 0", "▶ 사용자 차례: 미리보기 승인 1 · 결정 1",
                          "☾ 자리 비운 동안 정한 것 1건 확인", "✦ 결정 전부 위임 중 (안전 게이트 유지)", "⏸ 새 배정 일시 중지: 점검",
                          "✗ 보류 1건", "⚠ T0 IMPLEMENTING 40분째", "⚠ T1 IMPLEMENTING 40분째", "⚠ 외 1건",
                          "스냅샷 JSON이 손상됐다: x (이전 화면을 보이는 중)"]
        pos = []
        for needle in expected_order:
            idx = next((i for i, t in enumerate(lines) if t.startswith(needle)), None)
            self.assertIsNotNone(idx, f"missing header line {needle!r} in {lines}")
            pos.append(idx)
        self.assertEqual(pos, sorted(pos))
        self.assertIn("✗ 갱신 실패", lines[0])
        self.assertEqual(lines[0].split("  ")[0], "✦ ASTERBRAID proj · integration abcdef1")
        self.assertEqual(find_segs(header, "▶ 사용자 차례")["tab"], "decisions")
        self.assertEqual(find_segs(header, "☾ 자리 비운")["tab"], "decisions")
        self.assertEqual(find_segs(header, "⏸")["tab"], "commands")
        self.assertEqual(find_segs(header, "✗ 보류")["tab"], "tasks")
        self.assertEqual(find_segs(header, "⚠ 외")["tab"], "activity")
        bars = next(b for b in header if b["type"] == "bars")
        self.assertEqual(bars["items"][0]["text"], "0/2 완료 0% (작업 수 기준)")
        for word in ("실행 ", "실행 미확인", "컨텍스트"):
            self.assertFalse(any(word in t for t in lines if not t.startswith("✦ ASTERBRAID")), word)
        # away on: shows away line, hides delegation line
        on = texts(build(snapshot([], away={"previews": True}, decision_policy="all"))["header"])
        self.assertIn("☾ 자리 비움 중 · 미리보기 자동 승인", on)
        self.assertFalse(any("전부 위임" in t for t in on))
        live = find_segs(build(snapshot([]))["header"], "실시간 · 변화 ")
        self.assertEqual(live["ago"], iso(NOW_MS - 5000))
        self.assertEqual(live["tone"], "ok")

    def test_web_view_header_server_notices(self):
        ro = build(snapshot([]), server=READ_ONLY)["header"]
        self.assertEqual(ro[-1], {"type": "notice", "level": "read_only", "text": "읽기 전용: 대화형 터미널에서 띄운 서버가 아니다"})
        te = build(snapshot([]), server=TEST)["header"]
        self.assertEqual(te[-1], {"type": "notice", "level": "warn", "text": "테스트 모드: 기록 이름 web-test"})

    def test_web_view_stuck_reason(self):
        snap = snapshot([task("T1", "PENDING", decisions_open=["D1"])], generated_at=iso(NOW_MS - 180_000),
                        decisions=[decision("D1")])
        lines = texts(build(snap)["header"])
        self.assertIn("■ 멈춤 3m00s째 — 사용자 답 필요: 결정 D1", lines)
        self.assertEqual(find_segs(build(snap)["header"], "■ 멈춤")["tab"], "decisions")
        # a used slot or a runnable task means not stuck
        busy = snapshot([task("T1", "PENDING", runnable=True)], generated_at=iso(NOW_MS - 180_000))
        self.assertFalse(any(t.startswith("■") for t in texts(build(busy)["header"])))
        blocked = snapshot([task("T1", "BLOCKED")], generated_at=iso(NOW_MS - 180_000))
        self.assertIn("■ 멈춤 3m00s째 — 남은 작업이 모두 보류: T1", texts(build(blocked)["header"]))
        young = snapshot([task("T1", "PENDING")], generated_at=iso(NOW_MS - 60_000))
        self.assertFalse(any(t.startswith("■") for t in texts(build(young)["header"])))


class OverviewTests(unittest.TestCase):
    def test_web_view_overview(self):
        tasks = [task("C1", "COMPLETED"), task("P1", "PENDING", priority=1), task("P2", "PENDING", runnable=True),
                 task("I1", "IMPLEMENTING", agent="impl-1"), task("I2", "IMPLEMENTING"), task("A1", "AWAITING_APPROVAL",
                 preview={"required": True, "versions": [version(2)], "approved": None, "feedback": []}),
                 task("B1", "BLOCKED", reason="테스트 실패"), task("V1", "VERIFYING"), task("R1", "READY", waiting="슬롯 없음"),
                 task("X1", "CANCELLED"), task("D1", "DESIGNING", agent="arch"), task("Q1", "READY", decisions_open=["D7"])]
        snap = snapshot(tasks, notes=[{"at": iso(NOW_MS), "kind": "plan", "text": "다음 계획", "task": "I1"}],
                        events=[{"task": f"E{i}", "at": iso(NOW_MS - 60_000 * i), "from": "PENDING", "to": "READY",
                                 "reason": f"r{i}"} for i in range(5)],
                        backlog=[{"item": "x", "kind": "기타", "source": ""}])
        blocks = build(snap)["blocks"]
        items = [b for b in blocks if b["type"] == "item"]
        self.assertEqual([i["id"] for i in items], ["I1", "I2", "V1", "D1", "A1", "R1", "Q1", "P2"])
        who = {i["id"]: i["segs"][-1] for i in items}
        self.assertEqual(who["I1"]["text"], "배정 impl-1")
        self.assertEqual(who["I1"]["tone"], "info")
        self.assertEqual(who["I2"]["text"], "배정됨")
        self.assertEqual(who["A1"]["text"], "v2 검토 대기")
        self.assertEqual(who["Q1"]["text"], "결정 대기 D7")
        self.assertEqual(who["P2"]["text"], "시작 가능")
        self.assertEqual(who["R1"]["text"], "슬롯 없음")
        self.assertEqual(items[0]["segs"][0]["tab"], "tasks")
        lines = texts(blocks)
        self.assertIn("  외 2개", lines)  # P1 and B1 are past the first 8
        self.assertIn("✓ 완료 1개", lines)
        self.assertIn("manager · plan · I1", lines)
        self.assertIn("병목", lines)
        self.assertIn("· 보류 1개", lines)
        idx = lines.index("최근 변화")
        self.assertEqual(lines[idx + 1], "· E4 대기→준비  · r4")  # last 3 events, newest last in the list
        self.assertTrue(lines[idx + 3].startswith("· E2 "))
        self.assertEqual(find_segs(blocks, "E4 ")["bold"], True)
        self.assertIn("☰ 남은 일 1건", lines)
        self.assertNotIn("실행 안 보임", " ".join(lines))

    def test_web_view_overview_empty(self):
        self.assertIn("등록된 작업이 없다. manager가 sched add로 등록한다", texts(build(snapshot([]))["blocks"]))


class TasksTests(unittest.TestCase):
    def tasks_snap(self):
        done = [task(f"C{i:02d}", "COMPLETED", completed=iso(NOW_MS - i * 1000)) for i in range(23)]
        return snapshot([task("I1", "IMPLEMENTING"), task("P1", "PENDING"), task("B1", "BLOCKED"), task("X1", "CANCELLED",
                         updated=iso(NOW_MS))] + done)

    def ids(self, data):
        return [b["id"] for b in data["blocks"] if b["type"] == "item"]

    def test_web_view_tasks_list(self):
        snap = self.tasks_snap()
        self.assertEqual(self.ids(build(snap, "tasks")), ["I1", "P1", "B1"])
        lines = texts(build(snap, "tasks")["blocks"])
        self.assertIn("완료 23 · 취소 1 (접힘)", lines)
        opened = build(snap, "tasks", done=1)
        self.assertEqual(len(self.ids(opened)), 3 + 20)
        self.assertEqual(self.ids(opened)[3], "X1")  # newest done first
        self.assertIn("  이전 4개는 sched status로 본다", texts(opened["blocks"]))
        self.assertTrue(opened["view"]["done_toggle"])
        self.assertEqual(self.ids(build(snap, "tasks", filter="active")), ["I1"])
        self.assertEqual(self.ids(build(snap, "tasks", filter="waiting")), ["P1"])
        self.assertEqual(self.ids(build(snap, "tasks", filter="blocked")), ["B1"])
        done_only = build(snap, "tasks", filter="done")
        self.assertEqual(len(self.ids(done_only)), 20)
        self.assertFalse(done_only["view"]["done_toggle"])
        self.assertIn("해당하는 작업이 없다", texts(build(snapshot([task("P1")]), "tasks", filter="blocked")["blocks"]))
        # detail kv lines and sub lines
        t = task("T9", "READY", deps=["P1"], branch="auto/T9", forbid=["docs"], notes=["docs/asterbraid/a.md"],
                 runnable=True, pool="implement", reason="이전 사유", design_depth="standard")
        item = next(b for b in build(snapshot([t, task("P1", "COMPLETED")]), "tasks")["blocks"] if b.get("id") == "T9")
        self.assertEqual(["".join(s["text"] for s in sub) for sub in item["sub"]], ["▶ 구현 시작 가능", "← P1✓"])
        detail = texts(item["detail"])
        for want in ("브랜치 auto/T9", "담당 src", "금지 docs", "완료 기준 기준", "설계 standard · 노트 docs/asterbraid/a.md",
                     "배정 - · 시도 0", "사유 이전 사유"):
            self.assertIn(want, detail)
        self.assertEqual(item["detail"][0]["segs"][0]["tone"], "dim")

    def test_web_view_task_actions_and_read_only(self):
        snap = snapshot([task("B1", "BLOCKED", priority=3), task("R1", "READY"), task("I1", "IMPLEMENTING",
                                                                                     notes=["docs/asterbraid/x.md"])])
        blocks = build(snap, "tasks")["blocks"]
        acts = {b["id"]: [a["kind"] for a in b["actions"]] for b in blocks if b["type"] == "item"}
        self.assertEqual(acts["B1"], ["priority", "priority", "unblock"])
        self.assertEqual(acts["R1"], ["priority", "priority"])
        self.assertEqual(acts["I1"], ["doc"])
        b1 = next(b for b in blocks if b.get("id") == "B1")
        up = next(a for a in b1["actions"] if a["label"] == "▲")
        self.assertEqual(up["body"], {"task": "B1", "delta": 1})
        self.assertTrue(all(a["in_detail"] for a in b1["actions"]))
        self.assertIn("원인이 풀렸을 때만 누른다. manager가 다시 배정한다", texts(b1["detail"]))
        doc = next(b for b in blocks if b.get("id") == "I1")["actions"][0]
        self.assertEqual((doc["method"], doc["endpoint"], doc["change"]), ("GET", "/api/doc?task=I1", False))
        ro = build(snap, "tasks", server=READ_ONLY)["blocks"]
        self.assertEqual(ro[0], {"type": "notice", "level": "read_only",
                                 "text": "읽기 전용: 대화형 터미널에서 띄운 서버가 아니다. 상태를 바꾸는 버튼은 숨겼다"})
        self.assertEqual([a["kind"] for a in all_actions(ro)], ["doc"])
        for tab in ("decisions", "commands"):
            self.assertEqual(build(snap, tab, server=READ_ONLY)["blocks"][0]["level"], "read_only")
            self.assertFalse([a for a in all_actions(build(snap, tab, server=READ_ONLY)["blocks"]) if a["change"]])

    def test_web_view_timeline(self):
        tasks = [task(f"T{i:02d}", "IMPLEMENTING", timeline=[
            {"state": "PENDING", "start": iso(NOW_MS - (30 - i) * 60_000), "end": iso(NOW_MS - 60_000)},
            {"state": "IMPLEMENTING", "start": iso(NOW_MS - 60_000), "end": None}]) for i in range(20)]
        blocks = build(snapshot(tasks), "tasks", mode="timeline")["blocks"]
        tl = blocks[0]
        self.assertEqual(tl["type"], "timeline")
        self.assertEqual(len(tl["rows"]), 16)
        self.assertEqual(tl["from"], iso(NOW_MS - 30 * 60_000))
        self.assertEqual(tl["to"], iso(NOW_MS))
        self.assertEqual([s["char"] for s in tl["rows"][0]["spans"]], ["·", "█"])
        self.assertEqual(tl["rows"][0]["tone"], "accent")
        self.assertEqual(tl["legend"], "r 조사 d 설계 p 미리보기 ? 승인대기 █ 구현 ↻ 재작업 ▒ 검증 ⇢ 병합대기 ≡ 병합 x 보류 · 대기")
        core = (H.MOD_DIR / "core.ts").read_text(encoding="utf-8")
        self.assertIn(tl["legend"], core)
        empty = build(snapshot([task("T1", timeline=[])]), "tasks", mode="timeline")["blocks"]
        self.assertIn("기록된 상태 변화가 없다", texts(empty))


class DecisionsTests(unittest.TestCase):
    def decision_snap(self):
        comparison = {"href": "decision-comparisons/D2-" + "a" * 64 + ".html"}
        decisions = [
            decision("D1", hold="merge", ask_user=True, tasks=["T1"]),
            decision("D2", kind="ui", comparison=comparison, user_only=True,
                     auto_hold={"task": "T5", "sha": "0123456789abcdef", "owner_epoch": 3}),
            decision("D3", comments=[{"note": "첫 의견"}, {"note": "마지막 의견"}]),
            decision("D4", state="ANSWERED", choice="A", by="web", answered_at=iso(NOW_MS - 1000)),
            decision("D5", replaces="D0", prior_comments=[{"note": "옛 의견"}]),
        ]
        waiting = [awaiting_task("T1", 2, feedback=[{"on": 1, "text": "색을 바꿔"}]), awaiting_task("T2", 1)]
        away = [{"kind": "decision", "key": "AD1", "choice": "B", "text": "자동", "reviewed": None},
                {"kind": "preview", "key": "AP1", "version": 1, "text": "자동 승인", "reviewed": None},
                {"kind": "decision", "key": "AD2", "text": "자동2", "reviewed": None},
                {"kind": "decision", "key": "AD3", "text": "확인됨", "reviewed": "keep"},
                {"kind": "decision", "key": "AD4", "text": "자동4", "reviewed": None},
                {"kind": "preview", "key": "AP2", "version": 1, "text": "자동 승인2", "reviewed": None}]
        ap1 = task("AP1", "READY", preview={"required": True, "versions": [version(1, file="/p/AP1/v1.html")], "approved": 1,
                                           "feedback": []})
        ap2 = task("AP2", "READY", preview={"required": True, "versions": [version(1, file="/p/AP2/v1.html")], "approved": 1,
                                           "feedback": []})
        return snapshot(waiting + [ap1, ap2], decisions=decisions + [decision("AD1")], away_log=away)

    def links(self):
        return {"/p/T1/v2.html": {"href": "/previews/KEY/T1/v2.html"},
                "/p/T2/v1.html": {"error": "등록된 미리보기 폴더 밖의 파일이라 열지 않는다: /p/T2/v1.html"},
                "/p/AP2/v1.html": {"href": "/previews/KEY/AP2/v1.html"}}

    def test_web_view_decisions_tab(self):
        snap = self.decision_snap()
        blocks = build(snap, "decisions", links=self.links())["blocks"]
        lines = texts(blocks)
        self.assertEqual(blocks[0]["actions"][0]["kind"], "dashboard")
        self.assertTrue(blocks[0]["actions"][0]["open"])
        order = ["사용자 결정 4건", "? D1 D1 결정 · other · 작업 T1 · 통합만 대기(구현은 진행) · 직접 정함",
                 "의견 검토 중 1건 (manager가 반영해 다시 연다)", "✎ D3 D3 결정 · 내 의견: 마지막 의견", "미리보기 검토 2건",
                 "☾ 자리 비운 동안 자동으로 정한 것 5건"]
        pos = [lines.index(x) for x in order]
        self.assertEqual(pos, sorted(pos))
        self.assertIn("? D2 D2 결정 · ui · 작업 - · 사용자만 답함(위임 불가)", lines)
        self.assertIn("agy 단독 high 작업 통합 확인 · 작업 T5 · 커밋 0123456789", lines)
        self.assertIn("  A ★추천 가", lines)
        self.assertIn("    + 빠름  − 약함", lines)
        self.assertIn("추천 이유: 추천 이유 글", lines)
        self.assertIn("  ↺ D0 대신 · 반영한 의견: 옛 의견", lines)
        self.assertIn("  ✎ 내 의견: 마지막 의견 · manager 확인 대기", lines)
        self.assertIn("  이전 요청(v1): 색을 바꿔", lines)
        self.assertIn("등록된 미리보기 폴더 밖의 파일이라 열지 않는다: /p/T2/v1.html", lines)
        groups = {b["id"]: b for b in blocks if b["type"] == "group"}
        self.assertFalse(groups["dec:D1"]["collapsed"])
        self.assertIsNone(groups["dec:D1"]["toggle"])
        self.assertTrue(groups["dec:D3"]["collapsed"])
        self.assertEqual(groups["dec:D3"]["toggle"], ["선택지 보기·바로 선택", "접기"])
        acts = {a["id"]: a for a in all_actions(blocks)}
        cmp_ = acts["comparison:D2"]
        self.assertEqual((cmp_["endpoint"], cmp_["body"], cmp_["open"], cmp_["change"]),
                         ("/api/comparison", {"decision": "D2"}, True, False))
        self.assertNotIn("comparison:D1", acts)
        comment = acts["decide-comment:D1"]
        self.assertEqual(comment["input"]["label"], "다른 안·의견")
        self.assertEqual(comment["input"]["placeholder"], "예: 상한 500개, 넘으면 경고만. Enter")
        self.assertEqual(comment["confirm"]["text"],
                         'D1에 의견으로 남길까? "{text}" (결정은 열린 채로, manager가 반영해 다시 연다)')
        self.assertEqual(comment["confirm"]["ok"], "의견 남기기")
        self.assertEqual(acts["decide-answer:D1:B"]["label"], "B 선택")
        self.assertEqual(acts["decide-answer:D1:B"]["body"], {"decision": "D1", "choice": "B"})
        self.assertIn("사용자 확인 필요 결정", acts["decide-answer:D2:A"]["record"])
        approve = acts["approve:T1"]
        self.assertEqual((approve["label"], approve["style"], approve["body"]), ("승인 v2", "primary", {"task": "T1", "version": 2}))
        revise = acts["revise:T1"]
        self.assertEqual(revise["input"]["label"], "v2 수정 요청")
        self.assertEqual(revise["input"]["placeholder"], "무엇을 바꿀지 쓰고 Enter")
        self.assertEqual(revise["confirm"]["text"], '수정 요청으로 보낼까? "{text}"')
        self.assertEqual(revise["confirm"]["ok"], "수정 요청 보내기")
        link = acts["open:T1"]
        self.assertEqual((link["method"], link["endpoint"], link["label"]), ("LINK", "/previews/KEY/T1/v2.html", "열기 v2"))
        self.assertNotIn("open:T2", acts)
        # away: last 3 of 5, keep-all covers all 5 in away_log order
        self.assertEqual(acts["away-review-all"]["body"], {"keys": ["AD1", "AP1", "AD2", "AD4", "AP2"]})
        away_groups = [g for g in groups if g.startswith("away:")]
        self.assertEqual(away_groups, ["away:AD2", "away:AD4", "away:AP2"])
        self.assertEqual(groups["away:AD2"]["toggle"], ["자세히", "접기"])
        self.assertTrue(groups["away:AD2"]["collapsed"])
        self.assertIsNone(groups["away:AP2"]["toggle"])
        self.assertEqual(texts([groups["away:AP2"]]), ["미리보기 AP2 AP2 제목", "    → v1 자동 승인"])
        self.assertIn("away-redo:AD2", acts)
        self.assertNotIn("away-redo:AP2", acts)
        self.assertEqual(acts["away-revise:AP2"]["body"], {"task": "AP2", "version": 1})
        self.assertEqual(acts["away-open:AP2"]["endpoint"], "/previews/KEY/AP2/v1.html")
        self.assertIn("모두 보기 (5건)", lines)
        everything = build(snap, "decisions", links=self.links(), away_all=1)["blocks"]
        self.assertEqual(len([b for b in everything if b["type"] == "group" and b["id"].startswith("away:")]), 5)
        self.assertIn("최근 것만 보기", texts(everything))
        ad1 = next(b for b in everything if b.get("id") == "away:AD1")
        self.assertEqual(texts([ad1])[:3], ["결정 AD1 AD1 결정", "    → B: 나", "    질문: 어느 쪽?"])
        self.assertIn("    다른 안 A: 가 (단점: 약함)", texts([ad1]))

    def test_web_view_decisions_empty(self):
        lines = texts(build(snapshot([]), "decisions")["blocks"])
        self.assertIn("열린 결정이 없다", lines)
        self.assertIn("검토를 기다리는 미리보기가 없다", lines)
        self.assertFalse(any("의견 검토 중" in x for x in lines))

    def test_web_view_steps_match_mod(self):
        snap = self.decision_snap()
        snap["tasks"].append(task("B1", "BLOCKED"))
        snap["paused"] = None
        acts = []
        for tab in ("decisions", "tasks", "commands"):
            acts += all_actions(build(snap, tab, links=self.links())["blocks"])
        paused = dict(snap, paused={"reason": "x"})
        acts += all_actions(build(paused, "commands")["blocks"])
        want = {"approve": 1, "revise": 2, "decide-answer": 1, "decide-comment": 2, "away-review": 1, "away-review-all": 1,
                "unblock": 1, "pause": 1, "resume": 1, "decision-policy": 2, "review-mode": 1, "limit": 1, "priority": 1}
        seen = {}
        for a in acts:
            if a["kind"] in want:
                seen.setdefault(a["kind"], set()).add(a["steps"])
        self.assertEqual(seen, {k: {v} for k, v in want.items()})
        shutdown = next(a for a in acts if a["kind"] == "shutdown")
        self.assertEqual((shutdown["steps"], shutdown["change"]), (2, False))

    def test_web_view_record_text(self):
        snap = self.decision_snap()
        snap["tasks"].append(task("B1", "BLOCKED", priority=2))
        for server, by, tail in ((WRITE, "web", " · 사용자 세션 a1b2c3d4로 실행"), (TEST, "web-test", " · 테스트 모드")):
            acts = []
            for tab in ("decisions", "tasks", "commands"):
                acts += all_actions(build(snap, tab, server=server, links=self.links())["blocks"])
            change = [a for a in acts if a["change"]]
            self.assertTrue(change)
            for a in change:
                self.assertTrue(a["record"] and a["record"].startswith("기록: "), a)
                self.assertTrue(a["record"].endswith(tail), a["record"])
                if a["kind"] in ("approve", "revise", "decide-answer", "decide-comment"):
                    self.assertIn(f"· by {by}", a["record"])
                else:
                    self.assertNotIn("by ", a["record"].replace(tail, ""))
            for a in acts:
                if not a["change"]:
                    self.assertIsNone(a["record"])
            rec = {a["id"]: a["record"] for a in change}
            self.assertEqual(rec["approve:T1"], f"기록: 미리보기 T1 v2 승인(sha {('2' * 64)[:16]}) · by {by}{tail}")
            self.assertEqual(rec["decide-answer:D1:A"], f"기록: 결정 D1 → A · by {by}{tail}")
            self.assertEqual(rec["unblock:B1"], f"기록: B1 보류 해제(manager가 다시 배정한다){tail}")
            self.assertEqual(rec["priority:B1:up"], f"기록: B1 우선순위 2 → 3{tail}")
            self.assertEqual(rec["limit:implement:up"], f"기록: 구현 한도 3 → 4{tail}")
            self.assertEqual(rec["away-keep:AD2"], f"기록: 자동 결정 AD2 이대로 둠{tail}")


class OtherTabsTests(unittest.TestCase):
    def test_web_view_unsupported_notices(self):
        snap = snapshot([task("I1", "IMPLEMENTING", agent="a")])
        agents = build(snap, "agents")["blocks"]
        self.assertEqual(agents[0], {"type": "notice", "level": "unsupported", "text": V.UNSUPPORTED_AGENTS})
        git = build(snap, "git")["blocks"]
        self.assertIn({"type": "notice", "level": "unsupported", "text": V.UNSUPPORTED_SESSION}, git)
        activity = build(snap, "activity")["blocks"]
        self.assertEqual(activity[0], {"type": "notice", "level": "unsupported", "text": V.UNSUPPORTED_ACTIVITY})
        self.assertEqual(build(snap, "models")["blocks"], [])
        shown = [t for t in texts(agents + git + activity) if t not in (V.UNSUPPORTED_AGENTS, V.UNSUPPORTED_SESSION,
                                                                          V.UNSUPPORTED_ACTIVITY)]
        for word in ("토큰", "tok", "비용", "도구", "실행 중", "컨텍스트"):
            self.assertFalse(any(word in t for t in shown), word)

    def test_web_view_owner_native_agy(self):
        agy = {"known": True, "kind": "native-agy", "label": "agy 단독판(실험적)", "epoch": 3, "id": "home-pc",
               "acquired_at": iso(NOW_MS - 60_000), "last_write_at": iso(NOW_MS - 1000), "enforced": True,
               "caller_check": "auto", "error": None}
        snap = snapshot([])
        header = build(snap, owner=agy)["header"]
        seg = find_segs(header, "실행 소유자")
        self.assertEqual((seg["text"], seg["tone"], seg["bold"], seg["tab"]),
                         (" · 실행 소유자 agy 단독판(실험적)", "info", True, "agents"))
        agents = texts(build(snap, "agents", owner=agy)["blocks"])
        for want in ("실행 소유자", "agy 단독판(실험적)", "epoch 3", "이름 home-pc", "호출자 확인 켜짐",
                     "agy 단독판(실험적). high 위험 작업은 통합 전에 사용자 확인 결정이 열린다"):
            self.assertIn(want, agents)
        self.assertIsNone(find_segs(build(snap)["header"], "실행 소유자"))
        unknown = {"known": False, "kind": None, "label": "확인 못 함", "epoch": None, "id": None, "acquired_at": None,
                   "last_write_at": None, "enforced": None, "caller_check": None, "error": "명령 없음"}
        seg = find_segs(build(snap, owner=unknown)["header"], "실행 소유자")
        self.assertEqual((seg["text"], seg["tone"]), (" · 실행 소유자 확인 못 함", "warn"))
        self.assertIn("실행 소유자를 확인하지 못했다: 명령 없음", texts(build(snap, "agents", owner=unknown)["blocks"]))
        self.assertNotIn("Claude Code(legacy)", json.dumps(build(snap, owner=unknown)["header"], ensure_ascii=False))

    def test_web_view_agents_slot_holders(self):
        snap = snapshot([task("I1", "IMPLEMENTING", agent="a", attempts=2), task("V1", "VERIFYING", verifiers_assigned=["v1"]),
                         task("V2", "VERIFYING"), task("P1", "PENDING")])
        lines = texts(build(snap, "agents")["blocks"])
        self.assertIn("● I1 구현 2회차 · 배정 a · 시작 ", lines)
        self.assertIn("◎ V1 검증 배정 v1", lines)
        self.assertFalse(any(x.startswith("◎ V2") or x.startswith("○ P1") for x in lines))
        self.assertIn("슬롯을 잡은 작업이 없다", texts(build(snapshot([task("P1")]), "agents")["blocks"]))

    def test_web_view_git_tab(self):
        log = [{"task": f"T{i}", "status": "MERGED", "message": f"merged 'integration' abc{i}def0 -> 123{i}4567", "time": iso(NOW_MS - (10 - i) * 1000)}
               for i in range(6)] + [{"task": "T9", "status": "CONFLICT", "message": "충돌\n자세히", "time": iso(NOW_MS)}]
        tasks = [task("W1", "VERIFYING", branch="auto/W1", base="1111111aaaa", head="2222222bbbb",
                      evidence={"valid": 1, "required": 2, "items": []}),
                 task("W2", "COMPLETED", branch="auto/W2"), task("W3", "COMPLETED", branch="auto/W3", cleaned=True),
                 task("W4", "READY_TO_MERGE", branch="auto/W4")]
        metrics = {"avg_lead_time_s": 3600, "retries_total": 2, "verify_fail_rate": 0.25, "merge_conflicts": 1,
                   "integration_test_failures": 0, "implement_peak_parallel": 2, "implement_slot_limit": 3,
                   "implement_slot_utilization": 0.5,
                   "seconds_by_state": {"IMPLEMENTING": 600, "VERIFYING": 300, "PENDING": 1200, "READY": 60, "MERGING": 30,
                                        "DESIGNING": 120, "RETRY": 10, "BLOCKED": 0}}
        blocks = build(snapshot(tasks, integration_log=log, metrics=metrics), "git")["blocks"]
        lines = texts(blocks)
        self.assertEqual(lines[0], "통합")
        self.assertEqual(lines[1], "integration @ abcdef1 · 대기열 ⇢W4")
        self.assertTrue(lines[2].startswith("✗ T9 CONFLICT 충돌"))
        self.assertTrue(lines[3].startswith("✓ T5 abc5def → 1235456"))
        self.assertEqual(len([x for x in lines if x.startswith(("✓ T", "✗ T"))]), 5)
        self.assertIn("◎ W1 1111111→2222222  검증 1/2", lines)
        self.assertIn("✓ W2 -→-  정리 가능", lines)
        self.assertFalse(any(x.startswith("✓ W3") for x in lines))
        self.assertIn("완료 2/4 · 평균 리드타임 1h00m · 재시도 2 · 검증 실패 25% · 병합 충돌 1 · 통합 테스트 실패 0", lines)
        self.assertIn("구현 동시 최대 2/3 · 슬롯 활용 50%", lines)
        bars = [b for b in blocks if b["type"] == "bars"][0]
        self.assertEqual([i["label"] for i in bars["items"]], ["대기", "구현", "검증", "설계", "준비", "병합중"])
        self.assertEqual(bars["items"][0]["ratio"], 1)
        self.assertEqual(bars["items"][1]["text"], "10m00s")
        self.assertIn("이 세션", lines)
        self.assertIn("통합 기록 없음", texts(build(snapshot([]), "git")["blocks"]))

    def test_web_view_activity(self):
        snap = snapshot([], events=[{"task": "T1", "at": iso(NOW_MS - 4000), "from": "IMPLEMENTING", "to": "BLOCKED",
                                     "reason": "키 sk-abcdefghijklmnop 노출"},
                                    {"task": "T2", "at": iso(NOW_MS - 3000), "from": "VERIFYING", "to": "RETRY", "reason": ""}],
                        integration_log=[{"task": "T3", "status": "MERGED", "message": "ok\nmore", "time": iso(NOW_MS - 2000)}],
                        decisions=[decision("D1", state="ANSWERED", choice="A", by="web", answered_at=iso(NOW_MS - 1000))])
        log = [{"at": iso(NOW_MS), "kind": "approve", "target": "T9", "ok": False, "message": "거부:  두칸\n줄"}]
        blocks = build(snap, "activity", log=log)["blocks"]
        lines = texts(blocks)[1:]
        self.assertEqual(lines, ["✗  웹 approve T9: 거부: 두칸 줄", "·  결정 D1 → A (web)", "·  통합 MERGED T3: ok",
                                 "!  T2 VERIFYING→RETRY", "✗  T1 IMPLEMENTING→BLOCKED: 키 sk-*** 노출"])
        self.assertEqual(blocks[1]["segs"][1]["ago"], iso(NOW_MS))
        errors = texts(build(snap, "activity", log=log, errors=1)["blocks"])[1:]
        self.assertEqual(len(errors), 3)
        many = snapshot([], events=[{"task": f"T{i}", "at": iso(NOW_MS - i * 1000), "from": "A", "to": "B"} for i in range(60)])
        self.assertEqual(len(texts(build(many, "activity")["blocks"])) - 1, 40)
        self.assertEqual(texts(build(snapshot([]), "activity")["blocks"])[1:], ["활동이 없다"])
        self.assertEqual(texts(build(snapshot([]), "activity", errors=1)["blocks"])[1:], ["오류·경고가 없다"])

    def test_web_view_commands_tab(self):
        snap = snapshot([], paused={"reason": "점검 중"}, decision_policy="bogus", away={"previews": False},
                        design_review_mode=None)
        blocks = build(snap, "commands")["blocks"]
        lines = texts(blocks)
        acts = {a["id"]: a for a in all_actions(blocks)}
        self.assertIn("resume", acts)
        self.assertNotIn("pause", acts)
        self.assertEqual(acts["resume"]["style"], "primary")
        self.assertIn("중지됨: 점검 중", lines)
        policy = acts["decision-policy"]
        self.assertEqual(policy["select"]["value"], "away")
        self.assertEqual([o["value"] for o in policy["select"]["options"]], ["direct", "away", "all"])
        self.assertEqual(policy["select"]["options"][2]["help"], V.DECISION_HELP["all"])
        self.assertEqual((acts["review-mode:deep"]["label"], acts["review-mode:deep"]["style"]), ("● deep 설계만", "current"))
        self.assertEqual(acts["review-mode:off"]["label"], "끔")
        self.assertIn("현재: 자리 비움", lines)
        self.assertIn("검증 대기 0/2", lines)
        self.assertEqual(acts["limit:research:down"]["body"], {"pool": "research", "delta": -1})
        self.assertEqual(acts["shutdown"]["confirm"]["text"], "서버를 끌까? 다시 쓰려면 터미널에서 다시 띄운다")
        self.assertTrue(acts["dashboard:commands"]["open"])
        help_ = next(b for b in blocks if b.get("id") == "help")
        self.assertEqual(help_["toggle"], ["명령어 보기", "명령어 접기"])
        self.assertTrue(any("approve ID --version N --sha SHA16 --by web" in t for t in texts([help_])))
        running = all_actions(build(snapshot([]), "commands")["blocks"])
        self.assertIn("pause", [a["id"] for a in running])
        ro = build(snapshot([]), "commands", server=READ_ONLY)["blocks"]
        self.assertFalse(any(t in ("진행", "사용자 결정 위임", "동시 실행 한도") for t in texts(ro)))
        self.assertEqual({a["kind"] for a in all_actions(ro)}, {"refresh", "dashboard", "shutdown"})
        # the Mod labels and help texts are the same
        reg = (H.MOD_DIR / "register.tsx").read_text(encoding="utf-8")
        for m in V.DECISION_MODES:
            self.assertIn(f"{m}: '{V.DECISION_LABEL[m]}'", reg)
            self.assertIn(f"{m}: '{V.DECISION_HELP[m]}'", reg)

    def test_web_view_backlog(self):
        snap = snapshot([], backlog=[{"item": "그 밖", "kind": "기타", "source": ""},
                                     {"item": "정할 것", "kind": "결정 필요", "source": "D-1"},
                                     {"item": "할 일", "kind": "사용자 확인", "source": ""}])
        lines = texts(build(snap, "backlog")["blocks"])
        self.assertEqual(lines, ["읽기 전용: 바꾸려면 manager에게 말한다. 원본 docs/asterbraid/INDEX.md", "사용자 확인 1건", "▶ 할 일",
                                 "결정 필요 1건", "? 정할 것", "    출처 D-1", "기타 1건", "· 그 밖"])
        self.assertIn("남은 일이 없다. manager가 끝·중간 인계 때 `## 남은 일` 표를 채운다", texts(build(snapshot([]), "backlog")["blocks"]))


class PropertiesTests(unittest.TestCase):
    def test_web_view_deterministic(self):
        snap = DecisionsTests().decision_snap()
        for tab in V.TABS:
            a = json.dumps(build(snap, tab, links=DecisionsTests().links()), ensure_ascii=False, sort_keys=True)
            b = json.dumps(build(snap, tab, links=DecisionsTests().links()), ensure_ascii=False, sort_keys=True)
            self.assertEqual(a, b, tab)
            ids = [x["id"] for x in all_actions(build(snap, tab, links=DecisionsTests().links())["blocks"])]
            self.assertEqual(len(ids), len(set(ids)), tab)

    def test_web_view_perf_budget(self):
        states = list(V.STATE_MARK)
        tasks = [task(f"T{i:03d}", states[i % len(states)], deps=[f"T{i - 1:03d}"] if i else []) for i in range(100)]
        events = [{"task": f"T{i:03d}", "at": iso(NOW_MS - i * 1000), "from": "PENDING", "to": "READY", "reason": "r"}
                  for i in range(80)]
        snap = snapshot(tasks, events=events, decisions=[decision(f"D{i}") for i in range(10)])
        start = time.perf_counter()
        for tab in V.TABS:
            build(snap, tab)
        per_tab = (time.perf_counter() - start) / len(V.TABS)
        print(f"\n[perf] build_view per tab (100 tasks, 80 events): {per_tab * 1000:.1f} ms")
        self.assertLess(per_tab, 1.0)

    def test_web_view_fmt_dur_and_ms(self):
        self.assertEqual([V.fmt_dur(x) for x in (0, 499, 500, 59_000, 60_000, 185_000, 3_600_000, 7_620_000)],
                         ["0s", "0s", "1s", "59s", "1m00s", "3m05s", "1h00m", "2h07m"])
        self.assertEqual(V.ms("2026-12-10T00:00:00Z"), V.ms("2026-12-10T09:00:00+09:00"))
        self.assertIsNone(V.ms("어제"))


if __name__ == "__main__":
    unittest.main()
