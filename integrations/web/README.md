# AsterBraid 웹 관제 (V0.1-w)

관제 Pane(asterbraid-dashboard Mod)과 같은 9개 탭과 같은 버튼을 브라우저에서 쓰는 로컬 서버다. Python 표준 라이브러리만 쓴다.
계약: `docs/asterbraid/design/2026-12-10-1640-W-DESIGN.md`(이하 설계). 화면 파일(`static/`)은 W-UI가 만든다.

## 실행

```
python integrations/web/server.py [--project PATH] [--port N] [--max-seconds N] [--idle-seconds N] [--read-only | --test-mode]
```

| 옵션 | 범위 | 기본 | 뜻 |
|---|---|---|---|
| `--project` | 경로(공백·한글 가능) | 현재 폴더 | 저장소나 그 worktree. 항상 **메인 체크아웃**(git 공통 폴더의 부모)을 쓴다 |
| `--port` | 0 또는 1024~65535 | 0 | 0이면 OS가 빈 포트를 고른다 |
| `--max-seconds` | 1~43200 | 28800(8시간) | 이 시간이 지나면 스스로 끈다 |
| `--idle-seconds` | 1~43200 | 1800(30분) | 이 시간 동안 요청이 없으면 끈다 |
| `--read-only` | 스위치 | 꺼짐 | 사용자 세션을 열지 않고 읽기만 한다 |
| `--test-mode` | 스위치 | 꺼짐 | 시험용(아래). `--read-only`와 함께 쓰지 않는다 |

잘못된 옵션·저장소가 아님·`.claude/hooks/sched.py` 없음·포트 사용 중이면 `[web] 시작 거부: …`를 stderr에 쓰고 종료 코드 2로 끝난다.

시작하면 터미널에 이렇게 나온다(첫 줄은 기계용 JSON).

```
ASTERBRAID-WEB {"port": 51234, "mode": "write", "by": "web", "login_url": "http://127.0.0.1:51234/login?t=…", "root": "…", "deadline": "…"}
[web] 웹 관제: <메인 루트>
[web] 접속 주소(한 번만 쓸 수 있다): http://127.0.0.1:51234/login?t=…
[web] 모드: 변경 가능(사용자 세션 a1b2c3d4, 기록 이름 web)
[web] 자동 종료: 8h00m 뒤 또는 30m00s 동안 요청이 없을 때. 끄려면 Ctrl+C. 새 접속 주소는 Enter
```

1. 접속 주소를 브라우저에 붙여 넣는다. 주소는 **한 번만** 쓸 수 있다. 다른 브라우저·탭이 필요하면 터미널에서 Enter를 눌러 새 주소를 받는다.
2. 서버는 브라우저를 스스로 열지 않는다.
3. 끄기: Ctrl+C, 화면 명령 탭의 "서버 끄기", 최대 실행 시간, 유휴 시간. 끌 때 진행 중인 변경 하나를 기다린 뒤 사용자 세션을 닫는다.

## 모드

| 모드 | 언제 | 변경 버튼 | Core 기록 이름(`--by`) |
|---|---|---|---|
| 변경 가능(write) | stdin·stderr가 모두 대화형 터미널이고, 시작 때 `sched user-session open`의 확인 코드를 맞게 입력했다 | 보임 | `web` |
| 읽기 전용(read-only) | `--read-only`, 대화형 터미널이 아님, 세션을 열지 못함(확인 코드 3번 실패 등), 세션이 닫히거나 만료됨 | 숨김(서버도 403) | — |
| 테스트(test) | `--test-mode`이고 메인 루트와 git 공통 폴더가 **모두** 시스템 임시 폴더 안 | 보임 | `web-test` |

