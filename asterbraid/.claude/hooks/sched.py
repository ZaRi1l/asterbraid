#!/usr/bin/env python3
"""asterbraid 작업 스케줄러 (표준 라이브러리만 사용, Python 3.8+).

작업 상태를 <git common dir>/claude-auto/state.json 에 둔다. 모든 변경은 잠금 + 원자적 교체로 기록하고,
상태 전이·의존성·담당 경로·실행 슬롯·검증 증거 규칙은 이 프로그램이 강제한다. 에이전트는 상태 파일을
직접 고치지 않고 아래 명령만 쓴다. 어느 worktree에서 실행해도 같은 저장소의 상태를 본다.
상태를 기록할 때마다 같은 잠금 안에서 읽기 전용 스냅샷(dashboard.json)도 기록한다. Mod는 이것만 읽는다.

  init                         통합 브랜치(메인 체크아웃의 현재 브랜치)를 기록한다
  add / load FILE              작업 추가(하나 / JSON 목록 일괄). 의존성 순환·중복 ID를 거부한다
  next --pool P                지금 시작할 수 있는 작업(research|design|review|preview|approval|implement|verify|merge).
                               attention(재작업·열린 결정), map·conventions(프로젝트 지도·코드 관례 경로)도 함께 돌려준다
  start ID --pool P --agent A  작업을 배정한다(중복 배정·경로 충돌·슬롯 초과·미완료 의존·결정 대기·일시 중지를 거부한다).
                               에이전트 지시문 첫 줄에 넣을 marker와 attempt 번호를 돌려준다. 메인 체크아웃에서만 한다
  start ID --pool verify --agent V [--replace OLD]   제출된 커밋에 verifier 배정(필요한 수까지). 이 이름의 증거만 센다
  done ID [--notes PATH] [--close]   조사·설계 단계 완료(--close: 구현 없이 작업 완료, 노트 파일 필요)
  design-review ID --verifier V --verdict PASS|FAIL [--notes] / --skip --decision D   deep 설계 검토(FAIL → 다시 설계)
  review-mode off|deep|ask     설계 검토 설정(deep: deep 설계는 검토 PASS 뒤 구현, ask: 사용자에게 묻고 --skip 가능)
  deps ID --set A,B            구현 시작 전에 의존을 바꾼다(순환 검사, 승인·노트는 그대로)
  paths ID --set P1,P2 --reason R   담당 경로를 바꾼다(구현 시작 전. 구현 중에는 넓히기만, 진행 중 충돌 검사)
  preview ID --file F          (designer) 미리보기 버전 등록 → AWAITING_APPROVAL
  approve ID [--version N --sha S] / revise ID [--version N] --feedback "..."
                               사용자의 승인 / 수정 요청을 기록한다(버전·해시가 사용자가 본 것과 같아야 한다)
  dashboard                    미리보기와 전체 작업 현황을 한 HTML로 만든다
  decide add|answer|cancel     사용자 의사결정 기록. 열린 결정에 묶인 작업만 시작·통합을 멈춘다
  decide comment ID --note …   사용자 의견(다른 안)을 남긴다. 결정은 열린 채로 두고, manager가 add --replaces ID로 다시 연다
                               add [--hold merge]: 통합만 막는다 / [--ask-user]: 자리 비움 중에도 adopt 안 함
  decide adopt ID              (자리 비움 중) 위임된 종류의 결정을 추천안으로 정한다(by away)
  away [--previews] / back     사용자 자리 비움 켜기(--previews: 미리보기 최신 버전 approve --by away 허용) / 복귀
                               위임(away·all) 중에는 settings.json의 ask 규칙을 settings.local.json deny로 둔다
  away-review KEY --keep|--redo   자리 비운 동안 정한 것 확인: 그대로 둠 / 같은 선택지로 결정을 다시 연다
  pause [--reason] / resume    새 배정만 멈춘다 / 다시 시작한다(실행 중인 에이전트는 그대로)
  priority ID N / note --kind K --text T   우선순위 변경 / manager 설명 기록
  snapshot                     스냅샷(dashboard.json)을 다시 만든다
  submit ID                    (작업 worktree에서) 구현 제출 → VERIFYING. 담당 경로 밖 변경을 거부한다
  evidence ID --verifier V --verdict PASS|FAIL --sha SHA   독립 검증 증거 기록
                               호출자 확인이 켜지면 배정 때 받은 검증 토큰을 ASTERBRAID_VERIFIER_TOKEN 또는 --token-file F로 준다
  fail / block / unblock / cancel ID                        재작업·보류·해제·취소(승인된 미리보기가 있으면 cancel --force)
  sync ID                      (작업 worktree에서) 통합 브랜치와 이전 작업 브랜치를 병합해 온다
  status [--json] / metrics    현황 / 소요 시간·실패율 등
  recover [--reset-running]    저장된 상태를 실제 Git 상태와 대조해 고친다(세션 재시작 때)
  cleanup [ID...] [--dry-run]  통합이 끝난 작업의 worktree·브랜치를 조건을 확인하고 지운다(--dry-run: 목록만)
  limit POOL N / notes-dir ID  슬롯 수 조절 / 작업별 임시 폴더(부른 체크아웃 안 .asterbraid-tmp/ID, git이 무시)
  owner status|acquire KIND|release|token   실행 소유자(legacy-claude·native-agy·paseo). 바꾸기·manager 토큰 재발급은
                               사용자 확인(터미널 확인 코드 또는 사용자 세션)이 필요하다. 소유자 쪽은 ASTERBRAID_OWNER=<kind>:<epoch>
  caller-check on|auto         (사용자) 소유자 없이도 호출자 확인을 켠다/끈다. 켜지면 manager 행동에 manager 토큰이 필요하다
  user-session open|close|list (사용자) 웹 관제용 사용자 세션(비밀은 한 번만 보인다, 상태에는 해시만)
  handoff write ID --file F / handoff show ID [--version N]   작업 인계 노트(네 절 필수, 비밀 거부, 최근 20판)

종료 코드: 0 성공, 2 거부(사유를 stderr에 쓴다).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.dont_write_bytecode = True  # Hook 폴더에 __pycache__를 남기지 않는다
sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify  # noqa: E402  (git 실행기 재사용)
from sched_store import *  # noqa: E402,F401,F403  (내부를 나눴다. 이름은 sched에서 그대로 보인다)
from sched_rules import *  # noqa: E402,F401,F403
from sched_view import *  # noqa: E402,F401,F403



@contextlib.contextmanager
def store(root: Path, write: bool = True, recovery_read: bool = False):
    """상태를 잠그고 읽는다. 블록이 예외 없이 끝났을 때만 원자적으로 기록하고, 이어서 스냅샷을 기록한다."""
    d = state_dir(root)
    lock_cm = None
    if write:
        d.mkdir(parents=True, exist_ok=True)
        fl = FileLock(d / "state.lock", timeout=30, stale=120)
        fl.acquire()
        lock_cm = fl
    else:
        try:
            d.mkdir(parents=True, exist_ok=True)
            fl = FileLock(d / "state.lock", timeout=30, stale=120)
            fl.acquire()
            lock_cm = fl
        except (PermissionError, Refused):
            # 읽기 전용 샌드박스(.git 쓰기 제한)에서도 원자적 교체되는 state.json 조회는 허용한다
            lock_cm = None

    try:
        path = d / "state.json"
        st = json.loads(path.read_text(encoding="utf-8")) if path.exists() else \
            {"version": 1, "integration_branch": None, "limits": {}, "tasks": {}}
        for key, default in (("paused", None), ("decisions", {}), ("notes_log", []), ("away", None), ("away_log", [])):
            st.setdefault(key, default)
        if st.get("engine", 0) > ENGINE and not (recovery_read and not write):
            raise Refused(f"이 sched.py(엔진 {ENGINE})는 상태를 쓴 sched(엔진 {st['engine']})보다 옛것이다(하네스 업데이트 뒤의 옛 worktree). "
                          "worktree면 `sched sync`로 통합 브랜치의 새 하네스를 받은 뒤 다시 한다")
        if write:
            guard_write(st)  # M1-OWN: 소유자 펜스·manager 토큰·사용자 확인을 잠금 안에서 다시 판정한다
        yield st
        if write:
            st["engine"] = ENGINE
            atomic_write(path, st)
            write_snapshot(root, st)
    finally:
        if lock_cm is not None:
            lock_cm.release()


# ---------- 호출자 확인 (M1-OWN, M1-CORE-DESIGN §4·§5.1·§5.4) ----------
# 명령 분류: R 읽기 / P 누구나 / S 사용자 증명 전용 / M manager 행동 / A 에이전트.
# main()이 채운다. 다른 진입점(integrate.py·finalize.py)은 기본값(A, 증명 없음)으로 펜스만 받는다.
CALL_DEFAULT = {"cmd": None, "action": None, "cls": "A", "by": None, "decision": None, "proof": None}
CALL = dict(CALL_DEFAULT)
R_CMDS = ("status", "next", "metrics", "snapshot", "dashboard", "notes-dir", "sync")
M_CMDS = ("approve", "revise", "decision-policy", "away", "back", "away-review", "review-mode", "unblock")
SESSION_MAX_ACTIVE = 4
SESSIONS_KEPT = 20
OWNER_LOG_KEPT = 50
CONFIRM_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CONFIRM_TIMEOUT_S = 120

E_MGR_1 = ("manager 토큰이 필요하다(호출자 확인). owner acquire·caller-check on·owner token 때 받은 토큰을 "
           "ASTERBRAID_MANAGER_TOKEN으로 준다. manager가 아닌 역할은 이 명령을 하지 않는다")
E_MGR_2 = "manager 토큰이 맞지 않다. 사용자가 'sched owner token'으로 다시 발급한다"
E_MGR_3 = "호출자 확인이 꺼져 있다(owner 없음, caller-check auto). manager 토큰이 필요 없다"
E_USR_2 = "확인 코드가 맞지 않다. 기록하지 않았다"
E_USR_3 = f"확인 코드 입력이 없다({CONFIRM_TIMEOUT_S}초). 기록하지 않았다"
E_USR_4 = "사용자 세션이 없거나 닫혔거나 만료됐다. 웹 관제를 다시 열거나 터미널에서 직접 실행한다"
E_USR_5 = "사용자 세션은 대화형 터미널에서만 연다"
E_USR_8 = "사용자만 답하는 결정이다(user_only). 위임으로 채택하지 않는다"


def classify(a) -> dict:
    cmd = a.cmd
    action = getattr(a, "action", None) if cmd in ("decide", "owner", "handoff", "user-session") else None
    by = getattr(a, "by", None) if cmd in ("approve", "revise", "decide") else None
    decision = None
    if cmd == "decide":
        if action in ("answer", "cancel", "comment"):
            decision = a.id or a.id_opt
        elif action == "add":
            decision = a.replaces or None
    if (cmd in R_CMDS or (cmd == "cleanup" and a.dry_run) or (cmd == "owner" and action == "status")
            or (cmd == "handoff" and action == "show") or (cmd == "user-session" and action == "list")):
        cls = "R"
    elif cmd == "pause" or (cmd == "user-session" and action == "close"):
        cls = "P"
    elif cmd in ("owner", "caller-check", "user-session"):
        cls = "S"
    elif cmd in M_CMDS or (cmd == "decide" and action in ("answer", "comment", "adopt", "cancel")):
        cls = "M"
    else:
        cls = "A"
    return {"cmd": cmd, "action": action, "cls": cls, "by": by, "decision": decision, "proof": None}


def declared() -> str:
    return os.environ.get("ASTERBRAID_OWNER", "").strip()


def call_summary() -> str:
    text = "sched " + " ".join(sys.argv[1:])
    return "".join(" " if ord(c) < 32 or ord(c) == 127 else c for c in text)[:300]


def e_usr_1(summary: str | None = None) -> str:
    return (f"사용자 확인이 필요하다({summary or call_summary()}). 이 명령은 사용자만 한다: 대화형 터미널에서 "
            "직접 실행하거나(확인 코드 입력) 웹 관제의 사용자 세션으로 한다")


def fence_refusal(st: dict, who: str) -> str:
    owner = st.get("owner")
    if owner and not who:
        return (f"실행 소유자가 {owner['kind']}(epoch {owner['epoch']})다. 이 호출에는 소유자 선언"
                f"(ASTERBRAID_OWNER={owner['kind']}:{owner['epoch']})이 없다. 소유자 세션에서 실행하거나, 사용자가 "
                "대화형 터미널에서 직접 실행하거나(확인 코드), 사용자가 'sched owner release'로 소유권을 돌린다")
    kind, epoch = (owner["kind"], owner["epoch"]) if owner else (LEGACY_OWNER, st.get("owner_epoch", 0))
    return (f"실행 소유자가 {kind}(epoch {epoch})인데 호출자는 {who!r}로 선언했다(다른 모드이거나 지난 epoch). "
            "이 세션은 상태를 바꾸지 않는다")


def proof_valid(st: dict, proof: str | None) -> bool:
    if proof == "tty":
        return True
    if proof and proof.startswith("session:"):
        return session_active(st, proof[len("session:"):], now())
    return False


def check_call(st: dict, proof: str | None, touch: bool = True) -> None:
    """이 호출(CALL)이 상태를 쓸 수 있는지 판정한다. 거부면 Refused. 비 enforced의 M·legacy의 A는 원본처럼 통과한다."""
    cls = CALL["cls"]
    if cls in ("R", "P"):
        return
    if proof_required(CALL, st):
        if not proof_valid(st, proof):
            raise Refused(e_usr_1())
        return
    who = declared()
    if cls == "M":
        if not enforced(st) or proof_valid(st, proof):
            return
        if not fence_ok(st, who):
            raise Refused(fence_refusal(st, who))
        token = os.environ.get("ASTERBRAID_MANAGER_TOKEN", "")
        if not token:
            raise Refused(E_MGR_1)
        if not manager_token_ok(st, token):
            raise Refused(E_MGR_2)
    elif not fence_ok(st, who):
        if proof_valid(st, proof):
            return
        raise Refused(fence_refusal(st, who))
    if touch and st.get("owner"):
        st["owner"]["last_write_at"] = now()


def guard_write(st: dict) -> None:
    check_call(st, CALL["proof"])


def has_proof_means() -> bool:
    return bool(os.environ.get("ASTERBRAID_USER_SESSION", "").strip()) or (sys.stdin.isatty() and sys.stderr.isatty())


def preflight(root: Path) -> None:
    """사전 읽기(§4-3): 증명이 필요한 호출만 잠금 밖에서 사용자 확인을 얻는다. 통과 여부는 guard_write가 정한다."""
    if CALL["cls"] in ("R", "P"):
        return
    with store(root, write=False, recovery_read=True) as st0:
        need_s = proof_required(CALL, st0)
        refusal = None
        if not need_s:
            try:
                check_call(st0, None, touch=False)
            except Refused as e:
                refusal = e
    if need_s:
        only_tty = CALL["cmd"] == "user-session" and CALL["action"] == "open"
        CALL["proof"] = obtain_user_proof(root, call_summary(), allow_session=not only_tty)
    elif refusal is not None:
        if not has_proof_means():
            raise refusal
        CALL["proof"] = obtain_user_proof(root, call_summary())


def new_confirm_code() -> str:
    return "".join(secrets.choice(CONFIRM_ALPHABET) for _ in range(6))


def read_confirmation(timeout_s: float = CONFIRM_TIMEOUT_S) -> str | None:
    box = []
    reader = threading.Thread(target=lambda: box.append(sys.stdin.readline()), daemon=True)
    reader.start()
    reader.join(timeout_s)
    return box[0] if box and box[0] else None


def obtain_user_proof(root: Path, summary: str, allow_session: bool = True) -> str:
    """사용자 확인: 사용자 세션(ASTERBRAID_USER_SESSION) 또는 대화형 터미널의 확인 코드. 잠금을 쥐지 않고 기다린다."""
    secret = os.environ.get("ASTERBRAID_USER_SESSION", "").strip()
    if secret:
        if not allow_session:
            raise Refused(E_USR_5)
        with store(root, write=False, recovery_read=True) as st:
            sid = session_lookup(st, secret, now())
        if not sid:
            raise Refused(E_USR_4)
        return f"session:{sid}"
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        raise Refused(e_usr_1(summary))
    code = new_confirm_code()
    print(f"[sched] 사용자 확인: {summary}", file=sys.stderr)
    print(f"[sched] 확인 코드 {code}를 입력한다({CONFIRM_TIMEOUT_S}초): ", file=sys.stderr, flush=True)
    line = read_confirmation(CONFIRM_TIMEOUT_S)
    if line is None:
        raise Refused(E_USR_3)
    if line.strip().upper() != code:
        raise Refused(E_USR_2)
    print("[sched] 사용자 확인됨", file=sys.stderr)
    return "tty"


def validate_call_input(a) -> None:
    """S 명령의 입력 형식 검사(증명 전, R-5)."""
    if a.cmd == "owner":
        if a.action == "acquire" and not a.kind:
            raise Refused("acquire에는 종류(native-agy 또는 paseo)가 필요하다")
        if a.action != "acquire" and a.kind:
            raise Refused(f"owner {a.action}에는 종류를 주지 않는다")
        if a.id and not SAFE_ID.match(a.id):
            raise Refused(f"owner --id는 영문·숫자로 시작하고 영문·숫자·_.-만 쓴다(64자 이하): {a.id!r}")
    if a.cmd == "user-session" and a.action == "open" and not 1 <= a.minutes <= 720:
        raise Refused(f"--minutes는 1~720이다: {a.minutes}")


def write_snapshot(root: Path, st: dict) -> Path:
    """읽기 전용 스냅샷을 기록한다. 실패해도 상태 기록은 이미 끝났으니 오류 파일만 남긴다."""
    d = state_dir(root)
    out = d / "dashboard.json"
    try:
        atomic_write(out, snapshot(root, config(), st), indent=None)
        with contextlib.suppress(OSError):
            (d / "dashboard.error.json").unlink()
    except Exception as e:  # noqa: BLE001  스냅샷 실패가 작업 상태 기록을 되돌리면 안 된다
        with contextlib.suppress(Exception):
            atomic_write(d / "dashboard.error.json", {"at": now(), "error": f"{type(e).__name__}: {e}"})
    return out


# ---------- 명령 ----------

def cmd_init(a, root, cfg):
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch in cfg["protected_branches"] or branch == "HEAD":
        raise Refused(f"메인 체크아웃이 '{branch}'다. 보호 브랜치는 통합 브랜치가 될 수 없다. "
                      "`git switch -c integration`으로 통합 브랜치를 만든 뒤 다시 실행한다")
    with store(root) as st:
        st["integration_branch"] = branch
    return {"integration_branch": branch}


def cmd_add(a, root, cfg):
    spec = {"id": a.id, "title": a.title, "criteria": a.criteria, "paths": a.paths.split(","),
            "forbid": a.forbid.split(",") if a.forbid else [], "deps": a.deps.split(",") if a.deps else [],
            "priority": a.priority, "risk": a.risk, "profile": a.profile, "needs_research": a.needs_research,
            "needs_design": a.needs_design, "preview": a.preview}
    with store(root) as st:
        ids = insert(st, cfg, [spec])
        return {"added": ids, "state": st["tasks"][ids[0]]["state"], "profile": st["tasks"][ids[0]]["profile"]}


def cmd_load(a, root, cfg):
    specs = json.loads(Path(a.file).read_text(encoding="utf-8"))
    with store(root) as st:
        return {"added": insert(st, cfg, specs)}


def cmd_next(a, root, cfg):
    with store(root, write=False) as st:
        picks, waiting = dispatchable(st, cfg, a.pool)
        out = {"pool": a.pool, "dispatch": [{**brief(t), "design_depth": t.get("design_depth")} for t in picks],
               "waiting": waiting, "attention": attention(st) + backlog_stale(root, st), "map": project_map(root),
               "conventions": project_map(root, "CONVENTIONS")}
        if out["map"] and not out["conventions"]:  # e2e6 E6-8: 관례 문서가 생기기 전 지도만 만든 프로젝트(업데이트 뒤)
            out["attention"].append({"id": "CONVENTIONS", "state": "MISSING", "why": "지도(MAP)는 있는데 코드 관례(CONVENTIONS) 문서가 없다. "
                                     "researcher 조사 작업 하나로 관례 문서만 한 번 만든다"})
        if a.pool in SLOT_STATE:
            out["free_slots"] = limit(st, cfg, a.pool) - used(st, a.pool)
        if a.pool == "verify":
            for item, t in zip(out["dispatch"], picks):
                busy = [v for v in assigned_verifiers(t) if v not in {e["verifier"] for e in valid_evidence(t)}]
                item["verifiers_needed"] = max(0, required_verifiers(cfg, t) - len(valid_evidence(t)) - len(busy))
                item["verifiers_assigned"] = assigned_verifiers(t)
        if a.pool == "review":
            for item, t in zip(out["dispatch"], picks):
                item["marker"] = marker(t["id"], "review", t.get("design_rounds", 0) + 1)
        return out


def cmd_start(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        if not st["integration_branch"]:
            raise Refused("먼저 `sched.py init`으로 통합 브랜치를 기록한다")
        here = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
        if not verify.same_path(here, root):  # asterbraid 추가(e2e5 E5-5): 배정은 manager가 메인 체크아웃에서 한다
            raise Refused("start는 메인 체크아웃에서 manager가 한다. 작업 worktree에서는 배정하지 않는다(재작업이면 manager에게 보고)")
        if a.pool == "verify":
            return start_verify(st, cfg, t, a)
        if st.get("paused"):
            raise Refused(f"새 배정이 일시 중지됐다({st['paused'].get('reason') or '사유 없음'}). `sched resume`으로 다시 시작한다")
        held = hold_reason(st, t)
        if held:
            raise Refused(f"{t['id']}: {held}. 결정이 기록된 뒤 시작한다")
        if used(st, a.pool) >= limit(st, cfg, a.pool):
            raise Refused(f"{a.pool} 슬롯이 다 찼다({limit(st, cfg, a.pool)})")
        need_r, need_d, need_p = needs(cfg, t)
        if a.pool == "research":
            if not need_r:
                raise Refused(f"{t['id']}는 조사 단계가 필요 없거나 이미 끝났다")
            transition(t, "RESEARCHING", agent=a.agent)
        elif a.pool == "design":
            if need_r or not need_d or t["designed"]:
                raise Refused(f"{t['id']}는 지금 설계 단계가 아니다(조사 먼저이거나 설계가 필요 없다)")
            transition(t, "DESIGNING", agent=a.agent)
        elif a.pool == "preview":
            if need_r or need_d or not need_p:
                raise Refused(f"{t['id']}는 지금 미리보기 단계가 아니다")
            transition(t, "PREVIEWING", agent=a.agent)
        else:
            if t["state"] not in ("READY", "RETRY"):
                raise Refused(f"{t['id']}는 {t['state']} 상태라 구현을 시작할 수 없다(이미 배정됐거나 준비되지 않았다)")
            deps = waiting_deps(st, t)
            if deps:
                raise Refused(f"선행 작업이 아직 통합되지 않았다: {deps}")
            conflict = path_conflict(st, t)
            if conflict:
                raise Refused(conflict)
            if t["state"] == "READY":
                t["base"] = git(root, "rev-parse", st["integration_branch"])
            transition(t, "IMPLEMENTING", agent=a.agent)
        t["agent"] = a.agent
        t["attempts"] = t.get("attempts", 0) + 1
        t["history"][-1].update(pool=a.pool, attempt=t["attempts"])
        out = {**brief(t), "attempt": t["attempts"], "marker": marker(t["id"], a.pool, t["attempts"])}
        if a.pool in ("research", "design"):  # e2e6 E6-1: 확정 경로를 지시문에 "산출물: <경로>"로 넣는다(자리표시·"가능하면"이 아니라)
            out["output"] = f"docs/asterbraid/{a.pool}/{datetime.now().strftime('%Y-%m-%d-%H%M')}-{t['id']}.md"
        return with_handoff(out, t)


def with_handoff(out: dict, t: dict) -> dict:
    """M1-OWN(D-25): 인계 노트가 있는 작업만 읽기 안내를 더한다(marker는 그대로)."""
    if t.get("handoff"):
        out["handoff"] = {"version": t["handoff"]["version"], "read": f"sched handoff show {t['id']}"}
    return out


def start_verify(st: dict, cfg: dict, t: dict, a) -> dict:
    """asterbraid 추가(e2e5 E5-2·E5-6·5-16): verifier를 제출된 커밋에 배정한다. 필요한 수보다 더 띄우지 않는다."""
    if t["state"] not in ("VERIFYING", "READY_TO_MERGE"):
        raise Refused(f"{t['id']}는 {t['state']} 상태다. 검증은 VERIFYING(제출 뒤)일 때 배정한다")
    enf = enforced(st)
    if enf:  # M1-EVID §5.6 E-1·E-2
        report = worktree_report(t)
        s, scope, commit = report.get("status"), report.get("scope"), report.get("commit")
        if not ((s == "PASS" or (s == "SKIP" and report.get("cached"))) and scope == "full" and commit == t["head"]):
            raise Refused(f"제출된 커밋 {str(t['head'])[:10]}의 전체 테스트 보고서(PASS, scope full)가 작업 worktree에 없다"
                          f"(status={s}, scope={scope}, commit={str(commit)[:10]}). "
                          "'verify.py --target <worktree> --force'를 먼저 실행한다")
        if a.agent == t["agent"]:
            raise Refused(f"{a.agent}는 이 작업의 구현자다. 검증은 다른 이름의 verifier에게 배정한다")
    t.setdefault("verifiers", [])
    if a.replace:
        old = [v for v in t["verifiers"] if v["sha"] == t["head"] and v["agent"] == a.replace and not v.get("replaced")]
        if not old:
            raise Refused(f"바꿀 verifier가 이 커밋에 배정돼 있지 않다: {a.replace}")
        if enf and any(e["verifier"] == a.replace and e["sha"] == t["head"] for e in t["evidence"]):  # E-3
            raise Refused(f"{a.replace}는 이 커밋에 이미 증거를 남겼다. 멈춘 verifier만 바꾼다")
        old[0]["replaced"] = a.agent
    names = assigned_verifiers(t)
    if a.agent in names:
        raise Refused(f"{a.agent}는 이미 {t['id']}에 배정됐다")
    if len(names) >= required_verifiers(cfg, t):
        raise Refused(f"{t['id']}에는 이미 verifier {len(names)}명({names})이 배정됐다(필요 {required_verifiers(cfg, t)}). "
                      "멈춘 verifier를 바꾸려면 --replace 이전이름")
    entry = {"agent": a.agent, "sha": t["head"], "at": now()}
    t["verifiers"].append(entry)
    out = {**brief(t), "attempt": t["attempts"], "marker": marker(t["id"], "verify", t["attempts"]),
           "verifiers_assigned": assigned_verifiers(t), "required": required_verifiers(cfg, t)}
    if enf:  # E-4: 배정마다 1회 발급. 상태에는 해시만, 값은 이 출력에서 한 번만 보인다
        token = secrets.token_urlsafe(32)
        entry["token_sha256"] = secret_sha256(token)
        out["verifier_token"] = token
    return with_handoff(out, t)


def worktree_report(t: dict) -> dict:
    """작업 worktree의 verify 보고서(없음·손상 → {}). integrate의 test_report와 같은 읽기."""
    wt = t.get("worktree")
    if not wt or not Path(wt).is_dir():
        return {}
    try:
        report = json.loads(verify.git_path(Path(wt), verify.REPORT_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError):
        return {}
    return report if isinstance(report, dict) else {}


def cmd_done(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        if a.close:  # asterbraid 추가: 조사·설계만 하는 작업을 구현 없이 완료로 닫는다
            if not a.notes and not t["notes"]:
                raise Refused(f"{t['id']}: 결과 노트(--notes) 없이 닫지 않는다")
            if t["branch"]:
                raise Refused(f"{t['id']}: 작업 브랜치가 있다. 구현 작업은 검증·통합으로 끝낸다")
            ok = t["state"] in ("RESEARCHING", "DESIGNING") or (  # Silo: 단계를 끝낸 설계를 cancel로 닫았다
                t["state"] in ("BLOCKED", "READY", "PENDING") and (t["researched"] or t["designed"]))
            if not ok:
                raise Refused(f"{t['id']}는 조사·설계 단계가 아니다({t['state']})")
            for n in ([a.notes] if a.notes else []) + t["notes"]:
                f = Path(n) if Path(n).is_absolute() else root / n
                if not f.is_file():
                    raise Refused(f"{t['id']}: 노트 파일이 없다: {n}. 결과를 파일로 쓴 뒤 닫는다(메시지만으로는 남지 않는다)")
            if a.notes:
                t["notes"].append(a.notes)
            transition(t, "COMPLETED", "조사·설계만 하는 작업 완료", force=True)
            return brief(t)
        if t["state"] == "RESEARCHING":
            t["researched"] = True
        elif t["state"] == "DESIGNING":
            t["designed"] = True
            mode = review_mode(st, cfg)
            t["review_needed"] = mode != "off" and t.get("design_depth") == "deep"
            t["design_review"] = None
        else:
            raise Refused(f"{t['id']}는 조사·설계 중이 아니다({t['state']})")
        if a.notes:
            t["notes"].append(a.notes)
        transition(t, "PENDING" if any(needs(cfg, t)) else "READY", "단계 완료")
        out = brief(t)
        if review_pending(t):
            out["next"] = ("설계 검토가 필요하다: `sched next --pool review` → verifier(설계 검토)"
                           + (". 설정이 ask다: 먼저 사용자에게 설계 검토를 받을지 결정으로 묻는다" if mode == "ask" else ""))
        return out


def cmd_design_review(a, root, cfg):
    """asterbraid 추가(5-19): 설계 검토 판정. FAIL이면 설계로 돌아가고, --skip은 사용자가 답한 결정이 있어야 한다."""
    with store(root) as st:
        t = get(st, a.id)
        if t["state"] != "PENDING" or not review_pending(t):
            raise Refused(f"{t['id']}는 설계 검토를 기다리는 작업이 아니다({t['state']})")
        if a.skip:
            d = st["decisions"].get(a.decision or "")
            if not d or d["state"] != "ANSWERED" or t["id"] not in d["tasks"]:
                raise Refused(f"설계 검토를 건너뛰려면 이 작업에 묶인 답한 결정(--decision)이 필요하다: {a.decision or '없음'}")
            t["design_review"] = {"verdict": "SKIP", "by": d.get("by"), "decision": d["id"], "at": now(), "notes": a.notes}
        else:
            if not a.verifier or a.verdict not in ("PASS", "FAIL"):
                raise Refused("--verifier 이름과 --verdict PASS|FAIL을 준다(건너뛰기는 --skip --decision ID)")
            t["design_review"] = {"verdict": a.verdict, "by": a.verifier, "at": now(), "notes": a.notes}
            t.setdefault("design_reviews", []).append(t["design_review"])
            if a.verdict == "FAIL":
                t["design_rounds"] = t.get("design_rounds", 0) + 1
                t["designed"] = False
                if t["design_rounds"] > cfg["max_retries"]:
                    transition(t, "BLOCKED", f"설계 검토 FAIL이 한도({cfg['max_retries']})를 넘었다: {a.notes}")
                    return brief(t)
                t["history"].append({"at": now(), "from": "PENDING", "to": "PENDING", "kind": "design_fail",
                                     "reason": f"설계 검토 FAIL({a.verifier}): {a.notes}"})
                t["reason"] = f"설계 검토 FAIL: {a.notes}"
                return brief(t)
        why = f"설계 검토 {t['design_review']['verdict']}"
        if any(needs(cfg, t)):  # 미리보기가 남았으면 PENDING 그대로
            t["history"].append({"at": now(), "from": "PENDING", "to": "PENDING", "reason": why})
        else:
            transition(t, "READY", why)
        return brief(t)


def cmd_review_mode(a, root, cfg):
    with store(root) as st:
        st["design_review"] = a.mode
        return {"design_review": a.mode}


def cmd_preview(a, root, cfg):
    src = Path(a.file)
    if src.suffix.lower() not in (".html", ".htm"):  # 대시보드·Mod가 OS 기본 프로그램으로 연다. 실행 파일이면 안 된다
        raise Refused(f"미리보기는 .html/.htm 한 파일이어야 한다: {src.name}")
    if not src.is_file():
        raise Refused(f"미리보기 파일이 없다: {src}")
    with store(root) as st:
        t = get(st, a.id)
        if t["state"] != "PREVIEWING":
            raise Refused(f"{t['id']}는 {t['state']} 상태라 미리보기를 등록할 수 없다")
        n = len(t["preview"]["versions"]) + 1
        dest = preview_dir(root) / t["id"] / f"v{n}{src.suffix.lower()}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(src), str(dest))  # 이전 버전을 덮어쓰지 않는다
        t["preview"]["versions"].append({"n": n, "file": str(dest), "at": now(), "summary": a.summary,
                                         "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()})
        transition(t, "AWAITING_APPROVAL", f"미리보기 v{n} 검토 대기")
        return {"id": t["id"], "version": n, "file": str(dest), "state": t["state"]}


def cmd_approve(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        if a.by == "manager" and decision_policy(st) != "all":
            raise Refused("미리보기 manager 승인은 전체 결정 위임(all)이 켜졌을 때만 한다")
        if a.by == "away":  # asterbraid 추가(4-5): 사용자가 미리보기까지 위임했을 때만 추천안(최신 버전)을 승인한다
            if not st["away"]:
                raise Refused("자리 비움 중이 아니다. by away 승인은 사용자가 자리 비움을 켰을 때만 한다")
            if not st["away"].get("previews"):
                raise Refused("미리보기 자동 승인은 위임받지 않았다(sched away --previews). 사용자 승인을 기다린다")
        if t["state"] != "AWAITING_APPROVAL":
            raise Refused(f"{t['id']}는 승인 대기 중이 아니다({t['state']})")
        versions = [v["n"] for v in t["preview"]["versions"]]
        n = a.version or versions[-1]
        if n not in versions:
            raise Refused(f"미리보기 v{n}이 없다. 있는 버전: {versions}")
        if n != versions[-1]:  # 옛 버전은 수정 요청으로 거절됐다. 오래된 명령·화면으로 승인되지 않게 한다
            raise Refused(f"v{n}이 아니라 v{versions[-1]}이 최신이다. 최신 버전만 승인한다"
                          "(옛 안이 필요하면 designer가 새 버전으로 다시 등록한다)")
        v = next(x for x in t["preview"]["versions"] if x["n"] == n)
        if a.sha:  # 화면에서 본 버전의 해시. 오래된 화면의 승인이 다른 내용에 적용되지 않게 한다
            if len(a.sha) < 8:
                raise Refused("--sha는 8자 이상이어야 한다")
            if not v["sha256"].startswith(a.sha.lower()):
                raise Refused(f"v{n}의 해시가 일치하지 않는다(기록 {v['sha256'][:12]}, 받은 값 {a.sha}). 화면을 새로 고쳐 다시 본다")
        try:
            on_disk = hashlib.sha256(Path(v["file"]).read_bytes()).hexdigest()
        except OSError:
            on_disk = None
        if on_disk != v["sha256"]:
            raise Refused(f"v{n} 파일이 없거나 등록 뒤 바뀌었다: {v['file']}. designer가 새 버전으로 다시 등록해야 한다")
        t["preview"]["approved"] = n
        t["preview"]["approval"] = {"version": n, "sha256": v["sha256"], "at": now(), "by": a.by,
                                    "criteria_sha": hashlib.sha256(t["criteria"].encode("utf-8")).hexdigest()[:16]}
        transition(t, "READY", f"미리보기 v{n} 승인({a.by})")
        if a.by in ("away", "manager"):
            policy = decision_policy(st)
            if a.by == "manager":
                t["preview"]["approval"]["delegation"] = {"policy": "all", **st["decision_delegation"]}
            log_away(st, "preview", t["id"], f"{t['title']} 미리보기 v{n} 자동 승인", version=n,
                     by=a.by, policy=policy)
        return brief(t)


def cmd_revise(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        preview = t["preview"]
        latest = len(preview["versions"])
        waiting = t["state"] == "AWAITING_APPROVAL"
        automatic = latest and preview["approved"] == latest and (preview.get("approval") or {}).get("by") in ("away", "manager")
        if not waiting and (not automatic or t["state"] == "CANCELLED" or a.by in ("away", "manager")):
            raise Refused(f"{t['id']}는 수정 요청을 받을 미리보기가 없다({t['state']})")
        if (not waiting and not a.version) or (a.version and a.version != latest):
            raise Refused(f"최신 미리보기 v{latest}을 보고 --version {latest}으로 요청한다")
        feedback = a.feedback.strip()
        if not feedback:
            raise Refused("수정할 내용을 쓴다")
        reopen = t["state"] in ("READY", "BLOCKED") and t.get("base") is None
        note = {"at": now(), "on": latest, "text": feedback, "by": a.by}
        if not waiting and not reopen:
            note["followup"] = True
        preview["feedback"].append(note)
        if waiting or reopen:
            preview["approved"], preview["approval"] = None, None
            transition(t, "PENDING", f"미리보기 수정 요청: {feedback}")
        if automatic:
            for entry in st["away_log"]:
                if entry["kind"] == "preview" and entry["key"] == t["id"] and entry.get("version") == latest and entry["reviewed"] is None:
                    entry["reviewed"] = "revise"
        return brief(t)


PREVIEW_UI = HOOKS.parent / "previewUI" / "preview.html"  # 화면 소스. 생성물은 <git common dir>/claude-auto/previews/
DATA_SLOT = '<script id="auto-data" type="application/json">__AUTO_DATA__</script>'


def comparison_content(root: Path, decision: dict) -> str | None:
    href = (decision.get("comparison") or {}).get("href")
    ident = decision["id"]
    if decision["kind"] != "ui" or not SAFE_ID.fullmatch(ident) or not isinstance(href, str):
        return None
    match = re.fullmatch(rf"decision-comparisons/{re.escape(ident)}-([a-f0-9]{{64}})\.html", href)
    if not match:
        return None
    path = preview_dir(root) / href
    try:
        if path.resolve(strict=True) != state_dir(root).resolve() / "previews" / href or not path.is_file():
            return None
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() == match[1]:
            return content.decode("utf-8-sig")
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def comparison_view(root: Path, decision: dict) -> dict:
    content = comparison_content(root, decision)
    if content is None or decision["state"] != "OPEN":
        raise Refused("열린 결정의 검증된 비교 화면이 없다. 다시 첨부한다")
    out = preview_dir(root) / f"comparison-view-{decision['id']}.html"
    page = ('<!doctype html><meta charset="utf-8"><title>비교 화면</title>'
            '<style>body{margin:0}iframe{width:100%;height:100vh;border:0;display:block}</style>'
            '<iframe title="비교 화면" sandbox="allow-scripts" referrerpolicy="no-referrer" srcdoc="'
            + html.escape(content, quote=True) + '"></iframe>')
    # 기존 파일/링크를 따라 쓰지 않고 새 문서로 교체한다.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=out.parent, delete=False) as fh:
        tmp = Path(fh.name)
        try:
            fh.write(page)
            fh.close()
            os.replace(tmp, out)
        finally:
            fh.close()
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()
    return {"dashboard": str(out)}


def cmd_dashboard(a, root, cfg):
    """`.claude/previewUI/preview.html`에 데이터만 넣어 기록한다. 화면은 그 파일의 JS가 그린다."""
    if not PREVIEW_UI.is_file():
        raise Refused(f"미리보기 화면 소스가 없다: {PREVIEW_UI}")
    with store(root, write=False) as st:
        tasks = sorted(st["tasks"].values(), key=lambda t: t["id"])
        decisions = sorted(st["decisions"].values(), key=lambda d: d["id"])
    if a.comparison:
        decision = next((d for d in decisions if d["id"] == a.comparison), None)
        if decision is None:
            raise Refused("결정을 찾지 못했다")
        return comparison_view(root, decision)
    for i, decision in enumerate(decisions):
        content = comparison_content(root, decision)
        if content is not None:
            decisions[i] = {**decision, "comparison": {**decision["comparison"], "content": content}}
    script = "uv run --no-project --offline python .claude/hooks/sched.py"
    previews = []
    for t in tasks:
        if not t["preview"]["required"]:
            continue
        versions = t["preview"]["versions"]
        commands = []
        if t["state"] == "AWAITING_APPROVAL" and versions:
            last = versions[-1]
            commands = [f"{script} approve {t['id']} --version {last['n']} --sha {last['sha256'][:12]}",
                        f'{script} revise {t["id"]} --version {last["n"]} --feedback "..."']
        previews.append({
            "id": t["id"], "title": t["title"], "state": t["state"], "approved": t["preview"]["approved"],
            "versions": [{"n": v["n"], "href": f"{t['id']}/{Path(v['file']).name}", "sha": v["sha256"],
                          "summary": v.get("summary") or ""} for v in versions],
            "feedback": [{"on": f["on"], "text": f["text"]} for f in t["preview"]["feedback"]], "commands": commands})
    data = {
        "generated_at": now(), "script": script,
        "awaiting": sum(1 for t in tasks if t["state"] == "AWAITING_APPROVAL"),
        "decisions_open": sum(1 for d in decisions if d["state"] == "OPEN"),
        "previews": previews, "decisions": decisions,
        "tasks": [{"id": t["id"], "title": t["title"], "state": t["state"], "deps": t["deps"], "retries": t["retries"]}
                  for t in tasks]}
    # `<`를 이스케이프해 데이터가 </script>로 스크립트 블록을 벗어나지 못하게 한다
    blob = json.dumps(data, ensure_ascii=False)
    for raw, safe in (("<", "\\u003c"), ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
        blob = blob.replace(raw, safe)
    template = PREVIEW_UI.read_text(encoding="utf-8")
    if DATA_SLOT not in template:
        raise Refused(f"{PREVIEW_UI}에 데이터 자리({DATA_SLOT})가 없다")
    page = template.replace(DATA_SLOT, DATA_SLOT.replace("__AUTO_DATA__", blob), 1)
    out = preview_dir(root) / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(out, page)
    return {"dashboard": str(out), "awaiting_approval": data["awaiting"], "decisions_open": data["decisions_open"]}


def cmd_submit(a, root, cfg):
    wt = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    if verify.same_path(wt, root):
        raise Refused("메인 체크아웃에서는 제출할 수 없다. 작업 worktree에서 실행한다")
    with store(root) as st:
        t = get(st, a.id)
        integ = st["integration_branch"]
        if t["state"] != "IMPLEMENTING":
            raise Refused(f"{t['id']}는 {t['state']} 상태라 제출할 수 없다")
        branch = git(wt, "rev-parse", "--abbrev-ref", "HEAD")
        if branch in cfg["protected_branches"] or branch in (integ, "HEAD"):
            raise Refused(f"작업 브랜치가 아니다: {branch}")
        if git(wt, "status", "--porcelain", "--untracked-files=no"):
            raise Refused("커밋 안 된 변경이 있다. 커밋한 뒤 제출한다")
        head = git(wt, "rev-parse", "HEAD")
        base = git(wt, "merge-base", integ, "HEAD")
        if head == base:
            raise Refused("통합 브랜치 이후 커밋이 없다")
        files = [f for f in git(wt, "diff", "--name-only", "-z", "--no-renames", f"{base}..HEAD").split("\0") if f]
        outside = sorted(f for f in files if not under(f, t["paths"]) or (t["forbid"] and under(f, t["forbid"])))
        if outside:
            raise Refused(f"담당 경로 밖(또는 수정 금지 경로)의 변경이 있다: {outside}. "
                          "되돌리거나, 범위를 넓혀야 하면 manager에게 보고한다")
        if t["branch"] and t["branch"] != branch:
            t["old_branches"].append(t["branch"])
        t.update(branch=branch, worktree=str(wt), head=head)
        transition(t, "VERIFYING", "제출", head=head)
        if len(valid_evidence(t)) >= required_verifiers(cfg, t):  # Silo: 같은 커밋을 다시 내면 검증을 처음부터 했다
            transition(t, "READY_TO_MERGE", "같은 커밋의 검증 증거가 그대로 유효하다")
        out = brief(t)
        hold = ensure_auto_hold(st, t)  # M1-OWN §5.5: native-agy high는 이 SHA에 묶인 사용자 확인 hold
        if hold:
            out["hold"] = hold
        return out


def ensure_auto_hold(st: dict, t: dict) -> str | None:
    if (st.get("owner") or {}).get("kind") != "native-agy" or t["risk"] != "high" or not t.get("head"):
        return None
    head, decisions = t["head"], st["decisions"]
    mine = [d for d in decisions.values() if (d.get("auto_hold") or {}).get("task") == t["id"]]
    for d in mine:
        if d["state"] == "OPEN" and d["auto_hold"]["sha"] != head:
            d.update(state="CANCELLED", reason=f"새 커밋 {head[:10]} 제출로 대체", answered_at=now())
    if any(d["auto_hold"]["sha"] == head and (d["state"] == "OPEN" or (d["state"] == "ANSWERED" and d.get("choice") == "merge"))
           for d in mine):
        return None
    base = did = f"HOLD-{head[:12]}"
    n = 2
    while did in decisions:
        did, n = f"{base}-{n}", n + 1
    decisions[did] = {
        "id": did, "title": f"{t['id']} 통합 확인(native-agy high)",
        "question": f"agy 단독으로 만든 high 위험 작업이다. 커밋 {head[:10]}을 통합해도 되는가",
        "kind": "other", "tasks": [t["id"]],
        "options": [{"key": "merge", "label": "통합한다", "pros": "검증·통합 게이트를 통과하면 반영된다",
                     "cons": "사람이 diff를 보지 않으면 위험이 남는다"},
                    {"key": "rework", "label": "재작업으로 돌린다", "pros": "고칠 점을 반영한다", "cons": "다시 검증해야 한다"}],
        "recommend": None, "why": "", "evidence": [], "state": "OPEN", "created": now(), "choice": None, "note": None,
        "by": None, "answered_at": None, "hold": "merge", "ask_user": True, "user_only": True,
        "auto_hold": {"task": t["id"], "sha": head, "owner_epoch": st["owner"]["epoch"]}}
    return did


def cmd_evidence(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        if t["state"] not in ("VERIFYING", "READY_TO_MERGE"):
            raise Refused(f"{t['id']}는 {t['state']} 상태라 검증 증거를 받을 수 없다")
        actual = branch_head(root, t["branch"])
        sha = git(root, "rev-parse", "--verify", f"{a.sha}^{{commit}}")
        if sha != t["head"] or actual != t["head"]:
            raise Refused(f"검증한 커밋 {sha[:10]}이 제출된 커밋 {str(t['head'])[:10]}(브랜치 현재 "
                          f"{str(actual)[:10]})과 다르다. 제출 뒤 브랜치가 바뀌었으면 다시 submit해야 한다")
        enf = enforced(st)  # M1-EVID §5.6 E-5: enforced면 설정(verify_assignment: false)과 무관하게 배정·토큰을 본다
        if (cfg["verify_assignment"] or enf) and a.verifier not in assigned_verifiers(t):
            raise Refused(f"{a.verifier}는 이 커밋({sha[:10]})에 배정된 verifier가 아니다(배정: {assigned_verifiers(t)}). "
                          "manager가 `sched start ID --pool verify --agent 이름`으로 배정한 이름으로만 기록한다")
        entry = {"at": now(), "verifier": a.verifier, "verdict": a.verdict, "sha": sha,
                 "scope": a.scope, "notes": a.notes, "criteria": criteria_version(t)}
        if enf:
            check_verifier_token(t, a, sha)
            entry["token"] = "ok"
            if a.verdict == "FAIL":  # E-6: 같은 커밋의 앞선 PASS는 이 FAIL로 무효
                for e in t["evidence"]:
                    if e["sha"] == sha and e["verdict"] == "PASS":
                        e["void"] = True
        t["evidence"].append(entry)
        if a.verdict == "FAIL":
            fail(cfg, t, f"verifier {a.verifier} FAIL: {a.notes}", kind="verify_fail")
        elif t["state"] == "VERIFYING" and len(valid_evidence(t)) >= required_verifiers(cfg, t):
            transition(t, "READY_TO_MERGE", "독립 검증 충족")
        return {"id": t["id"], "state": t["state"], "valid_pass": len(valid_evidence(t)),
                "required": required_verifiers(cfg, t)}


def check_verifier_token(t: dict, a, sha: str) -> None:
    """M1-EVID §5.6 E-5(enforced): 이 이름·커밋의 배정 항목 토큰과 호출자가 준 토큰을 맞춘다. 값 인자(--token)는 없다."""
    mine = [v for v in t.get("verifiers", []) if v["agent"] == a.verifier and v["sha"] == sha and not v.get("replaced")]
    if not mine or not mine[-1].get("token_sha256"):
        raise Refused(f"이 배정에는 검증 토큰이 없다(호출자 확인을 켜기 전 배정). manager가 "
                      f"'start ID --pool verify --agent 새이름 --replace {a.verifier}'으로 다시 배정한다")
    if a.token_file:
        try:
            value = Path(a.token_file).read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            raise Refused(f"검증 토큰 파일을 읽지 못했다: {a.token_file}")
    else:
        value = os.environ.get("ASTERBRAID_VERIFIER_TOKEN", "")
    if not value:
        raise Refused("검증 토큰이 필요하다(호출자 확인). 배정 때 받은 토큰을 ASTERBRAID_VERIFIER_TOKEN 또는 --token-file로 준다")
    if not verifier_token_ok(mine[-1], value):
        raise Refused(f"검증 토큰이 이 배정({a.verifier}, {sha[:10]})과 맞지 않다")


def cmd_fail(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        if t["state"] not in ("IMPLEMENTING", "VERIFYING", "READY_TO_MERGE"):
            raise Refused(f"{t['id']}는 {t['state']} 상태라 재작업으로 돌릴 수 없다")
        return {"id": t["id"], "state": fail(cfg, t, a.reason, kind="manual"), "retries": t["retries"]}


def cmd_block(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        transition(t, "BLOCKED", a.reason)
        return brief(t)


def cmd_unblock(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        if t["state"] != "BLOCKED":
            raise Refused(f"{t['id']}는 BLOCKED가 아니다")
        target = "RETRY" if t["branch"] else "PENDING" if any(needs(cfg, t)) else "READY"
        if a.reset_retries:
            t["retries"] = 0
        transition(t, target, a.reason)
        return brief(t)


def cmd_cancel(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        # asterbraid 추가: 승인된 미리보기를 취소·재등록으로 잃지 않게 한다(의존 변경은 `deps`로)
        if t["preview"]["approved"] is not None and not a.force:
            raise Refused(f"{t['id']}에는 승인된 미리보기(v{t['preview']['approved']})가 있다. "
                          "의존만 바꾸려면 `sched deps`를 쓴다. 정말 취소하려면 --force")
        if (t["researched"] or t["designed"]) and t["notes"] and not t["branch"] and not a.force:
            raise Refused(f"{t['id']}는 조사·설계를 끝냈다(노트 {t['notes']}). 산출물로 끝난 작업은 "
                          f"`done {t['id']} --close`로 닫는다(취소로 닫으면 완료가 취소로 집계된다). 정말 버리려면 --force")
        transition(t, "CANCELLED", a.reason)
        return brief(t)


DEPS_LOCKED = {"IMPLEMENTING", "VERIFYING", "READY_TO_MERGE", "MERGING", "COMPLETED", "CANCELLED"}


def cmd_deps(a, root, cfg):
    """asterbraid 추가: 구현을 시작하기 전 작업의 의존을 바꾼다. 미리보기 승인·노트·결정은 그대로다."""
    with store(root) as st:
        t = get(st, a.id)
        if t["state"] in DEPS_LOCKED:
            raise Refused(f"{t['id']}는 {t['state']} 상태라 의존을 바꿀 수 없다(구현을 시작하기 전에만)")
        new = [d.strip() for d in a.set.split(",") if d.strip()]
        for d in new:
            if d not in st["tasks"]:
                raise Refused(f"의존 작업이 없다: {d}")
            if d == t["id"]:
                raise Refused("자기 자신에 의존할 수 없다")
        tasks = {k: (dict(v, deps=new) if k == t["id"] else v) for k, v in st["tasks"].items()}
        check_cycles(tasks)
        old = t["deps"]
        t["deps"] = new
        text = f"의존 변경 {old} → {new}" + (f": {a.reason}" if a.reason else "")
        st["notes_log"] = (st["notes_log"] + [{"at": now(), "kind": "split", "text": text, "task": t["id"]}])[-NOTES_KEPT:]
        return brief(t)


def cmd_paths(a, root, cfg):
    """구현 시작 전에 작업의 담당 경로를 바꾼다. 진행 중인 다른 작업과의 경로 충돌을 검사한다."""
    reason = (a.reason or "").strip()
    if not reason:
        raise Refused("경로 변경 사유(--reason)가 필요하다")
    new_paths = validate_paths(a.set)
    with store(root) as st:
        t = get(st, a.id)
        ok, why = can_edit_paths(t)
        if not ok and t["state"] == "IMPLEMENTING":  # Silo: 시험 한 줄 때문에 취소·재등록했다. 넓히기만 허용한다
            missing = [p for p in t["paths"] if p not in new_paths]
            if missing:
                raise Refused(f"{t['id']}는 구현 중이라 담당 경로를 넓히기만 할 수 있다(빠진 경로: {missing})")
        elif not ok:
            raise Refused(why)
        conflict = path_conflict(st, dict(t, paths=new_paths))
        if conflict:
            raise Refused(conflict)
        old_paths = t["paths"]
        t["paths"] = new_paths
        t["updated"] = now()
        t["history"].append({
            "at": now(),
            "from": t["state"],
            "to": t["state"],
            "action": "paths",
            "old_paths": old_paths,
            "paths": new_paths,
            "reason": reason,
        })
        if "notes_log" in st:
            text = f"담당 경로 변경 {old_paths} → {new_paths}: {reason}"
            st["notes_log"] = (st["notes_log"] + [{"at": now(), "kind": "split", "text": text, "task": t["id"]}])[-NOTES_KEPT:]
        return brief(t)


def cmd_sync(a, root, cfg):
    wt = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    if verify.same_path(wt, root):
        raise Refused("작업 worktree에서 실행한다")
    # sync만 최소 정보(작업 브랜치·통합 브랜치)를 읽어 새 엔진을 가져온다. 상태 쓰기는 여전히 거부한다.
    with store(root, write=False, recovery_read=True) as st:
        t = get(st, a.id)
        sources = [st["integration_branch"]]
    current = git(wt, "rev-parse", "--abbrev-ref", "HEAD")
    if t["branch"] and t["branch"] != current and branch_head(root, t["branch"]):
        sources.append(t["branch"])
    for src in sources:
        code, out = run_git(wt, "merge", "--no-edit", src)
        if code != 0:
            files = git(wt, "diff", "--name-only", "--diff-filter=U").splitlines()
            return {"result": "CONFLICT", "merging": src, "files": files,
                    "next": "충돌을 풀고 `git add` 후 `git commit`한다. 그다음 테스트하고 다시 submit한다"}
    return {"result": "CLEAN", "merged": sources}


def cmd_status(a, root, cfg):
    with store(root, write=False) as st:
        tasks = list(st["tasks"].values())
        counts = {}
        for t in tasks:
            counts[t["state"]] = counts.get(t["state"], 0) + 1
        slots = {p: {"used": used(st, p), "limit": limit(st, cfg, p)} for p in SLOT_STATE}
        ready, _ = dispatchable(st, cfg, "implement")
        warn = anomalies(st)
        open_dec = sorted(d["id"] for d in st["decisions"].values() if d["state"] == "OPEN")
        out = {"integration_branch": st["integration_branch"], "counts": counts, "slots": slots,
               "ready_now": [t["id"] for t in ready], "paused": st["paused"], "decisions_open": open_dec,
               "decision_policy": decision_policy(st),
               "anomalies": warn, "warnings": settings_warnings(root)}
        if a.json:
            out["tasks"] = tasks
            return out
        if not a.brief or tasks:
            print(f"통합 브랜치: {st['integration_branch']}  슬롯: " +
                  ", ".join(f"{p} {v['used']}/{v['limit']}" for p, v in slots.items()))
            visible_tasks = tasks
            if a.brief:
                terminal = ("COMPLETED", "CANCELLED")
                summary = {**counts, **{state: counts.get(state, 0) for state in terminal}}
                print("상태 집계: " + ", ".join(f"{state}={summary[state]}" for state in sorted(summary)))
                visible_tasks = [t for t in tasks if t["state"] not in terminal]
            for t in sorted(visible_tasks, key=lambda t: t["id"]):
                extra = f" ← {t['deps']}" if t["deps"] and t["state"] in ("PENDING", "READY") else ""
                why = f"  ({t['reason'][:70]})" if t["state"] in ("BLOCKED", "RETRY") and t["reason"] else ""
                print(f"  {t['id']:<10} {t['state']:<15} {t['profile']:<9} {t['risk']:<6} "
                      f"재시도 {t['retries']}  {t['title'][:40]}{extra}{why}")
            print(f"지금 시작할 수 있는 구현 작업: {out['ready_now']}")
            if a.brief:
                followup = sorted({item["id"] for item in attention(st) if item["state"] == "PREVIEW_FOLLOWUP"})
                if followup:
                    print(f"미리보기 후속 수정 요청: {followup} (sched next에서 상세 확인)")
        if st["paused"]:
            print(f"새 배정 일시 중지: {st['paused'].get('reason') or '사유 없음'} (sched resume)")
        pol = decision_policy(st)
        if pol == "all":
            print("결정 전부 위임 중: 추천안이 있는 모든 결정은 decide adopt, 최신 미리보기는 approve --by manager로 승인")
        elif st["away"]:
            print(f"사용자 자리 비움 중(미리보기 자동 승인 {'예' if st['away'].get('previews') else '아니오'}): "
                  f"{', '.join(ADOPTABLE_KINDS)} 결정은 decide adopt로 추천안 채택")
        if open_dec:
            print(f"사용자 결정 대기: {open_dec}" if pol != "all" else f"결정 대기(전부 위임 중): {open_dec}")
        commented = sorted(d["id"] for d in st["decisions"].values() if d["state"] == "OPEN" and d.get("comments"))
        if commented:
            print(f"사용자 의견 있음: {commented} — 의견을 선택지로 넣어 다시 열거나(decide add --replaces ID) 대화로 묻는다")
        for w in warn:
            print(f"경고: {w['text']}. 원인을 확인한다(에이전트 상태, 같은 오류 반복, 환경)")
        for w in backlog_stale(root, st):
            print(f"경고: {w['why']}")
        for w in out["warnings"]:
            print(f"경고: {w}")
        return None


BACKLOG_STALE_AFTER = 3  # 통합이 이만큼 쌓이도록 남은 일 표를 고치지 않았으면 알린다


def backlog_stale(root: Path, st: dict) -> list:
    """Silo: 밤새 15건을 통합했는데 INDEX `남은 일` 표는 그대로였고 관제 화면 8번 탭도 낡았다."""
    index = root / "docs" / "asterbraid" / "INDEX.md"
    try:
        if "## 남은 일" not in index.read_text(encoding="utf-8"):
            return []
        since = datetime.fromtimestamp(index.stat().st_mtime).astimezone()
    except OSError:
        return []
    merged = [t["id"] for t in st["tasks"].values() if t["state"] == "COMPLETED" and any(
        h.get("to") == "COMPLETED" and h.get("merged_sha") and datetime.fromisoformat(h["at"]) > since
        for h in t["history"])]
    if len(merged) < BACKLOG_STALE_AFTER:
        return []
    return [{"id": "INDEX", "state": "BACKLOG",
             "why": f"남은 일 표를 고친 뒤 통합 {len(merged)}건({', '.join(sorted(merged)[:6])}): "
                    "docs/asterbraid/INDEX.md `남은 일` 표를 지금 상태로 고치고 `sched snapshot`"}]


def settings_warnings(root: Path) -> list:
    """asterbraid 추가(e2e4 N1): 하네스 Hook이 빠진 채 돌지 않게 알린다. 설정은 사용자가 고친다."""
    try:
        text = (root / ".claude" / "settings.json").read_text(encoding="utf-8")
    except OSError:
        text = ""
    if "verify.py" in text and "sched.py" in text:
        return []
    return ["하네스 Hook이 .claude/settings.json에 없다(검증 Hook·push 거부 없이 돈다). 직접 고치지 말고 "
            "사용자에게 `asterbraid.py check <프로젝트>`와 `update`를 안내한다"]


def cmd_recover(a, root, cfg):
    d = state_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    try:
        with FileLock(d / "integrate.lock", timeout=0, stale=cfg["integration_lock_stale_s"]):
            return recover_tasks(a, root, cfg)
    except Busy:
        return {"actions": [], "warnings": ["통합 잠금이 남아 있어 복구를 건너뛰었다. 통합 종료 뒤 다시 확인한다"]}


def recover_tasks(a, root, cfg):
    attempted = prune_temp(root)
    base = root / ".claude/worktrees"
    remaining = {p.name for p in base.glob("_integrate-*")}
    for field in git(root, "worktree", "list", "--porcelain", "-z").split("\0"):
        if not field.startswith("worktree "):
            continue
        path = Path(field[len("worktree "):])
        if path.name.startswith("_integrate-") and same_path(str(path.parent), str(base)):
            remaining.add(path.name)
    actions = [f"임시 통합 worktree 제거: {n}" for n in attempted if n not in remaining]
    warnings = [f"임시 통합 worktree 정리 실패: {n}. 잠긴 파일·프로세스 또는 Git 상태를 확인한다" for n in sorted(remaining)]
    with store(root) as st:
        integ = st["integration_branch"]
        for t in st["tasks"].values():
            before = t["state"]
            head_now = branch_head(root, t["branch"]) if t["branch"] else None
            merged = bool(t["head"] and integ and is_ancestor(root, t["head"], integ))
            if before == "MERGING" and not remaining:
                if merged:
                    transition(t, "COMPLETED", "복구: 통합 브랜치에 이미 들어 있다", merged_sha=git(root, "rev-parse", integ))
                else:
                    transition(t, "READY_TO_MERGE", "복구: 통합이 반영되지 않고 중단됐다")
            elif before in ("VERIFYING", "READY_TO_MERGE"):
                if merged:
                    transition(t, "COMPLETED", "복구: 통합 브랜치에 이미 들어 있다", force=True)
                elif head_now is None:
                    transition(t, "BLOCKED", f"복구: 작업 브랜치 {t['branch']}가 없다", force=True)
                elif head_now != t["head"]:
                    fail(cfg, t, "복구: 제출 뒤 브랜치가 바뀌었다. 다시 submit해야 한다", count=False)
            elif before == "COMPLETED" and t["head"] and not merged:
                transition(t, "BLOCKED", "복구: 완료로 기록됐지만 통합 브랜치에 커밋이 없다", force=True)
            elif a.reset_running and before == "IMPLEMENTING":
                fail(cfg, t, "복구: 세션이 끊겨 실행 중이던 구현이 중단됐다", count=False)
            elif a.reset_running and before in ("RESEARCHING", "DESIGNING", "PREVIEWING"):
                transition(t, "PENDING", "복구: 세션이 끊겨 조사·설계·미리보기가 중단됐다")
            if t["state"] != before:
                actions.append(f"{t['id']}: {before} → {t['state']} ({t['reason']})")
    return {"actions": actions, "warnings": warnings}


def checked_out(root: Path) -> dict:
    """브랜치 → 그 브랜치를 체크아웃한 worktree 경로(e2e6 E6-3: 옛 브랜치가 옛 worktree에 남아 branch -d가 실패했다)."""
    out, cur = {}, None
    for line in git(root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            cur = line[len("worktree "):]
        elif line.startswith("branch refs/heads/"):
            out[line[len("branch refs/heads/"):]] = cur
    return out


def same_path(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return Path(a).resolve() == Path(b).resolve()


def cmd_cleanup(a, root, cfg):
    results = {}
    # asterbraid 추가: --dry-run은 지울 worktree·브랜치만 보여 주고 아무것도 바꾸지 않는다
    with store(root, write=not a.dry_run) as st:
        integ = st["integration_branch"]
        busy = {t["worktree"] for t in st["tasks"].values() if t["state"] not in ("COMPLETED", "CANCELLED")}
        holders = checked_out(root)
        for t in st["tasks"].values():
            if (a.ids and t["id"] not in a.ids) or t["state"] != "COMPLETED" or t["cleaned"]:
                continue
            tmp = root / TMP_DIR / t["id"]  # e2e6 E6-9: 본 체크아웃의 임시 폴더(git이 무시한다)도 함께 지운다
            wt, problems = t["worktree"], []
            if not t["head"] and not t["branch"] and not t["old_branches"] and not wt:
                # asterbraid 추가(e2e4): 조사·설계만 하고 닫은 작업은 지울 것이 없다. 커밋 검사로 멈추지 않는다
                if a.dry_run:
                    results[t["id"]] = {"cleaned": False, "would_remove": {"worktree": None, "branches": []}}
                else:
                    shutil.rmtree(str(tmp), ignore_errors=True)
                    t["cleaned"] = True
                    results[t["id"]] = {"cleaned": True}
                continue
            # 옛 브랜치를 아직 체크아웃한 옛 worktree(본 체크아웃·지금 worktree는 빼고)
            old_wts = [holders[b] for b in t["old_branches"]
                       if b in holders and not same_path(holders[b], str(root)) and not (wt and same_path(holders[b], wt))]
            if not is_ancestor(root, t["head"], integ):
                problems.append("작업 커밋이 통합 브랜치에 없다")
            if t["branch"] in cfg["protected_branches"] or t["branch"] == integ:
                problems.append("보호 대상 브랜치다")
            if wt in busy or any(w in busy for w in old_wts):
                problems.append("다른 진행 중 작업이 같은 worktree를 쓴다")
            for w in [wt] + old_wts:
                if w and Path(w).is_dir() and git(Path(w), "status", "--porcelain"):
                    problems.append(f"worktree에 커밋 안 된 변경이나 추적 안 된 파일이 있다: {w}")
            if branch_head(root, t["branch"]) not in (None, t["head"]):
                problems.append("브랜치에 통합되지 않은 새 커밋이 있다")
            if problems:
                results[t["id"]] = {"cleaned": False, "why": problems}
                continue
            branches = [b for b in [t["branch"]] + t["old_branches"] if branch_head(root, b) and is_ancestor(root, b, integ)]
            if a.dry_run:
                results[t["id"]] = {"cleaned": False, "would_remove": {
                    "worktree": wt if wt and Path(wt).is_dir() else None, "branches": branches,
                    "old_worktrees": [w for w in old_wts if Path(w).is_dir()], "tmp": str(tmp) if tmp.is_dir() else None}}
                continue
            try:  # 한 작업이 실패해도 나머지는 정리하고, 실패한 작업은 사유와 함께 cleaned=false로 남긴다(다음에 다시)
                for w in [wt] + old_wts:
                    if w and Path(w).is_dir():
                        git(root, "worktree", "remove", w)
                for b in branches:
                    git(root, "branch", "-d", b)
            except Refused as e:
                results[t["id"]] = {"cleaned": False, "why": [str(e)]}
                continue
            shutil.rmtree(str(tmp), ignore_errors=True)
            t["cleaned"] = True
            results[t["id"]] = {"cleaned": True}
        unowned = unowned_worktrees(root, st)
        if unowned:  # 작업 ID는 영숫자로 시작하므로 '_' 키와 겹치지 않는다
            results["_unowned_worktrees"] = unowned
    return results


def unowned_worktrees(root: Path, st: dict) -> list:
    """asterbraid 추가(e2e10): 작업에 묶이지 않은 에이전트 worktree(`.claude/worktrees/` 안, 통합용 임시 제외).
    커밋 안 된 파일이 있을 수 있어 지우지 않고 알리기만 한다. 사용자가 확인하고 `git worktree remove`로 지운다."""
    base = root / ".claude" / "worktrees"
    owned = [w for t in st["tasks"].values() for w in [t.get("worktree")] if w]
    branches = {b for t in st["tasks"].values() for b in [t.get("branch")] + t.get("old_branches", []) if b}
    out = []
    for branch, path in sorted(checked_out(root).items()):
        p = Path(path)
        if p.parent.resolve() != base.resolve() or p.name.startswith("_integrate-") or branch in branches \
                or any(same_path(path, w) for w in owned):
            continue
        out.append({"worktree": path, "branch": branch, "dirty": bool(git(p, "status", "--porcelain"))})
    return out


def cmd_metrics(a, root, cfg):
    with store(root, write=False) as st:
        return metrics(st, cfg)


def cmd_snapshot(a, root, cfg):
    with store(root, write=False) as st:
        path = write_snapshot(root, st)
    err = state_dir(root) / "dashboard.error.json"
    if err.exists():
        raise Refused(f"스냅샷을 만들지 못했다: {err.read_text(encoding='utf-8')}")
    return {"snapshot": str(path)}


# ---------- 사용자 결정·일시 중지·우선순위·manager 설명 ----------

def split_keyed(items: list, what: str) -> dict:
    out = {}
    for item in items or []:
        key, sep, text = item.partition(":")
        if not sep or not key.strip():
            raise Refused(f"{what}은 'KEY: 내용' 형식이다: {item!r}")
        out[key.strip()] = text.strip()
    return out


def attach_comparison(root: Path, decision: dict, filename: str) -> dict:
    if decision["kind"] != "ui" or not filename:
        raise Refused("비교 화면은 열린 UI 결정에 --file로 첨부한다")
    try:
        src = Path(filename).resolve(strict=True)
        checkout = Path(git(Path.cwd(), "rev-parse", "--show-toplevel")).resolve()
        if (checkout not in src.parents or not src.is_file()
                or src.suffix.lower() not in (".html", ".htm") or not is_preview_source(filename)):
            raise Refused("프로젝트 안의 HTML 파일만 비교 화면으로 첨부한다")
        content = src.read_bytes()
        content.decode("utf-8-sig")  # 두 화면에서 동일한 HTML을 해석한다
        digest = hashlib.sha256(content).hexdigest()
        href = f"decision-comparisons/{decision['id']}-{digest}.html"
        directory = preview_dir(root) / "decision-comparisons"
        if directory.resolve() != state_dir(root).resolve() / "previews" / "decision-comparisons":
            raise Refused("관리 폴더 밖에는 비교 화면을 저장하지 않는다")
        directory.mkdir(parents=True, exist_ok=True)
        dest = preview_dir(root) / href
        try:
            with dest.open("xb") as fh:
                fh.write(content)
        except FileExistsError:
            if dest.resolve() != directory.resolve() / dest.name or not dest.is_file() or dest.read_bytes() != content:
                raise Refused("이미 등록한 비교 화면 사본이 바뀌었다")
    except (OSError, RuntimeError, ValueError) as e:
        raise Refused(f"비교 화면을 첨부하지 못했다: {e}") from e
    decision["comparison"] = {"href": href}
    return decision


def is_preview_source(filename: str) -> bool:
    return Path(filename).suffix.lower() in (".html", ".htm")


def cmd_decide(a, root, cfg):
    a.id = a.id or a.id_opt
    with store(root) as st:
        decisions = st["decisions"]
        if a.action == "add":
            if not SAFE_ID.match(a.id):
                raise Refused(f"결정 ID 형식이 잘못됐다: {a.id!r}")
            if a.id in decisions:
                raise Refused(f"결정 ID가 이미 있다: {a.id}")
            labels = split_keyed(a.option, "--option")
            if len(labels) < 2:
                raise Refused("선택지(--option 'KEY: 설명')를 두 개 이상 준다")
            pros, cons = split_keyed(a.pros, "--pros"), split_keyed(a.cons, "--cons")
            unknown = (set(pros) | set(cons) | ({a.recommend} if a.recommend else set())) - set(labels)
            if unknown:
                raise Refused(f"없는 선택지를 가리킨다: {sorted(unknown)}")
            tasks = [x for x in (a.tasks or "").split(",") if x]
            missing = [x for x in tasks if x not in st["tasks"]]
            if missing:
                raise Refused(f"작업이 없다: {missing}")
            if a.kind not in DECISION_KINDS:
                raise Refused(f"kind는 {DECISION_KINDS} 중 하나다")
            # Silo D-26: 장단점 없이 연 결정은 위임 중에 정해지면 사용자가 다시 볼 때 판단 근거가 없다
            bare = [k for k in labels if not (pros.get(k) or cons.get(k))]
            if bare:
                raise Refused(f"선택지마다 장단점을 준다(--pros 'KEY: …' 또는 --cons 'KEY: …'). 없는 선택지: {bare}")
            if a.recommend and not a.why.strip():
                raise Refused("추천하면 이유(--why)를 준다")
            old = decisions.get(a.replaces) if a.replaces else None
            if a.replaces and (old is None or old["state"] != "OPEN"):
                raise Refused(f"--replaces는 OPEN 결정만 대신한다: {a.replaces}({old['state'] if old else '없음'})")
            decisions[a.id] = {
                "id": a.id, "title": a.title, "question": a.question, "kind": a.kind, "tasks": tasks,
                "options": [{"key": k, "label": v, "pros": pros.get(k, ""), "cons": cons.get(k, "")}
                            for k, v in labels.items()],
                "recommend": a.recommend or None, "why": a.why, "evidence": [x for x in (a.evidence or "").split(",") if x],
                "state": "OPEN", "created": now(), "choice": None, "note": None, "by": None, "answered_at": None,
                "hold": a.hold, "ask_user": a.ask_user}
            if old is not None:  # Silo D-77: 사용자 의견을 선택지로 넣어 다시 연다. 누가 무엇을 제안했는지 남긴다
                decisions[a.id].update(replaces=old["id"], prior_comments=old.get("comments", []))
                old.update(state="CANCELLED", reason=f"{a.id}로 다시 열었다(사용자 의견 반영)", answered_at=now())
            done = [x for x in tasks if st["tasks"][x]["state"] in ("COMPLETED", "MERGING")]
            out = dict(decisions[a.id])
            if done:  # e2e5 5-13: 결정을 늦게 열어 이미 통합된 작업은 이 결정이 막지 못한다
                out["warning"] = f"이미 통합됐거나 통합 중인 작업이 있다: {done}. 답에 따라 후속 작업으로 고친다"
            return out
        d = decisions.get(a.id)
        if d is None:
            raise Refused(f"결정이 없다: {a.id}")
        if d["state"] != "OPEN":
            raise Refused(f"{a.id}는 OPEN이 아니다({d['state']}). 이미 응답·취소된 결정은 바꾸지 않는다. 새 결정을 연다")
        if a.action == "attach":
            return attach_comparison(root, d, a.file)
        if a.action == "comment":
            if a.by in ("away", "manager"):
                raise Refused("의견은 사용자가 남긴다. manager는 그 의견을 선택지로 넣어 다시 연다(decide add --replaces ID)")
            if not a.note.strip():
                raise Refused("의견(--note)을 쓴다")
            d.setdefault("comments", []).append({"at": now(), "by": a.by, "note": a.note.strip()})
            if d.get("user_only"):  # M1-OWN: 사용자 증명으로만 처리한 기록에 증명을 남긴다
                d["comments"][-1]["proof"] = CALL["proof"]
            return d
        if a.action == "adopt":
            if d.get("user_only"):
                raise Refused(E_USR_8)
            policy = decision_policy(st)
            if d.get("comments"):
                raise Refused("사용자 의견이 달린 결정이다. 그 의견을 선택지로 넣어 다시 열거나(decide add --replaces ID) 대화로 묻는다")
            if policy == "direct":
                raise Refused("자리 비움·전체 위임 중이 아니다. 사용자가 답할 때까지 기다린다")
            if policy == "away" and d.get("ask_user"):
                raise Refused("사용자가 직접 정한다고 한 결정이다(--ask-user). 사용자가 돌아오면 묻는다")
            if policy == "away" and d["kind"] not in ADOPTABLE_KINDS:
                raise Refused(f"{d['kind']} 결정은 위임 범위가 아니다(위임: {', '.join(ADOPTABLE_KINDS)}). 사용자가 돌아오면 묻는다")
            if not d["recommend"]:
                raise Refused("추천안이 없는 결정은 채택할 수 없다. 사용자가 돌아오면 묻는다")
            by = "manager" if policy == "all" else "away"
            d.update(state="ANSWERED", choice=d["recommend"], note=f"{policy} 위임으로 추천안 채택", by=by, answered_at=now())
            if policy == "all":
                d["delegation"] = {"policy": policy, **st["decision_delegation"]}
            label = next(o["label"] for o in d["options"] if o["key"] == d["recommend"])
            log_away(st, "decision", d["id"], f"{d['title']}: {d['recommend']} ({label})", choice=d["recommend"],
                     by=by, policy=policy, why=d["why"], evidence=d["evidence"])
        elif a.action == "answer":
            if a.by in ("away", "manager"):
                raise Refused("위임된 결정은 decide adopt로 한다(추천안·위임 범위를 확인한다)")
            if a.choice not in [o["key"] for o in d["options"]]:
                raise Refused(f"선택지에 없다: {a.choice}. 선택지: {[o['key'] for o in d['options']]}")
            d.update(state="ANSWERED", choice=a.choice, note=a.note or None, by=a.by, answered_at=now())
            hold = d.get("auto_hold")
            if hold and a.choice == "rework":  # M1-OWN §5.5: 사용자가 재작업을 고르면 그 커밋을 재작업으로 돌린다
                t = st["tasks"].get(hold["task"])
                if t and t["state"] in ("VERIFYING", "READY_TO_MERGE") and t.get("head") == hold["sha"]:
                    fail(cfg, t, f"사용자 확인: 재작업({d['id']})", kind="user_hold")
        else:
            d.update(state="CANCELLED", reason=a.reason or "", answered_at=now())
        if d.get("user_only"):
            d["proof"] = CALL["proof"]
        return d


def log_away(st: dict, kind: str, key: str, text: str, **fields) -> None:
    st["away_log"] = (st["away_log"] + [{"at": now(), "kind": kind, "key": key, "text": text, "reviewed": None,
                                         **fields}])[-NOTES_KEPT:]


LOCAL_SETTINGS = Path(".claude") / "settings.local.json"


def guard_asks(root: Path, st: dict, on: bool) -> str | None:
    """위임 중에는 권한 창(ask)이 세션 전체를 멈춘다(Silo: `git remote` 창에서 10시간 45분).
    그동안 프로젝트 ask 규칙을 개인 설정(settings.local.json, git이 무시)의 deny로 두어 거부만 하게 하고,
    돌아오면 하네스가 넣은 것만 뺀다. Claude Code는 바뀐 설정을 재시작 없이 읽는다."""
    path = root / LOCAL_SETTINGS
    prev = st.get("ask_guard") or {"rules": [], "created": False}
    try:
        local = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        asks = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8")).get(
            "permissions", {}).get("ask", [])
    except (OSError, ValueError) as e:
        return f"권한 규칙을 바꾸지 못했다({e}). 위임 중 권한 창이 뜨면 세션이 멈춘다"
    perms = local.setdefault("permissions", {})
    deny = perms.setdefault("deny", [])
    if on:
        added = [r for r in dict.fromkeys(asks) if r not in deny]
        deny += added
        guard = {"rules": prev["rules"] + added, "created": prev["created"] or not path.is_file()}
        msg = f"위임 중 ask 규칙 {len(prev['rules']) + len(added)}개를 {LOCAL_SETTINGS.as_posix()} deny로 바꿨다(돌아오면 되돌린다)"
    else:
        if not prev["rules"]:
            return None
        perms["deny"] = [r for r in deny if r not in prev["rules"]]
        for key in ("deny",):
            if not perms[key]:
                del perms[key]
        if not perms:
            del local["permissions"]
        guard = None
        msg = f"ask 규칙 {len(prev['rules'])}개를 deny에서 되돌렸다"
    try:
        if not on and not local and prev["created"]:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(local, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as e:
        return f"권한 규칙을 바꾸지 못했다({e})"  # 기록은 그대로: 다음 전환이 하네스가 넣은 deny를 안다
    st["ask_guard"] = guard
    return msg


def cmd_decision_policy(a, root, cfg):
    with store(root) as st:
        if a.policy not in DECISION_POLICIES:
            raise Refused(f"결정 정책은 {DECISION_POLICIES} 중 하나다: {a.policy}")
        if a.policy == "direct":
            st["away"] = None
            st["decision_delegation"] = None
        elif a.policy == "away":
            st["away"] = {"at": now(), "previews": False, "reason": a.reason or "명령으로 자리 비움"}
            st["decision_delegation"] = None
        elif a.policy == "all":
            st["away"] = None
            st["decision_delegation"] = {"at": now(), "reason": a.reason or "명령으로 전체 위임"}
        return {"decision_policy": decision_policy(st), "permissions": guard_asks(root, st, a.policy != "direct")}


def cmd_away(a, root, cfg):
    with store(root) as st:
        st["away"] = {"at": now(), "previews": a.previews, "reason": a.reason}
        st["decision_delegation"] = None
        return {"away": st["away"], "adoptable": list(ADOPTABLE_KINDS), "decision_policy": "away",
                "permissions": guard_asks(root, st, True)}


def cmd_back(a, root, cfg):
    with store(root) as st:
        st["away"] = None
        st["decision_delegation"] = None
        return {"away": None, "decision_policy": "direct", "auto": [x for x in st["away_log"] if x["reviewed"] is None],
                "permissions": guard_asks(root, st, False)}


def cmd_away_review(a, root, cfg):
    """자리 비운 동안 정한 것을 사용자가 확인한다: --keep 그대로 둠, --redo 결정을 같은 선택지로 다시 연다."""
    with store(root) as st:
        entries = [x for x in st["away_log"] if x["key"] == a.key]
        if not entries:
            raise Refused(f"자리 비움 기록에 없다: {a.key}")
        entry = next((x for x in reversed(entries) if x["reviewed"] is None), None)
        if entry is None:
            raise Refused(f"{a.key}는 이미 확인했다({entries[-1]['reviewed']})")
        if a.keep:
            entry["reviewed"] = "keep"
            return entry
        if entry["kind"] != "decision":
            raise Refused("미리보기는 다시 정하기를 지원하지 않는다. 바꾸려면 manager에게 수정을 요청한다")
        old = st["decisions"][a.key]
        n = 1
        while f"{a.key}-r{n}" in st["decisions"]:
            n += 1
        new_id = f"{a.key}-r{n}"
        live = [x for x in old["tasks"] if st["tasks"].get(x, {}).get("state") not in ("COMPLETED", "CANCELLED")]
        redo = f"자리 비운 동안 {old['choice']}로 정했다. 사용자가 다시 정한다"
        st["decisions"][new_id] = {
            **{k: old[k] for k in ("title", "question", "kind", "options", "recommend", "evidence")},
            "hold": old.get("hold", "start"), "ask_user": old.get("ask_user", False),
            "id": new_id, "tasks": live, "why": f"{old['why']} ({redo})" if old.get("why") else redo,
            "state": "OPEN", "created": now(), "choice": None, "note": None, "by": None, "answered_at": None,
            "redo_of": a.key}
        entry["reviewed"] = f"redo:{new_id}"
        return {"reopened": new_id, "tasks": live,
                "done_tasks": [x for x in old["tasks"] if x not in live]}  # 이미 끝난 작업은 manager가 후속 작업으로 고친다


def cmd_pause(a, root, cfg):
    with store(root) as st:
        st["paused"] = {"at": now(), "reason": a.reason}
        return {"paused": st["paused"]}


def cmd_resume(a, root, cfg):
    with store(root) as st:
        st["paused"] = None
        return {"paused": None}


def cmd_priority(a, root, cfg):
    with store(root) as st:
        t = get(st, a.id)
        t["priority"] = a.n
        return brief(t)


def cmd_note(a, root, cfg):
    if a.kind not in NOTE_KINDS:
        raise Refused(f"모르는 kind: {a.kind}. {NOTE_KINDS} 중 하나다")
    with store(root) as st:
        if a.task:
            get(st, a.task)
        st["notes_log"] = (st["notes_log"] + [{"at": now(), "kind": a.kind, "text": a.text, "task": a.task or None}])[
            -NOTES_KEPT:]
        return st["notes_log"][-1]


def cmd_limit(a, root, cfg):
    if a.pool not in cfg["slots"] or a.n < 1:
        raise Refused(f"pool은 {sorted(cfg['slots'])} 중 하나, N은 1 이상이다")
    with store(root) as st:
        st["limits"][a.pool] = a.n
        return {"limits": st["limits"]}


def cmd_notes_dir(a, root, cfg):
    """asterbraid 변경(e2e5 5-12): 부른 체크아웃 안의 `.asterbraid-tmp/ID`. worktree 격리 에이전트도 쓸 수 있고,
    git이 무시하게(info/exclude) 해 두어 커밋·제출·정리를 막지 않는다."""
    with store(root, write=False) as st:
        get(st, a.id)
    here = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
    exclude = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if TMP_DIR + "/" not in text.splitlines():
        with exclude.open("a", encoding="utf-8") as fh:
            fh.write(("" if text.endswith("\n") or not text else "\n") + TMP_DIR + "/\n")
    d = here / TMP_DIR / a.id
    d.mkdir(parents=True, exist_ok=True)
    return {"notes_dir": str(d), "note": "실험·검사용 임시 파일 자리다(커밋되지 않는다). 남길 결과는 docs/asterbraid/에 쓴다"}


# ---------- 실행 소유자·호출자 확인·사용자 세션·인계 노트 (M1-OWN) ----------

def log_owner(st: dict, action: str, **fields) -> None:
    entry = {"at": now(), "action": action, "kind": None, "epoch": None, "id": None, "value": None,
             "proof": CALL["proof"], "running": None, "reason": None, **fields}
    st["owner_log"] = (st.get("owner_log", []) + [entry])[-OWNER_LOG_KEPT:]


def issue_manager_token(st: dict) -> str:
    """manager 토큰을 새로 발급한다(이전 토큰은 무효). 값은 이 반환값으로 한 번만 보이고 상태에는 해시만 둔다."""
    token = secrets.token_urlsafe(32)
    st["manager_token_sha256"] = secret_sha256(token)
    st["manager_token_issued_at"] = now()
    return token


def drop_manager_token(st: dict) -> None:
    st.pop("manager_token_sha256", None)
    st.pop("manager_token_issued_at", None)


def owner_view(st: dict) -> dict:
    owner = st.get("owner") or {}
    who = declared()
    return {"kind": owner.get("kind", LEGACY_OWNER), "id": owner.get("id"),
            "epoch": owner.get("epoch", st.get("owner_epoch", 0)), "acquired_at": owner.get("acquired_at"),
            "last_write_at": owner.get("last_write_at"), "fence": fence(st), "declared": who,
            "fence_ok": fence_ok(st, who), "enforced": enforced(st),
            "caller_check": "on" if st.get("caller_check") == "on" else "auto",
            "manager_token": bool(st.get("manager_token_sha256")),
            "manager_token_issued_at": st.get("manager_token_issued_at")}


def running_or_refuse(st: dict, cfg: dict, a) -> list:
    running = owner_running(st, cfg)
    if running and not a.confirm_stopped:
        raise Refused(f"실행 중인 작업이 있다: {running}. 에이전트를 멈춘 뒤 다시 하거나, 멈춘 것을 확인했으면 "
                      "--confirm-stopped(작업 상태는 바꾸지 않는다)")
    return running


def cmd_owner(a, root, cfg):
    if a.action == "status":
        with store(root, write=False) as st:
            return owner_view(st)
    if a.action == "token":
        with store(root) as st:
            if not enforced(st):
                raise Refused(E_MGR_3)
            token = issue_manager_token(st)
            log_owner(st, "token", kind=(st.get("owner") or {}).get("kind"), epoch=(st.get("owner") or {}).get("epoch"))
            return {"manager_token": token, "issued_at": st["manager_token_issued_at"]}
    d = state_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    lock = FileLock(d / "integrate.lock", timeout=0, stale=cfg["integration_lock_stale_s"])  # 잠금 순서: integrate → state
    try:
        lock.acquire()
    except Busy:
        raise Refused("통합이 진행 중이다. 끝난 뒤 다시 한다")
    try:
        with store(root) as st:
            owner = st.get("owner")
            if a.action == "acquire":
                if owner:
                    raise Refused(f"이미 {owner['kind']}(epoch {owner['epoch']})가 소유자다. 먼저 'sched owner release'")
                running = running_or_refuse(st, cfg, a)
                st["owner_epoch"] = st.get("owner_epoch", 0) + 1
                at = now()
                st["owner"] = {"kind": a.kind, "epoch": st["owner_epoch"], "id": a.id or None, "acquired_at": at,
                               "last_write_at": at, "proof": CALL["proof"]}
                log_owner(st, "acquire", kind=a.kind, epoch=st["owner_epoch"], id=a.id or None, running=running,
                          reason=a.reason or None)
                token = issue_manager_token(st)
                holds = []
                if a.kind == "native-agy":
                    for t in sorted(st["tasks"].values(), key=lambda x: x["id"]):
                        if t["state"] in ("VERIFYING", "READY_TO_MERGE"):
                            hold = ensure_auto_hold(st, t)
                            if hold:
                                holds.append(hold)
                return {"kind": a.kind, "id": a.id or None, "epoch": st["owner_epoch"], "fence": fence(st),
                        "acquired_at": at, "running": running, "holds_opened": holds, "manager_token": token}
            if not owner:
                raise Refused("소유자가 이미 legacy-claude다")
            running = running_or_refuse(st, cfg, a)
            st["owner_epoch"] = st.get("owner_epoch", 0) + 1
            st["owner"] = None
            drop_manager_token(st)
            log_owner(st, "release", kind=owner["kind"], epoch=st["owner_epoch"], id=owner.get("id"), running=running,
                      reason=a.reason or None)
            return {"kind": LEGACY_OWNER, "epoch": st["owner_epoch"], "released": owner["kind"], "running": running}
    finally:
        lock.release()


def cmd_caller_check(a, root, cfg):
    with store(root) as st:
        token = None
        if a.value == "on":
            st["caller_check"] = "on"
            if not st.get("manager_token_sha256"):
                token = issue_manager_token(st)
        else:
            st.pop("caller_check", None)
            if not st.get("owner"):
                drop_manager_token(st)
        log_owner(st, "caller-check", value=a.value)
        out = {"caller_check": a.value, "enforced": enforced(st)}
        if token:
            out["manager_token"] = token
        return out


def session_is_active(s: dict, at: datetime) -> bool:
    return s.get("closed") is None and parse_time(s["expires"]) > at


def cmd_user_session(a, root, cfg):
    if a.action == "list":
        with store(root, write=False) as st:
            at = parse_time(now())
            return {"sessions": [{"id": s["id"], "created": s["created"], "expires": s["expires"], "closed": s["closed"],
                                  "active": session_is_active(s, at)} for s in st.get("user_sessions", [])]}
    with store(root) as st:
        sessions = st.setdefault("user_sessions", [])
        stamp = now()
        at = parse_time(stamp)
        if a.action == "open":
            if sum(1 for s in sessions if session_is_active(s, at)) >= SESSION_MAX_ACTIVE:
                raise Refused(f"열린 사용자 세션이 {SESSION_MAX_ACTIVE}개다. 'sched user-session close'로 닫은 뒤 다시 연다")
            secret, sid = secrets.token_urlsafe(32), secrets.token_hex(4)
            expires = (at + timedelta(minutes=a.minutes)).isoformat(timespec="seconds")
            sessions.append({"id": sid, "sha256": secret_sha256(secret), "created": stamp, "expires": expires,
                             "closed": None, "proof": CALL["proof"]})
            day_ago = at - timedelta(hours=24)
            kept = [s for s in sessions if not (parse_time(s["expires"]) < day_ago
                                                or (s.get("closed") and parse_time(s["closed"]) < day_ago))]
            st["user_sessions"] = kept[-SESSIONS_KEPT:]
            return {"id": sid, "session": secret, "expires": expires}
        if a.all:
            targets = [s for s in sessions if s.get("closed") is None]
        elif a.id:
            targets = [s for s in sessions if s["id"] == a.id]
            if not targets:
                raise Refused(f"사용자 세션이 없다: {a.id}")
        else:
            sid = session_lookup(st, os.environ.get("ASTERBRAID_USER_SESSION", "").strip(), stamp)
            if not sid:
                raise Refused(E_USR_4)
            targets = [s for s in sessions if s["id"] == sid]
        for s in targets:
            if s.get("closed") is None:
                s["closed"] = stamp
        return {"closed": [s["id"] for s in targets]}


def handoff_dir(root: Path, task_id: str) -> Path:
    return state_dir(root) / "handoff" / task_id


def cmd_handoff(a, root, cfg):
    if a.action == "show":
        return show_handoff(a, root)
    src = Path(a.file) if a.file else None
    if src is None or not src.is_file():
        raise Refused(f"인계 노트 파일이 없다: {a.file}")
    data = src.read_bytes()
    handoff_check(data)
    with store(root) as st:
        t = get(st, a.id)
        if t["state"] in ("COMPLETED", "CANCELLED"):
            raise Refused(f"{t['id']}는 {t['state']} 상태라 인계 노트를 쓰지 않는다")
        meta = t.get("handoff") or {"version": 0, "versions": []}
        n = meta["version"] + 1
        d = handoff_dir(root, t["id"])
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f"v{n}.md.{os.getpid()}.tmp"
        with tmp.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp), str(d / f"v{n}.md"))
        digest = hashlib.sha256(data).hexdigest()
        entry = {"n": n, "sha256": digest, "bytes": len(data), "at": now(),
                 "owner": (st.get("owner") or {}).get("kind", LEGACY_OWNER)}
        t["handoff"] = {"version": n, "versions": (meta["versions"] + [entry])[-HANDOFF_KEPT:]}
        for old in d.glob("v*.md"):
            with contextlib.suppress(ValueError, OSError):
                if int(old.stem[1:]) <= n - HANDOFF_KEPT:
                    old.unlink()
        return {"id": t["id"], "version": n, "sha256": digest, "bytes": len(data)}


def show_handoff(a, root):
    with store(root, write=False) as st:
        t = get(st, a.id)
        meta = t.get("handoff")
    if not meta:
        return {"id": t["id"], "version": 0, "sha256": None, "bytes": 0, "at": None, "text": None}
    cur = meta["version"]
    n = a.version or cur
    if n > cur:
        raise Refused(f"인계 노트 v{n}이 없다(최신 v{cur})")
    entry = next((v for v in meta["versions"] if v["n"] == n), None)
    if entry is None:
        raise Refused(f"인계 노트 v{n}은 보관 범위(최근 {HANDOFF_KEPT}판)를 지났다")
    try:
        data = (handoff_dir(root, t["id"]) / f"v{n}.md").read_bytes()
    except OSError:
        data = None
    if data is None or hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise Refused(f"인계 노트 v{n} 파일이 없거나 기록과 다르다")
    return {"id": t["id"], "version": n, "sha256": entry["sha256"], "bytes": entry["bytes"], "at": entry["at"],
            "text": data.decode("utf-8")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, *args):
        p = sub.add_parser(name)
        for flags, kw in args:
            p.add_argument(*flags, **kw)
        p.set_defaults(fn=fn)

    ID = (("id",), {})
    REASON = (("--reason",), {"default": ""})
    cmd("init", cmd_init)
    cmd("add", cmd_add, (("--id",), {"required": True}), (("--title",), {"required": True}),
        (("--criteria",), {"required": True}), (("--paths",), {"required": True}), (("--forbid",), {"default": ""}),
        (("--deps",), {"default": ""}), (("--priority",), {"type": int, "default": 0}),
        (("--risk",), {"default": "medium"}), (("--profile",), {"default": "adaptive"}),
        (("--needs-research",), {"action": "store_true"}), (("--preview",), {"action": "store_true"}),
        (("--needs-design",), {"nargs": "?", "const": "standard", "default": None, "choices": DESIGN_DEPTHS}))
    cmd("load", cmd_load, (("file",), {}))
    cmd("next", cmd_next, (("--pool",), {"required": True, "choices": ["research", "design", "review", "preview", "approval",
                                                                       "implement", "verify", "merge"]}))
    cmd("start", cmd_start, ID, (("--pool",), {"required": True, "choices": list(SLOT_STATE) + ["verify"]}),
        (("--agent",), {"required": True}), (("--replace",), {"default": ""}))
    cmd("done", cmd_done, ID, (("--notes",), {"default": ""}), (("--close",), {"action": "store_true"}))
    cmd("design-review", cmd_design_review, ID, (("--verifier",), {"default": ""}),
        (("--verdict",), {"default": "", "choices": ["", "PASS", "FAIL"]}), (("--notes",), {"default": ""}),
        (("--skip",), {"action": "store_true"}), (("--decision",), {"default": ""}))
    cmd("review-mode", cmd_review_mode, (("mode",), {"choices": REVIEW_MODES}))
    cmd("preview", cmd_preview, ID, (("--file",), {"required": True}), (("--summary",), {"default": ""}))
    BY = (("--by",), {"default": "user"})  # 누가 기록했나: user(manager가 사용자 답을 옮김) / cli / tui
    cmd("approve", cmd_approve, ID, (("--version",), {"type": int, "default": 0}), (("--sha",), {"default": ""}), BY)
    cmd("revise", cmd_revise, ID, (("--feedback",), {"required": True}), (("--version",), {"type": int, "default": 0}),
        BY)
    cmd("dashboard", cmd_dashboard, (("--comparison",), {"default": ""}))
    cmd("snapshot", cmd_snapshot)
    cmd("decide", cmd_decide, (("action",), {"choices": ["add", "answer", "adopt", "cancel", "comment", "attach"]}),
        (("id",), {"nargs": "?", "default": ""}), (("--id",), {"dest": "id_opt", "default": ""}),
        (("--title",), {"default": ""}), (("--question",), {"default": ""}), (("--kind",), {"default": "other"}),
        (("--tasks",), {"default": ""}), (("--option",), {"action": "append"}), (("--pros",), {"action": "append"}),
        (("--cons",), {"action": "append"}), (("--recommend",), {"default": ""}), (("--why",), {"default": ""}),
        (("--evidence",), {"default": ""}), (("--choice",), {"default": ""}), (("--note",), {"default": ""}), REASON, BY,
        (("--hold",), {"default": "start", "choices": HOLDS}), (("--ask-user",), {"action": "store_true"}),
        (("--replaces",), {"default": ""}), (("--file",), {"default": ""}))
    cmd("pause", cmd_pause, REASON)
    cmd("resume", cmd_resume)
    cmd("decision-policy", cmd_decision_policy, (("policy",), {"choices": DECISION_POLICIES}), REASON)
    cmd("away", cmd_away, (("--previews",), {"action": "store_true"}), REASON)
    cmd("back", cmd_back)
    cmd("away-review", cmd_away_review, (("key",), {}), (("--keep",), {"action": "store_true"}),
        (("--redo",), {"action": "store_true"}))
    cmd("priority", cmd_priority, ID, (("n",), {"type": int}))
    cmd("note", cmd_note, (("--kind",), {"required": True}), (("--text",), {"required": True}),
        (("--task",), {"default": ""}))
    cmd("submit", cmd_submit, ID)
    cmd("evidence", cmd_evidence, ID, (("--verifier",), {"required": True}),
        (("--verdict",), {"required": True, "choices": ["PASS", "FAIL"]}), (("--sha",), {"required": True}),
        (("--scope",), {"default": ""}), (("--notes",), {"default": ""}), (("--token-file",), {"default": ""}))
    cmd("fail", cmd_fail, ID, (("--reason",), {"required": True}))
    cmd("block", cmd_block, ID, (("--reason",), {"required": True}))
    cmd("unblock", cmd_unblock, ID, REASON, (("--reset-retries",), {"action": "store_true"}))
    cmd("cancel", cmd_cancel, ID, REASON, (("--force",), {"action": "store_true"}))
    cmd("deps", cmd_deps, ID, (("--set",), {"required": True}), REASON)
    cmd("paths", cmd_paths, ID, (("--set",), {"required": True}), (("--reason",), {"required": True}))
    cmd("sync", cmd_sync, ID)
    cmd("status", cmd_status, (("--json",), {"action": "store_true"}), (("--brief",), {"action": "store_true"}))
    cmd("recover", cmd_recover, (("--reset-running",), {"action": "store_true"}))
    cmd("cleanup", cmd_cleanup, (("ids",), {"nargs": "*"}), (("--dry-run",), {"action": "store_true"}))
    cmd("metrics", cmd_metrics)
    cmd("limit", cmd_limit, (("pool",), {}), (("n",), {"type": int}))
    cmd("notes-dir", cmd_notes_dir, ID)
    cmd("owner", cmd_owner, (("action",), {"choices": ["status", "acquire", "release", "token"]}),
        (("kind",), {"nargs": "?", "default": "", "choices": [""] + list(OWNER_KINDS)}), (("--id",), {"default": ""}),
        REASON, (("--confirm-stopped",), {"action": "store_true"}))
    cmd("caller-check", cmd_caller_check, (("value",), {"choices": ["on", "auto"]}))
    cmd("user-session", cmd_user_session, (("action",), {"choices": ["open", "close", "list"]}),
        (("--minutes",), {"type": int, "default": 480}), (("--id",), {"default": ""}),
        (("--all",), {"action": "store_true"}))
    cmd("handoff", cmd_handoff, (("action",), {"choices": ["write", "show"]}), ID, (("--file",), {"default": ""}),
        (("--version",), {"type": int, "default": 0}))
    for stream in (sys.stdout, sys.stderr):  # -h·인자 오류도 UTF-8로(Windows 콘솔 인코딩이면 한글이 깨진다)
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    a = ap.parse_args()
    global CALL
    CALL = classify(a)
    try:
        validate_call_input(a)
        root = main_root()
        cfg = config()
        preflight(root)
        out = a.fn(a, root, cfg)
    except Refused as e:
        print(f"[sched] 거부: {e}", file=sys.stderr)
        return 2
    except Busy as e:
        print(f"[sched] 거부: 상태 잠금을 얻지 못했다({e}). 잠시 뒤 다시 실행한다", file=sys.stderr)
        return 2
    finally:
        CALL = dict(CALL_DEFAULT)
    if out is not None:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
