"""Acceptance tests TC-1..TC-5 for tests/paseo_typecheck.py (M2-DESIGN section 13 and 16).

Nothing here installs packages or runs the real tsc: the tool folder lives under a temporary base folder
injected through the private `_base` keyword, and a fake tsc (a node script) stands in for TypeScript.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import paseo_typecheck as gate  # noqa: E402

REPO = HERE.parent
LOCK_A = json.dumps({
    "name": "x", "lockfileVersion": 3, "requires": True,
    "packages": {"": {"devDependencies": {"typescript": "5.9.3"}},
                 "node_modules/typescript": {"version": "5.9.3"}},
}, indent=2) + "\n"

FAKE_TSC = """\
const fs = require("fs");
const args = process.argv.slice(2);
const config = args[args.indexOf("-p") + 1];
fs.writeFileSync(process.env.FAKE_TSC_LOG, JSON.stringify({ args, exists: fs.existsSync(config),
  config: JSON.parse(fs.readFileSync(config, "utf8")) }));
process.exit(Number(process.env.FAKE_TSC_EXIT));
"""


def lock_b(*names: str) -> str:
    packages = {"": {"devDependencies": {"typescript": "5.9.3"}}, "node_modules/typescript": {"version": "5.9.3"}}
    for name in names:
        packages[f"node_modules/{name}"] = {"version": "1.0.0"}
    return json.dumps({"name": "x", "lockfileVersion": 3, "packages": packages}, indent=2) + "\n"


class GateTestCase(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix="paseo-tc-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.base = tmp / "known"
        self.root = tmp / "checkout"
        self.cfg_dir = self.root / "tests" / "paseo-typecheck"
        self.cfg_dir.mkdir(parents=True)
        (self.cfg_dir / "package.json").write_text('{"devDependencies": {"typescript": "5.9.3"}}\n', encoding="utf-8")
        (self.cfg_dir / "package-lock.json").write_bytes(LOCK_A.encode("utf-8"))
        (self.cfg_dir / "tsconfig.json").write_text(
            json.dumps({"compilerOptions": {"strict": True},
                        "include": ["../../integrations/paseo/**/*.ts", "./ambient.d.ts"]}), encoding="utf-8")
        self.tmp = tmp

    def run_main(self, argv, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = gate.main(argv, _base=kw.get("_base", self.base))
        return code, buf.getvalue()

    def install_fake_tsc(self) -> Path:
        tsc = gate.tools_dir(self.root, self.base) / "node_modules" / "typescript" / "bin" / "tsc"
        tsc.parent.mkdir(parents=True)
        tsc.write_text(FAKE_TSC, encoding="utf-8")
        return tsc


class TypecheckGateTests(GateTestCase):
    def test_tc1_missing_tool_folder_is_blocked_not_pass(self):
        self.assertFalse(self.base.exists())
        code, out = self.run_main(["check", "--root", str(self.root)])
        self.assertEqual(code, 2, out)
        last = out.strip().splitlines()[-1]
        self.assertEqual(last, "TYPECHECK BLOCKED (도구 미설치: tests/paseo_typecheck.py install)")
        self.assertNotIn("PASS", out)

    def test_tc1_tool_folder_without_tsc_is_blocked(self):
        gate.tools_dir(self.root, self.base).mkdir(parents=True)
        code, out = self.run_main(["check", "--root", str(self.root)])
        self.assertEqual(code, 2, out)
        self.assertIn("TYPECHECK BLOCKED", out)
        self.assertNotIn("PASS", out)

    def test_tc2_fake_tsc_pass_and_fail_and_temp_config_removed(self):
        self.assertTrue(shutil.which("node"), "node is required for the paseo TS suites")
        self.install_fake_tsc()
        log = self.tmp / "tsc-log.json"
        for exit_code, want_code, want_line in ((0, 0, "TYPECHECK PASS"), (1, 1, "TYPECHECK FAIL (tsc exit 1)")):
            with self.subTest(tsc_exit=exit_code):
                os.environ["FAKE_TSC_LOG"], os.environ["FAKE_TSC_EXIT"] = str(log), str(exit_code)
                try:
                    code, out = self.run_main(["check", "--root", str(self.root)])
                finally:
                    del os.environ["FAKE_TSC_LOG"], os.environ["FAKE_TSC_EXIT"]
                self.assertEqual(code, want_code, out)
                self.assertEqual(out.strip().splitlines()[-1], want_line)
                seen = json.loads(log.read_text(encoding="utf-8"))
                config = Path(seen["args"][seen["args"].index("-p") + 1])
                self.assertTrue(seen["exists"])
                self.assertFalse(config.exists(), "temporary tsconfig left behind")
                self.assertFalse(config.parent.exists(), "temporary folder left behind")
                self.assertTrue(gate._inside(config, Path(tempfile.gettempdir()).resolve()))
                self.assertEqual(Path(seen["config"]["extends"]), (self.cfg_dir / "tsconfig.json").resolve())
                self.assertEqual(seen["config"]["compilerOptions"], {"typeRoots": [], "types": []})
                self.assertEqual([Path(p) for p in seen["config"]["include"]],
                                 [(self.root / "integrations" / "paseo" / "**" / "*.ts").resolve(),
                                  (self.cfg_dir / "ambient.d.ts").resolve()])

    def test_tc3_tool_folder_name_is_lock_sha8(self):
        lock = self.cfg_dir / "package-lock.json"
        want = hashlib.sha256(lock.read_bytes()).hexdigest()[:8]
        first = gate.tools_dir(self.root, self.base)
        self.assertEqual(first, self.base / "AsterBraid" / "devtools" / f"paseo-typecheck-{want}")
        lock.write_bytes(LOCK_A.replace("5.9.3", "5.9.2").encode("utf-8"))
        second = gate.tools_dir(self.root, self.base)
        self.assertNotEqual(first, second)
        # An install for the old lock is not used for the new one.
        tsc = first / "node_modules" / "typescript" / "bin" / "tsc"
        tsc.parent.mkdir(parents=True)
        tsc.write_text(FAKE_TSC, encoding="utf-8")
        code, out = self.run_main(["check", "--root", str(self.root)])
        self.assertEqual(code, 2, out)
        self.assertIn("TYPECHECK BLOCKED", out)

    def test_tc3_crlf_checkout_maps_to_the_same_folder(self):
        lock = self.cfg_dir / "package-lock.json"
        lf = gate.tools_dir(self.root, self.base)
        lock.write_bytes(LOCK_A.replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(gate.tools_dir(self.root, self.base), lf)

    def test_tc3_repository_lock_folder_name(self):
        lock = REPO / "tests" / "paseo-typecheck" / "package-lock.json"
        sha8 = hashlib.sha256(lock.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:8]
        self.assertEqual(gate.tools_dir(REPO, self.base).name, f"paseo-typecheck-{sha8}")

    def test_tc4_tool_folder_ignores_environment_variables(self):
        probe = ("import sys; sys.path.insert(0, sys.argv[1]); import paseo_typecheck as g; "
                 "print(g.devtools_root())")
        fake = self.tmp / "fake-home"
        fake.mkdir()
        env = {**os.environ, "LOCALAPPDATA": str(fake), "HOME": str(fake), "USERPROFILE": str(fake),
               "APPDATA": str(fake), "XDG_STATE_HOME": str(fake), "XDG_DATA_HOME": str(fake)}
        outs = []
        for e in (dict(os.environ), env):
            proc = subprocess.run([sys.executable, "-B", "-c", probe, str(HERE)], env=e, capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            outs.append(proc.stdout.strip())
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(Path(outs[0]), gate.devtools_root())
        self.assertFalse(gate._inside(Path(outs[1]), fake.resolve()))
        self.assertTrue(Path(outs[0]).is_absolute())
        self.assertEqual(Path(outs[0]).parts[-2:], ("AsterBraid", "devtools") if sys.platform == "win32"
                         else ("asterbraid", "devtools"))

    @unittest.skipUnless(sys.platform == "win32", "FOLDERID_LocalAppData is a Windows known folder")
    def test_tc4_windows_base_is_the_known_folder_local_app_data(self):
        # Unchanged environment: the token/registry result equals SHGetKnownFolderPath(FOLDERID_LocalAppData).
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        u = uuid.UUID("{F1B32785-6FBA-4FCF-9D55-7B8E7F157091}")
        guid = GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8).from_buffer_copy(u.bytes[8:]))
        fn = ctypes.windll.shell32.SHGetKnownFolderPath
        fn.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
        fn.restype = ctypes.c_long
        out = ctypes.c_wchar_p()
        hr = fn(ctypes.byref(guid), 0, None, ctypes.byref(out))
        try:
            self.assertEqual(hr, 0)
            known = out.value
        finally:
            ctypes.windll.ole32.CoTaskMemFree(out)
        self.assertEqual(os.path.normcase(str(gate._local_app_data())), os.path.normcase(known))

    def test_tc4_tool_folder_inside_a_checkout_is_blocked(self):
        code, out = self.run_main(["check", "--root", str(self.root)], _base=self.root / "inner")
        self.assertEqual(code, 2, out)
        self.assertIn("TYPECHECK BLOCKED", out)
        self.assertIn("inside a repository checkout", out)


class PathBTests(GateTestCase):
    def test_tc5_repository_lock_needs_approval_for_path_b(self):
        cfg = REPO / "tests" / "paseo-typecheck"
        lock_text = (cfg / "package-lock.json").read_text(encoding="utf-8")
        readme = cfg / "README"
        violation = gate.path_b_violation(lock_text, readme.read_text(encoding="utf-8") if readme.is_file() else None)
        self.assertIsNone(violation, violation)
        if not gate.path_b_packages(lock_text):  # path A: typescript only, ambient.d.ts declares the rest
            self.assertTrue((cfg / "ambient.d.ts").is_file())
            data = json.loads(lock_text)
            self.assertEqual(sorted(k for k in data["packages"] if k), ["node_modules/typescript"])
            self.assertEqual(data["packages"][""]["devDependencies"], {"typescript": "5.9.3"})

    def test_tc5_path_b_packages_without_approval_fail(self):
        for names in (("@types/node",), ("@getpaseo/plugin",), ("zod",), ("@types/node", "@getpaseo/plugin", "zod")):
            with self.subTest(names=names):
                text = lock_b(*names)
                self.assertEqual(gate.path_b_packages(text), sorted(names))
                self.assertIsNotNone(gate.path_b_violation(text, None))
                self.assertIsNotNone(gate.path_b_violation(text, "path A only\n"))
                self.assertIsNotNone(gate.path_b_violation(text, "path-B-approval: maybe later\n"))
                self.assertIsNone(gate.path_b_violation(text, "notes\npath-B-approval: D-41\n"))
                self.assertIsNone(gate.path_b_violation(
                    text, "path-B-approval: docs/asterbraid/requirements/2026-12-11-0900-Q2.md\n"))
        self.assertEqual(gate.path_b_packages(LOCK_A), [])
        self.assertIsNone(gate.path_b_violation(LOCK_A, None))
        nested = json.dumps({"packages": {"": {}, "node_modules/a/node_modules/zod": {}}})
        self.assertEqual(gate.path_b_packages(nested), ["zod"])
        self.assertEqual(gate.path_b_packages(json.dumps({"dependencies": {"zod": {}}})), ["zod"])
        self.assertEqual(gate.path_b_packages("{not json"), sorted(gate.PATH_B_PACKAGES))

    def test_tc5_check_and_install_refuse_path_b_without_approval(self):
        (self.cfg_dir / "package-lock.json").write_bytes(lock_b("zod").encode("utf-8"))
        code, out = self.run_main(["check", "--root", str(self.root)])
        self.assertEqual(code, 1, out)
        self.assertTrue(out.strip().splitlines()[-1].startswith("TYPECHECK FAIL (경로 B"), out)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = gate.install(self.root, _base=self.base)
        self.assertEqual(code, 1, buf.getvalue())
        self.assertIn("install refused", buf.getvalue())
        self.assertFalse(self.base.exists(), "nothing may be copied or installed")

    def test_path_b_temp_config_points_at_the_tool_folder(self):
        tools = gate.tools_dir(self.root, self.base)
        config = gate.temp_tsconfig(self.root, tools, path_b=True)
        modules = (tools / "node_modules").as_posix()
        self.assertEqual(config["compilerOptions"]["typeRoots"], [f"{modules}/@types"])
        self.assertEqual(config["compilerOptions"]["paths"], {"*": [f"{modules}/*"]})


class RepositoryConfigTests(unittest.TestCase):
    def test_tsconfig_matches_the_design(self):
        cfg = json.loads((REPO / "tests" / "paseo-typecheck" / "tsconfig.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["compilerOptions"], {
            "strict": True, "noEmit": True, "allowImportingTsExtensions": True, "module": "nodenext",
            "moduleResolution": "nodenext", "target": "es2023", "verbatimModuleSyntax": True})
        self.assertEqual(cfg["include"], ["../../integrations/paseo/**/*.ts", "./ambient.d.ts"])

    def test_gate_is_not_reachable_from_the_command_line_with_another_base(self):
        # The base folder can only be injected in-process (tests); argparse knows no such option.
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                gate.main(["check", "--base", "x"])


if __name__ == "__main__":
    unittest.main()