- 읽기 전용에서 변경 가능으로 바뀌는 길은 없다. 서버를 다시 띄운다.
- 사용자 세션 비밀은 서버 메모리에만 있고, 변경 호출의 자식 프로세스 환경 `ASTERBRAID_USER_SESSION`으로만 넘긴다. 서버 환경의 `ASTERBRAID_OWNER`·`ASTERBRAID_MANAGER_TOKEN`·`ASTERBRAID_VERIFIER_TOKEN`·`ASTERBRAID_USER_SESSION`은 어떤 자식에게도 넘기지 않는다.
- 사용자 세션은 Core의 `user-session` 명령이 있어야 열린다(M1-OWN). 없는 하네스면 읽기 전용으로 뜨고 사유에 `asterbraid.py update로 하네스를 갱신한다`가 나온다.
- 확인 코드 프롬프트는 Core가 터미널(stderr)에 직접 쓰므로 서버는 그 문구를 읽을 수 없다. 그래서 `user-session open`이 거부(종료 코드 2)로 끝나면 확인 코드 실패로 보고 최대 3번까지 다시 연다. 사유는 터미널의 `[sched]` 줄을 본다.

## Windows 주의

- **Git Bash(mintty)에서 띄우면 Python의 `isatty()`가 거짓이라 읽기 전용으로 뜬다.** 변경하려면 Windows Terminal·PowerShell·cmd에서 띄운다(읽기 전용 사유 끝에도 같은 안내가 붙는다).
- 경로에 공백·한글이 있어도 된다. 경로 비교는 대소문자·링크를 정규화해서 한다.
- 서버는 포트를 다른 프로세스와 함께 쓰지 않도록 독점 바인딩한다.

## 사용자 세션 닫기

서버를 정상으로 끄면 세션을 닫는다. 창을 닫거나 강제로 끝냈다면 세션은 만료 시각(최대 720분)에 끝나고, 바로 닫으려면 터미널에서:

```
python .claude/hooks/sched.py user-session close --all
```

## 보안: 막는 것 (설계 §9.2)

| 위협 | 장치 |
|---|---|
| 다른 사이트·DNS rebinding이 API를 부름 | `127.0.0.1`에만 바인딩, Host 검사(`127.0.0.1:<port>`·`localhost:<port>`만), POST의 Origin 일치, SameSite=Strict 쿠키, `X-AsterBraid-CSRF` 헤더, CORS 응답 없음 |
| 같은 머신의 다른 프로그램이 포트로 접근 | 한 번 쓰는 접속 주소로만 얻는 HttpOnly 쿠키(`ab_web_<port>`) |
| 에이전트가 띄운 서버로 사용자 답 기록 | 대화형 터미널이 아니면 읽기 전용, 테스트 모드는 임시 폴더 저장소만 |
| 화면 요청이 `by`·`sha`를 조작 | 본문에 `by`·`sha`·`reason`이 있으면 400. 기록 이름은 서버 상수, 승인 해시는 스냅샷 값 |
| 미리보기 HTML의 스크립트가 관제 API를 부름 | 미리보기는 `/previews/<임의 키>/…`에서 `Content-Security-Policy: sandbox allow-scripts`로만 내보낸다(불투명 출처라 쿠키가 실리지 않고 Origin `null`은 거부) |
| 경로 탈출(미리보기·문서) | 경로 조각 검사, `resolve` 결과가 관리 폴더 안의 같은 경로인지(링크·junction 거부), 확장자 검사 |
| 셸·옵션 주입 | 인수 목록으로만 실행(셸 없음), 자유 글은 `--옵션=값` 한 인수, 식별자 정규식 |
| 비밀이 응답·로그에 | Core 출력은 정규화(제어 문자 제거, 서버 비밀·토큰 패턴 `***`, 600자) 뒤에만 내보낸다. 세션 비밀·쿠키 값은 출력하지 않는다 |

## 보안: 같은 OS 사용자 상대로 못 막는 것 (설계 §9.3)

