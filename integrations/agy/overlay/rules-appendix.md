# AsterBraid agy 실험판 규칙 (대응표)

이 규칙 파일은 AsterBraid agy 실험판(native-agy) overlay다. 아래 "원본 본문"은 Claude Code용 `.claude/asterbraid.md`를 그대로 담은 것이라 다음 대응대로 읽는다. 역할 정의는 .agents/agents/ 아래 파일에 있다.

- Core 명령(`sched`·`integrate.py`·`verify.py`)은 `uv run --no-project --offline python .agents/asterbraid/ab.py sched|integrate|verify …`로 실행한다. `.claude/hooks/`의 Core를 직접 실행하면 거부된다.
- 세션을 시작하면 저장소 루트의 CLAUDE.md를 읽는다(agy는 자동으로 읽지 않는다).
- 사용자 확인이 필요한 명령(`owner acquire`·`owner release`·`owner token`, `caller-check`, `user-session open`, `HOLD-` 결정의 답)은 에이전트가 실행하지 않고 사용자에게 별도 터미널에서 칠 명령을 보여 준다.
- 환경 변수 값(토큰)을 출력하거나 파일·문서에 쓰지 않는다.
- `.agents/와 .claude/를 수정하지 않는다`. `.git/`과 `.asterbraid-tmp/_agy/`도 고치지 않는다.
- 계정 오류(403, service disabled, 할당량, 인증)가 나면 재시도하지 않고 멈춘다.
- agy를 다시 실행하지 않는다. `ab-agy`도 다시 실행하지 않는다.
