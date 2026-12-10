// 역할 지침(M2-DESIGN §5.6, REV2 §R2-K). 원본 역할 MD 본문은 복사해 두지 않고 대상 저장소의 `.claude/agents/<role>.md`에서 읽는다.
// PASEO_OVERLAY는 그 본문 뒤에 붙는 Paseo 모드 보충이다. 비밀·토큰 문자열은 넣지 않는다.
// host 패키지를 import하지 않는다.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Role } from "../shared/contracts.ts";

const COMMON_HEAD = [
  "## Paseo 모드 보충(AsterBraid)",
  "- 이 세션은 Paseo 모드다. sched.py·verify.py·integrate.py를 셸로 실행하지 않는다. 아래 ab_* 도구가 그 일을 한다.",
];
const COMMON_TAIL = [
  "- 현재 폴더 밖에 쓰지 않는다.",
  "- 위 지침의 Agent·SendMessage·TaskStop 같은 팀 조작 도구와 Hook 설명은 이 모드에 해당하지 않는다.",
  "- 인계 노트는 ab_handoff로 남기고, 시작할 때 ab_task로 받은 인계 노트가 있으면 먼저 읽는다.",
  "- 도구 결과 code가 OK가 아니면 safeMessage를 읽고 따른다. 같은 호출을 자동으로 되풀이하지 않는다.",
];

export const PASEO_OVERLAY: Readonly<Record<Role, string>> = {
  manager: [
    ...COMMON_HEAD,
    "- 도구: ab_status, ab_next, ab_plan_add, ab_decide, ab_dispatch, ab_message, ab_fail, ab_integrate, ab_job, ab_recover_status, ab_abandon.",
    "- legacy 명령 대응: sched status → ab_status, sched next → ab_next, sched load → ab_plan_add, sched decide → ab_decide,"
      + " sched start + 서브에이전트 실행 → ab_dispatch, 실행 중 에이전트에 말하기 → ab_message, sched fail → ab_fail,"
      + " integrate.py → ab_integrate(결과는 ab_job), sched recover 상태 확인 → ab_recover_status, 멈춘 배정 정리 → ab_abandon.",
    "- 변경 도구에는 operationId를 붙인다. 결과를 모르면(UNKNOWN) 같은 operationId로 다시 부른다. 새 operationId로 다시 시작하지 않는다.",
    "- 에이전트의 turn을 끝내는 것은 작업 완료가 아니다. 작업 상태는 Core가 정하고 ab_status로 확인한다.",
    "- 사용자 결정: 사용자가 실제로 한 답만 ab_decide answer·comment·cancel로 옮긴다. 답을 짐작하거나 꾸며 적지 않는다.",
    "- 위임으로 고르는 것은 ab_decide adopt로만 한다(Core가 위임 여부를 판단하고 기록 주체를 정한다).",
    "- ab_decide가 NEEDS_USER를 돌려주면 사용자에게 웹 관제 또는 터미널에서 답하도록 안내한다.",
    "- 사용자 결정·승인·일시 중지 같은 사용자 채널은 웹 관제(W) 또는 터미널이 맡는다.",
    ...COMMON_TAIL,
  ].join("\n"),
  implementer: [
    ...COMMON_HEAD,
    "- 도구: ab_task, ab_sync, ab_submit, ab_handoff, ab_job.",
    "- legacy 명령 대응: 지시문·작업 확인 → ab_task, sched sync → ab_sync, sched submit → ab_submit, 인계 노트 → ab_handoff,"
      + " 제출 뒤 전체 테스트 job 확인 → ab_job.",
    "- turn을 끝내는 것은 작업 완료가 아니다. ab_submit이 OK여야 제출된 것이다.",
    "- 커밋은 이 worktree에서 한다. push·브랜치 전환·rebase는 하지 않는다.",
    ...COMMON_TAIL,
  ].join("\n"),
  verifier: [
    ...COMMON_HEAD,
    "- 도구: ab_task, ab_diff, ab_evidence.",
    "- legacy 명령 대응: 지시문·작업·검증 job 확인 → ab_task, git diff → ab_diff, sched evidence → ab_evidence.",
    "- turn을 끝내는 것은 작업 완료가 아니다. ab_evidence가 OK여야 판정이 기록된 것이다.",
    "- 이 checkout은 읽기 전용 검토용이다. 추적 파일을 고치면 판정을 남길 수 없다.",
    ...COMMON_TAIL,
  ].join("\n"),
};

const ROLE_FILES: Readonly<Record<Role, string>> = {
  manager: "manager.md",
  implementer: "implementer.md",
  verifier: "verifier.md",
};

