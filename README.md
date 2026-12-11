# AsterBraid 차세대 (V0.1, 출시 직전 초안)

여러 에이전트가 각자 worktree에서 일하고, **상태·배정·검증·통합은 Python Core(프로그램)가 정하는** AsterBraid의 차세대 버전이다. 기존 AsterBraid(원본 `eb5532f`)를 보존하면서 세 가지를 더했다.

| 구성 | 위치 | 상태 |
|---|---|---|
| Core + 제품 하네스(Claude Code) | `asterbraid/` | 시험으로 확인(full 924 PASS). 기존 CLI·JSON 호환 유지 |
| agy 단독판(Antigravity CLI, **실험**) | `integrations/agy/` | 가짜 agy 시험만. **agy live 미확인** |
| 웹 관제(브라우저, 127.0.0.1 전용) | `integrations/web/` | 브라우저로 확인. 실제 TTY 확인 코드 흐름은 미확인 |
| Paseo 플러그인(Claude 전용, **실험**) | `integrations/paseo/` | 결정론 시험만. **실제 Paseo + Claude 미확인** |

에이전트의 "끝났다"는 작업 완료가 아니다. 검증 증거는 정확한 제출 커밋에 묶이고, 통합은 검증된 커밋만 임시 worktree에서 전체 테스트를 통과한 뒤 반영된다.
무엇이 되고 안 되는지는 **[출시 노트](docs/user/v0.1-release-notes.md)**가 `integrations/capabilities.json` 기준으로 정리한다.

## 요구 사항

[확인] 이 저장소에서 시험한 값이다. 최소 버전은 확인하지 않았다.

| 필요한 것 | 확인한 값 | 비고 |
|---|---|---|
| Git | 2.55.0 (Windows) | 메인 체크아웃 루트에서 사용. 하위 폴더·작업 worktree에서 설치·`ab-agy` 실행은 거부 |
| uv | 0.12.0 | Hook·sched는 `uv run --offline python`으로 돈다. 받아 둔 Python이 있어야 한다(처음이면 `uv python install 3.12`, 사용자 승인 필요한 설치) |
| Python | 3.13(전체 테스트), 3.12(제품 안내), 3.8(legacy·core 호환 시험) | Core는 표준 라이브러리만 쓴다 |
| Node | 24.19.0 | Paseo 플러그인 시험(`node integrations/paseo/test/run.ts`)용. 최소 버전 [미확인] |
| Claude Code | 2.1.331(Mod 회귀 시험에 고정) | 전역 2.1.341에서도 에이전트 frontmatter `effort`를 읽는다(정적 확인) |
| Paseo | 0.20.3 이상(`paseo-plugin.json`) | Paseo 연동을 쓸 때만. 플러그인 기능을 사용자가 켜야 한다 |
| Antigravity CLI(`agy`) | — | agy 단독판을 쓸 때만. 계정 정지 사례가 있다 |
| OS | Windows 11 | 다른 OS는 시험하지 않았다 |

## 설치와 빠른 시작

**이 개발 저장소에는 설치하지 않는다.** 따로 만든 프로젝트(Git 저장소)에 설치한다.

가장 쉬운 방법은 대화형 설치 마법사다. 새 프로젝트(빈 폴더)와 AsterBraid 없이 진행 중이던 프로젝트 둘 다 된다. 질문에 답하면 아래 1·3·4단계를 대신 한다.

```
uv run --no-project python <이 저장소>\setup-asterbraid.py
uv run --no-project python <이 저장소>\setup-asterbraid.py --target <프로젝트 폴더> --agy --web --yes   # 묻지 않고
```

종료 코드: 0 완료, 1 중단, 2 거부(원본 템플릿 저장소 등, 아무것도 하지 않음). 손으로 하려면:

```
# 1. 제품 하네스(Claude) 설치 — 바꿀 내용을 보이고 묻는다(--yes면 묻지 않음)
uv run --no-project python <이 저장소>\asterbraid\asterbraid.py install <프로젝트 폴더>
uv run --no-project python <이 저장소>\asterbraid\asterbraid.py check   <프로젝트 폴더>

# 2. manager 실행(프로젝트 폴더, Claude Code)
claude --agent manager

# 3. 웹 관제(선택) — 한 번 ab-web을 만들고, 그다음은 프로젝트 폴더에서 ab-web(변경은 Windows Terminal/PowerShell에서)
uv run --no-project python <이 저장소>\integrations\web\launcher.py install --target <프로젝트 폴더>
.\ab-web.cmd                            # 프로젝트 폴더(cmd에서는 ab-web). 옵션은 그대로 넘어간다(예: --read-only)

# 4. agy 단독판(선택, 실험) — 하네스를 먼저 설치한 프로젝트에
uv run --no-project --offline python <이 저장소>\integrations\agy\install.py install --target <프로젝트 폴더>
.\.agents\asterbraid\ab-agy.cmd          # 프로젝트 폴더, Windows Terminal/PowerShell
```

