// M2-TOOLS 인수 테스트 TO-1~TO-25 (M2-DESIGN §5.9·§16, REV2 §R2-A.3·§R2-B.7·§R2-H·§R2-K).
// 가짜 ToolContext(호출 기록을 남기는 객체)와 가짜 engine으로 시험한다. 실제 Core·git·Paseo를 부르지 않는다.
// 토큰 값은 모두 가짜다.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { MUTATING_TOOLS, TOOL_SPECS, handleTool } from "../server/tools.ts";
import type { Binding, CallerContext, CoreResult, Job, Ledger, ResultCode, Role, ToolResult } from "../shared/contracts.ts";
import { createEngineClient } from "../server/engine-client.ts";
import type { EngineClient, SpawnFn } from "../server/engine-client.ts";
import type { CoreCall, GitBaseline, LedgerState, LedgerView, OpBegin, ToolContext } from "../server/tool-context.ts";

const ROOT = "C:/Repo 공백";
const IMPL_WT = `${ROOT}/.claude/worktrees/ab-T-1`;
const VER_WT = `${ROOT}/.claude/worktrees/ab-T-2-v-abcd1234`;
const MGR_TOKEN = "fake-manager-token-Zq9";
const VER_TOKEN = "fake-verifier-token-Kx7";
const SHA_E = "e".repeat(40);
const SHA_B = "b".repeat(40);
const OP1 = "op-0000-0001";
const OP2 = "op-0000-0002";

interface Call { fn: string; args: unknown[] }

function binding(over: Partial<Binding>): Binding {
  return {
    dispatchId: "d-impl-0001", operationId: "op-dispatch-01", ownerEpoch: 3, taskId: "T-1", role: "implementer",
    pool: "implement", taskAttempt: 1, assignmentName: "pi-T-1-d1d1d1d1", marker: "[m]", baseSha: SHA_B, expectedSha: null,
    worktree: IMPL_WT, branch: "ab/T-1", providerId: "claude", modelId: "m-impl", configRevision: "c".repeat(64),
    agentId: "agent-impl", workspaceId: "ws-1", lastTurnId: null, phase: "RUNNING",
    history: [{ at: "2026-12-10T00:00:00Z", from: "PROMPT_PENDING", to: "RUNNING", why: "send" }],
    verifyJobId: "job-1", gitBaseline: "1".repeat(64), checkout: null, tainted: false, note: "",
    createdAt: "2026-12-10T00:00:00Z", updatedAt: "2026-12-10T00:00:01Z",
    ...over,
  };
}

function job(over: Partial<Job>): Job {
  return { jobId: "job-1", kind: "verify", taskId: "T-1", sha: SHA_E, state: "done", code: "OK", summary: "PASS full",
    startedAt: "2026-12-10T01:00:00Z", endedAt: "2026-12-10T01:10:00Z", ...over };
}

function ledger(): Ledger {
  const impl = binding({});
  const ver = binding({
    dispatchId: "d-ver-0001", taskId: "T-2", role: "verifier", pool: "verify", assignmentName: "pv-T-2-abcd1234",
    expectedSha: SHA_E, worktree: VER_WT, branch: null, agentId: "agent-ver", verifyJobId: null, modelId: "m-ver",
    gitBaseline: "2".repeat(64), checkout: { head: SHA_E, statusSha256: "s".repeat(64), gitFingerprint: "f".repeat(64) },
  });
  const old = binding({ dispatchId: "d-old-0001", agentId: "agent-old", phase: "FINISHED", taskId: "T-0", worktree: `${ROOT}/.claude/worktrees/ab-T-0` });
  return {
    schema: 1, projectKey: "pk-1",
    integrity: { revision: 12, prevBodySha256: null, bodySha256: "0".repeat(64), writer: "w" },
    attach: { epoch: 3, fence: "paseo:3", attachedAt: "2026-12-10T00:00:00Z", managerAgentId: "mgr-1", root: ROOT,
      commonDir: `${ROOT}/.git`, coreDir: `${ROOT}/.claude/hooks`, python: "C:/py/python.exe", gitBaseline: "9".repeat(64) },
    retiredManagers: ["mgr-old"],
    dispatches: { [impl.dispatchId]: impl, [ver.dispatchId]: ver, [old.dispatchId]: old },
    operations: {},
    events: [],
    jobs: {
      "job-1": job({}),
      "job-2": job({ jobId: "job-2", taskId: "T-2", sha: SHA_E, code: "TEST_FAILED", summary: "FAIL", startedAt: "2026-12-10T02:00:00Z", endedAt: "2026-12-10T02:05:00Z" }),
      "job-3": job({ jobId: "job-3", taskId: "T-2", sha: SHA_E, code: "OK", summary: "PASS full", startedAt: "2026-12-10T03:00:00Z", endedAt: "2026-12-10T03:05:00Z" }),
    },
  };
}

function okCore(json: unknown): CoreResult {
  return { code: "OK", exitCode: 0, json, stdout: JSON.stringify(json), safeMessage: "", durationMs: 1 };
}
function errCore(code: CoreResult["code"], msg: string): CoreResult {
  return { code, exitCode: code === "TIMEOUT" ? null : 2, json: null, stdout: "", safeMessage: msg, durationMs: 1 };
}

type Reply = (method: string, args: unknown[]) => CoreResult | Promise<CoreResult>;

interface Opts {
  ledgerState?: LedgerState;
  warnings?: string[];
  detached?: boolean;
  managerToken?: string | null;
  verifierToken?: string | null;
  guardOk?: boolean;
  reply?: Reply;
  snapshot?: { head: string; statusSha256: string; gitFingerprint: string };
  restoreError?: Error | null;
  trees?: [string, string];
  untracked?: number;
  verifyJob?: { code: "OK"; jobId: string } | { code: "BUSY" | "ENVIRONMENT"; safeMessage: string };
  mutate?: (l: Ledger) => void;
  tmpDir?: string;
  engine?: EngineClient;   // 주면 가짜 engine 대신 이것을 ctx.core에 넘긴다(TO-25b: 실제 engine-client)
}

interface Fake { ctx: ToolContext; calls: Call[]; engine: Call[]; ledger: Ledger; ops: Map<string, { tool: string; args: string; result: ToolResult }>; }

function canonical(v: unknown): string {
  if (Array.isArray(v)) return `[${v.map(canonical).join(",")}]`;
  if (v !== null && typeof v === "object") {
    const o = v as Record<string, unknown>;
    return `{${Object.keys(o).sort().map((k) => `${JSON.stringify(k)}:${canonical(o[k])}`).join(",")}}`;
  }
  return JSON.stringify(v);
}

function toTool(r: CoreResult, kind: "read" | "mutation"): ResultCode {
  if (r.code === "OK" || r.code === "REFUSED" || r.code === "BUSY" || r.code === "NEEDS_USER") return r.code;
  if (r.code === "SPAWN_FAILED") return "ENVIRONMENT";
  return kind === "read" ? "ENVIRONMENT" : "UNKNOWN";
}

