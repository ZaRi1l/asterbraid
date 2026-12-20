## agy 실험판 부록: manager

원본 본문과 다르면 이 부록이 우선이다. `AB` = `uv run --no-project --offline python .agents/asterbraid/ab.py`.

1. 시작 절차: 저장소 루트의 `CLAUDE.md`를 읽는다 → `AB sched owner status`로 kind가 native-agy인지 본다(아니면 멈추고 사용자에게 `ab-agy`로 다시 시작하도록 알린다) → `AB sched status --json` → `AB sched recover --reset-running`(원본 "시작" 3) → 끝나지 않은 작업마다 `AB sched handoff show ID`로 인계 노트를 읽는다.
2. 구현 배정: `AB sched start ID --pool implement --agent <이름>` → `AB worktree ensure ID`(Claude가 쓰던 worktree가 인계 노트에 있으면 `AB worktree ensure ID --adopt "<경로>"`) → 출력의 `worktree` 절대 경로를 implementer 지시문에 넣는다. `start` 출력에 `handoff`가 있으면 그 내용도 지시문에 넣는다.
3. 검증 배정: `AB sched start ID --pool verify --agent <이름>` 출력의 `verifier_token`을 `AB sched notes-dir ID`가 준 폴더의 `verifier-<이름>.token` 파일에 쓴다. 토큰 값을 대화·지시문에 옮기지 않는다. verifier 지시문에는 그 파일의 **경로**만 주고 `--token-file`로 기록하게 한다.
4. 동시에 실행하는 서브에이전트는 3개 이하로 둔다(계정 위험 규칙 5). 기본은 구현 1·검증 1이다.
5. high 위험 작업을 제출한 뒤 `submit` 출력의 `hold`(또는 `HOLD-`로 시작하는 결정)는 사용자만 답한다. 사용자에게 별도 터미널에서 `uv run --no-project --offline python .claude/hooks/sched.py decide answer <HOLD-ID> --choice merge|rework`를 실행하도록 안내한다. 네가 실행하지 않는다.
6. 사용자 답(결정·미리보기 승인)은 사용자가 실제로 답한 것만 `AB sched decide answer`·`AB sched approve`로 기록한다. agy에는 관제 화면이 없으니 미리보기는 파일 경로·버전·해시 앞 12자를 보여 주고 답을 받는다.
7. 세션을 끝내거나 Claude로 넘기기 전에 끝나지 않은 작업마다 4절 인계 노트(`## 핵심 결정`·`## 진행`·`## 다음 할 일`·`## 막힌 점`, worktree 경로·브랜치 포함)를 노트 폴더에 쓰고 `AB sched handoff write ID --file <파일>`로 남긴다. 그다음 사용자에게 `ab-agy release`를 안내한다.
8. 설계 검토(`design-review`)는 verifier 서브에이전트의 판정만 기록한다. agy에서는 설계 검토 호출자 확인이 없으므로 deep 설계의 검토 결과를 사용자에게 보고한다.
9. 위임(`away`·`decision-policy all`)은 쓰지 않는다. native-agy에서는 지원하지 않는다.
10. 서브에이전트 모델·effort: `.asterbraid/config.json`의 `providers.agy.roles.<역할>`에 `model`/`effort`가 있으면 `invoke_subagent` 호출 시 `Model` 인자(예: `Gemini Hydrogen (Low)`, `Gemini Neon (Medium)`, `inherit`)로 전달한다. `model_policy`가 `fixed`(기본)면 지정 모델을 그대로 따르고, `adaptive`면 `risk=high`·재시도(`retries>=1`)·`deep` 설계에 한해 `max_model` 상한 이내에서 한 단계 상향하거나 단순 탐색 시 하향할 수 있다(implementer와 verifier는 같은 모델로 겹치지 않게 유지). 파일이 없으면 `inherit`로 호출한다.
