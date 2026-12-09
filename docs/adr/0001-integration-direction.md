# ADR-0001 — 독립 엔진, 혼합 공급자, 복수 UI
날짜: 2026-12-10
상태: 방향 승인 (사용자 Phase 4 응답 1~4); 세부 구현 계약 및 출시 범위는 미결.

## 결정
1. 기존 Python 엔진을 최대한 보존하고 Paseo 공식 플러그인 브리지로 연결한다. 기존 Claude Code CLI/Mods TUI도 계속 지원한다. 새 scheduler/DB/포크는 필요성이 입증되지 않으면 만들지 않는다.
2. Manager와 각 역할별로 서로 다른 provider/model을 지정할 수 있는 혼합 공급자를 지원 목표로 채택한다. 단일 공급자 구성도 포함한다. 실제 지원은 capability 및 보안 시험에 의존한다.
3. Paseo 통합 공급자 검증 순서: Claude Code → Codex → Antigravity → OpenCode. Gemini CLI는 이후 후보. 이 순서는 직전 사용자에게 제시한 순서의 승인에 따른 것이다.
4. 기존 Mods의 9탭 전체 기능을 Paseo 플러그인 UI의 최종 동등성 목표로 삼는다. 화면 배치까지 동일할 필요는 없다. 첫 마일스톤의 최소 UI 범위는 별도 결정한다.

## 추가 사용자 요구 (설계 범위 추가, 세부 기술 미승인)
- Paseo 안에서는 AsterBraid 전용 플러그인 관제 UI를 제공한다(정보·제어·결정/승인·모델·작업/에이전트 상태 등 기존 Pane 기능).
- Paseo 없이도 AsterBraid 자체 웹 UI로 관제할 수 있는 독립 실행 경로를 설계한다. Codex와 Antigravity 직접 연동을 우선 고려한다. Claude Code는 기존 TUI 유지. 독립 경로의 공급자 지원 순서/범위는 별도 합의한다.
- 웹 UI만으로 독립 에이전트 실행이 가능해지는 것은 아니다. 직접 실행 어댑터, 세션/이벤트/권한/복구와 사용자 제어 API가 추가로 필요하다. 기존 엔진과 검증 관문을 재사용하고 Paseo의 session runtime을 무조건 복제하지 않는다.

## 구조 후보
공통 AsterBraid Python Core(상태/배정/검증/통합/승인) + 얇은 실행/관제 계약. 세 실행 환경: 기존 Claude Code/Mods, Paseo bridge(실제 실행은 Paseo), standalone host(공식 provider 인터페이스 직접 연동, local web UI). standalone host는 별도 프로세스 필요성의 근거가 생긴 것이지만 상시 서버, DB 또는 별도 범용 프레임워크 채택은 아니다. 선택적 로컬 프로세스 후보. Paseo plugin이 standalone host를 의무 실행하게 하지 않는다. UI 화면 공유 가능성은 React Native/브라우저 차이로 PoC 후 결정; 상태 모델/명령/검증 계약 및 테스트 우선 공유. 하나의 repository에 단일 활성 Manager/실행 소유자, UI 동시 연결과 실행 소유권 구분. 이중 상태 머신 금지.
## 미결
- 독립 웹 UI를 첫 출시 범위에 포함할지, Paseo 검증 후 후속 마일스톤으로 진행할지.
- 웹 UI를 관제 전용으로 둘지, 채팅·실행·중단·재개까지 지원할지.
- 독립 실행 경로의 공식 CLI/SDK/ACP 지원 가능성과 권한 동등성; 실제 PoC 전 지원 확정 금지.
- standalone host/공통 실행 계약/보안/인증/remote access/ownership/배포 및 UI 공유 세부 결정.
- 기존 보안 한계 hardening 범위, 검증·승인 race, 테스트 기준.
## 결과
Paseo는 필수 의존성이 아니라 선택적인 실행 환경이다. AsterBraid의 독립 실행 목표가 추가됨에 따라 Phase 3 E의 '별도 adapter 불필요' 가정은 독립 모드에 한해 재검토한다. 기존 코드 및 테스트는 아직 변경하거나 실행하지 않았다.
