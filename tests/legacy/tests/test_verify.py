import json
import os
from pathlib import Path

from helpers import BAD, GOOD, Repo, RepoTestCase, SAMPLE_TEST, stderr


class TestVerify(RepoTestCase):
    def test_no_relevant_changes_skips(self):
        r = self.assertStatus(self.repo.verify(), "SKIP", 0)
        self.assertIsNone(r["scope"])

    def test_ignored_paths_skip(self):
        self.repo.write("docs/a.txt", "x")
        self.repo.write("NOTES.md", "x")
        self.assertStatus(self.repo.verify(), "SKIP", 0)

    def test_pass_then_same_tree_is_cached(self):
        self.repo.write("src/m.py", GOOD + "# changed\n")
        self.assertEqual(self.assertStatus(self.repo.verify(), "PASS", 0)["scope"], "full")
        # 첫 실행이 만든 __pycache__/*.pyc가 캐시를 깨면 안 된다
        r = self.assertStatus(self.repo.verify(), "SKIP", 0)
        self.assertTrue(r.get("cached"))
        self.assertEqual(r["scope"], "full")

    def test_failing_tests_fail_and_stay_failed(self):
        self.repo.write("src/m.py", BAD)
        self.assertStatus(self.repo.verify(), "FAIL", 2)
        self.assertTrue(self.assertStatus(self.repo.verify(), "FAIL", 2).get("cached"))

    def test_loop_guard_lowers_exit_code_only(self):
        self.repo.write("src/m.py", BAD)
        proc = self.repo.hook("verify.py", "Stop", stop_hook_active=True)
        r = self.assertStatus(proc, "FAIL", 1)
        self.assertTrue(r["loop_guard_applied"])

    def test_tree_changed_during_test_run_is_not_a_pass(self):
        """시험 도중 작업 트리가 바뀌면 그 결과는 어느 트리의 것인지 모른다. PASS로 남기지 않는다(리뷰 P1)."""
        self.repo.write("tests/test_touch.py",
                        "import unittest\nfrom pathlib import Path\n\n"
                        "class T(unittest.TestCase):\n"
                        "    def test(self):\n"
                        f"        Path('src/m.py').write_text({GOOD + '# touched' + chr(10)!r})  # 추적 파일을 고친다\n")
        r = self.assertStatus(self.repo.verify(), "FAIL", 2)
        self.assertIn("changed while", r["reason"])
        self.assertFalse(r.get("cached"))
        self.assertStatus(self.repo.verify(), "PASS", 0)  # 다시 돌리면 같은 트리라 통과

    def test_new_output_file_written_by_tests_is_not_a_change(self):
        """시험이 새로 만드는 출력 파일(보고서 등)은 코드 수정이 아니다. 매번 새 worktree인 통합 시험도 통과해야 한다."""
        self.repo.write("tests/test_out.py",
                        "import unittest\nfrom pathlib import Path\n\n"
                        "class T(unittest.TestCase):\n"
                        "    def test(self):\n"
                        "        Path('src/report.txt').write_text('done')\n")
        self.assertStatus(self.repo.verify(), "PASS", 0)

    def test_missing_module_is_blocked(self):
        self.repo.write("src/m.py", "import nosuchmod\n" + GOOD)
        self.assertStatus(self.repo.verify(), "BLOCKED", 2)

    def test_committed_change_on_branch_is_tested(self):
        self.repo.git("switch", "-qc", "feat")
        self.repo.write("src/m.py", GOOD + "# changed\n")
        self.repo.git("commit", "-qam", "change")
        r = self.assertStatus(self.repo.verify(), "PASS", 0)
        self.assertEqual(r["committed_changes"], ["src/m.py"])

    def test_scoped_run_is_not_cached(self):
        self.repo.write("src/m.py", GOOD + "# changed\n")
        self.assertEqual(self.assertStatus(self.repo.verify("--only", "tests.test_m"), "PASS", 0)["scope"], "scoped")
        r = self.assertStatus(self.repo.verify(), "PASS", 0)
        self.assertFalse(r.get("cached"))

    def test_success_pattern_missing_fails(self):
        self.repo.config(success_pattern="NEVER_PRINTED")
        self.assertStatus(self.repo.verify("--force"), "FAIL", 2)

    def test_timeout_fails(self):
        self.repo.write("tests/test_slow.py",
                        "import time, unittest\nclass S(unittest.TestCase):\n    def test(self): time.sleep(10)\n")
        self.repo.config(timeout_s=1)
        r = self.assertStatus(self.repo.verify("--force"), "FAIL", 2)
        self.assertIn("exceeded", r["reason"])

    def _slow_test(self, seconds: float) -> Path:
        """시작·끝 시각을 저장소 밖 파일에 남기는 느린 시험. 실제로 테스트가 몇 번 돌았는지 센다."""
        stamp = self.tmp / "runs.log"
        self.repo.write("tests/test_slow.py",
                        "import time, unittest\n"
                        f"LOG = {str(stamp)!r}\n"
                        "class S(unittest.TestCase):\n"
                        "    def test(self):\n"
                        "        open(LOG, 'a').write(f'start {time.time()}\\n')\n"
                        f"        time.sleep({seconds})\n"
                        "        open(LOG, 'a').write(f'end {time.time()}\\n')\n")
        return stamp

    def _lock_path(self) -> Path:
        return Path(self.repo.git("rev-parse", "--path-format=absolute", "--git-path", "claude-verify.lock"))

    def test_concurrent_runs_on_same_tree_take_turns_and_share_the_result(self):
        # Silo R1-0A: 검증자 둘이 같은 worktree에서 동시에 전체 테스트를 돌려 서로 깨뜨렸다
        stamp = self._slow_test(3)
        import subprocess, sys, time as _t
        env = {k: v for k, v in os.environ.items() if not k.startswith("VERIFY_")}
        cmd = [sys.executable, str(self.repo.path / ".claude/hooks/verify.py"), "--target", str(self.repo.path), "--force"]
        first = subprocess.Popen(cmd, cwd=self.repo.path, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        _t.sleep(1)
        second = subprocess.run(cmd, cwd=self.repo.path, env=env, stdin=subprocess.DEVNULL, capture_output=True)
        first.communicate(timeout=120)
        self.assertEqual((first.returncode, second.returncode), (0, 0), second.stderr.decode("utf-8"))
        self.assertEqual(stamp.read_text().count("start"), 1)  # 나중 실행은 다시 돌리지 않았다
        hist = Path(self.repo.git("rev-parse", "--path-format=absolute", "--git-path", "claude-verify-history.jsonl"))
        runs = [json.loads(x) for x in hist.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["status"] for r in runs], ["PASS", "SKIP"])
        self.assertTrue(runs[1]["cached"])
        self.assertEqual(runs[1]["scope"], "full")  # integrate.py가 받아 주는 형태
        self.assertFalse(self._lock_path().exists())

    def test_stale_lock_is_taken_over(self):
        self.repo.write("src/m.py", GOOD + "# changed\n")
        self._lock_path().write_text(json.dumps({"pid": 1, "started": 0, "event": "manual"}), encoding="utf-8")
        r = self.assertStatus(self.repo.verify("--force"), "PASS", 0)
        self.assertTrue(any("stale" in w for w in r["warnings"]))
        self.assertFalse(self._lock_path().exists())

    def test_busy_lock_past_the_wait_limit_is_blocked(self):
        self.repo.write("src/m.py", GOOD + "# changed\n")
        self.repo.config(lock_wait_s=1)
        lock = self._lock_path()
        import time as _t
        lock.write_text(json.dumps({"pid": 1, "started": _t.time(), "event": "manual"}), encoding="utf-8")
        r = self.assertStatus(self.repo.hook("verify.py", "Stop"), "BLOCKED", 2)
        self.assertIn("another verify run", r["reason"])
        self.assertTrue(lock.exists())  # 남의 잠금은 지우지 않는다

    def test_preflight_failure_is_blocked(self):
        self.repo.config(preflight=[{"name": "tool", "command": ["{python}", "-c", "import sys; sys.exit(3)"]}])
        self.assertStatus(self.repo.verify("--force"), "BLOCKED", 2)

    def test_unknown_config_key_is_blocked(self):
        self.repo.config(tset_command=["x"])
        r = self.assertStatus(self.repo.verify("--force"), "BLOCKED", 2)
        self.assertIn("tset_command", r["reason"])

    def test_target_outside_git_is_blocked(self):
        outside = self.tmp / "not-git"
        outside.mkdir()
        proc = self.repo.run("verify.py", args=("--target", str(outside)))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("BLOCKED", stderr(proc))

    def test_unborn_repository_without_changes_skips(self):
        empty_tmp = self.tmp / "unborn-clean"
        empty_tmp.mkdir()
        unborn_repo = Repo.init_unborn(empty_tmp, self.template)
        proc = unborn_repo.hook("verify.py", "Stop")
        r = unborn_repo.assertStatus(proc, "SKIP", 0)
        self.assertIsNone(r["scope"])
        self.assertIsNone(r["commit"])
        self.assertEqual(r["branch"], "main")
        self.assertNotIn("Traceback", stderr(proc))

    def test_unborn_repository_with_passing_changes(self):
        empty_tmp = self.tmp / "unborn-pass"
        empty_tmp.mkdir()
        unborn_repo = Repo.init_unborn(empty_tmp, self.template)
        unborn_repo.write("src/m.py", GOOD)
        unborn_repo.write("tests/__init__.py", "")
        unborn_repo.write("tests/test_m.py", SAMPLE_TEST)
        proc = unborn_repo.hook("verify.py", "Stop")
        r = unborn_repo.assertStatus(proc, "PASS", 0)
        self.assertIsNone(r["commit"])
        self.assertEqual(r["branch"], "main")
        self.assertIn("src/m.py", r["uncommitted_changes"])
        self.assertEqual(r["committed_changes"], [])
        self.assertNotIn("Traceback", stderr(proc))

    def test_unborn_repository_with_failing_changes_respects_loop_guard(self):
        empty_tmp = self.tmp / "unborn-fail"
        empty_tmp.mkdir()
        unborn_repo = Repo.init_unborn(empty_tmp, self.template)
        unborn_repo.write("src/m.py", BAD)
        unborn_repo.write("tests/__init__.py", "")
        unborn_repo.write("tests/test_m.py", SAMPLE_TEST)
        proc = unborn_repo.hook("verify.py", "Stop", stop_hook_active=True)
        r = unborn_repo.assertStatus(proc, "FAIL", 1)
        self.assertTrue(r["loop_guard_applied"])
        self.assertNotIn("verify.py internal error", stderr(proc))
        self.assertNotIn("verify.py internal error", r["reason"])

    def test_unborn_repository_without_git_identity_runs_tests(self):
        empty_tmp = self.tmp / "unborn-noid"
        empty_tmp.mkdir()
        unborn_repo = Repo.init_unborn(empty_tmp, self.template, configure_user=False)
        unborn_repo.write("src/m.py", GOOD)
        unborn_repo.write("tests/__init__.py", "")
        unborn_repo.write("tests/test_m.py", SAMPLE_TEST)
        proc = unborn_repo.hook("verify.py", "Stop")
        r = unborn_repo.assertStatus(proc, "PASS", 0)
        self.assertEqual(r["status"], "PASS")
        self.assertNotIn("Traceback", stderr(proc))

    def test_invalid_head_is_actionably_blocked(self):
        (self.repo.path / ".git/HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        ref = self.repo.path / ".git/refs/heads/main"
        ref.write_text("0" * 40 + "\n", encoding="utf-8")
        proc = self.repo.hook("verify.py", "Stop")
        r = self.assertStatus(proc, "BLOCKED", 2)
        self.assertIn("git", r["reason"].lower())
        self.assertNotIn("internal error", r["reason"])
        self.assertNotIn("initial commit", r["reason"].lower())
        self.assertNotIn("Traceback", stderr(proc))

    def commit(self, text: str, message: str) -> None:
        self.repo.write("src/m.py", text)
        self.repo.git("commit", "-qam", message)

    def state(self) -> dict:
        import json
        from pathlib import Path
        path = self.repo.git("rev-parse", "--path-format=absolute", "--git-path", "claude-verify-state.json")
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def test_commit_on_main_after_pass_is_tested(self):
        # 회귀: main에서 직접 일하고 응답 전에 커밋하면 Stop Hook이 항상 "관련 변경 없음" SKIP이었다
        self.assertStatus(self.repo.verify("--force"), "PASS", 0)
        self.assertEqual(self.state()["last_pass_head"], self.repo.git("rev-parse", "HEAD"))
        self.assertStatus(self.repo.hook("verify.py", "Stop"), "SKIP", 0)
        self.commit(GOOD + "# changed\n", "change")
        r = self.assertStatus(self.repo.hook("verify.py", "Stop"), "PASS", 0)
        self.assertEqual((r["committed_changes"], r["scope"]), (["src/m.py"], "full"))

    def test_failing_commit_on_main_fails_and_keeps_last_pass(self):
        self.assertStatus(self.repo.verify("--force"), "PASS", 0)
        good_head = self.repo.git("rev-parse", "HEAD")
        self.commit(BAD, "broken")
        self.assertStatus(self.repo.hook("verify.py", "Stop"), "FAIL", 2)
        self.assertEqual(self.state()["last_pass_head"], good_head)
        self.commit(GOOD + "# fixed\n", "fix")
        self.assertStatus(self.repo.hook("verify.py", "Stop"), "PASS", 0)
        self.assertEqual(self.state()["last_pass_head"], self.repo.git("rev-parse", "HEAD"))

    def test_vanished_last_pass_head_is_ignored(self):
        self.commit(GOOD + "# temp\n", "temp")
        self.assertStatus(self.repo.verify("--force"), "PASS", 0)
        self.repo.git("reset", "-q", "--hard", "HEAD~1")
        self.repo.git("reflog", "expire", "--expire=now", "--all")
        self.repo.git("gc", "-q", "--prune=now")
        self.assertStatus(self.repo.hook("verify.py", "Stop"), "SKIP", 0)

    def test_same_size_same_mtime_edit_is_not_hidden_by_stale_pyc(self):
        # 회귀: 크기·수정 시각이 같은 편집은 이전 .pyc가 재사용되어 깨진 코드로도 PASS가 났다
        import os
        same_size_bad = GOOD.replace("a + b", "a - b")
        self.assertEqual(len(same_size_bad), len(GOOD))
        path = self.repo.path / "src/m.py"
        self.repo.write("src/m.py", GOOD + "# x\n")
        self.assertStatus(self.repo.verify(), "PASS", 0)
        st = path.stat()
        self.repo.write("src/m.py", same_size_bad + "# x\n")
        os.utime(path, (st.st_atime, st.st_mtime))
        self.assertStatus(self.repo.verify(), "FAIL", 2)

    def test_non_ascii_path_committed_on_branch_is_tested(self):
        # 회귀: git이 한글 경로를 "src/\355..." 로 감싸 출력해 관련 변경으로 인식하지 못했다
        self.repo.git("switch", "-qc", "feat")
        self.repo.write("src/한글.py", "X = 1\n")
        self.repo.git("add", "-A")
        self.repo.git("commit", "-qm", "korean")
        r = self.assertStatus(self.repo.verify(), "PASS", 0)
        self.assertEqual(r["committed_changes"], ["src/한글.py"])

    def test_moving_file_out_of_relevant_path_is_tested(self):
        # 회귀: 이름 변경은 새 경로만 보여 src/에서 빠져나간 파일을 놓쳤다
        self.repo.write("src/extra.py", "X = 1\n")
        self.repo.git("add", "-A")
        self.repo.git("commit", "-qm", "extra")
        self.repo.git("switch", "-qc", "feat")
        (self.repo.path / "docs").mkdir()
        self.repo.git("mv", "src/extra.py", "docs/extra.txt")
        self.assertIn("src/extra.py", self.assertStatus(self.repo.verify(), "PASS", 0)["uncommitted_changes"])
        self.repo.git("commit", "-qm", "move")
        self.assertIn("src/extra.py", self.assertStatus(self.repo.verify("--force"), "PASS", 0)["committed_changes"])

    def test_subagent_in_main_checkout_warns(self):
        self.repo.write("src/m.py", GOOD + "# changed\n")
        proc = self.repo.hook("verify.py", "SubagentStop", agent_type="implementer")
        r = self.assertStatus(proc, "PASS", 0)
        self.assertFalse(r["linked_worktree"])
        self.assertTrue(r["warnings"])

    def test_subagent_in_linked_worktree(self):
        wt = self.tmp / "wt"
        self.repo.git("worktree", "add", "-q", "-b", "feat", str(wt))
        (wt / "src/m.py").write_text(GOOD + "# changed\n", encoding="utf-8")
        self.repo.git("commit", "-qam", "change", cwd=wt)
        proc = self.repo.hook("verify.py", "SubagentStop", cwd=wt, agent_type="implementer")
        r = self.assertStatus(proc, "PASS", 0, cwd=wt)
        self.assertTrue(r["linked_worktree"])
        self.assertEqual((r["branch"], r["warnings"]), ("feat", []))
