// Binding 생성·phase 전이 규칙(M2-DESIGN §5.7.5, §6.1). 순수 함수, I/O 없음.
import type { Binding, DispatchPhase } from "../shared/contracts.ts";

const HISTORY_MAX = 20;

/** REV2 §R2-B.1 전이표(원 문서 §6.1 대체). 자기 전이는 없다(같은 phase는 note 갱신). 이 밖의 전이는 transition이 Error를 던진다. */
export const TRANSITIONS: Readonly<Record<DispatchPhase, readonly DispatchPhase[]>> = {
  INTENT: ["RESERVED", "ABANDONED", "UNKNOWN"],
  RESERVED: ["CREATED", "UNKNOWN", "ATTENTION", "FINISHED"],
  CREATED: ["PROMPT_PENDING", "ATTENTION", "FINISHED"],
  PROMPT_PENDING: ["RUNNING", "UNKNOWN", "ATTENTION", "FINISHED"],
  RUNNING: ["ATTENTION", "FINISHED", "UNKNOWN"],
  ATTENTION: ["RUNNING", "FINISHED", "ABANDONED", "RESERVED", "UNKNOWN"],
  UNKNOWN: ["RESERVED", "CREATED", "ABANDONED", "FINISHED", "RUNNING"],
  FINISHED: [],
  ABANDONED: [],
};

export interface NewBindingInput {
  dispatchId: string;
  operationId: string;
  ownerEpoch: number;
  taskId: string;
  role: "implementer" | "verifier";
  assignmentName: string;
  modelId: string;
  configRevision: string;
  agentId: string;
  now: Date;
}

/** ab_dispatch 2단계: phase INTENT인 새 binding. */
export function newBinding(i: NewBindingInput): Binding {
  const at = i.now.toISOString();
  return {
    dispatchId: i.dispatchId,
    operationId: i.operationId,
    ownerEpoch: i.ownerEpoch,
    taskId: i.taskId,
    role: i.role,
    pool: i.role === "implementer" ? "implement" : "verify",
    taskAttempt: null,
    assignmentName: i.assignmentName,
    marker: null,
    baseSha: null,
    expectedSha: null,
    worktree: null,
    branch: null,
    providerId: "claude",
    modelId: i.modelId,
    configRevision: i.configRevision,
    agentId: i.agentId,
    workspaceId: null,
    lastTurnId: null,
    phase: "INTENT",
    history: [{ at, from: null, to: "INTENT", why: "dispatch" }],
    verifyJobId: null,
    gitBaseline: null,
    checkout: null,
    tainted: false,
    note: "",
    createdAt: at,
    updatedAt: at,
  };
}

export function canTransition(from: DispatchPhase, to: DispatchPhase): boolean {
  return TRANSITIONS[from].includes(to);
}

/** 새 Binding을 돌려준다(입력은 바꾸지 않는다). 표 밖이면 Error. */
export function transition(b: Binding, to: DispatchPhase, why: string, now: Date): Binding {
  if (!canTransition(b.phase, to)) throw new Error(`허용되지 않는 phase 전이: ${b.phase} -> ${to}`);
  const at = now.toISOString();
  const history = [...b.history, { at, from: b.phase, to, why }];
  return { ...b, phase: to, history: history.slice(Math.max(0, history.length - HISTORY_MAX)), updatedAt: at };
}

export function isTerminal(phase: DispatchPhase): boolean {
  return phase === "FINISHED" || phase === "ABANDONED";
}

export function isResumable(phase: DispatchPhase): boolean {
  return phase === "INTENT" || phase === "RESERVED" || phase === "CREATED";
}

export type UnknownStage = "start" | "create" | "send" | "evidence";

/** REV2 §R2-B.3: UNKNOWN이 된 단계. history 마지막 from으로 정한다. 모르면 send(자동 처리 없음). */
export function unknownStage(b: Binding): UnknownStage {
  if (b.phase !== "UNKNOWN") throw new Error(`UNKNOWN이 아닌 binding: ${b.phase}`);
  const last = b.history[b.history.length - 1];
  switch (last?.from) {
    case "INTENT": return "start";
    case "RESERVED": return "create";
    case "PROMPT_PENDING": return "send";
    case "RUNNING":
    case "ATTENTION": return "evidence";
    default: return "send";
  }
}

export type ResumeStep = "reconcile" | "step4" | "step5" | "step6";

/** REV2 §R2-B.3: 같은 operationId 재호출 때 어디서 이어 가는가. null이면 저장 결과를 돌려준다. */
export function resumeStep(b: Binding): ResumeStep | null {
  switch (b.phase) {
    case "INTENT": return "reconcile";
    case "UNKNOWN": {
      const s = unknownStage(b);
      return s === "start" || s === "create" ? "reconcile" : null;
    }
    case "RESERVED": return b.worktree === null ? "step4" : "step5";
    case "CREATED": return "step6";
    case "ATTENTION": return b.history[b.history.length - 1]?.from === "RESERVED" ? "step4" : null;
    default: return null;
  }
}

/** Core `status --json`의 tasks[]에서 그 작업 항목. 없으면 undefined. */
export function findTask(statusJson: unknown, taskId: string): Record<string, unknown> | undefined {
  const tasks = (statusJson as { tasks?: unknown } | null)?.tasks;
  if (!Array.isArray(tasks)) return undefined;
  return tasks.find((t) => t !== null && typeof t === "object" && (t as { id?: unknown }).id === taskId) as Record<string, unknown> | undefined;
}

/** REV2 §R2-B.2: Core가 그 역할 상태를 떠났는가(task = status의 그 작업 항목, 없으면 떠남). */
export function coreLeft(b: Binding, task: Record<string, unknown> | undefined): boolean {
  if (!task) return true;
  if (b.role === "implementer") return task.state !== "IMPLEMENTING" || task.agent !== b.assignmentName;
  const list = (k: string): Record<string, unknown>[] => (Array.isArray(task[k]) ? (task[k] as Record<string, unknown>[]) : []);
  if (list("evidence").some((e) => e.verifier === b.assignmentName && e.sha === b.expectedSha)) return true;
  if (list("verifiers").some((v) => v.agent === b.assignmentName && v.sha === b.expectedSha && Boolean(v.replaced))) return true; // Core는 replaced에 새 이름을 적는다
  if (task.state !== "VERIFYING" && task.state !== "READY_TO_MERGE") return true;
  return task.head !== b.expectedSha;
}

/** 그 역할이 Core에서 머무는 작업 상태. 이 밖으로 떠나면 FINISHED 판정(§5.8.1). */
export function roleState(role: "implementer" | "verifier"): readonly string[] {
  return role === "implementer" ? ["IMPLEMENTING"] : ["VERIFYING", "READY_TO_MERGE"];
}
