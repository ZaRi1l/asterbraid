# Phase 0~3 재검토 (2026-12-10)
상태: 소스·문서 재대조 완료, Phase 4 진행 가능. 독립 실행 검증이나 별도 검토자에 의한 검증은 아님. 제품 코드 변경 없음.

## 기준 확인
- AsterBraid 원본 [eb5532f](https://github.com/ZaRi1l/harness-templates/commit/eb5532f144d9846573f9a095877ea028d880ca11): 최초 조회한 Python 핵심 9개(sched, rules, store, view, verify, integrate, finalize, model_config, installer)의 blob SHA를 이 commit과 재대조, 9/9 일치. GitHub Actions push 기준 tests workflow 2건 completed/success 확인. CI 로그·환경·전체 테스트 범위와 E2E 원본은 아직 미확인. 이 대화에서 직접 실행하지 않았다.
- Paseo [29ef707](https://github.com/getpaseo/paseo/commit/29ef707b628d8aee671e0ac2c47484dd31a2e1ec): client index, lifecycle, agent-tools, contracts, providers 문서, ACP base/generic adapter, OpenCode runtime-client 및 tool-policy 소스 재확인. package version 0.20.3은 main 기준으로 배포 릴리스와 구분.
- Phase 0~4 문서 재조회 및 검토. 전체 트리/Antigravity shim/실제 설치 런타임/SDK interrupt 전체 경로는 미확인.

## 주요 발견 및 수정 방향 (미승인)
| ID | 근거 | 의미 및 후속 |
|---|---|---|
| RV-01 | Paseo lifecycle.ts L285-302; hooks.md L677-714 | turn.after는 비대기 알림, 30초 hook 한도. 후속 send 예제 존재하지만 늦은 이벤트/다른 turn/취소에 주의. 240초 테스트를 hook 안에서 blocking하지 않는다. |
| RV-02 | agent-tools.ts L6-24; hooks.md L578-599 | context.agent.id/cwd로 실제 호출자를 얻고 scoped tool 제공 가능. tool call은 10분 상한 및 취소 시 결과 폐기. 긴 통합 작업은 hook/tool lifetime과 분리할지 검토; 명령 재실행 전 결과 조회. |
| RV-03 | sdk/reference.md Tool policy; docs/providers.md L98-146 | toolPolicy는 provider permission 요청에만 적용. provider가 자체 허용한 shell/file call은 보이지 않는다. Paseo tool catalog 제한도 provider별이며 child에 caller 정책이 자동 상속되지 않는다. OS/native sandbox 및 역할별 allowlist, scoped MCP만으로 가능한 범위를 분리. |
| RV-04 | docs/providers.md OpenCode v2 설명 | permission.assert는 2.0.29+로 문서화; 구버전 native tools unchecked 위험. 최소 지원 버전·실제 정책 적용 테스트 필수. runtime-client 실제 소스 확인, v2 tool bridge 전체는 추가 검증. |
| RV-05 | client index.ts L309-338, L483-570 | create idempotencyKey/agentId/metadata와 parent 지원. 타입 존재 ≠ 모든 버전의 재시작 후 idempotency 보장. handle은 run/send/waitForFinish/reload/archive/detach/refresh를 노출, 일반 foreground interrupt/setModel은 해당 handle에서 확인하지 못했다. backgroundWork.stop과 혼동 금지. |
| RV-06 | sched.py L158-208 | start가 메인 체크아웃에서만 실행되고 슬롯/결정/DAG 검증. verify start는 별도 분기라 일반 pause/슬롯 검사와 동일하지 않음. bridge가 추가 scheduler를 만들지 않되 일괄 dispatch 시 중복·경합 계약 필요. |
| RV-07 | sched.py L967-1015, integrate.py L153-205 | 기존 설계는 MERGING 중 새 결정을 열면 경고 및 후속 작업으로 처리; publish 직전 decision 재검사는 없음. 이를 단순 버그로 단정하지 말고 기존 의미 유지 vs 신규 hardening 결정. |
| RV-08 | sched_rules.py L192-220, sched.py L534-555, integrate.py prepare | 기존 evidence는 이름/SHA/기준에 묶인 기록이며 서명된 증거가 아님. 동일 SHA의 과거 PASS와 뒤이은 FAIL/재배정, worktree의 테스트 보고서와 현재 clean tree 일치, criteria 변경 중 통합을 negative test로 확인. 검증 실패 우회 금지. |
| RV-09 | hooks.md L194-238, SDK reference agents.create | 일반 agents.create가 새 workspace를 생성. 기존 worktree의 cwd 사용 및 workspace reuse는 lifecycle/cleanup PoC 필요. AsterBraid의 작업/통합 worktree와 Paseo archive의 소유권 충돌 금지. |
| RV-10 | phase-3-options.md | E는 B에 독립 범용 adapter를 별도로 만드는 의미가 아님. 기존 CLI-only 모드와 bridge 계약 테스트가 기본 fallback이고, 두 실행 경로의 동시 Manager 사용은 명시적 ownership/lease 없이는 금지 후보. |
| RV-11 | public provider docs와 내부 docs/providers.md | ACP base/generic 실제 소스 확인. 내부 provider 안내 일부와 공개 최신 목록이 일치하지 않을 수 있으므로 공급자 registry/설치된 version으로 검증. Antigravity 실제 shim 위치는 이번에도 미확보. |

## 결론
B 중심의 작은 bridge가 현재 가장 합리적인 후보라는 결론은 유지. 아직 생산 환경에서 검증된 아키텍처가 아니며, 기존 엔진을 보존하는 것과 기존의 모든 약점을 그대로 보존하는 것은 구분. 별도 서비스, DB, 새 scheduler, fork는 필요 증거 없이는 도입하지 않는다. 역할별 실행/권한/identity/검증 완료 gate에 대한 최소 PoC를 설계 확정 후 첫 마일스톤에 포함한다.

## 주요 소스
- [Paseo lifecycle](https://github.com/getpaseo/paseo/blob/29ef707b628d8aee671e0ac2c47484dd31a2e1ec/packages/plugin/src/server/lifecycle.ts)
- [Paseo hooks](https://github.com/getpaseo/paseo/blob/29ef707b628d8aee671e0ac2c47484dd31a2e1ec/public-docs/plugins/hooks.md)
- [SDK tool policy](https://github.com/getpaseo/paseo/blob/29ef707b628d8aee671e0ac2c47484dd31a2e1ec/public-docs/sdk/reference.md)
- [OpenCode runtime](https://github.com/getpaseo/paseo/blob/29ef707b628d8aee671e0ac2c47484dd31a2e1ec/packages/server/src/server/agent/providers/opencode/runtime-client.ts)
- [ACP base](https://github.com/getpaseo/paseo/blob/29ef707b628d8aee671e0ac2c47484dd31a2e1ec/packages/server/src/server/agent/providers/acp-agent.ts)
- [AsterBraid sched](https://github.com/ZaRi1l/harness-templates/blob/eb5532f144d9846573f9a095877ea028d880ca11/asterbraid/.claude/hooks/sched.py)
- [AsterBraid integrate](https://github.com/ZaRi1l/harness-templates/blob/eb5532f144d9846573f9a095877ea028d880ca11/asterbraid/.claude/hooks/integrate.py)
