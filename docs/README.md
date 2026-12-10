# AsterBraid × Paseo 설계 기록

목표: 기존 AsterBraid의 정책과 검증 엔진을 유지하면서 복수 코딩 에이전트를 지원한다. 구현은 설계 승인 이후에만 진행한다.

## 현재 상태
Phase 0~9 설계 기준안 작성 완료. Phase 4 방향 확정 및 [최종 재검토](phase-4-final-review.md). [Phase 0~3 소스 재검토](phase-0-3-review.md)에서 핵심 Python 9개 SHA 일치, 기존 CI 성공 기록 확인. 제품 코드 미변경, 신규 PoC·CI·실행 검증 미수행. 실제 provider 지원은 M0~M5 검증 대상. 구현 승인이 별도로 필요하다.

**첫 목표 V0.1**: Paseo에서 기존 Core와 Claude Code/Codex/Antigravity 혼합 역할 실행, 검증·재작업·통합이 실제 동작. 독립 Web UI/Runtime·직접 실행은 후속. 구현 시작 시 [Phase 9 인계 문서](phase-9-handoff.md) → [Phase 8 M0](phase-8-milestones.md)부터 진행.

사용자 승인 방향 및 추가 독립 웹 UI 요구: [ADR-0001](adr/0001-integration-direction.md).

독립 웹 UI 통합형 범위 승인: [ADR-0002](adr/0002-standalone-web-scope.md).

공통 상태 및 실행 모드 인계 승인: [ADR-0003](adr/0003-shared-state-and-mode-handoff.md).

자율 실행 및 결정론적 복구 승인: [ADR-0004](adr/0004-autonomy-and-recovery.md).

모델 및 공급자 라우팅 승인: [ADR-0005](adr/0005-model-and-provider-routing.md).

보안 및 권한 단계 승인: [ADR-0006](adr/0006-security-and-permission-levels.md).

Core 중심 Runtime 및 다중 UI 병행 승인: [ADR-0007](adr/0007-core-centered-runtime.md).

모듈 설치 및 프로젝트 관리 승인: [ADR-0008](adr/0008-modular-installation-and-project-management.md).

Paseo 우선 혼합 공급자 MVP: [ADR-0009](adr/0009-paseo-first-mvp.md) (방향 확정, 기술 실효성 미검증).

**개발 착수 전 필독**: [최종 검토 및 개발용 하네스 분리](pre-implementation-review.md). 기존 AsterBraid를 고정된 개발 도구로 사용하되 제품용 템플릿/테스트 저장소와 분리하고 개발용 검증 설정을 Python+TS에 맞춘다.

## 진행 순서
- Phase 0: [AsterBraid 조사](phase-0-asterbraid.md)
- Phase 1: [Paseo 조사](phase-1-paseo.md)
- Phase 2: [기능·구조 비교](phase-2-compatibility.md)
- Phase 3: [통합 후보 분석](phase-3-options.md)
- Phase 4: [사용자 논의](phase-4-decisions.md) · [최종 검토](phase-4-final-review.md)
- Phase 5: [핵심 아키텍처](phase-5-architecture.md)
- Phase 6: [상세 기술 계약](phase-6-contracts.md)
- Phase 7: [검증 및 호환성 전략](phase-7-validation.md)
- Phase 8: [마일스톤 및 완료 기준](phase-8-milestones.md)
- Phase 9: [최종 설계 및 구현 인계](phase-9-handoff.md)

## 기록 규칙
확인된 사실 / 문서상 지원 / 가설 / 미결 / 채택된 ADR을 구분한다. 소스 기준 ref와 검증 범위를 명시하며 실행하지 않은 테스트는 통과로 간주하지 않는다. 기존 구현 변경은 아직 승인되지 않았다.
