// events.ts 인수 테스트 EV-*, BI-7, wake(EV-6·LG-3·LG-4 wake 부분). fake-sdk·가짜 Core.
import { test } from "node:test";
import assert from "node:assert/strict";
import { flushWake, handleTurnAfter, queueWake, setPhase } from "../server/events.ts";
import { readLedger } from "../server/ledger.ts";
import { core, makeFixture, putBinding, RecordingGate } from "./fake-sdk.ts";
import type { Fixture } from "./fake-sdk.ts";

const H1 = "1".repeat(40);
const H2 = "2".repeat(40);

function binding(f: Fixture, id: string) {
  return readLedger(f.commonDir)!.dispatches[id];
}
function turn(agent: string, turnId: string | null, kind = "completed") {
  return { agent: { id: agent }, turnId, outcome: { kind } };
}

test("EV-1 같은 (agent, turnId, kind) 두 번 → 두 번째 무시(Core 조회 1회)", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "d1" });
    f.engine.tasks = [{ id: "T1", state: "IMPLEMENTING", agent: "pi-T1-aaaaaaaa" }];
    await handleTurnAfter(f.rt, turn("agent-d1", "t1"));
    await handleTurnAfter(f.rt, turn("agent-d1", "t1"));
    assert.equal(f.engine.count("status"), 1);
    assert.equal(readLedger(f.commonDir)!.events.length, 1);
  } finally {
    f.cleanup();
  }
});

test("EV-2 null turnId → 조회 트리거만, events에 키 없음", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "d1" });
    assert.equal(await handleTurnAfter(f.rt, turn("agent-d1", null)), "reconcile");
    assert.deepEqual(readLedger(f.commonDir)!.events, []);
    assert.equal(f.engine.count("status"), 0);
  } finally {
    f.cleanup();
  }
});

test("EV-3 종결 binding의 늦은 이벤트 → 무시 / EV-7 모르는 agentId → 무시", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "d1", phase: "FINISHED" });
    await handleTurnAfter(f.rt, turn("agent-d1", "t9"));
    await handleTurnAfter(f.rt, turn("stranger", "t1"));
    assert.equal(f.engine.count("status"), 0);
    assert.equal(binding(f, "d1").phase, "FINISHED");
  } finally {
    f.cleanup();
  }
});

test("EV-4 구현자 turn 완료, Core IMPLEMENTING → ATTENTION, Core 변경 0, wake 1", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "d1" });
    f.engine.tasks = [{ id: "T1", state: "IMPLEMENTING", agent: "pi-T1-aaaaaaaa" }];
    await handleTurnAfter(f.rt, turn("agent-d1", "t1"));
    assert.equal(binding(f, "d1").phase, "ATTENTION");
    assert.match(binding(f, "d1").note, /제출 안 함/);
    assert.equal(f.engine.mutations(), 0);
    assert.equal(f.p.wake.length, 1);
  } finally {
    f.cleanup();
  }
});

test("EV-5 구현자 turn 완료, Core VERIFYING → FINISHED", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "d1" });
    f.engine.tasks = [{ id: "T1", state: "VERIFYING", agent: "pi-T1-aaaaaaaa", head: H1 }];
    await handleTurnAfter(f.rt, turn("agent-d1", "t1"));
    assert.equal(binding(f, "d1").phase, "FINISHED");
    assert.equal(f.engine.mutations(), 0);
  } finally {
    f.cleanup();
  }
});

