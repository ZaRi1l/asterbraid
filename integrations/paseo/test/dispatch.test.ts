// dispatch.ts 인수 테스트 DI-1~DI-13, LG-3·LG-4(dispatch·message). fake-sdk·가짜 Core·가짜 git 포트.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { argsSha, dispatch, message } from "../server/dispatch.ts";
import { readLedger, updateLedger } from "../server/ledger.ts";
import { core, makeFixture, putBinding, RecordingGate } from "./fake-sdk.ts";
import type { Fixture } from "./fake-sdk.ts";
import type { Binding, DispatchPhase } from "../shared/contracts.ts";

const BASE = "b".repeat(40);
const HEAD = "c".repeat(40);
const VTOKEN = "fake-verifier-token-DI8";

function implTask(f: Fixture, over: Record<string, unknown> = {}): Record<string, unknown> {
  const t: Record<string, unknown> = { id: "T1", title: "작업", state: "READY", base: BASE, branch: null, worktree: null, agent: null, reason: "", ...over };
  f.engine.tasks = [t];
  f.engine.replies.start = (id, pool, name) => {
    t.state = pool === "implement" ? "IMPLEMENTING" : t.state;
    if (pool === "implement") t.agent = name;
    else (t.verifiers as unknown[]).push({ agent: name, sha: t.head });
    return core("OK", { id, attempt: 2, marker: `[asterbraid] ${String(id)} ${String(pool)} a2`, ...(pool === "verify" ? { verifier_token: VTOKEN } : {}) });
  };
  return t;
}

function only(f: Fixture): Binding {
  const ds = Object.values(readLedger(f.commonDir)!.dispatches);
  assert.equal(ds.length, 1);
  return ds[0];
}

function phases(b: Binding): DispatchPhase[] {
  return b.history.map((h) => h.to);
}

const IN = { operationId: "op-dispatch-1", taskId: "T1", pool: "implement" as const };

test("DI-1 정상 implement dispatch: INTENT→RESERVED→CREATED→PROMPT_PENDING→RUNNING, 생성 1회, 첫 줄 marker, 생성 요청에 prompt 없음", async () => {
  const f = makeFixture();
  try {
    implTask(f);
    const r = await dispatch(f.rt, IN);
    assert.equal(r.code, "OK", r.safeMessage);
    const b = only(f);
    assert.deepEqual(phases(b), ["INTENT", "RESERVED", "CREATED", "PROMPT_PENDING", "RUNNING"]);
    assert.equal(f.sdk.count("createAgent"), 1);
    const req = f.sdk.calls.find((c) => c.fn === "createAgent")!.args[0] as Record<string, unknown>;
    assert.equal(req.agentId, b.agentId);
    assert.equal(req.modeId, "acceptEdits");
    assert.deepEqual(req.labels, { asterbraid_dispatch: b.dispatchId });
    assert.ok(!("prompt" in req) && !("initialPrompt" in req));
    const sent = f.sdk.calls.find((c) => c.fn === "send")!.args as [string, string];
    assert.equal(sent[0], b.agentId);
    assert.equal(sent[1].split("\n")[0], "[asterbraid] T1 implement a2");
    assert.match(b.assignmentName, /^pi-T1-[0-9a-f]{8}$/);
    assert.equal(b.branch, "ab/T1");
    assert.equal(b.baseSha, BASE);
    assert.equal(b.taskAttempt, 2);
    assert.equal((r.data as { phase: string }).phase, "RUNNING");
    assert.equal(readLedger(f.commonDir)!.operations[IN.operationId].result.code, "OK");
  } finally {
    f.cleanup();
  }
});

test("DI-2 ledger INTENT 기록이 createAgent보다 먼저(fake-sdk가 create 시점에 ledger를 읽음)", async () => {
  const f = makeFixture();
  try {
    implTask(f);
    let seen: Binding | undefined;
    f.sdk.onCreate = (req) => {
      seen = Object.values(readLedger(f.commonDir)!.dispatches).find((b) => b.agentId === req.agentId);
    };
    await dispatch(f.rt, IN);
    assert.ok(seen, "create 시점에 binding이 있다");
    assert.equal(seen!.phase, "RESERVED");
    assert.ok(seen!.worktree);
  } finally {
    f.cleanup();
  }
});

