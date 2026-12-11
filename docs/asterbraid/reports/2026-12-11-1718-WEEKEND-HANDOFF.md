# 주말 인계 보고 (2026-12-11 금)

- 작성: 2026-12-11 17:18, manager
- 출처: 오늘 세션(사용자 수동 테스트 결과·작업 상태), `research/2026-12-11-1609-AGY-DOCS2.md`
- 관련 작업: N-AGYFIX2, SETUP-WIZARD, WEB-LAUNCH, M2-LIVE

## 0. 퇴근 뒤 진행 결과 (19:15, manager)
- [확인] SETUP-WIZARD 통합: 879fd5b (전체 테스트 594 PASS, verifier 1/1).
- [확인] N-AGYFIX2 통합: 0d6f8f5 (0307b9b, 전체 테스트 597 PASS, verifier 2/2 PASS, live 결과 문서·capabilities 3개 supported 반영).
- README에 설치 마법사 절 추가.
- 푸시: `integration`과 `main`(fast-forward, `integration:main`). 결과는 이 줄 아래 '푸시 결과'에 적는다.
- 푸시 결과: [확인] 미실행. 18:25·19:16 두 번 모두 권한 분류기가 거부("Stage 2 classifier error"). 규칙대로 우회하지 않고 멈춤. 사용자가 실행: `git push origin integration`, `git push origin integration:main`(origin/main은 integration의 조상 — fast-forward 확인됨 19:16).
- 남은 일: N-DESIGN 설계 문서 개정(`tools` 허용·no-match allow·hooks.json 레이아웃), run_command 폴백 강화(verifier 메모), Stop 훅 실제 실행 live 확인, `--settings` 효력·L-2/L-4~L-8/L-11, W-2, v0.1.1 태그 여부(사용자).
- 되돌릴 것(사용자): `git update-index --no-skip-worktree .claude/settings.json` 후 `git checkout -- .claude/settings.json`(푸시 deny 복구).

## 1. 상태 요약
| 항목 | 상태 | 위치 |
|---|---|---|
| v0.1.0 | [확인] 태그·푸시 완료(0fc7b8e). main 병합은 수동 테스트 뒤 사용자가 | tag `v0.1.0` |
| WEB-LAUNCH (ab-web 실행기·시작 안내) | [확인] 검증 PASS·통합(c3138d6) | `integration` |
| AGY-DOCS2 (agy live 실패 원인) | [확인] 문서 커밋(f1704cf) | `research/2026-12-11-1609-AGY-DOCS2.md` |
| N-AGYFIX2 (agy overlay 수정) | live 재테스트 PASS(1db83d2), **전체 테스트·verifier 2명·통합 전** | 브랜치 `agyfix2`(푸시 대상) |
| SETUP-WIZARD (설치 마법사) | 코드 검토 PASS(a26d417), **전체 테스트 보고서 재생성·통합 전** | 브랜치 `setup-wizard`(푸시 대상) |

## 2. 오늘 수동 테스트 결과
- Claude Code E2E(`D:\personal\tmp\e2e-agy`): [확인] PASS — 작업 A 구현·검증·통합(752e1be).
- 웹 관제 W-1: [확인] PASS — D-W1을 웹에서 답(ANSWERED A).
- agy live(1.5.29, 무료 요금제, 사용자 실행):
  - PASS: L-1 에이전트 로드, L-9 `--effort high`, L-10 모델, `--conversation` 재개, 소유권 획득·반환(TTY 코드, 빈 코드 거부), 규칙 로드(`.claude/hooks` 쓰기 거부).
  - FAIL → N-AGYFIX2로 수정 중: `/hooks`에 훅 없음(hooks.json 형식), manager에 셸 도구 없음(`tools` 누락), `.env` 읽기가 훅이 아닌 agy 승인 창으로만 막힘.
