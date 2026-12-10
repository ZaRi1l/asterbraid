"""Provenance of the files imported from harness-templates (M0-PLAN-M1 §4.5·§4.6, AB-001).

tests/legacy/PROVENANCE.json records the original eb5532f blob/tree of every imported path.
These checks read git objects only (index blobs, HEAD trees, the import commit); a failing git
command fails the test instead of skipping it.
"""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROVENANCE = ROOT / "tests" / "legacy" / "PROVENANCE.json"
SOURCE_COMMIT = "eb5532f144d9846573f9a095877ea028d880ca11"
TRAILER = "Provenance: harness-templates@" + SOURCE_COMMIT


def git(*args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(ROOT), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc.stdout


def index_blob(path: str) -> str:
    out = git("ls-files", "-s", "--", path).splitlines()
    if len(out) != 1:
        raise AssertionError(f"{path}: expected exactly one index entry, got {out!r}")
    # "<mode> <blob> <stage>\t<path>"
    return out[0].split()[1]


def load() -> dict:
    with PROVENANCE.open(encoding="utf-8") as f:
        return json.load(f)


class LegacyProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prov = load()
        cls.changed = {c["dest"]: c["blob"] for c in cls.prov["expected_changes"]}

    def test_provenance_header(self):
        self.assertEqual(self.prov["schemaVersion"], 1)
        self.assertEqual(self.prov["source"], {"repo": "harness-templates", "commit": SOURCE_COMMIT})
        self.assertEqual(self.prov["expected_tests"], 218)
        self.assertTrue(self.prov["count_command"].strip())
        self.assertEqual(len(self.prov["entries"]), 6)
        self.assertEqual({t["dest"] for t in self.prov["trees"]}, {
            "asterbraid",
            "tests/legacy/fixtures/autonomous-parallel-dev/.claude",
            "tests/legacy/fixtures/verified-parallel-dev/.claude",
        })
        for change in self.prov["expected_changes"]:
            self.assertEqual(set(change), {"dest", "decision", "blob", "reason"}, change)

    def test_legacy_files_match_provenance(self):
        for entry in self.prov["entries"]:
            dest = entry["dest"]
            with self.subTest(dest=dest):
                expected = self.changed.get(dest, entry["blob"])
                self.assertEqual(index_blob(dest), expected)
        for tree in self.prov["trees"]:
            if tree.get("at_import_only"):
                continue
            with self.subTest(dest=tree["dest"]):
                self.assertEqual(git("rev-parse", "HEAD:" + tree["dest"]).strip(), tree["tree"])
        for lic in self.prov.get("licenses", []):
            with self.subTest(dest=lic["dest"]):
                self.assertEqual(index_blob(lic["dest"]), lic["blob"])

    def test_import_commit_matches_source(self):
        commits = git("log", "--format=%H", "--fixed-strings", "--grep", TRAILER, "HEAD").split()
        self.assertEqual(len(commits), 1, f"exactly one import commit must carry {TRAILER!r}: {commits}")
        commit = commits[0]
        expected = {e["dest"]: ("blob", e["blob"]) for e in self.prov["entries"]}
        expected.update({t["dest"]: ("tree", t["tree"]) for t in self.prov["trees"]})
        expected.update({l["dest"]: ("blob", l["blob"]) for l in self.prov.get("licenses", [])})
        for dest, (kind, sha) in expected.items():
            with self.subTest(dest=dest):
                self.assertEqual(git("cat-file", "-t", f"{commit}:{dest}").strip(), kind)
                self.assertEqual(git("rev-parse", f"{commit}:{dest}").strip(), sha)
        # The import commit adds only those paths: nothing else, no modifications.
        changed = git("diff-tree", "--no-commit-id", "--name-status", "-r", "--root", commit).splitlines()
        self.assertTrue(changed)
        for line in changed:
            status, path = line.split("\t", 1)
            with self.subTest(path=path):
                self.assertEqual(status, "A")
                self.assertTrue(
                    any(path == d or path.startswith(d + "/") for d in expected),
                    f"{path} is not part of the provenance mapping",
                )

    def test_legacy_layout(self):
        for top in ("tests/legacy", "tests/core"):
            base = ROOT / top
            if base.exists():
                self.assertEqual(sorted(p.relative_to(ROOT).as_posix() for p in base.rglob("__init__.py")), [])
        actual = {p.relative_to(ROOT).as_posix() for p in (ROOT / "tests" / "legacy" / "tests").glob("*.py")}
        self.assertEqual(actual, {e["dest"] for e in self.prov["entries"]})


if __name__ == "__main__":
    unittest.main()
