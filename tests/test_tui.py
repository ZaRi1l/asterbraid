"""Unit tests for standalone stdlib `ab-tui` and platform-aware AGY/Claude model selection."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
            st = tui.TuiState(repo, color=False)
            st.owner = {"known": True, "kind": "native-agy", "label": "Antigravity (agy)", "fence": "native-agy:1"}
            st.tab = 8  # 9: 모델
            st.cursor = 3  # balanced preset
            st.activate_selected()

            verifier_md = (repo / ".agents" / "agents" / "verifier.md").read_text(encoding="utf-8")
            self.assertIn("model: Gemini Neon (High)", verifier_md)
            impl_md = (repo / ".agents" / "agents" / "implementer.md").read_text(encoding="utf-8")
            self.assertIn("model: Gemini Helium (High)", impl_md)
            mgr_md = (repo / ".agents" / "agents" / "manager.md").read_text(encoding="utf-8")
            self.assertIn("model: inherit", mgr_md)

            # Verify ab-agy manifest integrity check still passes (no modified-file refusal)
            import importlib.util
            spec = importlib.util.spec_from_file_location("agy_sess_sync_test", str(repo / ".agents" / "asterbraid" / "session.py"))
            sess = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(sess)
            self.assertEqual(sess.install_problems(repo), [])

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
