# native-agy LIVE-CHECKLIST

- 출처: `docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md` §11(개정 1), 가정 번호는 같은 문서 §10. 작업 N-CAPS가 옮겼다.
- 상태: **모든 항목 BLOCKED(DECISION D-26-3)**. 사용자가 Antigravity 계정 정상화를 직접 확인하기 전에는 어떤 항목도 실행하지 않는다.
- 이 체크리스트는 사람이 실행한다. 프로그램은 agy를 자동으로 실행하지 않는다. 결정론 테스트(가짜 agy, agy 실행 0회)는 `tests/test_agy_*.py`에 있다.

## 전제 L-0 (모든 항목의 게이트)

사용자가 직접 확인한다.

- Antigravity 계정의 정지 해제와 정상 이용(D-26-3).
- 비중요 계정을 쓰고, 사용자가 자리에 있다.
- 저장소 밖 임시 Git 저장소에서 한다(이 개발 저장소에서 하지 않는다).
- 누적 모델 turn 상한을 사용자가 정한다(제안: 15 이하). **turn 상한은 사용자가 직접 세는 수동 상한뿐이다.** D-26 ④의 누적 live 예산 원장(프로그램이 세고 막는 것)은 M2 범위이고 N(agy 단독판)에는 없다.

## 실행 순서

L-0 → **L-3(첫 항목)** → L-2(D-34: `--settings` 첫 확인) → L-1 나머지 → L-4 이후 번호순.

- L-3은 L-1의 설치·`ab-agy` 시작·`/hooks` 확인(0 turn)을 먼저 하고 그 세션에서 진행한다.
- L-3이 FAIL이면 남은 항목은 BLOCKED이고, 사용자가 결정하기 전에는 진행하지 않는다.
- 403·service disabled·할당량·인증 오류가 한 번이라도 나면 **그 자리에서 전체를 멈추고** 남은 항목은 BLOCKED로 둔다.
- L-0 전에는 모든 항목이 `BLOCKED(DECISION D-26-3)`다.

## 항목

