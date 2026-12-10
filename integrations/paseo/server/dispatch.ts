// ab_dispatch 단계 실행·재개(M2-DESIGN §5.7.1·§5.7.2, REV2 §R2-B.5), ab_message(REV2 §R2-B.6).
// 프로젝트 mutex 안에서 불린다(잡지 않는다). ledger 잠금을 쥔 채 await하지 않는다(updateLedger fn은 동기).
// verifier 토큰은 ProjectState.verifierTokens(메모리)에만 둔다. ledger·프롬프트·결과·로그에 넣지 않는다.
import { createHash, randomUUID } from "node:crypto";
import { SHA40 } from "../shared/contracts.ts";
import { findTask, newBinding, resumeStep } from "./binding.ts";
import { canonicalJson, readLedger, updateLedger } from "./ledger.ts";
import { setPhase } from "./events.ts";
import { reconcileOne, statusCache } from "./reconcile.ts";
import type { Binding, DispatchPhase, DispatchPool, Ledger, ResultCode, ToolResult } from "../shared/contracts.ts";
import type { Runtime } from "./events.ts";
import type { ResumeStep } from "./binding.ts";

export interface DispatchInput { operationId: string; taskId: string; pool: DispatchPool; expectedState?: string; replace?: string; }

const UNSAFE_GIT = "UNSAFE_GIT: git 실행 설정·hook이 기준과 다르다. 사용자가 확인 뒤 ab_paseo.py attach로 기준을 다시 잡는다";

function sha256(s: string): string {
  return createHash("sha256").update(Buffer.from(s, "utf8")).digest("hex");
}

/** REV2 §R2-A.2 opBegin과 같은 규칙: operationId 키를 뺀 입력의 정규 JSON sha256. */
export function argsSha(input: Record<string, unknown>): string {
  const rest: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(input)) if (k !== "operationId") rest[k] = v;
  return sha256(canonicalJson(rest));
}

function result(rt: Runtime, code: ResultCode, data: unknown, operationId: string, msg = ""): ToolResult {
  return { ok: code === "OK", code, data, currentRevision: null, operationId, safeMessage: code === "OK" ? "" : rt.safeText(msg) };
}

function saveResult(rt: Runtime, operationId: string, r: ToolResult): ToolResult {
  updateLedger(rt.p.commonDir, rt.p.projectKey, (l) => {
    const rec = l.operations[operationId];
    if (rec) l.operations[operationId] = { ...rec, result: r };
  });
  return r;
}

function current(rt: Runtime, id: string): Binding {
  const b = readLedger(rt.p.commonDir)?.dispatches[id];
  if (!b) throw new Error(`binding 없음: ${id}`);
  return b;
}

export const NO_VERIFIER_TOKEN = "verifier 토큰 없음";

/**
 * Core start 뒤 토큰이 없어 버린 verifier binding → Core에 남은 verify 배정 경고(사람용, 비밀 없음).
 * 같은 작업에 더 나중에 만든 버리지 않은 verifier binding이 있으면(재배정됨) 내지 않는다.
 */
export function leftoverWarnings(l: Ledger): string[] {
  const all = Object.values(l.dispatches);
  return all
    .filter((b) => b.role === "verifier" && b.phase === "ABANDONED" && b.note === NO_VERIFIER_TOKEN)
    .filter((b) => !all.some((x) => x.role === "verifier" && x.taskId === b.taskId && x.phase !== "ABANDONED" && x.createdAt > b.createdAt))
    .map((b) => `${b.taskId}: verify 배정 ${b.assignmentName}이 Core에 남았다(토큰 없음으로 버림, 자동 해제 안 함). manager가 ab_dispatch replace=${b.assignmentName}로 재배정한다`);
}

/** start 출력에서 프롬프트에 넘길 것만 남긴다(verifier_token 제거). */
function startForPrompt(json: unknown): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (json && typeof json === "object") for (const [k, v] of Object.entries(json)) if (k !== "verifier_token") out[k] = v;
  return out;
}

function okData(b: Binding): Record<string, unknown> {
  return { dispatchId: b.dispatchId, agentId: b.agentId, assignmentName: b.assignmentName, worktree: b.worktree, branch: b.branch, attempt: b.taskAttempt, phase: b.phase };
}

