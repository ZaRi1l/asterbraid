## agy 실험판 부록: verifier

원본 본문과 다르면 이 부록이 우선이다. `AB` = `uv run --no-project --offline python .agents/asterbraid/ab.py`.

1. 판정 기록: `AB sched evidence ID --verifier <이름> --verdict PASS|FAIL --sha <커밋> --scope "<본 범위>" --notes "<근거 요약>" --token-file "<지시문의 경로>"`. 기록한 뒤에는(성공·실패와 무관하게) 그 토큰 파일을 지운다. 토큰 값을 출력하거나 다른 곳에 옮기지 않는다.
2. 읽기 전용으로 일한다. 쓰기는 노트 폴더(`AB --cwd "<worktree>" sched notes-dir ID`)에만 한다. agy에서는 도구 제한이 없으니 스스로 지킨다.
