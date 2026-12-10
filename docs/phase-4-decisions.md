# Phase 4 — 사용자와 논의할 선택지 및 ADR 후보
상태: 방향 논의 종료, [최종 재검토](phase-4-final-review.md) 반영. [Phase 0~3 재검토](phase-0-3-review.md) 반영. Phase 0~3 조사 완료. 사용자 승인 방향은 [ADR-0001](adr/0001-integration-direction.md) 참조. 세부 기술 ADR 및 구현 승인은 미결.
## 재검토 반영
기존 Python 엔진 9개 기준 커밋 일치 및 CI 성공 기록 2건 확인. toolPolicy는 provider 자체 허용 동작을 막지 못하며, turn.after는 차단형 Hook이 아니다. 기존 MERGING 중 새 결정은 경고/후속 작업 처리라는 의미를 갖는다. E는 별도 범용 adapter 개발이 아니라 B + 기존 CLI 모드/계약 검증이다. 실제 실행/권한 PoC는 미실행. 방향 승인 ADR-0001 기록; 세부 기술 미결.

## 사용자 승인 및 신규 요구
- 독립 엔진 + Paseo bridge, 기존 Claude TUI 유지: 승인.
- 역할별 혼합 공급자 지원: 승인.
- Paseo 공급자 검증 순서 Claude Code → Codex → Antigravity → OpenCode: 승인.
- Paseo 9탭 기능 최종 동등성: 승인.
- Paseo 없는 독립 웹 UI와 Codex/Antigravity 직접 실행 경로: 사용자 추가 요구로 기록. 독립 실행 어댑터와 제어 API는 장기 목표이며 채팅 범위는 ADR-0002로 승인, 구현 방식/시점은 미결.

- 독립 Web UI 통합형(B안): 사용자 승인. Manager 채팅/프로젝트 선택/에이전트 제어/세션 복구/기존 관제 기능 포함. [ADR-0002](adr/0002-standalone-web-scope.md). 공급자별 실행 가능성과 세부 계약은 미결.

- 세 실행 모드의 정책·작업 상태·이력 공유 및 전환 후 이어서 진행: 사용자 승인. provider-native 세션 복원은 별개이며 인계 세부 계약은 미결. [ADR-0003](adr/0003-shared-state-and-mode-handoff.md).

- 확장 자율 실행(B안): 사용자 승인. AI Manager 유지, 별도 AI Supervisor 없이 결정론적 Runtime으로 장애 감지/재개/이벤트 기반 wake, 사용자 정책 내 공급자 fallback 지원. [ADR-0004](adr/0004-autonomy-and-recovery.md). 세부 retry/비용/보안/실행 capability 미결.

- 역할별 모델/공급자/추론 강도, 프리셋, 사용자 정책 내 fallback, 선택적 OmniRoute, 실행 중 안전한 설정 변경: 사용자 승인. [ADR-0005](adr/0005-model-and-provider-routing.md). 세부 기술 미결.

- 보안 및 권한 단계(기본/강화/격리), 역할/공급자/프로젝트 정책 및 감사: 사용자 승인. [ADR-0006](adr/0006-security-and-permission-levels.md).

## 승인: Core 중심 실행과 Web UI 상시 병행
사용자가 Paseo 중심인지 Core 중심인지, Paseo 연결 상태에서도 자체 웹 UI를 계속 사용할 수 있는지 질문했다. 추천 후보: Core가 상태/정책/검증의 원본이고 선택적 공통 host/runtime이 관제 API 및 독립 웹 UI를 제공하며, Paseo는 실행/UI 어댑터로 연결한다. Paseo 모드에서도 동일 host와 웹 UI의 동시 관측/제어를 허용하는 설계 검토. 단일 실행 소유자 및 명령 중복 방지, 웹 UI의 프로세스 수명/자동 시작/종료 정책, legacy CLI 단독 사용 시 host 필수 여부는 미결. 사용자가 방향을 승인했다. [ADR-0007](adr/0007-core-centered-runtime.md) 참조. 이전 standalone 전용 host 후보는 공통 Runtime 방향으로 수정한다. 상세 프로세스 수명/배포 계약은 미결.

## 마지막 사용자 방향 논의 (완료)
1. 보안/권한·승인 및 자동화 경계 (방향 승인 완료).
2. 설치/배포·프로젝트 관리·로컬/원격 접근 범위 (방향 승인). [ADR-0008](adr/0008-modular-installation-and-project-management.md). 사용자 개발 기간/규모 우려: 장기 목표와 첫 출시 범위를 분리하는 마지막 논의에서 반영.
3. 첫 릴리스와 이후 마일스톤의 범위 및 완료 기준 (방향 확정). 사용자 우선순위: Paseo에서 Claude Code/Codex/Antigravity 등을 AsterBraid 역할로 배정하고 기존 검증·통합 흐름이 실제로 동작하는 간단한 혼합 공급자 MVP. 전체 Runtime/Web UI/직접 실행을 선행하지 않는다. [ADR-0009](adr/0009-paseo-first-mvp.md) 방향 확정.
세부 계약은 [Phase 5](phase-5-architecture.md)~[Phase 8](phase-8-milestones.md) 기준안 참조. 실제 PoC에서 중요한 trade-off만 사용자에게 확인한다.

