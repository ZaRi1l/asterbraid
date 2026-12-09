# Phase 0 — AsterBraid 기존 구조 조사
상태: 정적 분석 완료(부분 미확인 항목 별도). 2026-12-10.
원본: [harness-templates/main/asterbraid](https://github.com/ZaRi1l/harness-templates/tree/main/asterbraid). 조사 후 main HEAD 확인: eb5532f144d9846573f9a095877ea028d880ca11. 재검토에서 핵심 Python 9개 blob SHA가 이 커밋과 일치함을 확인했다. 나머지 파일 전체의 일치 여부는 미확인. 기존 저장소는 수정하지 않았다.

## 목적과 불변 조건
AI는 판단·계획·조정하고 프로그램은 상태·제출·검증·통합을 검사한다. 에이전트 응답 종료는 작업 완료가 아니다. 하나의 작업 상태 원본, 독립 검증, 정확한 커밋에 묶인 증거, 임시 worktree의 통합 전체 테스트, 사용자 승인, 보호 브랜치, 역할 분리, 불필요한 재작성 금지가 핵심이다. 조사·설계 전용 작업은 산출물 확인 후 별도 종료 가능.
## 구조와 실행
| 모듈(asterbraid/.claude/hooks/ 하위) | 책임 |
|---|---|
| sched.py | CLI JSON 명령, 상태 트랜잭션, 배정·제출·결정·복구 |
| sched_rules.py | 14상태 전이, 위험/프로파일, 경로/의존/슬롯, 증거 유효성 |
| sched_store.py | 공통 Git dir, 파일 잠금, 원자 기록, ENGINE 버전 |
| sched_view.py | dashboard.json, 지표·이상·남은 일 |
| verify.py | 대상 트리 판별, 테스트·preflight·fingerprint·캐시·잠금·보고 |
| integrate.py | 임시 detached worktree, 검증·병합·전체 테스트·ff-only 반영 |
| finalize.py | 사용자 주도 로컬 최종 반영 |
| model_config.py | 역할별 모델 파일 수정, 프리셋, 동시 변경 감지, 롤백 |
| asterbraid.py (템플릿 루트) | 설치, 업데이트, check, 백업, rollback (템플릿 루트) |

핵심은 CLI와 Git 기반이다. Manager가 sched next → start → Claude Agent 실행 → 보고/증거 확인 → integrate를 수행한다. 엔진 자체가 AI 프로세스를 생성하거나 항상 떠 있는 자동 스케줄러는 아니다. idle 때 폴링을 반복하지 않는다. Manager는 제품 코드를 직접 수정하지 않는다. Architect는 light/standard/deep 계약과 인수 테스트를, Researcher는 조사·MAP·CONVENTIONS 문서를, Designer는 단일 HTML preview를 만든다. Implementer는 isolation: worktree, 테스트·커밋·submit. Verifier는 제품 코드 읽기 전용, 정확한 SHA, 전체 테스트 및 의미/계약/preview 검토, evidence. Explore는 읽기 전용 위치 탐색. 설계·조사 결과 파일, 요구·보고·INDEX 문서는 Git 추적.

## 상태·배정
PENDING, RESEARCHING, DESIGNING, PREVIEWING, AWAITING_APPROVAL, READY, IMPLEMENTING, VERIFYING, READY_TO_MERGE, MERGING, RETRY, BLOCKED, COMPLETED, CANCELLED. 허용 전이 외 거부(명시적인 복구/조사 종료 예외). 위험 low/medium/high, fast/standard/research/deep 프로파일, 설계 깊이 별도, deep 설계 검토 기본 on. 기본 슬롯 research 2/design 1/preview 2/implement 3/verify 2. verify 슬롯은 대상 작업 수에 가까우며 실제 전체 프로세스 제한과 동일하지 않다. 고위험 기본 verifier 2, 그 외 1; 프로파일과 위험 요구 중 max. 우선순위→등록시각→ID 정렬, 선행 COMPLETED, 경로 겹침, 결정, pause 검사. 구현 경로는 submit diff 검사; forbid도 검사. 구현자 worktree는 Claude가 생성, 통합 worktree는 엔진이 생성. Worktree는 OS sandbox가 아니다.

## 검증·통합
submit: 메인 체크아웃/보호 브랜치 금지, 추적 변경 없어야 함, 새 커밋 존재, 담당/금지 경로 검사. evidence: 배정 verifier 이름과 실제 branch head 및 제출 SHA 일치 확인. valid evidence는 PASS, SHA, 기준 해시, 서로 다른 verifier 이름으로 구성. 기준 해시에 verify.py/config/criteria/승인 preview SHA 포함, timeout_s/lock_wait_s만 변경 시 유지. 동일 제출은 유효 증거 재사용. 실패 → RETRY, 기본 재시도 3 초과 BLOCKED; Manager가 실제 재실행. integrate prepare: clean integration, READY_TO_MERGE, 열린 결정 없음, branch SHA, 유효 증거 수 및 동일 SHA 전체 테스트 보고서(PASS 또는 유효 cached SKIP). 임시 worktree merge 후 verify --force; 실패/충돌은 원본 브랜치 유지. 반영 전 branch/base/dirty 검사, ff-only, 완료 기록. 통합 결과 캐시로 메인 Stop의 반복 테스트 감소. finalize는 사용자 명시 동작, main 자동 push 없음. 통합 중 새 결정은 기존 코드상 MERGING 경고/후속 작업 처리이며 publish 직전 결정 재검사가 없다. 증거·결정 변경 경쟁 상태와 정책 변경 필요성은 재검토 문서 참조.

## Hooks·보안·사용자
settings.json: SessionStart=sched status --brief; Stop=verify; SubagentStop matcher implementer=verify, timeout 300. verify --target PATH --force는 독립 실행. 보고 상태 PASS/FAIL/BLOCKED/SKIP, stop_hook_active loop guard는 실패 exit 2→1일 수 있어 exit code만 보지 않는다. scoped test와 no-change SKIP은 전체 PASS와 다르다.
Allow/Deny/Ask와 role prompt를 혼합: push/PR/비밀 파일 read 거부, 위험 git 및 harness 수정 ask. 직접 git merge가 allow이고 역할 프롬프트가 금지하는 기존 한계; approval --by, evidence verifier 이름은 실제 사용자/프로세스 인증 아님. 권한은 shell/OS sandbox와 다르다. 이 약점을 공급자 이식에서 확대하지 않는다.
decision hold=start는 시작·통합 차단, hold=merge는 통합만 차단. direct/away/all 위임, 복귀 검토, ask→deny 전환은 Claude 설정 의존. preview vN+SHA-256 승인, 오래된/변조 파일 거부, 승인 변경은 증거 무효화. pause는 새 배정 제한, 이미 실행된 작업과 통합을 반드시 중지하는 것은 아님.

## 세션·UI·모델·설치
공통 git dir/claude-auto/state.json이 원본, dashboard.json 읽기 모델, integration 로그·preview·verify report 유지. Mod는 agent.spawn/report/tool.call 등을 관측(문서), marker [auto-task id=… pool=… attempt=…]로 연결; 없으면 미연결. hooks/core.ts는 순수 표시 함수 및 9개 탭(현황,작업,에이전트,승인결정,통합지표,활동,명령,남은 일,모델). 이벤트만으로 상태를 변경하지 않는 것이 설계 원칙. Mod 전체 진입점·테스트 미확보.
model_config.py: implementer/verifier/architect/researcher/designer/Explore 역할의 YAML model만 수정. default opus/sonnet/fable/sonnet/sonnet/haiku; economy haiku/sonnet/fable/haiku/haiku/haiku; balanced sonnet/opus/fable/sonnet/sonnet/haiku; performance opus/fable/fable/opus/opus/sonnet. 구현·검증 별칭 동일 거부. 새 실행부터 적용, 실행/재개 중 모델 강제 교체 아님. 실제 모델은 라우터 뒤에서 다를 수 있음. MD Git 추적, 모델 변경은 clean integration 전 검토/커밋 필요.
설치기 lock hash, 3개 백업, 기존 설정 보호, 중간 실패 복구, update 시 변경된 사용자 파일 보존. ENGINE=2 구버전 쓰기 거부. 기존 모드 유지.

## 테스트·한계
[tests/test_asterbraid.py](https://github.com/ZaRi1l/harness-templates/blob/main/tests/test_asterbraid.py) 1807줄, [test_autonomous.py](https://github.com/ZaRi1l/harness-templates/blob/main/tests/test_autonomous.py) 389줄, [test_verify.py](https://github.com/ZaRi1l/harness-templates/blob/main/tests/test_verify.py) 304줄 확인. 기존 scheduler/integration 회귀를 상속(옛 검증자 배정·설계 검토 gate만 끔), 별도 확장 테스트. 순환/경로/슬롯/동시쓰기/증거/충돌/크래시/미리보기/위임/설치/모델/캐시/timeout 검증. README에는 실제 Claude E2E 기록과 Mod validate/test/typecheck가 명시되나 이번에 실행하지 않았고 전체 트리·CI 로그·E2E 원본 미확보. 재검토에서 해당 SHA의 push tests workflow 성공 2건 확인. 기존 코드는 안정성을 가정하지 않고 계약을 기준으로 보존.
## 근거
[hooks](https://github.com/ZaRi1l/harness-templates/tree/main/asterbraid/.claude/hooks), [agents](https://github.com/ZaRi1l/harness-templates/tree/main/asterbraid/.claude/agents), [skills](https://github.com/ZaRi1l/harness-templates/tree/main/asterbraid/.claude/skills), [installer](https://github.com/ZaRi1l/harness-templates/blob/main/asterbraid/asterbraid.py), [Mod core](https://github.com/ZaRi1l/harness-templates/blob/main/asterbraid/.claude/skills/asterbraid-dashboard/hooks/core.ts).
