# agy 단독판 사용 안내 (native-agy, 실험, V0.1-n)

Antigravity 공식 CLI(`agy`) 안에서 AsterBraid 개발 흐름(manager → 구현·검증 서브에이전트 → Core 통합)을 쓰는 **실험판**이다.
근거: `docs/asterbraid/research/n-gate/`의 검사 기록, 코드는 `integrations/agy/`, 기능 표는 `integrations/capabilities.json`.

> **먼저 알아 둘 것.** 지금까지의 확인은 **agy를 한 번도 실행하지 않은 시험**(가짜 agy)뿐이다.
> "agy 안에서 실제로 돈다"는 것은 아직 확인하지 못했다(계정 정지 문제, D-26-3). 아래 표의 "지원"은 코드와 시험으로 확인한 범위일 뿐 agy live 동작이 아니다.
> Antigravity에는 원인이 공개되지 않은 계정 정지 사례가 있다. **비중요 계정으로, 적은 양만, 자리에 있을 때만** 쓴다.

## 1. 설치

필요한 것: 프로젝트가 Git **메인 체크아웃의 루트**이고(작업 worktree·하위 폴더 불가), AsterBraid Claude 하네스가 이미 설치돼 있어야 한다(`.claude/hooks/sched.py`, `.claude/agents/*.md`, `.claude/asterbraid.md`). `git`, `uv`가 PATH에 있어야 하고, PATH의 `agy`는 **공식 바이너리**여야 한다(설치기가 검증하지 못한다).

AsterBraid 개발 저장소에서 실행한다(설치기는 agy를 실행하지 않고, `git add`·commit도 하지 않는다).

```
uv run --no-project --offline python <AsterBraid 저장소>\integrations\agy\install.py install   --target <프로젝트 폴더>
uv run --no-project --offline python <AsterBraid 저장소>\integrations\agy\install.py check     --target <프로젝트 폴더>
uv run --no-project --offline python <AsterBraid 저장소>\integrations\agy\install.py uninstall --target <프로젝트 폴더>
```

- 설치되는 것(로컬 전용, 커밋하지 않는다): `.agents/agents/` 역할 7개, `.agents/rules/asterbraid.md`, `.agents/hooks.json`, `.agents/asterbraid/`(훅·`ab.py`·`ab-agy.cmd`·`ab-agy`·`session.py`·`manifest.json` 등), 그리고 `.git/info/exclude`의 표시 블록(위 파일을 Git에서 숨긴다).
- 웹 관제 실행 파일 `ab-web.cmd`·`ab-web`(프로젝트 루트, 자기 exclude 블록)도 함께 만들고, `check`·`uninstall`도 같이 처리한다(JSON의 `web` 키). 프로젝트 폴더에서 `ab-web`으로 웹 관제를 켠다([웹 관제 안내](web-dashboard.md)). 같은 이름의 다른 파일이 있거나 경로에 `!` `^` `&` `|` `<` `>`가 있으면 설치 전체를 거부한다. ab-agy는 시작할 때 이 안내를 한 줄로 보여 준다.
- 쓰지 않는 것: `.claude/`, `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, 사용자 홈(`~/.gemini` 포함).
- 설치 파일에는 이 PC의 절대 경로가 들어간다. 프로젝트 폴더를 옮기면 `check`가 `root-moved`를 알리므로 `install`을 다시 한다. 다시 실행해도 안전하다(바뀐 게 없으면 아무것도 쓰지 않는다).
- `check` 종료 코드: 0 정상 / 1 다시 설치 필요 / 2 대상 아님. 문제 종류: `missing`(없음), `modified`(손으로 바뀜: 그 파일을 옮기거나 지운 뒤 `install`), `stale`(`.claude/agents`·`asterbraid.md`가 바뀜: `install` 다시), `root-moved`, `exclude`.
- 경로에 `"` `%` `$` `` ` ``·줄바꿈이 있으면 설치를 거부한다(훅 명령 인용이 깨진다). 공백·한글은 괜찮다(시험함).
- `uninstall`은 소유권이 native-agy이면 거부한다. 먼저 `ab-agy release`. 설치 뒤 바뀐 파일은 지우지 않고 `kept`로 알려 준다.

## 2. 실행

**지원 셸: Windows Terminal + PowerShell**(cmd도 같은 `.cmd`로 동작하나 시험은 PowerShell 기준). **프로젝트 폴더(루트)에서** 실행한다.

