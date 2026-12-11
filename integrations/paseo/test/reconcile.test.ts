// reconcile.ts 인수 테스트 RE-1~RE-8(REV2 §R2-B.4). 가짜 Core·fake-sdk.
import { test } from "node:test";
import assert from "node:assert/strict";
import { reconcileBody } from "../server/reconcile.ts";
import { readLedger, updateLedger } from "../server/ledger.ts";
import { unknownStage } from "../server/binding.ts";
import { core, makeFixture, putBinding } from "./fake-sdk.ts";
import type { Fixture } from "./fake-sdk.ts";
import type { DispatchPhase } from "../shared/contracts.ts";

const H1 = "1".repeat(40);
function phase(f: Fixture, id: string): DispatchPhase {
  return readLedger(f.commonDir)!.dispatches[id].phase;
}
function hist(from: DispatchPhase, to: DispatchPhase) {
  return [{ at: "t", from: null, to: "INTENT" as DispatchPhase, why: "" }, { at: "t", from, to, why: "" }];
}
const IMPL = { id: "T1", state: "IMPLEMENTING", agent: "pi-T1-aaaaaaaa" };

test("RE-1 INTENT + Core에 배정 이름 있음 / 없음 → RESERVED / ABANDONED", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "a", phase: "INTENT" });
    putBinding(f, { dispatchId: "b", phase: "INTENT", taskId: "T2", assignmentName: "pi-T2-bbbbbbbb" });
    f.engine.tasks = [IMPL, { id: "T2", state: "READY", agent: null }];
    const r = await reconcileBody(f.rt);
    assert.equal(phase(f, "a"), "RESERVED");
    assert.equal(phase(f, "b"), "ABANDONED");
    assert.equal(r.changed.length, 2);
    assert.equal(f.engine.count("start"), 0);
  } finally {
    f.cleanup();
  }
});

test("RE-1u start 단계 UNKNOWN + 이름 있음 / 없음 / status TIMEOUT, INTENT + status 실패 → RESERVED / ABANDONED / 그대로 / 그대로, start 0", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "a", phase: "UNKNOWN", history: hist("INTENT", "UNKNOWN") });
    putBinding(f, { dispatchId: "b", phase: "UNKNOWN", history: hist("INTENT", "UNKNOWN"), taskId: "T2", assignmentName: "pi-T2-bbbbbbbb" });
    f.engine.tasks = [IMPL, { id: "T2", state: "READY" }];
    await reconcileBody(f.rt);
    assert.equal(phase(f, "a"), "RESERVED");
    assert.equal(phase(f, "b"), "ABANDONED");
    putBinding(f, { dispatchId: "c", phase: "UNKNOWN", history: hist("INTENT", "UNKNOWN") });
    putBinding(f, { dispatchId: "d", phase: "INTENT" });
    f.engine.statusResult = () => core("TIMEOUT");
    await reconcileBody(f.rt);
    assert.equal(phase(f, "c"), "UNKNOWN");
    assert.equal(phase(f, "d"), "INTENT");
    assert.equal(f.engine.count("start"), 0);
  } finally {
    f.cleanup();
  }
});

test("RE-2 UNKNOWN(생성) + 에이전트 있음 / 없음 → CREATED / RESERVED, SDK 오류 → 그대로", async () => {
  const f = makeFixture();
  try {
    f.engine.tasks = [IMPL];
    putBinding(f, { dispatchId: "a", phase: "UNKNOWN", history: hist("RESERVED", "UNKNOWN"), agentId: "ag-a" });
    putBinding(f, { dispatchId: "b", phase: "UNKNOWN", history: hist("RESERVED", "UNKNOWN"), agentId: "ag-b" });
    f.sdk.agents.set("ag-a", { id: "ag-a", workspaceId: "w", cwd: "c", exists: true, archived: false });
    await reconcileBody(f.rt);
    assert.equal(phase(f, "a"), "CREATED");
    assert.equal(phase(f, "b"), "RESERVED");
    putBinding(f, { dispatchId: "c", phase: "UNKNOWN", history: hist("RESERVED", "UNKNOWN"), agentId: "ag-c" });
    f.sdk.getError = new Error("down");
    await reconcileBody(f.rt);
    assert.equal(phase(f, "c"), "UNKNOWN");
  } finally {
    f.cleanup();
  }
});

test("RE-3 UNKNOWN(발송) → UNKNOWN 유지, 발송 0, 보고서 unknown", async () => {
  const f = makeFixture();
  try {
    f.engine.tasks = [IMPL];
    putBinding(f, { dispatchId: "a", phase: "UNKNOWN", history: hist("PROMPT_PENDING", "UNKNOWN") });
    const r = await reconcileBody(f.rt);
    assert.equal(phase(f, "a"), "UNKNOWN");
    assert.deepEqual(r.unknown, ["a"]);
    assert.equal(f.sdk.count("send"), 0);
  } finally {
    f.cleanup();
  }
});