test("EV-6 manager 바쁜 동안 wake 3건 → manager turn.after 뒤 메시지 1개(3줄) / LG-3 wake 앞에 beforeSend(kind wake)", async () => {
  const f = makeFixture();
  try {
    const order: string[] = [];
    const gate = new RecordingGate(order);
    f.rt.liveGate = gate;
    const origSend = f.sdk.send.bind(f.sdk);
    f.sdk.send = async (a, t) => { order.push("send"); return origSend(a, t); };
    f.p.managerBusy = true;
    queueWake(f.p, "T1", "d1", "a");
    queueWake(f.p, "T2", "d2", "b");
    queueWake(f.p, "T3", null, "c");
    await flushWake(f.rt);
    assert.equal(f.sdk.count("send"), 0);
    assert.equal(await handleTurnAfter(f.rt, turn("mgr-agent", "t1")), "manager");
    f.p.managerBusy = false;
    await flushWake(f.rt);
    assert.equal(f.sdk.count("send"), 1);
    const text = f.sdk.calls.find((c) => c.fn === "send")!.args[1] as string;
    assert.equal(text.split("\n").filter((x) => x.startsWith("- ")).length, 3);
    assert.match(text, /turn 완료는 작업 완료가 아니다/);
    assert.deepEqual(order, ["gate:wake", "send"]);
    assert.equal(f.p.wake.length, 0);
  } finally {
    f.cleanup();
  }
});

test("LG-4(wake) beforeSend가 throw → 발송 0, 로그만", async () => {
  const f = makeFixture();
  try {
    const gate = new RecordingGate();
    gate.throwOn = "wake";
    f.rt.liveGate = gate;
    queueWake(f.p, "T1", "d1", "a");
    await flushWake(f.rt);
    assert.equal(f.sdk.count("send"), 0);
    assert.ok(f.logs.some((x) => /live gate/.test(x)));
  } finally {
    f.cleanup();
  }
});

test("BI-7 setPhase 같은 phase(RUNNING→RUNNING, ATTENTION→ATTENTION) → history 불변, note·updatedAt만, wake 0", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "d1", phase: "RUNNING" });
    putBinding(f, { dispatchId: "d2", phase: "ATTENTION" });
    const before1 = binding(f, "d1");
    const n1 = await setPhase(f.rt, "d1", "RUNNING", "메시지");
    const n2 = await setPhase(f.rt, "d2", "ATTENTION", "다시");
    assert.deepEqual(n1.history, before1.history);
    assert.equal(n1.note, "메시지");
    assert.notEqual(n1.updatedAt, before1.updatedAt);
    assert.equal(n2.history.length, 1);
    assert.equal(f.p.wake.length, 0);
    await assert.rejects(() => setPhase(f.rt, "d1", "INTENT", "x"));
    await assert.rejects(() => setPhase(f.rt, "nope", "RUNNING", "x"));
  } finally {
    f.cleanup();
  }
});

test("setPhase verifier FINISHED → 토큰 삭제·checkout 정리(kept면 note), ABANDONED → 토큰 삭제", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "v1", role: "verifier", pool: "verify", phase: "RUNNING", worktree: "/wt/v1" });
    putBinding(f, { dispatchId: "v2", role: "verifier", pool: "verify", phase: "ATTENTION", worktree: "/wt/v2" });
    f.p.verifierTokens.set("v1", "fake-verifier-token-1");
    f.p.verifierTokens.set("v2", "fake-verifier-token-2");
    f.git.removeVerifyCheckout = async () => "kept";
    const b = await setPhase(f.rt, "v1", "FINISHED", "evidence");
    assert.equal(f.p.verifierTokens.has("v1"), false);
    assert.match(b.note, /checkout 남김/);
    await setPhase(f.rt, "v2", "ABANDONED", "abandon");
    assert.equal(f.p.verifierTokens.size, 0);
  } finally {
    f.cleanup();
  }
});

test("EV-8 ATTENTION binding의 turn.after, Core 그대로 → note만, history 불변", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "d1", phase: "ATTENTION" });
    f.engine.tasks = [{ id: "T1", state: "IMPLEMENTING", agent: "pi-T1-aaaaaaaa" }];
    await handleTurnAfter(f.rt, turn("agent-d1", "t1"));
    const b = binding(f, "d1");
    assert.equal(b.phase, "ATTENTION");
    assert.equal(b.history.length, 1);
    assert.match(b.note, /turn completed/);
  } finally {
    f.cleanup();
  }
});