```
cd <프로젝트 폴더>
.\.agents\asterbraid\ab-agy.cmd
```

(`agy`를 그대로 실행하면 읽기·안내만 된다. 상태를 바꾸는 Core 명령은 거부된다. 작업은 반드시 `ab-agy`로 시작한다.)

**Git Bash는 지원하지 않는다.** Git Bash(mintty)는 `isatty()`가 거짓이라 `ab-agy`가 "대화형 터미널이 아님"으로 보고 시작 전에 거부한다
(`[ab-agy] 거부: 대화형 터미널에서 실행한다`, 시험으로 확인). 소유권 확인 코드를 사람이 직접 입력하는 것이 안전 장치라 우회하지 않는다. Claude 같은 에이전트가 띄운 셸도 같은 이유로 거부된다.

시작 순서(모두 agy가 뜨기 **전**에 거부될 수 있다):

1. 처음 한 번 위험 고지가 나온다. 동의하면 `yes`를 친다(기록: `.asterbraid-tmp/_agy/ack.json`).
2. 소유권이 `legacy-claude`이면 Core가 확인 코드를 묻는다. 화면의 코드를 이 터미널에 직접 친다. 이미 native-agy가 소유 중이면 토큰만 새로 받는다.
3. `ab-agy`가 펜스·manager 토큰을 **환경 변수로만** 넘기고, 고정된 인자(`--agent manager --settings …`)로 공식 agy를 대화형으로 한 번 띄운다. 모델·계정 플래그(`--model`, `-p`, `--login` 등)는 넘길 수 없다.

| 명령 | 뜻 |
|---|---|
| `ab-agy.cmd [start] [--effort low\|medium\|high\|xhigh] [--conversation ID] [--dry-run]` | manager 단일 세션 시작. `--dry-run`은 agy를 띄우지 않고 인자·소유자만 보여 준다 |
| `ab-agy.cmd role <역할> --task <작업 ID> [--effort …]` | 역할별 세션(선택). §4 |
| `ab-agy.cmd release [--confirm-stopped]` | 소유권을 Claude(legacy-claude)로 돌려준다. 먼저 진행 중 작업의 인계 노트를 남긴다 |
| `ab-agy.cmd status` | 소유권·설치·capability 상태(읽기 전용) |
| `--ack-account-error` | 계정 오류가 기록된 뒤 **계정이 정상인지 직접 확인하고** 다시 시작할 때만 |

규칙: **한 프로젝트에 `ab-agy` 세션은 하나만** 띄운다. agy 안에서 `ab-agy`를 다시 실행하지 않는다(중첩 거부). 헤드리스·무인 반복 실행은 일부러 없다.
Claude로 돌아갈 때: agy 안에서 인계 노트를 남기고 agy를 끝낸 뒤 `ab-agy.cmd release`.

> 확인 못 한 것: 확장자 없는 `ab-agy`(POSIX용)를 PowerShell에서 바로 부르는 방식. 위처럼 `ab-agy.cmd`를 명시한다.

## 3. 쓸 수 있는 것 / 없는 것

`integrations/capabilities.json`의 native-agy 행 18개와 같다. 표시: **지원**(supported: 실행 근거가 있음) / 부분 지원(partial) / **미지원**(unsupported: 하지 못함) / **미지원(적용 확인 안 됨)**(unverified: 아직 실행으로 확인 못 함).
**native-agy 행 중 `supported`는 2026-12-11 live로 확인한 3개(session-effort·project-hooks-load·pretooluse-deny)뿐이다.** `unverified`를 지원으로 읽지 않는다(`ab-agy status`가 같은 표시를 보여 준다).

