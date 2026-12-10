# Phase 5 — 아키텍처 설계 (V0.1 우선)
상태: 설계 기준안. [승인 방향](phase-4-decisions.md), [최종 재검토](phase-4-final-review.md), [MVP](adr/0009-paseo-first-mvp.md). 구현/실행 검증은 별도.

## 1. 불변 원칙
기존 Python engine과 Git common dir의 state.json이 업무 상태 원본. 기존 Claude 모드와 사용자 설치 방식 보존. Manager는 AI, 작업 선택/설계/결정만 주도하며 프로그램이 전이·증거·통합을 검증한다. Provider는 역할 실행 환경일 뿐. Agent turn 완료와 task 완료 분리. 재작성/새 scheduler/새 DB/새 Supervisor/Paseo fork 금지(새 근거와 ADR 없이). UI는 상태를 직접 수정하지 않는다.

## 2. 실제 V0.1과 장기 구조
V0.1: Paseo UI/Manager → scoped plugin tools & RPC → 얇은 bridge(실행 조정, command runner, correlation, 권한 admission) → 기존 Python Core. Bridge는 공식 Paseo SDK로 agent/workspace를 실행하고 lifecycle event를 수신. Plugin process가 조정 계층을 호스팅한다. 외부 HTTP API/별도 상시 host는 필수 아님. Paseo의 기존 채팅, session, timeline, permissions UI 사용.
장기: Claude Mods / Paseo Plugin / 독립 Web UI → 공통 API/Runtime → 동일 Core 및 실행 adapter(Claude native, Paseo, 공식 직접 CLI/SDK/ACP). Web UI는 Runtime client. 독립 host 도입 시 bridge의 command/dispatch/correlation 계약을 옮기되 상태 원본 유지. Paseo 장애에서 Core/Web UI 존속은 후속 독립 host부터; V0.1은 core 파일 및 Git 보존, plugin 프로세스 복구만.
```mermaid
flowchart TD
 U[User in Paseo] --> M[AI Manager]
 U --> P[Plugin panel]
 M --> B[Scoped tools / bridge]
 P --> B
 B --> C[Python Core CLI]
 C --> S[(Git common dir state)]
 B --> A[Paseo SDK]
 A --> X[Claude Code]
 A --> Y[Codex]
 A --> Z[Antigravity]
 X --> B
 Y --> B
 Z --> B
 B --> C
```
실선은 호출/결과 경계 개념. scheduler가 agent를 직접 spawn하지 않으며 모델이 Git 통합을 직접 실행하지 않는다.

## 3. 모듈/저장소 제안 (코드 미생성)
- 원본 template layout 보존: asterbraid/asterbraid.py, .claude/hooks, .claude/agents, .claude/skills 및 원본 테스트. M0에서 전체 tree/라이선스/배포 방식 확인 후 기준 SHA로 이식; 출처 및 기존 라이선스 유지. 내부 경로 일괄 이전 금지.
- integrations/paseo/: paseo-plugin.json, index.server.ts, index.client.tsx, server/{engine-client,dispatch,agent-binding,policy,events,reconcile,project}, client/{panel,models,decisions}, shared/contracts.ts. 이름은 설계 후보이며 실제 scaffold API에 맞춤.
- 기존 Core에 필요한 최소 기능: mode ownership, trusted mutation entry, submit/verify/publish 강화, engine version guard. 가능한 기존 모듈 안에 추가; CLI의 native 사용법 유지. 변경된 파일만 추적하고 전체 리팩터링 금지.
- tests/: 기존 테스트 그대로 + bridge unit/contract 및 fixture Git repo, provider opt-in E2E. 별도 provider adapter 패키지/HTTP API/standalone UI 디렉터리는 실제 마일스톤까지 만들지 않는다.
- 향후 runtime/ 및 ui/web/ 경계만 문서에 예약. TS bridge와 Python CLI 사이 언어 중립 JSON 계약으로 충분, FFI/마이크로서비스 불필요.

개발용 기존 하네스를 repo root .claude/에 설치하는 경우, 제품 template는 nested asterbraid/.claude/로 분리한다. 독립 Git fixture에서 제품 실행 검증. [착수 전 검토](pre-implementation-review.md) 참조.

