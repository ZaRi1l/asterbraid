# ADR-0003 — 실행 환경 전환과 공통 상태
보충됨: 0010-agy-native-first.md (공유 모드에 native-agy 추가)
날짜: 2026-12-10
상태: 사용자 방향 승인. 상세 전환/복구 계약 미결.
관련: [ADR-0001](0001-integration-direction.md), [ADR-0002](0002-standalone-web-scope.md).

## 결정
Claude Code native/Mods, Paseo bridge, standalone Web의 세 모드에서 역할 지침, 역할별 모델·공급자 설정, 스케줄링/병렬 정책, 권한/승인 정책, 검증/통합 정책, 프로젝트 작업 상태/이력을 최대한 공유한다. 기존 엔진을 단일 작업 상태 원본으로 유지하고 실행 환경 교체 후에도 진행 중 프로젝트를 이어받을 수 있는 것을 목표로 한다.
- 사용자 승인 및 작업 증거, commit SHA, worktree, retry, decision, preview 이력을 보존한다. UI나 adapter가 독립적인 업무 상태 머신을 만들지 않는다.
- 공급자 모델/권한 capability 차이는 명시적으로 매핑하고 지원하지 않는 기능을 숨기거나 권한을 자동 완화하지 않는다. legacy Claude 설정과 설치 경로 호환 유지.
- 업무 상태 인계와 provider-native 대화/세션 복원은 별개다. 동일 provider session 재사용도 공식 API 및 실제 검증을 전제로 하며 타 provider 대화의 무손실 복원을 보장하지 않는다. 새로운 Manager는 durable task/decision/verification context를 읽고 이어간다.

## 안전 경계 및 설계 후보
한 프로젝트에 하나의 활성 실행 소유자/Manager를 기본으로 하되 여러 UI 관측은 가능하도록 검토한다. 전환은 기존 실행/권한 대기/통합/예약 상태를 조정하고 ownership을 명시적으로 인계한다. 알 수 없는 기존 agent의 작업을 종료했다고 가정하거나 중복 실행하지 않는다. 활성 agent가 남아 있으면 정지/완료 대기/복구 선택을 제공할지 검토한다. 잠금·lease·crash reconciliation·권한 인증·경로/저장 형식·설정 우선순위는 Phase 5~6 계약으로 정한다.
## 검증 후보
Claude→Paseo→standalone 및 역방향 전환, 재시작, 중복 Manager, 실행 중 전환, stale event, 미완료 승인/검증, 동일 SHA 증거 보존, provider 변경 시 context 재구성, legacy 설정 호환. 실제 런타임 및 테스트는 아직 수행하지 않았다.