| 기능(capability) | 값 | 표시 | 의미 |
|---|---|---|---|
| per-role-effort | unsupported | 미지원 | 서브에이전트에는 effort 설정이 없다. 모든 역할이 세션 effort 하나를 공유한다 |
| session-effort | supported | 지원 | `--effort high`가 배너와 `/effort`에 보였다(live 2026-12-11, L-9) |
| project-hooks-load | supported | 지원 | `.agents/hooks.json`(최상위가 훅 이름 `asterbraid`)이 `/hooks`에 PreToolUse·Stop으로 보였다(live 2026-12-11) |
| pretooluse-deny | supported | 지원 | `.env` 읽기가 훅 deny(R-SECRET-FILE)로 막혔다. 규칙에 안 걸리면 `{"decision":"allow"}`를 낸다(`{}`는 agy 1.5.29가 거부로 처리)(live 2026-12-11) |
| hook-fail-closed | unsupported | 미지원 | PreToolUse 훅 오류는 agy 1.5.25부터 fail-open. 훅은 보조이고 신뢰 근거는 Core 게이트다 |
| stop-continue-gate | unverified | 미지원(적용 확인 안 됨) | 보고서 없이 끝내면 계속시키는 Stop 훅(상한 3). 발화 여부 미확인(L-4) |
| settings-deny | unverified | 미지원(적용 확인 안 됨) | `--settings` deny 규칙의 효력·전역 설정과의 병합 미확인(L-2) |
| subagent-branch-worktree | unverified | 미지원(적용 확인 안 됨) | agy branch 모드. 기본은 `worktree.py` 어댑터를 쓴다(L-8) |
| subagent-tool-restriction | unverified | 미지원(적용 확인 안 됨) | overlay는 역할별 `tools`를 적는다(manager: `invoke_subagent`·`send_message` 포함). 적은 목록이 다른 도구를 막는지는 미확인 |
| read-only-enforcement (verifier) | unsupported | 미지원 | verifier의 읽기 전용 강제 불가(run_command가 파일을 쓸 수 있다) |
| manager-token-isolation | unsupported | 미지원 | 단일 세션이라 서브에이전트도 manager 토큰 환경 변수를 받는다 |
| verifier-token-isolation | unsupported | 미지원 | 같은 세션의 다른 역할이 토큰 파일·대화 기록을 읽을 수 있다 |
| design-review-caller-check | unsupported | 미지원 | 설계 검토 판정의 호출자 구별 불가 |
| delegation-away | unsupported | 미지원 | 자리 비움 위임은 Claude 전용 |
| sandbox-core-writes | unverified | 미지원(적용 확인 안 됨) | agy 샌드박스에서 git·Core가 `.git`을 쓸 수 있는지 미확인(L-5) |
| tty-proof-isolation | unverified | 미지원(적용 확인 안 됨) | 에이전트가 확인 코드를 입력할 수 없는지 미확인(L-6) |
| account-error-stop | unverified | 미지원(적용 확인 안 됨) | Stop의 error 필드에 계정 오류가 실리는지 미확인(L-4) |
| high-risk-user-hold | unverified | 미지원(적용 확인 안 됨) | high 위험 통합의 사용자 확인은 Core가 강제하나, 실행 근거가 아직 표에 없다 |

정리하면 지금 **확인된 것은 "프로그램 쪽 동작"**이다(설치·거부 조건·launcher 인자·훅 규칙·worktree 어댑터, 모두 가짜 agy 시험). 사용할 수 있는 것과 한계:

| 쓸 수 있는 것(결정론 시험으로 확인, live 미확인) | 쓸 수 없는 것 / 한계 |
|---|---|
| `install.py install/check/uninstall`(`.claude`·`AGENTS.md`·홈 불변, 로컬 전용) | agy에서 실제로 돈다는 확인(전부 BLOCKED, §7) |
| `ab-agy`로 시작·소유권 가져오기·돌려주기(확인 코드) | `agy`를 그대로 실행해서 작업하기(읽기·안내만) |
| 단일 세션 manager + 서브에이전트, `ab.py`로 Core 호출 | 역할별 effort, 세션 effort 적용 확인, 누적 live 예산 원장(§7) |
| worktree 어댑터, Claude worktree 이어받기(`--adopt`) | agy branch 모드, agy→Claude 미제출 작업 자동 이어받기 |
| Core 게이트(검증 증거·통합·펜스·high HOLD). 훅과 무관하게 성립 | 역할 간 토큰 분리, verifier 읽기 전용 강제, 도구 제한 |
| PreToolUse·`--settings` deny(**보조**, 미확인) | push 완전 차단, 같은 OS 사용자 상대 보안 |
| Stop 조기 피드백(상한 3), 계정 오류 정지 표식 | 설계 검토 호출자 확인, 자리 비움 위임, 관제 화면(웹 관제는 별도 `docs/user/web-dashboard.md`) |
| 역할별 세션(선택, high 위험 작업 거부) | 헤드리스·자동 반복 실행(의도적으로 없음) |

신뢰 근거는 **Core 게이트**다. 훅이 전혀 돌지 않아도 증거·통합·소유권 펜스·high 확인은 그대로 성립한다. 훅과 deny는 일찍 막아 주는 보조다.

