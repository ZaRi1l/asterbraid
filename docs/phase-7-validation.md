# Phase 7 — 검증 및 호환성 전략
상태: 구현 전 테스트 계획. 테스트 실행 결과는 아직 없음. 요구/계약: [Phase 5](phase-5-architecture.md), [Phase 6](phase-6-contracts.md), [MVP](adr/0009-paseo-first-mvp.md). 기존 tests workflow 성공 기록은 원본 기준이며 이식 성공 증거가 아니다.

## 1. 테스트 계층
L0 원본 기준: source/license/installer lock 및 SHA, 원본 전체 테스트 목록·CI 로그/환경 확보, 원본 명령 그대로 실행. legacy Claude native 실제 smoke를 별도로 기록.
L1 Python 회귀: 기존 tests/test_asterbraid.py, test_autonomous.py, test_verify.py 및 발견되는 나머지 테스트 전부. 동작이 의도적으로 바뀐 hardening만 명시적 추가/수정, assertion 삭제·skip·완화 금지. 기존 tests가 실패하면 원본 환경 vs 변경 차이를 분류.
L2 bridge 단위/계약: fake SDK와 Python argv runner, schema validation, UTF-8/Windows paths, malformed output, scope/role/agent identity, state transitions, faults. Mock success를 provider 인증으로 간주하지 않음.
L3 실제 Git 통합: 임시 repo, 실제 Core CLI/verify/integrate, deterministic fake provider; worktree 생성/재작업/merge/동시성/복구. 안전상 필요한 모든 negative test 필수.
L4 실제 Paseo plugin: 고정 release/SDK manifest, typecheck/compile/install/reload/disable, scoped tools/real RPC, session creation/worktree/permissions/timeline, client panel/mobile/desktop 중 M0 확정 대상. Test fixture에 mock-only 환경을 명시.
L5 실제 provider별 admission: Claude Code → Codex → Antigravity. 실제 버전/모델/공식 계정 및 role capability 검증. 최소 3자 혼합 E2E. OpenCode는 후속. credentials 없으면 BLOCKED(테스트 생략 완료 처리 금지).
L6 운영 회귀/복구: restart/kill/crash, 반복 실행, stale/duplicate events, plugin update, rollback, legacy handoff. V0.1에서 최소 수동 조정, 이후 자동 recovery 강화.

## 2. 요구-인수 테스트 매트릭스
각 ID에 실행 로그, 고정 source/SDK/provider versions, Git before/after, expected/actual, PASS/FAIL/BLOCKED 및 근거를 남긴다.
| ID | 시나리오 | 인수 기준 | 계층 |
|---|---|---|---|
| AB-001 | 기존 Python tests/installer/check/update/rollback/Mods | baseline 동일, 변경된 보안 gate는 별도 명시 | L0/L1 |
| AB-002 | legacy Claude 실제 작업 | 기존 CLI/role/Hook/TUI 흐름 정상, Paseo 필수 아님 | L1/L5 |
| AB-003 | 계획/등록/deps/cycle/priority/profile/risk/slots | 기존 engine과 동일 후보 및 거부, 고위험 2 verifier 유지 | L1/L3 |
| AB-004 | research/design/review/preview/approval | 깊은 설계 review 및 승인 기준, 노트 없는 close/부적절한 skip 거부 | L1/L3 |
| AB-005 | hold=start/merge, pause/resume, delegation | 기존 의미 보존, 사용자 direct/away/all 규칙, 미승인 차단 | L1/L3/L4 |
| AB-006 | role config + provider/model/capability | 실제 지정대로 launch, 미지원/누락/권한 부족은 명시 거부 | L2/L4/L5 |
| AB-007 | agent.create + cwd/worktree/base | own worktree 1개, branch/base 검증, main 직접 edit 금지 | L3/L4/L5 |
| AB-008 | 두 implementer 독립 경로 병렬 | 실제 병렬, overlap/forbid/선행 미완료/slot overflow 거부 | L3/L5 |
| AB-009 | retry 및 sync | 기존 branch/attempt 재사용 규칙, 충돌 재작업, max_retries 초과 BLOCKED | L1/L3/L5 |
| AB-010 | submit exact SHA, dirty/wrong cwd/branch/path | 허용 대상만 VERIFYING, 잘못된 작업 상태 거부 | L1/L3 |
| AB-011 | full verify, scoped/no-change/cached/exit0 | 실제 full report와 exact SHA+fingerprint만 통과; FAIL/BLOCKED 거부 | L1/L3 |
| AB-012 | verifier caller/role/assignment | 구현자/타 task/교체/이전 attempt/name spoof/evidence 직접 쓰기 거부 | L2/L3/L5 |
| AB-013 | independent verifier count 및 model config | distinct assigned identity, 위험별 count, alias 규칙 보존 | L1/L3/L5 |
| AB-014 | 변경 SHA/criteria/preview/FAIL 이후 old PASS | stale evidence 무효 및 재검증, 동일 SHA 정상 재제출만 허용 | L1/L3 |
| AB-015 | temp merge full test 실패/충돌 | integration branch SHA 불변, RETRY/로그 보존 | L3/L5 |
| AB-016 | publish 중 hold/criteria/branch/ownership 변경 | 최종 gate 거부, test 실행 동안 lock 장시간 점유하지 않음 | L3 |
| AB-017 | merge crash before/after publish | 실제 commit proof로 정확히 복구; duplicate commit/false COMPLETED 없음 | L3/L6 |
| AB-018 | unauthorized merge/push/ref/state/report 쓰기 | native sandbox/broker로 거부, caller identity 검증 | L3/L5 |
| AB-019 | verifier 제품 코드 수정, shell 우회, worktree escape | role별 실제 제한, symlink/junction/path traverse 및 Git metadata 보호 | L3/L5 |
| AB-020 | malicious test/report, hook/config/env/credential | 명시된 trust boundary 밖 state/credentials/refs 변경 불가; secret redaction | L3/L5 |
| AB-021 | permission 요청/자체 허용 도구/child policy | provider별 실효성, 권한 자동 완화 없음 | L4/L5 |
| AB-022 | SDK create/ack timeout/duplicate/restart | 동일 dispatch에 중복 agent/slot 없음; unknown은 수동 복구로 표시 | L2/L3/L4/L6 |
| AB-023 | 늦은/중복/유실/null turnId 이벤트 | state 조회·stale 무시, UI/Manager wake 중복 제한 | L2/L4/L6 |
| AB-024 | agent completed, 실제 제출 없음/verify fail | task 완료 아님; 재작업/차단/사용자 조치 | L2/L3/L5 |
| AB-025 | user stop/pause/cancel/attention | 자동 재실행 금지, 실제 상태 표시, 기존 pause 의미 | L4/L5/L6 |
| AB-026 | same-project 두 Manager/legacy old writer | ownership/fence 거부; old version writer 접근 검증 | L3/L6 |
| AB-027 | plugin disable/reload/daemon restart/archive | task/branch/worktree 유지, 자동 cleanup 금지, unknown reconciled | L4/L6 |
| AB-028 | panel read snapshot/reconnect/stale command | core와 동일, no optimistic success, command idempotency | L2/L4 |
| AB-029 | 사용자 승인 RPC/agent impersonation | auth 확인; 실패 시 trusted CLI only 및 명시 안내; stale preview hash 거부 | L4/L5 |
| AB-030 | 설치된 SDK release mismatch, old Core | version guard, migration backup/rollback, unsupported write 거부 | L1/L4/L6 |
| AB-031 | Claude + Codex + Antigravity mixed E2E | 실제 각 agent 역할, independent verification, fail→retry→PASS→merge | L5 |
| AB-032 | 지원 플랫폼/프로젝트 경로 | local paths with spaces/non-ASCII, Windows junction/case 또는 POSIX symlink, correct cwd | L2/L3/L4 |
| AB-033 | 효율성 | idle 모델 호출 없음, 테스트 재사용 정확, 비용/토큰/시간 실제 기록 | L5/L6 |

