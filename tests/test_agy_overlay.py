"""agy overlay builder tests (N-OVERLAY, OV-1..OV-9).

Contract: docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md §5.1 and §14 (N-OVERLAY rows).
Originals are copied from this repository's asterbraid/.claude/ into a temporary folder outside the
repository; the originals themselves are only read. agy is never run.
"""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OVERLAY = REPO / "integrations" / "agy" / "overlay"
TEMPLATE_CLAUDE = REPO / "asterbraid" / ".claude"


def load_build():
    spec = importlib.util.spec_from_file_location("agy_overlay_build_under_test", str(OVERLAY / "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = load_build()

PREAMBLE_PHRASES = [  # §5.1.3 C-1..C-14
    "AsterBraid agy 실험판",
    "uv run --no-project --offline python .agents/asterbraid/ab.py",
    "--cwd",
    "세션을 시작하면 저장소 루트의 CLAUDE.md를 읽는다",
    ".claude/skills/<이름>/SKILL.md를 읽고 따른다",
    "workspace는 inherit",
    "AB sched status",
    "AB verify --target",
    "사용자 확인이 필요한 명령",
    "우회하지 않는다",
    "환경 변수 값(토큰)을 출력하거나 파일·문서에 쓰지 않는다",
    ".agents/와 .claude/를 수정하지 않는다",
    "계정 오류(403, service disabled, 할당량, 인증)가 나면 재시도하지 않고 멈춘다",
    "agy를 다시 실행하지 않는다",
]
ROLE_PHRASES = {
    "manager": ["handoff show", "worktree ensure", "--token-file", "동시에 실행하는 서브에이전트는 3개 이하",
                "HOLD-", "사용자가 실제로 답한 것만", "handoff write", "design-review", "위임"],
    "implementer": ["--cwd", "submit 전에", "E-OWN-1"],
    "verifier": ["--token-file", "읽기 전용"],
}
RULES_PHRASES = [PREAMBLE_PHRASES[i] for i in (0, 1, 3, 8, 10, 11, 12, 13)] + ["역할 정의는 .agents/agents/"]
DESCRIPTIONS = {
    "manager": "AsterBraid agy 실험판 개발 책임자. 작업을 나눠 ab.py로 배정하고 서브에이전트로 구현·검증한 뒤 통합한다. ab-agy로 시작한 세션의 메인 에이전트",
    "implementer": "AsterBraid agy 실험판 구현자. manager가 준 작업 worktree 안에서 구현·테스트·커밋하고 ab.py로 제출한다",
    "verifier": "AsterBraid agy 실험판 독립 검증자. 제출된 커밋을 직접 검사하고 판정을 ab.py evidence로 기록한다. 제품 코드를 수정하지 않는다",
    "architect": "AsterBraid agy 실험판 설계 담당. 계약과 작업 분할을 설계 노트로 남긴다. 제품 코드를 수정하지 않는다",
    "researcher": "AsterBraid agy 실험판 조사 담당. 공개 자료로 조사해 작업 노트로 남긴다. 제품 코드를 수정하지 않는다",
    "designer": "AsterBraid agy 실험판 미리보기 담당. 구현 전 미리보기 HTML을 만들어 ab.py로 등록한다. 제품 코드를 수정하지 않는다",
    "asterbraid-explore": "AsterBraid agy 실험판 코드 탐색 전용. 파일 위치와 코드 흐름을 읽기만 해서 찾는다",
}
START = "<!-- asterbraid-agy: 원본 본문 시작 -->\n".encode("utf-8")
END = "\n<!-- asterbraid-agy: 원본 본문 끝 -->\n".encode("utf-8")


def parse_frontmatter(data: bytes) -> dict:
    text = data.decode("utf-8")
    assert text.startswith("---\n"), text[:40]
    head = text[4:text.index("\n---\n")]
    fields = {}
    for line in head.split("\n"):
        key, _, value = line.partition(": ")
        assert key not in fields, key
        fields[key] = value
    return fields


def tree_bytes(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


class OverlayTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ab agy 오버레이 "))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.target = self.tmp / "프로젝트 root"
        shutil.copytree(str(TEMPLATE_CLAUDE / "agents"), str(self.target / ".claude" / "agents"))
        shutil.copyfile(str(TEMPLATE_CLAUDE / "asterbraid.md"), str(self.target / ".claude" / "asterbraid.md"))

    def src(self, rel: str) -> Path:
        return self.target.joinpath(*rel.split("/"))

    def build_all(self) -> dict:
        return build.build_all(self.target, OVERLAY)


class AgyOverlayTest(OverlayTestBase):
    def test_agy_overlay_body_verbatim(self):  # OV-1
        template_before = tree_bytes(TEMPLATE_CLAUDE)
        out = self.build_all()
        self.assertEqual(sorted(out), sorted(["{}/{}.md".format(build.AGENTS_DIR, r) for r in build.ROLE_SOURCES]
                                             + [build.RULES_TARGET]))
        self.assertEqual(len(out), 8)
        for role, rel in build.ROLE_SOURCES.items():
            with self.subTest(role=role):
                source = self.src(rel).read_bytes()
                body = build.split_source(source, rel)
                self.assertTrue(source.endswith(body))
                data = out["{}/{}.md".format(build.AGENTS_DIR, role)]
                self.assertEqual(data.count(body), 1)
                self.assertEqual(data.count(START), 1)
                self.assertEqual(data.count(END), 1)
                self.assertEqual(data[data.index(START) + len(START):data.index(END)], body)
        rules = out[build.RULES_TARGET]
        source = self.src(build.RULES_SOURCE).read_bytes()
        self.assertEqual(rules[rules.index(START) + len(START):rules.index(END)], source)
        # The originals are only read.
        self.assertEqual(tree_bytes(TEMPLATE_CLAUDE), template_before)

    def test_agy_overlay_frontmatter_whitelist(self):  # OV-2
        out = self.build_all()
        for role in build.ROLE_SOURCES:
            with self.subTest(role=role):
                fields = parse_frontmatter(out["{}/{}.md".format(build.AGENTS_DIR, role)])
                expected = set(build.FRONT_KEYS) if role == "manager" else set(build.FRONT_KEYS) - {"subagent"}
                self.assertEqual(set(fields), expected)
                self.assertEqual(fields["name"], role)
                self.assertEqual(fields["model"], "inherit")
                self.assertEqual(fields["description"], '"{}"'.format(DESCRIPTIONS[role]))
                if role == "manager":
                    self.assertEqual(fields["subagent"], "false")
                    self.assertEqual(fields["tools"], "[read_file, edit_file, write_file, run_command, "
                                                      "invoke_subagent, manage_task, send_message, schedule]")
                else:
                    self.assertEqual(fields["tools"], "[read_file, edit_file, write_file, run_command, manage_task]")
                for dropped in ("disallowedTools", "effort", "isolation", "color", "skills",
                                "commandExecutionPolicy", "excludeDefaultComponents"):
                    self.assertNotIn(dropped, fields)
        self.assertEqual(build.frontmatter("verifier").count(b"---\n"), 2)
        # Injected keys are refused by the internal renderer.
        base = {"name": "verifier", "description": '"x"', "model": "inherit", "tools": "[read_file]"}
        with self.assertRaisesRegex(build.OverlayError, "허용하지 않는 frontmatter 키"):
            build._frontmatter_from("verifier", dict(base, effort="high"))
        with self.assertRaisesRegex(build.OverlayError, "허용하지 않는 frontmatter 키"):
            build._frontmatter_from("verifier", {k: v for k, v in base.items() if k != "tools"})
        with self.assertRaisesRegex(build.OverlayError, "허용하지 않는 frontmatter 키"):
            build._frontmatter_from("verifier", dict(base, subagent="false"))
        with self.assertRaisesRegex(build.OverlayError, "허용하지 않는 frontmatter 키"):
            build._frontmatter_from("manager", base)

    def test_agy_overlay_tools_names_confirmed(self):
        """tools에는 조사 노트(AGY-DOCS2 §2)로 확인된 agy 도구 이름만 쓴다(오타는 agy를 멈출 수 있다)."""
        confirmed = {"read_file", "edit_file", "write_file", "run_command", "invoke_subagent", "manage_task",
                     "send_message", "schedule"}
        self.assertLessEqual(set(build.MANAGER_TOOLS) | set(build.SUBAGENT_TOOLS), confirmed)
        self.assertNotIn("invoke_subagent", build.SUBAGENT_TOOLS)
        for retired in ("view_file", "write_to_file", "replace_file_content"):
            self.assertNotIn(retired, build.MANAGER_TOOLS + build.SUBAGENT_TOOLS)
        with self.assertRaisesRegex(build.OverlayError, "모르는 역할"):
            build.frontmatter("reviewer")

    def test_agy_overlay_size_limit(self):  # OV-3
        self.assertEqual(build.MAX_BYTES, 24000)
        for rel, data in self.build_all().items():
            with self.subTest(file=rel):
                self.assertLessEqual(len(data), build.MAX_BYTES)
        # A 30000-byte body is refused and build_all returns nothing.
        big = b"---\nname: verifier\n---\n" + b"x" * 29999 + b"\n"
        with self.assertRaisesRegex(build.OverlayError, "24KB 한도 초과"):
            build.build_agent("verifier", big, ".claude/agents/verifier.md", b"p", b"a")
        self.src(build.ROLE_SOURCES["verifier"]).write_bytes(big)
        result = None
        with self.assertRaisesRegex(build.OverlayError, r"\.claude/agents/verifier\.md: 24KB 한도 초과"):
            result = self.build_all()
        self.assertIsNone(result)
        with self.assertRaisesRegex(build.OverlayError, "24KB 한도 초과"):
            build.build_rules(b"y" * 30000, b"a")

    def test_agy_overlay_required_phrases(self):  # OV-4
        out = self.build_all()
        for role in build.ROLE_SOURCES:
            text = out["{}/{}.md".format(build.AGENTS_DIR, role)].decode("utf-8")
            for phrase in PREAMBLE_PHRASES + ROLE_PHRASES.get(role, []):
                with self.subTest(role=role, phrase=phrase):
                    self.assertIn(phrase, text)
        # Every role has its appendix file (roles without required phrases only need the file).
        for role in build.ROLE_SOURCES:
            self.assertTrue((OVERLAY / "roles" / (role + ".md")).is_file(), role)
        # The phrases come from the overlay, not from the original body.
        preamble = (OVERLAY / "preamble.md").read_text(encoding="utf-8")
        for phrase in PREAMBLE_PHRASES:
            self.assertIn(phrase, preamble)
        for role, phrases in ROLE_PHRASES.items():
            appendix = (OVERLAY / "roles" / (role + ".md")).read_text(encoding="utf-8")
            for phrase in phrases:
                self.assertIn(phrase, appendix, role)

    def test_agy_overlay_rules_file(self):  # OV-5
        out = self.build_all()
        rules = out[build.RULES_TARGET]
        source = self.src(build.RULES_SOURCE).read_bytes()
        self.assertEqual(rules.count(source), 1)
        self.assertFalse(rules.startswith(b"---"))
        self.assertTrue(rules.startswith(
            "<!-- asterbraid-agy overlay generator=1 source=.claude/asterbraid.md sha256={} -->\n\n".format(
                hashlib.sha256(source).hexdigest()).encode("utf-8")))
        self.assertLessEqual(len(rules), build.MAX_BYTES)
        text = rules.decode("utf-8")
        for phrase in RULES_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)
        appendix = (OVERLAY / "rules-appendix.md").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(build.build_rules(source, appendix), rules)
        with self.assertRaises(build.OverlayError):
            build.build_rules(b"", appendix)

    def test_agy_overlay_source_hash(self):  # OV-6
        before = self.build_all()
        hashes = build.source_hashes(self.target)
        self.assertEqual(sorted(hashes), sorted(list(build.ROLE_SOURCES.values()) + [build.RULES_SOURCE]))
        for rel, digest in hashes.items():
            self.assertEqual(digest, hashlib.sha256(self.src(rel).read_bytes()).hexdigest())
        rel = build.ROLE_SOURCES["implementer"]
        data = bytearray(self.src(rel).read_bytes())
        data[-2] = ord("!") if data[-2] != ord("!") else ord("?")
        self.src(rel).write_bytes(bytes(data))
        after = self.build_all()
        new_hashes = build.source_hashes(self.target)
        self.assertNotEqual(new_hashes[rel], hashes[rel])
        self.assertEqual({k for k in hashes if hashes[k] != new_hashes[k]}, {rel})
        key = "{}/implementer.md".format(build.AGENTS_DIR)
        self.assertIn("sha256={}".format(new_hashes[rel]).encode("ascii"), after[key])
        self.assertNotIn("sha256={}".format(hashes[rel]).encode("ascii"), after[key])
        self.assertEqual({k for k in before if before[k] != after[k]}, {key})

    def test_agy_overlay_crlf_preserved(self):  # OV-7
        rel = build.ROLE_SOURCES["designer"]
        crlf = b"---\r\nname: designer\r\nmodel: sonnet\r\n---\r\n\r\n\xeb\xb3\xb8\xeb\xac\xb8 \xed\x95\x9c \xec\xa4\x84\r\nline two\r\n"
        self.src(rel).write_bytes(crlf)
        body = build.split_source(crlf, rel)
        self.assertEqual(body, b"\r\n\xeb\xb3\xb8\xeb\xac\xb8 \xed\x95\x9c \xec\xa4\x84\r\nline two\r\n")
        data = self.build_all()["{}/designer.md".format(build.AGENTS_DIR)]
        self.assertEqual(data.count(body), 1)
        # Generated parts use "\n": every CR in the output belongs to the original body.
        self.assertEqual(data.count(b"\r"), body.count(b"\r"))
        # A closing line at end of file without a newline is accepted (body after it is then empty).
        with self.assertRaisesRegex(build.OverlayError, "본문이 비었다"):
            build.split_source(b"---\r\nname: x\r\n---", rel)

    def test_agy_overlay_bad_source(self):  # OV-8
        rel = build.ROLE_SOURCES["researcher"]
        cases = [
            (b"name: researcher\n---\nbody\n", "frontmatter가 없다"),
            (b"--- \nname: researcher\n---\nbody\n", "frontmatter가 없다"),
            (b"", "frontmatter가 없다"),
            (b"---\nname: researcher\nbody without end\n", "frontmatter가 닫히지 않았다"),
            (b"---\nname: researcher\n----\nbody\n", "frontmatter가 닫히지 않았다"),
            (b"---\nname: researcher\n---\n", "본문이 비었다"),
            (b"---\nname: researcher\n---\n\r\n  \n", "본문이 비었다"),
        ]
        for data, message in cases:
            with self.subTest(data=data):
                with self.assertRaisesRegex(build.OverlayError, message):
                    build.split_source(data, rel)
                self.src(rel).write_bytes(data)
                result = None
                with self.assertRaises(build.OverlayError) as ctx:
                    result = self.build_all()
                self.assertIn(rel, str(ctx.exception))
                self.assertIn(message, str(ctx.exception))
                self.assertIsNone(result)
        self.assertTrue(issubclass(build.OverlayError, ValueError))
        # Missing original (agent and rules file).
        self.src(rel).unlink()
        with self.assertRaisesRegex(build.OverlayError, r"\.claude/agents/researcher\.md"):
            self.build_all()
        with self.assertRaisesRegex(build.OverlayError, r"\.claude/agents/researcher\.md"):
            build.source_hashes(self.target)
        shutil.copyfile(str(TEMPLATE_CLAUDE / "agents" / "researcher.md"), str(self.src(rel)))
        self.src(build.RULES_SOURCE).unlink()
        with self.assertRaisesRegex(build.OverlayError, r"\.claude/asterbraid\.md"):
            self.build_all()
        # Missing overlay template.
        shutil.copyfile(str(TEMPLATE_CLAUDE / "asterbraid.md"), str(self.src(build.RULES_SOURCE)))
        broken = self.tmp / "overlay copy"
        shutil.copytree(str(OVERLAY), str(broken))
        (broken / "roles" / "verifier.md").unlink()
        with self.assertRaisesRegex(build.OverlayError, "roles/verifier.md"):
            build.build_all(self.target, broken)

    def test_agy_overlay_deterministic(self):  # OV-9
        first = self.build_all()
        second = self.build_all()
        self.assertEqual(first, second)
        # Same input in a different folder gives the same bytes (no path, time or randomness inside).
        other = self.tmp / "다른 곳"
        shutil.copytree(str(self.target), str(other))
        self.assertEqual(build.build_all(other, OVERLAY), first)
        for data in first.values():
            self.assertNotIn(str(self.tmp).encode("utf-8"), data)

    def test_agy_overlay_manager_web_dashboard_line(self):  # WEB-LAUNCH: the template line reaches agy
        line = "세션 첫 응답에 웹 관제 안내 한 줄: 프로젝트 루트에 `ab-web.cmd`가 있으면 `웹 관제: 프로젝트 폴더에서 ab-web (브라우저, 127.0.0.1)`"
        self.assertIn(line, (TEMPLATE_CLAUDE / "agents" / "manager.md").read_text(encoding="utf-8"))
        text = self.build_all()["{}/manager.md".format(build.AGENTS_DIR)].decode("utf-8")
        self.assertIn(line, text)
        self.assertIn("integrations/web/launcher.py install --target <프로젝트>", text)


if __name__ == "__main__":
    unittest.main()
