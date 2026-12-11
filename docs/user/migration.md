# 기존 AsterBraid에서 넘어오기 (V0.1)

대상: 원본 템플릿(`harness-templates`의 `asterbraid/`, 커밋 `eb5532f` 계열)을 이미 설치해 쓰던 프로젝트.
근거: 이 문서의 "시험 결과"는 `docs/asterbraid/research/v01-gate/migration/`의 스크립트(`migration_check.py`)와 로그(`migration-run.log`)로 **실제 실행한 것**이다. 실행하지 않은 것은 [미확인]으로 적었다.
표기: [확인] 실행·로그로 봄 / [미확인] 실행하지 않음 / [분석] 코드·문서 기준 추론.

## 1. 요약

- 방법은 기존 `asterbraid.py update`와 같다. 새 템플릿(이 저장소의 `asterbraid/`)로 실행한다.
- 진행 중이던 작업·결정·worktree는 `.git/claude-auto/state.json`에 그대로 남는다 [확인].
- 새 기능(owner·enforced 등)은 기본으로 꺼져 있고 legacy 동작이 유지된다 [확인: `owner status` = `legacy-claude`, `enforced: false`].
- **주의 1개가 크다**: 새 `sched.py`가 상태를 한 번이라도 쓰면(엔진 3) 옛 `sched.py`(엔진 2)는 그 상태를 거부한다. 그 뒤에 `rollback`하면 하네스 파일은 돌아가지만 **옛 sched가 상태를 읽지 못한다**(§6).

## 2. 업데이트 방법 (a)

1. 새 템플릿을 받는다. manager가 일하는 중이면 먼저 새 배정을 멈추고(`sched pause`) 실행 중인 에이전트가 끝나길 기다린다.
2. 프로젝트 점검(읽기 전용): `uv run --no-project python <AsterBraid 저장소>\asterbraid\asterbraid.py check <프로젝트>`. 옛 하네스면 `템플릿과 다르다` 목록이 나오고 종료 코드 1이다 [확인].
3. 적용: `… asterbraid.py update <프로젝트> [--yes]`. 바꿀 목록을 보여 주고 묻는다.
4. 통합 브랜치에 커밋(`git add .claude CLAUDE.md .gitignore` → `git commit -m "chore: asterbraid update"`). 새 manager 세션을 연다. `sched resume`.
5. `check`가 `하네스 설치 상태 정상`이면 끝 [확인].

lock·사용자 수정 파일 [분석, `asterbraid/README.md` "업데이트"·`asterbraid.py` 머리말]:
- `.claude/asterbraid.lock.json`에 설치한 파일의 해시가 있고, update는 **직접 고치지 않은 하네스 파일만** 바꾼다. 직접 고친 하네스 파일은 덮지 않고 알린다(`--replace`를 줄 때만 백업 후 바꾼다).
- `verify.config.json`·`auto.config.json`·`CLAUDE.md`·`settings.json`의 기존 값은 건드리지 않는다(settings는 하네스 권한·Hook만 합친다).
- 바꾸기 전 원본이 `.claude/asterbraid.backup/<시각>/`에 남는다(최근 3개).
- [확인] 이 시험에서는 수정하지 않은 설치본을 update했다. 목록에 프로젝트 설정 파일은 없었다. **사용자가 하네스 파일을 고친 경우의 동작은 이번에 실행하지 않았다**(원본 테스트 `TestInstaller`가 다룬다 — M1-CLOSE legacy 218 PASS [확인], 이 시험에서는 [미확인]).

## 3. 진행 중이던 작업 이어가기 (b)

시험 시나리오(원본 eb5532f로 설치 → 작업 3개·결정 1개·구현 배정·worktree 제출 → update → 이어서 진행)와 결과는 §7 표. 요점:
- update 전후 `status`에서 작업(T-A VERIFYING, T-B·T-C READY)과 결정(D-1 OPEN)이 같다 [확인]. `state.json`의 최상위 키도 늘거나 줄지 않았다 [확인].
- 열린 결정에 묶인 작업은 update 뒤에도 시작이 거부된다(`사용자 결정 대기`) [확인].
- update 뒤 같은 상태에서 이어서 `resume` → verifier 배정 → `evidence PASS` → `READY_TO_MERGE`, 결정 답, 다른 작업 시작, 우선순위, 취소가 모두 됐다 [확인].
- 제출된 worktree의 커밋은 그대로다(같은 SHA에 대한 증거가 받아졌다) [확인].
- worktree 안의 하네스는 `sched sync`로 새 하네스를 받기 전까지 옛 것이다. 옛 sched가 새 상태를 거부하는 메시지는 §6에서 실제로 본 것과 같은 문구다 [분석 + 확인(rollback 뒤 메시지)].
- [미확인] 통합(`integrate.py`)을 update 뒤에 실제로 돌려 `MERGED`까지 가는지는 무거운 전체 시험이 필요해 하지 않았다.

## 4. 새 기능은 꺼져 있다 (c)

- 새 프로젝트처럼 update된 프로젝트의 `sched owner status`: `kind: legacy-claude`, `enforced: false`, `caller_check: auto`, `manager_token: false` [확인].
- 따라서 owner·펜스·verifier 토큰·publish 재검사 같은 **enforced 전용 강화는 켜기 전에는 적용되지 않는다** [분석: M1 설계, `docs/asterbraid/design/2026-12-10-1606-M1-CORE-DESIGN.md`와 M1-CLOSE의 `…legacy_unchanged` 테스트]. 켜는 것은 터미널에서 확인 코드를 입력하는 `owner acquire` 계열이며 이 시험에서는 실행하지 않았다 [미확인].
- 기존 CLI·JSON 출력 호환은 원본 218개 + core 117개 테스트로 확인된 범위다(M1-CLOSE).

