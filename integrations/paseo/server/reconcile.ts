// ledger ↔ Core ↔ Paseo 정합(REV2 §R2-B.4, 원 문서 §5.8.3 대체). ledger phase만 바꾼다. Core 변경 함수를 부르지 않는다(RE-5).
// mutex를 잡지 않는다(reconcileBody). mutex 밖에서 부르는 쪽이 mutex.run(() => reconcileBody(rt))로 감싼다.
import { coreLeft, findTask, isTerminal, unknownStage } from "./binding.ts";
import { readLedger, updateLedger } from "./ledger.ts";
import { setPhase } from "./events.ts";
import type { Binding, CoreResult, DispatchPhase } from "../shared/contracts.ts";
import type { Runtime } from "./events.ts";

export interface ReconcileReport {
  changed: { dispatchId: string; from: DispatchPhase; to: DispatchPhase }[];
  unknown: string[];
  lostJobs: string[];
}

/** status()를 한 번만 부르는 조회기. 실패면 null. */
export function statusCache(rt: Runtime): () => Promise<unknown | null> {
  let done: Promise<CoreResult> | null = null;
  return async () => {
    if (done === null) done = rt.p.engine.status();
    const r: CoreResult = await done;
    return r.code === "OK" ? r.json : null;
  };
}

/** 배정 이름이 Core에 있는가(구현: task.agent, 검증: verifiers[].agent). */
function nameInCore(b: Binding, task: Record<string, unknown> | undefined): boolean {
  if (!task) return false;
  if (b.role === "implementer") return task.agent === b.assignmentName;
  const vs = Array.isArray(task.verifiers) ? (task.verifiers as Record<string, unknown>[]) : [];
  return vs.some((v) => v.agent === b.assignmentName);
}

async function agentState(rt: Runtime, agentId: string): Promise<"present" | "gone" | null> {
  const sdk = rt.sdk();
  if (!sdk) return null;
  try {
    const a = await sdk.getAgent(agentId);
    return a.exists && !a.archived ? "present" : "gone";
  } catch {
    return null;
  }
}

/** binding 하나에 §R2-B.4 표(위에서 처음 맞는 행) + 옛 epoch 정리를 적용한다. 바뀐 phase 목록을 돌려준다. */
export async function reconcileOne(rt: Runtime, dispatchId: string, status: () => Promise<unknown | null>): Promise<{ from: DispatchPhase; to: DispatchPhase }[]> {
  const out: { from: DispatchPhase; to: DispatchPhase }[] = [];
  const cur = (): Binding | undefined => readLedger(rt.p.commonDir)?.dispatches[dispatchId];
  const move = async (to: DispatchPhase, why: string): Promise<void> => {
    const b = cur()!;
    const from = b.phase;
    await setPhase(rt, dispatchId, to, why);
    if (from !== to) out.push({ from, to });
  };
  let b = cur();
  if (!b || isTerminal(b.phase)) return out;
  const stage = b.phase === "UNKNOWN" ? unknownStage(b) : null;
  if (b.phase === "INTENT" || stage === "start") {
    const json = await status();
    if (json !== null) {
      if (nameInCore(b, findTask(json, b.taskId))) await move("RESERVED", "reconcile: Core에 배정 있음");
      else await move("ABANDONED", "reconcile: Core에 배정 없음");
    }
  } else {
    const json = await status();
    if (json !== null && coreLeft(b, findTask(json, b.taskId))) {
      await move("FINISHED", `reconcile: Core가 ${b.role} 상태를 떠남`);
    } else if (stage === "create") {
      const a = await agentState(rt, b.agentId);
      if (a === "present") await move("CREATED", "reconcile: 에이전트 있음");
      else if (a === "gone") await move("RESERVED", "reconcile: 에이전트 없음(같은 agentId로 다시 만든다)");
    } else if (b.phase === "PROMPT_PENDING") {
      await move("UNKNOWN", "reconcile: 발송 여부를 모른다");
    } else if (b.phase === "CREATED" || b.phase === "RUNNING" || b.phase === "ATTENTION") {
      if ((await agentState(rt, b.agentId)) === "gone") await move("ATTENTION", "reconcile: 에이전트 없음·보관됨");
    }
  }
  b = cur();
  const attach = readLedger(rt.p.commonDir)?.attach ?? rt.p.attach;
  if (b && attach && b.ownerEpoch !== attach.epoch && (b.phase === "RESERVED" || b.phase === "CREATED")) {
    await move("ATTENTION", "소유 epoch 바뀜");
  }
  return out;
}

/** 비종결 binding 전부와 running job을 정합한다. mutex를 잡지 않는다. */
export async function reconcileBody(rt: Runtime): Promise<ReconcileReport> {
  const report: ReconcileReport = { changed: [], unknown: [], lostJobs: [] };
  const l = readLedger(rt.p.commonDir);
  if (!l) return report;
  const status = statusCache(rt);
  for (const b of Object.values(l.dispatches)) {
    if (isTerminal(b.phase)) continue;
    for (const c of await reconcileOne(rt, b.dispatchId, status)) report.changed.push({ dispatchId: b.dispatchId, ...c });
  }
  const lost = Object.values(l.jobs).filter((j) => j.state === "running" && !rt.p.runningJobs.has(j.jobId)).map((j) => j.jobId);
  if (lost.length > 0) {
    updateLedger(rt.p.commonDir, rt.p.projectKey, (x) => {
      for (const id of lost) if (x.jobs[id]?.state === "running") x.jobs[id] = { ...x.jobs[id], state: "lost", endedAt: rt.now().toISOString() };
    });
    report.lostJobs = lost;
  }
  const after = readLedger(rt.p.commonDir);
  report.unknown = after ? Object.values(after.dispatches).filter((b) => b.phase === "UNKNOWN").map((b) => b.dispatchId) : [];
  return report;
}
