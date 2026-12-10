# 개발 착수 전 최종 검토 — 기존 AsterBraid로 AsterBraid 개발
2026-12-10. 상태: 설계 검토 결과 M0 착수 권고. 사용자의 실제 구현 실행 지시는 별도. 제품 코드/실제 PoC/신규 CI 미실행. 검토는 동일 대화의 정적 문서·소스 대조이며 독립 reviewer 실행 결과가 아니다.

## 결론
기존 안정 AsterBraid를 외부에서 고정하여 개발 도구로 사용하는 것을 추천한다. V0.1 Paseo 우선 범위와 Core 중심 장기 방향은 유지. 추가 설계 phase나 선제 Runtime 구현은 불필요. 개발 전 확인할 필수 사항을 아래에 둔다. M0의 실현 가능성·안전성 결과가 나오기 전 M1~M5 완료/일정을 보장하지 않는다.

## 1. 개발 하네스와 제품 하네스 분리 (중요)
- 별도 원본 checkout에서 검증된 버전/커밋(조사 기준 eb5532f)으로 개발용 하네스를 신규 repo root의 .claude/에 설치한다. 원본 installer는 template 자신 및 조상/자손 target을 거부하므로 source checkout과 대상 repo를 서로 독립 경로에 둔다. 현재 사용 중인 다른 안정 버전을 선택한다면 SHA·기존 check/test 결과를 기록하고 변경하지 않는다.
- root .claude/, CLAUDE.md, 개발용 verify/auto config, lock/backup, 개발 git common dir/claude-auto는 개발 하네스의 자산. 새 제품 template는 asterbraid/.claude/ 및 asterbraid/asterbraid.py(Phase 5 경로 후보); 신규 plugin integrations/paseo/. 개발 하네스와 제품 template를 덮어쓰거나 symlink로 공유하지 않는다. 제품 경로는 작업 범위에 포함하되 개발 하네스 변경은 별도 명시 사용자 승인 및 재검증 필요.
- 제품 테스트는 독립적인 임시 git init/clone repo에 설치한다. 개발 repo의 linked worktree만 분리하면 git common dir의 task state와 locks가 공유되므로 제품 실행 fixture로 쓰지 않는다. 개발 작업의 일반 worktree는 기존 하네스가 관리. 제품 installer/check/update/rollback 테스트 대상도 fixture. 현재 활성 개발 하네스에서 제품의 sched/verify/integrate 또는 installer update를 실행하지 않는다. 개발용 설치 및 모델 변경 후 check/lock audit, integration branch clean 확인/커밋.
- 개발용 하네스 버전과 제품 baseline SHA를 각각 기록. 개발 중 제품용 verify.py/criteria가 바뀌어도 개발용 gate가 바뀌지 않아야 한다. 제품이 안정화된 이후에만 사용자 승인된 dogfooding 전환. 원본 harness-templates는 read-only.

## 2. 개발용 검증 설정 보완 (착수 필수)
원본 verify.config.json은 test_command=[{python}, -m, unittest], relevant_prefixes src/,tests/, relevant_suffixes .py, ignored_prefixes .claude/,docs/, ignored_suffixes .md,.pyc, timeout 240, success_pattern ^OK\\b. 이 설정을 그대로 사용하면 TS/TSX/plugin manifest 변경이 자동 relevant 판단에서 누락될 수 있고 Python만 통과해도 제품 전체가 검증됐다고 오인할 수 있다.
- 개발용 root verify.config를 프로젝트에 맞춰 초기 설정(제품 template의 기본 설정은 기존 사용자를 위해 별도 유지). 실제 제품 경로 asterbraid/, integrations/paseo/, tests/, 빌드/manifest/lock/config 및 행동에 영향 있는 역할/skills/prompt Markdown 포함을 검증. ignored_suffixes .md와 ignored_prefixes 설정이 제품 역할 파일을 제외하지 않도록 테스트. 설계 문서만 변경 시 검증 정책은 별도. 필요 시 force full test 명시.
- Python unittest 및 실제 TS typecheck/build/test, plugin contract tests를 하나의 명시적인 project full-test runner(또는 동등한 엄격한 CI + verification contract)에 연결. 모든 필수 명령의 종료 코드 확인 후에만 success marker를 출력, 의존성 부족/누락/skip은 BLOCKED. M0~M1 TS가 아직 없을 때는 stage별 required suite를 명시하며 미존재 suite를 영구 성공으로 처리하지 않는다. test timeout과 worktree 의존성/preflight/CI 환경은 측정하여 설정한다. 원본 timeout 240초를 무조건 늘리거나 줄이지 않는다. 개발용 verify --target fixture 또는 worktree --force에서 정확한 full report/SHA를 확인한다.
- 원본 regression의 의존성 확인: tests/test_asterbraid.py는 test_autonomous를 import하고, tests/test_autonomous.py/test_verify.py는 helpers를 import. helpers.RepoTestCase 기본 template는 verified-parallel-dev, autonomous AutoCase 기본 template는 autonomous-parallel-dev, AsterBraid regression은 template override. 전체 suite는 다른 템플릿이 필요할 수 있다. 세 파일만 복사하여 전체 회귀가 된다고 가정 금지. M0에서 원본 전체 suite 및 실제 CI 명령/fixtures 의존성 확인, AsterBraid에 해당하는 tests/helpers/fixture를 재사용. 원본 전체 baseline은 원본 checkout에서 별도 실행. 타 템플릿 전용 테스트는 범위 기록 후 원본에서 유지; assertion 약화/무단 삭제/새 gate off 금지. 기존 legacy_gates_off는 기존 회귀 케이스 한정이며 새 제품 실행에는 적용 금지.