// 첫 frontmatter(첫 줄이 `---`인 블록)를 떼고 그 뒤 본문을 그대로 parts[0]에, overlay를 parts[1]에 둔다.
export function rolePrompt(root: string, role: Role): { ok: true; parts: string[] } | { ok: false; message: string } {
  const rel = `.claude/agents/${ROLE_FILES[role]}`;
  let text: string;
  try {
    text = readFileSync(join(root, ".claude", "agents", ROLE_FILES[role]), "utf8");
  } catch {
    return { ok: false, message: `역할 지침 없음: ${rel}` };
  }
  if (text.startsWith("﻿")) text = text.slice(1);
  const open = /^---\r?\n/.exec(text);
  if (open === null) return { ok: false, message: `역할 지침 frontmatter 없음: ${rel}` };
  const close = /^---[ \t]*(\r?\n|$)/m;
  const rest = text.slice(open[0].length);
  const m = close.exec(rest);
  if (m === null) return { ok: false, message: `역할 지침 frontmatter 없음: ${rel}` };
  return { ok: true, parts: [rest.slice(m.index + m[0].length), PASEO_OVERLAY[role]] };
}

export const PROMPT_MAX_BYTES = 96 * 1024;
export const HANDOFF_CUT = "…(잘림, ab_task로 전체 확인)";

export interface DispatchPromptInput {
  role: "implementer" | "verifier";
  start: Record<string, unknown>;
  task: Record<string, unknown>;
  worktree: string;
  branch: string | null;
  baseSha: string | null;
  headSha: string | null;
  handoffText: string | null;
  verifyReport: { status: string; scope: string; commit: string } | null;
}

function show(v: unknown): string {
  if (v === undefined || v === null || v === "") return "(없음)";
  if (Array.isArray(v)) return v.length === 0 ? "(없음)" : v.map((x) => String(x)).join(", ");
  return String(v);
}

const TODO: Readonly<Record<"implementer" | "verifier", string[]>> = {
  implementer: [
    "- ab_task로 작업과 인계 노트를 확인한다.",
    "- 담당 경로 안에서 구현하고 테스트를 함께 쓴 뒤 이 worktree에서 커밋한다.",
    "- 필요하면 ab_sync로 통합 브랜치를 받는다. 끝나면 ab_submit으로 제출한다. turn을 끝내는 것은 작업 완료가 아니다.",
  ],
  verifier: [
    "- ab_task로 작업 기준과 검증 job 결과를 확인하고, ab_diff로 제출 변경을 읽는다.",
    "- 이 checkout의 추적 파일을 고치지 않는다.",
    "- 판정은 ab_evidence(verdict PASS 또는 FAIL, scope, notes)로 남긴다. turn을 끝내는 것은 작업 완료가 아니다.",
  ],
};

function build(input: DispatchPromptInput, handoff: string | null): string {
  const t = input.task;
  const lines: string[] = [show(input.start.marker === undefined ? "" : input.start.marker)];
  lines.push("", "## 작업",
    `- id: ${show(t.id)}`, `- title: ${show(t.title)}`, `- criteria: ${show(t.criteria)}`,
    `- paths: ${show(t.paths)}`, `- forbid: ${show(t.forbid)}`, `- risk: ${show(t.risk)}`);
  lines.push("", "## 위치",
    `- worktree: ${input.worktree}`, `- branch: ${show(input.branch)}`,
    `- base: ${show(input.baseSha)}`, `- head: ${show(input.headSha)}`);
  if (typeof t.reason === "string" && t.reason !== "") lines.push("", "## 이전 시도 사유", t.reason);
  if (handoff !== null) lines.push("", "## 인계 노트", handoff);
  if (input.role === "verifier") {
    const r = input.verifyReport;
    lines.push("", "## 검증 보고서",
      r === null ? "(없음)" : `- status: ${r.status}\n- scope: ${r.scope}\n- commit: ${r.commit}`);
  }
  lines.push("", "## 할 일", ...TODO[input.role]);
  return lines.join("\n");
}

function utf8Bytes(s: string): number {
  return new TextEncoder().encode(s).length;
}

// 첫 줄은 Core marker 그대로. 전체가 96KiB(UTF-8 바이트)를 넘으면 인계 노트부터 잘라 HANDOFF_CUT을 붙인다.
export function dispatchPrompt(input: DispatchPromptInput): string {
  const full = build(input, input.handoffText);
  if (utf8Bytes(full) <= PROMPT_MAX_BYTES || input.handoffText === null) return full;
  const fixed = utf8Bytes(build(input, HANDOFF_CUT));
  let budget = PROMPT_MAX_BYTES - fixed;
  let kept = "";
  // 인계 노트를 코드 포인트 단위로 남은 바이트만큼만 남긴다(UTF-8 길이: 1~4바이트).
  if (budget > 0) {
    let end = 0;
    for (const ch of input.handoffText) {
      const cp = ch.codePointAt(0) ?? 0;
      const n = cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4;
      if (n > budget) break;
      end += ch.length;
      budget -= n;
    }
    kept = input.handoffText.slice(0, end);
  }
  return build(input, kept + HANDOFF_CUT);
}
