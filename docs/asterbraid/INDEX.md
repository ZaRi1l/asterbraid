# docs/asterbraid 목록

## 남은 일
| 항목 | 상태 | 담당 | 비고 |
|---|---|---|---|
| V0.1 (M1 → N agy 단독판 → W 웹 관제 → M2~M5 Paseo) | 진행 중 | manager | [계획](design/2026-12-10-1547-M0-PLAN.md), [ADR-0010](../adr/0010-agy-native-first.md) |
| M1 남은 것: OWN(구현 중) → PUB·EVID → M1-CLOSE | 진행 중 | manager | 통합 완료: IMPORT·EFFORT·HARNESS |
| N 남은 것: CAPS(OWN 대기) → N-CLOSE | 진행 중 | manager | 통합 완료: HOOKS·OVERLAY |
| W 남은 것: W-CLOSE(게이트·사용자 문서) | 대기 | manager | 통합 완료: SERVER·UI |
| M2 Paseo(Claude-only): SCAFFOLD(구현 중) → RUNNER·GITSAFE·TOOLS·DISPATCH·ATTACH → LIVE, M4-SAFETY | 진행 중 | manager | [M2 설계](design/2026-12-10-1714-M2-DESIGN.md), Codex 제외 근거 [M3-CXPERM](research/2026-12-10-1714-M3-CXPERM.md) |
| D-40 verify timeout_s 240→900 | 사용자 답 대기 | 사용자 | `.claude/` 수정이라 위임 밖 |
| Q2 추가 devDependency, M2-LIVE 예산 원장 `budget init`(TTY) | 사용자 답 대기 | 사용자 | M2 설계 |
| `D:\abpoc-m3\abpoc-a66126d2` 잔여 fixture 삭제 | 사용자 | 사용자 | 안전 검사가 삭제 거부 |
| U-P1~U-P8 (TS 설치, M2 UI 해석, M3 BLOCKED 시 범위, Codex OS 격리, full 재사용·예산, design 슬롯, W 미리보기) | 위임으로 추천안 채택(D-28) | manager | 계획 §13 |
| agy live 실험 | 사용자 있을 때만 | 사용자 | 계정 정지·OmniRoute 확인 먼저 ([위험 검토](research/2026-12-10-1545-AGY-TOS-RISK.md)) |
| V0.1 출시, V0.2 계획 승인 | V01-GATE·V02-PLAN 뒤 | 사용자 | D-23 |

## 문서
| 파일 | 종류 | 상태 |
|---|---|---|
| [reports/2026-12-10-1610-M0.md](reports/2026-12-10-1610-M0.md) | M0 끝 보고 | 현행 |
| [design/2026-12-10-1547-M0-PLAN.md](design/2026-12-10-1547-M0-PLAN.md) | V0.1 전체 작업 계획 | 현행 |
| [research/2026-12-10-1545-AGY-TOS-RISK.md](research/2026-12-10-1545-AGY-TOS-RISK.md) | agy 정지 위험 검토 | 현행 |
| [research/m0-poc/2026-12-10-1533-M0-POC.md](research/m0-poc/2026-12-10-1533-M0-POC.md) | PoC 증거 | 현행 |
| [design/2026-12-10-1452-M0-AGY-PRIO.md](design/2026-12-10-1452-M0-AGY-PRIO.md) | agy 우선순위 비교 | 현행 |
| [research/2026-12-10-1445-M0-AGY-CLI.md](research/2026-12-10-1445-M0-AGY-CLI.md) | agy CLI 확장 기능 | 현행 |
| [research/2026-12-10-1445-M0-AGY-CORE.md](research/2026-12-10-1445-M0-AGY-CORE.md) | Core 공급자 종속 분석 | 현행 |
| [research/2026-12-10-1414-M0-ALT.md](research/2026-12-10-1414-M0-ALT.md) | Playbooks·Orchestrator 재사용 | 현행 |
| [design/2026-12-10-1402-M0-PLAN-M1.md](design/2026-12-10-1402-M0-PLAN-M1.md) | M1 계획(§4 계약·§7 테스트 유효) | 부분 대체됨 |
| [design/2026-12-10-1213-M0-STRATEGY.md](design/2026-12-10-1213-M0-STRATEGY.md) | 테스트 계층·M0 PoC 설계 | 현행 |
| [research/2026-12-10-1118-M0-PASEO.md](research/2026-12-10-1118-M0-PASEO.md) | Paseo 0.20.3·공급자 | 현행 |
| [research/2026-12-10-1136-M0-ENV.md](research/2026-12-10-1136-M0-ENV.md) | 개발 환경·하네스 | 현행 |
| [research/2026-12-10-1118-M0-SRC.md](research/2026-12-10-1118-M0-SRC.md) | 원본 기준선 | 현행 |
| [requirements/2026-12-10-1117-M0.md](requirements/2026-12-10-1117-M0.md) | M0 요구 분석 | 완료 |
