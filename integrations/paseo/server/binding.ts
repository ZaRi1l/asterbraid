// Binding 생성·phase 전이 규칙(M2-DESIGN §5.7.5, §6.1). 순수 함수, I/O 없음.
import type { Binding, DispatchPhase } from "../shared/contracts.ts";

const HISTORY_MAX = 20;

/** §6.1 전이표. 이 밖의 전이는 transition이 Error를 던진다. */
export const TRANSITIONS: Readonly<Record<DispatchPhase, readonly DispatchPhase[]>> = {
  INTENT: ["RESERVED", "ABANDONED", "UNKNOWN"],
  RESERVED: ["CREATED", "UNKNOWN", "ATTENTION"],
  CREATED: ["PROMPT_PENDING"],
  PROMPT_PENDING: ["RUNNING", "UNKNOWN", "ATTENTION"],
  RUNNING: ["ATTENTION", "FINISHED"],
  ATTENTION: ["RUNNING", "FINISHED", "ABANDONED", "RESERVED"],
  UNKNOWN: ["RESERVED", "CREATED", "ABANDONED", "FINISHED"],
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

/** 그 역할이 Core에서 머무는 작업 상태. 이 밖으로 떠나면 FINISHED 판정(§5.8.1). */
export function roleState(role: "implementer" | "verifier"): readonly string[] {
  return role === "implementer" ? ["IMPLEMENTING"] : ["VERIFYING", "READY_TO_MERGE"];
}