test("DI-3 start REFUSED → ABANDONED, 생성 0 / DI-4 start TIMEOUT → UNKNOWN, 생성 0, 재시도 0", async () => {
  const f = makeFixture();
  try {
    implTask(f);
    f.engine.replies.start = () => core("REFUSED", null, "거부");
    const r = await dispatch(f.rt, IN);
    assert.equal(r.code, "REFUSED");
    assert.equal(only(f).phase, "ABANDONED");
    f.engine.replies.start = () => core("TIMEOUT");
    const r2 = await dispatch(f.rt, { ...IN, operationId: "op-dispatch-2" });
    assert.equal(r2.code, "UNKNOWN");
    const u = Object.values(readLedger(f.commonDir)!.dispatches).find((b) => b.operationId === "op-dispatch-2")!;
    assert.equal(u.phase, "UNKNOWN");
    assert.equal(f.sdk.count("createAgent"), 0);
    assert.equal(f.engine.count("start"), 2);
  } finally {
    f.cleanup();
  }
});

test("DI-5 create가 outcome unknown 예외 → UNKNOWN, 두 번째 create 없음 / DI-6 같은 operationId 재호출 → 같은 agentId로 create 1회 더(에이전트 1개)", async () => {
  const f = makeFixture();
  try {
    implTask(f);
    f.sdk.createError = Object.assign(new Error("lost"), { outcome: "unknown" });
    const r = await dispatch(f.rt, IN);
    assert.equal(r.code, "UNKNOWN");
    assert.equal(only(f).phase, "UNKNOWN");
    assert.equal(f.sdk.count("createAgent"), 1);
    f.sdk.createError = null;
    const r2 = await dispatch(f.rt, IN);
    assert.equal(r2.code, "OK", r2.safeMessage);
    const creates = f.sdk.calls.filter((c) => c.fn === "createAgent").map((c) => (c.args[0] as { agentId: string }).agentId);
    assert.equal(creates.length, 2);
    assert.equal(creates[0], creates[1]);
    assert.equal(f.sdk.agents.size, 1);
    assert.equal(f.engine.count("start"), 1, "start 재호출 없음");
  } finally {
    f.cleanup();
  }
});

test("DI-7 send 결과 불명 → UNKNOWN, 재발송 0(같은 operationId 재호출도 저장 결과)", async () => {
  const f = makeFixture();
  try {
    implTask(f);
    f.sdk.sendError = new Error("socket closed");
    const r = await dispatch(f.rt, IN);
    assert.equal(r.code, "UNKNOWN");
    assert.equal(only(f).phase, "UNKNOWN");
    f.sdk.sendError = null;
    const r2 = await dispatch(f.rt, IN);
    assert.equal(r2.code, "UNKNOWN");
    assert.equal(f.sdk.count("send"), 1);
  } finally {
    f.cleanup();
  }
});

