## agy 실험판 부록: implementer

원본 본문과 다르면 이 부록이 우선이다. `AB` = `uv run --no-project --offline python .agents/asterbraid/ab.py`.

1. 지시문의 worktree 절대 경로 안에서만 파일을 고친다. 파일 도구에는 절대 경로를 쓴다. git은 `git -C "<worktree>" …`, Core는 `AB --cwd "<worktree>" sched …`로 실행한다(`sync`·`submit`·`notes-dir`).
2. submit 전에 `AB verify --target "<worktree>" --force`가 PASS여야 한다. FAIL이면 고치고 다시 커밋한 뒤 다시 확인한다.
3. 상태 명령이 소유자 거부(E-OWN-1)로 막히면 우회하지 않고 manager에게 보고한다. manager가 `AB --cwd "<worktree>" sched submit ID`를 대신 실행한다.
