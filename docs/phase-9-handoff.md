# Phase 9 — 최종 설계 및 구현 인계
상태: 설계 기준안 완료, **제품 구현 미시작 / PoC·실행 검증 미수행**. 사용자 최종 구현 승인 및 M0 환경 확인 전 실제 코드 변경 금지. 날짜 2026-12-10.
 
## 1. 한 문장 목표
V0.1은 Paseo에서 기존 AsterBraid의 AI Manager 및 7역할/스케줄링/검증/통합 정책을 보존하고 Claude Code, Codex, Antigravity를 서로 다른 역할의 실제 실행 에이전트로 연결하는 최소한의 실사용 시스템이다. 독립 Web UI/직접 실행/공통 host 등은 장기 목표이며 첫 사용을 지연시키지 않는다.

## 2. 설계 권위와 읽는 순서
1. [README](README.md) 및 [ADR-0009](adr/0009-paseo-first-mvp.md): MVP 범위.
2. [Phase 4 최종 리뷰](phase-4-final-review.md): 충돌 해결 및 우선순위.
3. [Phase 5](phase-5-architecture.md): 책임/모듈 경계/기술 결정 T-01~08.
4. [Phase 6](phase-6-contracts.md): CLI/role/identity/state/dispatch/security/verify/publish/설치 계약.
5. [Phase 7](phase-7-validation.md): AB-001~033 테스트와 release gate.
6. [Phase 8](phase-8-milestones.md): M0~M5 및 이후 release.
7. [Phase 0](phase-0-asterbraid.md), [Phase 1](phase-1-paseo.md), [Phase 2](phase-2-compatibility.md), [Phase 3](phase-3-options.md), [Phase 0~3 review](phase-0-3-review.md): 조사 근거. 이른 문서의 가설/추천과 최신 ADR이 상충하면 ADR-0009 및 최종 리뷰 우선. 확정 요구 변경은 사용자 논의.

## 3. 고정 사실과 미확인 구분
- 원본 기준: https://github.com/ZaRi1l/harness-templates/commit/eb5532f144d9846573f9a095877ea028d880ca11 (asterbraid template, 핵심 Python 9개 SHA 대조 일치). 기존 push tests 성공 2건 확인했으나 상세 로그/전체 tree/E2E 미확인.
- Paseo 조사 기준: https://github.com/getpaseo/paseo/commit/29ef707b628d8aee671e0ac2c47484dd31a2e1ec (package.json main 0.20.3). Plugin SDK, scoped tools, create/send/metadata/workspace, hooks/process/RPC types 확인. 실제 배포 release/설치 버전/Antigravity shim/실행 및 권한 제어 미인증.
- 확인: turn.after nonblocking, agent open hook 30초 문서, tool call 10분 문서, provider toolPolicy는 permission 요청만 답함. plugin 자체 unsandboxed. Native Stop과 동일하다고 구현 금지.
- 설계 후보: ledger 위치, worktree owner, role tool contract, ownership fencing, isolation mechanism. M0 결과로 확정; 불가하면 작은 ADR. API 기능 존재와 실효성 구분.
- 안전상 중요한 미확인 사항: 동일 UID 전권 agent/테스트 실행의 core authority 보호, user RPC auth, provider permissions, old writer/mode handoff, late decision/evidence/publish concurrency. release 차단 조건.
- 원본 라이선스/배포 가능성 확인 전 복사/배포 금지. 사용자 소유 repo라도 라이선스/제3자 의존성 검토. Paseo Apache-2.0(제3자 예외) 확인. upstream 코드 수정/포크 기본 금지.
 
## 4. 구현 에이전트용 작업 시작 지시문 (승인 이후 사용)
먼저 [개발 착수 전 최종 검토](pre-implementation-review.md)를 읽는다. 기존 개발용 AsterBraid를 repo root에 별도 설치/버전 고정하고 제품은 nested template로 분리. 제품 테스트는 독립 Git repo fixture에서 수행한다. 개발용 verify config의 TS/TSX/manifest/role prompt coverage와 실제 Python/TS full suite를 초기부터 검증한다. 원본 회귀의 helpers/타 템플릿 의존성을 M0에서 확인한다.
대상 repo: ZaRi1l/asterbraid. 원본 repo는 읽기 전용. 먼저 현재 docs 및 ADR을 읽고, git 상태·현재 브랜치·기준 source ref·라이선스·전체 파일 목록·기존 CI/테스트를 확인한다.
1) Phase 8 M0만 진행한다. 실제 설치 가능 Paseo release와 공식 Claude/Codex/Antigravity CLI 버전, provider capability를 고정하고 최소 fixture를 사용하여 role scoped tool 및 worktree/권한/RPC/agent create-send-recovery를 확인한다. 실제 실행 비용·인증은 사용자가 허용한 범위만.
2) 발견한 사실, 실행한 명령, 로그의 안전한 요약, 미확인 항목, blocking issue 및 설계와 다른 점을 docs에 기록한다. 실제 실행하지 않은 테스트는 PASS로 쓰지 않는다.
3) M0 결과로 M1~M5 task plan, paths/forbid/deps/criteria 및 acceptance tests를 생성한다. 기존 코드를 유지하며 신규 기능은 최소 파일로 추가한다. 검증자가 실제 근거를 확인한 뒤 다음 gate로 진행한다.
4) 원본 엔진 상태/CLI/테스트 및 Mods를 불필요하게 변경하지 말고, 신규 스케줄러/DB/HTTP host/standalone Web UI/직접 provider adapter/고급 fallback를 V0.1에서 선제 구현하지 않는다. 그러나 필수 권한·승인·evidence·publish 안전 경계는 생략하지 않는다.
5) 테스트 실패/권한 제한/SDK 미지원이면 우회하지 말고 원인과 대안을 보고한다. 기존 Gate를 끄거나 test assertion을 약화해 통과시키지 않는다. 사용자 승인 없이 push/merge into protected branch/release 또는 external service 설치를 수행하지 않는다.
6) 각 단계에서 상태 및 문서 갱신, independent review 및 기존/new tests. 다음 단계의 완료를 미리 주장하지 않는다.
 
## 5. 인수 체크
| 요구 | 근거 | V0.1 완료 판단 |
|---|---|---|
| 기존 Python Core 보존 | ADR-0001/Phase 5 | regression baseline + 최소 변경 |
| 혼합 role/provider | ADR-0001/0005/0009 | 실제 3자 mixed E2E |
| Worktree/검증/재작업/통합 | Phase 6 §§3~7 | exact SHA, independent evidence, full verify/merge PASS |
| 승인/권한 | ADR-0006/Phase 6 §7 | negative tests, unsupported 역할 거부 |
| UI | ADR-0009/Phase 6 §8 | 핵심 관제/제어, 기존 Paseo 채팅 활용 |
| legacy | ADR-0001/0003/0007 | 기존 Claude native install/TUI/CLI 정상, 모드 충돌 차단 |
| 복구 | ADR-0004/0009 | duplicate/unknown/restart safe manual; auto 고도화 이후 |
| 미래 기능 | ADR-0002/0007/0008 | 확장 경계 문서화, 선제 구현 금지 |
 
## 6. 현재 결론
설계 문서와 요구 기준이 준비되었다. 구현 기술의 실효성은 실제 M0~M5에서만 증명할 수 있다. 현재 새 저장소의 제품 코드 변경, 신규 PoC·CI 및 실행 검증은 진행되지 않았다. M0에서 변경할 수 있는 기술 가정은 분명하게 기록하고, 목표/필수 gate 변경은 사용자에게 확인한다.