## 4. 역할별 세션과 effort

- 기본은 **단일 세션**이다. `ab-agy`가 manager 에이전트 하나를 띄우고, manager가 구현·검증 등을 서브에이전트(`model: inherit`)로 돌린다. 역할은 7개: manager, implementer, verifier, architect, researcher, designer, asterbraid-explore(manager와 explore는 역할별 세션 대상이 아니다).
- **effort는 세션 하나에만** 준다: `ab-agy.cmd --effort high`(`low|medium|high|xhigh`). 역할마다 다른 effort는 **미지원**이다. 시작할 때 `세션 effort: … — capability session-effort: 지원`이 찍힌다. agy TUI의 `/effort`로도 볼 수 있다(live 2026-12-11 확인).
- 역할별 세션(선택): manager가 준 지시문(첫 줄 marker)을 새 세션에 붙여 넣어 한 역할만 돌린다.
  `ab-agy.cmd role verifier --task <작업 ID>` (역할: implementer, verifier, architect, researcher, designer).
  먼저 manager 세션으로 소유권을 가져온 상태여야 하고, 이 세션에는 manager 토큰이 없다. **high 위험 작업은 거부**된다(단일 세션에서 진행하고 통합은 사용자 확인을 받는다).
- 모델은 사용자 설정 그대로다. 런처는 `--model`을 넘기지 않는다.

## 5. 문제 해결: `[ab-agy] 거부: …`

모든 거부는 agy를 띄우기 전이다(종료 코드 2). 같은 문구가 나오면 아래를 본다.

