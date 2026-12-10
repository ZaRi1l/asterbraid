// scoped tools(M2-DESIGN §5.9, REV2 §R2-A.3·§R2-B.7·§R2-K). export는 TOOL_SPECS·MUTATING_TOOLS·handleTool 셋뿐이다.
// Core·git·ledger·dispatch는 모두 ToolContext 포트(tool-context.ts)를 거친다. engine-client·gitsafe·ledger·binding·dispatch는
// 런타임에 import하지 않는다(타입도 tool-context.ts를 통해서만). 호출자 판정은 여기서, 프로젝트 찾기·mutex는 bridge가 한다.
// metadata·label·입력값은 권한 근거로 쓰지 않는다. 입력의 `by` 키는 받지 않는다(§R2-K).
import { rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { randomBytes } from "node:crypto";
import { ASSIGNMENT, OPERATION_ID, SAFE_ID, TEXT_MAX } from "../shared/contracts.ts";
import type { Binding, CallerContext, FieldSpec, Job, Ledger, ResultCode, Role, ToolResult, ToolSpec } from "../shared/contracts.ts";
import { validateInput } from "../shared/validate.ts";
import type { CoreCall, LedgerView, ToolContext } from "./tool-context.ts";

// ---------------------------------------------------------------- 입력 명세

const OP: FieldSpec = { type: "string", pattern: OPERATION_ID };
const ID: FieldSpec = { type: "string", pattern: SAFE_ID };
const TEXT: FieldSpec = { type: "string", min: 1, max: TEXT_MAX };
const KEY = /^[A-Za-z0-9]{1,8}$/;
// Core sched_rules.DECISION_KINDS
const DECISION_KINDS = ["ui", "ux", "architecture", "data", "breaking", "dependency", "requirements", "direction",
  "environment", "limit", "other"] as const;
const DECIDE_ACTIONS = ["add", "answer", "comment", "adopt", "cancel"] as const;

const TASK_SPEC: FieldSpec = {
  type: "object",
  fields: {
    id: ID,
    title: { type: "string", min: 1, max: 200 },
    criteria: { type: "string", min: 1, max: 4000 },
    paths: { type: "array", min: 1, max: 50, items: { type: "string", min: 1, max: 200 } },
    forbid: { type: "array", min: 0, max: 50, items: { type: "string", min: 1, max: 200 }, optional: true },
    deps: { type: "array", min: 0, max: 50, items: ID, optional: true },
    priority: { type: "integer", min: -1000, max: 1000, optional: true },
    risk: { type: "string", enum: ["low", "medium", "high"], optional: true },
    profile: { type: "string", min: 1, max: 40, optional: true },
    needs_research: { type: "boolean", optional: true },
    needs_design: { type: "string", enum: ["light", "standard", "deep"], optional: true },
    preview: { type: "boolean", optional: true },
  },
};

const DECIDE_INPUT: Record<string, FieldSpec> = {
  operationId: OP,
  action: { type: "string", enum: DECIDE_ACTIONS },
  id: ID,
  title: { type: "string", min: 1, max: 200, optional: true },
  question: { type: "string", min: 1, max: 4000, optional: true },
  kind: { type: "string", enum: DECISION_KINDS, optional: true },
  tasks: { type: "array", min: 0, max: 50, items: ID, optional: true },
  options: {
    type: "array", min: 2, max: 6, optional: true,
    items: {
      type: "object",
      fields: {
        key: { type: "string", pattern: KEY },
        label: { type: "string", min: 1, max: 200 },
        pros: { type: "string", min: 0, max: 500, optional: true },
        cons: { type: "string", min: 0, max: 500, optional: true },
      },
    },
  },
  recommend: { type: "string", pattern: KEY, optional: true },
  why: { type: "string", min: 1, max: 4000, optional: true },
  hold: { type: "string", enum: ["start", "merge"], optional: true },
  askUser: { type: "boolean", optional: true },
  replaces: { type: "string", pattern: SAFE_ID, optional: true },
  choice: { type: "string", pattern: KEY, optional: true },
  note: { type: "string", min: 1, max: TEXT_MAX, optional: true },
  reason: { type: "string", min: 1, max: TEXT_MAX, optional: true },
};

// action별 필수·선택 필드(operationId·action·id 말고). 여기 없는 필드는 그 action에 허용 안 됨.
const DECIDE_FIELDS: Readonly<Record<string, { required: readonly string[]; optional: readonly string[] }>> = {
  add: { required: ["title", "question", "kind", "options"], optional: ["tasks", "recommend", "why", "hold", "askUser", "replaces"] },
  answer: { required: ["choice", "note"], optional: [] },
  comment: { required: ["note"], optional: [] },
  adopt: { required: [], optional: [] },
  cancel: { required: ["reason"], optional: [] },
};

const MANAGER: readonly Role[] = ["manager"];
const IMPLEMENTER: readonly Role[] = ["implementer"];
const VERIFIER: readonly Role[] = ["verifier"];

export const TOOL_SPECS: readonly ToolSpec[] = [
  { name: "ab_status", roles: MANAGER, input: {},
    description: "AsterBraid 상태(owner, 작업, 열린 결정, dispatch binding, job)를 읽는다. 읽기 전용이다." },
  { name: "ab_next", roles: MANAGER, input: { pool: { type: "string", enum: ["implement", "verify", "merge"] } },
    description: "pool에서 지금 배정할 수 있는 작업과 주의 항목을 읽는다(sched next)." },
  { name: "ab_plan_add", roles: MANAGER, input: { operationId: OP, tasks: { type: "array", min: 1, max: 20, items: TASK_SPEC } },
    description: "작업 계획을 Core에 더한다(sched load). operationId가 필요하다." },
  { name: "ab_decide", roles: MANAGER, input: DECIDE_INPUT,
    description: "사용자 결정을 열거나(add) 사용자가 실제로 한 답(answer·comment·cancel)을 옮기거나 위임 선택(adopt)을 한다." },
  { name: "ab_dispatch", roles: MANAGER,
    input: { operationId: OP, taskId: ID, pool: { type: "string", enum: ["implement", "verify"] },
      expectedState: { type: "string", pattern: /^[A-Z_]{1,40}$/, optional: true },
      replace: { type: "string", pattern: ASSIGNMENT, optional: true } },
    description: "작업을 구현자 또는 검증자 에이전트에게 배정하고 실행한다. operationId가 필요하다." },
  { name: "ab_message", roles: MANAGER, input: { operationId: OP, dispatchId: ID, text: TEXT },
    description: "실행 중이거나 주의가 필요한 배정의 에이전트에게 메시지를 보낸다." },
  { name: "ab_fail", roles: MANAGER, input: { operationId: OP, taskId: ID, reason: TEXT },
    description: "작업을 실패로 돌린다(sched fail)." },
  { name: "ab_integrate", roles: MANAGER, input: { operationId: OP, taskId: ID },
    description: "검증된 작업의 통합 job을 시작한다(integrate.py). 결과는 ab_job으로 본다." },
  { name: "ab_job", roles: ["manager", "implementer"], input: { jobId: ID },
    description: "verify·integrate job의 상태를 읽는다." },
  { name: "ab_recover_status", roles: MANAGER, input: {},
    description: "ledger와 Core·Paseo 상태를 맞춰 보고 정리 후보를 읽는다(Core 상태는 바꾸지 않는다)." },
  { name: "ab_abandon", roles: MANAGER, input: { operationId: OP, dispatchId: ID, reason: TEXT },
    description: "UNKNOWN·ATTENTION 배정을 bridge 기록에서 버린다(Core 상태는 바꾸지 않는다)." },
  { name: "ab_task", roles: ["implementer", "verifier"], input: {},
    description: "내 작업의 기준·인계 노트(검증자는 검증 job 결과도)를 읽는다." },
  { name: "ab_sync", roles: IMPLEMENTER, input: {},
    description: "통합 브랜치를 이 worktree에 받는다(sched sync)." },
  { name: "ab_submit", roles: IMPLEMENTER, input: {},
    description: "커밋한 작업을 제출하고(sched submit) 전체 테스트 job을 시작한다." },
  { name: "ab_handoff", roles: IMPLEMENTER, input: { text: { type: "string", min: 1, max: 60000 } },
    description: "인계 노트를 남긴다(sched handoff write)." },
  { name: "ab_diff", roles: VERIFIER, input: { path: { type: "string", min: 1, max: 200, optional: true } },
    description: "제출 변경의 평문 diff(base..제출 SHA)를 읽는다." },
  { name: "ab_evidence", roles: VERIFIER,
    input: { verdict: { type: "string", enum: ["PASS", "FAIL"] }, scope: { type: "string", min: 1, max: 200 }, notes: TEXT },
    description: "검증 판정(PASS·FAIL)을 기록한다. 배정 이름·SHA·토큰은 bridge가 정한다." },
];

type Guard = "none" | "root" | "binding";
interface ToolMeta { op: boolean; mutex: boolean; guard: Guard; }

// REV2 §R2-A.3 표의 op·mutex·지문 열.
const META: Readonly<Record<string, ToolMeta>> = {
  ab_status: { op: false, mutex: false, guard: "none" },
  ab_next: { op: false, mutex: false, guard: "none" },
  ab_plan_add: { op: true, mutex: true, guard: "root" },
  ab_decide: { op: true, mutex: true, guard: "root" },
  ab_dispatch: { op: true, mutex: true, guard: "root" },
  ab_message: { op: true, mutex: true, guard: "none" },
  ab_fail: { op: true, mutex: true, guard: "root" },
  ab_integrate: { op: true, mutex: true, guard: "root" },
  ab_job: { op: false, mutex: false, guard: "none" },
  ab_recover_status: { op: false, mutex: true, guard: "none" },
  ab_abandon: { op: true, mutex: true, guard: "none" },
  ab_task: { op: false, mutex: false, guard: "binding" },
  ab_sync: { op: false, mutex: true, guard: "binding" },
  ab_submit: { op: false, mutex: true, guard: "binding" },
  ab_handoff: { op: false, mutex: true, guard: "binding" },
  ab_diff: { op: false, mutex: false, guard: "binding" },
  ab_evidence: { op: false, mutex: true, guard: "binding" },
};

export const MUTATING_TOOLS: ReadonlySet<string> = new Set(TOOL_SPECS.map((s) => s.name).filter((n) => META[n].mutex));

const SPEC_BY_NAME: ReadonlyMap<string, ToolSpec> = new Map(TOOL_SPECS.map((s) => [s.name, s]));

// ---------------------------------------------------------------- 고정 문장

const MSG_NOT_ALLOWED = "이 에이전트는 이 도구를 쓸 수 없다";
const MSG_DETACHED = "소유권이 바뀌었다. 사용자가 ab_paseo.py attach를 다시 한다";
const MSG_EPOCH = "소유 epoch가 바뀌었다";
const MSG_RETIRED = "이 Manager는 교체됐다";
const MSG_NO_MANAGER_TOKEN = "bridge가 다시 시작돼 manager 토큰이 없다. 사용자가 ab_paseo.py attach를 다시 한다";
const MSG_UNSAFE_GIT = "UNSAFE_GIT: git 실행 설정·hook이 기준과 다르다. 사용자가 확인 뒤 ab_paseo.py attach로 기준을 다시 잡는다";
const MSG_USER_CHANNEL = "사용자가 웹 관제 또는 터미널에서 답한다";
const USER_ACTIONS = "사용자 결정·승인·일시 중지는 웹 관제(W) 또는 터미널에서 한다. 이 도구는 읽기 전용이다";
const LEDGER_MSG: Readonly<Record<string, string>> = {
  missing: "ledger 없음",
  corrupt: "ledger 손상",
  tampered: "ledger가 bridge 밖에서 바뀌었다. 사용자가 확인한다",
  busy: "ledger 잠금",
};

// ---------------------------------------------------------------- 결과 만들기

function result(ctx: ToolContext, code: ResultCode, data: unknown, message: string, operationId: string | null): ToolResult {
  return { ok: code === "OK", code, data, currentRevision: null, operationId, safeMessage: ctx.safeText(message) };
}

interface Run {
  ctx: ToolContext;
  role: Role;
  binding: Binding | null;   // 구현자·검증자 호출이면 그 binding
  ledger: Ledger | null;     // 2단계에서 읽은 ledger(ab_status의 ledger 오류 경로만 null)
  view: LedgerView;
  value: Record<string, unknown>;
  opId: string | null;
}

function ok(r: Run, data: unknown, message: string = ""): ToolResult {
  return result(r.ctx, "OK", data, message, r.opId);
}

function fail(r: Run, code: ResultCode, message: string): ToolResult {
  return result(r.ctx, code, null, message, r.opId);
}

function fromCore(r: Run, c: CoreCall, data?: (json: unknown) => unknown): ToolResult {
  if (c.code === "OK") return ok(r, data ? data(c.json) : c.json);
  let message = c.safeMessage;
  if (c.code === "NEEDS_USER" && !message.includes("웹 관제 또는 터미널")) message = `${message} ${MSG_USER_CHANNEL}`.trim();
  return fail(r, c.code, message);
}

type GitOutcome<T> = { ok: true; value: T } | { ok: false; code: ResultCode; message: string };

// gitsafe 오류는 e.name으로 구분한다(REV2 §R2-A.2 git.* 행). 그 밖은 위로 던진다.
async function gitCall<T>(fn: () => Promise<T>): Promise<GitOutcome<T>> {
  try {
    return { ok: true, value: await fn() };
  } catch (e) {
    const name = (e as { name?: unknown } | null)?.name;
    if (name === "UnsafeGitError") return { ok: false, code: "REFUSED", message: MSG_UNSAFE_GIT };
    if (name === "InvalidGitArg") return { ok: false, code: "INVALID", message: `입력 값: ${(e as Error).message}` };
    throw e;
  }
}

function isTerminal(b: Binding): boolean {
  return b.phase === "FINISHED" || b.phase === "ABANDONED";
}

function obj(v: unknown): Record<string, unknown> | null {
  return v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

// ---------------------------------------------------------------- handleTool

export async function handleTool(ctx: ToolContext, name: string, input: unknown, caller: CallerContext): Promise<ToolResult> {
  // 1. 도구 이름
  const spec = SPEC_BY_NAME.get(name);
  if (spec === undefined) return result(ctx, "INVALID", null, "모르는 도구", null);
  const meta = META[name];

  // 2. 호출자 판정(입력 검증보다 먼저)
  const view = ctx.ledger();
  const L = view.state === "ok" ? view.ledger : null;
  if (L === null) {
    if (name === "ab_status" && caller.agentId === ctx.attach.managerAgentId) {
      return toolStatus({ ctx, role: "manager", binding: null, ledger: null, view, value: {}, opId: null });
    }
    return result(ctx, "ENVIRONMENT", null, LEDGER_MSG[view.state] ?? "ledger 없음", null);
  }
  let role: Role;
  let binding: Binding | null = null;
  if (L.attach !== null && caller.agentId === L.attach.managerAgentId) {
    if (ctx.normPath(caller.cwd) !== ctx.normPath(L.attach.root)) return result(ctx, "REFUSED", null, MSG_NOT_ALLOWED, null);
    role = "manager";
  } else if (L.retiredManagers.includes(caller.agentId)) {
    return result(ctx, "STALE", null, MSG_RETIRED, null);
  } else {
    const b = Object.values(L.dispatches).find((d) => d.agentId === caller.agentId);
    if (b === undefined || isTerminal(b) || b.worktree === null
      || ctx.normPath(caller.cwd) !== ctx.normPath(b.worktree)) {
      return result(ctx, "REFUSED", null, MSG_NOT_ALLOWED, null);
    }
    role = b.role;
    binding = b;
  }

  // 3. 역할
  if (!spec.roles.includes(role)) return result(ctx, "REFUSED", null, MSG_NOT_ALLOWED, null);

  // 4. 소유권
  if (name !== "ab_status" && ctx.isDetached()) return result(ctx, "STALE", null, MSG_DETACHED, null);
  if (binding !== null && binding.ownerEpoch !== ctx.attach.epoch) return result(ctx, "STALE", null, MSG_EPOCH, null);

  // 5. 입력
  const checked = validateInput(spec.input, input);
  if (!checked.ok) return result(ctx, "INVALID", null, checked.message, null);
  const value = checked.value;
  const opId = meta.op ? (value.operationId as string) : null;
  if (name === "ab_decide") {
    const bad = decideFieldError(value);
    if (bad !== null) return result(ctx, "INVALID", null, bad, opId);
  }
  if (name === "ab_job" && role === "implementer" && binding !== null && value.jobId !== binding.verifyJobId) {
    return result(ctx, "REFUSED", null, MSG_NOT_ALLOWED, null);
  }

  // 6. 지문
  if (meta.guard === "root") {
    const g = await ctx.gitGuard(ctx.root, { kind: "root" });
    if (!g.ok) return result(ctx, "REFUSED", null, g.safeMessage, opId);
  } else if (meta.guard === "binding" && binding !== null) {
    if (binding.worktree === null || binding.gitBaseline === null) return result(ctx, "REFUSED", null, MSG_UNSAFE_GIT, opId);
    const g = await ctx.gitGuard(binding.worktree, { kind: "binding", sha256: binding.gitBaseline });
    if (!g.ok) return result(ctx, "REFUSED", null, g.safeMessage, opId);
  }

  const run: Run = { ctx, role, binding, ledger: L, view, value, opId };

  // ab_dispatch는 operationId 처리까지 dispatch가 맡는다(§R2-B.5).
  if (name === "ab_dispatch") {
    const d: { operationId: string; taskId: string; pool: "implement" | "verify"; expectedState?: string; replace?: string } = {
      operationId: value.operationId as string, taskId: value.taskId as string, pool: value.pool as "implement" | "verify",
    };
    if (value.expectedState !== undefined) d.expectedState = value.expectedState as string;
    if (value.replace !== undefined) d.replace = value.replace as string;
    return ctx.dispatch(d);
  }

  // 7. operationId
  if (opId !== null) {
    const begin = ctx.opBegin(name, opId, value);
    if (begin.kind === "conflict") return result(ctx, "INVALID", null, "operationId 재사용", opId);
    if (begin.kind === "replay") return begin.result;
    const out = await execute(name, run);
    ctx.opFinish(opId, out);
    return out;
  }

  // 8. 실행
  return execute(name, run);
}

function decideFieldError(v: Record<string, unknown>): string | null {
  const action = v.action as string;
  const rule = DECIDE_FIELDS[action];
  for (const f of rule.required) if (v[f] === undefined) return `${action}: ${f} 필요`;
  for (const f of Object.keys(DECIDE_INPUT)) {
    if (f === "operationId" || f === "action" || f === "id") continue;
    if (v[f] !== undefined && !rule.required.includes(f) && !rule.optional.includes(f)) return `${action}: ${f} 허용 안 됨`;
  }
  return null;
}

function execute(name: string, r: Run): Promise<ToolResult> {
  switch (name) {
    case "ab_status": return toolStatus(r);
    case "ab_next": return toolNext(r);
    case "ab_plan_add": return toolPlanAdd(r);
    case "ab_decide": return toolDecide(r);
    case "ab_message": return toolMessage(r);
    case "ab_fail": return toolFail(r);
    case "ab_integrate": return toolIntegrate(r);
    case "ab_job": return toolJob(r);
    case "ab_recover_status": return toolRecoverStatus(r);
    case "ab_abandon": return toolAbandon(r);
    case "ab_task": return toolTask(r);
    case "ab_sync": return toolSync(r);
    case "ab_submit": return toolSubmit(r);
    case "ab_handoff": return toolHandoff(r);
    case "ab_diff": return toolDiff(r);
    case "ab_evidence": return toolEvidence(r);
  }
  return Promise.resolve(fail(r, "INVALID", "모르는 도구"));
}

// ---------------------------------------------------------------- manager 도구

async function toolStatus(r: Run): Promise<ToolResult> {
  const { ctx } = r;
  const owner = await ctx.core("read", (e) => e.ownerStatus());
  if (owner.code !== "OK") return fromCore(r, owner);
  const status = await ctx.core("read", (e) => e.status());
  if (status.code !== "OK") return fromCore(r, status);
  const o = obj(owner.json) ?? {};
  const s = obj(status.json) ?? {};
  const tasks = Array.isArray(s.tasks) ? s.tasks : [];
  const L = r.ledger;
  const bindings = L === null ? [] : recent(Object.values(L.dispatches), (b) => !isTerminal(b), (b) => b.updatedAt)
    .map((b) => ({ dispatchId: b.dispatchId, taskId: b.taskId, role: b.role, phase: b.phase, agentId: b.agentId,
      updatedAt: b.updatedAt, note: ctx.safeText(b.note) }));
  const jobs = L === null ? [] : recent(Object.values(L.jobs), (j) => j.state === "running", (j) => j.startedAt)
    .map((j: Job) => ({ jobId: j.jobId, kind: j.kind, taskId: j.taskId, state: j.state, code: j.code, summary: ctx.safeText(j.summary) }));
  const a = ctx.attach;
  return ok(r, {
    owner: { kind: o.kind ?? null, epoch: o.epoch ?? null, enforced: o.enforced ?? null },
    attach: { attached: true, epoch: a.epoch, managerAgentId: a.managerAgentId, attachedAt: a.attachedAt,
      managerToken: ctx.managerToken() !== null ? "in-memory" : "missing" },
    ledger: r.view.state,
    warnings: r.view.warnings ?? [],
    revision: L === null ? null : L.integrity.revision,
    tasks: tasks.map((t: unknown) => {
      const x = obj(t) ?? {};
      return { id: x.id ?? null, state: x.state ?? null, agent: x.agent ?? null, head: x.head ?? null,
        retries: x.retries ?? null, reason: typeof x.reason === "string" ? ctx.safeText(x.reason) : null };
    }),
    decisionsOpen: Array.isArray(s.decisions_open) ? s.decisions_open : [],
    bindings,
    jobs,
    userActions: USER_ACTIONS,
  });
}

// 진행 중 전부 + 끝난 것 중 최근 20개.
function recent<T>(items: T[], live: (x: T) => boolean, at: (x: T) => string): T[] {
  const done = items.filter((x) => !live(x)).sort((p, q) => (at(q) < at(p) ? -1 : at(q) > at(p) ? 1 : 0)).slice(0, 20);
  return [...items.filter(live), ...done];
}

async function toolNext(r: Run): Promise<ToolResult> {
  const pool = r.value.pool as "implement" | "verify" | "merge";
  return fromCore(r, await r.ctx.core("read", (e) => e.next(pool)));
}

async function toolPlanAdd(r: Run): Promise<ToolResult> {
  const file = join(r.ctx.tmpDir, `plan-${r.opId as string}.json`);
  try {
    writeFileSync(file, JSON.stringify(r.value.tasks), { encoding: "utf8" });
    return fromCore(r, await r.ctx.core("mutation", (e) => e.load(file)));
  } finally {
    rmSync(file, { force: true });
  }
}

// engine-client DecideRequest(REV2 §R2-A.4)와 같은 모양. `by` 필드는 없다: answer·comment·cancel의 --by=user는 engine이 붙인다.
type DecideReq =
  | { action: "add"; id: string; title: string; question: string; kind: string; tasks: string[];
      options: { key: string; label: string; pros?: string; cons?: string }[];
      recommend?: string; why?: string; hold: "start" | "merge"; askUser: boolean; replaces?: string }
  | { action: "answer"; id: string; choice: string; note: string }
  | { action: "comment"; id: string; note: string }
  | { action: "adopt"; id: string }
  | { action: "cancel"; id: string; reason: string };

function decideRequest(v: Record<string, unknown>): DecideReq {
  const id = v.id as string;
  switch (v.action as string) {
    case "answer": return { action: "answer", id, choice: v.choice as string, note: v.note as string };
    case "comment": return { action: "comment", id, note: v.note as string };
    case "adopt": return { action: "adopt", id };
    case "cancel": return { action: "cancel", id, reason: v.reason as string };
  }
  const req: DecideReq = {
    action: "add", id, title: v.title as string, question: v.question as string, kind: v.kind as string,
    tasks: (v.tasks as string[] | undefined) ?? [],
    options: v.options as { key: string; label: string; pros?: string; cons?: string }[],
    hold: (v.hold as "start" | "merge" | undefined) ?? "start",
    askUser: (v.askUser as boolean | undefined) ?? false,
  };
  if (v.recommend !== undefined) req.recommend = v.recommend as string;
  if (v.why !== undefined) req.why = v.why as string;
  if (v.replaces !== undefined) req.replaces = v.replaces as string;
  return req;
}

async function toolDecide(r: Run): Promise<ToolResult> {
  const req = decideRequest(r.value);
  // manager 토큰이 필요한 동작: answer·comment·adopt·cancel, replaces가 있는 add.
  const needsToken = req.action !== "add" || req.replaces !== undefined;
  let token: string | null = null;
  if (needsToken) {
    token = r.ctx.managerToken();
    if (token === null) return fail(r, "NEEDS_USER", MSG_NO_MANAGER_TOKEN);
  }
  return fromCore(r, await r.ctx.core("mutation", (e) => e.decide(req, token)));
}

async function toolMessage(r: Run): Promise<ToolResult> {
  const dispatchId = r.value.dispatchId as string;
  const m = await r.ctx.message(dispatchId, r.value.text as string);
  if (m.code === "OK") return ok(r, { dispatchId, phase: m.phase });
  return fail(r, m.code, m.safeMessage);
}

async function toolFail(r: Run): Promise<ToolResult> {
  const taskId = r.value.taskId as string;
  const reason = r.value.reason as string;
  return fromCore(r, await r.ctx.core("mutation", (e) => e.fail(taskId, reason)));
}

async function toolIntegrate(r: Run): Promise<ToolResult> {
  const j = await r.ctx.startIntegrateJob(r.value.taskId as string);
  if (j.code === "OK") return ok(r, { jobId: j.jobId });
  return fail(r, j.code, j.safeMessage);
}

async function toolJob(r: Run): Promise<ToolResult> {
  const L = r.ledger as Ledger;
  const jobId = r.value.jobId as string;
  const job = Object.prototype.hasOwnProperty.call(L.jobs, jobId) ? L.jobs[jobId] : undefined;
  if (job === undefined) return fail(r, "INVALID", "job 없음");
  return ok(r, { job: { ...job, summary: r.ctx.safeText(job.summary) } });
}

async function toolRecoverStatus(r: Run): Promise<ToolResult> {
  const report = await r.ctx.reconcile();
  const cleanup = await r.ctx.core("read", (e) => e.cleanupDryRun());
  if (cleanup.code !== "OK") return fromCore(r, cleanup);
  return ok(r, {
    report,
    cleanup: cleanup.json,
    guide: "UNKNOWN 배정은 Paseo에서 에이전트를 확인한 뒤 ab_message로 다시 보내거나 ab_abandon으로 버린다. "
      + "Core 작업 정리는 ab_fail 또는 사용자의 터미널 sched recover로 한다. 이 도구는 Core 상태를 바꾸지 않는다",
  });
}

async function toolAbandon(r: Run): Promise<ToolResult> {
  const L = r.ledger as Ledger;
  const dispatchId = r.value.dispatchId as string;
  const b = Object.prototype.hasOwnProperty.call(L.dispatches, dispatchId) ? L.dispatches[dispatchId] : undefined;
  if (b === undefined) return fail(r, "INVALID", "dispatch 없음");
  if (b.phase !== "UNKNOWN" && b.phase !== "ATTENTION") return fail(r, "REFUSED", `이 단계(${b.phase})에서는 버릴 수 없다`);
  const nb = await r.ctx.setPhase(dispatchId, "ABANDONED", r.value.reason as string);
  return ok(r, { dispatchId, phase: nb.phase });
}

// ---------------------------------------------------------------- 구현자·검증자 도구

const BRIEF_KEYS = ["id", "title", "state", "profile", "risk", "paths", "forbid", "deps", "criteria",
  "branch", "worktree", "head", "retries", "reason", "notes", "preview"] as const;

async function toolTask(r: Run): Promise<ToolResult> {
  const b = r.binding as Binding;
  const status = await r.ctx.core("read", (e) => e.status());
  if (status.code !== "OK") return fromCore(r, status);
  const s = obj(status.json) ?? {};
  const full = (Array.isArray(s.tasks) ? s.tasks : []).map(obj).find((t) => t !== null && t.id === b.taskId) ?? null;
  let task: Record<string, unknown> | null = null;
  let handoff: unknown = null;
  if (full !== null) {
    task = {};
    for (const k of BRIEF_KEYS) if (k in full) task[k] = full[k];
    const h = obj(full.handoff);
    if (h !== null && typeof h.version === "number" && h.version > 0) {
      const shown = await r.ctx.core("read", (e) => e.handoffShow(b.taskId));
      if (shown.code !== "OK") return fromCore(r, shown);
      handoff = shown.json;
    }
  }
  let verifyJob: { code: ResultCode | null; summary: string } | null = null;
  if (b.role === "verifier") {
    const L = r.ledger as Ledger;
    const done = Object.values(L.jobs)
      .filter((j) => j.kind === "verify" && j.taskId === b.taskId && j.sha === b.expectedSha && j.state === "done")
      .sort((p, q) => ((p.endedAt ?? p.startedAt) < (q.endedAt ?? q.startedAt) ? 1 : -1));
    if (done.length > 0) verifyJob = { code: done[0].code, summary: r.ctx.safeText(done[0].summary) };
  }
  return ok(r, { task, handoff, verifyJob });
}

async function toolSync(r: Run): Promise<ToolResult> {
  const b = r.binding as Binding;
  const wt = b.worktree as string;
  return fromCore(r, await r.ctx.core("mutation", (e) => e.sync(b.taskId, wt)));
}

async function toolSubmit(r: Run): Promise<ToolResult> {
  const b = r.binding as Binding;
  const wt = b.worktree as string;
  const c = await r.ctx.core("mutation", (e) => e.submit(b.taskId, wt));
  if (c.code !== "OK") return fromCore(r, c);
  const j = obj(c.json) ?? {};
  const head = j.head;
  if (typeof head !== "string" || !/^[0-9a-f]{40}$/.test(head)) {
    return fail(r, "ENVIRONMENT", "제출 결과에 head(SHA)가 없다. ab_task로 상태를 확인한다");
  }
  const state = j.state ?? null;
  // 제출은 이미 Core에 기록됐다. job을 못 시작해도 결과는 OK이고 사유를 safeMessage에 싣는다.
  const job = await r.ctx.startVerifyJob(b.dispatchId, head);
  if (job.code === "OK") return ok(r, { state, head, jobId: job.jobId });
  return ok(r, { state, head, jobId: null }, `제출은 기록됐지만 전체 테스트 job을 시작하지 못했다(${job.code}): ${job.safeMessage}`);
}

async function toolHandoff(r: Run): Promise<ToolResult> {
  const b = r.binding as Binding;
  const file = join(r.ctx.tmpDir, `handoff-${b.dispatchId}-${randomBytes(4).toString("hex")}.md`);
  try {
    writeFileSync(file, r.value.text as string, { encoding: "utf8" });
    return fromCore(r, await r.ctx.core("mutation", (e) => e.handoffWrite(b.taskId, file)));
  } finally {
    rmSync(file, { force: true });
  }
}

async function toolDiff(r: Run): Promise<ToolResult> {
  const b = r.binding as Binding;
  if (b.baseSha === null || b.expectedSha === null || b.worktree === null) {
    return fail(r, "ENVIRONMENT", "이 배정에 diff 기준(base·제출 SHA)이 없다");
  }
  const wt = b.worktree;
  const base = b.baseSha;
  const sha = b.expectedSha;
  const path = r.value.path as string | undefined;
  const d = await gitCall(() => (path === undefined ? r.ctx.git.plainDiff(wt, base, sha) : r.ctx.git.plainDiff(wt, base, sha, path)));
  if (!d.ok) return fail(r, d.code, d.message);
  return ok(r, { diff: d.value });
}

// REV2 §R2-B.7. name·sha·token은 bridge가 정한다(입력에 없다).
async function toolEvidence(r: Run): Promise<ToolResult> {
  const { ctx } = r;
  const b = r.binding as Binding;
  // 1. phase·tainted·토큰
  if ((b.phase !== "RUNNING" && b.phase !== "ATTENTION") || b.tainted) {
    return fail(r, "REFUSED", `이 단계(${b.phase}${b.tainted ? ", tainted" : ""})에서는 증거를 남길 수 없다`);
  }
  const token = ctx.verifierToken(b.dispatchId);
  if (token === null) return fail(r, "STALE", "토큰 없음: manager가 replace로 다시 배정한다");
  if (b.worktree === null || b.expectedSha === null || b.checkout === null) {
    return fail(r, "ENVIRONMENT", "이 배정에 검증 checkout 기준이 없다");
  }
  const wt = b.worktree;
  const sha = b.expectedSha;
  const base = b.checkout;
  // 2. 검토 상태(지문은 6단계에서 확인했다)
  const snap = await gitCall(() => ctx.git.snapshot(wt));
  if (!snap.ok) return fail(r, snap.code, snap.message);
  if (snap.value.head !== base.head || snap.value.statusSha256 !== base.statusSha256) {
    try {
      await ctx.git.restore(wt, sha, base.gitFingerprint);
    } catch (e) {
      if ((e as { name?: unknown } | null)?.name === "UnsafeGitError") {
        await ctx.setPhase(b.dispatchId, "ATTENTION", "checkout 변경", { tainted: true });
        return fail(r, "REFUSED", MSG_UNSAFE_GIT);
      }
      await ctx.setPhase(b.dispatchId, "ATTENTION", "복원 실패, 사용자 확인", { tainted: true });
      return fail(r, "ENVIRONMENT", "검증 checkout을 되돌리지 못했다. 사용자가 확인한다");
    }
    await ctx.setPhase(b.dispatchId, "ATTENTION", "checkout 변경", { tainted: true });
    return fail(r, "REFUSED", "검증 checkout이 바뀌어 되돌렸다. 이 배정은 증거를 남기지 않는다");
  }
  // 3. tree 일치
  const want = await gitCall(() => ctx.git.treeOf(ctx.root, sha));
  if (!want.ok) return fail(r, want.code, want.message);
  const have = await gitCall(() => ctx.git.treeOf(wt, "HEAD"));
  if (!have.ok) return fail(r, have.code, have.message);
  if (want.value !== have.value) return fail(r, "REFUSED", "tree 불일치");
  // 4. untracked 수, Core evidence
  const n = await gitCall(() => ctx.git.untrackedCount(wt));
  if (!n.ok) return fail(r, n.code, n.message);
  const verdict = r.value.verdict as "PASS" | "FAIL";
  const scope = r.value.scope as string;
  const notes = r.value.notes as string;
  const c = await ctx.core("mutation", (e) => e.evidence(b.taskId, b.assignmentName, verdict, sha, scope, notes, token));
  // 5. 결과
  if (c.code === "OK") {
    await ctx.setPhase(b.dispatchId, "FINISHED", "evidence", { note: `untracked ${n.value}` });
    return ok(r, { verdict, sha });
  }
  if (c.code === "UNKNOWN") {
    await ctx.setPhase(b.dispatchId, "UNKNOWN", "evidence 결과 불명");
    return fail(r, "UNKNOWN", c.safeMessage);
  }
  return fromCore(r, c);
}