## 3. 상태 동등성 및 Golden trace
원본 Core와 bridge를 동일 초기 Git fixture/설정으로 각각 실행한다. 명령 전후 status --json + branch/ref + verify report + integration-log를 수집. timestamps, random ids, temp paths 등 비결정 필드만 normalize; task state, dependency, priority, slot count, retry, required verifier, evidence SHA/criteria, decisions, preview versions/hash, integration tree/parent relations는 정확히 비교. Commit hash는 timestamp/author 영향이 있는 경우 tree/parent topology를 추가 비교(동일 저장소 제출 SHA gate는 절대 normalize하지 않음). 새 hardening 차이는 명시된 expected change로만 허용. 승인 미완료 상태에서 other unrelated task 진행 가능한지 확인.
 
## 4. 실제 E2E (최소 3개 역할 공급자)
격리된 fixture repository와 고정 테스트/기준. 시작 branch 및 core status 보존. 실제 Paseo Manager(Claude 우선)가 task 분해하고 Codex Implementer, Antigravity Verifier 또는 실제 admission 통과한 반대 조합을 실행. 모든 3개 provider가 실제 역할을 수행해야 함. 의도적으로 semantic bug 또는 테스트 실패 유도 → 독립 verifier FAIL → RETRY → 다른 SHA 재제출 → full verify PASS 및 새 evidence → integrate temp test PASS → ff-only. 별도 high-risk 또는 deep task에서 복수 독립 verifier, approval hold와 parallel path 시험. 각 provider의 Manager 역할은 출시 지원 표에서 별도 시험 여부 기재; V0.1에 모든 가능한 조합 인증 요구하지 않음.
E2E 증거: provider/runtime/CLI versions, model IDs/실제 모델 확인 한계, role binding, task/dispatch/agent id, anonymized logs, submitted SHA/merged SHA, before/after ref, report scope 및 verdict, permission negative log, retry count, test command 및 결과. API key, 대화 비밀, 고객 소스는 증거에 포함 금지. 실제 credentials는 테스트 운영자가 명시 사용.

## 5. 장애 주입 매트릭스
각 dispatch intent/start/create ack/send ack 전후 프로세스 강제 종료; merge before temp/after temp/after test/before publish/after publish/after state settle; lock contention, state write crash, malformed ledger/dashboard, stale owner. Recovery는 process death만으로 agent 죽음 확정하지 않음. unknown 작업의 무조건 reset/cleanup/retry 금지. bounded poll과 manual intervention 명시. SDK notification 손실이 있어도 status/reconcile로 복구 가능한지 확인. V0.1에서 자동 fallback/daemon 전체 handoff는 후속이지만 data preservation 및 false completion 방지는 필수.

## 6. Gate 및 검증 기록 규칙
Critical: AB-001~032 중 V0.1 해당 모든 safety/functional 시나리오 PASS, provider별 미지원 조합 표, 실제 혼합 E2E. AB-033 baseline 기록; 수치 성능 목표는 실측 후 설정. 기존 CI의 성공만으로 신규 테스트 완료 주장 금지. 환경/credential 미비는 BLOCKED, flaky는 재현 및 원인 분류, release blocker 해결 전 합격 금지. 비용이 발생하는 real E2E는 명시 승인/한도 내 실행. V0.1 release note에 미지원 플랫폼·역할·live change·remote·auto recovery를 명시. 미래 확장 검증은 [Phase 8](phase-8-milestones.md).
