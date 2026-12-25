#!/usr/bin/env python3
"""AsterBraid standalone terminal UI (`ab-tui`, stdlib-only, zero ports, Python 3.8+).

Full feature-parity standalone TUI matching Claude Code Pane Mod (`register.tsx` + `core.ts`):
- Exact 9-tab layout (`1: 현황` .. `9: 모델`), wide 2-column agent rail (`cols >= 100`, excluding
  button-heavy tabs), ASCII timeline renderer, task detail expand/collapse, done-task & done-agent
  toggles, activity error filter, and collapsible groups.
- Interactive SGR 1006 mouse clicks + keyboard (`1-9`, arrows, `Tab`, `hjkl`, `Enter`, `Esc`, `v`, `f`, `p`, `r`, `q`).
- Inline Selectbox dropdowns, Text Input modal (`decide-comment`, `revise`), Markdown Doc Viewer (`doc`),
  OS browser opener (`dashboard`, `preview`, `comparison`), 7 palettes, refresh/layout/language settings.
- Interactive Core writes use a confirmed, short-lived user session; read-only mode never authenticates.
- Platform-aware Model tab: Antigravity (6 subagents, 5 presets, model+effort, `fixed`/`adaptive`,
  auto-syncs `.agents/agents/*.md` + `manifest.json`) & Claude Code (4 presets, draft/apply/discard,
  implementer!=verifier guard, read-only effort display).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from integrations.config import profile as P  # noqa: E402
from integrations.runtime import env_clean  # noqa: E402
from integrations.web import view as V  # noqa: E402
from integrations.web import server as W  # noqa: E402 (reuse the Core user-session handshake, no server is started)

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
REV = "\x1b[7m"
CLEAR_HOME = "\x1b[2J\x1b[H"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
SPINNER = ("·", "✧", "✦", "✧")
USER_SESSION_MINUTES = 480

# 7 Palettes (theme uses terminal default 8-color; others use truecolor foregrounds)
PALETTES = ("theme", "night", "campfire", "forest", "rose", "charcoal", "paper")
PALETTE_LABELS = {
    "theme": "터미널 테마",
    "night": "밤하늘",
    "campfire": "모닥불",
    "forest": "숲",
    "rose": "장미",
    "charcoal": "숯",
    "paper": "종이",
}
PALETTE_TONES = {
    "theme": {"plain": "", "dim": "\x1b[2m", "ok": "\x1b[32m", "warn": "\x1b[33m", "err": "\x1b[31m", "info": "\x1b[36m", "accent": "\x1b[35m"},
    "night": {"plain": "\x1b[38;2;226;232;240m", "dim": "\x1b[38;2;148;163;184m", "ok": "\x1b[38;2;74;222;128m", "warn": "\x1b[38;2;250;204;21m", "err": "\x1b[38;2;248;113;113m", "info": "\x1b[38;2;56;189;248m", "accent": "\x1b[38;2;192;132;252m"},
    "campfire": {"plain": "\x1b[38;2;254;243;199m", "dim": "\x1b[38;2;180;158;130m", "ok": "\x1b[38;2;134;239;172m", "warn": "\x1b[38;2;251;191;36m", "err": "\x1b[38;2;252;129;129m", "info": "\x1b[38;2;253;186;116m", "accent": "\x1b[38;2;249;115;22m"},
    "forest": {"plain": "\x1b[38;2;220;252;231m", "dim": "\x1b[38;2;134;179;150m", "ok": "\x1b[38;2;74;222;128m", "warn": "\x1b[38;2;253;224;71m", "err": "\x1b[38;2;252;165;165m", "info": "\x1b[38;2;94;234;212m", "accent": "\x1b[38;2;52;211;153m"},
    "rose": {"plain": "\x1b[38;2;255;228;230m", "dim": "\x1b[38;2;190;149;160m", "ok": "\x1b[38;2;134;239;172m", "warn": "\x1b[38;2;253;224;71m", "err": "\x1b[38;2;251;113;133m", "info": "\x1b[38;2;244;114;182m", "accent": "\x1b[38;2;232;121;249m"},
    "charcoal": {"plain": "\x1b[38;2;229;229;229m", "dim": "\x1b[38;2;163;163;163m", "ok": "\x1b[38;2;163;230;53m", "warn": "\x1b[38;2;250;204;21m", "err": "\x1b[38;2;248;113;113m", "info": "\x1b[38;2;147;197;253m", "accent": "\x1b[38;2;212;212;212m"},
    "paper": {"plain": "\x1b[38;2;30;41;59m", "dim": "\x1b[38;2;100;116;139m", "ok": "\x1b[38;2;21;128;61m", "warn": "\x1b[38;2;161;98;7m", "err": "\x1b[38;2;185;28;28m", "info": "\x1b[38;2;3;105;161m", "accent": "\x1b[38;2;126;34;206m"},
}

REFRESH_RATES = (1.0, 2.0, 5.0, 10.0)
LAYOUT_MODES = ("auto", "compact", "wide", "mini")
LAYOUT_LABELS = {"auto": "자동", "compact": "좁게", "wide": "넓게", "mini": "요약"}

TAB_LABEL_EN = {
    "overview": "Overview", "tasks": "Tasks", "agents": "Agents", "decisions": "Decisions",
    "git": "Git", "activity": "Activity", "commands": "Commands", "backlog": "Backlog", "models": "Models",
}

OWNER_LABELS = {
    "legacy-claude": "Claude Code",
    "native-agy": "Antigravity (agy)",
    "paseo": "Paseo",
}

CLAUDE_PRESETS = {
    "default": {"implementer": "opus", "verifier": "sonnet", "architect": "fable", "researcher": "sonnet", "designer": "sonnet", "Explore": "haiku"},
    "economy": {"implementer": "haiku", "verifier": "sonnet", "architect": "fable", "researcher": "haiku", "designer": "haiku", "Explore": "haiku"},
    "balanced": {"implementer": "sonnet", "verifier": "opus", "architect": "fable", "researcher": "sonnet", "designer": "sonnet", "Explore": "haiku"},
    "performance": {"implementer": "opus", "verifier": "fable", "architect": "fable", "researcher": "opus", "designer": "opus", "Explore": "sonnet"},
}

TUI_COPY_REPLACEMENTS = (
    ("웹 관제에서 보이지 않는다", "ab-tui(외부 프로세스)에서 보이지 않는다"),
    ("웹 요청 결과는 보인다", "ab-tui 명령 결과는 보인다"),
    ("갱신 간격은 화면 오른쪽 위에서 바꾼다", "갱신 간격·배치·팔레트·언어는 위 버튼에서 바꾼다"),
    ("서버 끄기", "TUI 닫기"),
)


def char_width(ch: str) -> int:
    if ord(ch) < 32 or ord(ch) == 127:
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def str_width(text: str) -> int:
    return sum(char_width(c) for c in text)


def fit_width(text: str, width: int) -> str:
    if width <= 0:
        return ""
    out, w = [], 0
    for ch in text:
        cw = char_width(ch)
        if w + cw > width:
            if width >= 2 and out:
                while out and w + 1 > width:
                    w -= char_width(out.pop())
                out.append("…")
            break
        out.append(ch)
        w += cw
    return "".join(out)


def adapt_tui_copy(text: str) -> str:
    for old, new in TUI_COPY_REPLACEMENTS:
        text = text.replace(old, new)
    return text


def open_in_browser(target_path: Path) -> bool:
    try:
        uri = target_path.resolve().as_uri()
        return bool(webbrowser.open(uri))
    except Exception:
        return False


def git_paths(project: Path):
    def _git(*args):
        p = subprocess.run(
            ["git", "-C", str(project), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
        )
        return p.returncode, p.stdout.strip()

    rc1, root = _git("rev-parse", "--show-toplevel")
    rc2, common = _git("rev-parse", "--git-common-dir")
    if rc1 != 0 or rc2 != 0:
        return project.resolve(), None
    r = Path(root).resolve()
    c = Path(common)
    if not c.is_absolute():
        c = (project / c).resolve()
    return r, c


def run_sched(root: Path, args: list[str], session_secret: str | None = None):
    sched = root / ".claude" / "hooks" / "sched.py"
    if not sched.is_file():
        return 2, "", "sched.py not found"
    env = env_clean.clean_child_env(os.environ)
    if session_secret:
        env["ASTERBRAID_USER_SESSION"] = session_secret
    try:
        p = subprocess.run(
            [sys.executable, str(sched), *args],
            cwd=str(root), env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=20,
        )
        out, err = p.stdout, p.stderr
        if session_secret:
            out, err = out.replace(session_secret, "[REDACTED]"), err.replace(session_secret, "[REDACTED]")
        return p.returncode, out, err
    except Exception as e:
        return 2, "", env_clean.redact_text(str(e), (session_secret,))


def run_model_config(root: Path, args: list[str]):
    mc = root / ".claude" / "hooks" / "model_config.py"
    if not mc.is_file():
        return 2, "", "model_config.py not found"
    env = env_clean.clean_child_env(os.environ)
    try:
        p = subprocess.run(
            [sys.executable, str(mc), *args],
            cwd=str(root), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=15,
        )
        return p.returncode, p.stdout, p.stderr
    except Exception as e:
        return 2, "", str(e)


class TuiState:
    def __init__(self, project: Path, color: bool = True, refresh_s: float = 2.0):
        self.root, self.common = git_paths(project)
        self.color = color
        self.refresh_s = refresh_s
        self.layout_mode = "auto"  # auto | compact | wide | mini
        self.palette = "theme"
        self.lang = "ko"  # ko | en
        self.tick = 0
        self.tab = 0  # 0..8 matching V.TABS
        self.cursor = 0
        self.task_mode = "list"  # list | timeline
        self.task_filter = "all"  # all | active | waiting | blocked | done
        self.show_done_tasks = False
        self.show_done_agents = False
        self.show_all_away = False
        self.errors_only = False
        self.expanded_tasks: set[str] = set()
        self.expanded_groups: set[str] = set()
        self.snap = None
        self.meta = {"state": "missing", "generated_at": None, "checked_at": None, "error": None}
        self.owner = {"known": True, "kind": "legacy-claude", "label": "Claude Code", "fence": None, "epoch": 0}
        self.profile = P.default_profile()
        self.claude_models: dict[str, str] = {}
        self.claude_draft: dict[str, str] | None = None
        self.claude_efforts: dict[str, str | None] = {}
        self.claude_effort_support = "unverified"
        self.action_log: list[dict] = []
        self.user_session: dict | None = None
        self.auth_error: str | None = None
        self.message = ""
        self.should_quit = False
        self.last_refresh = 0.0
        # Modals
        self.select_box: dict | None = None
        self.input_box: dict | None = None  # {"title", "prompt", "text", "on_submit"}
        self.doc_box: dict | None = None  # {"title", "lines", "scroll"}
        # Mouse hitmaps
        self.hit_tabs: list[tuple[int, int, int, int]] = []
        self.hit_items: list[tuple[int, int, int, int]] = []
        self.hit_select: list[tuple[int, int, int, int]] = []
        self.hit_jumps: list[tuple[int, int, int, int]] = []
        self.refresh()

    def open_user_session(self) -> None:
        """Authenticate on a real terminal before entering raw/VT mode. Never borrow agent credentials."""
        if not W.stdio_is_tty():
            self.auth_error = "대화형 터미널이 아닙니다. Windows Terminal/PowerShell에서 다시 실행하세요."
            return
        try:
            attempt = W.open_user_session(self.root, USER_SESSION_MINUTES)
        except (W.A.ActionError, OSError):
            self.auth_error = "사용자 세션을 열지 못했습니다. TUI를 다시 실행하세요."
            return
        if not attempt.info:
            self.auth_error = "사용자 인증 실패: 터미널의 [sched] 메시지를 확인하고 TUI를 다시 실행하세요."
            return
        self.user_session = attempt.info
        self.auth_error = None
        self.refresh()
        self.message = "사용자 인증 완료 (8시간 동안 변경 가능)"

    def close_user_session(self) -> None:
        """Close only this TUI's session. Do not print or retain its secret."""
        session, self.user_session = self.user_session, None
        if session:
            self.auth_error = "사용자 세션이 종료됐습니다. TUI를 다시 실행하세요."
            error = W.close_user_session(self.root, session["id"])
            if error:
                print("[ab-tui] 사용자 세션 종료 실패. 만료되거나 직접 닫을 때까지 남을 수 있습니다.",
                      file=sys.stderr, flush=True)

    def read_only_reason(self) -> str | None:
        if self.auth_error:
            return self.auth_error
        if self.user_session:
            expires = V.ms(self.user_session.get("expires"))
            if expires is None or expires <= int(time.time() * 1000):
                return "사용자 세션이 만료됐습니다. TUI를 다시 실행하세요."
        return None

    def allow_change(self) -> bool:
        reason = self.read_only_reason()
        if reason:
            self.message = f"거부: {reason}"
            return False
        return True

    def run_sched(self, args: list[str]):
        # Read-only Core calls do not need the session. All writes use the scoped TUI credential.
        if args[0] in ("snapshot", "dashboard"):
            return run_sched(self.root, args)
        reason = self.read_only_reason()
        if reason:
            return 2, "", reason
        secret = self.user_session["session"] if self.user_session else None
        rc, out, err = run_sched(self.root, args, session_secret=secret)
        if rc != 0 and secret and "사용자 세션이 없거나 닫혔거나 만료됐다" in err:
            self.auth_error = "사용자 세션이 닫혔거나 만료됐습니다. TUI를 다시 실행하세요."
        return rc, out, err

    def c(self, code: str, text: str) -> str:
        return f"{code}{text}{RESET}" if self.color and code else text

    def tone(self, name: str, text: str, bold: bool = False) -> str:
        pal = PALETTE_TONES.get(self.palette, PALETTE_TONES["theme"])
        code = pal.get(name, "")
        if bold:
            code = BOLD + code
        return self.c(code, text)

    def active_provider(self) -> str:
        kind = (self.owner or {}).get("kind", "legacy-claude")
        return "agy" if kind == "native-agy" else "claude"

    def _load_claude_models_and_efforts(self) -> None:
        rc, out, _ = run_model_config(self.root, ["status"])
        if rc == 0 and out.strip():
            try:
                data = json.loads(out)
                if isinstance(data, dict) and isinstance(data.get("models"), dict):
                    self.claude_models = data["models"]
            except ValueError:
                pass
        rc2, out2, _ = run_model_config(self.root, ["effort-status"])
        if rc2 == 0 and out2.strip():
            try:
                data2 = json.loads(out2)
                if isinstance(data2, dict) and isinstance(data2.get("efforts"), dict):
                    self.claude_efforts = data2["efforts"]
                    self.claude_effort_support = str(data2.get("support") or "unverified")
            except ValueError:
                pass

    def refresh(self) -> None:
        self.tick = (self.tick + 1) % len(SPINNER)
        self.last_refresh = time.time()
        now_ms = int(self.last_refresh * 1000)
        if self.common is not None:
            dash = self.common / "claude-auto" / "dashboard.json"
            err_file = self.common / "claude-auto" / "dashboard.error.json"
            if dash.is_file():
                try:
                    self.snap = json.loads(dash.read_text(encoding="utf-8"))
                    err_msg = None
                    state_str = "ok"
                    if err_file.is_file() and err_file.stat().st_mtime > dash.stat().st_mtime:
                        state_str = "stale"
                        err_msg = "dashboard.error.json 기록됨"
                    self.meta = {
                        "state": state_str,
                        "generated_at": self.snap.get("generated_at"),
                        "checked_at": V.iso_utc(now_ms),
                        "error": err_msg,
                    }
                except Exception as e:
                    self.meta = {"state": "stale", "generated_at": None, "checked_at": V.iso_utc(now_ms), "error": str(e)}
            else:
                self.snap = None
                self.meta = {"state": "missing", "generated_at": None, "checked_at": V.iso_utc(now_ms), "error": None}
        else:
            self.snap = None
            self.meta = {"state": "missing", "generated_at": None, "checked_at": V.iso_utc(now_ms), "error": "Git 저장소가 아닙니다"}

        # Read owner directly from state.json (zero lock contention)
        owner_loaded = False
        if self.common is not None:
            st_path = self.common / "claude-auto" / "state.json"
            if st_path.is_file():
                try:
                    st_data = json.loads(st_path.read_text(encoding="utf-8"))
                    ow = st_data.get("owner")
                    kind = ow.get("kind") if isinstance(ow, dict) and ow.get("kind") else "legacy-claude"
                    epoch = ow.get("epoch", 0) if isinstance(ow, dict) else 0
                    self.owner = {
                        "known": True,
                        "kind": kind,
                        "label": OWNER_LABELS.get(kind, kind),
                        "id": ow.get("id") if isinstance(ow, dict) else None,
                        "acquired_at": ow.get("acquired_at") if isinstance(ow, dict) else None,
                        "last_write_at": ow.get("last_write_at") if isinstance(ow, dict) else None,
                        "enforced": bool(ow is not None or st_data.get("caller_check") == "on"),
                        "fence": f"{kind}:{epoch}" if kind != "legacy-claude" else None,
                        "epoch": epoch,
                    }
                    owner_loaded = True
                except Exception:
                    pass
        if not owner_loaded:
            self.owner = {"known": True, "kind": "legacy-claude", "label": "Claude Code", "fence": None, "epoch": 0}

        try:
            self.profile = P.load_profile(self.root)
        except P.ConfigError as e:
            self.message = f"config.json 오류: {e}"

        # Performance: only invoke model_config.py when on Models tab or not yet loaded
        if V.TABS[self.tab] == "models" or not self.claude_models:
            self._load_claude_models_and_efforts()

    def _build_preview_links(self) -> dict:
        if not self.snap or self.common is None:
            return {}
        previews_root = (self.common / "claude-auto" / "previews").resolve()
        links = {}
        for rel in V.preview_files_needed(self.snap):
            cand = Path(rel)
            if not cand.is_absolute():
                cand = (previews_root / rel).resolve()
            try:
                cand.relative_to(previews_root)
                if cand.is_file():
                    links[rel] = {"href": str(cand)}
            except ValueError:
                pass
        return links

    def _current_view(self) -> dict:
        tab_id = V.TABS[self.tab]
        now_ms = int(time.time() * 1000)
        reason = self.read_only_reason()
        server = {"mode": "read-only" if reason else "write", "read_only_reason": reason, "by": "tui",
                  "session_id": self.user_session["id"] if self.user_session and not reason else None}
        opts = V.normalize_opts({
            "tab": tab_id,
            "mode": self.task_mode,
            "filter": self.task_filter,
            "done": "1" if self.show_done_tasks else "0",
            "errors": "1" if self.errors_only else "0",
            "away_all": "1" if self.show_all_away else "0",
        })
        return V.build_view(self.snap, self.meta, self.owner, server, opts, now_ms, self.action_log, self._build_preview_links())

    def _configured_model_for_state(self, state_name: str) -> str:
        role_map = {
            "IMPLEMENTING": "implementer", "VERIFYING": "verifier",
            "DESIGNING": "architect", "RESEARCHING": "researcher", "PREVIEWING": "designer",
        }
        role = role_map.get(state_name)
        if not role:
            return ""
        if self.active_provider() == "agy":
            rcfg = ((self.profile.get("providers") or {}).get("agy") or {}).get("roles", {}).get(role) or {}
            return P.format_agy_subagent_model(rcfg.get("model", "inherit"), rcfg.get("effort"))
        return self.claude_models.get(role, "")

    def _agent_tree_blocks(self) -> list:
        if not self.snap:
            return [{"type": "line", "segs": [{"text": "스냅샷 없음", "tone": "dim"}]}]
        tasks = [t for t in (self.snap.get("tasks") or []) if isinstance(t, dict)]
        running_states = ("RESEARCHING", "DESIGNING", "PREVIEWING", "IMPLEMENTING", "VERIFYING", "MERGING")
        active = [t for t in tasks if t.get("state") in running_states or (t.get("state") not in ("COMPLETED", "CANCELLED") and (t.get("agent") or t.get("verifiers_assigned")))]
        finished = [t for t in tasks if t.get("state") in ("COMPLETED", "CANCELLED") and (t.get("agent") or t.get("verifiers_assigned") or (t.get("evidence") or {}).get("items"))]
        shown = active + (finished if self.show_done_agents else [])
        out = []
        if not shown:
            msg = "참여 중인 에이전트가 없다"
            if finished and not self.show_done_agents:
                msg += f" (끝난 작업 {len(finished)}건)"
            out.append({"type": "line", "segs": [{"text": msg, "tone": "dim"}]})
            return out
        for t in shown:
            sym, label, tone = V.mark(t.get("state"))
            out.append({"type": "line", "segs": [
                {"text": f"{sym} ", "tone": tone, "bold": True},
                {"text": f"{t.get('id')} ", "tone": "plain", "bold": True},
                {"text": f"[{label}] ", "tone": tone},
                {"text": str(t.get("title") or "")[:36], "tone": "dim"},
            ]})
            m = self._configured_model_for_state(str(t.get("state") or ""))
            m_tag = f" · 모델 {m}" if m else ""
            if t.get("agent"):
                out.append({"type": "line", "segs": [
                    {"text": "  └ ", "tone": "dim"},
                    {"text": f"▶ {t['agent']}", "tone": "info", "bold": True},
                    {"text": f" · {label}{m_tag}", "tone": "plain"},
                    {"text": " · ", "tone": "dim", "ago": t.get("updated") or t.get("started")},
                ]})
            seen_v = set()
            for vname in t.get("verifiers_assigned") or []:
                seen_v.add(vname)
                vm = self._configured_model_for_state("VERIFYING")
                vm_tag = f" · 모델 {vm}" if vm else ""
                out.append({"type": "line", "segs": [
                    {"text": "  └ ", "tone": "dim"},
                    {"text": f"◎ {vname}", "tone": "info", "bold": True},
                    {"text": f" · 검증{vm_tag}", "tone": "plain"},
                ]})
            for ev in ((t.get("evidence") or {}).get("items") or []):
                vn = ev.get("verifier")
                if vn and vn not in seen_v:
                    seen_v.add(vn)
                    out.append({"type": "line", "segs": [
                        {"text": "  └ ", "tone": "dim"},
                        {"text": f"✓ {vn}", "tone": "ok" if ev.get("verdict") == "PASS" else "err", "bold": True},
                        {"text": f" · {ev.get('verdict', '')}", "tone": "dim"},
                    ]})
        return out

    def _annotate_agent_models(self, blocks: list) -> list:
        if not self.snap:
            return blocks
        kept = []
        for b in blocks:
            if isinstance(b, dict) and b.get("type") == "section" and "슬롯을 잡은 작업" in str(b.get("title") or ""):
                break
            kept.append(b)
        done_lbl = "끝난 에이전트 숨기기" if self.show_done_agents else "끝난 에이전트 보기"
        kept.append({"type": "section", "title": "작업별 에이전트"})
        kept.append({"type": "actions", "actions": [{"kind": "tui_done_agents", "label": done_lbl}]})
        kept.extend(self._agent_tree_blocks())
        return kept

    def _prepare_tab_blocks(self, tab_id: str, vd: dict) -> list:
        blocks = list(vd.get("blocks") or [])
        if tab_id == "tasks":
            mode_lbl = "타임라인" if self.task_mode == "timeline" else "목록"
            filt_map = {"all": "전체", "active": "진행", "waiting": "대기", "blocked": "보류", "done": "완료"}
            done_lbl = "완료 숨기기" if self.show_done_tasks else "완료 보기"
            blocks.insert(0, {"type": "actions", "actions": [
                {"kind": "tui_task_mode", "label": f"보기: {mode_lbl}"},
                {"kind": "tui_task_filter", "label": f"필터: {filt_map.get(self.task_filter, self.task_filter)}"},
                {"kind": "tui_done_tasks", "label": done_lbl},
            ]})
        elif tab_id == "agents":
            blocks = self._annotate_agent_models(blocks)
        elif tab_id == "decisions" and self.snap:
            pend = V.pending_away(self.snap)
            if len(pend) > V.AWAY_SHOWN:
                lbl = "최근 것만 보기" if self.show_all_away else f"모두 보기 ({len(pend)}건)"
                blocks.append({"type": "actions", "actions": [{"kind": "tui_away_all", "label": lbl}]})
        elif tab_id == "activity":
            err_lbl = "전체 보기" if self.errors_only else "오류·경고만"
            blocks.insert(0, {"type": "actions", "actions": [{"kind": "tui_errors_only", "label": err_lbl}]})
        elif tab_id == "commands":
            # Add TUI settings controls (refresh, layout, palette, language) right under 화면 section
            settings_acts = [
                {"kind": "tui_refresh_rate", "label": f"갱신: {int(self.refresh_s)}s"},
                {"kind": "tui_layout", "label": f"배치: {LAYOUT_LABELS.get(self.layout_mode, self.layout_mode)}"},
                {"kind": "tui_palette", "label": f"색: {PALETTE_LABELS.get(self.palette, self.palette)}"},
                {"kind": "tui_lang", "label": f"언어: {'한국어' if self.lang == 'ko' else 'English'}"},
            ]
            insert_at = min(2, len(blocks))
            blocks.insert(insert_at, {"type": "actions", "actions": settings_acts})
        return blocks

    def _collect_view_actions(self, blocks: list) -> list[dict]:
        found = []
        for b in blocks:
            if not isinstance(b, dict):
                continue
            btype = b.get("type")
            if btype == "actions":
                for act in b.get("actions") or b.get("items") or []:
                    if isinstance(act, dict) and act.get("kind"):
                        k = str(act["kind"])
                        found.append({"kind": k if k.startswith("tui_") else "view_action", "action": act, "label": adapt_tui_copy(str(act.get("label") or k))})
            elif btype == "item":
                has_detail = bool(b.get("detail") and b.get("id"))
                is_open = has_detail and b["id"] in self.expanded_tasks
                if has_detail:
                    found.append({"kind": "tui_toggle_task", "task_id": b["id"], "label": f"상세: {b['id']}"})
                for act in b.get("actions") or []:
                    if not isinstance(act, dict) or not act.get("kind"):
                        continue
                    if act.get("in_detail") and not is_open:
                        continue
                    found.append({"kind": "view_action", "action": act, "label": adapt_tui_copy(str(act.get("label") or act["kind"]))})
            elif btype in ("group", "card"):
                gid = b.get("id")
                is_open = (gid in self.expanded_groups) if (gid and b.get("collapsed")) else (not b.get("collapsed"))
                if gid and b.get("toggle"):
                    lbl = b["toggle"][1] if is_open else b["toggle"][0]
                    found.append({"kind": "tui_toggle_group", "group_id": gid, "label": lbl})
                if is_open:
                    found.extend(self._collect_view_actions(b.get("blocks") or b.get("body") or []))
        return found

    def items_for_tab(self, view_data: dict | None = None) -> list[dict]:
        tab_id = V.TABS[self.tab]
        if tab_id == "models":
            items = []
            prov = self.active_provider()
            if prov == "agy":
                agy_cfg = self.profile.setdefault("providers", {}).setdefault("agy", {})
                policy = agy_cfg.get("model_policy", "fixed")
                items.append({"kind": "agy_policy", "label": f"[정책 전환] model_policy: {policy} (fixed ↔ adaptive)"})
                items.append({"kind": "agy_preset", "preset": "default", "label": "[프리셋] default (기본: Neon+Carbon+Helium)"})
                items.append({"kind": "agy_preset", "preset": "economy", "label": "[프리셋] economy (절약: Helium Med/High + Neon)"})
                items.append({"kind": "agy_preset", "preset": "balanced", "label": "[프리셋] balanced (균형: Helium High + Neon + Carbon)"})
                items.append({"kind": "agy_preset", "preset": "performance", "label": "[프리셋] performance (고성능: Neon + Carbon)"})
                items.append({"kind": "agy_preset", "preset": "inherit", "label": "[프리셋] inherit (전 역할 세션 상속)"})
                roles = agy_cfg.setdefault("roles", {})
                for role in P.SUBAGENT_ROLES:
                    rcfg = roles.get(role, {"model": "inherit"})
                    m = rcfg.get("model", "inherit")
                    e = rcfg.get("effort")
                    disp = P.format_agy_subagent_model(m, e)
                    items.append({"kind": "agy_role_model", "role": role, "label": f"  {role:<12} 모델: {disp}  [Enter: 모델 변경]"})
                    entry = next((x for x in P.AGY_MODEL_CATALOG if x["id"] == m), None)
                    if entry and entry["efforts"]:
                        items.append({"kind": "agy_role_effort", "role": role, "label": f"  {role:<12} effort: {e or 'default'}  [Enter: effort 변경]"})
            else:
                cur_models = self.claude_draft if self.claude_draft is not None else self.claude_models
                items.append({"kind": "claude_preset", "preset": "default", "label": "[프리셋] default (기본값)"})
                items.append({"kind": "claude_preset", "preset": "economy", "label": "[프리셋] economy (절약)"})
                items.append({"kind": "claude_preset", "preset": "balanced", "label": "[프리셋] balanced (균형)"})
                items.append({"kind": "claude_preset", "preset": "performance", "label": "[프리셋] performance (고성능)"})
                for role in ("implementer", "verifier", "architect", "researcher", "designer", "Explore"):
                    if role in cur_models:
                        m = cur_models[role]
                        orig = self.claude_models.get(role)
                        diff = f" (파일: {orig} → 선택: {m})" if (self.claude_draft is not None and orig != m) else ""
                        items.append({"kind": "claude_role_model", "role": role, "label": f"  {role:<14} 모델: {m}{diff}  [Enter: 모델 변경]"})
                if self.claude_draft is not None and self.claude_draft != self.claude_models:
                    if self.claude_draft.get("implementer") != self.claude_draft.get("verifier"):
                        items.append({"kind": "claude_apply", "label": "[모델 설정 적용] (MD 파일 수정 · 재확인)"})
                    items.append({"kind": "claude_discard", "label": "[선택 취소 · 파일 다시 읽기]"})
            return items
        vd = view_data if view_data is not None else self._current_view()
        blocks = self._prepare_tab_blocks(tab_id, vd)
        return self._collect_view_actions(blocks)

    def _open_doc_viewer(self, task_id: str) -> None:
        t = V.task_by_id(self.snap, task_id) if self.snap else None
        notes = V.listof((t or {}).get("notes"))
        if not notes:
            self.message = f"{task_id}에 연결된 문서가 없습니다."
            return
        rel = str(notes[-1])
        docs_root = (self.root / "docs" / "asterbraid").resolve()
        cand = (self.root / rel).resolve()
        try:
            cand.relative_to(docs_root)
        except ValueError:
            self.message = f"docs/asterbraid 밖 경로라 열지 않음: {rel}"
            return
        if not cand.is_file():
            self.message = f"문서를 찾지 못함: {rel}"
            return
        lines = cand.read_text(encoding="utf-8", errors="replace").splitlines()
        self.doc_box = {"title": f"{task_id} · {rel} (↑↓ 스크롤 / Esc 닫기)", "lines": lines[:400], "scroll": 0}

    def activate_selected(self) -> None:
        items = self.items_for_tab()
        if not items:
            self.message = "실행할 버튼이 없습니다."
            return
        idx = max(0, min(self.cursor, len(items) - 1))
        item = items[idx]
        kind = item["kind"]
        if kind.startswith(("agy_", "claude_")) and not self.allow_change():
            return

        # --- TUI local toggles & settings ---
        if kind == "tui_task_mode":
            self.task_mode = "timeline" if self.task_mode == "list" else "list"
            self.message = f"작업 보기 → {'타임라인' if self.task_mode == 'timeline' else '목록'}"
            return
        if kind == "tui_task_filter":
            order = ("all", "active", "waiting", "blocked", "done")
            self.task_filter = order[(order.index(self.task_filter) + 1) % len(order)]
            self.message = f"작업 필터 → {self.task_filter}"
            return
        if kind == "tui_done_tasks":
            self.show_done_tasks = not self.show_done_tasks
            self.message = "완료 작업 표시" if self.show_done_tasks else "완료 작업 숨김"
            return
        if kind == "tui_done_agents":
            self.show_done_agents = not self.show_done_agents
            self.message = "끝난 에이전트 표시" if self.show_done_agents else "끝난 에이전트 숨김"
            return
        if kind == "tui_away_all":
            self.show_all_away = not self.show_all_away
            return
        if kind == "tui_errors_only":
            self.errors_only = not self.errors_only
            self.message = "오류·경고만 표시" if self.errors_only else "전체 활동 표시"
            return
        if kind == "tui_toggle_task":
            tid = item["task_id"]
            if tid in self.expanded_tasks:
                self.expanded_tasks.remove(tid)
            else:
                self.expanded_tasks.add(tid)
            return
        if kind == "tui_toggle_group":
            gid = item["group_id"]
            if gid in self.expanded_groups:
                self.expanded_groups.remove(gid)
            else:
                self.expanded_groups.add(gid)
            return
        if kind == "tui_refresh_rate":
            idx_r = REFRESH_RATES.index(self.refresh_s) if self.refresh_s in REFRESH_RATES else 1
            self.refresh_s = REFRESH_RATES[(idx_r + 1) % len(REFRESH_RATES)]
            self.message = f"갱신 간격 → {int(self.refresh_s)}초"
            return
        if kind == "tui_layout":
            idx_l = LAYOUT_MODES.index(self.layout_mode) if self.layout_mode in LAYOUT_MODES else 0
            self.layout_mode = LAYOUT_MODES[(idx_l + 1) % len(LAYOUT_MODES)]
            self.message = f"배치 모드 → {LAYOUT_LABELS[self.layout_mode]}"
            return
        if kind == "tui_palette":
            opts = [{"value": p, "label": f"{p} — {PALETTE_LABELS[p]}"} for p in PALETTES]
            cur_i = PALETTES.index(self.palette) if self.palette in PALETTES else 0
            def pick_pal(v):
                self.palette = v
                self.message = f"팔레트 → {PALETTE_LABELS[v]}"
            self.select_box = {"title": "색 팔레트 선택 (Enter 확정 / Esc 취소)", "options": opts, "cursor": cur_i, "on_pick": pick_pal}
            return
        if kind == "tui_lang":
            self.lang = "en" if self.lang == "ko" else "ko"
            self.message = f"Language → {'English' if self.lang == 'en' else '한국어'}"
            return

        # --- AGY Model Controls ---
        if kind == "agy_policy":
            agy_cfg = self.profile.setdefault("providers", {}).setdefault("agy", {})
            nxt = "adaptive" if agy_cfg.get("model_policy", "fixed") == "fixed" else "fixed"
            agy_cfg["model_policy"] = nxt
            P.save_profile(self.root, self.profile)
            self.message = f"AGY model_policy → {nxt} 저장 완료"
            self.refresh()
            return
        if kind == "agy_preset":
            preset = item["preset"]
            agy_cfg = self.profile.setdefault("providers", {}).setdefault("agy", {})
            agy_cfg["roles"] = {r: dict(v) for r, v in P.AGY_PRESETS[preset].items()}
            P.save_profile(self.root, self.profile)
            synced = P.sync_agy_agent_models(self.root, self.profile)
            tail = f" (+{len(synced)}개 agent MD inherit 복구)" if synced else ""
            self.message = f"AGY 프리셋 '{preset}' 적용 완료{tail}"
            self.refresh()
            return
        if kind == "agy_role_model":
            role = item["role"]
            agy_cfg = self.profile.setdefault("providers", {}).setdefault("agy", {})
            roles = agy_cfg.setdefault("roles", {})
            cur = roles.get(role, {}).get("model", "inherit")
            opts = [{"value": m["id"], "label": f"{m['id']}  — {m['label']}"} for m in P.AGY_MODEL_CATALOG]
            cur_idx = next((i for i, o in enumerate(opts) if o["value"] == cur), 0)
            def apply_model(val: str):
                if not self.allow_change():
                    return
                entry = next((x for x in P.AGY_MODEL_CATALOG if x["id"] == val), None)
                new_cfg = {"model": val}
                if entry and entry["efforts"]:
                    prev_eff = roles.get(role, {}).get("effort")
                    new_cfg["effort"] = prev_eff if prev_eff in entry["efforts"] else entry["efforts"][0]
                roles[role] = new_cfg
                P.save_profile(self.root, self.profile)
                synced = P.sync_agy_agent_models(self.root, self.profile)
                tail = f" (+{len(synced)}개 agent MD inherit 복구)" if synced else ""
                self.message = f"{role} → {P.format_agy_subagent_model(val, new_cfg.get('effort'))} 저장{tail}"
                self.refresh()
            self.select_box = {"title": f"{role} 모델 선택 (Enter 확정 / Esc 취소)", "options": opts, "cursor": cur_idx, "on_pick": apply_model}
            return
        if kind == "agy_role_effort":
            role = item["role"]
            agy_cfg = self.profile.setdefault("providers", {}).setdefault("agy", {})
            roles = agy_cfg.setdefault("roles", {})
            rcfg = roles.setdefault(role, {"model": "Gemini Helium", "effort": "low"})
            entry = next((x for x in P.AGY_MODEL_CATALOG if x["id"] == rcfg.get("model")), None)
            if not entry or not entry["efforts"]:
                return
            opts = [{"value": e, "label": f"{e} ({P.EFFORT_DISPLAY.get(e, e)})"} for e in entry["efforts"]]
            cur_idx = next((i for i, o in enumerate(opts) if o["value"] == rcfg.get("effort")), 0)
            def apply_effort(val: str):
                if not self.allow_change():
                    return
                rcfg["effort"] = val
                P.save_profile(self.root, self.profile)
                synced = P.sync_agy_agent_models(self.root, self.profile)
                tail = f" (+{len(synced)}개 agent MD inherit 복구)" if synced else ""
                self.message = f"{role} effort → {val} 저장{tail}"
                self.refresh()
            self.select_box = {"title": f"{role} effort 선택 (Enter 확정 / Esc 취소)", "options": opts, "cursor": cur_idx, "on_pick": apply_effort}
            return

        # --- Claude Model Controls (with presets, draft/apply/discard) ---
        if kind == "claude_preset":
            self.claude_draft = dict(CLAUDE_PRESETS[item["preset"]])
            self.message = f"Claude 프리셋 '{item['preset']}' 미리보기 — 아래 [모델 설정 적용]으로 저장"
            return
        if kind == "claude_role_model":
            role = item["role"]
            base = self.claude_draft if self.claude_draft is not None else dict(self.claude_models)
            cur = base.get(role, "sonnet")
            opts = [{"value": m["id"], "label": f"{m['id']}  — {m['label']}"} for m in P.CLAUDE_MODEL_CATALOG]
            cur_idx = next((i for i, o in enumerate(opts) if o["value"] == cur), 0)
            def apply_claude(val: str):
                draft = dict(self.claude_draft if self.claude_draft is not None else self.claude_models)
                draft[role] = val
                self.claude_draft = draft
                if draft.get("implementer") == draft.get("verifier"):
                    self.message = "경고: implementer와 verifier는 서로 다른 모델이어야 적용됩니다"
                else:
                    self.message = f"Claude {role} → {val} (미리보기 — [모델 설정 적용]을 누르세요)"
            self.select_box = {"title": f"Claude {role} 모델 선택 (Enter 확정 / Esc 취소)", "options": opts, "cursor": cur_idx, "on_pick": apply_claude}
            return
        if kind == "claude_apply":
            if not self.claude_draft:
                return
            rc, _, err = run_model_config(
                self.root,
                ["apply", json.dumps(self.claude_draft), "--expected", json.dumps(self.claude_models)],
            )
            if rc == 0:
                self.claude_draft = None
                self._load_claude_models_and_efforts()
                self.message = "Claude 모델 설정 적용 및 재확인 완료"
            else:
                self.message = f"적용 거부: {err.strip()[:80]}"
            return
        if kind == "claude_discard":
            self.claude_draft = None
            self._load_claude_models_and_efforts()
            self.message = "선택 취소 · 파일 다시 읽기 완료"
            return

        if kind == "view_action":
            self._run_view_action(item["action"])

    def _run_view_action(self, act: dict) -> None:
        ak = act.get("kind")
        body = act.get("body") or {}
        if ak == "refresh":
            self.run_sched(["snapshot"])
            self.refresh()
            self.message = "스냅샷 갱신 및 새로고침 완료"
            return
        if ak == "shutdown":
            opts = [{"value": "yes", "label": "TUI 닫기"}, {"value": "no", "label": "취소"}]
            def do_quit(val):
                if val == "yes":
                    self.should_quit = True
            self.select_box = {"title": "ab-tui를 닫을까요?", "options": opts, "cursor": 0, "on_pick": do_quit}
            return
        if ak == "dashboard":
            rc, out, err = self.run_sched(["dashboard"])
            if rc == 0:
                try:
                    p = Path(json.loads(out).get("dashboard", ""))
                    opened = open_in_browser(p) if p.is_file() else False
                    self.message = f"브라우저로 대시보드 열기: {p.name}" if opened else f"대시보드 생성: {p}"
                except ValueError:
                    self.message = "대시보드 생성 완료"
            else:
                self.message = f"거부: {err.strip()[:80]}"
            return
        if ak == "preview":
            href = act.get("endpoint") or ""
            p = Path(href)
            if p.is_file():
                opened = open_in_browser(p)
                self.message = f"브라우저로 미리보기 열기: {p.name}" if opened else f"파일 경로: {p}"
            else:
                self.message = f"미리보기 파일을 찾지 못함: {href}"
            return
        if ak == "comparison":
            did = body.get("decision") or ""
            rc, out, err = self.run_sched(["dashboard", "--comparison", str(did)])
            if rc == 0:
                try:
                    p = Path(json.loads(out).get("file", ""))
                    opened = open_in_browser(p) if p.is_file() else False
                    self.message = f"비교 화면 열기: {p.name}" if opened else f"비교 파일: {p}"
                except ValueError:
                    self.message = "비교 화면 생성 완료"
            else:
                self.message = f"거부: {err.strip()[:80]}"
            return
        if ak == "doc":
            # endpoint looks like /api/doc?task=<tid>
            ep = str(act.get("endpoint") or "")
            tid = ep.split("task=", 1)[1] if "task=" in ep else str(body.get("task") or "")
            self._open_doc_viewer(tid)
            return
        if ak == "decide-comment" and body.get("decision"):
            did = str(body["decision"])
            def submit_comment(text: str):
                text = text.strip()
                if not text:
                    self.message = "빈 의견은 보내지 않습니다."
                    return
                rc, _, err = self.run_sched(["decide", "comment", did, f"--note={text}"])
                self.message = f"결정 {did}에 의견 기록 완료" if rc == 0 else f"거부: {err.strip()[:80]}"
                self.refresh()
            self.input_box = {"title": f"결정 {did} · 다른 안/의견 입력 (Enter 제출 / Esc 취소)", "text": "", "on_submit": submit_comment}
            return
        if ak == "revise" and body.get("task"):
            tid = str(body["task"])
            ver = body.get("version")
            def submit_revise(text: str):
                text = text.strip()
                if not text:
                    self.message = "수정 요청 내용을 입력해 주세요."
                    return
                r_args = ["revise", tid, f"--feedback={text}"]
                if ver:
                    r_args += ["--version", str(ver)]
                rc, _, err = self.run_sched(r_args)
                self.message = f"{tid} 수정 요청 기록 완료" if rc == 0 else f"거부: {err.strip()[:80]}"
                self.refresh()
            self.input_box = {"title": f"미리보기 {tid} v{ver or ''} 수정 요청 (Enter 제출 / Esc 취소)", "text": "", "on_submit": submit_revise}
            return
        if ak == "away-review-all":
            keys = body.get("keys") or []
            ok_cnt, last_err = 0, ""
            for k in keys:
                rc, _, err = self.run_sched(["away-review", str(k), "--keep"])
                if rc == 0:
                    ok_cnt += 1
                else:
                    last_err = err.strip()[:60]
            self.message = f"자동 결정 {ok_cnt}/{len(keys)}건 이대로 둠 완료" + (f" (일부 거부: {last_err})" if last_err else "")
            self.refresh()
            return

        args = None
        if ak == "pause":
            args = ["pause", "--reason", "ab-tui"]
        elif ak == "resume":
            args = ["resume"]
        elif ak == "limit" and body.get("pool"):
            slots = (self.snap or {}).get("slots") or {}
            cur_lim = (slots.get(body["pool"]) or {}).get("limit", 1)
            nxt = min(16, max(1, int(cur_lim) + int(body.get("delta", 0))))
            args = ["limit", str(body["pool"]), str(nxt)]
        elif ak == "approve" and body.get("task"):
            t = V.task_by_id(self.snap, body["task"])
            v = V.latest_version(t or {})
            if v:
                args = ["approve", str(body["task"]), "--version", str(v["n"]), "--sha", str(v["sha256"])[:16], "--by", "tui"]
        elif ak == "decide-answer" and body.get("decision") and body.get("choice"):
            args = ["decide", "answer", str(body["decision"]), "--choice", str(body["choice"]), "--by", "tui"]
        elif ak == "review-mode" and body.get("mode"):
            args = ["review-mode", str(body["mode"])]
        elif ak == "decision-policy":
            sel = act.get("select") or {}
            raw_opts = sel.get("options") or [
                {"value": "direct", "label": "직접 결정"},
                {"value": "away", "label": "자리 비움"},
                {"value": "all", "label": "전부 위임"},
            ]
            opts = [{"value": o["value"], "label": f"{o['label']}" + (f" — {o['help']}" if o.get("help") else "")} for o in raw_opts]
            cur = sel.get("value") or V.decision_policy_value(self.snap or {})
            cur_idx = next((i for i, o in enumerate(opts) if o["value"] == cur), 0)
            def apply_policy(val: str):
                p_args = ["decision-policy", val]
                rc2, _, err2 = self.run_sched(p_args)
                self.message = f"결정 모드 → {val} 적용 완료" if rc2 == 0 else f"거부: {err2.strip()[:80]}"
                self.refresh()
            self.select_box = {"title": "사용자 결정 위임 선택 (Enter 확정 / Esc 취소)", "options": opts, "cursor": cur_idx, "on_pick": apply_policy}
            return
        elif ak == "unblock" and body.get("task"):
            args = ["unblock", str(body["task"]), "--reason", "ab-tui"]
        elif ak == "priority" and body.get("task"):
            t = V.task_by_id(self.snap, body["task"])
            cur_p = int((t or {}).get("priority") or 0)
            new_p = int(body["priority"]) if "priority" in body else (cur_p + int(body.get("delta", 0)))
            args = ["priority", str(body["task"]), str(new_p)]
        elif ak == "away-review" and body.get("key"):
            mode = body.get("mode") or body.get("action")
            if mode in ("keep", "redo"):
                args = ["away-review", str(body["key"]), f"--{mode}"]
        if not args:
            self.message = f"지원되지 않는 액션: {act.get('label')}"
            return
        rc, _, err = self.run_sched(args)
        ok = rc == 0
        msg = f"{adapt_tui_copy(str(act.get('label')))} 완료" if ok else f"거부: {err.strip()[:80]}"
        self.message = msg
        self.action_log.append({"at": V.iso_utc(int(time.time() * 1000)), "kind": ak, "target": body.get("task") or body.get("decision") or "", "ok": ok, "message": msg})
        self.refresh()

    # --- Rendering ---

    def _render_segs(self, segs: list, now_ms: int, cols: int, line_idx: int = -1, jumps: list | None = None) -> str:
        styled_parts = []
        used = 0
        for s in segs:
            if not isinstance(s, dict):
                continue
            txt = adapt_tui_copy(str(s.get("text") or ""))
            if s.get("ago"):
                t_ms = V.ms(s["ago"])
                if t_ms is not None:
                    txt += V.fmt_dur(max(0, now_ms - t_ms)) + " 전"
            if not txt:
                continue
            rem = cols - used
            if rem <= 0:
                break
            clipped = fit_width(txt, rem)
            w = str_width(clipped)
            if jumps is not None and line_idx >= 0 and s.get("tab") in V.TABS:
                jumps.append((line_idx, used + 1, used + w, V.TABS.index(s["tab"])))
            used += w
            styled_parts.append(self.tone(s.get("tone") or "plain", clipped, bool(s.get("bold"))))
        return "".join(styled_parts)

    def _render_bar(self, item: dict, cols: int) -> str:
        label = str(item.get("label") or "")
        text = str(item.get("text") or "")
        ratio = max(0.0, min(1.0, float(item.get("ratio") or 0)))
        bar_w = max(8, min(16, cols - str_width(label) - str_width(text) - 4))
        filled = int(round(bar_w * ratio))
        bar = "█" * filled + "░" * (bar_w - filled)
        return f"{label} {self.tone('ok', bar)} {text}"

    def _render_timeline(self, b: dict, now_ms: int, cols: int) -> list[str]:
        t_from = V.ms(b.get("from")) or now_ms
        t_to = max(t_from + 1000, V.ms(b.get("to")) or now_ms)
        span_ms = t_to - t_from
        id_w = 13
        lane_w = max(12, cols - id_w - 2)
        per_cell = V.fmt_dur(span_ms / lane_w)
        from_ago = V.fmt_dur(max(0, now_ms - t_from))
        out = [self.tone("dim", fit_width(f"{' ' * id_w}{from_ago} 전 → 지금 (칸당 {per_cell})", cols))]
        for row in b.get("rows") or []:
            cells = [" "] * lane_w
            for sp in row.get("spans") or []:
                s_ms = V.ms(sp.get("start"))
                e_ms = V.ms(sp.get("end")) or t_to
                if s_ms is None:
                    continue
                c0 = max(0, min(lane_w - 1, int((s_ms - t_from) / span_ms * lane_w)))
                c1 = max(c0 + 1, min(lane_w, int((e_ms - t_from) / span_ms * lane_w) + 1))
                ch = str(sp.get("char") or "█")[:1]
                for ci in range(c0, c1):
                    cells[ci] = ch
            tid = fit_width(str(row.get("id") or ""), id_w - 1)
            pad = " " * max(1, id_w - str_width(tid))
            out.append(self.tone(row.get("tone") or "plain", tid) + pad + self.tone("info", "".join(cells)))
        if b.get("legend"):
            out.append(self.tone("dim", fit_width(str(b["legend"]), cols)))
        return out

    def _render_blocks(self, blocks: list, now_ms: int, cols: int, action_idx_ref: list[int],
                       hits: list | None = None, jumps: list | None = None) -> list[str]:
        out = []
        for b in blocks:
            if not isinstance(b, dict):
                continue
            btype = b.get("type")
            if btype == "line":
                out.append(self._render_segs(b.get("segs") or [], now_ms, cols, len(out), jumps))
            elif btype == "section":
                title = str(b.get("title") or "")
                prefix = f"── {title} "
                fill = max(2, cols - str_width(prefix))
                out.append(self.tone("dim", prefix + "─" * fill))
            elif btype == "bars":
                for it in b.get("items") or []:
                    out.append(self._render_bar(it, cols))
            elif btype == "timeline":
                out.extend(self._render_timeline(b, now_ms, cols))
            elif btype == "item":
                has_detail = bool(b.get("detail") and b.get("id"))
                is_open = has_detail and b["id"] in self.expanded_tasks
                if has_detail:
                    idx = action_idx_ref[0]
                    action_idx_ref[0] += 1
                    sel = idx == self.cursor
                    prefix = "▾ " if is_open else "▸ "
                    if hits is not None:
                        hits.append((len(out), 1, cols, idx))
                    rendered_line = prefix + self._render_segs(b.get("segs") or [], now_ms, max(10, cols - 2))
                    out.append(self.c(REV, rendered_line) if sel else rendered_line)
                else:
                    out.append(self._render_segs(b.get("segs") or [], now_ms, cols, len(out), jumps))
                for sub_segs in b.get("sub") or []:
                    if isinstance(sub_segs, list):
                        out.append("  " + self._render_segs(sub_segs, now_ms, max(10, cols - 2)))
                if is_open:
                    for det in b.get("detail") or []:
                        if isinstance(det, dict) and det.get("type") == "line":
                            out.append("    " + self._render_segs(det.get("segs") or [], now_ms, max(10, cols - 4)))
                        elif isinstance(det, dict) and det.get("label"):
                            out.append("    " + self.tone("dim", fit_width(f"{det['label']}: {det.get('value', '')}", max(10, cols - 4))))
                visible_acts = [a for a in (b.get("actions") or []) if not a.get("in_detail") or is_open]
                if visible_acts:
                    parts, col_pos = [], 3
                    line_idx = len(out)
                    for act in visible_acts:
                        idx = action_idx_ref[0]
                        action_idx_ref[0] += 1
                        sel = idx == self.cursor
                        lbl = adapt_tui_copy(str(act.get("label") or ""))
                        raw_lbl = f" ▸ [{lbl}] " if sel else f" [{lbl}] "
                        w = str_width(raw_lbl)
                        if hits is not None:
                            hits.append((line_idx, col_pos, col_pos + w - 1, idx))
                        col_pos += w + 1
                        parts.append(self.c(REV + BOLD, raw_lbl) if sel else self.tone("info", raw_lbl))
                    out.append("  " + " ".join(parts))
            elif btype == "notice":
                level = b.get("level") or b.get("kind") or "info"
                tone = "err" if level == "error" else ("warn" if level in ("warn", "read_only") else "dim")
                out.append(self.tone(tone, fit_width(adapt_tui_copy(str(b.get("text") or "")), cols)))
            elif btype == "actions":
                parts, col_pos = [], 1
                line_idx = len(out)
                for act in b.get("actions") or b.get("items") or []:
                    idx = action_idx_ref[0]
                    action_idx_ref[0] += 1
                    sel = idx == self.cursor
                    lbl = adapt_tui_copy(str(act.get("label") or ""))
                    raw_lbl = f" ▸ [{lbl}] " if sel else f" [{lbl}] "
                    w = str_width(raw_lbl)
                    if hits is not None:
                        hits.append((line_idx, col_pos, col_pos + w - 1, idx))
                    col_pos += w + 1
                    parts.append(self.c(REV + BOLD, raw_lbl) if sel else self.tone("info", raw_lbl))
                if parts:
                    out.append(" ".join(parts))
            elif btype in ("group", "card"):
                head = b.get("head") or b.get("title")
                gid = b.get("id")
                is_open = (gid in self.expanded_groups) if (gid and b.get("collapsed")) else (not b.get("collapsed"))
                if isinstance(head, list):
                    out.append(self._render_segs(head, now_ms, cols))
                elif isinstance(head, str) and head:
                    out.append(self.tone("plain", fit_width(head, cols), bold=True))
                if gid and b.get("toggle"):
                    idx = action_idx_ref[0]
                    action_idx_ref[0] += 1
                    sel = idx == self.cursor
                    lbl = b["toggle"][1] if is_open else b["toggle"][0]
                    raw_lbl = f" ▸ [{lbl}] " if sel else f" [{lbl}] "
                    if hits is not None:
                        hits.append((len(out), 1, str_width(raw_lbl), idx))
                    out.append(self.c(REV + BOLD, raw_lbl) if sel else self.tone("info", raw_lbl))
                if is_open:
                    sub_hits = [] if hits is not None else None
                    sub_jumps = [] if jumps is not None else None
                    base = len(out)
                    sub_lines = self._render_blocks(b.get("body") or b.get("blocks") or [], now_ms, cols, action_idx_ref, sub_hits, sub_jumps)
                    out.extend(sub_lines)
                    if hits is not None and sub_hits:
                        for li, cs, ce, idx in sub_hits:
                            hits.append((base + li, cs, ce, idx))
                    if jumps is not None and sub_jumps:
                        for li, cs, ce, ti in sub_jumps:
                            jumps.append((base + li, cs, ce, ti))
        return out

    def _render_tabs(self, tabs: list, cols: int, start_row: int) -> list[str]:
        rows_out, cur_line, cur_w = [], [], 0
        self.hit_tabs = []
        for i, t in enumerate(tabs):
            label = TAB_LABEL_EN.get(t["id"], t["label"]) if self.lang == "en" else t["label"]
            badge = f" {t['badge']}" if t.get("badge") else ""
            raw = f"{i + 1}: {label}{badge}  "
            rw = str_width(raw)
            if cur_line and cur_w + rw > cols:
                rows_out.append("".join(cur_line))
                cur_line, cur_w = [], 0
            row_1 = start_row + len(rows_out)
            self.hit_tabs.append((row_1, cur_w + 1, cur_w + rw - 1, i))
            styled = self.c(REV + BOLD, f"{i + 1}: {label}{badge}") + "  " if i == self.tab else self.tone("dim", raw)
            cur_line.append(styled)
            cur_w += rw
        if cur_line:
            rows_out.append("".join(cur_line))
        return rows_out

    def _render_models_tab(self, cols: int, hits: list) -> list[str]:
        prov = self.active_provider()
        out = [
            self.tone("dim", f"── 모델 ({prov.upper()} · {self.owner.get('label')}) " + "─" * max(2, cols - 30)),
            self.tone("dim", "Manager는 메인 세션의 /model로 변경한다 (아래는 6개 서브에이전트 설정)"),
        ]
        items = self.items_for_tab()
        if not items:
            out.append(self.tone("dim", "표시할 모델 설정이 없습니다."))
            return out
        self.cursor = max(0, min(self.cursor, len(items) - 1))
        for i, item in enumerate(items):
            sel = i == self.cursor
            prefix = "▸ " if sel else "  "
            txt = fit_width(prefix + item["label"], cols)
            hits.append((len(out), 1, max(1, str_width(txt)), i))
            out.append(self.c(REV, txt) if sel else txt)
        if prov == "claude":
            draft = self.claude_draft or self.claude_models
            if draft.get("implementer") and draft.get("implementer") == draft.get("verifier"):
                out.append(self.tone("warn", "⚠ implementer와 verifier는 서로 다른 모델이어야 적용됩니다"))
            out.append(self.tone("dim", f"── 서브에이전트 effort ({self.claude_effort_support}) " + "─" * max(2, cols - 36)))
            for role in ("implementer", "verifier", "architect", "researcher", "designer", "Explore"):
                val = self.claude_efforts.get(role) or "미설정"
                out.append(self.tone("dim", f"  {role:<14}: {val}"))
        return out

    def _render_select_box(self, cols: int, start_row: int) -> list[str]:
        sb = self.select_box
        if not sb:
            return []
        self.hit_select = []
        opts = sb["options"]
        sb["cursor"] = max(0, min(sb["cursor"], len(opts) - 1))
        title = fit_width(sb["title"], cols - 4)
        out = [self.tone("accent", f"┌─ {title} " + "─" * max(1, cols - str_width(title) - 5) + "┐", bold=True)]
        for i, o in enumerate(opts):
            sel = i == sb["cursor"]
            prefix = "▸ " if sel else "  "
            txt = fit_width(prefix + o["label"], cols - 2)
            row_1 = start_row + len(out)
            self.hit_select.append((row_1, 1, cols, i))
            out.append(self.c(REV + BOLD, txt) if sel else txt)
        out.append(self.tone("dim", "└" + "─" * max(1, cols - 2) + "┘"))
        return out

    def _render_input_box(self, cols: int) -> list[str]:
        ib = self.input_box
        if not ib:
            return []
        title = fit_width(ib["title"], cols - 4)
        val = fit_width(ib["text"] + "█", cols - 4)
        return [
            self.tone("accent", f"┌─ {title} " + "─" * max(1, cols - str_width(title) - 5) + "┐", bold=True),
            f"│ {val}",
            self.tone("dim", "└" + "─" * max(1, cols - 2) + "┘"),
        ]

    def _render_doc_box(self, cols: int, max_rows: int) -> list[str]:
        db = self.doc_box
        if not db:
            return []
        title = fit_width(db["title"], cols - 4)
        lines = db["lines"]
        view_h = max(4, max_rows - 2)
        db["scroll"] = max(0, min(db["scroll"], max(0, len(lines) - view_h)))
        out = [self.tone("accent", f"┌─ {title} " + "─" * max(1, cols - str_width(title) - 5) + "┐", bold=True)]
        for ln in lines[db["scroll"]:db["scroll"] + view_h]:
            out.append(fit_width(ln, cols))
        out.append(self.tone("dim", "└" + "─" * max(1, cols - 2) + "┘"))
        return out

    def handle_click(self, col: int, row: int) -> bool:
        if self.doc_box or self.input_box:
            return False
        if self.select_box:
            for r, cs, ce, idx in self.hit_select:
                if r == row and cs <= col <= ce:
                    sb = self.select_box
                    self.select_box = None
                    sb["on_pick"](sb["options"][idx]["value"])
                    return True
            self.select_box = None
            return True
        for r, cs, ce, tab_idx in self.hit_tabs:
            if r == row and cs <= col <= ce:
                self.tab = tab_idx
                self.cursor = 0
                self.message = ""
                if V.TABS[self.tab] == "models":
                    self._load_claude_models_and_efforts()
                return True
        for r, cs, ce, item_idx in self.hit_items:
            if r == row and cs <= col <= ce:
                self.cursor = item_idx
                self.activate_selected()
                return True
        for r, cs, ce, tab_idx in self.hit_jumps:
            if r == row and cs <= col <= ce:
                self.tab = tab_idx
                self.cursor = 0
                return True
        return False

    def render(self, cols: int = 80, rows: int = 24) -> str:
        cols = max(40, cols)
        now_ms = int(time.time() * 1000)
        vd = self._current_view()
        self.hit_items = []
        self.hit_select = []
        self.hit_jumps = []
        lines = []
        # 1. Header (+ live spinner)
        hdr_jumps: list = []
        hdr_lines = self._render_blocks(vd.get("header") or [], now_ms, cols - 2, [0], None, hdr_jumps)
        if hdr_lines:
            hdr_lines[0] = hdr_lines[0] + " " + self.tone("ok", SPINNER[self.tick])
        for li, cs, ce, ti in hdr_jumps:
            self.hit_jumps.append((1 + li, cs, ce, ti))
        lines.extend(hdr_lines)
        lines.append(self.tone("dim", "─" * cols))
        # 2. 9-tab bar
        lines.extend(self._render_tabs(vd.get("tabs") or [], cols, start_row=len(lines) + 1))
        # 3. Active modal or tab body
        body_start_row = len(lines) + 1
        max_body = max(6, rows - len(lines) - 3)
        if self.doc_box:
            lines.extend(self._render_doc_box(cols, max_body))
        elif self.input_box:
            lines.extend(self._render_input_box(cols))
        elif self.select_box:
            lines.extend(self._render_select_box(cols, start_row=body_start_row))
        else:
            tab_id = V.TABS[self.tab]
            # Match register.tsx: exclude button-heavy tabs (decisions, commands, models) from wide rail
            wide_ok = (self.layout_mode == "wide" or (self.layout_mode == "auto" and cols >= 100))
            use_rail = (wide_ok and self.layout_mode != "mini" and tab_id in ("overview", "tasks", "git", "activity") and self.snap is not None)
            rail_w = 38 if use_rail else 0
            main_w = (cols - rail_w - 3) if use_rail else cols
            raw_hits: list = []
            raw_jumps: list = []
            if tab_id == "models":
                body = self._render_models_tab(main_w, raw_hits)
                sel_line = min(len(body) - 1, self.cursor + 2) if body else 0
            else:
                items = self.items_for_tab(vd)
                if items:
                    self.cursor = max(0, min(self.cursor, len(items) - 1))
                blocks = self._prepare_tab_blocks(tab_id, vd)
                body = self._render_blocks(blocks, now_ms, main_w, [0], raw_hits, raw_jumps)
                sel_line = next((i for i, ln in enumerate(body) if ("▸ [" in ln or (self.color and REV in ln))), 0)
            if self.layout_mode == "mini":
                max_body = min(max_body, 6)
            if len(body) > max_body:
                start = max(0, min(sel_line - max_body // 2, len(body) - max_body))
                visible = body[start:start + max_body]
            else:
                start = 0
                visible = body
            for li, cs, ce, idx in raw_hits:
                if start <= li < start + len(visible):
                    self.hit_items.append((body_start_row + (li - start), cs, ce, idx))
            for li, cs, ce, ti in raw_jumps:
                if start <= li < start + len(visible):
                    self.hit_jumps.append((body_start_row + (li - start), cs, ce, ti))
            if use_rail:
                rail_blocks = [{"type": "section", "title": "에이전트"}] + self._agent_tree_blocks()
                rail_lines = self._render_blocks(rail_blocks, now_ms, rail_w, [9999])
                h = max(len(visible), min(max_body, len(rail_lines)))
                sep = self.tone("dim", " │ ")
                for row_i in range(h):
                    left_s = visible[row_i] if row_i < len(visible) else ""
                    right_s = rail_lines[row_i] if row_i < len(rail_lines) else ""
                    lw = str_width(ANSI_RE.sub("", left_s))
                    pad = " " * max(0, main_w - lw)
                    lines.append(left_s + pad + sep + right_s)
            else:
                lines.extend(visible)
        # 4. Footer
        lines.append(self.tone("dim", "─" * cols))
        if self.message:
            lines.append(self.tone("warn", fit_width(f"▶ {self.message}", cols)))
        if self.doc_box:
            hint = "↑↓:스크롤  Esc/q:닫기"
        elif self.input_box:
            hint = "글 입력 후 Enter:제출  Backspace:지움  Esc:취소"
        elif self.select_box:
            hint = "↑↓/클릭:선택  Enter:확정  Esc:취소"
        else:
            hint = "1-9/클릭:탭  ↑↓←→/Tab/클릭:버튼  Enter:실행  p:일시정지  r:새로고침  q:종료"
        lines.append(self.tone("dim", fit_width(hint, cols)))
        return "\n".join(lines)


def _parse_sgr_mouse(buf: str):
    if not buf.startswith("<") or not buf.endswith("M"):
        return None
    parts = buf[1:-1].split(";")
    if len(parts) != 3:
        return None
    try:
        btn, col, row = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if btn == 0:
        return ("MOUSE", col, row)
    return ""


def _win_getch_wait(msvcrt_mod, wait_s: float = 0.03):
    deadline = time.time() + wait_s
    while time.time() < deadline:
        if msvcrt_mod.kbhit():
            return msvcrt_mod.getwch()
        time.sleep(0.002)
    return None


def read_key_timeout(timeout: float):
    if os.name == "nt":
        import msvcrt
        deadline = time.time() + timeout
        while time.time() < deadline:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):
                    ext = _win_getch_wait(msvcrt, 0.05) or ""
                    return {"H": "UP", "P": "DOWN", "K": "LEFT", "M": "RIGHT"}.get(ext, "")
                if ch == "\x1b":
                    nxt = _win_getch_wait(msvcrt, 0.03)
                    if nxt is None:
                        return "ESC"
                    if nxt == "[":
                        first = _win_getch_wait(msvcrt, 0.03)
                        if first is None:
                            return "ESC"
                        if first == "<":
                            seq = "<"
                            while len(seq) < 32:
                                c2 = _win_getch_wait(msvcrt, 0.03)
                                if c2 is None:
                                    break
                                seq += c2
                                if c2 in ("M", "m"):
                                    break
                            return _parse_sgr_mouse(seq) or ""
                        return {"A": "UP", "B": "DOWN", "D": "LEFT", "C": "RIGHT"}.get(first, "")
                    if nxt == "O":
                        code = _win_getch_wait(msvcrt, 0.03) or ""
                        return {"A": "UP", "B": "DOWN", "D": "LEFT", "C": "RIGHT"}.get(code, "")
                    return "ESC"
                return ch
            time.sleep(0.03)
        return None
    import select
    r, _, _ = select.select([sys.stdin], [], [], timeout)
    if not r:
        return None
    ch = sys.stdin.read(1)
    if ch == "\x1b":
        r2, _, _ = select.select([sys.stdin], [], [], 0.05)
        if not r2:
            return "ESC"
        nxt = sys.stdin.read(1)
        if nxt == "[":
            first = sys.stdin.read(1)
            if first == "<":
                seq = "<"
                while len(seq) < 32:
                    c2 = sys.stdin.read(1)
                    seq += c2
                    if c2 in ("M", "m"):
                        break
                return _parse_sgr_mouse(seq) or ""
            return {"A": "UP", "B": "DOWN", "D": "LEFT", "C": "RIGHT"}.get(first, "")
        if nxt == "O":
            return {"A": "UP", "B": "DOWN", "D": "LEFT", "C": "RIGHT"}.get(sys.stdin.read(1), "")
        return "ESC"
    return ch


def _win_vt_mode(enable: bool, saved_mode=None):
    if os.name != "nt":
        return None
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        h_in = k32.GetStdHandle(-10)
        if enable:
            orig = ctypes.c_uint32()
            if not k32.GetConsoleMode(h_in, ctypes.byref(orig)):
                return None
            new_mode = (orig.value | 0x0200 | 0x0010 | 0x0080) & ~0x0040
            k32.SetConsoleMode(h_in, new_mode)
            return orig.value
        if saved_mode is not None:
            k32.SetConsoleMode(h_in, saved_mode)
    except Exception:
        pass
    return None


def run_interactive(state: TuiState) -> int:
    win_mode = _win_vt_mode(True)
    if os.name != "nt":
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        tty.setcbreak(fd)
    else:
        old = None
    try:
        sys.stdout.write("\x1b[?25l\x1b[?1000h\x1b[?1006h")
        sys.stdout.flush()
        while True:
            size = shutil.get_terminal_size((80, 24))
            sys.stdout.write(CLEAR_HOME + state.render(size.columns, size.lines))
            sys.stdout.flush()
            key = read_key_timeout(state.refresh_s)
            if key is None:
                state.refresh()
                continue
            if isinstance(key, tuple) and key[0] == "MOUSE":
                state.handle_click(key[1], key[2])
                if state.should_quit:
                    return 0
                continue
            if state.doc_box:
                if key in ("ESC", "q", "Q"):
                    state.doc_box = None
                elif key in ("UP", "k", "K"):
                    state.doc_box["scroll"] = max(0, state.doc_box["scroll"] - 1)
                elif key in ("DOWN", "j", "J"):
                    state.doc_box["scroll"] += 1
                continue
            if state.input_box:
                ib = state.input_box
                if key == "ESC":
                    state.input_box = None
                elif key in ("\r", "\n"):
                    state.input_box = None
                    ib["on_submit"](ib["text"])
                elif key in ("\x08", "\x7f"):
                    ib["text"] = ib["text"][:-1]
                elif isinstance(key, str) and len(key) == 1 and ord(key) >= 32:
                    ib["text"] += key
                continue
            if state.select_box:
                sb = state.select_box
                opts = sb["options"]
                if key in ("ESC", "q", "Q"):
                    state.select_box = None
                elif key in ("UP", "LEFT", "k", "K"):
                    sb["cursor"] = (sb["cursor"] - 1) % len(opts)
                elif key in ("DOWN", "RIGHT", "j", "J", "\t"):
                    sb["cursor"] = (sb["cursor"] + 1) % len(opts)
                elif key in ("\r", "\n"):
                    state.select_box = None
                    sb["on_pick"](opts[sb["cursor"]]["value"])
                continue
            if key in ("q", "Q", "\x03"):
                return 0
            if key in ("r", "R"):
                state.run_sched(["snapshot"])
                state.refresh()
                state.message = "새로고침 완료"
            elif key in ("1", "2", "3", "4", "5", "6", "7", "8", "9"):
                state.tab = int(key) - 1
                state.cursor = 0
                state.message = ""
                if V.TABS[state.tab] == "models":
                    state._load_claude_models_and_efforts()
            elif key in ("UP", "k", "K"):
                items = state.items_for_tab()
                if items:
                    state.cursor = (state.cursor - 1) % len(items)
            elif key in ("DOWN", "j", "J", "\t"):
                items = state.items_for_tab()
                if items:
                    state.cursor = (state.cursor + 1) % len(items)
            elif key == "LEFT":
                items = state.items_for_tab()
                if items:
                    state.cursor = (state.cursor - 1) % len(items)
                else:
                    state.tab = (state.tab - 1) % len(V.TABS)
                    state.cursor = 0
            elif key == "RIGHT":
                items = state.items_for_tab()
                if items:
                    state.cursor = (state.cursor + 1) % len(items)
                else:
                    state.tab = (state.tab + 1) % len(V.TABS)
                    state.cursor = 0
            elif key in ("\r", "\n"):
                state.activate_selected()
                if state.should_quit:
                    return 0
            elif key in ("v", "V") and V.TABS[state.tab] == "tasks":
                state.task_mode = "timeline" if state.task_mode == "list" else "list"
                state.message = f"작업 보기 → {'타임라인' if state.task_mode == 'timeline' else '목록'}"
            elif key in ("f", "F") and V.TABS[state.tab] == "tasks":
                order = ("all", "active", "waiting", "blocked", "done")
                state.task_filter = order[(order.index(state.task_filter) + 1) % len(order)]
                state.message = f"작업 필터 → {state.task_filter}"
            elif key in ("p", "P"):
                paused = bool((state.snap or {}).get("paused"))
                args = ["resume"] if paused else ["pause", "--reason", "ab-tui"]
                rc, _, err = state.run_sched(args)
                state.message = "재개 완료" if (rc == 0 and paused) else ("일시정지 완료" if rc == 0 else f"거부: {err.strip()[:60]}")
                state.refresh()
    finally:
        sys.stdout.write("\x1b[?1000l\x1b[?1006l\x1b[?25h\n")
        sys.stdout.flush()
        _win_vt_mode(False, win_mode)
        if old is not None:
            import termios
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="AsterBraid standalone terminal UI (zero port, stdlib-only, 9-tab Pane parity)")
    ap.add_argument("--project", default=".", help="Target Git project root (default: .)")
    ap.add_argument("--refresh", type=float, default=2.0, help="Auto-refresh interval in seconds (default: 2.0)")
    ap.add_argument("--tab", type=int, default=1, choices=list(range(1, 10)), help="Initial tab (1-9)")
    ap.add_argument("--once", action="store_true", help="Render once and exit (non-interactive)")
    ap.add_argument("--read-only", action="store_true", help="View only; skip the user-session confirmation")
    ap.add_argument("--no-color", action="store_true", help="Disable ANSI color codes")
    args = ap.parse_args(argv)

    state = TuiState(Path(args.project), color=not args.no_color, refresh_s=max(0.5, args.refresh))
    state.tab = args.tab - 1
    if args.once or not sys.stdin.isatty():
        state.auth_error = "비대화형 조회"
        size = shutil.get_terminal_size((80, 24))
        print(state.render(size.columns, size.lines))
        return 0
    try:
        if args.read_only:
            state.auth_error = "--read-only 옵션"
        else:
            state.open_user_session()
        return run_interactive(state)
    finally:
        state.close_user_session()


if __name__ == "__main__":
    sys.exit(main())
