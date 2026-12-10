"""The default suite never starts a provider or daemon; the plugin is inert in the repository."""

from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import poc
import live

HERE = Path(__file__).resolve().parent


class SpawnGuardTests(unittest.TestCase):
    def test_default_tests_never_spawn_providers(self):
        self.assertIs(subprocess.Popen, poc.GuardedPopen)
        self.assertEqual(poc.SPAWN_VIOLATIONS, [], "an earlier test tried to start a provider")
        for argv in (["paseo", "--version"], [r"C:\x\resources\bin\paseo.cmd", "status"], ["claude.exe"],
                     ["C:/npm/codex.cmd", "--version"], [r"C:\agy\bin\agy.exe"], "codex --version"):
            with self.assertRaises(poc.ProviderSpawnBlocked):
                subprocess.run(argv, capture_output=True)
        self.assertEqual(len(poc.SPAWN_VIOLATIONS), 6)
        poc.SPAWN_VIOLATIONS.clear()
        self.assertFalse(poc.is_blocked_program(["git", "--version"]))
        self.assertFalse(poc.is_blocked_program(["python.exe", "paseo.py"]))

    def test_shell_launchers_are_looked_through(self):
        for argv in (["cmd", "/c", "codex", "--version"], ["cmd.exe", "/c", r"C:\npm\codex.cmd --version"],
                     "cmd /c paseo status", ["powershell", "-Command", "& agy --version"],
                     ["bash", "-lc", "claude -p hi"]):
            self.assertTrue(poc.is_blocked_program(argv), argv)
        self.assertFalse(poc.is_blocked_program(["cmd", "/c", "git", "status"]))
        self.assertFalse(poc.is_blocked_program(["bash", "-lc", "python paseo.py"]))

    def test_live_requires_confirm_flag(self):
        calls = []

        def counting_popen(*a, **k):
            calls.append(a)
            raise AssertionError("no process may start")

        with tempfile.TemporaryDirectory() as tmp, mock.patch("subprocess.Popen", counting_popen), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            rc = live.main(["run", "--group", "common", "--run-dir", tmp])
            self.assertEqual(rc, 2)
            self.assertIn("--confirm-live", out.getvalue())
            rc = live.main(["run", "--group", "perm", "--confirm-live", "--run-dir", tmp])
            self.assertEqual(rc, 2)  # provider group without --provider
            rc = live.main(["run", "--group", "common", "--confirm-live", "--run-dir", str(Path(tmp) / "missing")])
            self.assertEqual(rc, 2)  # no run folder
        self.assertEqual(calls, [])

    def test_live_busy_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            first = live.acquire_lock(base)
            self.assertIsNotNone(first)
            self.assertIsNone(live.acquire_lock(base))
            live.release_lock(first)
            self.assertIsNotNone(live.acquire_lock(base))

    def test_parse_decisions(self):
        self.assertEqual(live.parse_decisions("D-1=A,D-2=A, D-3=B,X=1"), {"D-1": "A", "D-2": "A", "D-3": "B"})
        self.assertEqual(live.parse_decisions(None), {"D-1": None, "D-2": None, "D-3": None})

    def test_parse_blocked_provider_needs_reason_code(self):
        self.assertEqual(live.parse_blocked(["antigravity=PROVIDER_UNAVAILABLE: account disabled"]),
                         {"antigravity": "PROVIDER_UNAVAILABLE: account disabled"})
        with self.assertRaises(SystemExit):
            live.parse_blocked(["antigravity=because"])
        with self.assertRaises(SystemExit):
            live.parse_blocked(["other=TIMEOUT"])

    def test_held_antigravity_gets_no_agy_on_daemon_path(self):
        tools = {"codex": "C:/npm/codex.cmd", "agy": "C:/agy/bin/agy.exe"}
        both = live.daemon_path_dirs({"tools": tools})
        self.assertEqual([Path(p).as_posix() for p in both], ["C:/npm", "C:/agy/bin"])
        held = live.daemon_path_dirs({"tools": tools, "blockedProviders": {"antigravity": "DECISION: hold"}})
        self.assertEqual([Path(p).as_posix() for p in held], ["C:/npm"])

    def test_parse_turn_caps(self):
        self.assertEqual(live.parse_turn_caps(["claude=4", "codex=3"]), {"claude": 4, "codex": 3})
        self.assertEqual(live.parse_turn_caps(None), {})
        for bad in (["claude=x"], ["other=2"], ["claude"]):
            with self.assertRaises(SystemExit):
                live.parse_turn_caps(bad)


class PluginTests(unittest.TestCase):
    def test_plugin_is_inert_in_repo(self):
        manifest = json.loads((HERE / "plugin" / "paseo-plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], "abpoc")
        self.assertEqual(manifest["requirements"]["paseo"], ">=0.20.3")
        rundir = (HERE / "plugin" / "server" / "rundir.ts").read_text(encoding="utf-8")
        self.assertRegex(rundir, r'export const RUN_DIR = "";')
        self.assertRegex(rundir, r'export const RUN_ID = "";')
        src = (HERE / "plugin" / "index.server.ts").read_text(encoding="utf-8")
        guard = src.index("if (!RUN_DIR) return () => {};")
        first_registration = min(m.start() for m in re.finditer(r"server\.addHook\(|setInterval\(", src))
        self.assertLess(guard, first_registration)
        # server-only, no packages: only runtime-provided modules and node: built-ins are imported
        imports = re.findall(r'from "([^"]+)"', src)
        for mod in imports:
            self.assertTrue(mod.startswith("node:") or mod in ("zod", "@getpaseo/plugin/server", "./server/rundir"), mod)
        self.assertFalse((HERE / "plugin" / "package.json").exists())
        self.assertFalse((HERE / "plugin" / "index.client.tsx").exists())


if __name__ == "__main__":
    unittest.main()
