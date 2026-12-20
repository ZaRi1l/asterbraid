"""Tests for next-gen runtime guards (H-1, H-2, H-3), optional config profile,
English handoff headers, and cross-edition installer guards."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = ROOT / "asterbraid"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from integrations.runtime import env_clean, exec_guard, git_exclude  # noqa: E402
from integrations.config import profile  # noqa: E402


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(cmd, cwd, check=True):
    return subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=check,
    )


def init_git_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    run(["git", "init", "-b", "main"], path)
    run(["git", "config", "user.email", "test@example.com"], path)
    run(["git", "config", "user.name", "Test"], path)
    (path / "README.md").write_text("hello\n", encoding="utf-8")
    run(["git", "add", "README.md"], path)
    run(["git", "commit", "-m", "init"], path)


class TestRuntimeExecGuard(unittest.TestCase):
    def test_win_extended_prefix_blocked_inside_repo(self):
        """H-3: \\\\?\\ prefixed binary inside repo root must be refused."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            fake = root / "agy.exe"
            fake.write_bytes(b"")
            prefixed = "\\\\?\\" + str(fake.resolve())
            with self.assertRaises(exec_guard.ExecGuardError):
                exec_guard.check_binary_location(prefixed, root, label="agy")

            agy_sess = load_module("agy_sess_test", ROOT / "integrations" / "agy" / "session.py")
            with self.assertRaises(agy_sess.Refused):
                agy_sess.check_agy_location(prefixed, root)

            paseo_mod = load_module("ab_paseo_test", ROOT / "integrations" / "paseo" / "ab_paseo.py")
            with self.assertRaises(paseo_mod.Refused):
                paseo_mod.check_paseo_location(prefixed, root)

    def test_cmd_shim_rejects_metachars_on_windows(self):
        """H-1: .cmd/.bat shims reject %VAR% and shell metacharacters on Windows."""
        agy_sess = load_module("agy_sess_cmd_test", ROOT / "integrations" / "agy" / "session.py")
        if os.name == "nt":
            with self.assertRaises(exec_guard.ExecGuardError):
                exec_guard.check_cmd_args("C:\\tools\\agy.cmd", ["--conversation", "%USERNAME%"])
            with self.assertRaises(agy_sess.Refused):
                agy_sess.check_cmd_args("C:\\tools\\agy.cmd", ["--conversation", "id&calc"])
            # Safe arguments pass
            exec_guard.check_cmd_args("C:\\tools\\agy.cmd", ["--agent", "manager", "--effort", "high"])
            agy_sess.check_cmd_args("C:\\tools\\agy.cmd", ["--agent", "manager", "--effort", "high"])
        else:
            # Non-Windows is a no-op for .cmd checks
            exec_guard.check_cmd_args("/usr/bin/agy.cmd", ["%USERNAME%"])

    def test_env_clean_strips_dangerous_vars_and_redacts(self):
        env = {
            "PATH": "/usr/bin",
            "ASTERBRAID_MANAGER_TOKEN": "secret-token-123456",
            "PYTHONPATH": "/tmp/evil",
            "GIT_EXEC_PATH": "/tmp/evil-git",
            "GIT_EDITOR": "evil-editor",
            "SAFE_VAR": "ok",
        }
        cleaned = env_clean.clean_child_env(env)
        self.assertIn("PATH", cleaned)
        self.assertIn("SAFE_VAR", cleaned)
        for key in ("ASTERBRAID_MANAGER_TOKEN", "PYTHONPATH", "GIT_EXEC_PATH", "GIT_EDITOR"):
            self.assertNotIn(key, cleaned)
        masked = env_clean.redact_text("Bearer abcdefgh12345678 sk-1234567890abcdef1234")
        self.assertNotIn("abcdefgh12345678", masked)
        self.assertNotIn("sk-1234567890abcdef1234", masked)

    def test_git_exclude_roundtrip(self):
        begin, end = "# begin", "# end"
        block = b"# begin\n/.agents/\n# end\n"
        out = git_exclude.with_block(b"*.log\n", begin, end, block)
        self.assertEqual(out, b"*.log\n# begin\n/.agents/\n# end\n")
        self.assertEqual(git_exclude.without_block(out, begin, end), b"*.log\n")


class TestConfigProfile(unittest.TestCase):
    def test_missing_config_returns_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = profile.load_profile(Path(tmp))
            self.assertEqual(cfg["schema_version"], 1)
            self.assertEqual(cfg["default_provider"], "agy")

    def test_valid_and_invalid_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ".asterbraid" / "config.json"
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps({
                "schema_version": 1,
                "language": "en",
                "default_provider": "agy",
                "providers": {"agy": {"default_effort": "high", "roles": {"verifier": {"effort": "xhigh"}}}},
            }), encoding="utf-8")
            cfg = profile.load_profile(Path(tmp))
            self.assertEqual(cfg["providers"]["agy"]["roles"]["verifier"]["effort"], "xhigh")

            p.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
            with self.assertRaises(profile.ConfigError):
                profile.load_profile(Path(tmp))


class TestEnglishEditionAndHandoff(unittest.TestCase):
    def test_english_handoff_headers_accepted(self):
        rules = load_module("sched_rules_en_test", PRODUCT / ".claude" / "hooks" / "sched_rules.py")
        en_note = (
            "## Key Decisions\n- Use native-agy\n\n"
            "## Progress\n- Phase 0 done\n\n"
            "## Next Steps\n- Run E2E\n\n"
            "## Blockers\n- None\n"
        ).encode("utf-8")
        rules.handoff_check(en_note)

    def test_cross_edition_install_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            init_git_repo(repo)
            # Simulate a pre-existing Korean edition installation
            (repo / ".claude").mkdir()
            (repo / ".claude" / "asterbraid.md").write_text("# AsterBraid 하네스 규칙\n", encoding="utf-8")
            res = run([sys.executable, str(PRODUCT / "asterbraid.py"), "install", str(repo), "--yes"], PRODUCT, check=False)
            self.assertEqual(res.returncode, 2)
            self.assertIn("Prompt edition mismatch", res.stderr)


if __name__ == "__main__":
    unittest.main()
