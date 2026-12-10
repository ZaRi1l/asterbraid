"""M1-OWN 인수 테스트: 인계 노트 D-25 (M1-CORE-DESIGN §5.8·§14)."""

from __future__ import annotations

import hashlib
import secrets

import core_helpers as H
from core_helpers import E


class TestHandoff(H.CoreCase):
    def note_file(self, data: bytes, name="note.md") -> str:
        path = self.tmp / "인계 노트 폴더" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path)

    def write(self, tid, data: bytes, env=None):
        return self.c_ok("handoff", "write", tid, "--file", self.note_file(data), env=env)

    def write_refused(self, tid, data: bytes, env=None) -> str:
        return self.c_refused("handoff", "write", tid, "--file", self.note_file(data), env=env)

    def note_dir(self, tid):
        return self.repo.path / ".git/claude-auto/handoff" / tid

    def test_core_handoff_roundtrip_utf8(self):
        self.c_add("A")
        data = ("﻿## 핵심 결정\r\n한글 결정 😀\r\n## 진행\r\n절반\r\n## 다음 할 일\r\n시험\r\n## 막힌 점\r\n없음\r\n"
                ).encode("utf-8")
        out = self.write("A", data)
        self.assertEqual((out["id"], out["version"], out["bytes"], out["sha256"]),
                         ("A", 1, len(data), hashlib.sha256(data).hexdigest()))
        shown = self.c_ok("handoff", "show", "A")
        self.assertEqual(shown["text"].encode("utf-8"), data)
        self.assertEqual((shown["version"], shown["sha256"], shown["bytes"]), (1, out["sha256"], len(data)))
        self.assertTrue(shown["at"])
        self.assertEqual((self.note_dir("A") / "v1.md").read_bytes(), data)
        self.assertEqual(self.write("A", H.NOTE.encode("utf-8"))["version"], 2)
        self.assertEqual(self.c_ok("handoff", "show", "A", "--version", "1")["text"].encode("utf-8"), data)
        meta = self.state("A")["handoff"]
        self.assertEqual(meta["version"], 2)
        self.assertEqual([v["n"] for v in meta["versions"]], [1, 2])
        self.assertEqual(meta["versions"][0]["owner"], "legacy-claude")

    def test_core_handoff_size_limit(self):
        self.c_add("A")
        base = H.NOTE.encode("utf-8")
        exact = base + b"a" * (65536 - len(base))
        self.assertEqual(len(exact), 65536)
        self.assertEqual(self.write("A", exact)["version"], 1)
        err = self.write_refused("A", exact + b"a")
        self.assertIn(E["HO-2"], err)
        self.assertIn("65537", err)
        self.assertEqual(self.c_ok("handoff", "show", "A")["version"], 1)

    def test_core_handoff_secret_refused(self):
        self.c_add("A")
        while True:  # 대·소문자를 모두 가진 token_urlsafe(32) 표본(§15)
            opaque = secrets.token_urlsafe(32)
            if any(c.isupper() for c in opaque) and any(c.islower() for c in opaque):
                break
        samples = [
            ("sk-key", "sk-" + "A1b2C3d4E5f6G7h8J9"),
            ("github-token", "ghp_" + "aB3dE5" * 6),
            ("bearer", "Authorization: Bearer abcdefgh12345678"),
            ("aws-access-key", "AKIAIOSFODNN7EXAMPLE"),
            ("private-key", "-----BEGIN RSA PRIVATE KEY-----"),
            ("key-value", "password=hunter2hunter2"),
            ("url-credential", "https://u:p@h"),
            ("opaque", opaque),
            ("jwt", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl"),
        ]
        for rule, value in samples:
            with self.subTest(rule=rule):
                err = self.write_refused("A", (H.NOTE + "\n" + value + "\n").encode("utf-8"))
                self.assertIn(E["HO-5"], err)
                self.assertIn(rule, err)
                self.assertNotIn(value, err)
                self.assertIn("10행", err)  # NOTE 8줄 + 빈 줄 → 10행
        self.assertFalse(self.note_dir("A").exists() and any(self.note_dir("A").glob("v*.md")))
        self.assertEqual(self.c_ok("handoff", "show", "A")["version"], 0)
        harmless = (H.NOTE + "커밋 " + "0123456789abcdef" * 2 + "01234567\n"
                    "test_core_ab016_publish_gate_rechecks\n"
                    "docs/asterbraid/design/2026-12-10-1606-M1-CORE-DESIGN.md\n")
        self.assertEqual(self.write("A", harmless.encode("utf-8"))["version"], 1)

    def test_core_handoff_format_checks(self):
        self.c_add("A")
        missing = H.NOTE.replace("## 막힌 점\n", "")
        err = self.write_refused("A", missing.encode("utf-8"))
        self.assertIn(E["HO-4"], err)
        self.assertIn("## 막힌 점", err)
        self.assertIn(E["HO-3"], self.write_refused("A", H.NOTE.encode("utf-8") + b"\xff\xfe"))
        self.assertIn(E["HO-3"], self.write_refused("A", H.NOTE.encode("utf-8") + b"\x00"))
        self.assertIn(E["HO-6"], self.c_refused("handoff", "write", "A", "--file", str(self.tmp / "없는 파일.md")))
        self.assertIn(E["HO-4"], self.write_refused("A", b""))
        self.assertEqual(self.c_ok("handoff", "show", "A")["version"], 0)

    def test_core_handoff_task_state_checks(self):
        self.c_ready("C")
        self.assertEqual(self.integrate("C")[:2], (0, "MERGED"))
        self.c_add("X")
        self.c_ok("cancel", "X")
        for tid, state in (("C", "COMPLETED"), ("X", "CANCELLED")):
            with self.subTest(tid=tid):
                err = self.write_refused(tid, H.NOTE.encode("utf-8"))
                self.assertIn(E["HO-1"], err)
                self.assertIn(state, err)
        self.assertIn("작업이 없다", self.write_refused("NOPE", H.NOTE.encode("utf-8")))

    def test_core_handoff_has_no_state_effect(self):
        wt = self.c_submitted("A")
        self.c_ok("start", "A", "--pool", "verify", "--agent", "v1")
        keys = ("state", "history", "updated", "evidence", "reason", "criteria", "retries", "head", "verifiers")
        before = {k: self.state("A").get(k) for k in keys}
        decisions = H.read_state(self)["decisions"]
        self.write("A", H.NOTE.encode("utf-8"))
        self.assertEqual({k: self.state("A").get(k) for k in keys}, before)
        self.assertEqual(H.read_state(self)["decisions"], decisions)
        sha = self.repo.git("rev-parse", "HEAD", cwd=wt)
        out = self.c_ok("evidence", "A", "--verifier", "v1", "--verdict", "PASS", "--sha", sha)
        self.assertEqual((out["state"], out["valid_pass"]), ("READY_TO_MERGE", 1))
        self.assertEqual(self.integrate("A")[:2], (0, "MERGED"))

    def test_core_handoff_in_start_output(self):
        self.c_add("A")
        self.c_add("B")
        self.write("A", H.NOTE.encode("utf-8"))
        out = self.c_ok("start", "A", "--pool", "implement", "--agent", "impl")
        self.assertEqual(out["handoff"], {"version": 1, "read": "sched handoff show A"})
        self.assertEqual(out["marker"], "[auto-task id=A pool=implement attempt=1]")
        self.assertNotIn("handoff", self.c_ok("start", "B", "--pool", "implement", "--agent", "impl"))
        wt = self.worktree("A", {"src/A/a.py": "A = 1\n"})
        self.c_ok("submit", "A", cwd=wt)
        self.assertEqual(self.c_ok("start", "A", "--pool", "verify", "--agent", "v1")["handoff"]["version"], 1)

    def test_core_handoff_keeps_20_versions(self):
        self.c_add("A")
        for n in range(1, 23):
            self.assertEqual(self.write("A", (H.NOTE + f"판 {n}\n").encode("utf-8"))["version"], n)
        files = sorted(int(p.stem[1:]) for p in self.note_dir("A").glob("v*.md"))
        self.assertEqual(files, list(range(3, 23)))
        self.assertEqual(len(self.state("A")["handoff"]["versions"]), 20)
        self.assertIn(E["HO-8"], self.c_refused("handoff", "show", "A", "--version", "2"))
        self.assertIn("v23이 없다", self.c_refused("handoff", "show", "A", "--version", "23"))
        self.assertIn("판 3", self.c_ok("handoff", "show", "A", "--version", "3")["text"])

    def test_core_handoff_tamper_detected(self):
        self.c_add("A")
        self.write("A", H.NOTE.encode("utf-8"))
        (self.note_dir("A") / "v1.md").write_bytes(H.NOTE.encode("utf-8") + b"x")
        self.assertIn(E["HO-7"], self.c_refused("handoff", "show", "A", "--version", "1"))
        (self.note_dir("A") / "v1.md").unlink()
        self.assertIn(E["HO-7"], self.c_refused("handoff", "show", "A"))

    def test_core_handoff_write_fenced_read_open(self):
        self.c_add("A")
        secret = H.grant_session(self)
        fence, _ = H.acquire(self, "native-agy", secret)
        self.assertIn(E["OWN-1"], self.write_refused("A", H.NOTE.encode("utf-8")))
        self.assertEqual(self.c_ok("handoff", "show", "A")["version"], 0)
        self.write("A", H.NOTE.encode("utf-8"), env=H.owner_env(fence))
        self.assertEqual(self.c_ok("handoff", "show", "A")["version"], 1)
        self.assertEqual(self.state("A")["handoff"]["versions"][0]["owner"], "native-agy")

    def test_core_handoff_show_empty(self):
        self.c_add("A")
        self.assertEqual(self.c_ok("handoff", "show", "A"),
                         {"id": "A", "version": 0, "sha256": None, "bytes": 0, "at": None, "text": None})
