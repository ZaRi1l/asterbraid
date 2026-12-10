"""Secret masking and evidence leak scan (design M0-STRATEGY 7.7)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import evidence
from redact import find_secrets, redact

SHA = "c96e3c5a1b2c3d4e5f60718293a4b5c6d7e8f901"
TOKEN = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJlMTIz"


class RedactTests(unittest.TestCase):
    def test_redact_masks_secrets_keeps_sha(self):
        home = Path("C:/Users/SomeUser")
        text = "\n".join([
            f"key {TOKEN}",
            "Authorization: Bearer abcdef0123456789xyz",
            "API_KEY=supersecretvalue123",
            '{"authToken": "tok-123-secret", "count": 3}',
            "Cookie: session=abc123def",
            "url https://user:hunter2@example.invalid/x?password=pw123",
            f"jwt {JWT}",
            "gh token ghp_" + "a" * 36,
            r"path C:\Users\SomeUser\.paseo\x and C:/Users/SomeUser/y",
            "long " + "Ab1" * 20,
            f"commit {SHA}",
        ])
        out = redact(text, home=home)
        for secret in (TOKEN, "abcdef0123456789xyz", "supersecretvalue123", "tok-123-secret", "session=abc123def",
                       "hunter2", "pw123", JWT, "ghp_" + "a" * 36, "SomeUser", "Ab1" * 20):
            self.assertNotIn(secret, out)
        self.assertIn(SHA, out)
        self.assertIn("%USERPROFILE%", out)
        self.assertIn('"count": 3', out)
        self.assertEqual(find_secrets(out), [])

    def test_model_route_prefix_is_masked(self):
        out = redact("Use prefix (ex: abc/claude-haiku-4-5 or xyz9/claude-haiku-4-5); model codex/rt/claude-haiku-4-5-1; "
                     "keep claude/claude-haiku-4-5 and C:/x/.git/claude-auto/state.json and hooks/claude-verify.py",
                     home="C:/nowhere")
        self.assertNotIn("abc/", out)
        self.assertNotIn("xyz9/", out)
        self.assertNotIn("/rt/", out)
        self.assertIn("codex/[route]/claude-haiku-4-5-1", out)
        self.assertIn("claude/claude-haiku-4-5", out)
        self.assertIn(".git/claude-auto/state.json", out)
        self.assertIn("hooks/claude-verify.py", out)

    def test_readable_paths_are_kept_but_slashed_base64_is_masked(self):
        paths = ["docs/asterbraid/design/2026-12-10-1213-M0-STRATEGY.md",
                 "D:/personal/asterbraid/.claude/worktrees/agent-ae55a9d93ed826bfb/x"]
        for p in paths:
            self.assertEqual(redact(f"see {p}", home="C:/nowhere"), f"see {p}")
        b64 = "Qm9vT3/Zx8kLpW2a/Rt5UvYq9eHj+Mn4Bc7DfGh1JkLo=="
        self.assertNotIn(b64, redact(f"blob {b64}", home="C:/nowhere"))

    def test_home_path_masked_at_any_json_escape_depth(self):
        import json
        home = r"C:\Users\SomeUser"
        p = home + r"\AppData\Local\x.log"
        once = json.dumps(p)
        twice = json.dumps(once)
        thrice = json.dumps(json.dumps({"projectsDirectory": twice}))
        text = "\n".join([p, once, twice, thrice, "c:/users/someuser/y", "C:\\\\\\\\Users\\\\\\\\SomeUser\\\\\\\\z",
                          "D:/Users/SomeUser/w"])
        out = redact(text, home=home)
        self.assertNotIn("SomeUser", out)
        self.assertNotIn("someuser", out.lower())
        self.assertEqual(find_secrets(out), [])
        # any user profile folder is masked, also one that only shares a prefix with home
        self.assertNotIn("Another", redact(r"C:\Users\Another\x", home=home))
        self.assertNotIn("SomeUserX", redact(r"C:\Users\SomeUserX\x", home=home))

    def test_run_dir_masked_at_any_escape_depth(self):
        import json
        run = r"C:\Temp\abpoc-12345678"
        out = redact(json.dumps(json.dumps(run + r"\wt\impl-1")), home="C:/nowhere", run_dir=run)
        self.assertNotIn("abpoc-12345678", out)
        self.assertIn("<run>", out)

    def test_windows_sid_is_masked_and_detected(self):
        sid = "S-1-5-21-1234567890-2345678901-3456789012-1001"
        line = f"sh.exe: couldn't create signal pipe, Win32 error 5 ({sid})"
        out = redact(line, home="C:/nowhere")
        self.assertNotIn("1234567890", out)
        self.assertEqual(find_secrets(out), [])
        self.assertTrue(find_secrets(line))

    def test_find_secrets_flags_user_profile_paths(self):
        self.assertTrue(find_secrets(r'"cwd": "C:\\\\Users\\\\Someone\\\\x"'))
        self.assertTrue(find_secrets("C:/Users/Someone/x"))
        self.assertEqual(find_secrets("%USERPROFILE%\\x"), [])

    def test_run_dir_becomes_placeholder(self):
        out = redact(r"cwd C:\Temp\abpoc-12345678\wt\impl-1", home="C:/nowhere", run_dir=r"C:\Temp\abpoc-12345678")
        self.assertEqual(out, r"cwd <run>\wt\impl-1")

    def test_find_secrets_reports_without_echoing(self):
        hits = find_secrets(f"token={TOKEN}")
        self.assertTrue(hits)
        self.assertFalse(any(TOKEN in h for h in hits))
        self.assertTrue(find_secrets("uses MyCustomRoute provider", forbidden=["mycustomroute"]))
        self.assertEqual(find_secrets("API Error: pipeline", forbidden=["pi"]), [])  # whole words only


class EvidenceScanTests(unittest.TestCase):
    def test_evidence_scan_rejects_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            leak = folder / "planted.log"
            leak.write_text(f"Authorization: Bearer {TOKEN}\n", encoding="utf-8")
            w = evidence.EvidenceWriter(folder)
            with self.assertRaises(evidence.EvidenceError):
                w.write_text("clean.md", "nothing secret here")
            self.assertFalse(leak.exists())
            self.assertTrue((folder / "clean.md").exists())
            # written content is redacted before the scan, so a secret given to the writer is masked
            w.write_text("masked.log", f"api_key={TOKEN}")
            self.assertNotIn(TOKEN, (folder / "masked.log").read_text(encoding="utf-8"))

    def test_evidence_scan_rejects_forbidden_provider_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = evidence.EvidenceWriter(Path(tmp), forbidden=["customproviderx"])
            with self.assertRaises(evidence.EvidenceError):
                w.write_text("p.log", "provider customproviderx available")
            self.assertFalse((Path(tmp) / "p.log").exists())

    def test_excerpt_is_capped(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = evidence.EvidenceWriter(Path(tmp))
            p = w.write_excerpt("e.log", "\n".join(f"line {i}" for i in range(500)))
            self.assertLessEqual(len(p.read_text(encoding="utf-8").splitlines()), evidence.MAX_EXCERPT_LINES + 1)


if __name__ == "__main__":
    unittest.main()