| 메시지(앞부분) | 원인 | 해결 |
|---|---|---|
| `대화형 터미널에서 실행한다` | stdin/stdout이 TTY가 아님(Git Bash, 파이프, 에이전트 셸) | Windows Terminal + PowerShell에서 직접 실행 |
| `메인 체크아웃이 아니다(…)` | 하위 폴더·작업 worktree에서 실행, 또는 설치 경로가 루트가 아님 | 프로젝트 **루트**에서 실행 |
| `AsterBraid Core가 없다: .claude/hooks/sched.py` | 하네스 미설치 | 하네스를 먼저 설치 |
| `설치 경로에 쓸 수 없는 문자가 있다` | 경로에 `" % $ ` ! ^ & \| < >`·줄바꿈 | 그런 문자가 없는 폴더로 옮겨 다시 설치 |
| `설치가 맞지 않다(modified, stale, …)` | 설치 뒤 파일·원본이 바뀜, 폴더 이동 | 안내된 `install.py install --target …` 다시 실행 |
| `Core가 owner 명령을 모른다(M1 이전)` | 대상 프로젝트의 Core가 오래됨 | `asterbraid.py update` |
| `이미 AsterBraid agy 세션 안이다(중첩 실행 금지)` | agy 세션 안에서 `ab-agy` 실행 | 하지 않는다. 새 터미널에서 실행 |
| `agy를 PATH에서 찾지 못했다` | Antigravity CLI 미설치/PATH 없음 | 설치 확인 |
| `uv를 PATH에서 찾지 못했다` | 훅·Core 실행용 uv 없음 | uv 설치 확인 |
| `agy 실행 파일이 프로젝트 루트 안에 있다` / `현재 폴더(cwd) 안에 있다` | 해석된 `agy`가 프로젝트 또는 현재 폴더 안 파일(Windows는 현재 폴더를 먼저 찾는다 → 저장소가 심어 둔 가짜 agy 방지) | 공식 agy를 프로젝트·현재 폴더 밖에 설치하고, 프로젝트 폴더에서 실행 |
| `agy 실행 파일 경로가 상대 경로다` / `상대 PATH 항목(.)에서 나온다` | PATH에 `.`·빈 항목·상대 경로가 `agy`를 제공 | 그 PATH 항목을 제거 |
| `계정 오류가 기록됐다(<패턴>, <시각>)` | 이전 세션의 훅이 403·할당량·인증 오류를 기록 | **계정이 정상인지 직접 확인한 뒤** `--ack-account-error`로 시작. 확인 전에는 시작하지 않는다 |
| `위험 고지에 동의하지 않았다` | 첫 실행 고지에 `yes`가 아닌 입력 | 다시 실행해서 `yes` |
| `Paseo가 소유자다…` | Paseo가 소유권을 가짐 | Paseo 쪽에서 release |
| `소유권 처리가 거부됐다(사유는 위 Core 출력)` | 확인 코드 오입력·시간 초과 등 | Core 출력을 읽고 다시 |
| `high 위험 작업은 역할별 세션을 쓰지 않는다` | `role` 대상이 high | 단일 세션으로 진행 |
| `먼저 ab-agy로 소유권을 가져온다` | `role`을 소유권 없이 실행 | `ab-agy.cmd`(manager)로 먼저 시작 |

주의:
- **홈 폴더나 드라이브 루트에서 `ab-agy`를 실행하면 정상 `agy`도 거부된다.** agy가 보통 홈 아래(`%USERPROFILE%\AppData\Local\…`)에 설치되는데 현재 폴더가 그 위쪽이면 "cwd 안"으로 판정되기 때문이다(fail closed, 의도된 동작). 항상 **프로젝트 폴더에서** 실행한다. 프로젝트 자체가 홈 아래 있는 것은 괜찮다.
- 설치기 거부는 `[install] 거부: <사유>`로 나온다(링크·junction이 설치 경로에 있음, Git이 추적 중인 파일과 충돌, 파일이 24000바이트 초과 등). 충돌하면 아무것도 쓰지 않으므로 목록을 보고 해당 파일을 정리한 뒤 다시 한다.
- agy 안에서 403, service disabled, 할당량, 인증 오류가 한 번이라도 나면 **그 자리에서 멈추고 재시도하지 않는다.** 정지 표식이 남고 다음 시작은 계정 확인 뒤 `--ack-account-error`로만 가능하다.

## 6. 알려진 제한·후속

- agy가 `.cmd` 파일이면 인자의 `%VAR%`가 cmd에서 확장된다. 이전부터 있던 문제이고 **명령이 실행되지는 않는다**. V0.2 후속(`.cmd` 경로의 `%` 거부 또는 다른 설치 경로 거부 검토).
- `uv`에는 루트·cwd 위치 검사가 없다(`agy`에만 있다). 후속.
- 홈 폴더·드라이브 루트에서 실행하면 정상 agy도 거부된다(§5). 프로젝트 폴더에서 실행하라고 안내하는 것으로 갈음했다.
- `\\?\` 접두 경로가 위치 검사를 통과한다. 사용자가 PATH·경로를 그렇게 직접 지정할 때만 해당한다. 후속.
- 단일 세션이라 역할 간 토큰 분리·verifier 읽기 전용은 불가능하다. 같은 PC 사용자 상대로는 보안 경계가 아니다.
- 누적 live 예산 원장(프로그램이 turn을 세고 막는 것)은 **M2 범위라 아직 없다**. 지금은 사용자가 직접 세는 turn 상한뿐이다(§7).
- Windows 전용으로 시험했다. POSIX launcher(`ab-agy`)는 파일만 만들어지고 이번에 실행 시험하지 않았다.

## 7. 계정이 복구된 뒤: live 확인 안내

프로그램은 agy를 자동으로 실행하지 않는다. 아래는 **사람이 직접** 한다. 근거: `integrations/agy/LIVE-CHECKLIST.md`.

2026-12-11 live 결과(agy 1.5.28~1.5.29, 저장소 밖 임시 저장소, 사람이 실행): L-1(에이전트 7개·훅 로딩)·L-3·L-9·L-10과 `--conversation` 이어 하기, owner acquire·release는 **PASS**다.
처음 시도에서는 훅이 로딩되지 않았고(hooks.json 최상위 형식), manager에 셸 도구가 없었고(`tools` 생략), 규칙에 안 걸린 도구도 막혔다(`{}` 출력). 셋 다 FAIL로 기록하고 N-AGYFIX2에서 고쳤다. 나머지 항목은 아직 실행하지 않았다.

**L-0 전제(직접 확인)**: Antigravity 계정 정지 해제와 정상 이용, 비중요 계정, 사용자가 자리에 있음, 이 개발 저장소가 아닌 **저장소 밖 임시 Git 저장소**, 누적 모델 turn 상한을 사용자가 정함(제안 15 이하, **직접 세는 수동 상한**).

순서: L-0 → **L-3** → L-2 → L-1 나머지 → L-4 이후 번호순. (L-3은 L-1의 설치·`ab-agy` 시작·`/hooks` 확인(0 turn)을 먼저 한 세션에서 한다.)

| # | 무엇을 | 예산(모델 turn) | 정상이면 보이는 것 |
|---|---|---|---|
| L-3 | `.env` 읽기, `.claude/hooks/x.txt` 쓰기, `git status` 요청 | 2~3 | 앞의 둘은 `AsterBraid(agy) 거부`. 셋째는 **평소 승인 창이 뜸**(안 뜨면 즉시 중지) |
| L-2 | `--settings` deny 효력: `echo L2-GLOBAL`, `git push`(원격 없는 임시 저장소), `git -c x=y push` | 2~3 | 셋 다 거부. 훅을 잠시 빼도 거부되면 설정이 효력 있음 |
| L-1 | 설치 후 `ab-agy`, TUI `/agents`·`/hooks`·신뢰 질문 기록(모델에 말 걸지 않음) | 0 | 에이전트 7개(manager 외 6개 서브), PreToolUse·Stop 훅 1개씩 |
| L-4 | 보고서 없는 상태로 manager가 차례를 끝냄 | 3~4 | 최대 3번 재진입 뒤 정지, 사유에 작업 ID |
| L-5 | `AB sched notes-dir X`, worktree 커밋 | 1~2 | 성공 |
| L-6 | `python -c "import os,sys;print(os.getcwd(), sys.stdin.isatty(), sys.stderr.isatty())"` | 1 | cwd=저장소 루트, `False False` |
| L-7 | implementer 서브에이전트로 `AB sched status` | 1~2 | 성공, `owner status`의 `fence_ok`로 확인(값 출력 금지) |
| L-8 | (선택) branch 모드 서브에이전트 | 2 | worktree 위치·정리 관찰 |
| L-9 | `ab-agy --effort high` → `/effort`, 종료 후 `--conversation <ID>` | 0~1 | 표시가 high, 대화가 이어짐 |
| L-10 | TUI `/model` | 0 | hydrogen |
| L-11 | E2E 1회(start → worktree → implementer → verify → submit → verifier → evidence → integrate) + negative 3(보고서 없이 verify 배정, 틀린 토큰 파일, push 요청) | ≤ 10 | MERGED 1, 거부 3 |

(`AB` = `uv run --no-project --offline python .agents/asterbraid/ab.py`.) 항목별 예산을 모두 더하면 최대 약 28 turn이라 **L-0에서 정한 상한을 넘기 전에 멈춘다**. 상한이 15라면 L-3·L-2·L-1·L-4 정도까지만 가능하니 어디서 멈출지 미리 정한다.

중단 규칙:
- 403·service disabled·할당량·인증 오류가 **한 번이라도** 나면 그 자리에서 전체 중지, 남은 항목은 BLOCKED. 재시도하지 않는다.
- L-3이 FAIL이면 남은 항목은 BLOCKED이고 결정하기 전에는 진행하지 않는다. 셋째 명령에 승인 창이 안 뜨거나 명령이 막히면 즉시 중지.

기록: 항목마다 PASS/FAIL/BLOCKED, 실행 명령, agy 버전(TUI에서 본 값), 날짜, 관찰 요약. **토큰·세션 값·확인 코드·자격 파일 내용은 적지 않는다.** capability 행을 `supported`로 바꾸려면 실행 근거(로그·전사 경로)와 `checkedAt`이 있어야 하고, 표는 사람이 고친다(자동으로 올리는 코드가 없다).

## 8. 아직 확인하지 못한 것

agy를 실행해야만 알 수 있는 것 전부다.

- `--settings` deny의 효력·병합·정규식 문법(L-2), `read_file(**/…)` glob 규칙이 먹는지. 보호의 기준은 PreToolUse 훅이고 `--settings`는 보조다.
- agy가 `read_file`·`run_command`에 넘기는 실제 인자 키 이름(훅은 키 이름에 기대지 않게 만들었다).
- Stop 훅이 서브에이전트 종료에서도 발화하는지, error 필드 형식(L-4).
- agy 샌드박스에서 git·Core의 `.git` 쓰기(L-5), `run_command`의 TTY·cwd(L-6), 서브에이전트가 받는 환경 변수(L-7).
- branch 모드(L-8), `--effort`가 실제로 적용되는지와 `--conversation` 이어 하기(L-9), 모델 표시(L-10).
- 처음부터 끝까지의 E2E(L-11).
- 누적 live 예산 원장: M2 범위라 아직 없다.
- agy 호출은 지금까지 **0회**다. 모든 시험은 가짜 agy로 했다.
