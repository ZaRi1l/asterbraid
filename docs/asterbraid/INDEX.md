# docs/asterbraid 목록

## 남은 일
| 항목 | 상태 | 담당 | 비고 |
|---|---|---|---|
| V0.1 (M1 → N agy 단독판 → W 웹 관제 → M2·M4 Paseo 결정론) | **게이트 완료, 로컬 태그 `v0.1.0`(7335107 뒤 문서 커밋)**. 출시 승인: 사용자 2026-12-11 | manager | [V01-GATE](research/v01-gate/2026-12-11-1015-V01-GATE.md), [출시 노트](../user/v0.1-release-notes.md) |
| push(`integration`, 태그 `v0.1.0`)·`main` 반영 | `integration` 9b331fc까지 push됨. `main` fast-forward는 사용자 | 사용자 | [주말 인계](reports/2026-12-11-1718-WEEKEND-HANDOFF.md) |
| WEB-LAUNCH(ab-web)·SETUP-WIZARD(설치 마법사)·N-AGYFIX2(agy live 결함) | 통합 c3138d6·879fd5b·0d6f8f5 | manager | agy live 재테스트 PASS(1db83d2). 후속: N-DESIGN 계약 개정, run_command 폴백 강화, Stop 훅 실행·`--settings` 효력 live |
| 수동 확인: agy L-2·L-4~L-8·L-11(L-1·L-3·L-9·L-10 PASS 2026-12-11), M2-LIVE, M5, 웹 W-2 | BLOCKED(USER) | 사용자 | [체크리스트 HTML](../user/v0.1-manual-checklist.html). agy는 `D:\personal\tmp\e2e-agy`(저장소 밖)에서 |
| AB-031 3자 혼합 E2E | V0.2 이후로 미룸(D-51, 위임 추천안 A) | manager | V01-GATE §8.1 |
| M2-LIVE 예산 원장(`tests/live/budget.py` 없음) | 사용자 결정 대기 | 사용자 | V01-GATE §7 |
| V0.2 (Antigravity로 개발 전환, hardening 23항목) | 다음 | manager/사용자 | [V02-PLAN](research/v02-plan/2026-12-11-0542-V02-PLAN.md), D-50 |
| V0.2 첫 작업 후보: 개발 verify 훅 290s 한도 vs fast 11~20분 | 계획(sched note) | manager | 훅용·통합용 테스트 명령 분리, SubagentStop이 PASS 보고서를 덮어쓰지 않게. `.claude/` 변경은 사용자 승인 |
| D-40 verify timeout_s | 적용됨(240→900→290, 8c65b1d·a4291f2) | 사용자 | 훅 자체 한도 300초. 통합은 `VERIFY_TIMEOUT=1500` |

## 문서
| 파일 | 종류 | 상태 |
|---|---|---|
| [research/v01-gate/2026-12-11-1015-V01-GATE.md](research/v01-gate/2026-12-11-1015-V01-GATE.md) | V0.1 출시 게이트 증거 | 현행 |
| [research/m1-gate/2026-12-11-0733-M1-CLOSE.md](research/m1-gate/2026-12-11-0733-M1-CLOSE.md) | M1 게이트 증거 | 현행 |
| [reports/2026-12-11-1718-WEEKEND-HANDOFF.md](reports/2026-12-11-1718-WEEKEND-HANDOFF.md) | 주말 인계(agy 재테스트·통합 3건) | 현행 |
| [reports/2026-12-11-0830-OVERNIGHT.md](reports/2026-12-11-0830-OVERNIGHT.md) | 밤사이 진행 보고 | 현행 |
| [../user/v0.1-release-notes.md](../user/v0.1-release-notes.md), [../user/migration.md](../user/migration.md), [../user/v0.1-manual-checklist.html](../user/v0.1-manual-checklist.html) | V0.1 사용자 문서 | 현행 |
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
