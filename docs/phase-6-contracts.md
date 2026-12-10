# Phase 6 — MVP 상세 계약
상태: 구현 기준안, PoC로 검증되지 않은 계약은 후보. 실제 Core baseline 및 Paseo public SDK 근거는 [Phase 0](phase-0-asterbraid.md), [Phase 1](phase-1-paseo.md), [재검토](phase-0-3-review.md). 아래 신규 tool/RPC/ledger 이름은 제안이며 기존 API와 구분한다.

## 1. 기존 CLI 계약 (확인된 명령)
실행은 등록된 canonical main root의 trusted hook 경로에서 고정 Python/uv argv, shell=false, UTF-8. cwd는 명령별 main 또는 등록 worktree. 임의 문자열/명령/환경 변수 전달 금지. sched stdout JSON, exit 0 성공, 2 거부/Busy, 예외/timeout/잘못된 JSON은 실패/불명. stderr 텍스트를 안정적 error enum으로 가정하지 않음.
| 목적 | 실제 명령 (sched.py subcommand) | 실행 위치/주체 |
|---|---|---|
| 초기화/등록 | init; add --id ID --title TITLE --criteria TEXT --paths CSV [--forbid CSV --deps CSV --risk … --profile … --needs-research --needs-design … --preview]; load FILE | Manager, main; load file 경로 및 내용 검증 |
| 조회 | status --json; next --pool research/design/review/preview/approval/implement/verify/merge; snapshot; metrics | bridge/Manager main |
| 배정 | start ID --pool research/design/preview/implement/verify --agent NAME [--replace NAME] | main, bridge; review는 next 결과 기반 별도 배정 기록, start --pool review는 없음 |
| 조사/설계 | done ID --notes FILE [--close]; design-review ID --verifier NAME --verdict PASS/FAIL --notes TEXT | Manager/bound reviewer; close는 브랜치 없는 문서 작업만 |
| 미리보기 | preview ID --file FILE --summary TEXT; approve ID --version N --sha HASH --by BY; revise ID --version N --feedback TEXT --by BY | bound role/사용자; 최신 full hash 확인 |
| 결정 | decide add/answer/adopt/cancel/comment/attach …; decision-policy direct/away/all; away; back; away-review KEY --keep/--redo | 기존 정책, 사용자 권한 분리 |
| 구현 | sync ID; submit ID; notes-dir ID | bound Implementer worktree; sync는 trusted 작업 |
| 검증 | evidence ID --verifier NAME --verdict PASS/FAIL --sha SHA --scope TEXT --notes TEXT | bound Verifier, trusted runner; role/name/SHA 자동 주입 |
| 재작업/운영 | fail ID --reason TEXT; block ID --reason TEXT; unblock ID --reason TEXT; pause; resume; priority ID N; limit POOL N; recover [--reset-running]; cleanup [--dry-run] | Manager/사용자, scope 제한; reset/cleanup 사용자 확인 |
| 전체 시험 | verify.py --target PATH --force | trusted runner, absolute target 및 clean SHA |
| 통합 | integrate.py ID | trusted main; 출력은 텍스트 + state/log, exit 0 MERGED, 2 실패/거부/Busy; 결과 재조회 |
| 최종 반영 | finalize.py (실제 flags M0 --help 확인) | 기존 명시 사용자 기능 유지; 자동 push/PR 없음, plugin V0.1 불필요 |
정확한 flags: [sched.py argparse](https://github.com/ZaRi1l/harness-templates/blob/eb5532f144d9846573f9a095877ea028d880ca11/asterbraid/.claude/hooks/sched.py#L1218-L1316). 기존 명령을 raw agent shell로 전권 제공하지 않는다. timeout은 기존 verify.config(기본 240s)와 lock wait/subprocess 총 시간을 고려하여 설정; plugin hook 30s 안에 테스트 수행 금지. 긴 command job은 10분 agent tool 상한/취소와 분리한 async result 조회 후보.

## 2. 공통 데이터
Canonical project key = host identity + git common dir realpath(Windows case/drive normalization 검증), checkout root 및 integration branch 일치. MVP same host 일반 Git repo만, bare/separate git dir/submodule/remote workspace는 명시 미지원까지 검증. 기존 main_root=common.parent 가정에 맞지 않으면 거부.
기존 state.json/engine version/locks/dashboard.json 그대로. Ledger 후보: common dir/claude-auto/bridge-v1.json 원자 교체 및 별도 process-safe lock, 또는 기존 store 안 별도 versioned namespace; M0 crash proof 후 하나 선택(중복 저장 금지). 로그 필요 시 append-only JSONL, 원본은 ledger+state, dashboard는 projection.
Binding: schemaVersion, projectKey, ownerEpoch, dispatchId(UUID), taskId, role, pool, taskAttempt, assignmentName, expectedSha(optional), baseSha, assignedWorktree/branch, providerId, modelId, configRevision, agentId, serverId, workspaceId, turnId(nullable), promptMessageId(optional), dispatchPhase, updatedAt, resultRef. verifier assignment은 taskAttempt만으로 구분 불가(verify start가 attempts 증가 안 함); dispatchId+assignmentName+SHA로 구분. Agent metadata namespace asterbraid는 관측/찾기용, 인증 근거 아님. marker는 호환 표시용. 사용자/agent가 metadata를 위조할 수 있으므로 trusted ledger와 SDK context.id/cwd/owner 일치 확인.
Dispatch phases (실행 상태만): INTENT, RESERVED, CREATED, PROMPT_PENDING, RUNNING, ATTENTION, FINISHED, UNKNOWN, ABANDONED. 이 값으로 Core task state를 대체하거나 COMPLETED를 생성하지 않는다.

## 3. Ownership와 동시성
Core가 mutable mode ownership을 검사하도록 최소 변경 후보: owner mode, epoch, owner id 및 active operation 기록. Mode acquire는 legacy 실행 종료/미완료 작업 조회 후 사용자 명시. Mode release는 모든 agent/command/merge 정지 또는 정확히 조정된 상태에서만. UI 읽기는 mode와 무관. owner stale/daemon 죽음만으로 agent 종료 확정 금지. 기존 Python command 및 integrate/finalize 경로에 mode/epoch check; 기존 버전이 state를 쓰지 못하게 ENGINE bump와 installer guard 고려. 기존 파일 잠금 순서와 deadlock 테스트(bridge lock을 잡고 long verify/SDK 호출하지 않음). state mutation guard와 ledger CAS/revision을 직렬화한다. old process 또는 same-user shell로 보호 파일을 수정 가능하면 ownership은 보안 경계 아님; §7 필수 집행. Legacy-native에서의 기존 CLI 동작은 regression.
- operationId unique, 동일 operation 재요청은 이전 결과 또는 조회. client expectedRevision/expectedState/expectedSha/expectedDecisionVersion으로 stale 거부; 최종 mutation은 Core 검사. 저장소 진입점마다 처리. unknown commit 결과 재실행 금지.
- publish 임계 구간: 통합 lock 유지, 준비 및 최종 반영에서 task state/branch SHA/criteria/유효 evidence/hold/owner/base/dirty 재검사. Core state lock 아래 publish 검사+ff-only+state 정산 또는 동일 효과의 fencing. 긴 테스트는 state lock 밖에서. 기존 late decision은 MERGING 경고→후속 처리였으나 MVP에서 publish 전 열린 hold는 차단하는 최소 hardening 제안. legacy 의미 변화 테스트 및 기록. 크래시 after_publish는 merge commit proof(journal/base/merged tree/test report/ancestry)로 복구; 임의 ancestor만으로 자동 승인하지 않음.

## 4. 신규 scoped tool 계약 (설계 이름, 실제 SDK 아닌 bridge API)
공통 요청: operationId, taskId(필요 시), expected revision/SHA, validated role payload. project/agent/role/attempt/assignment/권한은 서버에서 바인딩; 사용자 제공 값을 권한 근거로 쓰지 않는다. 응답: ok, code, data, currentRevision, operationId, safeMessage. 코드 OK, REFUSED, BUSY, STALE, UNSUPPORTED, NEEDS_USER, UNKNOWN, INVALID, ENVIRONMENT, TEST_FAILED. 원본 sched exit2는 기본 REFUSED, 구분은 구조화된 Core 확장/확정 state로만.
| 도구 후보 | 허용 호출자/효과 |
|---|---|
| ab_status, ab_next | Manager/읽기 역할; next 조회만 |
| ab_plan_add, ab_decision_open, ab_note | Manager; 사용자 결정 임의 승인 불가 |
| ab_dispatch | Manager, task/pool 선택, role config server resolve; start + create/send |
| ab_report_stage | research/architect/designer/bound reviewer 결과 또는 Manager 중계; 산출물 path/hash 검증, 기존 done/preview/design-review |
| ab_sync, ab_submit | bound Implementer; worktree/branch/path/base/clean 확인; submit 전/후 full verify를 bridge가 명시적으로 수행/기록; 실패면 기존 fail/retry |
| ab_verify | bound Verifier; trusted runner --target worktree --force. test report refs 반환, test 실행을 임의 주장으로 대체 불가 |
| ab_evidence | bound Verifier; SHA/assignment name/role server derived, 직접 의미 검토 notes/scope/verdict. PASS에 정확한 full report 및 verifier 실행 identity 요구 |
| ab_integrate | Manager 요청; trusted runner만 실제 integrate; 자동 user approval/직접 merge 금지 |
| ab_recover_status | Manager/사용자; 불명 실행 조회/안내, 명시 사용자 승인 없이는 reset-running 금지 |
승인·결정 answer/revise/away/all 정책 변경, takeover, force-cancel/cleanup, 모델 설정 수정은 trusted user RPC/CLI 전용. Manager의 adopt는 기존 위임 policy 및 recommendation/ask_user 조건 그대로. UI RPC의 caller context는 Paseo public contract상 paseo만 확인; 모든 agent가 호출 불가라는 추정 금지. 실제 RPC auth/transport 접근성 PoC, 확인 못하면 sensitive mutation은 로컬 trusted CLI로 제한하고 MVP UI에서는 조회/안내만.
tool context agent.id,cwd,workspaceId 확인; history-only open은 tool 주입하지 않음. agent.open.before에서 capabilities.tools/appendSystemPrompt/mcpServers 확인, 누락하면 fail closed. 중복 native tool 사용 및 이중 Agent spawn 제한. tool call 10min 상한을 고려한 장기 job id/result.
 
## 5. Dispatch/수행 흐름
1) Manager next(pool) 읽기, task 선택. role config, active owner, task expected state 및 capability/security 검사.
2) intent 저장, unique assignment 이름 생성, Core sched start 실행(main), 반환 marker/attempt/base 기록. review/Explore는 별도 binding, 기존 슬롯 의미를 유지.
3) Worktree: implement start 시 base SHA가 Core 지정 값과 일치; 새 worktree 1개, retry는 기존 worktree sync 후 재사용. 일반 SDK agents.create는 새 workspace를 만들므로 기존 cwd open→workspace.agents.create 경로 PoC. 필요 시 Paseo의 worktree create를 단일 owner로 전환; autoArchive 및 cleanup 비활성 여부 검증. verifier는 같은 SHA를 read-only inspection하거나 trusted read-only checkout과 대상 worktree full verify; 변경/삭제 금지. research/design/preview는 지정 docs/preview 경로만, Manager main direct product edit 금지.
4) SDK create config.provider='provider/model', parent, cwd/workspace, metadata, agentId/idempotencyKey 가능한 경우. agent.open.before는 즉시 호출될 수 있으므로 identity/policy intent를 먼저 준비. 작업 prompt 없이 create/open 가능하면 cwd/identity/capability를 확인 후 send; 불가 시 launch 전 binding/승인 확인. 주어진 SDK 타입으로 보장되지 않는 동작은 PoC.
5) prompt 첫 줄 기존 marker, task criteria/allowed paths/forbid/design/approved preview, base/head, 역할 지침, 도구 목록. provider-specific role overlay는 native Agent/SendMessage/TaskStop/Hook만 변경. 사용자가 승인하지 않은 design depth/slot/risk 변경 금지.
6) turn.after outcome은 completion/failed/canceled 알림만 enqueue. event id 없으면 stable (ownerEpoch,agentId,turnId,kind) 키; null turnId는 조회 트리거만. exact assignment와 현재 state를 refetch. submission/verify/merge gate가 누락된 상태에서 작업이 끝났다고 하지 않는다. Manager wake는 실행 중이면 coalesce, idle이면 actionable event 하나로 send; 잘못된/늦은 turn은 무시. 별도 AI supervisor/polling 없음.
7) transport timeout/agent open 실패: intent/assignment/agent list/metadata 조회, 발송 여부 불명은 UNKNOWN/사용자 복구; 같은 operation blind retry 금지. provider quota 오류는 V0.1 사용자가 다음 모델/공급자 지정 후 안전하게 재배정. cancel/pause 명시 의미 유지, 자동 재실행 금지.