/** ab_dispatch. 결과는 operation 기록에도 남긴다. */
export async function dispatch(rt: Runtime, input: DispatchInput): Promise<ToolResult> {
  const opId = input.operationId;
  const aSha = argsSha(input as unknown as Record<string, unknown>);
  const l = readLedger(rt.p.commonDir);
  const rec = l?.operations[opId];
  if (rec) return resume(rt, input, rec.tool === "ab_dispatch" && rec.argsSha256 === aSha ? rec.dispatchId : null, rec.result);

  // 1단계: admit·역할 지침·Core 작업 상태
  const role = input.pool === "implement" ? "implementer" : "verifier";
  const adm = rt.policy.admit(rt.p.root, role);
  if (!adm.ok) return result(rt, adm.code, null, opId, adm.message);
  const rp = rt.policy.rolePrompt(rt.p.root, role);
  if (!rp.ok) return result(rt, "UNSUPPORTED", null, opId, "역할 지침 없음");
  const st = await rt.core("read", (e) => e.status());
  if (st.code !== "OK") return result(rt, st.code, null, opId, st.safeMessage || "Core 상태를 읽지 못했다");
  const task = findTask(st.json, input.taskId);
  if (!task) return result(rt, "REFUSED", null, opId, `작업 없음: ${input.taskId}`);
  if (input.expectedState !== undefined && task.state !== input.expectedState) {
    return result(rt, "STALE", null, opId, `작업 상태가 ${String(task.state)}다(기대 ${input.expectedState})`);
  }
  if (role === "implementer" && task.state !== "READY" && task.state !== "RETRY") {
    return result(rt, "REFUSED", null, opId, `${String(task.state)} 상태라 구현을 배정할 수 없다`);
  }
  if (role === "verifier" && ((task.state !== "VERIFYING" && task.state !== "READY_TO_MERGE") || typeof task.head !== "string" || !SHA40.test(task.head))) {
    return result(rt, "REFUSED", null, opId, `${String(task.state)} 상태라 검증을 배정할 수 없다`);
  }

  // 2단계: INTENT + operation 기록(같은 쓰기)
  const dispatchId = randomUUID();
  const b0 = newBinding({
    dispatchId, operationId: opId, ownerEpoch: rt.p.attach.epoch, taskId: input.taskId, role,
    assignmentName: `${role === "implementer" ? "pi" : "pv"}-${input.taskId}-${dispatchId.slice(0, 8)}`,
    modelId: adm.modelId, configRevision: adm.revision, agentId: randomUUID(), now: rt.now(),
  });
  const pending = result(rt, "UNKNOWN", null, opId, "처리 중이거나 결과를 모른다");
  updateLedger(rt.p.commonDir, rt.p.projectKey, (x) => {
    x.dispatches[dispatchId] = b0;
    x.operations[opId] = { tool: "ab_dispatch", argsSha256: aSha, at: rt.now().toISOString(), dispatchId, result: pending };
  });

  // 3단계: Core start
  const s = await rt.core("mutation", (e) => e.start(input.taskId, input.pool, b0.assignmentName, input.replace));
  if (s.code === "UNKNOWN") {
    await setPhase(rt, dispatchId, "UNKNOWN", "Core start 결과 불명");
    return saveResult(rt, opId, result(rt, "UNKNOWN", { dispatchId }, opId, "Core start 결과를 모른다. ab_recover_status로 확인한다"));
  }
  if (s.code !== "OK") {
    await setPhase(rt, dispatchId, "ABANDONED", `Core start ${s.code}`);
    return saveResult(rt, opId, result(rt, s.code, { dispatchId }, opId, s.safeMessage || `Core start ${s.code}`));
  }
  const sj = (s.json ?? {}) as Record<string, unknown>;
  if (role === "verifier") {
    const tok = sj.verifier_token;
    if (typeof tok !== "string" || tok.length === 0) {
      // Core start는 성공했으므로 verify 배정은 Core에 남는다. V0.1은 자동 해제하지 않는다(D-49 노트):
      // ab_status warnings(leftoverWarnings)로 보이고, manager가 ab_dispatch replace=<이 배정 이름>으로 재배정한다.
      await setPhase(rt, dispatchId, "ABANDONED", NO_VERIFIER_TOKEN);
      return saveResult(rt, opId, result(rt, "ENVIRONMENT", { dispatchId }, opId, "호출자 확인이 꺼져 있다(owner가 paseo가 아님)"));
    }
    rt.p.verifierTokens.set(dispatchId, tok);
  }
  await setPhase(rt, dispatchId, "RESERVED", "Core start OK", {
    taskAttempt: Number.isInteger(sj.attempt) ? (sj.attempt as number) : null,
    marker: typeof sj.marker === "string" ? sj.marker : null,
  });
  if (rt.liveGate?.fault("dispatch.after_start")) {
    await setPhase(rt, dispatchId, "UNKNOWN", "fault: dispatch.after_start");
    return saveResult(rt, opId, result(rt, "UNKNOWN", { dispatchId }, opId, "fault dispatch.after_start"));
  }
  return runFrom(rt, input, dispatchId, "step4", startForPrompt(sj));
}

