"""AsterBraid web dashboard: screen model (W-DESIGN §5.6).

Pure functions only: the same inputs give the same output. This module never touches files, processes or
the clock (the caller passes ``now_ms``). It ports the rules of the original Mod (asterbraid-dashboard
``core.ts``/``register.tsx``) with the runtime inputs left empty (no agent runs, no tokens, no usage) and
turns them into blocks that ``static/app.js`` draws without knowing any Mod rule.

Standard library only, Python 3.8+.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone

# ---------------------------------------------------------------- constants (Mod core.ts / register.tsx)

SCHEMA_VERSION = 1
TABS = ("overview", "tasks", "agents", "decisions", "git", "activity", "commands", "backlog", "models")
TAB_LABEL = {
    "overview": "현황", "tasks": "작업", "agents": "에이전트", "decisions": "승인·결정", "git": "통합·지표",
    "activity": "활동", "commands": "명령", "backlog": "남은 일", "models": "모델",
}
FILTERS = ("all", "active", "waiting", "blocked", "done")
FILTER_LABEL = {"all": "전체", "active": "진행", "waiting": "대기", "blocked": "보류", "done": "완료"}
POOLS = ("research", "design", "preview", "implement")
LIMIT_POOLS = POOLS + ("verify",)
POOL_LABEL = {
    "research": "조사", "design": "설계", "review": "설계 검토", "preview": "미리보기", "implement": "구현",
    "verify": "검증", "merge": "통합",
}
REVIEW_MODES = ("off", "deep", "ask")
REVIEW_LABEL = {"off": "끔", "deep": "deep 설계만", "ask": "deep마다 묻기"}
DECISION_MODES = ("direct", "away", "all")
DECISION_LABEL = {"direct": "직접 결정", "away": "자리 비움", "all": "전부 위임"}
DECISION_HELP = {
    "direct": "미리보기 승인과 사용자 결정을 직접 정한다.",
    "away": "화면·방향은 추천안으로 진행한다. 의존성·호환 깨짐·환경·데이터는 기다린다.",
    "all": "유효한 추천안이 있는 결정과 최신 미리보기 승인을 위임한다. 원래 안전 게이트는 유지한다.",
}
PRIORITY_STATES = ("PENDING", "READY", "AWAITING_APPROVAL", "RETRY", "BLOCKED")
AWAY_SHOWN = 3
DONE_SHOWN = 20
STUCK_MS = 120_000
OVERVIEW_SHOWN = 8
TIMELINE_ROWS = 16
ACTIVITY_SHOWN = 40

STATE_MARK = {
    "PENDING": ("○", "대기", "dim"),
    "RESEARCHING": ("◐", "조사", "info"),
    "DESIGNING": ("◐", "설계", "info"),
    "PREVIEWING": ("◐", "미리보기", "info"),
    "AWAITING_APPROVAL": ("?", "승인대기", "warn"),
    "READY": ("·", "준비", "plain"),
    "IMPLEMENTING": ("●", "구현", "accent"),
    "VERIFYING": ("◎", "검증", "info"),
    "READY_TO_MERGE": ("⇢", "병합대기", "info"),
    "MERGING": ("⇄", "병합중", "accent"),
    "RETRY": ("↻", "재작업", "warn"),
    "BLOCKED": ("✗", "보류", "err"),
    "COMPLETED": ("✓", "완료", "ok"),
    "CANCELLED": ("–", "취소", "dim"),
}
ACTIVE = frozenset(("RESEARCHING", "DESIGNING", "PREVIEWING", "IMPLEMENTING", "VERIFYING", "READY_TO_MERGE",
                    "MERGING", "RETRY"))
WAITING = frozenset(("PENDING", "READY", "AWAITING_APPROVAL"))
RUNNING_STATES = {"RESEARCHING": "research", "DESIGNING": "design", "PREVIEWING": "preview",
                  "IMPLEMENTING": "implement"}
ORDER = {"IMPLEMENTING": 0, "RETRY": 0, "VERIFYING": 1, "MERGING": 1, "READY_TO_MERGE": 1, "PREVIEWING": 2,
         "DESIGNING": 2, "RESEARCHING": 2, "AWAITING_APPROVAL": 3, "READY": 4, "PENDING": 5, "BLOCKED": 6,
         "COMPLETED": 7}
LANE = {
    "PENDING": "·", "READY": "·", "RESEARCHING": "r", "DESIGNING": "d", "PREVIEWING": "p", "AWAITING_APPROVAL": "?",
    "IMPLEMENTING": "█", "RETRY": "↻", "VERIFYING": "▒", "READY_TO_MERGE": "⇢", "MERGING": "≡", "BLOCKED": "x",
    "COMPLETED": " ", "CANCELLED": " ",
}
TIMELINE_LEGEND = "r 조사 d 설계 p 미리보기 ? 승인대기 █ 구현 ↻ 재작업 ▒ 검증 ⇢ 병합대기 ≡ 병합 x 보류 · 대기"
SUPPORT_LABELS = {"supported": "지원", "partial": "부분 지원", "unsupported": "미지원",
                  "unverified": "미지원(적용 확인 안 됨)"}
OWNER_LABELS = {"legacy-claude": "Claude Code(legacy)", "native-agy": "agy 단독판(실험적)", "paseo": "Paseo"}

UNSUPPORTED_AGENTS = "에이전트 실행·도구 호출·토큰·실행 모델은 Claude 런타임 값이라 웹 관제에서 보이지 않는다(미지원)."
UNSUPPORTED_SESSION = "에이전트 동시 최대·토큰·비용은 Claude 런타임 값이라 웹 관제에서 보이지 않는다(미지원)."
UNSUPPORTED_ACTIVITY = "에이전트 시작·끝·도구 거부 기록은 Claude 런타임 값이라 보이지 않는다(미지원). 웹 요청 결과는 보인다."
MISSING_TEXT = "아직 시작 전이다. sched init과 작업 등록 뒤에 보인다"

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
COMPARISON_RE = re.compile(r"^decision-comparisons/[A-Za-z0-9_.-]+-[a-f0-9]{64}\.html$")

# Mod SECRETS: same rules, same order, same replacement.
SECRETS = (
    (re.compile(r"\bsk-[A-Za-z0-9_-]{12,}"), "sk-***"),
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{12,})"), "gh*_***"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}"), "AKIA***"),
    (re.compile(r"\b(xox[abpr]-[A-Za-z0-9-]{8,})"), "xox*-***"),
    (re.compile(r"(authorization:\s*)(bearer|basic)\s+[^\s\"'`]+", re.I), r"\1\2 ***"),
    (re.compile(r"\b(bearer)\s+[A-Za-z0-9._~+/=-]{12,}", re.I), r"\1 ***"),
    (re.compile(r"\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)",
                re.I), r"\1\2***"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[private key]"),
)
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def redact(text: str) -> str:
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return text


def strip_control(text: str) -> str:
    return CONTROL_RE.sub("", text)


# ---------------------------------------------------------------- small helpers

def listof(value) -> list:
    return value if isinstance(value, list) else []


def text_of(value) -> str:
    return value if isinstance(value, str) else ("" if value is None else str(value))


def mark(state):
    m = STATE_MARK.get(state)
    return m if m else ("?", text_of(state), "plain")


def ms(iso):
    """ISO time → epoch milliseconds, or None (Mod ``ms``). A time without zone is local time (like Date.parse)."""
    if not isinstance(iso, str) or not iso:
        return None
    s = iso.strip()
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return int(round(dt.timestamp() * 1000))


def iso_utc(epoch_ms) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_dur(msec) -> str:
    """Mod ``fmtDur``: 42s, 3m05s, 2h07m."""
    s = max(0, int(math.floor(msec / 1000 + 0.5)))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{(s % 3600) // 60:02d}m"


def short(sha, n=7) -> str:
    return sha[:n] if isinstance(sha, str) and sha else "-"


def seg(text, tone="plain", bold=False, tab=None, ago=None) -> dict:
    return {"text": text, "tone": tone, "bold": bold, "tab": tab, "ago": ago}


def line(*segs) -> dict:
    return {"type": "line", "segs": list(segs)}


def section(title: str) -> dict:
    return {"type": "section", "title": title}


def notice(level: str, text: str) -> dict:
    return {"type": "notice", "level": level, "text": text}


def group(gid, title, blocks, collapsed=False, toggle=None) -> dict:
    return {"type": "group", "id": gid, "title": title, "blocks": blocks, "collapsed": collapsed, "toggle": toggle}


def item(iid, segs, sub=None, detail=None, actions=None) -> dict:
    return {"type": "item", "id": iid, "segs": segs, "sub": sub or [], "detail": detail or [], "actions": actions or []}


def actions_block(acts) -> dict:
    return {"type": "actions", "actions": acts}


# ---------------------------------------------------------------- snapshot helpers (Mod pure functions)

def tasks_of(snap) -> list:
    return [t for t in listof((snap or {}).get("tasks")) if isinstance(t, dict)]


def task_by_id(snap, tid):
    return next((t for t in tasks_of(snap) if t.get("id") == tid), None)


def decisions_of(snap) -> list:
    return [d for d in listof((snap or {}).get("decisions")) if isinstance(d, dict)]


def decision_by_id(snap, did):
    return next((d for d in decisions_of(snap) if d.get("id") == did), None)


def versions_of(t) -> list:
    preview = t.get("preview") if isinstance(t.get("preview"), dict) else {}
    return [v for v in listof(preview.get("versions")) if isinstance(v, dict)]


def latest_version(t):
    vs = versions_of(t)
    return vs[-1] if vs else None


def counts(snap, state) -> int:
    c = (snap or {}).get("counts")
    v = c.get(state) if isinstance(c, dict) else None
    return v if isinstance(v, int) else 0


def slots(snap) -> dict:
    s = (snap or {}).get("slots")
    return s if isinstance(s, dict) else {}


def slot_used(snap) -> int:
    total = 0
    for p in POOLS:
        sl = slots(snap).get(p)
        u = sl.get("used") if isinstance(sl, dict) else None
        total += u if isinstance(u, int) else 0
    return total


def open_decisions(snap) -> list:
    return [d for d in decisions_of(snap) if d.get("state") == "OPEN" and not listof(d.get("comments"))]


def reviewing_decisions(snap) -> list:
    return [d for d in decisions_of(snap) if d.get("state") == "OPEN" and listof(d.get("comments"))]


def awaiting(snap) -> list:
    return [t for t in tasks_of(snap) if t.get("state") == "AWAITING_APPROVAL"]


def pending_away(snap) -> list:
    return [x for x in listof((snap or {}).get("away_log")) if isinstance(x, dict) and x.get("reviewed") is None]


def can_revise_auto_preview(t, version) -> bool:
    preview = t.get("preview") if isinstance(t.get("preview"), dict) else {}
    latest = latest_version(t)
    return (t.get("state") != "CANCELLED" and preview.get("approved") == version
            and latest is not None and latest.get("n") == version)


def is_done(t) -> bool:
    return t.get("state") in ("COMPLETED", "CANCELLED")


def in_filter(t, f) -> bool:
    """Mod ``inFilter`` with no observed design review run (``reviewing`` is always false)."""
    state = t.get("state")
    return (f == "all" or (f == "active" and state in ACTIVE)
            or (f == "waiting" and (state in WAITING or bool(listof(t.get("decisions_open")))))
            or (f == "blocked" and state == "BLOCKED") or (f == "done" and state in ("COMPLETED", "CANCELLED")))


def _priority(t) -> int:
    p = t.get("priority")
    return p if isinstance(p, int) and not isinstance(p, bool) else 0


def sort_tasks(tasks) -> list:
    """Mod ``compareTasks``: ORDER → runnable first → higher priority. Stable like Array.sort."""
    return sorted(tasks, key=lambda t: (ORDER.get(t.get("state"), 9), -int(bool(t.get("runnable"))), -_priority(t)))


def progress(snap):
    live = len([t for t in tasks_of(snap) if t.get("state") != "CANCELLED"])
    done = snap.get("completed") if isinstance(snap.get("completed"), int) else 0
    return done, live, (int(math.floor(done / live * 100 + 0.5)) if live else None)


def bottlenecks(snap) -> list:
    out = []
    impl = slots(snap).get("implement")
    ready_waiting = len([t for t in tasks_of(snap) if t.get("state") in ("READY", "RETRY")
                         and "슬롯" in text_of(t.get("waiting"))])
    if isinstance(impl, dict) and ready_waiting > 0:
        out.append(f"구현 슬롯 {impl.get('used') or 0}/{impl.get('limit')} 가득, 준비된 작업 {ready_waiting}개 대기")
    verify = slots(snap).get("verify")
    if isinstance(verify, dict) and isinstance(verify.get("limit"), int) and counts(snap, "VERIFYING") > verify["limit"]:
        out.append(f"검증 대기 {counts(snap, 'VERIFYING')}개 > 검증 슬롯 {verify['limit']}")
    if counts(snap, "READY_TO_MERGE") > 1:
        out.append(f"통합 대기 {counts(snap, 'READY_TO_MERGE')}개 (통합은 한 번에 하나)")
    user_wait = len(awaiting(snap)) + len(open_decisions(snap))
    if user_wait > 0:
        out.append(f"사용자 검토·결정 대기 {user_wait}건")
    if counts(snap, "BLOCKED") > 0:
        out.append(f"보류 {counts(snap, 'BLOCKED')}개")
    paused = snap.get("paused")
    if paused:
        out.append(f"새 배정 일시 중지: {text_of(paused.get('reason') if isinstance(paused, dict) else '')}")
    return out


def stuck_reason(snap, now_ms):
    """Mod ``stuckReason`` without runs. Returns (text, tab) or None; the "→ N 탭" hint becomes a tab link."""
    live = [t for t in tasks_of(snap) if t.get("state") not in ("COMPLETED", "CANCELLED")]
    if not live or slot_used(snap) or any(t.get("runnable") for t in tasks_of(snap)):
        return None
    at = ms(snap.get("generated_at"))
    if at is None or now_ms - at < STUCK_MS:
        return None
    dec = [text_of(d.get("id")) for d in open_decisions(snap)]
    wait = [text_of(t.get("id")) for t in awaiting(snap)]
    parts = ([f"결정 {','.join(dec)}"] if dec else []) + ([f"승인 {','.join(wait)}"] if wait else [])
    if parts:
        return f"사용자 답 필요: {' · '.join(parts)}", "decisions"
    blocked = [text_of(t.get("id")) for t in live if t.get("state") == "BLOCKED"]
    if len(blocked) == len(live):
        return f"남은 작업이 모두 보류: {','.join(blocked)}", "tasks"
    return "manager가 다음 일을 배정하지 않고 있다(manager 창 확인)", None


def comparison_href(d):
    """Mod ``comparisonHref``: only a ui decision whose href names this decision and a 64-hex digest."""
    href = (d.get("comparison") or {}).get("href") if isinstance(d.get("comparison"), dict) else None
    did = d.get("id")
    if (d.get("kind") == "ui" and isinstance(href, str) and isinstance(did, str) and ID_RE.match(did)
            and COMPARISON_RE.match(href) and href[len("decision-comparisons/"):-70] == did):
        return href
    return None


def decision_policy_value(snap) -> str:
    p = snap.get("decision_policy")
    if p in DECISION_MODES:
        return p
    return "away" if snap.get("away") else "direct"


def cost_text(t) -> str:
    a, b = ms(t.get("started")), ms(t.get("completed"))
    return f"⏱ {fmt_dur(b - a)}" if a is not None and b is not None and b >= a else ""


def merge_range(message: str) -> str:
    m = re.search(r"([0-9a-f]{7,40})\s*->\s*([0-9a-f]{7,40})", message)
    return f"{short(m.group(1))} → {short(m.group(2))}" if m else message.split("\n")[0]


def backlog_rank(kind: str) -> int:
    if re.search("사용자", kind) and not re.search("결정|승인", kind):
        return 0
    return 1 if re.search("결정|승인|정할", kind) else 2


BACKLOG_MARK = (("▶ ", "warn"), ("? ", "warn"), ("· ", "dim"))


def owner_label(kind) -> str:
    return OWNER_LABELS.get(kind, text_of(kind))


# ---------------------------------------------------------------- actions

class Ctx:
    """Inputs shared by the tab builders."""

    def __init__(self, snap, server, owner, now_ms, action_log, preview_links):
        self.snap = snap
        self.server = server
        self.owner = owner or {}
        self.now_ms = now_ms
        self.action_log = list(action_log or [])
        self.preview_links = preview_links or {}
        self.mode = server.get("mode")
        self.can = self.mode in ("write", "test")
        self.by = "web-test" if self.mode == "test" else "web"

    def tail(self) -> str:
        if self.mode == "write":
            return f" · 사용자 세션 {self.server.get('session_id')}로 실행"
        if self.mode == "test":
            return " · 테스트 모드"
        return ""


def make_action(ctx, aid, kind, label, endpoint, body=None, *, method="POST", style="default", steps=1, change=True,
                in_detail=False, input=None, select=None, confirm=None, record=None, open_=False) -> dict:
    return {"id": aid, "kind": kind, "label": label, "style": style, "method": method, "endpoint": endpoint,
            "body": body if body is not None else {}, "steps": steps, "change": change, "in_detail": in_detail,
            "input": input, "select": select, "confirm": confirm,
            "record": (record + ctx.tail()) if (change and record) else None, "open": open_}


def change_action(ctx, aid, kind, label, body, record, **kw):
    """A state-changing action, or None in read-only mode (Mod ``allowActions=false`` hides them)."""
    if not ctx.can:
        return None
    return make_action(ctx, aid, kind, label, f"/api/actions/{kind}", body, record=record, **kw)


def revise_action(ctx, aid, task, version):
    return change_action(
        ctx, aid, "revise", f"v{version} 수정 요청", {"task": task, "version": version},
        f"기록: 미리보기 {task} v{version} 수정 요청 · by {ctx.by}", steps=2,
        input={"field": "feedback", "label": f"v{version} 수정 요청", "placeholder": "무엇을 바꿀지 쓰고 Enter",
               "max": 8000},
        confirm={"text": '수정 요청으로 보낼까? "{text}"', "ok": "수정 요청 보내기", "cancel": "취소"})


def compact(acts) -> list:
    return [a for a in acts if a is not None]


def read_only_notice(ctx):
    return notice("read_only", f"읽기 전용: {ctx.server.get('read_only_reason') or '-'}. 상태를 바꾸는 버튼은 숨겼다")


# ---------------------------------------------------------------- header (Mod headerLines)

def header_blocks(ctx, meta) -> list:
    snap = ctx.snap
    stale = meta.get("state") == "stale"
    project = snap.get("project") if isinstance(snap.get("project"), dict) else {}
    integ = snap.get("integration") if isinstance(snap.get("integration"), dict) else {}
    first = [seg("✦ ASTERBRAID ", "accent", True),
             seg(f"{text_of(project.get('name'))} · {integ.get('branch') or '통합 브랜치 없음'} {short(integ.get('head'))}",
                 "dim")]
    owner = ctx.owner
    if not owner.get("known"):
        first.append(seg(" · 실행 소유자 확인 못 함", "warn", False, "agents"))
    elif owner.get("kind") != "legacy-claude":
        first.append(seg(f" · 실행 소유자 {owner.get('label')}", "info", True, "agents"))
    first.append(seg("  "))
    first.append(seg("✗ 갱신 실패", "err", True) if stale
                 else seg("실시간 · 변화 ", "ok", ago=snap.get("generated_at")))
    out = [line(*first)]
    done, of, pct = progress(snap)
    out.append({"type": "bars", "items": [{"label": "진행", "ratio": (done / of) if of else 0,
                                           "text": f"{done}/{of} 완료" + (f" {pct}% (작업 수 기준)" if pct is not None else "")}]})
    out.append(line(seg(f"배정 {slot_used(snap)} · 검증 {counts(snap, 'VERIFYING')} · 통합 대기 "
                        f"{counts(snap, 'READY_TO_MERGE')}", "dim")))
    stuck = stuck_reason(snap, ctx.now_ms)
    if stuck:
        since = ms(snap.get("generated_at"))
        out.append(line(seg(f"■ 멈춤 {fmt_dur(ctx.now_ms - (since if since is not None else ctx.now_ms))}째 — {stuck[0]}",
                            "err", True, stuck[1])))
    wait, dec = len(awaiting(snap)), len(open_decisions(snap))
    if wait or dec:
        out.append(line(seg(f"▶ 사용자 차례: 미리보기 승인 {wait} · 결정 {dec}", "warn", True, "decisions")))
    away = snap.get("away")
    if away:
        previews = isinstance(away, dict) and away.get("previews")
        out.append(line(seg(f"☾ 자리 비움 중{' · 미리보기 자동 승인' if previews else ''}", "info", True, "commands")))
    elif pending_away(snap):
        out.append(line(seg(f"☾ 자리 비운 동안 정한 것 {len(pending_away(snap))}건 확인", "info", True, "decisions")))
    if snap.get("decision_policy") == "all" and not away:
        out.append(line(seg("✦ 결정 전부 위임 중 (안전 게이트 유지)", "info")))
    paused = snap.get("paused")
    if paused:
        reason = paused.get("reason") if isinstance(paused, dict) else ""
        out.append(line(seg(f"⏸ 새 배정 일시 중지: {text_of(reason)}", "warn", False, "commands")))
    if counts(snap, "BLOCKED"):
        out.append(line(seg(f"✗ 보류 {counts(snap, 'BLOCKED')}건", "err", True, "tasks")))
    warns = [a for a in listof(snap.get("anomalies")) if isinstance(a, dict)]
    for w in warns[:2]:
        out.append(line(seg(f"⚠ {text_of(w.get('text'))}", "warn")))
    if len(warns) > 2:
        out.append(line(seg(f"⚠ 외 {len(warns) - 2}건", "warn", False, "activity")))
    if stale:
        out.append(notice("error", f"{meta.get('error') or '스냅샷 읽기 실패'} (이전 화면을 보이는 중)"))
    out.extend(server_notices(ctx))
    return out


def server_notices(ctx) -> list:
    if ctx.mode == "read-only":
        return [notice("read_only", f"읽기 전용: {ctx.server.get('read_only_reason') or '-'}")]
    if ctx.mode == "test":
        return [notice("warn", "테스트 모드: 기록 이름 web-test")]
    return []


# ---------------------------------------------------------------- overview (Mod overviewLines)

def backlog_pointer(snap):
    return line(seg(f"☰ 남은 일 {len(listof(snap.get('backlog')))}건", "info", True, "backlog"))


def overview_blocks(ctx) -> list:
    snap = ctx.snap
    out = [section("작업")]
    ordered = sort_tasks([t for t in tasks_of(snap) if t.get("state") != "CANCELLED"])
    live = [t for t in ordered if t.get("state") != "COMPLETED"]
    done_n = len(ordered) - len(live)
    shown = live if live else ordered
    if not ordered:
        out.append(line(seg("등록된 작업이 없다. manager가 sched add로 등록한다", "dim")))
    for t in shown[:OVERVIEW_SHOWN]:
        sym, label, tone = mark(t.get("state"))
        state = t.get("state")
        latest = latest_version(t)
        dec_open = listof(t.get("decisions_open"))
        if dec_open:
            who = f"결정 대기 {','.join(text_of(x) for x in dec_open)}"
        elif state == "AWAITING_APPROVAL" and latest:
            who = f"v{latest.get('n')} 검토 대기"
        elif state in RUNNING_STATES:
            who = f"배정 {t['agent']}" if t.get("agent") else "배정됨"
        elif state == "BLOCKED":
            who = text_of(t.get("reason"))
        elif state == "COMPLETED":
            who = ""
        else:
            who = "시작 가능" if t.get("runnable") else text_of(t.get("waiting"))
        who_tone = "info" if state in RUNNING_STATES else "warn" if state == "BLOCKED" else "dim"
        out.append(item(text_of(t.get("id")), [
            seg(f"{sym} ", tone, False, "tasks"), seg(f"{text_of(t.get('id'))} ", "plain", True),
            seg(f"{label} ", tone), seg(f"{text_of(t.get('title'))} ", "dim" if state == "COMPLETED" else "plain"),
            seg(who, who_tone)]))
    if len(shown) > OVERVIEW_SHOWN:
        out.append(line(seg(f"  외 {len(shown) - OVERVIEW_SHOWN}개", "dim", False, "tasks")))
    if live and done_n:
        out.append(line(seg(f"✓ 완료 {done_n}개", "dim", False, "tasks")))
    notes = [n for n in listof(snap.get("notes")) if isinstance(n, dict)]
    if notes:
        note = notes[-1]
        out.append(section(f"manager · {text_of(note.get('kind'))}" + (f" · {note['task']}" if note.get("task") else "")))
        out.append(line(seg(text_of(note.get("text")))))
    b = bottlenecks(snap)
    if b:
        out.append(section("병목"))
        out.extend(line(seg(f"· {x}", "warn")) for x in b)
    events = [e for e in listof(snap.get("events")) if isinstance(e, dict)]
    if events:
        out.append(section("최근 변화"))
        for ev in reversed(events[-3:]):
            sym, label, tone = mark(ev.get("to"))
            out.append(line(seg(f"{sym} ", tone),
                            seg(f"{text_of(ev.get('task'))} {mark(ev.get('from'))[1]}→{label} ", "plain", True),
                            seg("", "dim", ago=text_of(ev.get("at")) or None),
                            seg(f" · {ev['reason']}" if ev.get("reason") else "", "dim")))
    if listof(snap.get("backlog")):
        out.append(backlog_pointer(snap))
    return out


# ---------------------------------------------------------------- tasks (Mod queueLines / timelineLines)

def kv(label, value, tone="plain"):
    return line(seg(f"{label} ", "dim"), seg(value, tone))


def task_detail(t) -> list:
    out = []
    if t.get("branch"):
        out.append(kv("브랜치", text_of(t["branch"])))
    if t.get("worktree"):
        out.append(kv("worktree", text_of(t["worktree"])))
    out.append(kv("담당", ", ".join(text_of(p) for p in listof(t.get("paths")))))
    if listof(t.get("forbid")):
        out.append(kv("금지", ", ".join(text_of(p) for p in listof(t.get("forbid")))))
    out.append(kv("완료 기준", text_of(t.get("criteria"))))
    notes = listof(t.get("notes"))
    if t.get("design_depth"):
        out.append(kv("설계", f"{t['design_depth']}" + (f" · 노트 {text_of(notes[-1])}" if notes else "")))
    elif notes:
        out.append(kv("노트", text_of(notes[-1])))
    rv = t.get("design_review")
    if isinstance(rv, dict) and rv:
        verdict = text_of(rv.get("verdict"))
        text = verdict + (f" · {rv['by']}" if rv.get("by") else "") + (f" · 결정 {rv['decision']}" if rv.get("decision") else "") \
            + (f" · {rv['notes']}" if rv.get("notes") else "")
        out.append(kv("설계 검토", text, "ok" if verdict == "PASS" else "err" if verdict == "FAIL" else "plain"))
    elif t.get("review_pending"):
        out.append(kv("설계 검토", "기다리는 중(구현 전에 PASS가 필요하다)", "warn"))
    out.append(kv("배정", f"{t.get('agent') or '-'} · 시도 {t.get('attempts') or 0}"))
    if t.get("reason"):
        out.append(kv("사유", text_of(t["reason"])))
    return out


def task_item(ctx, t) -> dict:
    snap = ctx.snap
    sym, label, tone = mark(t.get("state"))
    tid = text_of(t.get("id"))
    segs = [seg(f"{sym} ", tone), seg(f"{tid} ", "plain", True), seg(f"{label} ", tone),
            seg(f"p{_priority(t)} {text_of(t.get('risk'))}/{text_of(t.get('profile'))} ↻{t.get('retries') or 0} ", "dim")]
    if t.get("profile") == "fast":
        segs.append(seg("작게 ", "accent"))
    segs.append(seg(text_of(t.get("title"))))
    cost = cost_text(t) if t.get("state") == "COMPLETED" else ""
    if cost:
        segs.append(seg(f"  {cost}", "dim"))
    sub = []
    dec_open = listof(t.get("decisions_open"))
    why = f"결정 대기 {','.join(text_of(x) for x in dec_open)}" if dec_open else t.get("waiting")
    if why:
        sub.append([seg(f"⋯ {text_of(why)}", "ok" if t.get("runnable") else "warn")])
    elif t.get("runnable"):
        pool = t.get("pool")
        sub.append([seg(f"▶ {POOL_LABEL.get(pool, text_of(pool))} 시작 가능", "ok")])
    deps = listof(t.get("deps"))
    if deps:
        parts = []
        for d in deps:
            dt = task_by_id(snap, d)
            parts.append(f"{text_of(d)}{mark(dt.get('state') if dt else '')[0]}")
        sub.append([seg(f"← {' '.join(parts)}", "dim")])
    detail = task_detail(t)
    acts = []
    if t.get("state") in PRIORITY_STATES and ctx.can:
        p = _priority(t)
        detail.append(line(seg(f"우선순위 p{p}"), seg(" · 높을수록 먼저 배정", "dim")))
        acts.append(change_action(ctx, f"priority:{tid}:up", "priority", "▲", {"task": tid, "delta": 1},
                                  f"기록: {tid} 우선순위 {p} → {p + 1}", in_detail=True))
        acts.append(change_action(ctx, f"priority:{tid}:down", "priority", "▼", {"task": tid, "delta": -1},
                                  f"기록: {tid} 우선순위 {p} → {p - 1}", in_detail=True))
    if t.get("state") == "BLOCKED" and ctx.can:
        detail.append(line(seg("원인이 풀렸을 때만 누른다. manager가 다시 배정한다", "dim")))
        acts.append(change_action(ctx, f"unblock:{tid}", "unblock", "보류 해제", {"task": tid},
                                  f"기록: {tid} 보류 해제(manager가 다시 배정한다)", in_detail=True))
    if listof(t.get("notes")):
        acts.append(make_action(ctx, f"doc:{tid}", "doc", "문서 보기", f"/api/doc?task={tid}", {}, method="GET",
                                change=False, in_detail=True))
    return item(tid, segs, sub, detail, compact(acts))


def tasks_blocks(ctx, opts) -> list:
    snap = ctx.snap
    out = [] if ctx.can else [read_only_notice(ctx)]
    if opts["mode"] == "timeline":
        out.extend(timeline_blocks(ctx))
        return out
    f = opts["filter"]
    matched = [t for t in tasks_of(snap) if in_filter(t, f)]
    if not matched:
        out.append(line(seg("해당하는 작업이 없다", "dim")))
    else:
        live = sort_tasks([t for t in matched if not is_done(t)])
        done = sorted([t for t in matched if is_done(t)],
                      key=lambda t: text_of(t.get("completed") or t.get("updated")), reverse=True)
        show_done = f == "done" or opts["done"]
        out.extend(task_item(ctx, t) for t in live)
        if done and f != "done":
            cancelled = len([t for t in done if t.get("state") == "CANCELLED"])
            out.append(line(seg(f"완료 {len(done) - cancelled}" + (f" · 취소 {cancelled}" if cancelled else "")
                                + ("" if show_done else " (접힘)"), "accent", True)))
        if show_done:
            out.extend(task_item(ctx, t) for t in done[:DONE_SHOWN])
            if len(done) > DONE_SHOWN:
                out.append(line(seg(f"  이전 {len(done) - DONE_SHOWN}개는 sched status로 본다", "dim")))
    if listof(snap.get("backlog")):
        out.append(backlog_pointer(snap))
    return out


def timeline_blocks(ctx) -> list:
    tasks = [t for t in tasks_of(ctx.snap) if listof(t.get("timeline"))][:TIMELINE_ROWS]
    if not tasks:
        return [line(seg("기록된 상태 변화가 없다", "dim"))]
    starts = []
    for t in tasks:
        first = listof(t.get("timeline"))[0]
        at = ms(first.get("start")) if isinstance(first, dict) else None
        starts.append((at if at is not None else ctx.now_ms, first.get("start") if isinstance(first, dict) else None))
    earliest = min(starts, key=lambda x: x[0])
    rows = []
    for t in tasks:
        spans = []
        for s in listof(t.get("timeline")):
            if not isinstance(s, dict):
                continue
            spans.append({"state": text_of(s.get("state")), "char": LANE.get(s.get("state"), "?"),
                          "start": s.get("start"), "end": s.get("end")})
        rows.append({"id": text_of(t.get("id")), "tone": mark(t.get("state"))[2], "spans": spans})
    return [{"type": "timeline", "from": earliest[1] if earliest[1] and ms(earliest[1]) is not None else iso_utc(earliest[0]),
             "to": iso_utc(ctx.now_ms), "rows": rows, "legend": TIMELINE_LEGEND}]


# ---------------------------------------------------------------- agents (PARITY §3.3·§6)

def agents_blocks(ctx) -> list:
    snap, owner = ctx.snap, ctx.owner
    out = [notice("unsupported", UNSUPPORTED_AGENTS), section("실행 소유자")]
    if owner.get("known"):
        out.append(line(seg(text_of(owner.get("label")), "info", True)))
        out.append(line(seg("epoch ", "dim"), seg(text_of(owner.get("epoch")))))
        out.append(line(seg("이름 ", "dim"), seg(text_of(owner.get("id")) or "-")))
        out.append(line(seg("잡은 시각 ", "dim"), seg("" if owner.get("acquired_at") else "-", ago=owner.get("acquired_at"))))
        out.append(line(seg("마지막 쓰기 ", "dim"),
                        seg("" if owner.get("last_write_at") else "-", ago=owner.get("last_write_at"))))
        out.append(line(seg("호출자 확인 ", "dim"), seg("켜짐" if owner.get("enforced") else "꺼짐")))
        if owner.get("kind") == "native-agy":
            out.append(line(seg("agy 단독판(실험적). high 위험 작업은 통합 전에 사용자 확인 결정이 열린다", "dim")))
    else:
        out.append(line(seg(f"실행 소유자를 확인하지 못했다: {text_of(owner.get('error'))}", "warn")))
    out.append(section("슬롯을 잡은 작업 (배정 기록)"))
    n = 0
    for t in tasks_of(snap):
        state = t.get("state")
        sym, _label, tone = mark(state)
        tid = text_of(t.get("id"))
        if state in RUNNING_STATES:
            pool = RUNNING_STATES[state]
            attempts = t.get("attempts") if isinstance(t.get("attempts"), int) else 0
            out.append(line(seg(f"{sym} ", tone), seg(f"{tid} ", "plain", True),
                            seg(POOL_LABEL[pool] + (f" {attempts}회차" if attempts > 1 else "") + " · "),
                            seg(f"배정 {t.get('agent') or '-'}", "dim"), seg(" · 시작 ", "dim", ago=t.get("updated"))))
            n += 1
        elif state == "VERIFYING" and listof(t.get("verifiers_assigned")):
            names = ", ".join(text_of(v) for v in listof(t.get("verifiers_assigned")))
            out.append(line(seg(f"{sym} ", tone), seg(f"{tid} ", "plain", True), seg(f"검증 배정 {names}")))
            n += 1
    if not n:
        out.append(line(seg("슬롯을 잡은 작업이 없다", "dim")))
    return out


# ---------------------------------------------------------------- decisions (register.tsx decisions, awayLines)

def decision_title(d) -> list:
    tasks = ",".join(text_of(x) for x in listof(d.get("tasks"))) or "-"
    out = [seg(f"? {text_of(d.get('id'))} ", "warn", True), seg(text_of(d.get("title"))),
           seg(f" · {text_of(d.get('kind'))} · 작업 {tasks}", "dim")]
    if d.get("hold") == "merge":
        out.append(seg(" · 통합만 대기(구현은 진행)", "info"))
    if d.get("ask_user"):
        out.append(seg(" · 직접 정함", "warn"))
    if d.get("user_only"):
        out.append(seg(" · 사용자만 답함(위임 불가)", "warn", True))
    return out


def options_of(d) -> list:
    return [o for o in listof(d.get("options")) if isinstance(o, dict)]


def decision_card(ctx, d) -> list:
    did = text_of(d.get("id"))
    out = [line(seg(text_of(d.get("question"))))]
    hold = d.get("auto_hold")
    if isinstance(hold, dict):
        out.append(line(seg(f"agy 단독 high 작업 통합 확인 · 작업 {text_of(hold.get('task'))} · 커밋 "
                            f"{text_of(hold.get('sha'))[:10]}", "info")))
    if comparison_href(d):
        out.append(actions_block([make_action(ctx, f"comparison:{did}", "comparison", "비교 화면 열기", "/api/comparison",
                                              {"decision": did}, change=False, open_=True)]))
    rec = d.get("recommend")
    for o in options_of(d):
        key = text_of(o.get("key"))
        out.append(line(seg(f"  {key}{' ★추천' if key == rec else ''} ", "ok" if key == rec else "plain", True),
                        seg(text_of(o.get("label")))))
        if o.get("pros") or o.get("cons"):
            out.append(line(seg(f"    + {o.get('pros') or '-'}  − {o.get('cons') or '-'}", "dim")))
    if d.get("why"):
        out.append(line(seg(f"추천 이유: {text_of(d['why'])}", "dim")))
    if d.get("replaces"):
        for c in listof(d.get("prior_comments")):
            if isinstance(c, dict):
                out.append(line(seg(f"  ↺ {text_of(d['replaces'])} 대신 · 반영한 의견: ", "info"), seg(text_of(c.get("note")))))
    for c in listof(d.get("comments")):
        if isinstance(c, dict):
            out.append(line(seg("  ✎ 내 의견: ", "info", True), seg(text_of(c.get("note"))),
                            seg(" · manager 확인 대기", "dim")))
    comment = change_action(
        ctx, f"decide-comment:{did}", "decide-comment", "다른 안·의견", {"decision": did},
        f"기록: 결정 {did}에 의견(결정은 열린 채) · by {ctx.by}", steps=2,
        input={"field": "note", "label": "다른 안·의견", "placeholder": "예: 상한 500개, 넘으면 경고만. Enter", "max": 8000},
        confirm={"text": f'{did}에 의견으로 남길까? "{{text}}" (결정은 열린 채로, manager가 반영해 다시 연다)',
                 "ok": "의견 남기기", "cancel": "취소"})
    if comment:
        out.append(actions_block([comment]))
    user_only = " · 사용자 확인 필요 결정" if d.get("user_only") else ""
    picks = compact(change_action(ctx, f"decide-answer:{did}:{text_of(o.get('key'))}", "decide-answer",
                                  f"{text_of(o.get('key'))} 선택", {"decision": did, "choice": text_of(o.get("key"))},
                                  f"기록: 결정 {did} → {text_of(o.get('key'))} · by {ctx.by}{user_only}")
                    for o in options_of(d))
    if picks:
        out.append(actions_block(picks))
    return out


def preview_link_action(ctx, aid, task, v):
    """LINK to a managed preview file, or an error line when the file breaks the §5.4.1 rules."""
    link = ctx.preview_links.get(text_of(v.get("file")))
    if link and link.get("href"):
        return make_action(ctx, aid, "preview", f"열기 v{v.get('n')}", link["href"], {}, method="LINK", change=False)
    return line(seg((link or {}).get("error") or f"등록된 미리보기 폴더 밖의 파일이라 열지 않는다: {text_of(v.get('file'))}",
                    "err"))


def away_group_lines(ctx, e) -> list:
    """Mod ``awayLines(open=true)`` without width handling."""
    snap = ctx.snap
    key = text_of(e.get("key"))
    if e.get("kind") == "decision":
        d = decision_by_id(snap, key)
        choice = e.get("choice") if e.get("choice") is not None else (d or {}).get("choice")
        pick = next((o for o in options_of(d) if o.get("key") == choice), None) if d else None
        out = [[seg(f"결정 {key} ", "plain", True), seg(text_of((d or {}).get("title") or e.get("text")))],
               [seg(f"    → {text_of(pick.get('key'))}: {text_of(pick.get('label'))}" if pick else f"    → {text_of(e.get('text'))}",
                    "ok")]]
        if d:
            out.append([seg(f"    질문: {text_of(d.get('question'))}", "dim")])
            for o in options_of(d):
                if pick is not None and o.get("key") == pick.get("key"):
                    continue
                cons = f" (단점: {o['cons']})" if o.get("cons") else ""
                out.append([seg(f"    다른 안 {text_of(o.get('key'))}: {text_of(o.get('label'))}{cons}", "dim")])
            if d.get("why"):
                out.append([seg(f"    추천 이유: {text_of(d['why'])}", "dim")])
            tasks = ", ".join(text_of(x) for x in listof(d.get("tasks"))) or "-"
            out.append([seg(f"    종류 {text_of(d.get('kind'))} · 작업 {tasks}", "dim")])
        return out
    t = task_by_id(snap, key)
    version = e.get("version")
    if version is None:
        version = ((t or {}).get("preview") or {}).get("approved") if isinstance((t or {}).get("preview"), dict) else None
    return [[seg(f"미리보기 {key} ", "plain", True), seg(text_of((t or {}).get("title") or e.get("text")))],
            [seg(f"    → v{'?' if version is None else version} 자동 승인", "ok")]]


def decisions_blocks(ctx, opts) -> list:
    snap = ctx.snap
    out = [] if ctx.can else [read_only_notice(ctx)]
    out.append(actions_block([make_action(ctx, "dashboard:decisions", "dashboard", "미리보기 대시보드 열기",
                                          "/api/dashboard", {}, change=False, open_=True)]))
    opened = open_decisions(snap)
    out.append(section(f"사용자 결정 {len(opened)}건"))
    if not opened:
        out.append(line(seg("열린 결정이 없다", "dim")))
    for d in opened:
        out.append(group(f"dec:{text_of(d.get('id'))}", decision_title(d), decision_card(ctx, d)))
    reviewing = reviewing_decisions(snap)
    if reviewing:
        out.append(section(f"의견 검토 중 {len(reviewing)}건 (manager가 반영해 다시 연다)"))
    for d in reviewing:
        comments = [c for c in listof(d.get("comments")) if isinstance(c, dict)]
        last = text_of(comments[-1].get("note")) if comments else ""
        out.append(line(seg(f"✎ {text_of(d.get('id'))} ", "info", True), seg(text_of(d.get("title"))),
                        seg(f" · 내 의견: {last}", "dim")))
        out.append(group(f"dec:{text_of(d.get('id'))}", decision_title(d), decision_card(ctx, d), collapsed=True,
                         toggle=["선택지 보기·바로 선택", "접기"]))
    waiting = awaiting(snap)
    out.append(section(f"미리보기 검토 {len(waiting)}건"))
    if not waiting:
        out.append(line(seg("검토를 기다리는 미리보기가 없다", "dim")))
    for t in waiting:
        v = latest_version(t)
        if not v:
            continue
        tid = text_of(t.get("id"))
        n = v.get("n")
        sha = text_of(v.get("sha256"))
        title = [seg(f"? {tid} ", "warn", True), seg(text_of(t.get("title"))),
                 seg(f" · v{n} {sha[:10]} · {text_of(v.get('summary'))}", "dim")]
        blocks = []
        feedback = [f for f in listof((t.get("preview") or {}).get("feedback")) if isinstance(f, dict)]
        if feedback:
            blocks.append(line(seg(f"  이전 요청(v{feedback[-1].get('on')}): {text_of(feedback[-1].get('text'))}", "dim")))
        link = preview_link_action(ctx, f"open:{tid}", tid, v)
        if link.get("type") == "line":
            blocks.append(link)
            link = None
        acts = compact([link, change_action(ctx, f"approve:{tid}", "approve", f"승인 v{n}", {"task": tid, "version": n},
                                            f"기록: 미리보기 {tid} v{n} 승인(sha {sha[:16]}) · by {ctx.by}",
                                            style="primary"),
                        revise_action(ctx, f"revise:{tid}", tid, n)])
        if acts:
            blocks.append(actions_block(acts))
        out.append(group(f"pv:{tid}", title, blocks))
    pend = pending_away(snap)
    if pend:
        out.append(section(f"☾ 자리 비운 동안 자동으로 정한 것 {len(pend)}건"))
        keep_all = change_action(ctx, "away-review-all", "away-review-all", "모두 이대로 둠",
                                 {"keys": [text_of(x.get("key")) for x in pend]},
                                 f"기록: 자동 결정 {len(pend)}건 모두 이대로 둠")
        if keep_all:
            out.append(actions_block([keep_all]))
        for x in (pend if opts["away_all"] else pend[-AWAY_SHOWN:]):
            key = text_of(x.get("key"))
            lines = away_group_lines(ctx, x)
            is_decision = x.get("kind") == "decision"
            out.append(group(f"away:{key}", lines[0], [line(*segs) for segs in lines[1:]],
                             collapsed=is_decision, toggle=["자세히", "접기"] if is_decision else None))
            acts = [change_action(ctx, f"away-keep:{key}", "away-review", "이대로 둠", {"key": key, "mode": "keep"},
                                  f"기록: 자동 결정 {key} 이대로 둠")]
            if is_decision:
                acts.append(change_action(ctx, f"away-redo:{key}", "away-review", "다시 정하기", {"key": key, "mode": "redo"},
                                          f"기록: 자동 결정 {key} 다시 정하기(새 결정을 연다)"))
            version = x.get("version")
            if x.get("kind") == "preview" and isinstance(version, int) and version:
                t = task_by_id(snap, key)
                if t and can_revise_auto_preview(t, version):
                    acts.append(revise_action(ctx, f"away-revise:{key}", key, version))
                v = next((v for v in versions_of(t or {}) if v.get("n") == version), None)
                if v:
                    link = preview_link_action(ctx, f"away-open:{key}", key, v)
                    if link.get("type") == "line":
                        out.append(link)
                    else:
                        acts.append(link)
            acts = compact(acts)
            if acts:
                out.append(actions_block(acts))
        if len(pend) > AWAY_SHOWN:
            out.append(line(seg("최근 것만 보기" if opts["away_all"] else f"모두 보기 ({len(pend)}건)", "info")))
    return out


# ---------------------------------------------------------------- git / metrics (Mod gitLines, metricLines)

def git_blocks(ctx) -> list:
    snap = ctx.snap
    integ = snap.get("integration") if isinstance(snap.get("integration"), dict) else {}
    out = [section("통합")]
    queue = [t for t in tasks_of(snap) if t.get("state") in ("READY_TO_MERGE", "MERGING")]
    qtext = " → ".join(f"{mark(t.get('state'))[0]}{text_of(t.get('id'))}" for t in queue) if queue else "비었음"
    out.append(line(seg(f"{integ.get('branch') or '-'} @ {short(integ.get('head'))}", "plain", True),
                    seg(f" · 대기열 {qtext}", "dim")))
    log = [e for e in listof(snap.get("integration_log")) if isinstance(e, dict)][-5:][::-1]
    if not log:
        out.append(line(seg("통합 기록 없음", "dim")))
    for e in log:
        status = text_of(e.get("status"))
        ok = status == "MERGED"
        message = text_of(e.get("message"))
        out.append(line(seg("✓ " if ok else "· " if status == "BUSY" else "✗ ", "ok" if ok else "dim" if status == "BUSY" else "err"),
                        seg(f"{text_of(e.get('task'))} ", "plain", True),
                        seg(merge_range(message) if ok else f"{status} {message.split(chr(10))[0]}", "plain" if ok else "err"),
                        seg("  ", "dim", ago=e.get("time") if isinstance(e.get("time"), str) else None)))
    live = [t for t in tasks_of(snap) if t.get("branch") and t.get("state") != "CANCELLED"
            and not (t.get("state") == "COMPLETED" and t.get("cleaned"))]
    out.append(section("작업 브랜치"))
    if not live:
        out.append(line(seg("없음", "dim")))
    for t in live:
        sym, label, tone = mark(t.get("state"))
        ev = t.get("evidence") if isinstance(t.get("evidence"), dict) else {}
        if t.get("state") == "COMPLETED":
            tail = "정리 가능"
        elif ev.get("valid") is None:
            tail = label
        else:
            tail = f"검증 {ev.get('valid')}/{ev.get('required')}"
        out.append(line(seg(f"{sym} ", tone), seg(f"{text_of(t.get('id'))} ", "plain", True),
                        seg(f"{short(t.get('base'))}→{short(t.get('head'))}  ", "dim"),
                        seg(tail, "dim" if t.get("state") == "COMPLETED" else "plain")))
    out.extend(metric_blocks(snap))
    return out


def metric_blocks(snap) -> list:
    m = snap.get("metrics") if isinstance(snap.get("metrics"), dict) else {}

    def num(k):
        v = m.get(k)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    done, of, _pct = progress(snap)
    out = [section("지표 (스케줄러 기록)")]
    lead, fail = num("avg_lead_time_s"), num("verify_fail_rate")
    parts = [f"완료 {done}/{of}", "" if lead is None else f"평균 리드타임 {fmt_dur(lead * 1000)}",
             f"재시도 {num('retries_total') or 0}", "" if fail is None else f"검증 실패 {int(math.floor(fail * 100 + 0.5))}%",
             f"병합 충돌 {num('merge_conflicts') or 0}", f"통합 테스트 실패 {num('integration_test_failures') or 0}"]
    out.append(line(seg(" · ".join(p for p in parts if p))))
    util = num("implement_slot_utilization")
    peak, lim = num("implement_peak_parallel"), num("implement_slot_limit")
    parts = [f"구현 동시 최대 {'-' if peak is None else peak}/{'-' if lim is None else lim}",
             "" if util is None else f"슬롯 활용 {int(math.floor(util * 100 + 0.5))}%"]
    out.append(line(seg(" · ".join(p for p in parts if p))))
    by_state = m.get("seconds_by_state") if isinstance(m.get("seconds_by_state"), dict) else {}
    pairs = [(k, v) for k, v in by_state.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0]
    pairs = sorted(pairs, key=lambda kv_: -kv_[1])[:6]
    if pairs:
        top = pairs[0][1]
        out.append({"type": "bars", "items": [{"label": mark(k)[1], "ratio": (v / top) if top else 0,
                                               "text": fmt_dur(v * 1000)} for k, v in pairs]})
    out.append(section("이 세션"))
    out.append(notice("unsupported", UNSUPPORTED_SESSION))
    return out


# ---------------------------------------------------------------- activity (Mod activityLines)

def activity_blocks(ctx, opts) -> list:
    snap = ctx.snap
    rows = []  # (at_ms, at_iso, level, text)
    for a in ctx.action_log:
        target = f" {a['target']}" if a.get("target") else ""
        rows.append((ms(a.get("at")) or 0, a.get("at"), "info" if a.get("ok") else "error",
                     f"웹 {text_of(a.get('kind'))}{target}: {text_of(a.get('message'))}"))
    for e in listof(snap.get("events")):
        if not isinstance(e, dict):
            continue
        to = e.get("to")
        level = "error" if to == "BLOCKED" else "warn" if to == "RETRY" else "info"
        reason = f": {e['reason']}" if e.get("reason") else ""
        rows.append((ms(e.get("at")) or 0, e.get("at"), level,
                     f"{text_of(e.get('task'))} {text_of(e.get('from'))}→{text_of(to)}{reason}"))
    for e in listof(snap.get("integration_log")):
        if not isinstance(e, dict):
            continue
        status = text_of(e.get("status"))
        level = "info" if status == "MERGED" else "warn" if status == "BUSY" else "error"
        rows.append((ms(e.get("time")) or 0, e.get("time"), level,
                     f"통합 {status} {text_of(e.get('task'))}: {text_of(e.get('message')).split(chr(10))[0]}"))
    for d in decisions_of(snap):
        if d.get("state") == "ANSWERED":
            rows.append((ms(d.get("answered_at")) or 0, d.get("answered_at"), "info",
                         f"결정 {text_of(d.get('id'))} → {text_of(d.get('choice'))} ({text_of(d.get('by'))})"))
    shown = [r for r in rows if not opts["errors"] or r[2] != "info"]
    shown = sorted(shown, key=lambda r: -r[0])[:ACTIVITY_SHOWN]
    out = [notice("unsupported", UNSUPPORTED_ACTIVITY)]
    if not shown:
        out.append(line(seg("오류·경고가 없다" if opts["errors"] else "활동이 없다", "dim")))
        return out
    for at, at_iso, level, text in shown:
        sym, tone = ("✗ ", "err") if level == "error" else ("! ", "warn") if level == "warn" else ("· ", "dim")
        clean = re.sub(r"\s+", " ", redact(strip_control(text)))
        out.append(line(seg(sym, tone), seg(" ", "dim", ago=at_iso if isinstance(at_iso, str) and ms(at_iso) is not None else None),
                        seg(clean)))
    return out


# ---------------------------------------------------------------- commands (register.tsx commands)

def cli_help_lines(by) -> list:
    sched = "python .claude/hooks/sched.py"
    model = "python .claude/hooks/model_config.py"
    forms = [
        f"{sched} approve ID --version N --sha SHA16 --by {by}",
        f"{sched} revise ID --version N --feedback=… --by {by}",
        f"{sched} decide answer ID --choice=K --by {by}",
        f"{sched} decide comment ID --note=… --by={by}",
        f"{sched} away-review KEY --keep | --redo",
        f"{sched} unblock ID --reason=웹에서 보류 해제",
        f"{sched} pause --reason=웹에서 일시 중지 | resume",
        f"{sched} decision-policy direct|away|all",
        f"{sched} review-mode off|deep|ask",
        f"{sched} limit POOL N",
        f"{sched} priority ID N",
        f"{model} apply JSON --expected JSON",
        f"{model} effort-apply JSON --expected JSON",
    ]
    return [line(seg(f, "dim")) for f in forms]


def commands_blocks(ctx) -> list:
    snap = ctx.snap
    out = [] if ctx.can else [read_only_notice(ctx)]
    out.append(section("화면"))
    out.append(actions_block([
        make_action(ctx, "refresh", "refresh", "새로고침", "/api/refresh", {}, change=False),
        make_action(ctx, "dashboard:commands", "dashboard", "미리보기 대시보드 열기", "/api/dashboard", {}, change=False,
                    open_=True),
        make_action(ctx, "shutdown", "shutdown", "서버 끄기", "/api/shutdown", {}, steps=2, change=False,
                    confirm={"text": "서버를 끌까? 다시 쓰려면 터미널에서 다시 띄운다", "ok": "서버 끄기", "cancel": "취소"}),
    ]))
    out.append(line(seg("갱신 간격은 화면 오른쪽 위에서 바꾼다", "dim")))
    out.append(section("사용자 차례"))
    user_wait = len(awaiting(snap)) + len(open_decisions(snap))
    out.append(line(seg(f"승인·결정 열기 ({user_wait}건)", "warn" if user_wait else "plain", bool(user_wait), "decisions")))
    out.append(line(seg("미리보기 승인·수정 요청과 결정은 그 탭의 버튼으로 한다", "dim")))
    if ctx.can:
        out.append(section("진행"))
        paused = snap.get("paused")
        if paused:
            reason = paused.get("reason") if isinstance(paused, dict) else ""
            out.append(actions_block([change_action(ctx, "resume", "resume", "배정 재개", {}, "기록: 새 배정 재개",
                                                    style="primary")]))
            out.append(line(seg(f"중지됨: {text_of(reason)}", "dim")))
        else:
            out.append(actions_block([change_action(ctx, "pause", "pause", "새 배정 일시 중지", {}, "기록: 새 배정 일시 중지")]))
            out.append(line(seg("실행 중인 에이전트는 계속된다", "dim")))
        current = decision_policy_value(snap)
        out.append(section("사용자 결정 위임"))
        out.append(line(seg(f"현재: {DECISION_LABEL[current]}")))
        out.append(actions_block([change_action(
            ctx, "decision-policy", "decision-policy", "결정 모드", {},
            "기록: 사용자 결정 위임 → 고른 모드(" + "·".join(DECISION_LABEL[m] for m in DECISION_MODES) + ")", steps=2,
            select={"field": "policy", "value": current,
                    "options": [{"value": m, "label": DECISION_LABEL[m], "help": DECISION_HELP[m]} for m in DECISION_MODES]})]))
        out.append(line(seg("고른 뒤 적용해야 바뀐다. 일시 중지·안전 게이트·검증·통합 제한을 바꾸지 않는다.", "dim")))
        out.append(section("설계 검토 (큰 설계를 다른 검토자가 먼저 본다)"))
        mode = snap.get("design_review_mode") or "deep"
        out.append(actions_block([change_action(
            ctx, f"review-mode:{m}", "review-mode", f"● {REVIEW_LABEL[m]}" if m == mode else REVIEW_LABEL[m], {"mode": m},
            f"기록: 설계 검토 → {REVIEW_LABEL[m]}", style="current" if m == mode else "default") for m in REVIEW_MODES]))
        out.append(line(seg("deep 설계는 검토 PASS 뒤 구현한다. 묻기면 manager가 매번 결정으로 묻는다", "dim")))
        out.append(section("동시 실행 한도"))
        for pool in LIMIT_POOLS:
            sl = slots(snap).get(pool) if isinstance(slots(snap).get(pool), dict) else {}
            lim = sl.get("limit")
            shown_lim = lim if isinstance(lim, int) else "?"
            used = f"대기 {sl.get('queued') or 0}" if pool == "verify" else f"{sl.get('used') or 0}"
            out.append(line(seg(f"{POOL_LABEL[pool]} {used}/{shown_lim}")))
            acts = []
            if isinstance(lim, int) and not isinstance(lim, bool):
                for delta, label in ((-1, "−"), (1, "+")):
                    n = min(16, max(1, lim + delta))
                    acts.append(change_action(ctx, f"limit:{pool}:{'down' if delta < 0 else 'up'}", "limit", label,
                                              {"pool": pool, "delta": delta},
                                              f"기록: {POOL_LABEL[pool]} 한도 {lim} → {n}"))
            if compact(acts):
                out.append(actions_block(compact(acts)))
    out.append(group("help", [seg("같은 일을 하는 명령")], cli_help_lines(ctx.by), collapsed=True,
                     toggle=["명령어 보기", "명령어 접기"]))
    return out


# ---------------------------------------------------------------- backlog (Mod backlogLines)

def backlog_blocks(ctx) -> list:
    items = [b for b in listof(ctx.snap.get("backlog")) if isinstance(b, dict)]
    out = [line(seg("읽기 전용: 바꾸려면 manager에게 말한다. 원본 docs/asterbraid/INDEX.md", "dim"))]
    if not items:
        out.append(line(seg("남은 일이 없다. manager가 끝·중간 인계 때 `## 남은 일` 표를 채운다", "dim")))
        return out
    kinds = []
    for b in items:
        k = text_of(b.get("kind")) or "기타"
        if k not in kinds:
            kinds.append(k)
    kinds.sort(key=backlog_rank)
    for k in kinds:
        group_items = [b for b in items if (text_of(b.get("kind")) or "기타") == k]
        sym, tone = BACKLOG_MARK[backlog_rank(k)]
        out.append(section(f"{k} {len(group_items)}건"))
        for b in group_items:
            out.append(line(seg(sym, tone), seg(text_of(b.get("item")))))
            if b.get("source"):
                out.append(line(seg(f"    출처 {text_of(b['source'])}", "dim")))
    return out


# ---------------------------------------------------------------- entry points

def normalize_opts(query) -> dict:
    """Mod ``normalizeView``: unknown values fall back to defaults, unknown keys are ignored."""
    q = query or {}

    def one(k):
        v = q.get(k)
        if isinstance(v, list):
            v = v[0] if v else None
        return v

    tab = one("tab")
    f = one("filter")
    return {"tab": tab if tab in TABS else "overview", "filter": f if f in FILTERS else "all",
            "mode": "timeline" if one("mode") == "timeline" else "list", "done": one("done") == "1",
            "errors": one("errors") == "1", "away_all": one("away_all") == "1"}


def tabs_info(snap) -> list:
    out = []
    for t in TABS:
        badge = None
        if snap is not None and t == "decisions":
            n = len(awaiting(snap)) + len(open_decisions(snap))
            badge = n or None
        elif snap is not None and t == "backlog":
            badge = len(listof(snap.get("backlog"))) or None
        out.append({"id": t, "label": TAB_LABEL[t], "badge": badge})
    return out


def build_view(snap, meta, owner, server, opts, now_ms, action_log=(), preview_links=None) -> dict:
    """The whole ``/api/view`` ``data`` object.

    snap: last good snapshot or None. meta: {"state","generated_at","checked_at","error"}.
    owner: OwnerView. server: {"mode","read_only_reason","by","session_id"}. opts: normalize_opts() result.
    preview_links: {preview file string → {"href": url} | {"error": text}} prepared by the caller.
    """
    ctx = Ctx(snap, server, owner, now_ms, action_log, preview_links)
    tab = opts["tab"]
    done_toggle = bool(snap is not None and tab == "tasks" and opts["filter"] == "all"
                       and any(is_done(t) for t in tasks_of(snap)))
    view = {"tab": tab, "filter": opts["filter"], "mode": opts["mode"], "done": opts["done"], "errors": opts["errors"],
            "away_all": opts["away_all"], "done_toggle": done_toggle}
    data = {"now": iso_utc(now_ms), "server": dict(server), "snapshot": dict(meta), "owner": owner,
            "tabs": tabs_info(snap), "view": view}
    if snap is None:
        data["header"] = [notice("info", MISSING_TEXT)] + server_notices(ctx)
        data["blocks"] = [] if tab == "models" else [notice("info", MISSING_TEXT)]
        return data
    data["header"] = header_blocks(ctx, meta)
    builders = {
        "overview": lambda: overview_blocks(ctx), "tasks": lambda: tasks_blocks(ctx, opts),
        "agents": lambda: agents_blocks(ctx), "decisions": lambda: decisions_blocks(ctx, opts),
        "git": lambda: git_blocks(ctx), "activity": lambda: activity_blocks(ctx, opts),
        "commands": lambda: commands_blocks(ctx), "backlog": lambda: backlog_blocks(ctx), "models": lambda: [],
    }
    data["blocks"] = builders[tab]()
    return data


def preview_files_needed(snap) -> list:
    """Preview files the decisions tab may link to (the caller checks them against §5.4.1)."""
    files = []
    for t in awaiting(snap):
        v = latest_version(t)
        if v and isinstance(v.get("file"), str):
            files.append(v["file"])
    for x in pending_away(snap):
        if x.get("kind") == "preview" and isinstance(x.get("version"), int):
            t = task_by_id(snap, x.get("key"))
            v = next((v for v in versions_of(t or {}) if v.get("n") == x["version"]), None)
            if v and isinstance(v.get("file"), str):
                files.append(v["file"])
    return files