## 3. 설계 검토의 남은 주요 리스크
| 항목 | 확인/처리 |
|---|---|
| scope | ADR-0009, Phase 5~9 일치: V0.1은 Paseo mixed-provider, 독립 Web/대형 Runtime은 후속. |
| role/verification | 기존 AI Manager 및 7역할, DAG/슬롯/리스크/증거 정책 유지. provider turn 완료는 task 완료 아님. 검증은 실제 SHA + full report + 독립 판정 + merge tree 전체 테스트. |
| provider capability | 실제 배포 Paseo version 및 Claude/Codex/Antigravity 환경은 미인증. M0에서 agent create/send, scoped tools, role/cwd, native permissions, worktree cleanup, restart, user approval RPC를 작은 fixture로 검증. |
| 권한 | toolPolicy는 permission 요청만 제어. same-user 전권 agent 및 테스트에서 Git common dir/state/report 보호를 가정하지 않는다. M0에서 실제 제한 또는 최소 broker/OS/ACL 경계를 증명. 제한 불가 role/provider는 지원하지 않으며 사용자 재논의. |
| 작업 소유권/복구 | single owner, ledger/identity, unknown outcome 재조회, stale/duplicate, publish 직전 hold/criteria/head 재검사. 현재 engine에는 보완 후보가 있음. |
| M0/M1 gate | M0는 read-only source baseline 및 작은 disposable fixture PoC. 필수 capability/권한/라이선스/버전 등 차단 사항을 기록. 결과로 계약을 확정한 후 M1. 사용자 비용/계정/환경 승인 필요. |
| 일정 | 재사용률/소요 시간/비용은 미실측. 전체 MVP의 일정 보장 대신 M0부터 실측하고 다음 stage 계획. |

## 4. 착수 순서
1. 신규 repo clone, 문서와 ADR 확인, 외부 안정 개발용 하네스 설치 및 audit/check, root vs nested 제품 template path 분리.
2. 개발용 검증 명령/관련 경로와 integration branch를 설정하고 기존 test baseline 실행. M0 task 계획은 조사/PoC/검증 위주. M1~M5 전체 구현을 한 번에 지시하지 않는다.
3. M0 evidence 문서: fixed refs/versions/license, 실제 명령, PASS/FAIL/BLOCKED, provider별 role/capability, fixture Git repo, 로그와 보안 경계, 미결 사항 및 필요한 작은 ADR. 비밀 제거.
4. M0 독립 검토 및 사용자에게 결과 공유. PASS 또는 근거 있는 제한/승인 후 M1 진행. 이후 각 stage gate로 진행. 사용자가 처음부터 전 stage를 맡기더라도 release blocker는 우회 금지.
 
## 근거
- [원본 installer](https://github.com/ZaRi1l/harness-templates/blob/eb5532f144d9846573f9a095877ea028d880ca11/asterbraid/asterbraid.py): root 설치, lock, target 범위 제한.
- [기본 verify config](https://github.com/ZaRi1l/harness-templates/blob/eb5532f144d9846573f9a095877ea028d880ca11/asterbraid/.claude/hooks/verify.config.json)
- [test_asterbraid.py](https://github.com/ZaRi1l/harness-templates/blob/eb5532f144d9846573f9a095877ea028d880ca11/tests/test_asterbraid.py), [test_autonomous.py](https://github.com/ZaRi1l/harness-templates/blob/eb5532f144d9846573f9a095877ea028d880ca11/tests/test_autonomous.py), [test_verify.py](https://github.com/ZaRi1l/harness-templates/blob/eb5532f144d9846573f9a095877ea028d880ca11/tests/test_verify.py), [helpers.py](https://github.com/ZaRi1l/harness-templates/blob/eb5532f144d9846573f9a095877ea028d880ca11/tests/helpers.py)
- [Phase 9](phase-9-handoff.md), [Phase 8](phase-8-milestones.md), [Phase 6](phase-6-contracts.md), [Phase 7](phase-7-validation.md).

미확인: 원본 실제 CI workflow 파일 정확한 경로 및 전체 테스트 의존성/실행 결과, 사용자 local 설치 여부, Paseo/provider PoC. 이 검토에서 코드와 테스트 실행은 하지 않았으며 문서만 추가/갱신했다.