test("DI-8 verify dispatch: 토큰은 메모리에만(ledger 파일 바이트·binding·로그·결과에 없음) / DI-9 토큰 없음 → ABANDONED + ENVIRONMENT", async () => {
  const f = makeFixture();
  try {
    implTask(f, { state: "VERIFYING", head: HEAD, verifiers: [], agent: "pi-T1-old" });
    const r = await dispatch(f.rt, { operationId: "op-verify-1", taskId: "T1", pool: "verify" });
    assert.equal(r.code, "OK", r.safeMessage);
    const b = only(f);
    assert.equal(b.role, "verifier");
    assert.equal(b.expectedSha, HEAD);
    assert.match(b.assignmentName, /^pv-T1-[0-9a-f]{8}$/);
    assert.ok(b.checkout);
    assert.equal(f.p.verifierTokens.get(b.dispatchId), VTOKEN);
    const dir = join(f.commonDir, "claude-auto", "paseo-bridge");
    for (const n of readdirSync(dir)) if (n !== "attach") assert.ok(!readFileSync(join(dir, n), "utf8").includes(VTOKEN), n);
    assert.ok(!JSON.stringify(r).includes(VTOKEN));
    assert.ok(!f.logs.join("\n").includes(VTOKEN));
    assert.ok(!f.sdk.calls.some((c) => JSON.stringify(c.args).includes(VTOKEN)), "프롬프트·생성 요청에 없음");
  } finally {
    f.cleanup();
  }
  const g = makeFixture();
  try {
    implTask(g, { state: "VERIFYING", head: HEAD, verifiers: [] });
    g.engine.replies.start = () => core("OK", { id: "T1", attempt: 1, marker: "m" });
    const r = await dispatch(g.rt, { operationId: "op-verify-2", taskId: "T1", pool: "verify" });
    assert.equal(r.code, "ENVIRONMENT");
    assert.match(r.safeMessage, /호출자 확인이 꺼져/);
    assert.equal(only(g).phase, "ABANDONED");
    assert.equal(g.sdk.count("createAgent"), 0);
  } finally {
    g.cleanup();
  }
});

test("DI-10 live gate beforeSend throw → 발송 0, ATTENTION, note BUDGET / LG-3 dispatch 발송 전에 beforeSend(kind dispatch)", async () => {
  const f = makeFixture();
  try {
    implTask(f);
    const order: string[] = [];
    const gate = new RecordingGate(order);
    f.rt.liveGate = gate;
    const orig = f.sdk.send.bind(f.sdk);
    f.sdk.send = async (a, t) => { order.push("send"); return orig(a, t); };
    const ok = await dispatch(f.rt, IN);
    assert.equal(ok.code, "OK");
    assert.deepEqual(order, ["gate:dispatch", "send"]);
    implTask(f);
    gate.throwOn = "dispatch";
    const r = await dispatch(f.rt, { ...IN, operationId: "op-dispatch-9" });
    assert.equal(r.code, "ENVIRONMENT");
    const b = Object.values(readLedger(f.commonDir)!.dispatches).find((x) => x.operationId === "op-dispatch-9")!;
    assert.equal(b.phase, "ATTENTION");
    assert.equal(b.note, "BUDGET");
    assert.equal(f.sdk.count("send"), 1);
  } finally {
    f.cleanup();
  }
});

test("DI-11 재작업 dispatch(RETRY, Core에 worktree·branch 있음) → worktree 재사용 인자, 새 binding·새 agentId, 프롬프트에 이전 사유", async () => {
  const f = makeFixture();
  try {
    const wt = join(f.root, ".claude", "worktrees", "ab-T1");
    implTask(f, { state: "RETRY", branch: "ab/T1", worktree: wt, reason: "verifier FAIL: 시험 누락" });
    putBinding(f, { dispatchId: "old", phase: "FINISHED", agentId: "old-agent" });
    const r = await dispatch(f.rt, IN);
    assert.equal(r.code, "OK", r.safeMessage);
    const prep = f.git.calls.find((c) => c.fn === "prepareImplWorktree")!;
    assert.deepEqual(prep.args, [f.root, "T1"]);
    const nb = Object.values(readLedger(f.commonDir)!.dispatches).find((b) => b.dispatchId !== "old")!;
    assert.notEqual(nb.agentId, "old-agent");
    const text = f.sdk.calls.find((c) => c.fn === "send")!.args[1] as string;
    assert.match(text, /시험 누락/);
  } finally {
    f.cleanup();
  }
});

