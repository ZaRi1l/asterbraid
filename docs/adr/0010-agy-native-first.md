# ADR-0010 — Antigravity 단독판·웹 관제 우선, Paseo 후순위
날짜: 2026-12-10
상태: 사용자 승인(결정 D-12·D-13·D-14, 2026-12-10). 세부 계약은 M1·N 설계에서 정한다.
관련: [ADR-0003](0003-shared-state-and-mode-handoff.md)(모드 목록 보충), [ADR-0007](0007-core-centered-runtime.md)(유지), [ADR-0009](0009-paseo-first-mvp.md)(첫 결과물·순서 대체).
근거: `docs/asterbraid/design/2026-12-10-1452-M0-AGY-PRIO.md`, `docs/asterbraid/research/2026-12-10-1445-M0-AGY-CLI.md`, `docs/asterbraid/research/2026-12-10-1445-M0-AGY-CORE.md`.

## 배경
- Antigravity 공식 ACP 연동 등에서 계정 정지 보고가 있다(원인 미공개). M0-POC 디버그 실행에서도 agy가 "service disabled ... Terms of Service" 응답을 돌려줬다(이 호출 전부터인지 미확인).
- 사용자는 Paseo·Claude Code 없이 Antigravity 공식 CLI(agy)만으로 AsterBraid를 쓰기를 원한다.

## 결정
1. 순서: M0 마무리 → M1(Core 이식·보강, **호출자 확인 포함**) → **agy 단독판(native-agy 모드)** → **웹 관제 UI** → Paseo(M2 이후 기존 계획).
2. native-agy 모드: 사용자가 agy를 직접 실행하고, agy의 공식 확장(.agents/ agents·skills·hooks·rules, 세션 `--settings`)이 Core CLI(sched/verify/integrate)를 부른다. 공식 CLI·공식 확장 인터페이스만 쓴다(비공식 OAuth·런타임 변조 금지). Core 수정 없이 시작하고 `.claude/`(legacy Claude 모드)는 바꾸지 않는다.
   - ADR-0003의 공유 모드 목록에 native-agy를 더한다(Claude native/Mods, native-agy, Paseo bridge, standalone Web). 단일 상태 원본은 Core 그대로.
   - ADR-0007 관점에서 이것은 "직접 실행 adapter(Runtime이 공급자를 띄움)"가 아니라 "공급자 native 모드"다. V0.3 Direct Adapter 계획은 바뀌지 않는다.
3. 보안 기준: 기존 Claude 버전 수준, "실험적"으로 표시. 신뢰 근거는 Core 통합 게이트이고 agy hook은 조기 차단 보조. 위험도 high 작업은 agy 단독으로 닫지 않고 사용자 확인을 받는다. 확인하지 못한 권한·capability는 지원으로 표시하지 않는다(fail closed).
4. agy 세부: deny 규칙은 세션 한정 `--settings` 우선, worktree는 agy가 만든다(branch 모드, 안 되면 어댑터 명령), 모델은 사용자가 쓸 수 있는 hydrogen 하나에 effort로 역할을 나눈다(flash/pro 사용 불가). 실험은 비중요 계정·사용자 대화형·소량.
5. 웹 관제 UI: 기존 asterbraid-dashboard pane과 같은 표시·같은 제어만(기능 동등). Python 표준 라이브러리 로컬 서버 + HTML, 로컬 전용. pane의 사용자 결정·승인 제어를 옮길 때 "사용자가 실제로 답한 것만 기록"을 보장하는 장치를 둔다. 전체 Web UI·공통 Runtime(ADR-0002 범위)은 여전히 후속.
6. 폴더: `integrations/agy/`, `integrations/web/`.
7. Paseo: M0-POC의 Paseo 경유 agy 확인은 보류. Paseo 연동 방식(D-11)은 Paseo 단계 직전에 정한다.

## 대체 범위
- ADR-0009의 "첫 결과물은 Paseo"와 "PoC 순서 Claude→Codex→Antigravity, 세 공급자 혼합이 V0.1 목표"는 이 ADR의 순서로 대체한다. ADR-0009의 필수 안전 항목과 Paseo 설계 내용은 Paseo 단계에서 그대로 쓴다.
- ADR-0003은 모드 목록만 보충한다.

## 남은 위험
- agy 계정 정지 상태·원인 미확인. 실험 계정 확보가 전제.
- agy hook fail-open 의심, 권한 규칙 범위, hydrogen·effort를 에이전트 정의에서 지정할 수 있는지 미확인(실험 E1~E8).
- 구현·검증이 같은 모델이라 검증 독립성이 약하다(Core 게이트·호출자 확인·high 사용자 확인으로 보완).
