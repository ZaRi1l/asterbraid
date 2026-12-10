# Phase 4 최종 재검토 및 설계 기준 고정
2026-12-10. 사용자 논의 종료 및 Phase 5~9 설계 진행 요청에 따라 ADR-0001~0009를 재대조했다. 별도의 독립 검토자나 실행 시험은 사용하지 않았다. 기존 [Phase 0~3 재검토](phase-0-3-review.md)와 고정된 소스 ref가 근거다.

## 범위 우선순위
현재 요구의 우선순위는 ADR-0009의 Paseo 혼합 공급자 MVP > ADR-0007의 장기 공통 Runtime > 나머지 확장 목표(기능을 폐기하지 않고 구현 시점을 분리). 기존 안전 및 호환성은 모든 버전에 적용. 향후 기능을 위해 필요한 작은 계약을 잡되 미래 구현은 선행하지 않는다. ADR-0009는 사용자 마지막 논의 및 다음 단계 진행 요청을 승인으로 해석했다. 기술 구현과 배포 승인은 별도다.

| 충돌/오류 가능성 | 해소 |
|---|---|
| 독립 Core 중심 vs Paseo-first | Core는 처음부터 업무 상태의 원본. V0.1 실행 조정은 Paseo 플러그인 프로세스에 임시 호스팅; 별도 HTTP Runtime/웹 서버 없음. 이후 동일 인터페이스를 독립 host에서 제공. |
| 혼합 공급자 vs Claude 우선 | Claude-only는 내부 PoC, 첫 출시 목표는 Claude/Codex/Antigravity 혼합 E2E. OpenCode 후속. 지원 안 되는 조합은 금지 및 범위 재논의. |
| 동일 기능 vs 9탭/독립 Web | 업무 정책 동등성은 MVP 필수. UI 9탭/standalone/원격은 이후. 기존 Claude TUI 유지. |
| 기존 코드를 그대로 vs 필수 보안 | 원본 호환/회귀 우선, 필요한 작은 gate 강화만. native provider가 이미 허용한 호출은 toolPolicy가 막지 못함. 실효성 없는 조합의 쓰기/검증 권한은 허용하지 않음. |
| AI Manager vs 새 Runtime | AI가 계획/작업 선택, Core가 배정 가능 여부/검증/통합 판단. Runtime은 실행 전달/결과 수신/재조정만. 별도 AI Supervisor 없음. |
| 종료 이벤트 vs 검증 | Paseo turn.after는 비대기이며 30초 제한. 명시적 commit-bound verify와 evidence/merge 관문 유지. |
| 동시 UI vs 단일 실행 소유자 | 관측/사용자 명령은 여러 UI가 가능하되 동일 프로젝트의 active Manager는 하나. V0.1 legacy와 Paseo의 동시 writer 차단; 향후 mode handoff. |
| 기존 retry vs transport 오류 | task retry는 기존 엔진 의미 유지. 실행 여부 불명은 조회/차단, 무조건 fail/relaunch 금지. 자동 fallback 후속. |
| 다른 provider/model vs 독립 검증 | 실제 호출자/assignment/SHA 검증. 동일 model 금지 기존 규칙을 alias 차이로 우회하지 않음. 실제 모델 식별 불가 시 명시적 제한/확인. |
| 승인 보안 vs late decision 기존 의미 | 기존 MERGING 중 경고를 명시; Paseo MVP는 publish 전 열린 hold/criteria/branch/ownership 재확인 및 직렬화, 기존 CLI 변경 영향은 회귀 검증. |
| 검증 보고서 vs test 신뢰 | 프로젝트 코드와 테스트 자체가 실행 가능한 코드다. 테스트를 trusted job으로 취급하거나 프로세스를 격리하고 보고서/상태 보호. 같은 UID 전권 실행에서 완전한 보안 보장 불가. |
| 저장소 버전 | AsterBraid eb5532f, Paseo 29ef707 (main package 0.20.3) 조사 기준. 실제 release/설치 버전/지원 플랫폼 PoC에서 pin; main 추적 배포 금지. |

## 결론
방향의 모순은 출시 범위와 책임 구분으로 해소했다. 실현 가능성 미확인: provider별 도구/권한, 실제 Git worktree 배치, Paseo SDK session/permission/stop 및 사용자 RPC 인증, 원본 라이선스/전체 CI/E2E, 실행 시간 및 성능. 이러한 항목은 Phase 8 M0의 차단 조건으로 둔다. 제품 코드와 upstream은 수정하지 않았다. Phase 5~9 문서가 세부 기술 설계 기준이며 실험 후 변경 필요 시 ADR/근거 기록.
