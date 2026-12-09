# Phase 2 — 기능·구조 비교 및 호환성 매트릭스
상태: 정적 조사 기반 초안, Phase 4 승인 전. 근거: [Phase 0](phase-0-asterbraid.md), [Phase 1](phase-1-paseo.md).
## 책임의 단일 원본
AsterBraid: 작업 DAG/14상태/슬롯/결정/승인/검증/병합. Paseo: agent/workspace/turn/connection/timeline. 연동: task↔agent 연결, 명령 전달, 권한·capability 확인, 재조정. UI는 읽기 모델이며 state.json을 직접 수정하지 않는다. Paseo agent status와 AsterBraid task status를 동일시하지 않는다.
## 매트릭스
R=기존 코드 재사용 후보, M=최소 수정 후보, N=신규 연동 필요, U=현 단계 동등 지원 불가/미확인. 분류는 후보이며 실제 재사용률 미측정.
| 항목 | 기존 구현 | Paseo 연결 | 분류/주의 |
|---|---|---|---|
| 상태 전이/우선순위/DAG/경로 | sched_rules | CLI JSON | R |
| 상태 저장/잠금/버전 | sched_store/sched | 로컬 공통 Git dir | R |
| 슬롯 | sched next/start | Paseo agent pool은 별도 | R+N; global verifier process cap이 아님 |
| 위험·설계 review | sched/role prompts | 역할 instruction/tool | R+M |
| 작업 등록/배정 | Manager + sched | manager plugin tools/MCP | R+N |
| Worktree | Claude isolation | SDK workspace/worktree 또는 기존 cwd | N; 한 소유자만, base SHA/branch 검증 |
| 제출 | sched submit | 정확한 cwd에서 명령 | R |
| verifier evidence | sched evidence | 배정된 agent identity 연결 | R+N; 이름만 인증되지 않음 |
| 테스트 | verify.py --target --force | server exec | R |
| Stop | Claude Stop | turn.after notification | U (native blocking 동일성), N (명시 게이트) |
| SubagentStop | implementer matcher | role metadata+turn event | U/N 동일 이유 |
| 재작업 | fail/start/sync | agent send/new, attempt mapping | R+N |
| integrate/finalize | Python Git | server 명령 | R; 기존 경쟁 상태 시험 |
| 결정/위임/pause | sched CLI | plugin RPC/user UI | R+N |
| 권한 ask→deny | Claude settings.local | provider-specific policy | M/N/U |
| preview | version/hash/HTML | panel/secure browser | R+N; iframe/native 안전 검증 |
| session tracking | marker+Claude events | Paseo metadata/id/turn | N, marker fallback |
| Mods | 9탭 TS core | React Native screen/panel | N; pure logic 재사용 검토 |
| 모델 | YAML model presets | provider/model config | M/N; 기존 Claude 경로 유지 |
| install/update | asterbraid.py lock | 별도 plugin install | R+N; 하나의 원본/별도 버전 기록 |
| cleanup/recover | sched | Paseo close/archive/worktree | R+N; archive auto cleanup 금지 검토 |
| 테스트 | inherited Python regression | contract + provider smoke | R+N |
| 원격/모바일 | Claude TUI 제한 | Paseo | N, 기존 기능 활용 |
## 공급자별 초기 능력 (실제 인증 아님)
| 능력 | Claude | Codex | OpenCode | Antigravity | Gemini CLI |
|---|---|---|---|---|---|
| Paseo 연결 | SDK | app-server | native | agy ACP | ACP catalog |
| 생성/메시지/워크스페이스 | SDK 공통 요청; 모두 실제 시험 필요 |
| 기존 Claude Hook/Mods | native CLI에서 기존 지원, Paseo session 미확인 | 비동등 | 비동등 | 비동등 | 비동등 |
| 모델 지정 | adapter setModel 소스 확인 | 모델/option 제약 | 관련 테스트 확인 | catalog 문서 | ACP capability |
| 권한 | Claude tool settings 적용 시험 | sandbox/approval 코드 | 정책 시험 | 기본 Full access 위험 | 정책 시험 |
| role instruction/MCP | 전달 여부 provider capability, provider별 시험 |
| session resume | provider별 history와 ID 일치 시험 |
| 보안 인증 | 전부 미검증; 지원한다고 표시하지 않음 |
공급자 지원은 capability tier: read-only role → implementer → verifier → manager 순으로 실제 안전성 검증 후 확대. provider 미지원이면 명확히 거부/제한; 자동 fallback으로 권한이 완화되어서는 안 된다.
## 이벤트와 복구
가능하면 Paseo create idempotencyKey/agentId/metadata 사용. 후보 correlation: repository identity, taskId, pool, attempt, dispatchId, agentId, turnId, expectedSha. dispatch intent 기록 → sched start → create/send → ack를 분리; 장애 사이의 유령 슬롯을 재조회/명시 recover로 조정. 동일 이벤트 중복/역전은 stale attempt 무시, 재연결은 state+agent snapshot 재조회, timeline 이벤트는 알림일 뿐 완료 근거 아님. 이 설계는 가설이며 저장 위치·잠금 계약 Phase 5~6 결정.
## 보안과 비용
사용자 UI/RPC와 agent tools의 권한 분리, agent ID는 서버가 주입·검증, 승인 및 publish 경로를 agent 임의 호출로 열지 않는다. 직접 merge/push 및 state/evidence 변조, worktree 탈출은 기존 취약성 포함 시험. 서버 플러그인은 trusted code이므로 로컬 파일 접근 및 공급망 통제. OS 격리 필요성 별도 ADR. 토큰 절약은 기존 role/profile/cache, Manager idle 정책 보존. 이벤트마다 모델 호출하지 않고 필요한 경우만 wake; 테스트는 기존 의미를 유지하며 중복 실행은 cache 활용.
## 미결
실제 plugin SDK에 필요한 stop/interrupt API와 provider native subagent/Hook 적용, worktree restore/archive 수명, RPC 사용자 인증 경계, version pin 및 Windows/Linux, relay-free 내부망, 모델 프리셋 매핑, 검증 보고 race. 다음 Phase 3에서 후보를 비교하되 확정하지 않는다.