test("EV-9 UNKNOWN(send) binding: Core 그대로 → 불변(note) / Core 떠남 → FINISHED", async () => {
  const f = makeFixture();
  try {
    const hist = [{ at: "t", from: "PROMPT_PENDING" as const, to: "UNKNOWN" as const, why: "" }];
    putBinding(f, { dispatchId: "d1", phase: "UNKNOWN", history: hist });
    f.engine.tasks = [{ id: "T1", state: "IMPLEMENTING", agent: "pi-T1-aaaaaaaa" }];
    await handleTurnAfter(f.rt, turn("agent-d1", "t1"));
    assert.equal(binding(f, "d1").phase, "UNKNOWN");
    assert.match(binding(f, "d1").note, /관측/);
    f.engine.tasks = [{ id: "T1", state: "VERIFYING", agent: "pi-T1-aaaaaaaa" }];
    await handleTurnAfter(f.rt, turn("agent-d1", "t2"));
    assert.equal(binding(f, "d1").phase, "FINISHED");
  } finally {
    f.cleanup();
  }
});

test("EV-10 다른 verifier FAIL로 작업이 RETRY인데 이 verifier binding이 ATTENTION → FINISHED", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "v1", role: "verifier", pool: "verify", phase: "ATTENTION", assignmentName: "pv-T1-aaaaaaaa", expectedSha: H1, worktree: "/wt" });
    f.engine.tasks = [{ id: "T1", state: "RETRY", head: H1, evidence: [{ verifier: "pv-T1-other", sha: H1 }], verifiers: [{ agent: "pv-T1-aaaaaaaa", sha: H1 }] }];
    await handleTurnAfter(f.rt, turn("agent-v1", "t1"));
    assert.equal(binding(f, "v1").phase, "FINISHED");
  } finally {
    f.cleanup();
  }
});

test("EV-10s 같은 배정 이름의 이전 head(h1) 기록만 있음 → ATTENTION / h2 evidence → FINISHED / h2 replaced → FINISHED", async () => {
  const cases: Array<[Record<string, unknown>, string]> = [];
  const base = {
    id: "T1", state: "VERIFYING", head: H2,
    evidence: [{ verifier: "pv-T1-aaaaaaaa", sha: H1, verdict: "FAIL" }],
    verifiers: [{ agent: "pv-T1-aaaaaaaa", sha: H1, replaced: "pv-T1-bbbbbbbb" }, { agent: "pv-T1-aaaaaaaa", sha: H2 }],
  };
  cases.push([base, "ATTENTION"]);
  cases.push([{ ...base, evidence: [...base.evidence, { verifier: "pv-T1-aaaaaaaa", sha: H2, verdict: "PASS" }] }, "FINISHED"]);
  cases.push([{ ...base, verifiers: [base.verifiers[0], { agent: "pv-T1-aaaaaaaa", sha: H2, replaced: "pv-T1-cccccccc" }] }, "FINISHED"]);
  for (const [task, want] of cases) {
    const f = makeFixture();
    try {
      putBinding(f, { dispatchId: "v1", role: "verifier", pool: "verify", phase: "RUNNING", assignmentName: "pv-T1-aaaaaaaa", expectedSha: H2, worktree: "/wt" });
      f.engine.tasks = [task];
      await handleTurnAfter(f.rt, turn("agent-v1", "t1"));
      assert.equal(binding(f, "v1").phase, want);
    } finally {
      f.cleanup();
    }
  }
});

test("turn.after에서 status 실패 → 불변", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "d1" });
    f.engine.statusResult = () => core("TIMEOUT");
    await handleTurnAfter(f.rt, turn("agent-d1", "t1"));
    assert.equal(binding(f, "d1").phase, "RUNNING");
  } finally {
    f.cleanup();
  }
});
