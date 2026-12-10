# ADR-0007 — Core 중심 Runtime 및 복수 UI 병행
날짜: 2026-12-10
상태: 사용자 방향 승인. 상세 수명주기/API/배포 계약 미결.
관련: [ADR-0001](0001-integration-direction.md), [ADR-0002](0002-standalone-web-scope.md), [ADR-0003](0003-shared-state-and-mode-handoff.md), [ADR-0004](0004-autonomy-and-recovery.md).

## 결정
- AsterBraid Core와 공통 Runtime이 중심이다. Web UI는 관제/제어 클라이언트이며, Paseo는 선택적 실행 및 UI 어댑터다.
- 공통 API/Runtime은 Paseo와 독립적인 프로세스 수명을 목표로 한다. Paseo 모드에서도 자체 Web UI를 동시에 사용 가능하게 설계한다. 브라우저를 닫아도 작업은 계속 진행된다. Paseo 종료/장애 시 Core와 Web UI는 유지되며 Paseo가 소유한 agent는 상태를 확인하여 복구/중단 처리한다(작업 지속을 무조건 보장하지 않음).
- Claude native/Mods, Paseo plugin, Web UI의 동시 관측/제어를 지원 목표로 한다. 한 프로젝트의 활성 Manager/실행 소유자는 하나이며, 다중 UI 명령은 인증/멱등성/동시성 계약을 따른다. 기존 Claude 단독 모드는 공통 host 없이도 기존 동작을 유지한다.
- 기존 Python 엔진과 작업 상태를 단일 원본으로 유지한다. 공통 Runtime은 실행, 이벤트, 조정, API를 담당하며 새 scheduler/DB로 기존 업무 상태를 중복 구현하지 않는다.
- 개발 방향: 기존 엔진 기준 검증 → 공통 Core/Runtime 및 API·실행 adapter 계약 → Paseo bridge/UI → 자체 Web UI → 직접 실행 adapter. 세부 순서/병렬화는 마일스톤에서 결정한다.

## 미결
공통 host의 시작/종료/재시작 및 자동 실행 방식, 통신/인증/포트, daemon과 plugin의 연결 및 호스트 배치, legacy CLI와의 lock/ownership, 연결 장애/재연결, UI 명령 충돌, 배포 단위 및 provider별 실현 가능성. 실행 테스트 및 제품 코드 변경 없음.