test("dispatch 1단계: 작업 상태가 READY·RETRY 아님 → REFUSED, expectedState 불일치 → STALE, admit 거부 → 그 코드, binding 없음", async () => {
  const f = makeFixture();
  try {
    implTask(f, { state: "IMPLEMENTING" });
    assert.equal((await dispatch(f.rt, IN)).code, "REFUSED");
    implTask(f);
    assert.equal((await dispatch(f.rt, { ...IN, operationId: "op-x-000002", expectedState: "RETRY" })).code, "STALE");
    f.rt.policy = { ...f.rt.policy, admit: () => ({ ok: false, code: "UNSUPPORTED", message: "설정 필요" }) };
    assert.equal((await dispatch(f.rt, { ...IN, operationId: "op-x-000003" })).code, "UNSUPPORTED");
    assert.deepEqual(readLedger(f.commonDir)!.dispatches, {});
    assert.equal(f.engine.count("start"), 0);
  } finally {
    f.cleanup();
  }
});

test("dispatch 4단계: worktree 준비 실패 → ATTENTION + ENVIRONMENT / 지문 불일치 → ATTENTION + REFUSED(UNSAFE_GIT)", async () => {
  const f = makeFixture();
  try {
    implTask(f);
    f.git.prepareImplWorktree = async () => { throw new Error("경로 충돌"); };
    const r = await dispatch(f.rt, IN);
    assert.equal(r.code, "ENVIRONMENT");
    assert.equal(only(f).phase, "ATTENTION");
  } finally {
    f.cleanup();
  }
  const g = makeFixture();
  try {
    implTask(g);
    g.git.fingerprint = async () => ({ sha256: "x", sharedSha256: "other", worktreeSha256: "w", worktreeEntries: 0, keys: { "config.worktree": "-" } });
    const r = await dispatch(g.rt, IN);
    assert.equal(r.code, "REFUSED");
    assert.match(r.safeMessage, /^UNSAFE_GIT/);
    assert.equal(only(g).phase, "ATTENTION");
    assert.equal(g.sdk.count("createAgent"), 0);
  } finally {
    g.cleanup();
  }
});

test("같은 operationId 다른 인자 → INVALID", async () => {
  const f = makeFixture();
  try {
    implTask(f);
    await dispatch(f.rt, IN);
    const r = await dispatch(f.rt, { ...IN, taskId: "T2" });
    assert.equal(r.code, "INVALID");
  } finally {
    f.cleanup();
  }
});

test("DI-13 같은 operationId 재호출: INTENT(이름 있음)→4단계·start 0 / INTENT(status 실패)→UNKNOWN / ATTENTION(4단계 실패)→RESERVED→4단계 / RUNNING→저장 결과 / 옛 epoch RESERVED→STALE", async () => {
  const f = makeFixture();
  try {
    implTask(f, { state: "IMPLEMENTING", agent: "pi-T1-aaaaaaaa" });
    const rec = (id: string, d: string) => ({
      tool: "ab_dispatch", argsSha256: "", at: "t", dispatchId: d,
      result: { ok: false, code: "UNKNOWN" as const, data: null, currentRevision: null, operationId: id, safeMessage: "" },
    });
    const put = (op: string, d: string, b: Partial<Binding>) => {
      putBinding(f, { dispatchId: d, operationId: op, worktree: null, ...b });
      updateLedger(f.commonDir, f.p.projectKey, (l) => { l.operations[op] = { ...rec(op, d), argsSha256: argsSha({ ...IN, operationId: op }) }; });
    };
    // INTENT + Core에 이름 있음
    put("op-intent-01", "d1", { phase: "INTENT" });
    const r1 = await dispatch(f.rt, { ...IN, operationId: "op-intent-01" });
    assert.equal(r1.code, "OK", r1.safeMessage);
    assert.equal(f.engine.count("start"), 0);
    // INTENT + status 실패
    put("op-intent-02", "d2", { phase: "INTENT" });
    f.engine.statusResult = () => core("TIMEOUT");
    const r2 = await dispatch(f.rt, { ...IN, operationId: "op-intent-02" });
    assert.equal(r2.code, "UNKNOWN");
    assert.equal(readLedger(f.commonDir)!.dispatches.d2.phase, "INTENT");
    f.engine.statusResult = null;
    // ATTENTION(4단계 실패 뒤)
    put("op-attn-0003", "d3", { phase: "ATTENTION", history: [{ at: "t", from: "RESERVED", to: "ATTENTION", why: "" }] });
    const r3 = await dispatch(f.rt, { ...IN, operationId: "op-attn-0003" });
    assert.equal(r3.code, "OK", r3.safeMessage);
    const h3 = readLedger(f.commonDir)!.dispatches.d3.history.map((h) => h.to);
    assert.deepEqual(h3.slice(0, 2), ["ATTENTION", "RESERVED"]);
    // RUNNING → 저장 결과(발송 없음)
    put("op-run-00004", "d4", { phase: "RUNNING" });
    const sends = f.sdk.count("send");
    const r4 = await dispatch(f.rt, { ...IN, operationId: "op-run-00004" });
    assert.equal(r4.code, "UNKNOWN");
    assert.equal(f.sdk.count("send"), sends);
    // 옛 epoch RESERVED
    put("op-old-00005", "d5", { phase: "RESERVED", ownerEpoch: 0 });
    const before = JSON.stringify(readLedger(f.commonDir)!.dispatches.d5);
    const r5 = await dispatch(f.rt, { ...IN, operationId: "op-old-00005" });
    assert.equal(r5.code, "STALE");
    assert.equal(JSON.stringify(readLedger(f.commonDir)!.dispatches.d5), before);
  } finally {
    f.cleanup();
  }
});

