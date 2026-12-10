# ADR-0005 — 모델 및 공급자 라우팅
날짜: 2026-12-10
상태: 사용자 방향 승인. 공급자별 지원 범위와 상세 설정 계약은 미결.
관련: [ADR-0001](0001-integration-direction.md), [ADR-0003](0003-shared-state-and-mode-handoff.md), [ADR-0004](0004-autonomy-and-recovery.md).

## 결정
- Manager 및 각 역할별 provider, model, 추론 강도 설정을 지원 목표로 한다. 지원되지 않는 추론 강도는 명시적으로 표시한다.
- 기존 절약/균형/고성능 및 기본 프리셋을 보존하고 사용자 정의 프리셋과 역할별 fallback 순서를 지원한다.
- OmniRoute는 선택적 연결이며 필수 의존성이 아니다. provider-native 모델 ID, 라우터 alias와 실제 모델을 구분한다. 인증 정보는 설정/로그/상태에 평문 노출하지 않는다.
- 쿼터 소진 및 복구 가능한 오류 시 ADR-0004의 사용자 허용 범위 안에서만 fallback한다. 안전/역할/검증 정책을 완화하지 않는다. 검증자 독립성 및 모델 동일성 판정 기준은 별도 결정한다.
- 실행 중 설정 편집은 기본적으로 다음 에이전트 실행부터 반영한다. 현재 turn/session의 즉시 변경은 공식 인터페이스와 안전성이 검증된 경우에만 허용하며 조용히 세션을 재시작하지 않는다.
- 세 모드의 공통 설정 의미와 legacy Claude 모델 설정을 보존한다. Claude native의 provider 전환/혼합 실행 가능성은 별도 검증하며 동일 지원을 가정하지 않는다.

## 미결
설정 파일 형식·우선순위, 프리셋과 role override 관계, fallback 오류 분류 및 예산/횟수·기본값, 모델/추론 강도 capability 탐지, 검증자 독립성(aliases, 실제 모델, 실행 identity), 공급자별 live change·세션 복구, credential handling, UI 표시와 테스트. 실제 구현/실행 검증 없음.
