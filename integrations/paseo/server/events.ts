// turn 이벤트·wake·phase 변경(M2-DESIGN §5.8.1·§5.8.2, REV2 §R2-A.2 setPhase·§R2-B.9·§R2-A.5 mutex).
// Core 상태를 바꾸는 호출은 하지 않는다(I-B1). 이 파일의 함수는 mutex를 잡지 않는다(부르는 쪽이 잡는다).
import { coreLeft, findTask, isTerminal, transition } from "./binding.ts";
import { readLedger, updateLedger } from "./ledger.ts";
import type { Binding, CheckoutSnapshot, CoreResult, DispatchPhase, LiveGate, ResultCode, Role, SdkPort } from "../shared/contracts.ts";
import type { EngineClient } from "./engine-client.ts";
import type { ProjectState } from "./bridge.ts";
import type { Fingerprint } from "./gitsafe.ts";

/** bridge가 gitsafe·worktree로 연결하는 git 포트(시험은 가짜). */
export interface GitPort {
  revParse(cwd: string, args: string[]): Promise<string | null>;   // 성공이면 앞뒤 공백 뺀 stdout, 실패 null
  fingerprint(cwd: string): Promise<Fingerprint>;
  snapshot(checkout: string): Promise<CheckoutSnapshot>;
  prepareImplWorktree(root: string, taskId: string, base: string, coreBranch: string | null, coreWorktree: string | null): Promise<{ worktree: string; branch: string }>;
  prepareVerifyCheckout(root: string, taskId: string, dispatchId: string, sha: string): Promise<{ worktree: string }>;
  removeVerifyCheckout(root: string, worktree: string): Promise<"removed" | "kept">;
}

export type AdmitResult = { ok: true; provider: string; modelId: string; revision: string } | { ok: false; code: "UNSUPPORTED" | "INVALID"; message: string };

/** bridge가 TOOLS의 policy·roles·role-config로 연결하는 정책 포트(시험은 가짜). */
export interface PolicyPort {
  admit(root: string, role: "implementer" | "verifier"): AdmitResult;
  rolePrompt(root: string, role: Role): { ok: true; parts: string[] } | { ok: false; message: string };
  dispatchPrompt(input: {
    role: "implementer" | "verifier"; start: Record<string, unknown>; task: Record<string, unknown>; worktree: string;
    branch: string | null; baseSha: string | null; headSha: string | null; handoffText: string | null;
    verifyReport: { status: string; scope: string; commit: string } | null;
  }): string;
  profile(role: Role): { modeId: string; options: Record<string, unknown> };
}

/** 프로젝트 하나를 다루는 데 필요한 것. bridge가 만든다. */
export interface Runtime {
  p: ProjectState;
  now(): Date;
  liveGate: LiveGate | null;
  sdk(): SdkPort | null;
  git: GitPort;
  policy: PolicyPort;
  safeText(s: string): string;
  log(msg: string): void;
  /** REV2 §R2-A.2 `ctx.core`와 같은 변환(toToolCode·InvalidArg·detached). bridge가 한 곳에서 구현한다. */
  core(kind: "read" | "mutation", call: (e: EngineClient) => Promise<CoreResult>): Promise<{ code: ResultCode; json: unknown | null; safeMessage: string }>;
}

export interface Mutex { run<T>(fn: () => Promise<T>): Promise<T>; readonly stats: { runs: number; active: number; maxActive: number }; }

/**
 * FIFO, 재진입 없음(REV2 §R2-A.5). 안에서 run을 다시 부르면 교착이다. 그래서 부르는 쪽이 중첩하지 않는다.
 * stats: runs(호출 수), active(지금 안에서 도는 수), maxActive(동시에 돈 최대 수, 항상 1이어야 한다).
 */
export function createMutex(): Mutex {
  let tail: Promise<unknown> = Promise.resolve();
  const stats = { runs: 0, active: 0, maxActive: 0 };
  return {
    stats,
    run<T>(fn: () => Promise<T>): Promise<T> {
      stats.runs++;
      const next = tail.then(async () => {
        stats.active++;
        stats.maxActive = Math.max(stats.maxActive, stats.active);
        try {
          return await fn();
        } finally {
          stats.active--;
        }
      });
      tail = next.catch(() => undefined);
      return next;
    },
  };
}

export type InternalPatch = Partial<Pick<Binding, "note" | "tainted" | "verifyJobId" | "taskAttempt" | "marker" | "baseSha" | "expectedSha"
  | "worktree" | "branch" | "workspaceId" | "lastTurnId" | "gitBaseline" | "checkout">>;

/** 원 문서 §5.8.2: wake 한 줄을 대기열에 넣는다(발송은 flushWake, mutex 밖). */
export function queueWake(p: ProjectState, taskId: string, dispatchId: string | null, what: string): void {
  p.wake.push({ taskId, dispatchId, what });
}

/**
 * REV2 §R2-A.2 setPhase. to == phase면 note·patch·updatedAt만(전이 아님, history 불변).
 * 쓴 뒤 부수 효과: verifier 종결이면 토큰 삭제, verifier FINISHED면 checkout 정리, 실제로 ATTENTION·FINISHED로 바뀌면 wake.
 */
