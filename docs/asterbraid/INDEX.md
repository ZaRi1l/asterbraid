# docs/asterbraid 목록

## 남은 일
| 항목 | 상태 | 담당 | 비고 |
|---|---|---|---|
| V0.1 (M1 → N agy 단독판 → W 웹 관제 → M2~M5 Paseo) | 진행 중 | manager | [계획](design/2026-12-10-1547-M0-PLAN.md), [ADR-0010](../adr/0010-agy-native-first.md) |
| M1 남은 것: M1-CLOSE(게이트: full·py3.8·Claude smoke·AB 추적) | 진행 중 | manager | 통합 완료: IMPORT·EFFORT·HARNESS·OWN·PUB·EVID |
| N agy 단독판 | 코드·게이트 완료, live 전부 BLOCKED(계정) | 사용자 | 통합 완료: HOOKS·OVERLAY·CAPS·AGYFIX, [N-CLOSE](research/n-gate/2026-12-11-0351-N-CLOSE.md), [사용자 문서](../user/agy-standalone.md) |
| W 웹 관제 | 게이트 완료, TTY 확인 2건 BLOCKED(USER) | 사용자 | [W-CLOSE](research/w-gate/2026-12-11-0258-W-CLOSE.md), [사용자 문서](../user/web-dashboard.md) |
| M2 Paseo(Claude-only): DISPATCH(4차 구현) → LIVE(사용자), M4-SAFETY, M5, V01-GATE | 진행 중 | manager | 통합 완료: SCAFFOLD·RUNNER·GITSAFE·TOOLS2·ATTACH. [M2 설계](design/2026-12-10-1714-M2-DESIGN.md) + [개정 2](design/2026-12-10-2313-M2-DESIGN-REV2.md), D-49(EVID 먼저) |
| M2-DESIGN2 작업이 READY에 멈춤 | 사용자 확인 | 사용자 | 문서는 커밋됨(212c397). 앞선 `done --notes`에 파일 아닌 문자열을 넣어 `done --close`가 거부됨(우회 안 함) |
| D-40 verify timeout_s 240→900 | 사용자 답 대기 | 사용자 | `.claude/` 수정이라 위임 밖. 그동안 통합은 VERIFY_TIMEOUT=900 재검증으로 진행 |
| V0.2 결정 U2-1~U2-9 | 사용자 답 대기 | 사용자 | [V02-PLAN](research/v02-plan/2026-12-11-0542-V02-PLAN.md) §4 |
| Q2 추가 devDependency, M2-LIVE 예산 원장 `budget init`(TTY) | 사용자 답 대기 | 사용자 | M2 설계 |
| `D:\abpoc-m3\abpoc-a66126d2` 잔여 fixture 삭제 | 사용자 | 사용자 | 안전 검사가 삭제 거부 |
| U-P1~U-P8 (TS 설치, M2 UI 해석, M3 BLOCKED 시 범위, Codex OS 격리, full 재사용·예산, design 슬롯, W 미리보기) | 위임으로 추천안 채택(D-28) | manager | 계획 §13 |
| agy live 실험 | 사용자 있을 때만 | 사용자 | 계정 정지·OmniRoute 확인 먼저 ([위험 검토](research/2026-12-10-1545-AGY-TOS-RISK.md)) |
| V0.1 출시, V0.2 계획 승인 | V01-GATE·V02-PLAN 뒤 | 사용자 | D-23 |

## 문서
| 파일 | 종류 | 상태 |
|---|---|---|
| [research/v02-plan/2026-12-11-0542-V02-PLAN.md](research/v02-plan/2026-12-11-0542-V02-PLAN.md) | V0.2 계획·후속 hardening 23항목 | 현행 |
| [research/n-gate/2026-12-11-0351-N-CLOSE.md](research/n-gate/2026-12-11-0351-N-CLOSE.md) | V0.1-n 게이트 증거 | 현행 |
| [research/w-gate/2026-12-11-0258-W-CLOSE.md](research/w-gate/2026-12-11-0258-W-CLOSE.md) | V0.1-w 게이트 증거 | 현행 |
| [design/2026-12-10-2313-M2-DESIGN-REV2.md](design/2026-12-10-2313-M2-DESIGN-REV2.md) | M2 설계 개정 2.1 | 현행 |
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
