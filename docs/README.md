# AsterBraid × Paseo 설계 기록

목표: 기존 AsterBraid의 정책과 검증 엔진을 유지하면서 복수 코딩 에이전트를 지원한다. 구현은 설계 승인 이후에만 진행한다.

## 현재 상태
Phase 0~3 조사 및 후보 분석 초안 작성 완료. Phase 4 사용자 논의 진행. [Phase 0~3 재검토](phase-0-3-review.md) 완료(핵심 Python 9개 기준 SHA 일치, 기존 CI 성공 기록 확인). 정적 조사이며 실행 테스트·일부 소스 및 CI 확인은 미완료; 세부 미결은 Phase 4 문서 O-001~006 참조. 제품 코드 변경 없음.

사용자 승인 방향 및 추가 독립 웹 UI 요구: [ADR-0001](adr/0001-integration-direction.md).

독립 웹 UI 통합형 범위 승인: [ADR-0002](adr/0002-standalone-web-scope.md).

공통 상태 및 실행 모드 인계 승인: [ADR-0003](adr/0003-shared-state-and-mode-handoff.md).

자율 실행 및 결정론적 복구 승인: [ADR-0004](adr/0004-autonomy-and-recovery.md).

모델 및 공급자 라우팅 승인: [ADR-0005](adr/0005-model-and-provider-routing.md).

보안 및 권한 단계 승인: [ADR-0006](adr/0006-security-and-permission-levels.md).

Core 중심 Runtime 및 다중 UI 병행 승인: [ADR-0007](adr/0007-core-centered-runtime.md).

모듈 설치 및 프로젝트 관리 승인: [ADR-0008](adr/0008-modular-installation-and-project-management.md).

Paseo 우선 혼합 공급자 MVP: [ADR-0009](adr/0009-paseo-first-mvp.md) (사용자 우선순위 기록, 세부 범위 승인 대기).

## 진행 순서
- Phase 0: [AsterBraid 조사](phase-0-asterbraid.md)
- Phase 1: [Paseo 조사](phase-1-paseo.md)
- Phase 2: [기능·구조 비교](phase-2-compatibility.md)
- Phase 3: [통합 후보 분석](phase-3-options.md)
- Phase 4: [사용자 논의 및 ADR 후보](phase-4-decisions.md)
- Phase 5~9: 사용자 논의 이후 작성

## 기록 규칙
확인된 사실 / 문서상 지원 / 가설 / 미결 / 채택된 ADR을 구분한다. 소스 기준 ref와 검증 범위를 명시하며 실행하지 않은 테스트는 통과로 간주하지 않는다. 기존 구현 변경은 아직 승인되지 않았다.