/** REV2 §R2-B.5 0단계. */
async function resume(rt: Runtime, input: DispatchInput, dispatchId: string | null, saved: ToolResult): Promise<ToolResult> {
  const opId = input.operationId;
  if (dispatchId === null) return result(rt, "INVALID", null, opId, "operationId 재사용");
  const l = readLedger(rt.p.commonDir)!;
  let b = l.dispatches[dispatchId];
  if (!b) return saved;
  if (b.phase !== "FINISHED" && b.phase !== "ABANDONED" && b.ownerEpoch !== rt.p.attach.epoch) {
    return result(rt, "STALE", { dispatchId }, opId, "소유 epoch가 바뀌었다");
  }
  let step = resumeStep(b);
  if (step === "reconcile") {
    await reconcileOne(rt, dispatchId, statusCache(rt));
    b = current(rt, dispatchId);
    if (b.phase === "ABANDONED") return saveResult(rt, opId, result(rt, "REFUSED", { dispatchId }, opId, "Core에 배정이 없다"));
    step = resumeStep(b);
    if (step === "reconcile") return result(rt, "UNKNOWN", { dispatchId }, opId, "Core·Paseo 상태를 확인하지 못했다");
  }
  if (step === null) return readLedger(rt.p.commonDir)?.operations[opId]?.result ?? saved;
  if (step === "step4" && b.phase === "ATTENTION") await setPhase(rt, dispatchId, "RESERVED", "dispatch 재개");
  return runFrom(rt, input, dispatchId, step, { marker: b.marker, attempt: b.taskAttempt });
}

async function stop(rt: Runtime, opId: string, dispatchId: string, to: DispatchPhase, code: ResultCode, why: string, msg: string, note?: string): Promise<ToolResult> {
  await setPhase(rt, dispatchId, to, why, note === undefined ? {} : { note });
  return saveResult(rt, opId, result(rt, code, { dispatchId }, opId, msg));
}

