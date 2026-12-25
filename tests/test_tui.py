"""Unit tests for standalone stdlib `ab-tui` and platform-aware AGY/Claude model selection."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = ROOT / "asterbraid"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from integrations.config import profile as P  # noqa: E402
from integrations.tui import launcher as tui_launcher  # noqa: E402
from integrations.tui import tui  # noqa: E402


def run(cmd, cwd, check=True):
    return subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=check,
    )


def init_project(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    run(["git", "init", "-b", "main"], path)
    run(["git", "config", "user.email", "test@example.com"], path)
    run(["git", "config", "user.name", "Test"], path)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    run(["git", "add", "README.md"], path)
    run(["git", "commit", "-m", "init"], path)
    run([sys.executable, str(PRODUCT / "asterbraid.py"), "install", str(path), "--yes"], PRODUCT)
    run(["git", "switch", "-c", "integration"], path)
    sched = path / ".claude" / "hooks" / "sched.py"
    run([sys.executable, str(sched), "init"], path)
    return path


# Real Core TTY proof in isolated temporary projects (POSIX test runner only).
def confirmed_process(cmd, cwd):
    import pty
    import select
    import time
    master, slave = pty.openpty()
    proc = None
    try:
        proc = subprocess.Popen(cmd, cwd=str(cwd), stdin=slave, stderr=slave, stdout=subprocess.PIPE)
        os.close(slave)
        slave = None
        received = b""
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if not select.select([master], [], [], max(0, deadline - time.monotonic()))[0]:
                break
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            received += chunk
            match = re.search(rb"([A-Z2-9]{6})[^\r\n]*120", received)
            if match:
                os.write(master, match.group(1) + b"\n")
                out, _ = proc.communicate(timeout=20)
                if proc.returncode != 0:
                    raise AssertionError(f"confirmed subprocess failed: exit {proc.returncode}")
                return out.decode("utf-8")
        raise AssertionError("Core did not request a TTY confirmation code")
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.communicate(timeout=5)
        if slave is not None:
            os.close(slave)
        os.close(master)


class TestAbTui(unittest.TestCase):
    def test_tui_once_renders_narrow_and_wide(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            st = tui.TuiState(repo, color=False)
            out40 = st.render(cols=40, rows=20)
            out100 = st.render(cols=100, rows=24)
            self.assertIn("ASTERBRAID", out40)
            self.assertIn("1: 현황", out100)
            self.assertIn("9: 모델", out100)
            self.assertIn("integration", out100)

            res = run([sys.executable, str(ROOT / "integrations" / "tui" / "tui.py"), "--project", str(repo), "--once", "--no-color"], ROOT)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("ASTERBRAID", res.stdout)

    def test_tui_models_tab_adapts_to_agy_and_saves_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            st = tui.TuiState(repo, color=False)
            # Simulate active native-agy owner
            st.owner = {"known": True, "kind": "native-agy", "label": "Antigravity (agy)", "fence": "native-agy:1"}
            st.tab = 8  # 9: 모델
            rendered = st.render(cols=80, rows=30)
            self.assertIn("AGY", rendered)
            self.assertIn("model_policy: fixed", rendered)
            self.assertIn("Gemini Helium", rendered)

            # Toggle model_policy fixed -> adaptive via Enter action
            st.cursor = 0
            st.activate_selected()
            saved = P.load_profile(repo)
            self.assertEqual(saved["providers"]["agy"]["model_policy"], "adaptive")

            # Apply balanced preset (index 3: 0=policy, 1=default, 2=economy, 3=balanced)
            st.owner = {"known": True, "kind": "native-agy", "label": "Antigravity (agy)", "fence": "native-agy:1"}
            st.cursor = 3
            st.activate_selected()
            saved2 = P.load_profile(repo)
            self.assertNotIn("manager", saved2["providers"]["agy"]["roles"])
            self.assertEqual(saved2["providers"]["agy"]["roles"]["implementer"]["model"], "Gemini Helium")
            self.assertEqual(saved2["providers"]["agy"]["roles"]["implementer"]["effort"], "high")
            self.assertEqual(saved2["providers"]["agy"]["roles"]["verifier"]["model"], "Gemini Neon")
            self.assertEqual(saved2["providers"]["agy"]["roles"]["verifier"]["effort"], "high")

    def test_tui_launcher_install_and_uninstall(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            tui_launcher.install(repo)
            self.assertTrue((repo / "ab-tui.cmd").is_file())
            self.assertTrue((repo / "ab-tui").is_file())
            excl = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
            self.assertIn("/ab-tui.cmd", excl)

            tui_launcher.uninstall(repo)
            self.assertFalse((repo / "ab-tui.cmd").exists())
            self.assertFalse((repo / "ab-tui").exists())
            excl2 = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
            self.assertNotIn("/ab-tui.cmd", excl2)

    def test_format_agy_subagent_model(self):
        self.assertEqual(P.format_agy_subagent_model("inherit", "high"), "inherit")
        self.assertEqual(P.format_agy_subagent_model("Gemini Neon", "medium"), "Gemini Neon (Medium)")
        self.assertEqual(P.format_agy_subagent_model("Gemini Hydrogen", "xhigh"), "Gemini Hydrogen (XHigh)")
        self.assertEqual(P.format_agy_subagent_model("Orchestrator (Neon)", "high"), "Orchestrator (Neon)")

    def test_sync_agy_agent_models_updates_md_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            # Install real AGY overlay so .agents/agents/*.md and manifest.json exist
            run([sys.executable, str(ROOT / "integrations" / "agy" / "install.py"), "install", "--target", str(repo)], ROOT)
            # Simulate a broken legacy state where display names were written into frontmatter
            verifier_path = repo / ".agents" / "agents" / "verifier.md"
            verifier_path.write_text(
                verifier_path.read_text(encoding="utf-8").replace("model: inherit", "model: Claude Sonnet 5.5 (High)", 1),
                encoding="utf-8",
            )
            st = tui.TuiState(repo, color=False)
            st.owner = {"known": True, "kind": "native-agy", "label": "Antigravity (agy)", "fence": "native-agy:1"}
            st.tab = 8  # 9: 모델
            st.cursor = 3  # balanced preset
            st.activate_selected()

            # Frontmatter must remain `model: inherit` so `agy` discovers all subagents;
            # per-role models live in `.asterbraid/config.json`.
            verifier_md = verifier_path.read_text(encoding="utf-8")
            self.assertIn("model: inherit", verifier_md)
            self.assertNotIn("Claude Sonnet 5.5", verifier_md)
            impl_md = (repo / ".agents" / "agents" / "implementer.md").read_text(encoding="utf-8")
            self.assertIn("model: inherit", impl_md)
            mgr_md = (repo / ".agents" / "agents" / "manager.md").read_text(encoding="utf-8")
            self.assertIn("model: inherit", mgr_md)
            saved = P.load_profile(repo)
            self.assertEqual(saved["providers"]["agy"]["roles"]["verifier"]["model"], "Gemini Neon")
            self.assertEqual(saved["providers"]["agy"]["roles"]["implementer"]["model"], "Gemini Helium")

            # Verify both ab-agy manifest integrity check and install.py check pass
            import importlib.util
            spec = importlib.util.spec_from_file_location("agy_sess_sync_test", str(repo / ".agents" / "asterbraid" / "session.py"))
            sess = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(sess)
            self.assertEqual(sess.install_problems(repo), [])
            chk = run([sys.executable, str(ROOT / "integrations" / "agy" / "install.py"), "check", "--target", str(repo)], ROOT)
            self.assertEqual(chk.returncode, 0)

    def test_commands_tab_renders_and_executes_buttons(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            st = tui.TuiState(repo, color=False)
            st.tab = 6  # 7: 명령
            rendered = st.render(cols=100, rows=40)
            self.assertIn("▸ [새로고침]", rendered)
            items = st.items_for_tab()
            self.assertGreater(len(items), 10)
            # 1. Pause via button
            st.cursor = next(i for i, x in enumerate(items) if x["action"]["kind"] == "pause")
            st.activate_selected()
            self.assertTrue(bool(st.snap.get("paused")))
            # 2. Resume via button
            items = st.items_for_tab()
            st.cursor = next(i for i, x in enumerate(items) if x["action"]["kind"] == "resume")
            st.activate_selected()
            self.assertFalse(bool(st.snap.get("paused")))
            # 3. Review mode via button
            items = st.items_for_tab()
            st.cursor = next(i for i, x in enumerate(items) if x["action"]["kind"] == "review-mode" and x["action"]["body"].get("mode") == "ask")
            st.activate_selected()
            self.assertEqual(st.snap.get("design_review_mode"), "ask")
            # 4. Limit +1 via button (and verify auto-scroll shows bottom button in small 20-row terminal)
            items = st.items_for_tab()
            st.cursor = next(i for i, x in enumerate(items) if x["action"]["kind"] == "limit" and x["action"]["body"] == {"pool": "implement", "delta": 1})
            small_view = st.render(cols=80, rows=20)
            self.assertIn("▸ [+]", small_view)
            st.activate_selected()
            self.assertEqual(st.snap["slots"]["implement"]["limit"], 4)

    def test_mouse_click_and_selectbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            st = tui.TuiState(repo, color=False)
            st.render(cols=100, rows=30)
            # 1. Parse SGR 1006 mouse press
            self.assertEqual(tui._parse_sgr_mouse("<0;15;5M"), ("MOUSE", 15, 5))
            self.assertEqual(tui._parse_sgr_mouse("<0;15;5m"), None)
            # 2. Click tab 7 (명령) using recorded hit_tabs
            r7, cs7, _, idx7 = next(h for h in st.hit_tabs if h[3] == 6)
            self.assertTrue(st.handle_click(cs7, r7))
            self.assertEqual(st.tab, 6)
            # 3. Render tab 7, click '결정 모드' button -> opens select_box
            st.render(cols=100, rows=40)
            items = st.items_for_tab()
            pol_idx = next(i for i, x in enumerate(items) if x["action"]["kind"] == "decision-policy")
            rp, csp, _, _ = next(h for h in st.hit_items if h[3] == pol_idx)
            self.assertTrue(st.handle_click(csp, rp))
            self.assertIsNotNone(st.select_box)
            # 4. Render select_box, click option 2 ('all') -> applies decision-policy
            box_out = st.render(cols=100, rows=30)
            self.assertIn("사용자 결정 위임 선택", box_out)
            rs, css, _, _ = next(h for h in st.hit_select if h[3] == 2)
            self.assertTrue(st.handle_click(css, rs))
            self.assertIsNone(st.select_box)
            self.assertEqual(st.snap.get("decision_policy"), "all")

    def test_native_agy_authenticated_decision_policy_and_session_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            state_path = repo / ".git" / "claude-auto" / "state.json"
            raw = json.loads(state_path.read_text(encoding="utf-8"))
            secret = "only-for-temporary-test-session"
            manager = "only-for-temporary-test-manager"
            raw["owner"] = {"kind": "native-agy", "epoch": 1}
            raw["manager_token_sha256"] = hashlib.sha256(manager.encode()).hexdigest()
            info = {"id": "abcd1234", "session": secret, "expires": "2099-01-01T00:00:00Z"}
            raw["user_sessions"] = [{"id": info["id"], "sha256": hashlib.sha256(secret.encode()).hexdigest(),
                                     "created": "2020-01-01T00:00:00Z", "expires": info["expires"], "closed": None}]
            state_path.write_text(json.dumps(raw), encoding="utf-8")
            st = tui.TuiState(repo, color=False)
            self.assertEqual(st.active_provider(), "agy")
            # The original unauthenticated invocation is rejected; even inherited agent tokens aren't used.
            with mock.patch.dict(os.environ, {"ASTERBRAID_OWNER": "native-agy:1", "ASTERBRAID_MANAGER_TOKEN": manager,
                                              "ASTERBRAID_USER_SESSION": secret}):
                rc, _, _ = tui.run_sched(repo, ["decision-policy", "all"])
                self.assertNotEqual(rc, 0)
            self.assertEqual(st.snap.get("decision_policy"), "direct")
            with mock.patch.object(tui.W, "stdio_is_tty", return_value=True), \
                 mock.patch.object(tui.W, "open_user_session", return_value=tui.W.SessionAttempt(info, 0, None)) as opener:
                st.open_user_session()
                opener.assert_called_once_with(repo, tui.USER_SESSION_MINUTES)
            self.assertIsNone(st.read_only_reason())
            st.tab = 6
            for policy in ("all", "away", "direct"):
                st.cursor = next(i for i, x in enumerate(st.items_for_tab()) if x.get("action", {}).get("kind") == "decision-policy")
                st.activate_selected()
                self.assertIsNotNone(st.select_box)
                st.select_box["on_pick"](policy)
                st.select_box = None
                self.assertEqual(st.snap.get("decision_policy"), policy, st.message)
                self.assertNotIn(secret, st.render(cols=100, rows=40))
            st.close_user_session()
            self.assertIsNone(st.user_session)
            after = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(after["owner"]["kind"], "native-agy")
            self.assertIsNotNone(after["user_sessions"][0]["closed"])
            self.assertNotIn(secret, state_path.read_text(encoding="utf-8"))
            rc, _, _ = tui.run_sched(repo, ["decision-policy", "all"], session_secret=secret)
            self.assertNotEqual(rc, 0)

    def test_failed_or_expired_session_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            st = tui.TuiState(repo, color=False)
            with mock.patch.object(tui.W, "stdio_is_tty", return_value=True), \
                 mock.patch.object(tui.W, "open_user_session", return_value=tui.W.SessionAttempt(None, 2, None)):
                st.open_user_session()
            st.tab = 6
            self.assertIn("읽기 전용", st.render(cols=100, rows=40))
            self.assertFalse(any(x.get("action", {}).get("kind") == "decision-policy" for x in st.items_for_tab()))
            self.assertEqual(st.run_sched(["decision-policy", "all"])[0], 2)
            self.assertEqual(st.run_sched(["snapshot"])[0], 0)
            self.assertEqual(st.snap.get("decision_policy"), "direct")
            st.auth_error = None
            st.user_session = {"id": "abcd1234", "session": "expired-test", "expires": "2000-01-01T00:00:00Z"}
            self.assertIn("만료", st.read_only_reason())
            self.assertEqual(st.run_sched(["decision-policy", "all"])[0], 2)
            st.tab = 8
            st.cursor = 0
            st.activate_selected()
            self.assertIn("만료", st.message)

    def test_read_only_startup_and_cleanup_after_exception(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            def drive_read_only(st):
                self.assertEqual(st.read_only_reason(), "--read-only 옵션")
                return 0
            with mock.patch.object(sys.stdin, "isatty", return_value=True), \
                 mock.patch.object(tui.W, "open_user_session") as opener, \
                 mock.patch.object(tui, "run_interactive", side_effect=drive_read_only):
                self.assertEqual(tui.main(["--project", str(repo), "--read-only"]), 0)
                opener.assert_not_called()
            info = {"id": "abcd1234", "session": "test-only", "expires": "2099-01-01T00:00:00Z"}
            with mock.patch.object(sys.stdin, "isatty", return_value=True), \
                 mock.patch.object(tui.W, "stdio_is_tty", return_value=True), \
                 mock.patch.object(tui.W, "open_user_session", return_value=tui.W.SessionAttempt(info, 0, None)), \
                 mock.patch.object(tui.W, "close_user_session", return_value=None) as closer, \
                 mock.patch.object(tui, "run_interactive", side_effect=RuntimeError("test failure")):
                with self.assertRaisesRegex(RuntimeError, "test failure"):
                    tui.main(["--project", str(repo)])
                closer.assert_called_once_with(repo, info["id"])

    @unittest.skipUnless(os.name == "posix", "requires a POSIX pseudo-terminal for actual Core TTY proof")
    def test_native_agy_real_tty_session_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            sched = repo / ".claude" / "hooks" / "sched.py"
            # Acquire the owner through the real Core confirmation flow (never edit the owner or bypass proof).
            owner = json.loads(confirmed_process([sys.executable, str(sched), "owner", "acquire", "native-agy"], repo))
            self.assertEqual(owner["kind"], "native-agy")
            driver = """