## 6. 검증/증거/통합의 최소 강화
- 구현 종료 전후 현재 worktree HEAD, clean tracked/untracked 정책, allowed path, exact submitted SHA 확인. 구현자는 자신의 branch 외 변경 금지. submit 직후 VERIFYING이더라도 full verify 실패/누락이면 verifier dispatch 및 merge 차단; 기존 fail 전이 적용. report의 scope=full, commit, status PASS 또는 엔진이 신뢰한 동일 fingerprint cached full SKIP만 허용. verify --force로 fresh 실행 시 보고서를 재확인; no-change SKIP/exit0 alone 불충분. Test 보고서 생성자/경로 권한 및 현재 fingerprint 확인. 시험 중 tree 변경 시 거부.
- Verifier assignment는 고위험/프로파일 max 수 요구, 서로 다른 assignment+실제 session identity 및 implementer와 역할 분리. 모델 alias 동일성은 기존 제한을 보존하며 알려진 동일 resolved model 거부 또는 사용자 명시 정책(검증 독립성 약화 금지). 실제 라우터 모델 모르면 표시하고 제한. 동일 SHA 과거 PASS는 기존 의미를 유지하되 뒤이은 FAIL/교체된 verifier/기준 변경 뒤 유효성 negative test. 실패 후 과거 PASS로 재통합되지 않게 필요한 최소 무효화. 
- 설계 review/preview 승인/hold 및 위임 보존. 승인 version/hash를 payload와 Core 검증에 묶는다. UI preview HTML은 safe sandbox/외부 요청 차단 확인 전 raw injection 금지; 기존 trusted dashboard 경로 사용 또는 user CLI 안내.
- integrate.py의 prepare/임시 detached worktree merge + 전체 verify + exact merged SHA + ff-only 유지. §3 최종 gate 강화. 실패는 원래 branch 유지 및 retry 상태. 테스트/통합 job의 crash는 상태+Git proof를 조정; 성공 단정 금지.