function fake(o: Opts = {}): Fake {
  const L = ledger();
  o.mutate?.(L);
  const calls: Call[] = [];
  const engineCalls: Call[] = [];
  const ops = new Map<string, { tool: string; args: string; result: ToolResult }>();
  const rec = (fn: string, ...args: unknown[]): void => { calls.push({ fn, args }); };
  const reply: Reply = o.reply ?? ((m) => okCore({ method: m }));
  const engine = new Proxy({}, {
    get: (_t, method: string) => (...args: unknown[]) => {
      engineCalls.push({ fn: method, args });
      return Promise.resolve(reply(method, args));
    },
  });
  const ctx: ToolContext = {
    projectKey: "pk-1",
    root: ROOT,
    attach: L.attach as NonNullable<Ledger["attach"]>,
    tmpDir: o.tmpDir ?? join(tmpdir(), "ab-tools-unused"),
    normPath: (p) => p.replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase(),
    safeText: (s) => s,
    ledger: () => {
      rec("ledger");
      const state = o.ledgerState ?? "ok";
      const view: LedgerView = { state, ledger: state === "ok" ? L : null };
      if (o.warnings !== undefined) view.warnings = o.warnings;
      return view;
    },
    isDetached: () => { rec("isDetached"); return o.detached ?? false; },
    managerToken: () => { rec("managerToken"); return o.managerToken === undefined ? MGR_TOKEN : o.managerToken; },
    verifierToken: (id) => { rec("verifierToken", id); return o.verifierToken === undefined ? VER_TOKEN : o.verifierToken; },
    core: async (kind, call): Promise<CoreCall> => {
      rec("core", kind);
      const r = await call(o.engine ?? (engine as never));
      return { code: toTool(r, kind), json: r.code === "OK" ? r.json : null, safeMessage: r.safeMessage };
    },
    gitGuard: async (cwd: string, b: GitBaseline) => {
      rec("gitGuard", cwd, b);
      return o.guardOk === false
        ? { ok: false as const, safeMessage: "UNSAFE_GIT: git 실행 설정·hook이 기준과 다르다. 사용자가 확인 뒤 ab_paseo.py attach로 기준을 다시 잡는다" }
        : { ok: true as const };
    },
    git: {
      snapshot: async (c) => { rec("git.snapshot", c); return o.snapshot ?? { head: SHA_E, statusSha256: "s".repeat(64), gitFingerprint: "f".repeat(64) }; },
      restore: async (c, sha, fp) => { rec("git.restore", c, sha, fp); if (o.restoreError) throw o.restoreError; },
      treeOf: async (repo, rev) => {
        rec("git.treeOf", repo, rev);
        const t = o.trees ?? ["t".repeat(40), "t".repeat(40)];
        return repo === ROOT ? t[0] : t[1];
      },
      plainDiff: async (...args: unknown[]) => { rec("git.plainDiff", ...args); return "diff --git a/x b/x"; },
      untrackedCount: async (c) => { rec("git.untrackedCount", c); return o.untracked ?? 2; },
    },
    opBegin: (tool, id, input): OpBegin => {
      rec("opBegin", tool, id, input);
      const { operationId: _drop, ...rest } = input;
      const args = canonical(rest);
      const have = ops.get(id);
      if (have === undefined) {
        ops.set(id, { tool, args, result: { ok: false, code: "UNKNOWN", data: null, currentRevision: null, operationId: id, safeMessage: "처리 중이거나 결과를 모른다" } });
        return { kind: "new" };
      }
      if (have.tool === tool && have.args === args) return { kind: "replay", result: have.result };
      return { kind: "conflict" };
    },
    opFinish: (id, result) => {
      rec("opFinish", id, result);
      const have = ops.get(id);
      if (have) have.result = result;
    },
    setPhase: async (id, to, why, patch) => {
      rec("setPhase", id, to, why, patch);
      const b = L.dispatches[id];
      b.phase = to;
      if (patch) Object.assign(b, patch);
      return b;
    },
    dispatch: async (input) => {
      rec("dispatch", input);
      return { ok: true, code: "OK", data: { dispatchId: "d-new" }, currentRevision: null, operationId: input.operationId, safeMessage: "" };
    },
    message: async (id, text) => { rec("message", id, text); return { code: "OK", phase: "RUNNING", safeMessage: "" }; },
    reconcile: async () => { rec("reconcile"); return { changed: [], unknown: [], lostJobs: [] }; },
    startVerifyJob: async (id, sha) => { rec("startVerifyJob", id, sha); return o.verifyJob ?? { code: "OK", jobId: "job-new" }; },
    startIntegrateJob: async (taskId) => { rec("startIntegrateJob", taskId); return { code: "OK", jobId: "job-int" }; },
  };
  return { ctx, calls, engine: engineCalls, ledger: L, ops };
}

