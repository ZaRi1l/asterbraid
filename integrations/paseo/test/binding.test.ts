// binding.ts: §6.1 전이표·§5.7.5 순수 함수.
import { test } from "node:test";
import assert from "node:assert/strict";
import { canTransition, coreLeft, findTask, isResumable, isTerminal, newBinding, resumeStep, roleState, transition, TRANSITIONS, unknownStage } from "../server/binding.ts";
import type { Binding } from "../shared/contracts.ts";
import type { DispatchPhase } from "../shared/contracts.ts";

const ALL: DispatchPhase[] = ["INTENT", "RESERVED", "CREATED", "PROMPT_PENDING", "RUNNING", "ATTENTION", "FINISHED", "UNKNOWN", "ABANDONED"];
const TABLE: Record<DispatchPhase, DispatchPhase[]> = {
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

test("BI-2 전이표 전체(81쌍)가 REV2 §R2-B.1과 같다(자기 전이 없음)", () => {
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

function at(phase: DispatchPhase, lastFrom: DispatchPhase | null, extra: Partial<Binding> = {}): Binding {
  const b = mk();
  return { ...b, ...extra, phase, history: [...b.history, { at: "t", from: lastFrom, to: phase, why: "" }] };
}

test("BI-5 unknownStage: from INTENT·RESERVED·PROMPT_PENDING·RUNNING·ATTENTION / UNKNOWN 아님", () => {
  assert.equal(unknownStage(at("UNKNOWN", "INTENT")), "start");
  assert.equal(unknownStage(at("UNKNOWN", "RESERVED")), "create");
  assert.equal(unknownStage(at("UNKNOWN", "PROMPT_PENDING")), "send");
  assert.equal(unknownStage(at("UNKNOWN", "RUNNING")), "evidence");
  assert.equal(unknownStage(at("UNKNOWN", "ATTENTION")), "evidence");
  assert.equal(unknownStage({ ...at("UNKNOWN", null), history: [] }), "send");
  assert.throws(() => unknownStage(at("RUNNING", "PROMPT_PENDING")));
});

test("BI-6 resumeStep 각 행(§R2-B.3)", () => {
  assert.equal(resumeStep(mk()), "reconcile");
  assert.equal(resumeStep(at("UNKNOWN", "INTENT")), "reconcile");
  assert.equal(resumeStep(at("UNKNOWN", "RESERVED")), "reconcile");
  assert.equal(resumeStep(at("UNKNOWN", "PROMPT_PENDING")), null);
  assert.equal(resumeStep(at("UNKNOWN", "RUNNING")), null);
  assert.equal(resumeStep(at("RESERVED", "INTENT")), "step4");
  assert.equal(resumeStep(at("RESERVED", "INTENT", { worktree: "/w" })), "step5");
  assert.equal(resumeStep(at("CREATED", "RESERVED")), "step6");
  assert.equal(resumeStep(at("ATTENTION", "RESERVED")), "step4");
  assert.equal(resumeStep(at("ATTENTION", "RUNNING")), null);
  for (const p of ["PROMPT_PENDING", "RUNNING", "FINISHED", "ABANDONED"] as DispatchPhase[]) assert.equal(resumeStep(at(p, "INTENT")), null);
  assert.equal(isResumable("INTENT"), true);
});

test("BI-8 coreLeft: implementer / verifier(sha 대조, EV-10s 판정 부분)", () => {
  const impl = mk();
  assert.equal(coreLeft(impl, undefined), true);
  assert.equal(coreLeft(impl, { id: "T1", state: "IMPLEMENTING", agent: "pi-T1-11111111" }), false);
  assert.equal(coreLeft(impl, { id: "T1", state: "IMPLEMENTING", agent: "pi-T1-other" }), true);
  assert.equal(coreLeft(impl, { id: "T1", state: "VERIFYING", agent: "pi-T1-11111111" }), true);
  const h1 = "1".repeat(40);
  const h2 = "2".repeat(40);
  const v: Binding = { ...mk(), role: "verifier", pool: "verify", assignmentName: "pv-T1-aaaaaaaa", expectedSha: h2 };
  const base = {
    id: "T1", state: "VERIFYING", head: h2,
    evidence: [{ verifier: "pv-T1-aaaaaaaa", sha: h1, verdict: "FAIL" }],
    verifiers: [{ agent: "pv-T1-aaaaaaaa", sha: h1, replaced: "pv-T1-bbbbbbbb" }, { agent: "pv-T1-aaaaaaaa", sha: h2 }],
  };
  assert.equal(coreLeft(v, base), false, "이전 head의 기록만으로는 떠나지 않는다");
  assert.equal(coreLeft(v, { ...base, evidence: [...base.evidence, { verifier: "pv-T1-aaaaaaaa", sha: h2, verdict: "PASS" }] }), true);
  assert.equal(coreLeft(v, { ...base, verifiers: [base.verifiers[0], { agent: "pv-T1-aaaaaaaa", sha: h2, replaced: "x" }] }), true);
  assert.equal(coreLeft(v, { ...base, state: "RETRY" }), true);
  assert.equal(coreLeft(v, { ...base, state: "READY_TO_MERGE" }), false);
  assert.equal(coreLeft(v, { ...base, head: h1 }), true);
  assert.deepEqual(findTask({ tasks: [{ id: "A" }, { id: "T1", x: 1 }] }, "T1"), { id: "T1", x: 1 });
  assert.equal(findTask(null, "T1"), undefined);
});
