// binding.ts: §6.1 전이표·§5.7.5 순수 함수.
import { test } from "node:test";
import assert from "node:assert/strict";
import { canTransition, isResumable, isTerminal, newBinding, roleState, transition, TRANSITIONS } from "../server/binding.ts";
import type { DispatchPhase } from "../shared/contracts.ts";

const ALL: DispatchPhase[] = ["INTENT", "RESERVED", "CREATED", "PROMPT_PENDING", "RUNNING", "ATTENTION", "FINISHED", "UNKNOWN", "ABANDONED"];
const TABLE: Record<DispatchPhase, DispatchPhase[]> = {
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

function mk() {
  return newBinding({
    dispatchId: "11111111-1111-4111-8111-111111111111", operationId: "op-000001", ownerEpoch: 3, taskId: "T1",
    role: "implementer", assignmentName: "pi-T1-11111111", modelId: "m1", configRevision: "c".repeat(64),
    agentId: "22222222-2222-4222-8222-222222222222", now: new Date("2026-12-10T00:00:00Z"),
  });
}

test("BI-1 newBinding: INTENT, pool은 역할에서, 기록 1줄", () => {
  const b = mk();
  assert.equal(b.phase, "INTENT");
  assert.equal(b.pool, "implement");
  assert.equal(b.providerId, "claude");
  assert.deepEqual(b.history, [{ at: "2026-12-10T00:00:00.000Z", from: null, to: "INTENT", why: "dispatch" }]);
  const v = newBinding({ ...{ dispatchId: "d", operationId: "op-000002", ownerEpoch: 1, taskId: "T", role: "verifier", assignmentName: "pv-T-aaaaaaaa", modelId: "m", configRevision: "r", agentId: "a" }, now: new Date(0) });
  assert.equal(v.pool, "verify");
});

test("BI-2 전이표 전체(81쌍)가 §6.1과 같다", () => {
  for (const from of ALL) {
    assert.deepEqual([...TRANSITIONS[from]].sort(), [...TABLE[from]].sort(), from);
    for (const to of ALL) {
      const b = { ...mk(), phase: from };
      if (TABLE[from].includes(to)) {
        const n = transition(b, to, "x", new Date(1000));
        assert.equal(n.phase, to);
        assert.equal(b.phase, from, "입력은 바뀌지 않는다");
        assert.deepEqual(n.history[n.history.length - 1], { at: new Date(1000).toISOString(), from, to, why: "x" });
      } else {
        assert.throws(() => transition(b, to, "x", new Date(1000)), Error, `${from}->${to}`);
      }
    }
  }
});

test("BI-3 무작위 전이 열: 표 밖이면 항상 Error, history는 20개까지", () => {
  let seed = 12345;
  const rnd = (n: number): number => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed % n;
  };
  for (let round = 0; round < 200; round++) {
    let b = mk();
    for (let i = 0; i < 40; i++) {
      const to = ALL[rnd(ALL.length)];
      if (canTransition(b.phase, to)) b = transition(b, to, "r", new Date(i));
      else assert.throws(() => transition(b, to, "r", new Date(i)));
      assert.ok(b.history.length <= 20);
    }
  }
});

test("BI-4 isTerminal·isResumable·roleState", () => {
  assert.deepEqual(ALL.filter(isTerminal), ["FINISHED", "ABANDONED"]);
  assert.deepEqual(ALL.filter(isResumable), ["INTENT", "RESERVED", "CREATED"]);
  assert.deepEqual(roleState("implementer"), ["IMPLEMENTING"]);
  assert.deepEqual(roleState("verifier"), ["VERIFYING", "READY_TO_MERGE"]);
});