/** 4~8단계. */
async function runFrom(rt: Runtime, input: DispatchInput, dispatchId: string, from: ResumeStep, start: Record<string, unknown>): Promise<ToolResult> {
  const opId = input.operationId;
  let b = current(rt, dispatchId);
  let task: Record<string, unknown> = { id: b.taskId };

  if (from === "step4") {
    const st = await rt.core("read", (e) => e.status());
    const t = st.code === "OK" ? findTask(st.json, b.taskId) : undefined;
    if (!t) return stop(rt, opId, dispatchId, "ATTENTION", "ENVIRONMENT", "worktree 준비 실패", "Core 작업을 읽지 못했다");
    task = t;
    const base = typeof t.base === "string" ? t.base : null;
    let wt: string;
    let branch: string | null = null;
    let expectedSha: string | null = b.expectedSha;
    try {
      if (b.role === "implementer") {
        if (!base) throw new Error("base 없음");
        const r = await rt.git.prepareImplWorktree(rt.p.root, b.taskId, base, typeof t.branch === "string" ? t.branch : null, typeof t.worktree === "string" ? t.worktree : null);
        wt = r.worktree;
        branch = r.branch;
      } else {
        expectedSha = String(t.head);
        wt = (await rt.git.prepareVerifyCheckout(rt.p.root, b.taskId, dispatchId, expectedSha)).worktree;
      }
    } catch (e) {
      return stop(rt, opId, dispatchId, "ATTENTION", "ENVIRONMENT", "worktree 준비 실패", `worktree 준비 실패: ${String((e as Error).message)}`);
    }
    let fp;
    try {
      fp = await rt.git.fingerprint(wt);
    } catch {
      return stop(rt, opId, dispatchId, "ATTENTION", "REFUSED", "지문 계산 실패", `${UNSAFE_GIT} (지문 계산 실패)`);
    }
    if (fp.sharedSha256 !== rt.p.attach.gitBaseline || fp.worktreeEntries !== 0 || (fp.keys["config.worktree"] ?? "-") !== "-") {
      return stop(rt, opId, dispatchId, "ATTENTION", "REFUSED", "UNSAFE_GIT", UNSAFE_GIT);
    }
    const checkout = b.role === "verifier" ? await rt.git.snapshot(wt) : null;
    b = await setPhase(rt, dispatchId, "RESERVED", "worktree 준비", {
      worktree: wt, branch, baseSha: base, expectedSha, gitBaseline: fp.sha256,
      checkout: checkout ? { ...checkout, gitFingerprint: fp.sha256 } : null,
    });
    from = "step5";
  }

  if (from === "step5") {
    const sdk = rt.sdk();
    if (!sdk) return stop(rt, opId, dispatchId, "ATTENTION", "ENVIRONMENT", "SDK 없음", "Paseo SDK 핸들 없음");
    const prof = rt.policy.profile(b.role);
    const adm = rt.policy.admit(rt.p.root, b.role);
    const provider = adm.ok ? adm.provider : `claude/${b.modelId}`;
    let workspaceId: string;
    try {
      workspaceId = (await sdk.openWorkspace(b.worktree!)).workspaceId;
    } catch (e) {
      return stop(rt, opId, dispatchId, "ATTENTION", "ENVIRONMENT", "workspace 열기 실패", `workspace 열기 실패: ${String((e as Error).message)}`);
    }
    const title = b.role === "implementer" ? `${b.taskId} implementer a${b.taskAttempt ?? "?"}` : `${b.taskId} verifier ${dispatchId.slice(0, 8)}`;
    try {
      await sdk.createAgent({
        workspaceId, agentId: b.agentId, provider, modeId: prof.modeId, options: prof.options,
        labels: { asterbraid_dispatch: dispatchId }, metadata: { asterbraid: { dispatchId, taskId: b.taskId, role: b.role } }, title,
      });
    } catch (e) {
      const err = e as { code?: unknown; outcome?: unknown; message?: unknown };
      let exists = false;
      if (err.code === "agent_id_conflict" || /agent_id_conflict/.test(String(err.message))) {
        try {
          exists = (await sdk.getAgent(b.agentId)).exists;
        } catch {
          exists = false;
        }
      }
      if (!exists) {
        if (err.outcome === "unknown" || /timeout|timed out/i.test(String(err.message)) || err.code === "agent_id_conflict") {
          return stop(rt, opId, dispatchId, "UNKNOWN", "UNKNOWN", "에이전트 생성 결과 불명", "에이전트 생성 결과를 모른다. ab_recover_status로 확인한다");
        }
        return stop(rt, opId, dispatchId, "ATTENTION", "ENVIRONMENT", "에이전트 생성 실패", `에이전트 생성 실패: ${String(err.message)}`);
      }
    }
    b = await setPhase(rt, dispatchId, "CREATED", "에이전트 생성", { workspaceId });
    if (rt.liveGate?.fault("dispatch.after_create")) {
      // 생성 뒤 bridge가 죽은 것을 흉내 낸다: durable phase는 CREATED로 둔다(CREATED→UNKNOWN은 전이표 밖).
      return saveResult(rt, opId, result(rt, "UNKNOWN", { dispatchId }, opId, "fault dispatch.after_create"));
    }
    from = "step6";
  }

  // 6단계: 프롬프트
  if (Object.keys(task).length <= 1) {
    const st = await rt.core("read", (e) => e.status());
    task = (st.code === "OK" ? findTask(st.json, b.taskId) : undefined) ?? task;
  }
  let handoffText: string | null = null;
  if (start.handoff !== undefined && start.handoff !== null) {
    const h = await rt.core("read", (e) => e.handoffShow(b.taskId));
    const text = (h.json as { text?: unknown } | null)?.text;
    if (h.code === "OK" && typeof text === "string") handoffText = text;
  }
  const prompt = rt.policy.dispatchPrompt({
    role: b.role, start: { ...start, marker: start.marker ?? b.marker }, task, worktree: b.worktree!, branch: b.branch, baseSha: b.baseSha,
    headSha: b.expectedSha ?? (typeof task.head === "string" ? task.head : null), handoffText, verifyReport: b.role === "verifier" ? verifyReport(rt, b) : null,
  });
  b = await setPhase(rt, dispatchId, "PROMPT_PENDING", "발송 직전");

  // 7단계: live gate → send
  try {
    if (rt.liveGate) await rt.liveGate.beforeSend({ taskId: b.taskId, role: b.role, agentId: b.agentId, kind: "dispatch" });
  } catch {
    return stop(rt, opId, dispatchId, "ATTENTION", "ENVIRONMENT", "BUDGET", "live 예산 확인에서 발송을 거부했다", "BUDGET");
  }
  const sdk = rt.sdk();
  if (!sdk) return stop(rt, opId, dispatchId, "ATTENTION", "ENVIRONMENT", "SDK 없음", "Paseo SDK 핸들 없음");
  try {
    await sdk.send(b.agentId, prompt);
  } catch {
    return stop(rt, opId, dispatchId, "UNKNOWN", "UNKNOWN", "발송 결과 불명", "발송 결과를 모른다. 자동으로 다시 보내지 않는다(ab_message로 명시적으로 다시 보낸다)");
  }
  b = await setPhase(rt, dispatchId, "RUNNING", "발송 OK");
  return saveResult(rt, opId, result(rt, "OK", okData(b), opId));
}

