# Phase 3 — 통합 방식 후보 분석
상태: 추천안(미승인), Phase 4에서 사용자 결정. [근거](phase-2-compatibility.md).
## 후보 정의
A: AsterBraid의 실행/상태/정책을 Paseo 플러그인 구현물로 이식(핵심 재작성 포함).
B: 기존 Python 엔진/설치 자산 유지, Paseo 공식 plugin server/client를 bridge로 사용; 기존 CLI/JSON/snapshot 활용.
C: Paseo fork에 AsterBraid 내장, upstream 변경 직접 유지.
D: AsterBraid 자체에 Paseo SDK/CLI 어댑터 추가, Paseo UI plugin은 필수 아님.
E: 기존 엔진 + 선택적 Paseo plugin bridge(B)로 시작하고 CLI/MCP 최소 연동(D)을 검증 수단·fallback으로 유지. 별도 상시 서비스/범용 framework는 증거가 있을 때만.
## 정성 비교
높음/중간/낮음은 상대 전망이며 실제 코드 재사용률·성능은 측정하지 않음.
| 기준 | A | B | C | D | E |
|---|---|---|---|---|---|
| 핵심 보존 | 중~낮 | 높 | 중 | 높 | 높 |
| 재사용 전망 | 중~낮 | 높 | 중 | 높 | 높 |
| 기존 영향(작을수록 좋음) | 중~높 | 낮 | 중 | 중 | 낮 |
| 개발 복잡도 | 높 | 중 | 매우 높 | 중 | 중(단계화) |
| 재검증 부담 | 높 | 중 | 매우 높 | 중 | 중 |
| 권한 제어 | 구현에 의존 | 공급자+bridge 한계 | 내부 제어 여지, OS 별도 | 공급자 한계 | 단계별 admission |
| 안정성 | 새 엔진 위험 | 기존 게이트 보존 | upstream 병합 위험 | adapter 의존 | 기존 경로 fallback |
| 공급자 호환 | Paseo 범위 | Paseo 범위 | 직접 유지 가능 | adapter 범위 | capability 제한 명시 |
| Paseo 업데이트 | SDK 대응 | SDK 대응 | fork merge | SDK/CLI 대응 | pin+contract |
| AsterBraid 업데이트 | 이식 동기화 | 기존 installer | 내장 동기화 | 기존 변경 대응 | 기존 원본 유지 |
| 장기 유지 비용 | 높 | 중~낮 | 높 | 중 | 중~낮 |
| 성능/토큰 | 미측정, 중복 위험 | 로컬 CLI overhead | 미측정 | 로컬/RPC overhead | 이벤트 기반, 미측정 |
| 확장성 | Paseo 중심 | bridge 중심 | 높지만 비쌈 | 독립 환경 | 선택적 bridge |
| 사용자 편의 | 높 | 높 | 높 | 중 | 높 |
## Phase 4 범위 변경
[ADR-0001](adr/0001-integration-direction.md)에서 기존 엔진과 Paseo bridge, 혼합 공급자, 기존 UI 기능 동등성을 승인했다. 독립 웹 UI 및 Paseo 없는 실행 경로도 사용자 요구에 추가되었다. 아래 E의 초기 추천은 조사 당시 기록이며, 독립 실행 어댑터/선택적 로컬 host는 신규 요구에 따라 검토한다. 별도 scheduler나 DB 재작성은 여전히 기본 제외.

## 추천 가설 E (실질적으로 B 우선 + D 최소 검증)
Paseo plugin은 실제 UI+server hooks+RPC+process+agent SDK를 제공하므로 fork는 현재 근거 부족. B에서 Python 코드를 plugin 내부에 TS로 복제할 이유 없음. 동일 checkout에서 기존 CLI를 argv로 호출하고 JSON 검증. 서버 plugin이 AsterBraid 관련 workspace에만 tool/role prompt를 붙이고, Manager가 기존 정책에 따라 작업을 배정한다. UI는 snapshot projection, 승인 버튼은 기존 명령 호출. 기존 Claude CLI/Mods 경로 그대로 유지. AsterBraid repo가 정책의 원본, Paseo plugin은 별도 배포 단위(구조/패키징은 미결). 서버를 따로 만들거나 DB를 교체하지 않는다(필요 시 ADR).
### 실행 연결 후보 (아직 확정 아님)
1. Manager가 sched next/start를 그대로 호출하고 plugin tool로 agent create/send; 반환 metadata와 marker 연결. 가장 작은 변경이나 Claude 네이티브 Manager Agent 도구 의존 지침은 adapter-aware role prompt 필요.
2. plugin이 기존 sched 명령을 감싼 dispatch tool을 제공, start→launch를 한 사용자 의미 작업으로 만들고 intent/ack 복구. 추천 검토안: 로직 중복 없이 race 감소.
3. 완전 자동 orchestrator가 next/start를 호출해 AI Manager를 대체: 범위 확대, 판단 책임 변경, 토큰 비용/안정성 회귀 때문에 현재 비추천.
### 대안 폐기 조건
B/E가 불가능한 근거: pinned Paseo SDK에서 필요한 역할 격리·권한·agent launch·재개·UI·identity 중 핵심이 불가능하고, 공식 SDK/CLI/MCP 조합으로도 안전한 대안 없음. 그 경우에만 D 확대 또는 C 최소 fork 검토. 공급자 개별 불가이면 해당 공급자의 역할 제한이 우선.
## 검증 계획 초안
1. 원본 baseline pin + 기존 Python unittest/Mod 테스트/실제 Claude E2E 기록 확보. 변경 전·후 동일 테스트. 기존 통과하지 않으면 원인 구분.
2. bridge fake SDK/CLI 계약: JSON, argv, cwd, timeout, report status, evidence mismatch, malformed/exit1/2, cached full PASS vs scoped/no-change SKIP, stale event.
3. 실제 임시 Git repo: parallel slots, path conflict, DAG, verifier fail, integration fail, preview changed, direct merge/push prevention, shutdown/restart at every dispatch/publish boundary, no duplicate launch.
4. provider별 smoke → role/security → E2E (Claude first, 이후 Codex/OpenCode/Antigravity/Gemini 후보 순서는 Phase 4). 실제 credentials/CLI만 사용.
5. remote reconnect, plugin reload, daemon restart, event duplicate/missing/order, long-running, update/rollback + version gate. 기존 CLI-only regression 항상 유지.
6. 실프로젝트 E2E 및 비용 비교: task 완료/검증 동등성, tokens/requests/time, 실패 복구, 8시간 이상 실행은 후보이며 수치 기준 Phase 8 결정.
## 필수 완료 조건(초안)
실패 검증 통합 불가, 정확한 SHA/criteria 증거, 승인 보안, 단일 상태 원본, legacy CLI 유지, stale/duplicate event 안전, unsupported provider 명시, 모든 안전 필수 테스트 통과. 코드 수정량/재사용률/실제 provider support 수치는 구현 이후 측정.