## 4. 책임과 실행 매핑
| 책임 | 소유 |
|---|---|
| task 계획/분해/선택/재작업 판단 | AI Manager (기존 role prompt 기반) |
| task 상태/슬롯/DAG/경로/결정/증거 | Core CLI |
| agent lifecycle, provider session, timeline | Paseo |
| dispatch id, 역할 binding, 실행 상태 조정 | bridge (후속 공통 Runtime) |
| 작업 worktree | V0.1 우선 Core/bridge가 생성·보존, Paseo 기존 cwd workspace로 연결 가능성 PoC; 불가 시 Paseo가 단독 소유하고 base/ref 확인 후 등록. 이중 생성/자동 archive 제거 금지. |
| 통합 임시 worktree | 기존 integrate.py 전담 |
| 실제 전체 테스트, 로그 및 report | 기존 verify.py, trusted execution |
| 승인/결정 user 입력 | 인증된 UI/로컬 사용자 CLI, 기존 위임 정책 |
| 표시/제어 | Paseo panel, 기존 Mods 그대로 |

역할 7종(Manager, Architect, Researcher, Designer, Implementer, Verifier, Explore)과 research/design/review/preview/approval/implement/verify/merge pool 의미 보존. Explore는 task slot 없는 읽기 탐색, review는 Verifier의 설계 검토, approval/merge는 agent 역할 아님. Manager를 provider별로 선택 가능하도록 계약은 열되 각 provider의 Manager capability는 별도 시험. role prompt는 기존 MD body/skill 절차를 정본으로 사용, frontmatter의 Claude tools/model/isolation은 adapter manifest로 변환; 지원 안 되는 native 도구를 plugin tool로 대체. 기존 prompt의 Claude Agent/SendMessage/TaskStop 및 종료 hook 설명만 target별로 바꾸는 overlay 후보. 원본과 새 role 본문을 중복 관리하지 않음.

## 5. 기술 결정안 (구현 팀이 임의 변경 금지, PoC 실패 시 재검토)
T-01 Python CLI + UTF-8 JSON/stdout/exit codes 유지. integrate/verify는 JSON API 아님: 결과 보고서와 Git/state 재조회. core engine import를 TS에 복제하지 않음.
T-02 최소 공통 ExecutionPort: create, send, get/list, lifecycle subscribe, requestStop(optional), capabilities. 실제 public SDK에 없는 기능은 미지원 처리. foreground stop/setModel 확인 전 가짜 구현 금지. V0.1 UI stop은 Paseo 기본 기능을 사용하고 reconciliation.
T-03 기존 state schema 유지 우선, bridge ledger만 추가. core mutation ownership/fencing/engine version 필요 시 변경. Old writer가 같은 state에 접근하지 못하게 migration/installation 검증.
T-04 기본 local trusted-user single-host MVP. Agent는 신뢰되지 않는 호출자. 동일 UID 또는 provider mode만으로 보안 보장 불가. 권한 적용 PoC가 출시 gate. 외부 인증/원격 다중 사용자 설계는 후속.
T-05 표준 라이브러리 Python, Paseo 공식 plugin SDK/TypeScript/React Native/Zod(호스트 제공 범위) 우선. 새 서버/DB/프레임워크 도입 금지. Windows first candidate(사용자 현재 개발환경 기반 가정), Linux fixture CI 권장; 실측 후 확정.
T-06 지원 버전: 원본 baseline eb5532f; Paseo 소스 29ef707(0.20.3 main). 설치 release가 해당 capability 제공하는지 M0 검증 및 manifest min/max pin. 자동 최신 추종 금지.
T-07 모드 소유권: legacy mode 기본; Paseo mode explicit acquire/release; 읽기 UI는 가능, 다른 manager의 mutation은 거부. 사전 설치 버전 writer 및 실행 중 legacy 세션은 종료/확인 필요. 강제 handoff 미지원.
T-08 보안 실패는 BLOCKED/미지원으로 표시하며 권한 완화나 임의 provider 변경 금지.

## 6. 핵심 인터페이스와 시퀀스
Manager가 기존 next를 읽고 dispatch를 요청하면 bridge가 role/config/cwd/권한을 검증 → durable intent → sched start(기존 슬롯 검사) → Paseo create/open (initial prompt 없이 identity/cwd 확인 가능한 경우 우선) → binding 및 ack → prompt 전달. 구현/검증 단계에서 명시적 scoped tool → Core. 완료 알림 수신 시 실제 state 조회 → Manager에게 필요한 결과만 전달 → 기존 next/merge. 동시성/복구/권한 및 구체 계약은 [Phase 6](phase-6-contracts.md).
## 7. 범위 경계
V0.1 단일 프로젝트/로컬 연결, 전체 provider 혼합 E2E, 최소 panel, 기존 테스트 유지. 전체 독립 host, 9탭, 고급 fallback, 원격, 다중 프로젝트, Docker, OS sandbox 상품화는 이후. 필수 격리는 연기 대상이 아니다. 범위를 늘려야 하면 증거와 비용, 대안, 승인 기록을 남긴다.