export async function setPhase(rt: Runtime, dispatchId: string, to: DispatchPhase, why: string, patch: InternalPatch = {}): Promise<Binding> {
  const p = rt.p;
  const now = rt.now();
  let changed = false;
  const b = updateLedger(p.commonDir, p.projectKey, (l) => {
    const cur = l.dispatches[dispatchId];
    if (!cur) throw new Error(`binding 없음: ${dispatchId}`);
    let nb: Binding;
    if (cur.phase === to) {
      nb = { ...cur, updatedAt: now.toISOString() };
    } else {
      nb = transition(cur, to, rt.safeText(why), now);
      changed = true;
    }
    nb = { ...nb, ...patch, note: rt.safeText(patch.note ?? why) };
    l.dispatches[dispatchId] = nb;
    return nb;
  });
  let out = b;
  if (b.role === "verifier" && isTerminal(b.phase)) p.verifierTokens.delete(dispatchId);
  if (changed && b.role === "verifier" && b.phase === "FINISHED" && b.worktree) {
    let r: "removed" | "kept" = "kept";
    try {
      r = await rt.git.removeVerifyCheckout(p.root, b.worktree);
    } catch (e) {
      rt.log(`verifier checkout 정리 실패: ${rt.safeText(String((e as Error).message))}`);
    }
    if (r === "kept") {
      out = updateLedger(p.commonDir, p.projectKey, (l) => {
        const cur = l.dispatches[dispatchId];
        const nb = { ...cur, note: rt.safeText(`${cur.note}; checkout 남김`), updatedAt: rt.now().toISOString() };
        l.dispatches[dispatchId] = nb;
        return nb;
      });
    }
  }
  if (changed && (b.phase === "ATTENTION" || b.phase === "FINISHED")) {
    queueWake(p, b.taskId, dispatchId, `${b.taskId} ${b.role} ${b.phase}: ${b.note}`);
  }
  return out;
}

/** 원 문서 §5.8.2: Manager가 바쁘지 않으면 합쳐 보낸다. 발송 전 live gate. 실패는 로그만. mutex 밖에서 부른다. */
export async function flushWake(rt: Runtime): Promise<void> {
  const p = rt.p;
  if (p.wake.length === 0 || p.managerBusy) return;
  const lines = p.wake.splice(0);
  const manager = p.attach?.managerAgentId;
  const sdk = rt.sdk();
  if (!manager || p.detached) return;
  if (!sdk) {
    rt.log("wake 버림: Paseo SDK 핸들 없음");
    return;
  }
  const text = `[asterbraid] 상태 변화:\n${lines.map((x) => `- ${rt.safeText(x.what)}`).join("\n")}\nab_status로 확인한다. turn 완료는 작업 완료가 아니다.`;
  try {
    if (rt.liveGate) await rt.liveGate.beforeSend({ taskId: null, role: "manager", agentId: manager, kind: "wake" });
  } catch (e) {
    rt.log(`wake 보내지 않음(live gate): ${rt.safeText(String((e as Error).message))}`);
    return;
  }
  try {
    await sdk.send(manager, text);
  } catch (e) {
    rt.log(`wake 발송 실패: ${rt.safeText(String((e as Error).message))}`);
  }
}

export interface TurnAfterEvent { agent: { id: string; metadata?: unknown }; turnId: string | null; outcome: { kind: string } }

/** 이벤트의 에이전트에 맞는 binding(비종결 우선, 그다음 가장 최근). */
export function bindingOfAgent(dispatches: Record<string, Binding>, agentId: string): Binding | undefined {
  const all = Object.values(dispatches).filter((b) => b.agentId === agentId);
  return all.find((b) => !isTerminal(b.phase)) ?? all.sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : -1))[0];
}

/**
 * 원 문서 §5.8.1 + REV2 §R2-B.9. mutex 안에서 부른다.
 * 반환: "manager"(부르는 쪽이 mutex를 놓은 뒤 managerBusy=false·flushWake), "reconcile"(null turnId: 조회 트리거), "done".
 */
export async function handleTurnAfter(rt: Runtime, ev: TurnAfterEvent): Promise<"manager" | "reconcile" | "done"> {
  const p = rt.p;
  const agentId = ev.agent.id;
  if (p.attach && agentId === p.attach.managerAgentId) return "manager";
  const l = readLedger(p.commonDir);
  if (!l) return "done";
  const found = bindingOfAgent(l.dispatches, agentId);
  if (!found) return "done";
  if (ev.turnId === null) return "reconcile";
  const kind = String(ev.outcome?.kind ?? "unknown");
  const key = `${found.ownerEpoch}:${agentId}:${ev.turnId}:${kind}`;
  const dup = updateLedger(p.commonDir, p.projectKey, (x) => {
    if (x.events.includes(key)) return true;
    x.events.push(key);
    return false;
  });
  if (dup) return "done";
  const b = readLedger(p.commonDir)?.dispatches[found.dispatchId];
  if (!b || isTerminal(b.phase)) return "done";
  const r = await p.engine.status();
  if (r.code !== "OK") return "done";
  const task = findTask(r.json, b.taskId);
  if (coreLeft(b, task)) {
    await setPhase(rt, b.dispatchId, "FINISHED", `turn ${kind}, Core가 ${b.role} 상태를 떠남`);
  } else if (b.phase === "RUNNING" || b.phase === "ATTENTION") {
    const what = b.role === "implementer" ? "제출 안 함" : "증거 없음";
    await setPhase(rt, b.dispatchId, "ATTENTION", `turn ${kind}, Core ${String(task?.state)}(${what})`);
  } else {
    await setPhase(rt, b.dispatchId, b.phase, `turn ${kind} 관측`);
  }
  return "done";
}