## 5. 무엇이 달라지나 (d)

[확인] update가 바꾼 파일(시험 로그): `.claude/hooks/finalize.py`, `integrate.py`, `model_config.py`, `sched.py`, `sched_rules.py`, `sched_store.py`, `.claude/skills/asterbraid-dashboard/`의 `hooks/model-policy.ts`·`hooks/register.tsx`·`README.md`·`tests/dashboard.test.tsx` 수정, `tests/effort.test.tsx` 추가, `.claude/asterbraid.lock.json`.
[확인] 상태 엔진이 2에서 3으로 올라간다(옛 sched가 새 상태를 거부하는 근거).
[분석] 내용은 M1 문서 기준: 역할별 effort 저장·표시(모델 탭), owner·호출자 확인·인계 노트(enforced일 때), 검증 증거·publish 강화(enforced일 때), finalize 사용자 확인. 기본(legacy) 동작은 유지한다.

## 6. 되돌리기 (e)와 주의 (f)

되돌리기: `… asterbraid.py rollback <프로젝트> [--yes]` — 직전 install·update를 되돌린다. `.claude/asterbraid.backup/`의 최근 백업이 대상이다.
- [확인] update 직후(새 sched가 상태를 쓰기 전) rollback → 옛 `sched status`가 정상 동작하고 작업·결정이 그대로(`T-A VERIFYING`, `D-1` 대기). 그 뒤 update를 다시 해도 된다.
- [확인] 새 sched로 상태를 바꾼 **뒤**(resume·evidence·결정 답 등) rollback → 하네스 파일은 원본과 같아지고 원본 `check`도 정상이지만, 옛 `sched status`는 `이 sched.py(엔진 2)는 상태를 쓴 sched(엔진 3)보다 옛것이다`로 **거부**한다. `state.json`의 작업·결정 값은 JSON을 직접 읽어 그대로임을 확인했다. 다시 `update`하면 새 엔진으로 이어서 쓸 수 있을 것이다 [분석, 이 순서는 실행하지 않음]. 즉 **새 엔진을 쓰기 시작한 뒤에는 옛 버전으로 돌아가기 어렵다.** 되돌릴 계획이 있다면 새 sched로 상태를 바꾸기 전에 결정한다. [제안] update 전에 `.git/claude-auto/state.json`을 복사해 둔다(이 복사·복원은 시험하지 않았다 [미확인]).
- 진행 중 worktree·VERIFYING 작업이 있을 때: manager 일시 중지 → 실행 중인 에이전트 종료 → update → 커밋 → 각 작업 worktree에서 `sched sync`. 새 하네스와 옛 하네스가 섞인 채 에이전트가 도는 것은 피한다(`asterbraid/README.md` 업데이트 절차).
- Paseo·agy·웹 관제는 별도 설치다(`docs/user/v0.1-release-notes.md` §2). 이 문서의 시험은 Claude legacy 하네스 update만 다뤘다.

## 7. 시험 결과 (임시 Git 저장소, 경로에 공백·한글 포함, Windows)

환경: uv 0.12.0, git 2.55.0.windows.2, 원본 `eb5532f`(원본 저장소는 `git archive`로 읽기만 함, 변경 없음), 새 템플릿 = 이 저장소 `asterbraid/`(통합 브랜치 a4291f2 기준). 실행: `uv run --no-project --offline python docs/asterbraid/research/v01-gate/migration/migration_check.py <원본 저장소> asterbraid <로그>`. 무거운 테스트는 돌리지 않았다.

| # | 단계 | 결과 |
|---|---|---|
| 1 | 원본 eb5532f 템플릿을 복사해 임시 저장소에 install | PASS (34개 파일 추가) |
| 2 | sched로 작업 3개(의존 1개)·결정 1개·구현 배정·worktree 커밋·verify·submit | PASS (T-A VERIFYING, D-1 OPEN) |
| 3 | 새 템플릿 `check`(update 전) | PASS(예상대로 종료 1, 템플릿과 다른 파일 10개 + 없는 파일 1개) |
| 4 | 새 템플릿으로 `update --yes` 후 `check` | PASS (파일 11개 갱신/추가, 종료 0, 정상) |
| 5 | update 뒤 `status`: 작업·결정 보존, state 최상위 키 불변 | PASS |
| 6 | `owner status`: legacy-claude·enforced false | PASS |
| 7 | 열린 결정에 묶인 작업 시작 거부 | PASS (`사용자 결정 대기`) |
| 8 | 이어서: resume → verify 배정 → evidence PASS → READY_TO_MERGE, 결정 답, 새 작업 시작, 우선순위, 취소 | PASS |
| 9 | update 직후 rollback → 옛 sched status 정상, 작업·결정 동일 → 다시 update | PASS |
| 10 | 새 sched로 상태 변경 후 rollback: 하네스 파일 원본 동일, 원본 `check` 정상 | PASS |
| 11 | 10 이후 옛 `sched status` | **제한(의도된 거부, 설계 문서화됨)**: 엔진 2 < 3 거부, 상태 값은 JSON으로 보존 확인 |
| 12 | 사용자가 고친 하네스 파일이 있는 update | [미확인] (이번에 실행하지 않음) |
| 13 | update 뒤 `integrate.py`로 실제 병합 | [미확인] |
| 14 | update 뒤 worktree 안 옛 sched의 거부 문구, `sched sync` | [미확인] |
| 15 | enforced 켜기(`owner acquire`, 확인 코드) | [미확인] (TTY 필요) |

시험에 쓴 임시 폴더는 스크립트가 끝에서 지웠다(`temp removed: True`). 개발 저장소의 `.git/claude-auto`와 원본 템플릿 저장소는 건드리지 않았다.
