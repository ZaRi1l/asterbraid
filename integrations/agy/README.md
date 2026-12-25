# AsterBraid agy 실험판 (native-agy, V0.1-n)

Antigravity 공식 CLI(`agy`)에서 AsterBraid 개발 흐름(manager → 구현·검증 서브에이전트 → Core 통합)을 쓰게 하는 **실험판**이다.
설계: `docs/asterbraid/design/2026-12-10-1645-N-DESIGN.md`.

> **주의 — 실험적이다.** Antigravity에는 원인이 공개되지 않은 계정 정지 사례가 있다. 비중요 계정으로, 적은 양만, 사용자가 자리에 있을 때만 쓴다.
> 지금까지의 확인은 agy를 실행하지 않는 결정론 테스트뿐이다. agy 안에서 실제로 도는지는 `LIVE-CHECKLIST.md`(계정 정상화 확인 전에는 모두 BLOCKED)로 확인한다.
> 신뢰 근거는 Core 게이트(검증 증거·통합·소유권 펜스·high 작업 사용자 확인)다. agy 훅과 `--settings` deny는 조기 차단 보조일 뿐이다.

## 전제
- 대상 프로젝트에 AsterBraid Claude 하네스(`.claude/agents/*.md`, `.claude/asterbraid.md`, `.claude/hooks/sched.py`)가 설치되어 있다.
- Core가 owner 명령을 안다(M1 이후). 모르면 설치기가 `Core가 owner 명령을 모른다(M1 이전). asterbraid.py update 먼저`로 거부한다.
- `git`, `uv`가 PATH에 있다. PATH의 `agy`는 공식 바이너리여야 한다(설치기·launcher는 이를 검증하지 못한다. 사용자 몫).
- 대상은 Git **메인 체크아웃의 루트**다(linked worktree·bare·하위 폴더는 거부). 경로에 `"` `%` `$` `` ` ``·줄바꿈이 있으면 거부한다(훅 명령 인용이 깨진다).

## 설치 · 확인 · 제거
이 저장소에서 실행한다. 설치기는 agy를 실행하지 않고, git add·commit도 하지 않는다.

```
uv run --no-project --offline python <이 저장소>/integrations/agy/install.py install   --target <프로젝트>
uv run --no-project --offline python <이 저장소>/integrations/agy/install.py check     --target <프로젝트>
uv run --no-project --offline python <이 저장소>/integrations/agy/install.py uninstall --target <프로젝트>
```

| 동작 | 종료 코드 | stdout(한 줄 JSON) |
|---|---|---|
| install | 0 성공 / 2 거부 | `{"installed": [바뀐 파일], "unchanged": n, "root": "...", "next": "..."}` (다시 실행하면 `installed: []`) |
| check | 0 정상 / 1 다시 설치 필요 / 2 대상 아님·오류 | `{"ok": bool, "problems": [{"kind", "path"}]}`, 설치 전이면 `problems: ["설치되지 않았다"]` |
| uninstall | 0 성공 / 2 거부 | `{"removed": [...], "kept": [...]}` |

거부는 stderr 한 줄 `[install] 거부: <사유>`다. check의 문제 종류:

| kind | 뜻 | 할 일 |
|---|---|---|
| `missing` | 설치 파일이 없다 | `install` 다시 |
| `modified` | 설치 뒤 손으로 바뀌었다 | 그 파일을 옮기거나 지운 뒤 `install` |
| `stale` | `.claude/agents/*.md`·`.claude/asterbraid.md`가 설치 뒤 바뀌었다(하네스 update 등) | `install` 다시 |
| `root-moved` | 프로젝트 폴더를 옮겼다(훅 명령의 절대 경로가 옛 위치) | `install` 다시 |
| `exclude` | `.git/info/exclude`의 표시 블록이 없거나 바뀌었다 | `install` 다시 |

### 설치하는 것(로컬 전용, 커밋하지 않는다)
- `.agents/agents/<역할>.md` 7개(manager, implementer, verifier, architect, researcher, designer, asterbraid-explore)와 `.agents/rules/asterbraid.md`:
  원본 `.claude/agents/*.md`·`.claude/asterbraid.md`의 본문을 **바이트 그대로** 담고, agy frontmatter(`name`·`description`·`model: inherit`, manager만 `subagent: false`, 역할별 `tools`: manager는 `read_file, edit_file, write_file, run_command, invoke_subagent, manage_task, send_message, schedule`, 나머지는 `read_file, edit_file, write_file, run_command, manage_task`)와 agy 대응표 머리말·역할별 부록만 붙인다. 파일마다 24000바이트를 넘으면 설치를 거부한다.
- `.agents/hooks.json`: 최상위는 훅 이름 `asterbraid` 하나이고 그 아래 PreToolUse(matcher `*`, timeout 10)·Stop(timeout 20) 훅. 최상위가 이벤트 이름인 예전 형식은 agy가 로딩하지 않으며 `check`가 stale로 보고한다. 명령에 이 컴퓨터의 절대 경로가 들어간다.
- `.agents/asterbraid/`: 훅·Core 호출 래퍼·launcher·worktree 어댑터·capability 표(복사본), `ab-agy.cmd`·`ab-agy`, `manifest.json`(설치 파일과 원본의 sha256).
- `<프로젝트>/.git/info/exclude`의 `# asterbraid-agy begin … # asterbraid-agy end` 블록(위 파일과 `/.asterbraid-tmp/`를 Git에서 숨긴다). 블록 밖 줄은 그대로 둔다.

설치 파일은 기계별 절대 경로를 담아서 커밋하지 않는다. 그래서 작업 worktree에도 복사되지 않는다.

### 바꾸지 않는 것
`.claude/`, `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, 사용자 홈(`~/.gemini` 포함)은 쓰지 않는다. 설치기는 `.claude/` 원본을 읽기만 한다.

### 충돌과 되돌림
- Git이 추적하는 파일, AsterBraid가 만들지 않은 파일, 설치 뒤 바뀐 파일이 대상 자리에 있으면 **아무것도 쓰지 않고** 목록과 함께 거부한다.
- 쓰는 도중 실패하면 이번에 쓴 파일을 원래대로 되돌리고 `설치 실패(되돌림)`으로 거부한다.
- 제거는 소유권이 `native-agy`이면 거부한다(먼저 `ab-agy release`). Core 상태를 확인하지 못해도 거부한다. 설치 뒤 바뀐 파일은 지우지 않고 `kept`로 알려 준다.

## 시작과 끝
- 시작: 프로젝트 루트에서 `agy` 대신 `.agents\asterbraid\ab-agy`(Windows) 또는 `.agents/asterbraid/ab-agy`(POSIX). 소유권을 native-agy로 가져올 때 확인 코드를 묻는다.
  launcher(`session.py`)가 펜스·manager 토큰과 세션 `--settings`를 붙여 공식 agy를 대화형으로 한 번 띄운다. 모델·계정 플래그(`--model`, `--login` 등)는 넘기지 않는다(모델은 사용자 설정 그대로).
- `agy`를 그대로 실행하면 읽기·안내만 된다(상태를 바꾸는 Core 명령은 거부).
- **한 저장소에 `ab-agy` 세션은 하나만** 띄운다.
- Claude로 돌아가기: agy 안에서 진행 중 작업의 인계 노트를 남긴 뒤 agy를 끝내고 `ab-agy release`.

## V0.1-n에서 쓸 수 있는 것 / 없는 것

| 쓸 수 있는 것(결정론 테스트로 확인, live 미확인) | 쓸 수 없는 것 / 한계 |
|---|---|
| `install.py install/check/uninstall`(`.claude`·`AGENTS.md`·홈 불변, 로컬 전용) | agy에서 실제로 돈다는 확인(전부 LIVE-CHECKLIST, 계정 정상화 전 BLOCKED) |
| `ab-agy`로 시작·소유권 가져오기·돌려주기(확인 코드) | `agy`를 그대로 실행해서 작업하기(읽기·안내만) |
| 단일 세션 manager + 서브에이전트, `ab.py`로 Core 호출 | 역할별 effort(미지원), 세션 effort 적용 확인, 누적 live 예산 원장(M2 범위, 지금은 사용자가 세는 수동 turn 상한뿐) |
| worktree 어댑터, Claude worktree 이어받기(`--adopt`) | agy branch 모드, agy→Claude 미제출 작업 자동 이어받기 |
| Core 게이트(증거·통합·펜스·high HOLD) — 훅과 무관 | 역할 간 토큰 분리(단일 세션), verifier 읽기 전용 강제, 도구 제한 |
| PreToolUse·`--settings` deny(보조, 미확인) | push 완전 차단, 같은 OS 사용자 상대 보안 |
| Stop 조기 피드백(상한 3), 계정 오류 정지 표식 | 설계 검토 호출자 확인, 위임(away), 관제 화면(웹은 V0.1-w) |
| 역할별 세션(선택, high 거부) | 헤드리스·자동 반복 실행(의도적으로 없음) |

## 계정 오류가 나면
403, service disabled, 할당량, 인증 오류가 한 번이라도 나면 그 자리에서 멈춘다. 재시도하지 않는다. 다음 `ab-agy` 시작은 계정이 정상인지 사용자가 확인한 뒤에만 한다.
