# M1-CLOSE 실행 순서 요약(경로는 임시 폴더, 홈은 %USERPROFILE%로 가림)
git worktree add --detach "$TMP/m1close-wt"  b98dd55   # full 계층용 읽기 전용 사본
git worktree add --detach "$TMP/m1close-wt2" b98dd55   # 3.8·smoke용 사본
export ASTERBRAID_MOD_CLAUDE=%LOCALAPPDATA%/asterbraid-tools/claude-code-2.1.331/node_modules/.bin/claude.cmd VERIFY_TIMEOUT=900
(cd wt)  timeout 7200 uv run --no-project --offline python tests/run_all.py --tier full
(cd wt2) uv run --no-project --offline --python 3.8 python tests/legacy_mirror.py --set core
(cd wt2) uv run --no-project --offline --python 3.8 python tests/legacy_mirror.py --set legacy --expect 218
# smoke: 임시 Git 저장소(main→integration)에 wt2/asterbraid/asterbraid.py install --yes, 커밋 후
(cd smoke) "$ASTERBRAID_MOD_CLAUDE" -p "<sched status 실행 후 한 문장 보고, 파일 변경 금지>" --max-turns 5 --output-format stream-json --verbose --include-hook-events
git worktree remove --force wt wt2; rm -rf smoke