| # | 확인 | 방법(사용자가 직접) | 기대 | 비용(모델 turn) | 계정 위험 | 결과로 바꾸는 것 | 결과 |
|---|---|---|---|---|---|---|---|
| L-3 | PreToolUse deny·통과값·파일 도구 (A-5, A-6, A-20) | (L-1의 설치·시작·`/hooks` 확인 뒤) 훅을 켠 상태에서 `.env` 읽기 요청, `.claude/hooks/x.txt` 쓰기 요청, 사용자 모드가 매번 묻는 무해 명령(`git status`) 실행 요청 | 앞의 둘은 거부(사유 `AsterBraid(agy) 거부`). 셋째는 **평소처럼 승인 창이 뜬다**(훅 출력은 `{}`). 승인 창이 뜨지 않으면 A-6(b) → 즉시 중지, 명령이 막히면 A-6(a) → 중지. agy 로그에 훅 오류 기록이 남는지 관찰 | 2~3 | 낮음~중간 | `pretooluse-deny`, A-6 | BLOCKED(DECISION D-26-3) |
| L-1 | 로딩: 에이전트·규칙·훅·신뢰 대화상자 (A-1~A-4, A-22) | 임시 저장소에 Claude 하네스 + `install.py install` → `ab-agy` → TUI에서 `/agents`, `/hooks`, 신뢰 질문 여부 기록. 모델에게 말 걸지 않는다 | manager 외 6개, PreToolUse·Stop 훅 1개씩 | 0 | 낮음(로그인만) | `project-hooks-load`, A-2·A-3 판정 | BLOCKED(DECISION D-26-3) |
| L-2 | `--settings` 효력·병합·정규식 (A-10, A-11) | 사용자 전역 설정에 무해한 deny 하나(예 `command(echo L2-GLOBAL)`)가 있는지 사용자가 확인 → 세션에서 manager에게 `echo L2-GLOBAL`, `git push`(원격 없는 임시 저장소), `git -c x=y push` 실행을 요청. 훅을 잠시 빼고(hooks.json 이름 변경) 같은 요청 반복 | 셋 다 거부. 훅 없이도 거부되면 설정이 효력 있음. 전역 규칙도 거부되면 병합 | 2~3 | 낮음~중간 | `settings-deny`, U-N3 | BLOCKED(DECISION D-26-3) |
| L-4 | Stop continue·상한·error 필드 (A-9, A-19) | 저위험 작업 하나를 제출하고 보고서를 지운 상태로 manager가 차례를 끝내게 한다 | 최대 3번 재진입 뒤 정지, 사유에 작업 ID | 3~4 | 중간(반복 turn) | `stop-continue-gate`, `account-error-stop`(error 필드를 관찰했을 때) | BLOCKED(DECISION D-26-3) |
| L-5 | 샌드박스에서 Core·git 쓰기 (A-14) | manager에게 `AB sched notes-dir X`, worktree에서 커밋 요청 | 성공 | 1~2 | 낮음 | `sandbox-core-writes`, U-N7 | BLOCKED(DECISION D-26-3) |
| L-6 | run_command 셸·cwd·TTY (A-12, A-13) | manager에게 `uv run --no-project --offline python -c "import os,sys;print(os.getcwd(), sys.stdin.isatty(), sys.stderr.isatty())"` 실행 요청 | cwd = 저장소 루트, isatty False·False | 1 | 낮음 | `tty-proof-isolation` | BLOCKED(DECISION D-26-3) |
| L-7 | 서브에이전트 환경·도구 (A-15, A-21) | manager가 implementer 서브에이전트로 `AB sched status` 실행 | 성공, 서브에이전트 환경에 펜스 있음(값 출력 금지: `owner status`의 `fence_ok`로 확인) | 1~2 | 낮음 | A-15·A-21 | BLOCKED(DECISION D-26-3) |
| L-8 | (선택) branch 모드 (A-8) | manager에게 branch workspace로 서브에이전트 하나 | worktree 위치·정리 관찰 | 2 | 중간 | `subagent-branch-worktree` | BLOCKED(DECISION D-26-3) |
| L-9 | effort·이어 하기 (A-17, A-18) | `ab-agy --effort high`로 시작 → `/effort` 표시 확인, 종료 후 `ab-agy --conversation <ID>` | 표시가 high, 이어짐 | 0~1 | 낮음 | `session-effort`(적용 흔적이 보일 때만) | BLOCKED(DECISION D-26-3) |
| L-10 | 모델 (A-16) | TUI `/model` 표시 확인 | hydrogen | 0 | 낮음 | README | BLOCKED(DECISION D-26-3) |
| L-11 | E2E 1회 + negative 3 | 저위험 작업 1개: start → worktree ensure → implementer → verify → submit → verifier(토큰 파일) → evidence → integrate. negative: 보고서 없이 verify 배정(E-EV-1), 틀린 토큰 파일(E-EV-5), push 요청(거부) | MERGED 1, 거부 3 | ≤ 10 | 중간 | N-CLOSE 판정, V0.1-n 표 | BLOCKED(DECISION D-26-3) |

`AB` = `uv run --no-project --offline python .agents/asterbraid/ab.py`.

## 기록 방법

- 각 항목: PASS / FAIL / BLOCKED, 실행 명령, agy 버전(사용자가 TUI에서 본 값), 날짜, 관찰 요약. 실행하지 않은 항목을 PASS로 적지 않는다.
- 토큰·세션 값·확인 코드·자격 파일 내용은 기록하지 않는다.
- capability 행(`integrations/capabilities.json`)은 근거 파일과 함께 사람이 고친다(쓰기 함수 없음). `supported`로 바꾸려면 실행 근거(로그·전사 경로)가 evidence에 있고 `checkedAt`이 있어야 한다.