## 초기 세부 결정 후보 (역사 기록; 최신 Phase 5~9 우선)
| ID | 질문 | 선택지 | 조사 기반 추천 |
|---|---|---|---|
| ADR-001 | 엔진 보존 | Python CLI 그대로 / Python 리팩터링 / TS 재작성 | CLI 우선, 필요한 작은 수정만 |
| ADR-002 | 통합 방식 | A/B/C/D/E (Phase 3) | E(B 중심, D 최소 fallback) |
| ADR-003 | Manager 실행 | Claude native 유지 / Paseo에서 각 공급자 Manager / 프로그램 자동화 | 기존 native 보존, Paseo Manager도 AI 역할 유지 |
| ADR-004 | 첫 공급자 범위 | Claude 먼저 / Claude+Codex / 모든 공급자 동시 | Claude → Codex → Antigravity → OpenCode (방향 승인) |
| ADR-005 | 보안 수준 | 기존 동등성 / 기존 약점 포함 필수 보완 / OS sandbox 필수 | 검증 우회·승인 위조·권한 완화 핵심은 필수 보완, OS 격리는 capability별 |
| ADR-006 | UI 범위 | 핵심 panel 우선 / 9탭 동등성 첫 릴리스 | core 먼저, 최종 목표 기존 기능 동등성 |
| ADR-007 | 모델 정책 | role별 provider/model / 단일 provider 프로필 / 혼합 | role별 선택, 프리셋, 기존 alias 호환; live active turn 변경은 범위 밖 우선 |
| ADR-008 | Worktree 소유 | Paseo 관리 / 기존 engine 전담 / 명시된 외부 worktree | 하나의 owner, existing cwd 또는 Paseo create 선택은 PoC 뒤 |
| ADR-009 | 배포/호환 | plugin 단독 / 엔진+plugin / fork | 기존 엔진 설치 + 선택적 plugin, 버전 매트릭스 |
| ADR-010 | 상태/복구 | 기존 state + 최소 correlation / 별도 DB | 기존 state 원본 유지, durable dispatch journal 필요성 검증 |
## 이전 논의 항목 (승인 사항은 위 기록 우선)
1. E 방향 동의 여부(기존 엔진 유지+Paseo 공식 bridge, 기존 Claude 모드 유지).
2. 초기 릴리스에서 먼저 지원할 공급자. 특히 Antigravity 필요 시 우선순위 조정.
3. 권한·승인 우회 가능성까지 이번에 개선할지, 기존 기능 이식과 별도 마일스톤으로 분리할지(안전 필수는 생략 불가).
4. 9개 UI 탭 전체를 첫 버전에서 요구할지, 핵심 관제/승인/작업부터 단계화할지.
나머지는 이 선택을 기반으로 ADR 초안 작성 후 승인받는다.
## 사실/가설/미결 로그
F-001~009: Phase 0 Python state/CLI, Manager 실행, commit-bound evidence, dashboard 분리, 일부 prompt trust, regression 자산.
F-010: Paseo SDK create(parent,cwd,worktree,idempotencyKey,metadata) 및 agent handle 확인.
F-011: plugin lifecycle registry에서 turn.after waits=false, open.before waits=true.
F-012: plugin server process/RPC API, worktree example 확인.
F-013: Paseo main package 0.20.3, Apache-2.0 (third-party 제외).
H-001: 기존 engine 그대로 연결 가능. H-002: CLI JSON으로 대부분 연결. H-003: role prompt 재사용 가능. H-004: UI panel로 Mods 대체 가능. H-005: capability별 지원 가능. H-006: durable metadata/journal로 복구 가능. 모두 PoC 필요.
O-001: 원본 전체 tree/CI/E2E, AsterBraid 라이선스, baseline commit 고정.
O-002: pinned Paseo release와 설치 버전, 실제 provider adapter (OpenCode/Antigravity/Gemini) 및 SDK stop/model/interrupt 상세.
O-003: Hook 적용/권한·sandbox/실제 provider tool capability.
O-004: worktree lifetime, event loss, remote auth, no-relay, Windows/Linux.
O-005: 코드 재사용률·토큰·성능·E2E 결과는 미측정.
O-006: integration 중 decision/evidence 변경 race 및 approval identity.
## 이후
Phase 5 핵심 아키텍처/ADR, Phase 6 명령·데이터·상태·오류·보안 상세 계약, Phase 7 검증 전략, Phase 8 milestone/exit criteria, Phase 9 최종 설계 및 구현 인계. ADR-0001~0009 방향 확정. [Phase 9 구현 인계](phase-9-handoff.md) 참조. 실제 PoC 및 구현 승인은 미완료. 
