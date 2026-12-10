# ADR-0009 — Paseo 우선 혼합 공급자 MVP
부분 대체됨: 0010-agy-native-first.md (첫 결과물·개발 순서. 필수 안전 항목과 Paseo 설계는 Paseo 단계에서 유지)
날짜: 2026-12-10
상태: Phase 4 방향 확정. 사용자 마지막 논의 후 Phase 5~9 진행 요청을 MVP 방향 승인으로 해석했다. 세부 기술/실제 provider 지원은 PoC 검증 전이며 제품 구현 승인은 별도다.
관련: ADR-0001~0008. 특히 ADR-0007의 Core 중심 장기 방향은 유지한다.

## 사용자 요구
첫 결과물은 Paseo에서 기존 AsterBraid의 작업 분배/역할/검증/통합 로직을 그대로 활용하며 Claude Code, Codex, Antigravity 등의 독립 코딩 agent를 서브에이전트 역할에 배정할 수 있는 간단한 형태가 우선이다. 독립 Web UI와 직접 실행, 복잡한 운영 기능 때문에 첫 사용이 늦어지지 않게 한다. 기존 Claude native 모드 유지.

## V0.1 확정 범위 (기술 세부는 Phase 5~8)
- 기존 Python 엔진, CLI/JSON, Git state, 역할별 지침 및 테스트를 재사용한다. 최소 공통 실행 계약/bridge를 두되 전체 Runtime/API/웹 서버 구축을 선행 조건으로 두지 않는다. 장기 Core 중심 구조와 호환되는 작은 경계를 만들고 필요한 기능만 구현한다.
- Paseo Manager가 기존 scheduler의 배정 결과에 따라 plugin/SDK 도구를 통해 실제 Paseo agent를 생성·메시지 전달한다. role → provider/model 설정을 선택할 수 있게 한다. 구현자는 worktree, 검증자는 해당 제출 SHA 기준, 통합은 기존 engine 경유. 별도의 agent 상태를 task 완료로 해석하지 않는다.
- PoC 순서 Claude Code → Codex → Antigravity, 세 공급자의 혼합 역할 실행 및 검증 완료가 V0.1 목표. Claude-only smoke는 내부 마일스톤이지 사용자 요구 완료가 아님. OpenCode는 다음 확장 후보. 공급자별 안전/권한 capability 미충족 시 무리한 fallback 금지, 명시적 차단 및 일정/범위 재논의.
- UI: Paseo 기본 채팅 및 session 화면 활용. AsterBraid 최소 panel(작업/역할/agent 연결, 상태, 검증 결과, 승인·결정 및 필요한 제어, 역할별 provider/model 설정). 초기에는 설정 파일/CLI로 대체할 수 있는 항목을 과도하게 UI화하지 않는다. 기존 9탭은 후속 완성.
- 필수 안전: 단일 실행 소유자, worktree/commit/path 규칙, 검증자 역할 분리와 호출자 확인, 사용자 승인 게이트, 검증 실패/증거 불일치 통합 금지, provider별 필수 권한 집행, 중복/유실 이벤트 최소 조정, 중단 후 안전한 수동 복구. 자동 복구 고도화는 이후.
- 실제 provider API/SDK, role tool 및 권한 적용, 지원 플랫폼과 설치 버전 확인이 선행 PoC. 기존 테스트/실제 혼합 E2E를 실행하기 전 지원 완료로 표시하지 않는다.

## 완료 조건
Paseo에서 사용자가 Manager에게 일을 지시하고, 예를 들어 Codex Implementer 및 Antigravity/Claude Verifier를 role config에 따라 실행하여, 실패 시 재작업 후 독립 검증 및 통합 테스트를 통과한 경우에만 기존 integration branch에 반영된다. 역할 및 모델 조합은 실제 검증 가능한 경우에만 허용한다. 검증 실패/승인 미완료/SHA 변경/권한 위반/중복 이벤트의 negative test 및 기존 Claude CLI 회귀 시험 필수. 자동화가 아직 못 하는 복구는 명확한 상태와 사용자 조치로 노출한다. 일정/재사용률 실측 없음.

## 후속 범위
V0.2: OpenCode 및 공급자 확장, 9탭 UI 동등성, 공통 Runtime/API/설정 확장.
V0.3: 독립 Web UI 및 직접 실행 adapter, 공통 Runtime 통한 Paseo와 Web UI 병행.
V0.4: 자동 재개/fallback/모델 라우팅 고도화.
V0.5: 고급 sandbox, 원격, 배포 및 멀티 플랫폼.
V1.0: 안정화.
버전 번호 및 상세 마일스톤은 [Phase 8](../phase-8-milestones.md) 기준안 참조. 실제 실행 검증에 따른 변경은 ADR로 남긴다. 초기부터 공통 경계를 고려하되 미래 기능의 선제 구현을 금지한다. 기존 code 변경은 아직 승인되지 않았다.
