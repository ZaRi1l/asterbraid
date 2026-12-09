# ADR-0004 — 자율 실행 및 결정론적 장애 복구
날짜: 2026-12-10
상태: 사용자 방향 승인 (Phase 4, 확장 B안). 상세 정책 및 실현 가능성 미결.
관련: [ADR-0001](0001-integration-direction.md), [ADR-0003](0003-shared-state-and-mode-handoff.md).

## 결정
기존 AI Manager의 계획·판단·작업 배분·병렬 실행·재작업·위임 정책은 유지한다. 별도 AI Supervisor를 도입하지 않고 결정론적 Runtime이 실행 장애 감지, 복구 및 이벤트 기반 Manager 깨우기를 담당하는 확장 방향을 채택한다. Paseo와 standalone의 실제 실행 capability에 따라 적용하며 legacy Claude native의 기존 동작을 깨지 않는다.
- Manager/agent 중단, provider 오류, 쿼터·토큰 소진, 연결 끊김 및 프로세스 재시작에서 업무 상태 복구를 지원 목표로 한다.
- 다른 공급자/model로 자동 전환은 사용자 설정의 허용 목록·역할·권한·비용 범위 내에서만 가능하다. 공식 provider 인터페이스와 사용 조건을 준수하며 제한을 우회하지 않는다.
- 자동 재개/전환은 작업 완료, 검증 PASS 또는 승인으로 간주하지 않는다. 기존 증거/승인 정책과 정확한 SHA gate를 유지한다.
- provider-native session 복구와 업무 상태 복구를 구분한다. 원인 불명, 실행 상태 불명 또는 중복 실행 위험이 있으면 조회·조정 후 사용자 판단으로 넘긴다.
- 사용자 stop/pause/cancel 및 미승인 상태를 장애로 오인하여 재실행하지 않는다. 기존 pause의 의미(새 배정 제한)와 전체 자동복구 중단은 명시적으로 구분한다.

## 세부 정책 후보 (미승인)
- durable dispatch intent/ack, ownership/lease, task/attempt/agent/turn correlation, restart reconciliation.
- 이벤트 병합, stale/duplicate 무시, backoff, 제한된 상태 조회, bounded retry 및 회로 차단, 비용/토큰 상한. 무한 retry 및 빈번한 LLM polling 금지.
- 실행 종료 이벤트는 알림이며 실제 task 완료는 엔진만 결정. Manager가 작업이 있거나 실제 조치가 필요할 때만 깨우고 idle이면 토큰을 소비하지 않는다.
- 자동 fallback은 정책으로 명시적으로 허용된 공급자 순서와 역할의 요구 capability를 검증하고, 안전한 인계가 불가능하면 BLOCKED/사용자 요청으로 처리한다. 자동 전환 기본값 및 예산/횟수는 후속 결정.
- 기존 scheduler의 작업 retry와 transport/provider 장애 재시도는 별도로 모델링할지 검토한다.

## 검증
쿼터/일시 오류, 사용자 중단, 영구 인증 실패, provider capability 부족, 중복/유실 이벤트, crash at dispatch/ack/merge, Manager 재개, 권한·승인 대기, fallback 금지/허용, 예산 소진, 재시작 및 모드 전환을 시험한다. 실제 런타임 검증은 아직 수행하지 않았다.