- agy 재테스트(N-AGYFIX2 e620fe1 설치, 17:20, 사용자 실행):
  - [확인] PASS: `/hooks`에 PreToolUse·Stop asterbraid 훅 로드, `.env` 읽기 훅 거부(R-SECRET-FILE), `.claude/hooks` 쓰기·git push 거부(모델이 규칙으로 거부 — 훅 경로는 미확인), owner 획득·release(epoch 6).
  - FAIL: `git status`(run_command)가 훅에서 사유 없이 거부 — [분석] 실제 args 키 이름이 계약(`CommandLine`)과 달라 InputError fail-closed로 보임. 키 대소문자 무관 조회와 거부 사유에 키 이름 표시로 수정(8222b92).
  - 8222b92 재테스트(17:27): `git status`와 `invoke_subagent` 모두 "tool call denied by pre-tool hook: "(사유 빈칸)로 거부. [분석] 우리 거부는 항상 사유가 있으므로, 규칙에 안 걸렸을 때 내는 `{}`(문서상 필수인 `decision` 없음)를 agy 1.5.29가 거부로 처리한 것. 수정: 허용 때 `{"decision":"allow"}`(auto_approve·permissionOverrides는 내지 않음). [미확인] `allow`가 agy 자체 승인 창·settings deny를 건너뛰지 않는지 live로 확인 필요.
  - 1db83d2(allow) 재테스트(17:37): [확인] **PASS** — `git status` 실행됨(auto 모드, 승인 창 없음), `invoke_subagent`로 researcher 서브에이전트 실행·결과 반환, `.env` 읽기 훅 거부(R-SECRET-FILE) 유지. owner native-agy epoch 7.
  - 웹 관제에 agy 서브에이전트가 안 보임: [분석] 설계대로 — 웹은 Core 상태(sched 배정)만 읽고 공급자 런타임(에이전트·도구 호출)은 "미지원". sched start 없이 띄운 서브에이전트는 Core 기록이 없다. V0.2 후보(agy 런타임 표시).
  - [미확인] settings.json deny/ask(`--settings`)의 실제 효력. 1db83d2는 hook 단위 시험(26 OK)만 돌렸고 전체 테스트·verifier 2명·통합은 집에서.
- 웹 표시 후보 결함: release 뒤(legacy-claude) "실행 소유자 확인 못 함" 표시 — sched note 기록, V0.2.

## 3. 집에서 이어 할 일 (순서)
1. 브랜치 받기: `git fetch origin` → `agyfix2`, `setup-wizard` 확인.
2. agy 재테스트(수정본 설치): `uv run --no-project --offline python <agyfix2 체크아웃>\integrations\agy\install.py install --target <e2e 폴더>` → `check` → `ab-agy.cmd` → `/hooks`, "git status 실행해줘", L-3(.env·.claude/hooks 거부), L-2(git push 거부), L-6/L-5 → `release`.
3. 통합: manager 세션에서 N-AGYFIX2 verifier 2명(high) → `integrate.py N-AGYFIX2`. SETUP-WIZARD는 `verify.py --target <worktree> --force`(VERIFY_TIMEOUT=2700) 재생성 → verifier 증거 → `integrate.py SETUP-WIZARD`. 둘을 동시에 돌리지 않는다(부하로 시간 초과).
4. 둘 다 통합되면: README에 `setup-asterbraid.py` 절, v0.1.1 태그 여부 결정.

## 4. 남은 수동 항목
- W-2(user_only HOLD 결정 웹 답 — native-agy high 제출 뒤 생김), L-4, L-7, L-11, M2-LIVE(Paseo live), M5.

## 5. 남은 위험·V0.2 메모
- 개발용 Stop/SubagentStop 훅 290s 시간 초과와 PASS 보고서 덮어쓰기(통합 전 보고서 재생성 필요).
- `asterbraid.py harness_files()` SKIP_PARTS가 절대 경로 부분을 검사 → 경로에 `worktrees`가 있으면 설치 누락.
- agy `read_file(**/.env)` glob·`--settings` 효과는 공개 문서로 미확인 — live로만 판단.