test("RE-4 running job, 새 프로세스(메모리에 없음) → lost", async () => {
  const f = makeFixture();
  try {
    updateLedger(f.commonDir, f.p.projectKey, (l) => {
      l.jobs.j1 = { jobId: "j1", kind: "verify", taskId: "T1", sha: H1, state: "running", code: null, summary: "", startedAt: "t", endedAt: null };
      l.jobs.j2 = { jobId: "j2", kind: "integrate", taskId: "T1", sha: null, state: "running", code: null, summary: "", startedAt: "t", endedAt: null };
    });
    f.p.runningJobs.set("j2", { jobId: "j2", done: new Promise(() => undefined) } as never);
    const r = await reconcileBody(f.rt);
    assert.deepEqual(r.lostJobs, ["j1"]);
    const l = readLedger(f.commonDir)!;
    assert.equal(l.jobs.j1.state, "lost");
    assert.equal(l.jobs.j2.state, "running");
  } finally {
    f.cleanup();
  }
});

test("RE-5 reconcile은 Core 변경 명령을 부르지 않는다(모든 행)", async () => {
  const f = makeFixture();
  try {
    f.engine.tasks = [IMPL];
    for (const [i, p] of (["INTENT", "RESERVED", "CREATED", "PROMPT_PENDING", "RUNNING", "ATTENTION"] as DispatchPhase[]).entries()) {
      putBinding(f, { dispatchId: `d${i}`, phase: p });
    }
    putBinding(f, { dispatchId: "u1", phase: "UNKNOWN", history: hist("INTENT", "UNKNOWN") });
    putBinding(f, { dispatchId: "u2", phase: "UNKNOWN", history: hist("RESERVED", "UNKNOWN") });
    await reconcileBody(f.rt);
    assert.equal(f.engine.mutations(), 0);
    assert.ok(f.engine.calls.every((c) => c.fn === "status"));
    assert.equal(f.engine.count("status"), 1, "status는 한 번만");
  } finally {
    f.cleanup();
  }
});

test("RE-6 재시작 뒤 PROMPT_PENDING(Core 그대로) → UNKNOWN, unknownStage == send, 발송 0", async () => {
  const f = makeFixture();
  try {
    f.engine.tasks = [IMPL];
    putBinding(f, { dispatchId: "a", phase: "PROMPT_PENDING" });
    await reconcileBody(f.rt);
    const b = readLedger(f.commonDir)!.dispatches.a;
    assert.equal(b.phase, "UNKNOWN");
    assert.equal(unknownStage(b), "send");
    assert.equal(f.sdk.count("send"), 0);
  } finally {
    f.cleanup();
  }
});

test("RE-7 RESERVED·CREATED·PROMPT_PENDING이고 Core 떠남 → FINISHED / CREATED·RUNNING 에이전트 없음 → ATTENTION", async () => {
  const f = makeFixture();
  try {
    f.engine.tasks = [{ id: "T1", state: "VERIFYING", agent: "pi-T1-aaaaaaaa" }, { id: "T2", state: "IMPLEMENTING", agent: "pi-T2-x" }];
    putBinding(f, { dispatchId: "a", phase: "RESERVED" });
    putBinding(f, { dispatchId: "b", phase: "CREATED" });
    putBinding(f, { dispatchId: "c", phase: "PROMPT_PENDING" });
    putBinding(f, { dispatchId: "d", phase: "RUNNING", taskId: "T2", assignmentName: "pi-T2-x" });
    await reconcileBody(f.rt);
    assert.deepEqual(["a", "b", "c"].map((x) => phase(f, x)), ["FINISHED", "FINISHED", "FINISHED"]);
    assert.equal(phase(f, "d"), "ATTENTION");
  } finally {
    f.cleanup();
  }
});

test("RE-8 옛 epoch INTENT(Core에 이름 있음) → 한 번의 reconcile로 RESERVED → ATTENTION(history 2줄 추가)", async () => {
  const f = makeFixture({ epoch: 2 });
  try {
    f.engine.tasks = [IMPL];
    putBinding(f, { dispatchId: "a", phase: "INTENT", ownerEpoch: 1 });
    await reconcileBody(f.rt);
    const b = readLedger(f.commonDir)!.dispatches.a;
    assert.equal(b.phase, "ATTENTION");
    assert.deepEqual(b.history.slice(-2).map((h) => [h.from, h.to]), [["INTENT", "RESERVED"], ["RESERVED", "ATTENTION"]]);
    assert.match(b.note, /epoch/);
  } finally {
    f.cleanup();
  }
});