## 7. 필수 보안의 실제 집행
Trust: 로컬 사용자/설치된 plugin/검증된 Core 및 승인된 운영자 신뢰. 모델, agent prompt/input, 작업 checkout의 코드, 출력, metadata는 untrusted. Paseo plugin process 자체 unsandboxed. Provider toolPolicy는 문의된 permission만 제어하고 직접 허용 도구를 막지 못한다. 역할 prompt는 안전 경계 아님.
- admission: provider별 native sandbox/permission/allowlist 또는 실제 제한된 tool bridge/OS wrapper를 테스트. 구현자 own worktree 쓰기 및 허용 git operations만, verifier 제품 code read-only + scratch 제한, manager docs/plan 및 scoped tools만, core files/state/reports/integration/protected refs/credential 쓰기 금지. 공통 Git dir은 linked worktree와 공유되므로 단순 cwd restriction 불충분. 가능하면 trusted broker가 git commit/sync/submit 및 상태 mutation 담당하고 agent에게 필요한 Git/read 접근만 제공. native 제한이 이를 보장 못하면 최소 OS/process/ACL 격리 PoC; 그래도 불가하면 그 역할/공급자는 BLOCKED. V0.1에서 고급 격리 UI는 필요 없으나 안전 집행은 필수.
- 검증/테스트 runner: 테스트가 임의 코드를 실행할 수 있음. 사용자 승인된 테스트 명령이라도 untrusted checkout 실행 시 secrets/authority 접근을 제한하고 결과를 trusted caller만 기록. 격리/신뢰 모델을 명시하고, 전권 same-user execution만으로 악성 코드 방지 주장 금지. Git hooks/config/filter, shell escaping/path symlink/junction, environment inheritance, subprocess child 및 네트워크 정책 확인. allow/deny 실제 부정 테스트가 통과해야 지원 표시.
- provider native tool permission/role policy/OS 격리 중 어떤 경계가 무엇을 강제하는지 evidence 표 작성. plugin disabled/old host/지원 부족이면 launch 차단, 임의 Full access fallback 금지. OpenCode 후속 v2 최소 permission.assert 2.0.29 문서 확인, 실제 release pin.
- credentials는 기존 provider 로그인/env/secret store 이용. token/headers 전체 log 및 snapshot 금지, 사용자에게 redacted diagnostics. 로컬 사용자 외 remote/multiuser는 후속. CLI/UI 민감 command는 접근 권한 검증. 취약한 기존 native 모드는 호환성을 명시하고 보안 보장 과장 금지.

