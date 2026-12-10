# AsterBraid 차세대 (Paseo 연동) — 프로젝트 공통 규칙

기존 AsterBraid(Python Core: 상태·배정·검증·통합)를 보존하면서 Paseo에서 Claude Code·Codex·Antigravity 등을 역할별 서브에이전트로 실행하는 차세대 버전.
설계 기준: `docs/README.md` → `docs/phase-9-handoff.md` → `docs/phase-8-milestones.md`. 범위 판단은 `docs/adr/0010-agy-native-first.md` → `docs/adr/0009-paseo-first-mvp.md` 순서.

@.claude/asterbraid.md

## 폴더
- 루트 `.claude/`: **개발용 하네스**(원본 `eb5532f` 고정). 제품 코드가 아니다.
- `asterbraid/`: 제품 템플릿(원본 template layout 보존, 제품 `asterbraid/.claude/`는 개발용과 별개).
- `integrations/agy/`: Antigravity 공식 CLI 단독판(native-agy 모드) 산출물.
- `integrations/web/`: 웹 관제 UI(dashboard pane과 기능 동등, Python 표준 라이브러리).
- `integrations/paseo/`: Paseo 플러그인·bridge(후순위).
- `tests/`: 제품 검증 코드와 개발용 전체 테스트 실행기(`tests/run_all.py`).
- `docs/`: 설계·개발 기록. AI 기록은 `docs/asterbraid/`, 제품 사용자 문서는 `docs/user/`.
- 하위 폴더에 별도 Git 저장소를 만들지 않는다.

## 현재 단계
- M0 완료(2026-12-10). **V0.1을 출시 직전까지 진행**한다(D-15·D-23, 계획 `docs/asterbraid/design/2026-12-10-1547-M0-PLAN.md`). 출시·V0.2 착수·agy live 호출은 사용자 확인 뒤.
- 순서(ADR-0010): M0 → M1(Core 이식·보강, 호출자 확인) → agy 단독판 → 웹 관제 UI → Paseo.
- 전체 Web UI(ADR-0002 범위), 공통 Runtime/HTTP host, 직접 실행 어댑터(V0.3), 고급 fallback은 선제 구현하지 않는다. 웹 관제 UI는 pane 기능 동등 범위만.

## 수정 금지 경로
- `D:\personal\purharness\harness-templates` (기존 AsterBraid 원본): 읽기 전용. 그 안에서 파일을 바꾸거나 커밋하지 않는다(테스트는 복사본·임시 폴더에서).
- 루트 `.claude/` (개발용 하네스): 사용자 명시 승인 없이 수정 금지.
- 기존 설계 문서 `docs/*.md`, `docs/adr/`: 에이전트는 읽기만 한다(새 ADR·갱신은 manager가 사용자 확인 후).
- 제품 sched/verify/integrate/installer는 이 저장소(개발 Git common dir)에서 실행하지 않는다. 독립 임시 Git 저장소(저장소 밖 임시 폴더)에서만 실행한다.

## 테스트 실행
- 전체 테스트: `uv run --no-project --offline python tests/run_all.py` (`verify.config.json`의 `test_command`와 같게)
- 실행기는 단계별 필수 suite(Python unittest, TS typecheck/test, plugin 계약 테스트)를 모두 돌리고, 모두 종료 코드 0일 때만 `DEV-TESTS PASS`를 출력한다.
  필수 suite가 없거나 의존성이 빠지면 `DEV-TESTS BLOCKED`(성공 아님). 없는 suite를 성공으로 처리하지 않는다.
- 새 패키지 설치(npm 포함)는 사용자 승인 뒤에만.

## 커밋 규칙
- [Conventional Commits](https://www.conventionalcommits.org/) 형식. scope 예: `core`, `paseo`, `tests`, `devtest`, `docs(asterbraid)`.
- 원본에서 가져오는 커밋(provenance: 원본 SHA·경로 명시)과 변경 커밋을 분리한다.

## 도메인 검토 기준 (verifier가 사용)
- 증거·통합 게이트: 검증 증거는 정확한 제출 SHA·기준에 묶인다. 게이트·assertion을 끄거나 약화·skip해서 통과시키지 않는다.
- 에이전트 turn 완료·Paseo 이벤트는 작업 완료가 아니다. 상태 전이는 Core만 결정한다.
- 공급자 capability/권한을 실제로 확인하지 못하면 지원으로 표시하지 않는다(fail closed, 권한 자동 완화·Full access fallback 금지).
- 비밀 정보(토큰, API 키, 대화 비밀)를 로그·문서·상태에 남기지 않는다.
- 개발용 하네스와 제품의 코드·실행 상태를 섞지 않는다(제품 테스트가 이 저장소의 `.git/claude-auto/`를 건드리면 FAIL).
- 기존 CLI/JSON 출력·legacy Claude 모드 호환을 깨지 않는다. 의도된 hardening 차이는 문서와 테스트로 명시.
- Windows 경로(공백·비ASCII·드라이브 대소문자·junction)와 UTF-8 처리.
- 실행하지 않은 테스트·PoC를 PASS로 기록하지 않는다. 결과는 PASS/FAIL/BLOCKED와 실행 명령·버전으로 남긴다.
