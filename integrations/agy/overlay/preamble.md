# AsterBraid agy 실험판 대응표 (먼저 읽는다)

이 파일은 AsterBraid agy 실험판(native-agy) overlay다. 아래 "원본 본문"은 Claude Code용으로 쓴 문서라서 그대로 따르지 말고 이 대응표대로 바꿔 읽는다. 대응표와 원본 본문이 다르면 대응표가 우선이다.

- 이 문서에서 `AB`는 `uv run --no-project --offline python .agents/asterbraid/ab.py`다.
- Core 명령: 원본의 `sched`(= `uv run --no-project --offline python .claude/hooks/sched.py`), `integrate.py`, `verify.py`는 각각 `AB sched …`, `AB integrate …`, `AB verify …`로 바꿔 실행한다. `.claude/hooks/`의 Core를 직접 실행하면 거부된다.
- worktree에서 실행하라는 명령(`submit`·`sync`·`notes-dir` 등)은 `AB --cwd "<worktree 절대 경로>" sched …`로 실행한다. 명령은 저장소 루트에서 실행하고, `&&`·`;`로 잇지 않고 한 줄에 하나씩 실행한다.
- 공통 규칙 `CLAUDE.md`는 agy가 자동으로 읽지 않는다. 세션을 시작하면 저장소 루트의 CLAUDE.md를 읽는다. 그 안의 `@.claude/asterbraid.md` 줄은 `.agents/rules/asterbraid.md`가 대신한다.
- 스킬을 부르라는 곳(`asterbraid-procedures` 등)에서는 `.claude/skills/<이름>/SKILL.md를 읽고 따른다`.
- `Agent`·`Agent(...)`는 agy 서브에이전트 호출로 바꾼다. 서브에이전트의 workspace는 inherit로 두고 model은 지정하지 않는다. `SendMessage`는 같은 서브에이전트에 후속 지시를 주는 것이다(못 하면 새 서브에이전트가 `sync`부터 시작한다). `TaskStop`은 서브에이전트를 멈추는 것, `AskUserQuestion`은 대화로 사용자에게 묻는 것이다. `isolation: worktree`는 manager가 `AB worktree ensure ID`로 만든 worktree 경로를 쓰는 것이다.
- `/asterbraid` 관제 화면·Mod는 agy에 없다. 상태는 `AB sched status`로 본다.
- Stop·SubagentStop Hook이 테스트한다는 문장은 agy에 맞지 않는다. agy에서는 훅이 테스트하지 않으니 제출 전에 직접 `AB verify --target "<worktree 절대 경로>" --force`를 실행한다.
- 사용자 확인이 필요한 명령(`owner acquire`·`owner release`·`owner token`, `caller-check`, `user-session open`, `HOLD-`로 시작하는 결정의 답)은 에이전트가 실행하지 않는다. 사용자에게 별도 터미널에서 칠 명령을 그대로 보여 준다.
- Core가 소유자·토큰·사용자 확인 때문에 거부하면(E-OWN·E-MGR·E-USR) 우회하지 않는다. 거부 사유를 사용자에게 알린다.
- 환경 변수 값(토큰)을 출력하거나 파일·문서에 쓰지 않는다. 세션 값도 같다.
- `.agents/와 .claude/를 수정하지 않는다`. `.git/`과 `.asterbraid-tmp/_agy/`도 고치지 않는다.
- 계정 오류(403, service disabled, 할당량, 인증)가 나면 재시도하지 않고 멈춘다. 사용자에게 오류 종류만 알린다.
- agy를 다시 실행하지 않는다. `ab-agy`도 다시 실행하지 않는다(중첩 세션·헤드리스 실행 금지).
