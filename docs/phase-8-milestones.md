# Phase 8 — 개발 마일스톤 및 완료 조건
상태: 구현 순서 기준안. 사용자 최우선: Paseo에서 기존 로직과 Claude/Codex/Antigravity 혼합 역할 실행을 실제로 사용. 일정은 PoC 전 추정하지 않으며, 인력·비용·재사용률 미측정. [MVP](adr/0009-paseo-first-mvp.md), [검증](phase-7-validation.md).

## 1. V0.1의 내부 단계
| 단계 | 범위 | Exit criteria / 다음 단계 차단 조건 |
|---|---|---|
| M0 기준 고정·최소 PoC | 원본 전체 tree/license/tests/installer, 실제 Paseo release/SDK/CLI, 기존 cwd/worktree/agent create/send, scoped role tools, 권한/approval RPC 실효성, Windows 우선 후보. 작은 fixture로 실험. | 고정 versions 및 재현 명령, 기존 baseline tests/CI 확인, 실제 최소 agent 생성·도구 실행, native permissions/ACL/broker 경계 검증 설계. SDK/격리 불가면 대안 또는 범위 재논의. 구현 승인이 먼저 필요. |
| M1 원본 이식 및 최소 gate | 원본 template/tests를 기준 SHA에서 보존해 가져옴; CLI adapter, mode ownership, evidence/report/publish 최소 hardening. | 기존 테스트+negative AB-001~005,010~020,026,030 해당 항목 통과. 기존 Claude 설치/Mod/CLI 회귀. 필요 이상 refactor 없음. |
| M2 Paseo Claude-only | plugin scaffold, trusted core command runner, role prompt/tool binding, worktree, Manager dispatch/reconciliation, 최소 UI read. | 실제 Claude Manager/Implementer/Verifier E2E 및 실패 재작업. lifecycle/permissions·duplicate/unknown 검증. 내부 alpha이며 사용자 최종 MVP 아님. |
| M3 Codex 혼합 | 동일 execution boundary로 Codex role 지원, role model config 및 provider policy. | Claude+Codex 실제 mixed E2E, role/permission capability 표, 잘못된 조합 거부. 다른 core scheduler 없음. |
| M4 Antigravity 혼합 | 공식 agy/ACP 연결 및 role policy, identity, test gate. | Claude/Codex/Antigravity 3자 실제 mixed E2E(AB-031), high-risk/approval/path/parallel tests, failed verify→retry→merge. 안전하게 지원 불가이면 BLOCKED 및 사용자에게 근거 보고. |
| M5 최소 관제 및 출시 검증 | panel 작업·agent·모델·검증·결정/승인·pause/resume. 기존 Paseo chat/permissions 활용, 민감 RPC 확인 안 되면 trusted CLI. local installation/update, reboot/reload/reconcile, documentation. | Phase 7의 V0.1 gate PASS, baseline 호환, 실제 지원 표/한계 명시, fresh install 및 rollback, 사용자 확인 후 V0.1 release. |
M0 착수 전 [개발용 하네스 분리 및 검증 설정](pre-implementation-review.md)을 적용한다. 원본 전체 suite의 fixture 의존성을 확인하고, 개발용 테스트 runner의 단계별 Python/TS 필수 suite 및 변경 감지 coverage를 검증한다. M0의 작은 실험은 최종 기능 구현이 아니다. M1~M5는 의존 순서이며 independent tests/docs/UI 작업은 계약 고정 후 병렬화 가능. V0.1 제품 파일 배포/변경은 사용자 구현 승인 뒤. 먼저 실제 사용자 환경과 version이 확정되지 않으면 M0 BLOCKED.

## 2. 이후 릴리스 (장기 승인 방향, 세부 scope 재검토)
| 버전 | 기능 | 전제 |
|---|---|---|
| V0.2 | OpenCode, 추가 provider/role 지원, Paseo 9탭 동등성, 프리셋·추론강도 확장, 공통 API 계약 정리 | V0.1 baseline green; capability tests |
| V0.3 | 독립 Runtime/API host, Web UI 통합형, Codex/Antigravity direct adapter 우선, Paseo+Web UI 병행, mode handoff, 멀티 프로젝트 기본 | 기존 bridge 계약 이식 가능, auth/ownership/recovery 및 direct CLI/SDK 실제 검증 |
| V0.4 | 결정론적 auto recovery, bounded retry/backoff, fallback/예산, event wake, 세션 재개 및 live options 지원 가능한 범위 | 자동 전환 시 검증/권한 동등성 및 사용자 승인 정책 |
| V0.5 | 강화/격리 설정 UI, remote TLS/auth, Windows/Linux/macOS/Docker, auto start, 설치/update/rollback 운영 | platform별 security/test matrix 및 threat model |
| V1.0 | 정식 안정화, 문서/지원 범위, 장시간 운영/회귀/비용 검증 | release gate 및 사용자 승인 |
장기 Core host/API는 V0.3에 실제 필요할 때 구현하고 V0.1에서는 boundary만 고려. V0.4의 최소 recovery 일부(unknown/duplicate/수동 resume)는 V0.1 필수. V0.5 고급 sandbox는 V0.1의 필수 권한 집행을 미룬다는 의미가 아니다.

## 3. 작업 분해 가이드
- 원본 보존 담당: baseline import, provenance/LICENCE 및 기존 installer/tests; 신규 변경과 분리된 커밋. 기존 저장소 main은 쓰지 않는다.
- Core 담당: ownership/fencing/report/evidence/publish 테스트 우선. 기존 public commands/output 및 legacy backward compatibility 확인.
- Bridge 담당: process runner, scoped commands, SDK dispatch/metadata/binding, reconcile, model config; fake/real provider tests 분리.
- UI 담당: minimal panel, exact state projection, role settings 및 결정; SDK 제공 UI 중복 금지.
- 검증 담당: 독립 verifier로 diff/contract/security/E2E. 구현 담당자는 자기 작업 PASS를 자가 승인하지 않는다.
순수 신규 adapter 내부 파일과 기존 Core 변경의 경로 충돌을 최소화. M0~M1에 실제 repo tree 기반 task IDs/paths/deps/criteria를 생성하며 현재 문서의 후보 경로를 확정 파일명으로 가정하지 않는다.

## 4. Change control 및 중단 조건
원래 요구와 MVP 완료 조건을 변경하거나 신규 라이브러리/새 서버/DB/포크, provider 삭제, 필수 안전 gate 완화, 기존 API breaking, 플랫폼 변경, 예상 비용 초과가 필요하면 근거와 선택지 기록 후 사용자 판단. 기존 정책상 보안상 필수 보완은 삭제하지 않고 구현 최소화. 구현 도중 발견된 미확인은 docs/에 evidence/ADR로 갱신. Stage마다 기존 CI + 신규 relevant tests, 전체 tests 및 independent review. 실패/미실행/BLOCKED는 숨기지 않음. 구현 시간/재사용률은 변경 파일 수, 테스트 수, provider E2E 실행/토큰/비용을 실측하고 이후 계획에 반영.