test("DI-12 ab_message: RUNNING(history 불변) / ATTENTION→RUNNING / UNKNOWN(send)→RUNNING / UNKNOWN(create)→REFUSED·발송 0 / 발송 불명→phase 불변·UNKNOWN", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "r", phase: "RUNNING" });
    putBinding(f, { dispatchId: "a", phase: "ATTENTION" });
    putBinding(f, { dispatchId: "us", phase: "UNKNOWN", history: [{ at: "t", from: "PROMPT_PENDING", to: "UNKNOWN", why: "" }] });
    putBinding(f, { dispatchId: "uc", phase: "UNKNOWN", history: [{ at: "t", from: "RESERVED", to: "UNKNOWN", why: "" }] });
    const r = await message(f.rt, "r", "hi");
    assert.deepEqual([r.code, r.phase], ["OK", "RUNNING"]);
    assert.equal(readLedger(f.commonDir)!.dispatches.r.history.length, 1);
    assert.equal((await message(f.rt, "a", "hi")).phase, "RUNNING");
    assert.equal((await message(f.rt, "us", "hi")).phase, "RUNNING");
    const n = f.sdk.count("send");
    const uc = await message(f.rt, "uc", "hi");
    assert.equal(uc.code, "REFUSED");
    assert.equal(f.sdk.count("send"), n);
    f.sdk.sendError = new Error("lost");
    const lost = await message(f.rt, "r", "hi");
    assert.deepEqual([lost.code, lost.phase], ["UNKNOWN", "RUNNING"]);
  } finally {
    f.cleanup();
  }
});

test("LG-3(message)·LG-4(message) beforeSend kind message가 send보다 먼저 / throw면 발송 0, phase 불변, ENVIRONMENT(BUDGET)", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "a", phase: "ATTENTION" });
    const order: string[] = [];
    const gate = new RecordingGate(order);
    f.rt.liveGate = gate;
    const orig = f.sdk.send.bind(f.sdk);
    f.sdk.send = async (x, t) => { order.push("send"); return orig(x, t); };
    gate.throwOn = "message";
    const r = await message(f.rt, "a", "hi");
    assert.equal(r.code, "ENVIRONMENT");
    assert.equal(readLedger(f.commonDir)!.dispatches.a.phase, "ATTENTION");
    assert.equal(readLedger(f.commonDir)!.dispatches.a.note, "BUDGET");
    assert.deepEqual(order, ["gate:message"]);
    gate.throwOn = null;
    await message(f.rt, "a", "hi");
    assert.deepEqual(order, ["gate:message", "gate:message", "send"]);
  } finally {
    f.cleanup();
  }
});
