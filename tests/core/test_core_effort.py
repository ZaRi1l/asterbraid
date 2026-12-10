"""M1-EFFORT: 역할별 effort(model_config.py effort-* 명령, 설치기 보존, Mod 상수 대조).

계약: docs/asterbraid/design/2026-12-10-1633-M1-EFFORT-DESIGN.md §4.1~§4.4.1, 인수 테스트 §9.
제품 model_config·설치기는 저장소 밖 임시 폴더의 독립 Git 저장소에서만 실행한다(이 저장소의 .git/claude-auto를 건드리지 않는다).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# <root>/tests/core/ in the repository, <mirror>/tests/ inside tests/legacy_mirror.py --set core:
# the nearest ancestor that holds the product template.
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "asterbraid" / ".claude" / "hooks").is_dir())
TEMPLATE = ROOT / "asterbraid"
HOOKS = TEMPLATE / ".claude" / "hooks"
POLICY_TS = TEMPLATE / ".claude/skills/asterbraid-dashboard/hooks/model-policy.ts"
sys.dont_write_bytecode = True
if str(HOOKS) not in sys.path:
    sys.path.insert(0, str(HOOKS))
import model_config as mc  # noqa: E402


def load_installer():
    spec = importlib.util.spec_from_file_location("asterbraid_installer_under_test", str(TEMPLATE / "asterbraid.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8", check=True).stdout


def rmtree(path):
    def onerror(func, p, _):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(str(path), onerror=onerror)


def copy_template(dst):
    shutil.copytree(str(TEMPLATE), str(dst), ignore=shutil.ignore_patterns("node_modules", "__pycache__"))
    return dst


def tool(*args, template=TEMPLATE):
    return subprocess.run([sys.executable, str(template / "asterbraid.py"), *args], capture_output=True, text=True,
                          encoding="utf-8", stdin=subprocess.DEVNULL)


FRONT = b"---\nname: x\nmodel: opus\n"
PARSE_CASES = [  # 설계 §9 P1~P9 (effort.test.tsx와 같은 기대값)
    ("P1", FRONT + b"---\n", None),
    ("P2", FRONT + b"effort: high\n---\n", "high"),
    ("P3", FRONT + b"effort:high  \n---\n", "high"),
    ("P4", b"---\r\nname: x\r\nmodel: opus\r\neffort: low\r\n---\r\n", "low"),
    ("P5", FRONT + b"effort: 7\n---\n", "error"),
    ("P6", FRONT + b"effort: HIGH\n---\n", "error"),
    ("P7", FRONT + b"effort: high\neffort: low\n---\n", "error"),
    ("P8", FRONT + b"effort : high\n---\n", "error"),
    ("P9", FRONT + b"---\neffort: max\n", None),
]
NONE = {r: None for r in mc.ROLES}


class EffortCase(unittest.TestCase):
    """설치기로 템플릿을 깐 임시 Git 저장소(메인 체크아웃)를 테스트마다 복사해 쓴다."""

    @classmethod
    def setUpClass(cls):
        cls.tmp_root = Path(tempfile.mkdtemp(prefix="ab-effort-"))
        # 템플릿을 저장소 밖으로 복사해서 깐다(설치기는 경로에 worktrees가 든 파일을 건너뛴다)
        tpl = copy_template(cls.tmp_root / "tpl")
        cls.base = cls.tmp_root / "base"
        cls.base.mkdir()
        r = tool("install", str(cls.base), "--yes", template=tpl)
        assert r.returncode == 0, r.stdout + r.stderr
        git(cls.base, "init", "-q")
        git(cls.base, "config", "user.name", "Test")
        git(cls.base, "config", "user.email", "test@example.invalid")
        git(cls.base, "config", "core.autocrlf", "false")
        git(cls.base, "add", ".")
        git(cls.base, "commit", "-qm", "baseline")

    @classmethod
    def tearDownClass(cls):
        rmtree(cls.tmp_root)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ab-effort-case-"))
        self.addCleanup(rmtree, self.tmp)

    def project(self, name="proj"):
        target = self.tmp / name
        shutil.copytree(str(self.base), str(target))
        return target

    def cli(self, root, *args):
        return subprocess.run([sys.executable, str(root / ".claude/hooks/model_config.py"), *args], cwd=str(root),
                              capture_output=True, text=True, encoding="utf-8")

    def files(self, root):
        return {r: (root / rel).read_bytes() for r, rel in mc.FILES.items()}

    def set_line(self, root, role, value):
        p = root / mc.FILES[role]
        p.write_bytes(mc.with_effort(p.read_bytes(), value, mc.FILES[role]))

    def supported(self):
        return mock.patch.object(mc, "CLAUDE_EFFORT_SUPPORT", "supported")


class TestEffortFormat(unittest.TestCase):
    def test_core_effort_parse_cases(self):
        for name, data, want in PARSE_CASES:
            with self.subTest(name):
                if want == "error":
                    with self.assertRaises(mc.Refused) as ctx:
                        mc.get_effort(data, ".claude/agents/verifier.md")
                    self.assertIn(".claude/agents/verifier.md: effort 항목 오류", str(ctx.exception))
                else:
                    self.assertEqual(mc.get_effort(data, "x.md"), want)
        with self.assertRaises(mc.Refused) as ctx:
            mc.get_effort(b"no front\n", "x.md")
        self.assertIn("YAML frontmatter가 없다", str(ctx.exception))

    def test_core_effort_roundtrip_bytes(self):
        for eol in (b"\n", b"\r\n"):
            with self.subTest(eol=eol):
                original = eol.join([b"---", b"name: implementer", b"model: opus", b"tools: Read", b"---", b"Body", b""])
                written = mc.with_effort(original, "xhigh", "a.md")
                self.assertEqual(written, original.replace(b"model: opus" + eol, b"model: opus" + eol + b"effort: xhigh" + eol))
                self.assertEqual(mc.get_effort(written, "a.md"), "xhigh")
                self.assertEqual(mc.with_effort(written, None, "a.md"), original)  # I-1
                self.assertEqual(mc.with_effort(original, None, "a.md"), original)
                changed = mc.with_effort(written, "low", "a.md")
                self.assertEqual(changed, written.replace(b"effort: xhigh", b"effort: low"))
        with self.assertRaises(mc.Refused):
            mc.with_effort(original, "HIGH", "a.md")
        with self.assertRaises(mc.Refused):
            mc.with_effort(original, "7", "a.md")

    def test_core_effort_preserves_model(self):
        original = b"---\nname: v\ndescription: d\nmodel: sonnet\ncolor: red\n---\nmodel: haiku in body\n"
        written = mc.with_effort(original, "max", "v.md")
        self.assertEqual(mc.get_model(written), "sonnet")  # I-2
        self.assertEqual(written.replace(b"effort: max\n", b"", 1), original)
        # I-3: model 쓰기는 effort 줄을 바꾸지 않는다
        moved = mc.with_model(written, "opus")
        self.assertEqual(mc.get_effort(moved, "v.md"), "max")
        self.assertEqual(moved, written.replace(b"model: sonnet", b"model: opus", 1))

    def test_core_effort_constants_match(self):
        ts = POLICY_TS.read_text(encoding="utf-8")
        support = re.search(r"CLAUDE_EFFORT_SUPPORT: Support = '(\w+)'", ts)
        levels = re.search(r"export const EFFORTS = \[([^\]]*)\] as const", ts)
        self.assertIsNotNone(support)
        self.assertIsNotNone(levels)
        self.assertEqual(support.group(1), mc.CLAUDE_EFFORT_SUPPORT)
        self.assertEqual(tuple(re.findall(r"'(\w+)'", levels.group(1))), mc.EFFORTS)
        self.assertEqual(mc.EFFORTS, ("low", "medium", "high", "xhigh", "max"))
        self.assertEqual(mc.CLAUDE_EFFORT_SUPPORT, "unverified")
        # TS 파서의 정규식도 같은 규칙(키 줄·유효 줄)
        self.assertIn("/^effort[ \\t]*:/gm", ts)
        self.assertIn("/^effort:[ \\t]*(low|medium|high|xhigh|max)[ \\t]*\\r?$/gm", ts)
        inst = load_installer()
        self.assertEqual(inst.EFFORT_RE, mc.EFFORT.pattern)
        self.assertEqual(inst.EFFORT_KEY_RE, mc.EFFORT_KEY.pattern)
        self.assertEqual(inst.FRONT_RE, mc.FRONT.pattern)


class TestEffortCli(EffortCase):
    def test_core_effort_status_report(self):
        root = self.project()
        r = self.cli(root, "effort-status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), json.dumps({
            "provider": "claude-code", "support": "unverified", "editable": False,
            "levels": ["low", "medium", "high", "xhigh", "max"], "effort": NONE}, ensure_ascii=True))
        self.set_line(root, "verifier", "high")
        self.set_line(root, "Explore", "low")
        obj = json.loads(self.cli(root, "effort-status").stdout)
        self.assertEqual(list(obj), ["provider", "support", "editable", "levels", "effort"])
        self.assertEqual(list(obj["effort"]), list(mc.ROLES))
        self.assertEqual(obj["effort"], dict(NONE, verifier="high", Explore="low"))

    def test_core_effort_status_bytes_unchanged(self):
        root = self.project()
        before = self.cli(root, "status")
        self.assertEqual(before.returncode, 0, before.stderr)
        for i, role in enumerate(mc.ROLES):
            self.set_line(root, role, mc.EFFORTS[i % len(mc.EFFORTS)])
        after = self.cli(root, "status")
        self.assertEqual((after.returncode, after.stdout, after.stderr), (before.returncode, before.stdout, before.stderr))

    def test_core_effort_model_commands_keep_effort(self):
        plain, marked = self.project("plain"), self.project("marked")
        values = {r: mc.EFFORTS[i % len(mc.EFFORTS)] for i, r in enumerate(mc.ROLES)}
        for role, value in values.items():
            self.set_line(marked, role, value)
        current = json.loads(self.cli(plain, "status").stdout)
        desired = dict(current, implementer="sonnet", verifier="opus", researcher="haiku")
        steps = [("preset", "economy"), ("set", "architect", "opus"), ("set", "verifier", "haiku"),
                 ("apply", json.dumps(desired), "--expected", json.dumps(dict(current, architect="opus"))),
                 ("apply", json.dumps(desired), "--expected", json.dumps(current))]
        for step in steps:
            with self.subTest(step=step[0]):
                a, b = self.cli(plain, *step), self.cli(marked, *step)
                self.assertEqual((a.returncode, a.stdout, a.stderr), (b.returncode, b.stdout, b.stderr))
                plain_files, marked_files = self.files(plain), self.files(marked)
                for role in mc.ROLES:  # effort 줄 말고는 같은 바이트, effort 줄은 그대로(I-3)
                    self.assertEqual(marked_files[role], mc.with_effort(plain_files[role], values[role], mc.FILES[role]))

    def test_core_effort_write_refused_when_unverified(self):
        root = self.project()
        lock = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()) / "claude-auto" / "models.lock"
        self.assertFalse(lock.exists())
        stamps = {r: ((root / rel).read_bytes(), (root / rel).stat().st_mtime_ns) for r, rel in mc.FILES.items()}
        for args in (("effort-set", "implementer", "high"), ("effort-set", "verifier", "none"),
                     ("effort-apply", json.dumps(dict(NONE, implementer="high")), "--expected", json.dumps(NONE))):
            with self.subTest(args=args[0]):
                r = self.cli(root, *args)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(r.stdout, "")
                self.assertIn("capability: unverified", r.stderr)
        self.assertEqual({r: ((root / rel).read_bytes(), (root / rel).stat().st_mtime_ns) for r, rel in mc.FILES.items()}, stamps)
        self.assertFalse(lock.exists())
        with self.assertRaises(mc.Refused):
            mc.configure_effort(root, "effort-set", ("implementer", "high"))

    def test_core_effort_write_when_supported(self):
        root = self.project()
        with self.supported():
            out = mc.configure_effort(root, "effort-set", ("implementer", "high"))
            self.assertTrue(out["editable"])
            self.assertEqual(out["support"], "supported")
            self.assertEqual(out["effort"], dict(NONE, implementer="high"))
            self.assertEqual(mc.configure_effort(root, "effort-status")["effort"], out["effort"])
            same = self.files(root)
            self.assertEqual(mc.configure_effort(root, "effort-set", ("implementer", "high"))["effort"], out["effort"])
            self.assertEqual(self.files(root), same)  # 같은 값 다시 쓰기는 파일 불변
            draft = dict(NONE, verifier="max", Explore="low")
            applied = mc.configure_effort(root, "effort-apply", draft, out["effort"])
            self.assertEqual(applied["effort"], draft)
            self.assertEqual(mc.configure_effort(root, "effort-status")["effort"], draft)
            self.assertEqual(mc.get_effort((root / mc.FILES["implementer"]).read_bytes(), "x"), None)
            with self.assertRaises(mc.Refused):  # 같은 apply 두 번째는 expected 불일치
                mc.configure_effort(root, "effort-apply", draft, out["effort"])
            back = mc.configure_effort(root, "effort-apply", NONE, draft)
            self.assertEqual(back["effort"], NONE)
        self.assertEqual(self.files(root), {r: (self.base / rel).read_bytes() for r, rel in mc.FILES.items()})

    def test_core_effort_expected_mismatch(self):
        root = self.project()
        self.set_line(root, "architect", "medium")
        before = self.files(root)
        with self.supported():
            with self.assertRaises(mc.Refused) as ctx:
                mc.configure_effort(root, "effort-apply", dict(NONE, implementer="high"), NONE)
        self.assertIn("다른 세션에서 effort 설정이 바뀌었다", str(ctx.exception))
        self.assertEqual(self.files(root), before)

    def test_core_effort_apply_invalid(self):
        root = self.project()
        before = self.files(root)
        good = json.dumps(NONE)
        missing = {r: None for r in mc.ROLES[1:]}
        extra = dict(NONE, manager="high")
        cli_cases = [("effort-apply", "{broken", "--expected", good), ("effort-apply", good),
                     ("effort-set", "manager", "high"), ("effort-set", "implementer", "HIGH")]
        for args in cli_cases:
            with self.subTest(args=args):
                r = self.cli(root, *args)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(r.stdout, "")
        with self.supported():
            for value, expected in ((missing, NONE), (extra, NONE), (dict(NONE, implementer="HIGH"), NONE),
                                    (dict(NONE, implementer=3), NONE), (NONE, missing), ([], NONE)):
                with self.subTest(value=value, expected=expected):
                    with self.assertRaises(mc.Refused) as ctx:
                        mc.configure_effort(root, "effort-apply", value, expected)
                    self.assertIn("지원하지 않는 역할 또는 effort", str(ctx.exception))
            with self.assertRaises(mc.Refused):
                mc.configure_effort(root, "effort-set", ("implementer", "HIGH"))
        self.assertEqual(self.files(root), before)

    def test_core_effort_rollback(self):
        root = self.project()
        before = self.files(root)
        real = mc.atomic_bytes
        calls = []

        def flaky(path, data):
            calls.append(path)
            if len(calls) == 2:
                raise OSError("disk full")
            return real(path, data)

        draft = {r: "high" for r in mc.ROLES}
        with self.supported(), mock.patch.object(mc, "atomic_bytes", flaky):
            with self.assertRaises(mc.Refused) as ctx:
                mc.configure_effort(root, "effort-apply", draft, NONE)
        self.assertIn("되돌림", str(ctx.exception))
        self.assertIn("disk full", str(ctx.exception))
        self.assertEqual(self.files(root), before)

    def test_core_effort_main_checkout_only(self):
        root = self.project()
        wt = self.tmp / "wt"
        git(root, "worktree", "add", "-q", str(wt), "-b", "side")
        r = self.cli(wt, "effort-status")
        self.assertEqual(r.returncode, 2)
        self.assertIn("메인 체크아웃에서만 effort를 읽고 바꾼다", r.stderr)
        with self.supported(), self.assertRaises(mc.Refused):
            mc.configure_effort(wt, "effort-set", ("implementer", "high"))

    def test_core_effort_bad_line_isolated(self):
        root = self.project()
        p = root / mc.FILES["designer"]
        p.write_bytes(p.read_bytes().replace(b"\nmodel:", b"\neffort: 7\nmodel:", 1))
        r = self.cli(root, "effort-status")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertIn(".claude/agents/designer.md: effort 항목 오류", r.stderr)
        self.assertEqual(self.cli(root, "status").returncode, 0)
        self.assertEqual(self.cli(root, "set", "architect", "opus").returncode, 0)

    def test_core_effort_unicode_path(self):
        root = self.project("공백 있는 프로젝트 경로")
        r = self.cli(root, "effort-status")
        self.assertEqual(r.returncode, 0, r.stderr)
        with self.supported():
            out = mc.configure_effort(root, "effort-set", ("researcher", "medium"))
        self.assertEqual(out["effort"], dict(NONE, researcher="medium"))
        self.assertEqual(json.loads(self.cli(root, "effort-status").stdout)["effort"], out["effort"])


class TestEffortInstaller(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ab-effort-inst-"))
        self.addCleanup(rmtree, self.tmp)
        self.tpl = self.tmp / "tpl"
        copy_template(self.tpl)
        self.target = self.tmp / "프로젝트 effort"
        self.target.mkdir()
        r = tool("install", str(self.target), "--yes", template=self.tpl)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.imp = self.target / ".claude/agents/implementer.md"

    def check(self):
        return tool("check", str(self.target), template=self.tpl)

    def test_core_effort_installer_preserves(self):
        model = mc.with_model(self.imp.read_bytes(), "haiku")
        self.imp.write_bytes(mc.with_effort(model, "high", mc.FILES["implementer"]))
        r = self.check()
        self.assertNotIn("템플릿과 다르다", r.stdout)
        self.assertIn("하네스 설치 상태 정상", r.stdout)
        with (self.tpl / ".claude/agents/implementer.md").open("a", encoding="utf-8") as out:
            out.write("\nNew prompt\n")
        r = tool("update", str(self.target), "--yes", template=self.tpl)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("로컬 모델 유지", r.stdout)
        data = self.imp.read_bytes()
        self.assertTrue(data.replace(b"\r\n", b"\n").endswith(b"New prompt\n"))
        self.assertEqual(mc.get_model(data), "haiku")
        self.assertEqual(mc.get_effort(data, "implementer.md"), "high")
        m = re.search(rb"^model: haiku(\r?\n)effort: high(\r?\n)", data, re.M)
        self.assertIsNotNone(m, data[:200])  # model 줄 바로 다음, 같은 줄 끝
        self.assertEqual(m.group(1), m.group(2))
        # effort 줄을 빼면 새 템플릿에 로컬 모델만 바뀐 바이트
        tpl_new = (self.tpl / ".claude/agents/implementer.md").read_bytes()
        self.assertEqual(mc.with_effort(data, None, "x"), mc.with_model(tpl_new, "haiku"))
        r = self.check()
        self.assertNotIn("템플릿과 다르다", r.stdout)

    def test_core_effort_installer_invalid_line(self):
        data = self.imp.read_bytes()
        _, b = mc.model_span(data)
        nl = data.find(b"\n", b) + 1
        eol = b"\r\n" if data[nl - 2:nl] == b"\r\n" else b"\n"
        self.imp.write_bytes(data[:nl] + b"effort: high" + eol + b"effort: low" + eol + data[nl:])
        r = self.check()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("템플릿과 다르다: .claude/agents/implementer.md", r.stdout)
        inst = load_installer()
        self.assertEqual(inst.split_effort(self.imp.read_bytes()), (self.imp.read_bytes(), None))

    def test_core_effort_installer_split(self):
        inst = load_installer()
        data = b"---\nname: a\nmodel: opus\neffort: max\n---\nbody effort: low\n"
        self.assertEqual(inst.split_effort(data), (b"---\nname: a\nmodel: opus\n---\nbody effort: low\n", b"max"))
        plain = b"---\nname: a\nmodel: opus\n---\n"
        self.assertEqual(inst.split_effort(plain), (plain, None))
        self.assertEqual(inst.split_effort(b"no front"), (b"no front", None))
        bad = b"---\nmodel: opus\neffort: High\n---\n"
        self.assertEqual(inst.split_effort(bad), (bad, None))


if __name__ == "__main__":
    unittest.main()