| 시도 | 결과 | 이유·보조 수단 |
|---|---|---|
| 같은 사용자 권한의 에이전트가 터미널 화면·스크롤백에서 접속 주소를 읽어 쓴다 | 못 막음(한 번 쓰는 주소라 사용자가 먼저 쓰면 무효) | 사용자 터미널 접근 차단은 공급자 권한·OS 격리 |
| 서버 프로세스 메모리·자식 환경에서 세션 비밀을 읽는다 | 못 막음 | 세션 만료(최대 720분)·`user-session close` |
| 에이전트가 PTY로 서버를 TTY처럼 띄우고 확인 코드까지 친다 | 못 막음 | Core 설계 §9.2 #3과 같음 |
| 에이전트(manager 포함)가 CLI로 `--by web`을 써서 승인·수정 요청·일반 결정 답을 기록한다 | 못 막음 | 웹 화면으로는 다른 이름을 쓸 수 없지만, **Core 기록의 `--by web`은 출처 증명이 아니다**. 웹(사용자 세션) 출처가 증명으로 남는 것은 user_only 결정 답·의견·취소의 `proof: session:<id>`뿐이다 |
| 같은 머신의 다른 프로그램이 127.0.0.1의 다른 포트에서 브라우저가 보내는 쿠키를 받는다 | 못 막음(쿠키는 포트를 구분하지 않는다) | 쿠키는 그 서버 실행 동안만 유효, 유휴·최대 실행 시간으로 노출을 줄인다. 변경 POST에는 쿠키에 없는 CSRF 헤더도 필요하다 |
| `state.json` 직접 편집 | 못 막음 | Core 설계 §9.2 #4 |
| 브라우저 확장·같은 프로필의 다른 탭 스크립트 | 못 막음 | 브라우저 신뢰는 사용자 몫 |

## 웹에서 보이지 않는 것 (V0.1-w)

에이전트 실행 목록·도구 호출·토큰·비용·컨텍스트·실행 모델, stall·반복 실패·실행 안 보임 경고, 토스트·상태줄은 Claude 런타임 값이라 보이지 않는다(화면에 "미지원" 안내). 에이전트 탭은 실행 소유자(owner)와 슬롯을 잡은 작업(배정 기록)을 보인다. effort는 Core `model_config.py effort-status`가 `editable: true`일 때만 바꿀 수 있고, 다른 실행 소유자(agy 단독판·Paseo)의 effort는 보이지 않는다.

## 문제 해결

| 증상 | 확인 |
|---|---|
| 읽기 전용으로 뜬다 | 시작 줄의 사유. Git Bash면 Windows Terminal·PowerShell에서 띄운다. `user-session`이 없다는 사유면 하네스를 갱신한다 |
| 브라우저가 "접속이 끊겼다" | 쿠키가 없거나 서버가 다시 떴다. 터미널에서 Enter로 새 주소를 받는다(대화형이 아니면 서버를 다시 띄운다) |
| 버튼이 "다른 요청을 처리하는 중" | 변경은 서버 전체에서 하나씩 처리한다. 끝난 뒤 다시 누른다 |
| "sched가 60초 안에 끝나지 않았다" | 결과가 불확실하다. 화면을 새로 읽어 상태를 확인한 뒤 필요하면 다시 누른다(자동 재시도 없음) |
| "갱신 실패" | `dashboard.json`이 손상됐거나 스냅샷 생성이 실패했다. 이전 화면을 보이며, 이때 변경 버튼은 503으로 거부된다 |

## 개발

- 구성: `server.py`(CLI·수명·HTTP·인증), `actions.py`(Core 호출·검사·정규화·스냅샷), `view.py`(순수 함수: 스냅샷 → 화면 블록).
- 테스트: `tests/test_web_server.py`, `tests/test_web_actions.py`, `tests/test_web_view.py`(도구 `tests/web_helpers.py`). 모두 저장소 밖 임시 Git 저장소에서 가짜 Core 또는 이식본 Core 복사본으로 돌고, 띄운 서버는 테스트가 끈다.
- 전체 테스트: `uv run --no-project --offline python tests/run_all.py`