/** 검증 프롬프트용 verify job 요약: 같은 작업·sha의 가장 최근 끝난 verify job. 없으면 null. */
function verifyReport(rt: Runtime, b: Binding): { status: string; scope: string; commit: string } | null {
  const jobs = Object.values(readLedger(rt.p.commonDir)?.jobs ?? {})
    .filter((j) => j.kind === "verify" && j.taskId === b.taskId && j.sha === b.expectedSha && j.state === "done")
    .sort((x, y) => (x.startedAt < y.startedAt ? 1 : -1));
  const j = jobs[0];
  if (!j || !j.sha) return null;
  return { status: j.code === "OK" ? "PASS" : String(j.code), scope: j.code === "OK" ? "full" : "unknown", commit: j.sha };
}

/** REV2 §R2-B.6 ab_message. */
export async function message(rt: Runtime, dispatchId: string, text: string): Promise<{ code: ResultCode; phase: DispatchPhase; safeMessage: string }> {
  const b = readLedger(rt.p.commonDir)?.dispatches[dispatchId];
  if (!b) return { code: "REFUSED", phase: "ABANDONED", safeMessage: "binding 없음" };
  const sendStage = b.phase === "UNKNOWN" && b.history[b.history.length - 1]?.from === "PROMPT_PENDING";
  if (b.phase !== "RUNNING" && b.phase !== "ATTENTION" && !sendStage) {
    return { code: "REFUSED", phase: b.phase, safeMessage: "이 단계에서는 메시지를 보낼 수 없다" };
  }
  try {
    if (rt.liveGate) await rt.liveGate.beforeSend({ taskId: b.taskId, role: b.role, agentId: b.agentId, kind: "message" });
  } catch {
    await setPhase(rt, dispatchId, b.phase, "BUDGET");
    return { code: "ENVIRONMENT", phase: b.phase, safeMessage: "live 예산 확인에서 발송을 거부했다(BUDGET)" };
  }
  const sdk = rt.sdk();
  if (!sdk) return { code: "ENVIRONMENT", phase: b.phase, safeMessage: "Paseo SDK 핸들 없음" };
  try {
    await sdk.send(b.agentId, text);
  } catch {
    await setPhase(rt, dispatchId, b.phase, "메시지 발송 결과 불명");
    return { code: "UNKNOWN", phase: b.phase, safeMessage: "메시지 발송 결과 불명" };
  }
  const nb = await setPhase(rt, dispatchId, "RUNNING", "메시지 발송");
  return { code: "OK", phase: nb.phase, safeMessage: "" };
}