const WHO: Record<string, CallerContext> = {
  manager: { agentId: "mgr-1", cwd: ROOT.toUpperCase().replace(/\//g, "\\") + "\\", workspaceId: null },
  impl: { agentId: "agent-impl", cwd: IMPL_WT, workspaceId: "ws-1" },
  ver: { agentId: "agent-ver", cwd: VER_WT, workspaceId: "ws-2" },
};

function run(f: Fake, name: string, input: unknown, who: keyof typeof WHO | CallerContext): Promise<ToolResult> {
  return handleTool(f.ctx, name, input, typeof who === "string" ? WHO[who] : who);
}

function fnNames(f: Fake): string[] {
  return f.calls.map((c) => c.fn);
}

// 도구별 정상 입력과 호출자(도구 표 순서).
const SAMPLE: Record<string, { who: "manager" | "impl" | "ver"; input: Record<string, unknown> }> = {
  ab_status: { who: "manager", input: {} },
  ab_next: { who: "manager", input: { pool: "implement" } },
  ab_plan_add: { who: "manager", input: { operationId: OP1, tasks: [{ id: "T-9", title: "t", criteria: "c", paths: ["a"] }] } },
  ab_decide: { who: "manager", input: { operationId: OP1, action: "adopt", id: "D-1" } },
  ab_dispatch: { who: "manager", input: { operationId: OP1, taskId: "T-1", pool: "implement" } },
  ab_message: { who: "manager", input: { operationId: OP1, dispatchId: "d-impl-0001", text: "계속" } },
  ab_fail: { who: "manager", input: { operationId: OP1, taskId: "T-1", reason: "막힘" } },
  ab_integrate: { who: "manager", input: { operationId: OP1, taskId: "T-1" } },
  ab_job: { who: "manager", input: { jobId: "job-1" } },
  ab_recover_status: { who: "manager", input: {} },
  ab_abandon: { who: "manager", input: { operationId: OP1, dispatchId: "d-impl-0001", reason: "정리" } },
  ab_task: { who: "impl", input: {} },
  ab_sync: { who: "impl", input: {} },
  ab_submit: { who: "impl", input: {} },
  ab_handoff: { who: "impl", input: { text: "## 핵심 결정\n…" } },
  ab_diff: { who: "ver", input: {} },
  ab_evidence: { who: "ver", input: { verdict: "PASS", scope: "full", notes: "ok" } },
};

// ---------------------------------------------------------------- 호출자·역할

test("TO-1 구현자의 ab_dispatch·ab_decide·ab_integrate, 검증자의 ab_submit은 REFUSED이고 engine 호출 0", async () => {
  for (const name of ["ab_dispatch", "ab_decide", "ab_integrate"]) {
    const f = fake();
    const r = await run(f, name, SAMPLE[name].input, "impl");
    assert.equal(r.code, "REFUSED", name);
    assert.equal(r.safeMessage, "이 에이전트는 이 도구를 쓸 수 없다");
    assert.equal(f.engine.length, 0);
    assert.ok(!fnNames(f).includes("dispatch") && !fnNames(f).includes("startIntegrateJob"));
  }
  const f = fake();
  const r = await run(f, "ab_submit", {}, "ver");
  assert.equal(r.code, "REFUSED");
  assert.equal(f.engine.length, 0);
});

test("TO-2 manager agentId인데 cwd가 다르면 REFUSED, 교체된 manager는 STALE", async () => {
  const f = fake();
  const r1 = await run(f, "ab_status", {}, { agentId: "mgr-1", cwd: IMPL_WT, workspaceId: null });
  assert.equal(r1.code, "REFUSED");
  const r2 = await run(f, "ab_status", {}, { agentId: "mgr-old", cwd: ROOT, workspaceId: null });
  assert.equal(r2.code, "STALE");
  assert.equal(r2.safeMessage, "이 Manager는 교체됐다");
  assert.equal(f.engine.length, 0);
  // manager cwd 비교는 normPath로 한다(대소문자·구분자·끝 슬래시)
  const r3 = await run(fake(), "ab_next", { pool: "verify" }, "manager");
  assert.equal(r3.code, "OK");
});

test("TO-3 바인딩 없는 에이전트(metadata로 manager를 자칭)는 REFUSED. 종결 binding·다른 cwd도 REFUSED", async () => {
  const f = fake();
  const stranger = { agentId: "agent-x", cwd: ROOT, workspaceId: null, metadata: { asterbraid: { role: "manager" } } } as CallerContext;
  for (const name of ["ab_status", "ab_dispatch", "ab_task"]) {
    const r = await run(f, name, SAMPLE[name].input, stranger);
    assert.equal(r.code, "REFUSED", name);
  }
  const finished = await run(f, "ab_task", {}, { agentId: "agent-old", cwd: `${ROOT}/.claude/worktrees/ab-T-0`, workspaceId: null });
  assert.equal(finished.code, "REFUSED");
  const wrongCwd = await run(f, "ab_task", {}, { agentId: "agent-impl", cwd: ROOT, workspaceId: null });
  assert.equal(wrongCwd.code, "REFUSED");
  assert.equal(f.engine.length, 0);
});

// ---------------------------------------------------------------- ab_decide

test("TO-4 ab_decide answer: user_only(Core E-USR-1)이면 NEEDS_USER와 웹 관제 또는 터미널 안내", async () => {
  const f = fake({ reply: () => errCore("NEEDS_USER", "user_only 결정이다. 사용자 확인이 필요하다") });
  const r = await run(f, "ab_decide", { operationId: OP1, action: "answer", id: "D-1", choice: "A", note: "사용자가 A라고 답함" }, "manager");
  assert.equal(r.code, "NEEDS_USER");
  assert.ok(r.safeMessage.includes("웹 관제 또는 터미널"));
  assert.equal(f.engine.length, 1);
});

test("TO-5 ab_decide answer: manager 토큰 없음(재시작)이면 NEEDS_USER, engine 호출 0", async () => {
  for (const action of [
    { action: "answer", choice: "A", note: "n" }, { action: "comment", note: "n" }, { action: "adopt" }, { action: "cancel", reason: "r" },
  ]) {
    const f = fake({ managerToken: null });
    const r = await run(f, "ab_decide", { operationId: OP1, id: "D-1", ...action }, "manager");
    assert.equal(r.code, "NEEDS_USER", action.action);
    assert.equal(r.safeMessage, "bridge가 다시 시작돼 manager 토큰이 없다. 사용자가 ab_paseo.py attach를 다시 한다");
    assert.equal(f.engine.length, 0);
  }
});

test("TO-15 ab_decide add + replaces: E-USR-1 → NEEDS_USER / OK → replaces·manager 토큰 전달 / 토큰 없음 → NEEDS_USER·engine 0. replaces 없는 add는 토큰 없음", async () => {
  const add = { operationId: OP1, action: "add", id: "D-2", title: "제목", question: "질문", kind: "ux",
    options: [{ key: "A", label: "가", pros: "p" }, { key: "B", label: "나", cons: "c" }] };
  const f1 = fake({ reply: () => errCore("NEEDS_USER", "사용자만 답하는 결정이다") });
  assert.equal((await run(f1, "ab_decide", { ...add, replaces: "D-1" }, "manager")).code, "NEEDS_USER");
  const f2 = fake();
  const r2 = await run(f2, "ab_decide", { ...add, replaces: "D-1" }, "manager");
  assert.equal(r2.code, "OK");
  assert.equal(f2.engine.length, 1);
  const [req2, token2] = f2.engine[0].args as [Record<string, unknown>, string | null];
  assert.equal(f2.engine[0].fn, "decide");
  assert.equal(req2.replaces, "D-1");
  assert.equal(token2, MGR_TOKEN);
  const f3 = fake({ managerToken: null });
  const r3 = await run(f3, "ab_decide", { ...add, replaces: "D-1" }, "manager");
  assert.equal(r3.code, "NEEDS_USER");
  assert.equal(f3.engine.length, 0);
  const f4 = fake();
  const r4 = await run(f4, "ab_decide", { ...add, operationId: OP2 }, "manager");
  assert.equal(r4.code, "OK");
  const [req4, token4] = f4.engine[0].args as [Record<string, unknown>, string | null];
  assert.equal(token4, null);
  assert.ok(!("replaces" in req4));
  assert.deepEqual(req4, { action: "add", id: "D-2", title: "제목", question: "질문", kind: "ux", tasks: [],
    options: add.options, hold: "start", askUser: false });
  assert.ok(!fnNames(f4).includes("managerToken"), "토큰이 필요 없는 add는 토큰을 꺼내지 않는다");
});

test("TO-24 ab_decide action별 필드 / ab_job 다른 job / ab_submit OK인데 verify job BUSY", async () => {
  const f = fake();
  const r1 = await run(f, "ab_decide", { operationId: OP1, action: "add", id: "D-2", title: "t", question: "q", kind: "ux",
    options: [{ key: "A", label: "a", pros: "p" }, { key: "B", label: "b", pros: "p" }], choice: "A" }, "manager");
  assert.equal(r1.code, "INVALID");
  assert.equal(r1.safeMessage, "add: choice 허용 안 됨");
  const r2 = await run(f, "ab_decide", { operationId: OP1, action: "answer", id: "D-1", choice: "A" }, "manager");
  assert.equal(r2.code, "INVALID");
  assert.equal(r2.safeMessage, "answer: note 필요");
  const r2b = await run(f, "ab_decide", { operationId: OP1, action: "adopt", id: "D-1", note: "x" }, "manager");
  assert.equal(r2b.safeMessage, "adopt: note 허용 안 됨");
  const r2c = await run(f, "ab_decide", { operationId: OP1, action: "add", id: "D-1", title: "t", question: "q", kind: "ux" }, "manager");
  assert.equal(r2c.safeMessage, "add: options 필요");
  assert.equal(f.engine.length, 0);
  assert.ok(!fnNames(f).includes("opBegin") && !fnNames(f).includes("gitGuard"));

  const r3 = await run(f, "ab_job", { jobId: "job-2" }, "impl");
  assert.equal(r3.code, "REFUSED");
  const own = await run(f, "ab_job", { jobId: "job-1" }, "impl");
  assert.equal(own.code, "OK");
  assert.equal((own.data as { job: Job }).job.jobId, "job-1");

  const f2 = fake({ reply: () => okCore({ id: "T-1", state: "VERIFYING", head: SHA_E }), verifyJob: { code: "BUSY", safeMessage: "verify job 실행 중" } });
  const r4 = await run(f2, "ab_submit", {}, "impl");
  assert.equal(r4.code, "OK");
  assert.equal(r4.ok, true);
  assert.deepEqual(r4.data, { state: "VERIFYING", head: SHA_E, jobId: null });
  assert.ok(r4.safeMessage.includes("BUSY") && r4.safeMessage.includes("verify job 실행 중"));
});

test("TO-25 ab_decide 기록 주체: req에 by 없음(answer·comment·cancel의 --by=user는 engine이 붙인다), 입력의 by 키는 INVALID", async () => {
  const cases: [string, Record<string, unknown>][] = [
    ["answer", { choice: "A", note: "사용자 답" }], ["comment", { note: "의견" }], ["cancel", { reason: "취소" }], ["adopt", {}],
    ["add", { title: "t", question: "q", kind: "ui", options: [{ key: "A", label: "a", pros: "p" }, { key: "B", label: "b", cons: "c" }] }],
  ];
  for (const [action, extra] of cases) {
    const f = fake();
    const r = await run(f, "ab_decide", { operationId: OP1, action, id: "D-1", ...extra }, "manager");
    assert.equal(r.code, "OK", action);
    const req = f.engine[0].args[0] as Record<string, unknown>;
    assert.equal(req.action, action);
    assert.ok(!("by" in req), `${action} req에 by`);
    for (const k of Object.keys(req)) assert.ok(["action", "id", "choice", "note", "reason", "title", "question", "kind",
      "tasks", "options", "recommend", "why", "hold", "askUser", "replaces"].includes(k), `${action}: ${k}`);
    const fb = fake();
    for (const by of ["user", "manager", "away"]) {
      const bad = await run(fb, "ab_decide", { operationId: OP1, action, id: "D-1", ...extra, by }, "manager");
      assert.equal(bad.code, "INVALID", `${action} by=${by}`);
      assert.equal(bad.safeMessage, "by: 모르는 키");
    }
    assert.equal(fb.engine.length, 0);
  }
});

// ---------------------------------------------------------------- ab_evidence

test("TO-6 ab_evidence 입력의 verifier·sha 키는 INVALID(모르는 키)", async () => {
  const f = fake();
  for (const extra of [{ verifier: "pv-T-2-abcd1234" }, { sha: SHA_E }]) {
    const r = await run(f, "ab_evidence", { verdict: "PASS", scope: "full", notes: "n", ...extra }, "ver");
    assert.equal(r.code, "INVALID");
    assert.match(r.safeMessage, /모르는 키/);
  }
  assert.equal(f.engine.length, 0);
});

test("TO-7 ab_evidence 정상: name = binding 배정 이름, sha = expectedSha, token = 메모리 값, FINISHED + untracked 수", async () => {
  const f = fake({ untracked: 4 });
  const r = await run(f, "ab_evidence", { verdict: "FAIL", scope: "full", notes: "테스트 실패" }, "ver");
  assert.equal(r.code, "OK");
  assert.deepEqual(r.data, { verdict: "FAIL", sha: SHA_E });
  assert.equal(f.engine.length, 1);
  assert.equal(f.engine[0].fn, "evidence");
  assert.deepEqual(f.engine[0].args, ["T-2", "pv-T-2-abcd1234", "FAIL", SHA_E, "full", "테스트 실패", VER_TOKEN]);
  const sp = f.calls.find((c) => c.fn === "setPhase");
  assert.deepEqual(sp?.args, ["d-ver-0001", "FINISHED", "evidence", { note: "untracked 4" }]);
  const order = fnNames(f).filter((n) => ["gitGuard", "git.snapshot", "git.treeOf", "git.untrackedCount", "core", "setPhase"].includes(n));
  assert.deepEqual(order, ["gitGuard", "git.snapshot", "git.treeOf", "git.treeOf", "git.untrackedCount", "core", "setPhase"]);
  const trees = f.calls.filter((c) => c.fn === "git.treeOf").map((c) => c.args);
  assert.deepEqual(trees, [[ROOT, SHA_E], [VER_WT, "HEAD"]]);
});

test("TO-8 ab_evidence checkout 바뀜: restore 호출, tainted ATTENTION, REFUSED, engine 0", async () => {
  for (const snap of [
    { head: "a".repeat(40), statusSha256: "s".repeat(64), gitFingerprint: "f".repeat(64) },
    { head: SHA_E, statusSha256: "x".repeat(64), gitFingerprint: "f".repeat(64) },
  ]) {
    const f = fake({ snapshot: snap });
    const r = await run(f, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
    assert.equal(r.code, "REFUSED");
    assert.equal(r.safeMessage, "검증 checkout이 바뀌어 되돌렸다. 이 배정은 증거를 남기지 않는다");
    assert.deepEqual(f.calls.find((c) => c.fn === "git.restore")?.args, [VER_WT, SHA_E, "f".repeat(64)]);
    assert.deepEqual(f.calls.find((c) => c.fn === "setPhase")?.args, ["d-ver-0001", "ATTENTION", "checkout 변경", { tainted: true }]);
    assert.equal(f.engine.length, 0);
    assert.equal(f.ledger.dispatches["d-ver-0001"].tainted, true);
    // 한 번 tainted면 다음 호출은 REFUSED(phase ATTENTION이어도)
    const again = await run(f, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
    assert.equal(again.code, "REFUSED");
    assert.equal(f.engine.length, 0);
  }
});

test("TO-23 ab_evidence: Core UNKNOWN / restore UnsafeGitError / phase UNKNOWN / tree 불일치 / 복원 실패", async () => {
  const f1 = fake({ reply: () => errCore("TIMEOUT", "시간 초과") });
  const r1 = await run(f1, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
  assert.equal(r1.code, "UNKNOWN");
  assert.deepEqual(f1.calls.find((c) => c.fn === "setPhase")?.args, ["d-ver-0001", "UNKNOWN", "evidence 결과 불명", undefined]);
  assert.ok(!f1.calls.some((c) => c.fn === "setPhase" && c.args[1] === "FINISHED"));
  // UNKNOWN이 된 binding은 다시 증거를 보낼 수 없다(토큰은 bridge가 유지)
  const r1b = await run(f1, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
  assert.equal(r1b.code, "REFUSED");
  assert.equal(f1.engine.length, 1);

  const unsafe = new Error("checkout의 git 실행 설정·hook이 바뀌어 복원하지 않는다");
  unsafe.name = "UnsafeGitError";
  const f2 = fake({ snapshot: { head: "a".repeat(40), statusSha256: "s".repeat(64), gitFingerprint: "f".repeat(64) }, restoreError: unsafe });
  const r2 = await run(f2, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
  assert.equal(r2.code, "REFUSED");
  assert.match(r2.safeMessage, /^UNSAFE_GIT: /);
  const sp2 = f2.calls.find((c) => c.fn === "setPhase");
  assert.equal(sp2?.args[1], "ATTENTION");
  assert.deepEqual(sp2?.args[3], { tainted: true });
  assert.equal(f2.engine.length, 0);

  const f3 = fake({ mutate: (l) => { l.dispatches["d-ver-0001"].phase = "UNKNOWN"; } });
  const r3 = await run(f3, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
  assert.equal(r3.code, "REFUSED");
  assert.equal(f3.engine.length, 0);

  const f4 = fake({ trees: ["t".repeat(40), "u".repeat(40)] });
  const r4 = await run(f4, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
  assert.equal(r4.code, "REFUSED");
  assert.equal(r4.safeMessage, "tree 불일치");
  assert.ok(!fnNames(f4).includes("setPhase"));
  assert.equal(f4.engine.length, 0);

  const f5 = fake({ snapshot: { head: "a".repeat(40), statusSha256: "s".repeat(64), gitFingerprint: "f".repeat(64) }, restoreError: new Error("복원 실패") });
  const r5 = await run(f5, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
  assert.equal(r5.code, "ENVIRONMENT");
  assert.deepEqual(f5.calls.find((c) => c.fn === "setPhase")?.args, ["d-ver-0001", "ATTENTION", "복원 실패, 사용자 확인", { tainted: true }]);

  const f6 = fake({ verifierToken: null });
  const r6 = await run(f6, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
  assert.equal(r6.code, "STALE");
  assert.equal(r6.safeMessage, "토큰 없음: manager가 replace로 다시 배정한다");
  assert.ok(!fnNames(f6).includes("git.snapshot"));

  const f7 = fake({ reply: () => errCore("REFUSED", "배정 이름이 맞지 않다") });
  const r7 = await run(f7, "ab_evidence", SAMPLE.ab_evidence.input, "ver");
  assert.equal(r7.code, "REFUSED");
  assert.ok(!fnNames(f7).includes("setPhase"));
});

// ---------------------------------------------------------------- 지문·소유권

test("TO-9 지문 불일치 상태에서 ab_submit은 REFUSED(UNSAFE_GIT), engine 0", async () => {
  const f = fake({ guardOk: false });
  const r = await run(f, "ab_submit", {}, "impl");
  assert.equal(r.code, "REFUSED");
  assert.match(r.safeMessage, /^UNSAFE_GIT: /);
  assert.ok(!r.safeMessage.includes("바뀐 키"));
  assert.equal(f.engine.length, 0);
  assert.ok(!fnNames(f).includes("startVerifyJob"));
  for (const name of ["ab_fail", "ab_dispatch", "ab_evidence"]) {
    const g = fake({ guardOk: false });
    const rr = await run(g, name, SAMPLE[name].input, SAMPLE[name].who);
    assert.equal(rr.code, "REFUSED", name);
    assert.equal(g.engine.length, 0);
    assert.ok(!fnNames(g).includes("dispatch") && !fnNames(g).includes("opBegin") && !fnNames(g).includes("git.snapshot"), name);
  }
});

test("TO-19 지문 열: 각 도구의 gitGuard 인자(root / binding sha / 호출 없음)", async () => {
  const want: Record<string, [string, GitBaseline] | null> = {
    ab_status: null, ab_next: null, ab_plan_add: [ROOT, { kind: "root" }], ab_decide: [ROOT, { kind: "root" }],
    ab_dispatch: [ROOT, { kind: "root" }], ab_message: null, ab_fail: [ROOT, { kind: "root" }], ab_integrate: [ROOT, { kind: "root" }],
    ab_job: null, ab_recover_status: null, ab_abandon: null,
    ab_task: [IMPL_WT, { kind: "binding", sha256: "1".repeat(64) }], ab_sync: [IMPL_WT, { kind: "binding", sha256: "1".repeat(64) }],
    ab_submit: [IMPL_WT, { kind: "binding", sha256: "1".repeat(64) }], ab_handoff: [IMPL_WT, { kind: "binding", sha256: "1".repeat(64) }],
    ab_diff: [VER_WT, { kind: "binding", sha256: "2".repeat(64) }], ab_evidence: [VER_WT, { kind: "binding", sha256: "2".repeat(64) }],
  };
  assert.deepEqual(Object.keys(want), TOOL_SPECS.map((s) => s.name));
  const tmp = mkdtempSync(join(tmpdir(), "ab-to19-"));
  try {
    for (const [name, exp] of Object.entries(want)) {
      const f = fake({ tmpDir: tmp, mutate: (l) => { l.dispatches["d-impl-0001"].phase = "ATTENTION"; } });
      await run(f, name, SAMPLE[name].input, SAMPLE[name].who);
      const guards = f.calls.filter((c) => c.fn === "gitGuard").map((c) => c.args);
      assert.deepEqual(guards, exp === null ? [] : [exp], name);
    }
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test("TO-20 detached: ab_status만 OK, 나머지는 STALE이고 Core 0", async () => {
  for (const s of TOOL_SPECS) {
    const f = fake({ detached: true });
    const r = await run(f, s.name, SAMPLE[s.name].input, SAMPLE[s.name].who);
    if (s.name === "ab_status") {
      assert.equal(r.code, "OK");
      assert.equal(f.engine.length, 2);
    } else {
      assert.equal(r.code, "STALE", s.name);
      assert.equal(r.safeMessage, "소유권이 바뀌었다. 사용자가 ab_paseo.py attach를 다시 한다");
      assert.equal(f.engine.length, 0, s.name);
      assert.deepEqual(fnNames(f), ["ledger", "isDetached"], s.name);
    }
  }
});

test("TO-21 binding의 ownerEpoch가 attach.epoch와 다르면 STALE", async () => {
  for (const [name, id] of [["ab_submit", "d-impl-0001"], ["ab_task", "d-impl-0001"], ["ab_evidence", "d-ver-0001"], ["ab_diff", "d-ver-0001"]] as const) {
    const f = fake({ mutate: (l) => { l.dispatches[id].ownerEpoch = 2; } });
    const r = await run(f, name, SAMPLE[name].input, SAMPLE[name].who);
    assert.equal(r.code, "STALE", name);
    assert.equal(r.safeMessage, "소유 epoch가 바뀌었다");
    assert.equal(f.engine.length, 0);
  }
});

test("TO-16 구현자가 ab_dispatch를 잘못된 입력으로 호출하면 REFUSED(INVALID 아님), ctx 호출은 ledger()뿐", async () => {
  const f = fake();
  const r = await run(f, "ab_dispatch", { pool: "nope", bogus: 1 }, "impl");
  assert.equal(r.code, "REFUSED");
  assert.deepEqual(fnNames(f), ["ledger"]);
});

// ---------------------------------------------------------------- operationId

test("TO-10 같은 operationId 다른 인자는 INVALID", async () => {
  const f = fake();
  assert.equal((await run(f, "ab_fail", { operationId: OP1, taskId: "T-1", reason: "a" }, "manager")).code, "OK");
  const r = await run(f, "ab_fail", { operationId: OP1, taskId: "T-1", reason: "b" }, "manager");
  assert.equal(r.code, "INVALID");
  assert.equal(r.safeMessage, "operationId 재사용");
  assert.equal(f.engine.length, 1);
  const other = await run(f, "ab_integrate", { operationId: OP1, taskId: "T-1" }, "manager");
  assert.equal(other.code, "INVALID");
});

test("TO-17 ab_fail operationId: 첫 호출 / 같은 인자 재호출 / 다른 인자 / 저장 결과 대기(UNKNOWN)", async () => {
  const f = fake({ reply: () => okCore({ id: "T-1", state: "RETRY" }) });
  const input = { operationId: OP1, taskId: "T-1", reason: "막힘" };
  const r1 = await run(f, "ab_fail", input, "manager");
  assert.equal(r1.code, "OK");
  assert.equal(r1.operationId, OP1);
  assert.equal(f.engine.length, 1);
  const fin = f.calls.find((c) => c.fn === "opFinish");
  assert.deepEqual(fin?.args, [OP1, r1]);
  assert.deepEqual(f.calls.find((c) => c.fn === "opBegin")?.args, ["ab_fail", OP1, input]);

  const r2 = await run(f, "ab_fail", { ...input }, "manager");
  assert.deepEqual(r2, r1);
  assert.equal(f.engine.length, 1);

  const r3 = await run(f, "ab_fail", { ...input, reason: "다른 사유" }, "manager");
  assert.equal(r3.code, "INVALID");
  assert.equal(f.engine.length, 1);

  const g = fake();
  g.ops.set(OP2, { tool: "ab_fail", args: canonical({ taskId: "T-1", reason: "막힘" }),
    result: { ok: false, code: "UNKNOWN", data: null, currentRevision: null, operationId: OP2, safeMessage: "처리 중이거나 결과를 모른다" } });
  const r4 = await run(g, "ab_fail", { ...input, operationId: OP2 }, "manager");
  assert.equal(r4.code, "UNKNOWN");
  assert.equal(g.engine.length, 0);

  // 결과 코드가 무엇이든 opFinish
  const h = fake({ reply: () => errCore("REFUSED", "상태가 맞지 않다") });
  const r5 = await run(h, "ab_fail", input, "manager");
  assert.equal(r5.code, "REFUSED");
  assert.deepEqual(h.calls.find((c) => c.fn === "opFinish")?.args, [OP1, r5]);
});

test("TO-18 ab_dispatch: opBegin 없이 검증된 입력을 ctx.dispatch에 그대로 넘기고 결과를 그대로 돌려준다", async () => {
  const f = fake();
  const input = { operationId: OP1, taskId: "T-2", pool: "verify", replace: "pv-T-2-abcd1234", expectedState: "VERIFYING" };
  const r = await run(f, "ab_dispatch", input, "manager");
  assert.ok(!fnNames(f).includes("opBegin") && !fnNames(f).includes("opFinish"));
  const d = f.calls.find((c) => c.fn === "dispatch");
  assert.deepEqual(d?.args, [input]);
  assert.deepEqual(r, { ok: true, code: "OK", data: { dispatchId: "d-new" }, currentRevision: null, operationId: OP1, safeMessage: "" });
  const bad = await run(fake(), "ab_dispatch", { operationId: OP1, taskId: "T-2", pool: "review" }, "manager");
  assert.equal(bad.code, "INVALID");
});

// ---------------------------------------------------------------- 그 밖 도구

test("TO-11 ab_status 결과에 토큰·세션 값이 없고 userActions 문구가 있다", async () => {
  const f = fake({
    reply: (m) => m === "ownerStatus"
      ? okCore({ kind: "paseo", epoch: 3, enforced: true, fence: "paseo:3", manager_token: true })
      : okCore({ decisions_open: ["D-1"], tasks: [{ id: "T-1", state: "IMPLEMENTING", agent: "pi-T-1-d1d1d1d1", head: null, retries: 0, reason: "", criteria: "x" }] }),
  });
  const r = await run(f, "ab_status", {}, "manager");
  assert.equal(r.code, "OK");
  const text = JSON.stringify(r);
  assert.ok(!text.includes(MGR_TOKEN) && !text.includes(VER_TOKEN));
  const d = r.data as Record<string, any>;
  assert.equal(d.userActions, "사용자 결정·승인·일시 중지는 웹 관제(W) 또는 터미널에서 한다. 이 도구는 읽기 전용이다");
  assert.deepEqual(d.owner, { kind: "paseo", epoch: 3, enforced: true });
  assert.equal(d.attach.managerToken, "in-memory");
  assert.equal(d.ledger, "ok");
  assert.equal(d.revision, 12);
  assert.deepEqual(d.decisionsOpen, ["D-1"]);
  assert.deepEqual(d.tasks, [{ id: "T-1", state: "IMPLEMENTING", agent: "pi-T-1-d1d1d1d1", head: null, retries: 0, reason: "" }]);
  assert.deepEqual(d.bindings.map((b: { dispatchId: string }) => b.dispatchId), ["d-impl-0001", "d-ver-0001", "d-old-0001"]);
  assert.equal(d.jobs.length, 3);
  assert.ok(!fnNames(f).includes("verifierToken"));
  const missing = await run(fake({ managerToken: null }), "ab_status", {}, "manager");
  assert.equal((missing.data as Record<string, any>).attach.managerToken, "missing");
});

test("TO-11b ledger를 못 읽으면 ab_status(manager)는 Core 상태와 ledger 상태만, 다른 도구는 ENVIRONMENT", async () => {
  for (const [state, msg] of [["corrupt", "ledger 손상"], ["tampered", "ledger가 bridge 밖에서 바뀌었다. 사용자가 확인한다"],
    ["busy", "ledger 잠금"], ["missing", "ledger 없음"]] as const) {
    const f = fake({ ledgerState: state });
    const r = await run(f, "ab_status", {}, { agentId: "mgr-1", cwd: "D:/anywhere", workspaceId: null });
    assert.equal(r.code, "OK", state);
    const d = r.data as Record<string, any>;
    assert.equal(d.ledger, state);
    assert.deepEqual(d.bindings, []);
    assert.deepEqual(d.jobs, []);
    assert.equal(d.revision, null);
    const other = await run(f, "ab_next", { pool: "implement" }, "manager");
    assert.equal(other.code, "ENVIRONMENT");
    assert.equal(other.safeMessage, msg);
    const stranger = await run(f, "ab_status", {}, { agentId: "agent-impl", cwd: IMPL_WT, workspaceId: null });
    assert.equal(stranger.code, "ENVIRONMENT");
  }
});

test("TO-12 ab_plan_add: tmp 파일 생성 → engine.load(그 경로) → 파일 삭제", async () => {
  const tmp = mkdtempSync(join(tmpdir(), "ab-to12 계획-"));
  try {
    let seen: { path: string; exists: boolean; body: string } | null = null;
    const f = fake({
      tmpDir: tmp,
      reply: (m, args) => {
        const p = args[0] as string;
        seen = { path: p, exists: existsSync(p), body: readFileSync(p, "utf8") };
        return okCore({ added: ["T-9"] });
      },
    });
    const tasks = [{ id: "T-9", title: "한글 제목", criteria: "c", paths: ["src/a b.ts"], deps: [], priority: 5, risk: "low" }];
    const r = await run(f, "ab_plan_add", { operationId: OP1, tasks }, "manager");
    assert.equal(r.code, "OK");
    assert.deepEqual(r.data, { added: ["T-9"] });
    const s = seen as unknown as { path: string; exists: boolean; body: string };
    assert.equal(f.engine[0].fn, "load");
    assert.equal(s.path, join(tmp, `plan-${OP1}.json`));
    assert.equal(dirname(s.path), tmp);
    assert.equal(s.exists, true);
    assert.deepEqual(JSON.parse(s.body), tasks);
    assert.equal(existsSync(s.path), false);
    // engine이 throw해도 파일은 지워지고 예외는 위로 간다
    const g = fake({ tmpDir: tmp, reply: () => { throw new Error("spawn 실패"); } });
    await assert.rejects(run(g, "ab_plan_add", { operationId: OP2, tasks }, "manager"), /spawn 실패/);
    assert.equal(existsSync(join(tmp, `plan-${OP2}.json`)), false);
    // TaskSpec 검증
    const bad = await run(fake({ tmpDir: tmp }), "ab_plan_add", { operationId: OP1, tasks: [{ id: "T-9", title: "t", criteria: "c", paths: [], by: 1 }] }, "manager");
    assert.equal(bad.code, "INVALID");
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test("TO-13 ab_submit OK: verify job 시작(dispatchId, head), data에 jobId. head가 SHA가 아니면 ENVIRONMENT", async () => {
  const f = fake({ reply: () => okCore({ id: "T-1", state: "VERIFYING", head: SHA_E }) });
  const r = await run(f, "ab_submit", {}, "impl");
  assert.equal(r.code, "OK");
  assert.deepEqual(r.data, { state: "VERIFYING", head: SHA_E, jobId: "job-new" });
  assert.equal(r.safeMessage, "");
  assert.deepEqual(f.engine[0], { fn: "submit", args: ["T-1", IMPL_WT] });
  assert.deepEqual(f.calls.find((c) => c.fn === "startVerifyJob")?.args, ["d-impl-0001", SHA_E]);
  const g = fake({ reply: () => okCore({ id: "T-1", state: "VERIFYING", head: "nope" }) });
  const r2 = await run(g, "ab_submit", {}, "impl");
  assert.equal(r2.code, "ENVIRONMENT");
  assert.ok(!fnNames(g).includes("startVerifyJob"));
  const h = fake({ reply: () => errCore("REFUSED", "커밋 안 된 변경") });
  const r3 = await run(h, "ab_submit", {}, "impl");
  assert.equal(r3.code, "REFUSED");
  assert.ok(!fnNames(h).includes("startVerifyJob"));
});

test("TO-14 TOOL_SPECS: 이름 형식·역할, §5.9 표(REV2 ab_job 포함)와 이름·역할·순서 일치, MUTATING_TOOLS", () => {
  const table: [string, Role[]][] = [
    ["ab_status", ["manager"]], ["ab_next", ["manager"]], ["ab_plan_add", ["manager"]], ["ab_decide", ["manager"]],
    ["ab_dispatch", ["manager"]], ["ab_message", ["manager"]], ["ab_fail", ["manager"]], ["ab_integrate", ["manager"]],
    ["ab_job", ["manager", "implementer"]], ["ab_recover_status", ["manager"]], ["ab_abandon", ["manager"]],
    ["ab_task", ["implementer", "verifier"]], ["ab_sync", ["implementer"]], ["ab_submit", ["implementer"]],
    ["ab_handoff", ["implementer"]], ["ab_diff", ["verifier"]], ["ab_evidence", ["verifier"]],
  ];
  assert.deepEqual(TOOL_SPECS.map((s) => [s.name, [...s.roles]]), table);
  for (const s of TOOL_SPECS) {
    assert.match(s.name, /^ab_[a-z_]+$/);
    assert.ok(s.name.length <= 64);
    assert.ok(s.roles.length > 0);
    assert.ok(s.description.length > 0);
    assert.ok(!("by" in s.input), s.name);
  }
  const op = TOOL_SPECS.filter((s) => "operationId" in s.input).map((s) => s.name);
  assert.deepEqual(op, ["ab_plan_add", "ab_decide", "ab_dispatch", "ab_message", "ab_fail", "ab_integrate", "ab_abandon"]);
  assert.deepEqual([...MUTATING_TOOLS].sort(), ["ab_abandon", "ab_decide", "ab_dispatch", "ab_evidence", "ab_fail", "ab_handoff",
    "ab_integrate", "ab_message", "ab_plan_add", "ab_recover_status", "ab_submit", "ab_sync"]);
});

test("TO-22 ab_abandon: RUNNING은 REFUSED, ATTENTION·UNKNOWN은 setPhase(ABANDONED)", async () => {
  const f = fake();
  const r1 = await run(f, "ab_abandon", { operationId: OP1, dispatchId: "d-impl-0001", reason: "정리" }, "manager");
  assert.equal(r1.code, "REFUSED");
  assert.ok(!fnNames(f).includes("setPhase"));
  for (const phase of ["ATTENTION", "UNKNOWN"] as const) {
    const g = fake({ mutate: (l) => { l.dispatches["d-impl-0001"].phase = phase; } });
    const r = await run(g, "ab_abandon", { operationId: OP1, dispatchId: "d-impl-0001", reason: "정리" }, "manager");
    assert.equal(r.code, "OK", phase);
    assert.deepEqual(r.data, { dispatchId: "d-impl-0001", phase: "ABANDONED" });
    assert.deepEqual(g.calls.find((c) => c.fn === "setPhase")?.args, ["d-impl-0001", "ABANDONED", "정리", undefined]);
    assert.equal(g.engine.length, 0);
  }
  const none = await run(fake(), "ab_abandon", { operationId: OP1, dispatchId: "d-none", reason: "x" }, "manager");
  assert.equal(none.code, "INVALID");
});

test("TO-26 ab_task: brief 키, 인계 노트가 있으면 handoffShow, 검증자는 같은 sha의 최근 done verify job", async () => {
  const task = { id: "T-1", title: "t", state: "IMPLEMENTING", profile: "standard", risk: "high", paths: ["a"], forbid: [], deps: [],
    criteria: "c", branch: "ab/T-1", worktree: IMPL_WT, head: null, retries: 0, reason: "", notes: [], preview: {}, verifiers: [],
    handoff: { version: 2, versions: [] } };
  const f = fake({ reply: (m) => m === "status" ? okCore({ tasks: [task] }) : okCore({ id: "T-1", version: 2, text: "## 핵심 결정\n" }) });
  const r = await run(f, "ab_task", {}, "impl");
  assert.equal(r.code, "OK");
  const d = r.data as Record<string, any>;
  assert.ok(!("verifiers" in d.task) && !("handoff" in d.task));
  assert.equal(d.task.criteria, "c");
  assert.deepEqual(d.handoff, { id: "T-1", version: 2, text: "## 핵심 결정\n" });
  assert.equal(d.verifyJob, null);
  assert.deepEqual(f.engine.map((c) => c.fn), ["status", "handoffShow"]);
  const v = fake({ reply: () => okCore({ tasks: [{ ...task, id: "T-2", handoff: undefined }] }) });
  const rv = await run(v, "ab_task", {}, "ver");
  const dv = rv.data as Record<string, any>;
  assert.equal(dv.handoff, null);
  assert.deepEqual(dv.verifyJob, { code: "OK", summary: "PASS full" });
  assert.deepEqual(v.engine.map((c) => c.fn), ["status"]);
});

test("TO-27 ab_diff·ab_sync·ab_handoff·ab_message·ab_integrate·ab_recover_status·ab_job·ab_next 실행 인자", async () => {
  const f = fake();
  const d1 = await run(f, "ab_diff", {}, "ver");
  assert.deepEqual(d1.data, { diff: "diff --git a/x b/x" });
  assert.deepEqual(f.calls.find((c) => c.fn === "git.plainDiff")?.args, [VER_WT, SHA_B, SHA_E]);
  const g = fake();
  await run(g, "ab_diff", { path: "src/a.ts" }, "ver");
  assert.deepEqual(g.calls.find((c) => c.fn === "git.plainDiff")?.args, [VER_WT, SHA_B, SHA_E, "src/a.ts"]);
  const bad = new Error("path: ..");
  bad.name = "InvalidGitArg";
  const h = fake();
  h.ctx.git.plainDiff = async () => { throw bad; };
  assert.equal((await run(h, "ab_diff", { path: "../x" }, "ver")).code, "INVALID");
  const nb = fake({ mutate: (l) => { l.dispatches["d-ver-0001"].baseSha = null; } });
  assert.equal((await run(nb, "ab_diff", {}, "ver")).code, "ENVIRONMENT");

  const s = fake();
  await run(s, "ab_sync", {}, "impl");
  assert.deepEqual(s.engine[0], { fn: "sync", args: ["T-1", IMPL_WT] });

  const tmp = mkdtempSync(join(tmpdir(), "ab-to27-"));
  try {
    let body = "";
    let file = "";
    const ho = fake({ tmpDir: tmp, reply: (_m, args) => { file = args[1] as string; body = readFileSync(file, "utf8"); return okCore({ version: 1 }); } });
    await run(ho, "ab_handoff", { text: "## 핵심 결정\n한글" }, "impl");
    assert.deepEqual(ho.engine[0].args[0], "T-1");
    assert.match(file.slice(tmp.length + 1), /^handoff-d-impl-0001-[0-9a-f]{8}\.md$/);
    assert.equal(body, "## 핵심 결정\n한글");
    assert.equal(existsSync(file), false);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }

  const m = fake();
  const rm = await run(m, "ab_message", { operationId: OP1, dispatchId: "d-impl-0001", text: "계속" }, "manager");
  assert.deepEqual(rm.data, { dispatchId: "d-impl-0001", phase: "RUNNING" });
  assert.deepEqual(m.calls.find((c) => c.fn === "message")?.args, ["d-impl-0001", "계속"]);

  const i = fake();
  const ri = await run(i, "ab_integrate", { operationId: OP1, taskId: "T-1" }, "manager");
  assert.deepEqual(ri.data, { jobId: "job-int" });

  const rc = fake({ reply: () => okCore({ candidates: [] }) });
  const rr = await run(rc, "ab_recover_status", {}, "manager");
  assert.equal(rr.code, "OK");
  const dr = rr.data as Record<string, unknown>;
  assert.deepEqual(dr.report, { changed: [], unknown: [], lostJobs: [] });
  assert.deepEqual(dr.cleanup, { candidates: [] });
  assert.deepEqual(rc.engine.map((c) => c.fn), ["cleanupDryRun"]);

  const j = fake();
  assert.equal((await run(j, "ab_job", { jobId: "job-x" }, "manager")).code, "INVALID");
  assert.equal((await run(j, "ab_job", { jobId: "job-2" }, "manager")).code, "OK");

  const n = fake();
  await run(n, "ab_next", { pool: "merge" }, "manager");
  assert.deepEqual(n.engine[0], { fn: "next", args: ["merge"] });
  assert.deepEqual(n.calls.find((c) => c.fn === "core")?.args, ["read"]);
});

test("TO-28 모르는 도구는 INVALID, ctx가 던진 예외는 그대로 올라간다", async () => {
  const f = fake();
  const r = await run(f, "ab_nope", {}, "manager");
  assert.equal(r.code, "INVALID");
  assert.equal(fnNames(f).length, 0);
  const g = fake();
  g.ctx.opBegin = () => { throw new Error("LedgerBusy"); };
  await assert.rejects(run(g, "ab_fail", SAMPLE.ab_fail.input, "manager"), /LedgerBusy/);
});

test("TO-25b ab_decide → 실제 engine-client(spawn 주입) argv: answer·comment·cancel만 --by=user, adopt·add는 --by 없음, 토큰은 env로만", async () => {
  const root = mkdtempSync(join(tmpdir(), "ab-to25b 결정-"));
  try {
    mkdirSync(join(root, ".claude", "hooks"), { recursive: true });
    for (const n of ["sched.py", "verify.py", "integrate.py"]) writeFileSync(join(root, ".claude", "hooks", n), "");
    const seen: { args: readonly string[]; env: Record<string, string | undefined> }[] = [];
    // spawn을 기록만 하고 실패시킨다(프로세스를 띄우지 않는다). 결과는 SPAWN_FAILED → 도구 ENVIRONMENT.
    const spawnFn: SpawnFn = (_cmd, args, options) => {
      seen.push({ args, env: (options.env ?? {}) as Record<string, string | undefined> });
      throw Object.assign(new Error("no spawn in test"), { code: "ENOENT" });
    };
    const real = createEngineClient({ root, coreDir: join(root, ".claude", "hooks"), python: process.execPath, fence: "paseo:3" }, { spawn: spawnFn });
    const opts = [{ key: "A", label: "a", pros: "p" }, { key: "B", label: "b", cons: "c" }];
    const cases: [string, Record<string, unknown>, string[], boolean][] = [
      ["answer", { choice: "A", note: "사용자 답" }, ["decide", "answer", "D-1", "--choice=A", "--note=사용자 답", "--by=user"], true],
      ["comment", { note: "의견" }, ["decide", "comment", "D-1", "--note=의견", "--by=user"], true],
      ["cancel", { reason: "취소" }, ["decide", "cancel", "D-1", "--reason=취소", "--by=user"], true],
      ["adopt", {}, ["decide", "adopt", "D-1"], true],
      ["add", { title: "t", question: "q", kind: "ui", options: opts }, [], false],
    ];
    for (const [action, extra, want, token] of cases) {
      seen.length = 0;
      const f = fake({ engine: real });
      const r = await run(f, "ab_decide", { operationId: OP1, action, id: "D-1", ...extra }, "manager");
      assert.equal(r.code, "ENVIRONMENT", action);
      assert.equal(seen.length, 1, action);
      const argv = seen[0].args.slice(1);   // [script, ...args]
      if (want.length > 0) assert.deepEqual(argv, want, action);
      const by = argv.filter((a) => a.startsWith("--by"));
      assert.deepEqual(by, ["answer", "comment", "cancel"].includes(action) ? ["--by=user"] : [], action);
      assert.equal(seen[0].env.ASTERBRAID_MANAGER_TOKEN, token ? MGR_TOKEN : undefined, action);
      assert.ok(!argv.some((a) => a.includes(MGR_TOKEN)), `${action}: argv에 토큰`);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("TO-29 (DISPATCH 검토 R1) ab_status는 LedgerView.warnings를 그대로 싣고, 없으면 빈 목록", async () => {
  const w = ["journal 앞부분이 잘렸다(revision 3부터 확인)"];
  const r1 = await run(fake({ warnings: w }), "ab_status", {}, "manager");
  assert.equal(r1.code, "OK");
  assert.deepEqual((r1.data as Record<string, unknown>).warnings, w);
  const r2 = await run(fake({ ledgerState: "corrupt", warnings: w }), "ab_status", {}, "manager");
  assert.equal(r2.code, "OK");
  assert.deepEqual((r2.data as Record<string, unknown>).warnings, w);
  const r3 = await run(fake(), "ab_status", {}, "manager");
  assert.deepEqual((r3.data as Record<string, unknown>).warnings, []);
});