## 8. 설정 및 UI
신규 설정 위치 후보: 프로젝트 .asterbraid/paseo.json 또는 기존 project-local config와 별개 파일(기존 auto.config는 strict unknown key 거부). schemaVersion, roleMap(7 roles: provider/model/thinkingOption/mode 등), allowedProviders, project security capability; secret 금지, default legacy YAML 유지. V0.1 명시 roleMap, 다음 dispatch부터 설정 적용, running immutable configRevision. preset/fallback/live edit 후속. missing role: 명시 미지원/설정 필요, silent default 금지. 모델 catalog 확인은 agent launch 때 필요, polling 안 함.
최소 panel: 프로젝트 root/mode/owner, 작업 상태/대기 이유, role/provider/model/agent link, 제출 SHA/검증/통합 로그 요약, 결정/승인/보류, role config 선택 또는 파일 안내. pause/resume 명령 의미 정확히 표시(전체 stop 아님). 기존 9탭 전체 UI 후속. UI의 progress는 실제 완료 수/전체 등록 수, 누락/동적 추가 표시.
RPC 후보 project.snapshot/query, project.subscribe, user.decision/preview, user.pause/resume, user.roleConfig; user command operationId + expected revision. Snapshot initial+monotonic revision, disconnect→full refetch; no optimistic success. SDK subscriptions require owned list observation; mere subscribe() not sufficient. Use cleanup. No raw shell arbitrary paths.
## 9. 설치·업데이트
M0 pin original source SHA, license & complete installer assets, actual release/SDK/CLI/OS version matrix. Existing install/check/update/rollback lock baseline; plugin manifest version gates, explicit enable plugins (trusted code user consent). Version mismatch refuse writes. Plugin disable/reload must preserve ledger/tasks/worktrees and avoid cleanup/retry. Legacy fallback only after explicit mode release. Migration backup + round-trip tests; no automatic state rewrite. V0.1 local folder/Git install, no registry publishing requirement. 