- 처음이면 manager가 시작 준비 내용을 보여 주고 확인받는다. 사용법·업데이트·rollback: [`asterbraid/README.md`](asterbraid/README.md), `asterbraid.py --help`.
- Paseo 플러그인 설치는 **수동 절차이고 실측 기록이 없다**: [출시 노트 §2.4](docs/user/v0.1-release-notes.md).
- agy는 **비중요 계정으로, 적은 양만, 자리에 있을 때만** 쓴다.
- 기존 AsterBraid를 쓰고 있다면 [넘어오기](docs/user/migration.md).

## 사용자 문서

| 문서 | 내용 |
|---|---|
| [`docs/user/v0.1-release-notes.md`](docs/user/v0.1-release-notes.md) | 출시 노트: 설치, 사용 가능/불가 표, 알려진 제한, 수동 live 확인 순서 |
| [`docs/user/v0.1-manual-checklist.html`](docs/user/v0.1-manual-checklist.html) | 수동 live 확인 체크리스트(브라우저로 열기, 체크·메모 저장, 결과 복사) |
| [`docs/user/migration.md`](docs/user/migration.md) | 기존 AsterBraid에서 update로 넘어오기 |
| [`docs/user/agy-standalone.md`](docs/user/agy-standalone.md) | agy 단독판 사용·문제 해결·live 확인 안내 |
| [`docs/user/web-dashboard.md`](docs/user/web-dashboard.md) | 웹 관제 사용 안내 |

## 폴더 구조

| 경로 | 책임 |
|---|---|
| `asterbraid/` | 제품 템플릿(Core `sched.py`·`integrate.py`·`verify.py`, 에이전트, 설치기 `asterbraid.py`) |
| `integrations/agy/` | agy 단독판: overlay 설치기, `ab-agy` 실행기, 훅, `LIVE-CHECKLIST.md` |
| `integrations/web/` | 웹 관제 서버·화면(Python 표준 라이브러리) |
| `integrations/paseo/` | Paseo 플러그인·bridge(TypeScript), 사용자 helper `ab_paseo.py` |
| `integrations/capabilities.json` | 모드·공급자별 capability 표(지원 여부의 단일 기준) |
| `tests/` | 제품 검증 코드와 개발용 전체 테스트 실행기 `run_all.py`, 단계 설정 `suites.json` |
| `docs/user/` | 사용자 문서 |
| `docs/*.md`, `docs/adr/` | 설계 기준과 결정 기록(시작은 [`docs/README.md`](docs/README.md)) |
| `docs/asterbraid/` | AI 작업 기록(요구·조사·설계·보고, 게이트 증거 `research/*-gate/`) |
| `.claude/` | **개발용 하네스**(제품 코드가 아니다) |

## 개발자용 테스트

```
uv run --no-project --offline python tests/run_all.py            # fast 계층(기본)
uv run --no-project --offline python tests/run_all.py --tier full  # 전체(legacy·core·mod 포함, 오래 걸린다)
```
- 모든 필수 suite가 종료 코드 0일 때만 `DEV-TESTS PASS`를 출력한다. suite가 없거나 의존성이 빠지면 `DEV-TESTS BLOCKED`(성공 아님).
- 측정값(이 PC): fast 약 6~12분, full 약 60~77분. 시간 제한이 부족하면 `VERIFY_TIMEOUT=900`을 준다. 새 패키지는 설치하지 않는다.
- 제품 sched·verify·integrate·설치기는 이 저장소에서 실행하지 않는다. 독립 임시 Git 저장소에서만 실행한다.
- 커밋은 Conventional Commits. 프로젝트 규칙은 [`CLAUDE.md`](CLAUDE.md).

## 이 릴리스에서 하지 않은 것

agy live 실행 0회, 실제 Paseo + Claude E2E 0회, Codex·Antigravity 혼합(AB-031) 없음, 전체 Web UI·독립 Runtime/HTTP host·직접 실행 어댑터는 범위 밖이다.
출시(태그·배포·`main` 반영)는 사용자가 한다.