import json, sys
from integrations.tui import tui
def drive(st):
    assert st.user_session and not st.read_only_reason(), st.read_only_reason()
    assert st.active_provider() == 'agy'
    st.tab = 6
    for policy in ('all', 'away', 'direct'):
        st.cursor = next(i for i, item in enumerate(st.items_for_tab()) if item.get('action', {}).get('kind') == 'decision-policy')
        st.activate_selected()
        st.select_box['on_pick'](policy)
        st.select_box = None
        assert st.snap.get('decision_policy') == policy, st.message
    print(json.dumps({'id': st.user_session['id'], 'policy': st.snap.get('decision_policy')}))
    return 0
tui.run_interactive = drive
sys.exit(tui.main(['--project', sys.argv[1], '--no-color']))
"""
            result = json.loads(confirmed_process([sys.executable, "-c", driver, str(repo)], ROOT))
            self.assertEqual(result["policy"], "direct")
            sessions = json.loads(run([sys.executable, str(sched), "user-session", "list"], repo).stdout)["sessions"]
            session = next(s for s in sessions if s["id"] == result["id"])
            self.assertFalse(session["active"])
            self.assertIsNotNone(session["closed"])
            self.assertEqual(json.loads(run([sys.executable, str(sched), "owner", "status"], repo).stdout)["kind"], "native-agy")

    def test_timeline_priority_doc_viewer_and_input_modal(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_project(Path(tmp) / "repo")
            sched = repo / ".claude" / "hooks" / "sched.py"
            run([sys.executable, str(sched), "add", "--id", "T-1", "--title", "First", "--criteria", "ok", "--paths", "a.py", "--profile", "fast"], repo)
            run([sys.executable, str(sched), "decide", "add", "--id", "D-1", "--title", "Choice", "--question", "Pick?",
                 "--kind", "direction", "--tasks", "T-1", "--option", "A: one", "--option", "B: two",
                 "--pros", "A: fast", "--cons", "B: slow", "--recommend", "A", "--why", "simpler"], repo)
            doc_file = repo / "docs" / "asterbraid" / "design" / "T-1.md"
            doc_file.parent.mkdir(parents=True, exist_ok=True)
            doc_file.write_text("# T-1 Design\nLine 2\n", encoding="utf-8")
            # Attach note path to T-1 in state.json and regenerate snapshot
            st_path = repo / ".git" / "claude-auto" / "state.json"
            raw = json.loads(st_path.read_text(encoding="utf-8"))
            raw["tasks"]["T-1"]["notes"] = ["docs/asterbraid/design/T-1.md"]
            st_path.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
            run([sys.executable, str(sched), "snapshot"], repo)

            st = tui.TuiState(repo, color=False)
            # 1. Tasks tab: timeline renders non-empty timeline rows + legend
            st.tab = 1
            st.task_mode = "timeline"
            tl_out = st.render(cols=100, rows=30)
            self.assertIn("T-1", tl_out)
            self.assertIn("칸당", tl_out)

            # 2. Tasks list: in_detail actions hidden while collapsed, visible after expand -> priority ▲ + doc viewer
            st.task_mode = "list"
            collapsed_items = st.items_for_tab()
            self.assertFalse(any(x.get("action", {}).get("kind") == "priority" for x in collapsed_items))
            t_idx = next(i for i, x in enumerate(collapsed_items) if x["kind"] == "tui_toggle_task")
            st.cursor = t_idx
            st.activate_selected()
            expanded_items = st.items_for_tab()
            p_up = next(i for i, x in enumerate(expanded_items) if x.get("action", {}).get("kind") == "priority" and x["action"]["body"].get("delta") == 1)
            st.cursor = p_up
            st.activate_selected()
            self.assertEqual(st.snap["tasks"][0]["priority"], 1)

            doc_idx = next(i for i, x in enumerate(st.items_for_tab()) if x.get("action", {}).get("kind") == "doc")
            st.cursor = doc_idx
            st.activate_selected()
            self.assertIsNotNone(st.doc_box)
            self.assertIn("# T-1 Design", st.render(cols=80, rows=24))
            st.doc_box = None

            # 3. Decisions tab: decide-comment opens text input modal & submits comment
            st.tab = 3
            d_items = st.items_for_tab()
            c_idx = next(i for i, x in enumerate(d_items) if x.get("action", {}).get("kind") == "decide-comment")
            st.cursor = c_idx
            st.activate_selected()
            self.assertIsNotNone(st.input_box)
            st.input_box["on_submit"]("my custom opinion")
            st.input_box = None
            dec = next(d for d in st.snap["decisions"] if d["id"] == "D-1")
            self.assertTrue(any("my custom opinion" in c.get("note", "") for c in dec.get("comments", [])))

            # 4. Commands tab: settings controls (refresh, layout, language)
            st.tab = 6
            cmd_items = st.items_for_tab()
            lang_idx = next(i for i, x in enumerate(cmd_items) if x["kind"] == "tui_lang")
            st.cursor = lang_idx
            st.activate_selected()
            self.assertEqual(st.lang, "en")
            self.assertIn("1: Overview", st.render(cols=100, rows=30))


if __name__ == "__main__":
    unittest.main()
