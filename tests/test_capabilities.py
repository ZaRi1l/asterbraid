"""Tests for the common capability table (integrations/capabilities.py + capabilities.json).

Contract: docs/asterbraid/design/2026-12-10-1633-M1-EFFORT-DESIGN.md §4.6·§4.7·§9 (CAP rows) and
docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md §5.8 (native-agy rows), §14 CAP-N1.
Only reads files of this repository and writes temp files outside it.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CAP_PY = REPO / "integrations" / "capabilities.py"
CAP_JSON = REPO / "integrations" / "capabilities.json"


def load_module():
    spec = importlib.util.spec_from_file_location("ncaps_capabilities_under_test", str(CAP_PY))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


caps = load_module()

N_DOCS = "docs/asterbraid/research/2026-12-10-1607-N-DOCS.md"
AGY_CORE = "docs/asterbraid/research/2026-12-10-1445-M0-AGY-CORE.md"
NDES = "docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md"
M1C = "docs/asterbraid/design/2026-12-10-1606-M1-CORE-DESIGN.md"
M1_PIN = "docs/asterbraid/research/2026-12-10-1607-M1-PIN.md"
LIVE = "integrations/agy/LIVE-CHECKLIST.md"
# rows confirmed by the 2026-12-11 agy live run (N-AGYFIX2); every other native-agy row stays not supported
LIVE_SUPPORTED = {("native-agy", "agy", "*", c) for c in ("session-effort", "project-hooks-load", "pretooluse-deny")}

# (mode, provider, role, capability) -> (value, evidence). M1-EFFORT §4.6 three rows + N-DESIGN §5.8.
EXPECTED = {
    ("legacy-claude", "claude-code", "*", "per-role-effort"): ("unverified", M1_PIN),
    ("native-agy", "agy", "*", "per-role-effort"): ("unsupported", N_DOCS),
    ("native-agy", "agy", "*", "session-effort"): ("supported", LIVE),
    ("native-agy", "agy", "*", "project-hooks-load"): ("supported", LIVE),
    ("native-agy", "agy", "*", "pretooluse-deny"): ("supported", LIVE),
    ("native-agy", "agy", "*", "hook-fail-closed"): ("unsupported", N_DOCS),
    ("native-agy", "agy", "*", "stop-continue-gate"): ("unverified", N_DOCS),
    ("native-agy", "agy", "*", "settings-deny"): ("unverified", N_DOCS),
    ("native-agy", "agy", "*", "subagent-branch-worktree"): ("unverified", N_DOCS),
    ("native-agy", "agy", "*", "subagent-tool-restriction"): ("unverified", N_DOCS),
    ("native-agy", "agy", "verifier", "read-only-enforcement"): ("unsupported", NDES),
    ("native-agy", "agy", "*", "manager-token-isolation"): ("unsupported", NDES),
    ("native-agy", "agy", "*", "verifier-token-isolation"): ("unsupported", NDES),
    ("native-agy", "agy", "*", "design-review-caller-check"): ("unsupported", M1C),
    ("native-agy", "agy", "*", "delegation-away"): ("unsupported", AGY_CORE),
    ("native-agy", "agy", "*", "sandbox-core-writes"): ("unverified", None),
    ("native-agy", "agy", "*", "tty-proof-isolation"): ("unverified", None),
    ("native-agy", "agy", "*", "account-error-stop"): ("unverified", None),
    ("native-agy", "agy", "*", "high-risk-user-hold"): ("unverified", M1C),
}


def good_row(**over):
    row = {"mode": "native-agy", "provider": "agy", "role": "*", "capability": "x-cap", "value": "unverified",
           "evidence": None, "checkedAt": None, "note": ""}
    row.update(over)
    return row


class TableFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cap test 한글 "))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)

    def write(self, obj=None, raw=None) -> Path:
        path = self.tmp / "capabilities.json"
        if raw is None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        path.write_bytes(raw)
        return path

    def assertRefused(self, obj=None, raw=None, has=None):
        path = self.write(obj, raw)
        with self.assertRaises(caps.CapabilityError) as cm:
            caps.load(path)
        self.assertIn(str(path), str(cm.exception))
        if has:
            self.assertIn(has, str(cm.exception))


class CapabilitiesLoadTest(TableFiles):
    def test_capabilities_load_valid(self):
        rows = [good_row(), good_row(capability="y-cap", value="partial", evidence="docs/a.md",
                                     checkedAt="2026-12-10", note="일부만 된다")]
        path = self.write({"schema": 1, "rows": rows})
        got = caps.load(path)
        self.assertEqual(got, rows)
        got[0]["value"] = "supported"  # a copy: changing it does not change the next load
        self.assertEqual(caps.load(path)[0]["value"], "unverified")

    def test_capabilities_load_repo_table(self):
        rows = caps.load()
        self.assertEqual(caps.DEFAULT_PATH, CAP_JSON)
        self.assertEqual(len([r for r in rows if r["mode"] in ("legacy-claude", "native-agy")]), len(EXPECTED))
        self.assertTrue(all(r["mode"] in caps.MODES for r in rows))

    def test_capabilities_load_missing_or_extra_keys(self):
        for key in caps.ROW_KEYS:
            row = good_row()
            del row[key]
            self.assertRefused({"schema": 1, "rows": [row]}, has=key)
        self.assertRefused({"schema": 1, "rows": [good_row(extra=1)]}, has="extra")
        self.assertRefused({"schema": 1, "rows": [], "more": 1}, has="more")
        self.assertRefused({"rows": []}, has="schema")
        self.assertRefused({"schema": 2, "rows": []}, has="schema")
        self.assertRefused({"schema": True, "rows": []}, has="schema")
        self.assertRefused({"schema": 1}, has="rows")
        self.assertRefused({"schema": 1, "rows": {}}, has="rows")
        self.assertRefused([], has="file")
        self.assertRefused({"schema": 1, "rows": ["x"]}, has="rows[0]")

    def test_capabilities_load_bad_values(self):
        cases = [
            (good_row(mode="claude"), "mode"), (good_row(provider="gemini"), "provider"),
            (good_row(role="Manager"), "role"), (good_row(value="yes"), "value"),
            (good_row(capability="Bad_Name"), "capability"), (good_row(capability=""), "capability"),
            (good_row(capability="a" * 65), "capability"), (good_row(evidence="/abs/x.md"), "evidence"),
            (good_row(evidence="C:/x.md"), "evidence"), (good_row(evidence="docs/../x.md"), "evidence"),
            (good_row(evidence="docs\\x.md"), "evidence"), (good_row(evidence=""), "evidence"),
            (good_row(checkedAt="2026-13-01"), "checkedAt"), (good_row(checkedAt="2026/12/10"), "checkedAt"),
            (good_row(note=None), "note"), (good_row(note="x" * 1001), "note"), (good_row(mode=None), "mode"),
        ]
        for row, field in cases:
            with self.subTest(field=field, row=row):
                self.assertRefused({"schema": 1, "rows": [row]}, has="rows[0].{}".format(field))

    def test_capabilities_load_duplicate_rows(self):
        self.assertRefused({"schema": 1, "rows": [good_row(), good_row(note="다른 note")]}, has="C-1")

    def test_capabilities_load_unsupported_needs_evidence(self):
        for value in ("supported", "partial", "unsupported"):
            for over in ({"evidence": None, "checkedAt": "2026-12-10"}, {"evidence": "docs/a.md", "checkedAt": None}):
                with self.subTest(value=value, over=over):
                    self.assertRefused({"schema": 1, "rows": [good_row(value=value, note="n", **over)]}, has="C-2")

    def test_capabilities_load_partial_needs_note(self):
        row = good_row(value="partial", evidence="docs/a.md", checkedAt="2026-12-10", note="  ")
        self.assertRefused({"schema": 1, "rows": [row]}, has="C-3")

    def test_capabilities_load_bad_file(self):
        body = json.dumps({"schema": 1, "rows": []}).encode("utf-8")
        self.assertRefused(raw=b"\xef\xbb\xbf" + body, has="BOM")
        self.assertRefused(raw=b"{not json", has="JSON")
        self.assertRefused(raw=b'{"schema": 1, "rows": [], "x": "\xff"}', has="UTF-8")
        missing = self.tmp / "none.json"
        with self.assertRaises(caps.CapabilityError) as cm:
            caps.load(missing)
        self.assertIn(str(missing), str(cm.exception))

    def test_capabilities_load_one_bad_row_rejects_all(self):
        self.assertRefused({"schema": 1, "rows": [good_row(), good_row(capability="b", value="nope")]},
                           has="rows[1]")


class CapabilitiesLookupTest(unittest.TestCase):
    def setUp(self):
        self.rows = [
            good_row(capability="c1", value="unsupported", evidence="docs/a.md", checkedAt="2026-12-10", note="모두"),
            good_row(role="verifier", capability="c1", value="partial", evidence="docs/b.md",
                     checkedAt="2026-12-10", note="verifier만"),
        ]

    def test_capabilities_lookup_missing_is_unverified(self):
        got = caps.lookup(self.rows, "paseo", "codex", "implementer", "c9")
        self.assertEqual(got, {"mode": "paseo", "provider": "codex", "role": "implementer", "capability": "c9",
                               "value": "unverified", "evidence": None, "checkedAt": None, "note": "표에 없음"})
        self.assertFalse(caps.is_supported(self.rows, "paseo", "codex", "implementer", "c9"))

    def test_capabilities_lookup_exact_role_first(self):
        self.assertEqual(caps.lookup(self.rows, "native-agy", "agy", "verifier", "c1")["value"], "partial")
        self.assertEqual(caps.lookup(self.rows, "native-agy", "agy", "implementer", "c1")["value"], "unsupported")
        self.assertEqual(caps.lookup(self.rows, "native-agy", "agy", "*", "c1")["value"], "unsupported")
        got = caps.lookup(self.rows, "native-agy", "agy", "verifier", "c1")
        got["value"] = "supported"
        self.assertEqual(self.rows[1]["value"], "partial")

    def test_capabilities_lookup_unknown_keys(self):
        bad = [("claude", "agy", "*", "c1"), ("native-agy", "gemini", "*", "c1"), ("native-agy", "agy", "boss", "c1"),
               ("native-agy", "agy", "*", "C1"), ("native-agy", "agy", "*", "c_1"), ("native-agy", "agy", "*", "")]
        for args in bad:
            with self.subTest(args=args):
                with self.assertRaises(caps.CapabilityError):
                    caps.lookup(self.rows, *args)
                with self.assertRaises(caps.CapabilityError):
                    caps.is_supported(self.rows, *args)

    def test_capabilities_lookup_supported(self):
        rows = [good_row(capability="c2", value="supported", evidence="docs/a.md", checkedAt="2026-12-10")]
        self.assertTrue(caps.is_supported(rows, "native-agy", "agy", "designer", "c2"))


class CapabilitiesLabelTest(unittest.TestCase):
    def test_capabilities_not_supported_labels(self):
        self.assertEqual(caps.label("supported"), "지원")
        for value in ("unverified", "unsupported", "partial"):
            with self.subTest(value=value):
                rows = [good_row(capability="c3", value=value, evidence="docs/a.md", checkedAt="2026-12-10", note="n")]
                self.assertFalse(caps.is_supported(rows, "native-agy", "agy", "*", "c3"))
                self.assertNotEqual(caps.label(value), "지원")
        self.assertEqual(caps.label("unverified"), "미지원(적용 확인 안 됨)")
        self.assertEqual(caps.label("partial"), "부분 지원")
        self.assertEqual(caps.label("unsupported"), "미지원")
        for bad in ("Supported", "", None, "yes"):
            with self.assertRaises(caps.CapabilityError):
                caps.label(bad)

    def test_capabilities_import_has_no_side_effects(self):
        src = CAP_PY.read_text(encoding="utf-8")
        tail = src.split("class CapabilityError", 1)[0]
        self.assertNotIn("open(", tail)
        self.assertNotIn("read_bytes(", tail)
        self.assertNotIn("def save", src)
        self.assertNotIn("def write", src)


class CapabilitiesRepoTableTest(unittest.TestCase):
    def setUp(self):
        self.rows = caps.load()
        self.by_key = {(r["mode"], r["provider"], r["role"], r["capability"]): r for r in self.rows}

    def test_capabilities_initial_rows(self):
        for key in [("legacy-claude", "claude-code", "*", "per-role-effort"),
                    ("native-agy", "agy", "*", "per-role-effort"), ("native-agy", "agy", "*", "session-effort")]:
            self.assertIn(key, self.by_key)
            value, evidence = EXPECTED[key]
            self.assertEqual(self.by_key[key]["value"], value)
            self.assertEqual(self.by_key[key]["evidence"], evidence)
            self.assertEqual(self.by_key[key]["checkedAt"], "2026-12-11" if evidence == LIVE else "2026-12-10")
        self.assertEqual({(r["mode"], r["provider"], r["role"], r["capability"]) for r in self.rows
                          if r["mode"] == "native-agy" and r["value"] == "supported"}, LIVE_SUPPORTED)
        raw = CAP_JSON.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))

    def test_capabilities_native_agy_rows(self):
        # rows of the modes this table started with; other modes (paseo) are added by their own tracks
        mine = {k for k in self.by_key if k[0] in ("legacy-claude", "native-agy")}
        self.assertEqual(mine, set(EXPECTED))
        native = [r for r in self.rows if r["mode"] == "native-agy"]
        self.assertEqual(len(native), 18)
        for key, (value, evidence) in EXPECTED.items():
            row = self.by_key[key]
            with self.subTest(key=key):
                self.assertEqual(row["value"], value)
                self.assertEqual(row["evidence"], evidence)
                self.assertEqual(row["checkedAt"], ("2026-12-11" if evidence == LIVE else "2026-12-10") if evidence else None)
                self.assertTrue(row["note"].strip())
                if evidence:
                    self.assertTrue((REPO / evidence).is_file(), evidence)
        for row in native:
            self.assertEqual(row["provider"], "agy")
            key = (row["mode"], row["provider"], row["role"], row["capability"])
            if key in LIVE_SUPPORTED:
                self.assertTrue(caps.is_supported(self.rows, "native-agy", "agy", row["role"], row["capability"]))
                continue
            self.assertNotEqual(row["value"], "supported")
            self.assertFalse(caps.is_supported(self.rows, "native-agy", "agy", row["role"], row["capability"]))
            if row["value"] == "unsupported":
                self.assertIsNotNone(row["evidence"])
                self.assertIsNotNone(row["checkedAt"])

    def test_capabilities_repo_table_strict_copy(self):
        # the table on disk is exactly what load returns (no hidden normalisation)
        data = json.loads(CAP_JSON.read_text(encoding="utf-8"))
        self.assertEqual(data["rows"], self.rows)
        self.assertEqual(copy.deepcopy(self.rows), caps.load(CAP_JSON))

    def test_capabilities_matches_model_config(self):
        row = caps.lookup(self.rows, "legacy-claude", "claude-code", "*", "per-role-effort")
        hooks = REPO / "asterbraid" / ".claude" / "hooks"
        tmp = tempfile.mkdtemp(prefix="cap model_config ")
        self.addCleanup(shutil.rmtree, tmp, True)
        code = ("import sys; sys.path.insert(0, sys.argv[1]); sys.dont_write_bytecode = True; "
                "import model_config; print(model_config.CLAUDE_EFFORT_SUPPORT)")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("ASTERBRAID_")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p = subprocess.run([sys.executable, "-c", code, str(hooks)], cwd=tmp, capture_output=True, timeout=60,
                           env=env)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        python_value = p.stdout.decode("utf-8").strip()
        ts = (hooks.parent / "skills" / "asterbraid-dashboard" / "hooks" / "model-policy.ts").read_text(encoding="utf-8")
        m = re.search(r"CLAUDE_EFFORT_SUPPORT\s*:\s*Support\s*=\s*'([a-z]+)'", ts)
        self.assertIsNotNone(m, "model-policy.ts CLAUDE_EFFORT_SUPPORT")
        self.assertEqual(row["value"], python_value)
        self.assertEqual(row["value"], m.group(1))
        self.assertIn(python_value, caps.VALUES)


if __name__ == "__main__":
    unittest.main()
