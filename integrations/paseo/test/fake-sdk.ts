// 시험용 가짜: SdkPort(fake-sdk), EngineClient(가짜 Core), git·정책 포트, Runtime 조립.
// 실제 Paseo·claude·Core를 띄우지 않는다. 비밀은 가짜 값만 쓴다.
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createMutex } from "../server/events.ts";
import { projectKeyOf, updateLedger } from "../server/ledger.ts";
import type { GitPort, PolicyPort, Runtime } from "../server/events.ts";
import type { ProjectState } from "../server/bridge.ts";
import type { AttachInfo, Binding, CoreResult, LiveGate, ResultCode, SdkAgentRef, SdkPort } from "../shared/contracts.ts";

export type Call = { fn: string; args: unknown[] };

export class FakeSdk implements SdkPort {
  calls: Call[] = [];
  agents = new Map<string, SdkAgentRef>();
  /** create 시점에 부르는 hook(DI-2: ledger 확인 등). */
  onCreate: ((req: Parameters<SdkPort["createAgent"]>[0]) => void | Promise<void>) | null = null;
  createError: Error | null = null;
  sendError: Error | null = null;
  getError: Error | null = null;
  /** send가 resolve되기 전에 기다릴 약속(BR-10). */
  sendGate: Promise<void> | null = null;

  async openWorkspace(path: string): Promise<{ workspaceId: string; cwd: string }> {
    this.calls.push({ fn: "openWorkspace", args: [path] });
    return { workspaceId: `ws:${path}`, cwd: path };
  }
  async createAgent(req: Parameters<SdkPort["createAgent"]>[0]): Promise<{ agentId: string; workspaceId: string; cwd: string }> {
    this.calls.push({ fn: "createAgent", args: [req] });
    if (this.onCreate) await this.onCreate(req);
    if (this.createError) throw this.createError;
    if (this.agents.has(req.agentId)) throw Object.assign(new Error("agent_id_conflict"), { code: "agent_id_conflict" });
    const cwd = req.workspaceId.replace(/^ws:/, "");
    this.agents.set(req.agentId, { id: req.agentId, workspaceId: req.workspaceId, cwd, exists: true, archived: false });
    return { agentId: req.agentId, workspaceId: req.workspaceId, cwd };
  }
  async send(agentId: string, text: string): Promise<void> {
    this.calls.push({ fn: "send", args: [agentId, text] });
    if (this.sendGate) await this.sendGate;
    if (this.sendError) throw this.sendError;
  }
  async getAgent(agentId: string): Promise<SdkAgentRef> {
    this.calls.push({ fn: "getAgent", args: [agentId] });
    if (this.getError) throw this.getError;
    return this.agents.get(agentId) ?? { id: agentId, workspaceId: null, cwd: null, exists: false, archived: false };
  }
  count(fn: string): number {
    return this.calls.filter((c) => c.fn === fn).length;
  }
}

export function core(code: CoreResult["code"], json: unknown = null, safeMessage = ""): CoreResult {
  return { code, exitCode: code === "OK" ? 0 : 2, json, stdout: json === null ? "" : JSON.stringify(json), safeMessage, durationMs: 1 };
}

/** 가짜 Core. 메서드마다 응답 함수를 바꿀 수 있고 호출을 기록한다. */
export class FakeEngine {
  calls: Call[] = [];
  target: { root: string; coreDir: string; python: string; fence: string };
  tasks: Record<string, unknown>[] = [];
  statusResult: (() => CoreResult) | null = null;
  owner: Record<string, unknown> = { kind: "paseo", epoch: 1, fence: "paseo:1" };
  ownerDelay = 0;
  replies: Record<string, (...args: unknown[]) => CoreResult> = {};
  constructor(target: { root: string; coreDir: string; python: string; fence: string }) {
    this.target = target;
  }
  private rec(fn: string, args: unknown[]): CoreResult | null {
    this.calls.push({ fn, args });
    const r = this.replies[fn];
    return r ? r(...args) : null;
  }
  async status(): Promise<CoreResult> {
    const r = this.rec("status", []);
    if (r) return r;
    return this.statusResult ? this.statusResult() : core("OK", { tasks: this.tasks });
  }
  async ownerStatus(): Promise<CoreResult> {
    this.calls.push({ fn: "ownerStatus", args: [] });
    if (this.ownerDelay) await new Promise((r) => setTimeout(r, this.ownerDelay));
    return core("OK", this.owner);
  }
  async next(pool: string): Promise<CoreResult> { return this.rec("next", [pool]) ?? core("OK", {}); }
  async handoffShow(id: string): Promise<CoreResult> { return this.rec("handoffShow", [id]) ?? core("OK", { text: "인계" }); }
  async cleanupDryRun(): Promise<CoreResult> { return this.rec("cleanupDryRun", []) ?? core("OK", {}); }
  async load(f: string): Promise<CoreResult> { return this.rec("load", [f]) ?? core("OK", {}); }
  async start(...a: unknown[]): Promise<CoreResult> { return this.rec("start", a) ?? core("OK", {}); }
  async submit(...a: unknown[]): Promise<CoreResult> { return this.rec("submit", a) ?? core("OK", {}); }
  async sync(...a: unknown[]): Promise<CoreResult> { return this.rec("sync", a) ?? core("OK", {}); }
  async evidence(...a: unknown[]): Promise<CoreResult> { return this.rec("evidence", a) ?? core("OK", {}); }
  async fail(...a: unknown[]): Promise<CoreResult> { return this.rec("fail", a) ?? core("OK", {}); }
  async decide(...a: unknown[]): Promise<CoreResult> { return this.rec("decide", a) ?? core("OK", {}); }
  async handoffWrite(...a: unknown[]): Promise<CoreResult> { return this.rec("handoffWrite", a) ?? core("OK", {}); }
  startVerifyJob(...a: unknown[]): { jobId: string; done: Promise<never> } {
    this.calls.push({ fn: "startVerifyJob", args: a });
    return { jobId: "00000000-0000-4000-8000-000000000001", done: new Promise<never>(() => undefined) };
  }
  startIntegrateJob(...a: unknown[]): { jobId: string; done: Promise<never> } {
    this.calls.push({ fn: "startIntegrateJob", args: a });
    return { jobId: "00000000-0000-4000-8000-000000000002", done: new Promise<never>(() => undefined) };
  }
  count(fn: string): number {
    return this.calls.filter((c) => c.fn === fn).length;
  }
  /** Core 상태를 바꾸는 호출 수(RE-5·EV-4). */
  mutations(): number {
    return this.calls.filter((c) => ["load", "start", "submit", "sync", "evidence", "fail", "decide", "handoffWrite", "startVerifyJob", "startIntegrateJob"].includes(c.fn)).length;
  }
}

export const SHARED = "s".repeat(64);

export function fakeGit(over: Partial<GitPort> = {}): GitPort & { calls: Call[] } {
  const calls: Call[] = [];
  const g: GitPort & { calls: Call[] } = {
    calls,
    async revParse(cwd, args) { calls.push({ fn: "revParse", args: [cwd, args] }); return null; },
    async fingerprint(cwd) {
      calls.push({ fn: "fingerprint", args: [cwd] });
      return { sha256: `fp:${SHARED}`, sharedSha256: SHARED, worktreeSha256: "w", worktreeEntries: 0, keys: { "config.worktree": "-" } };
    },
    async snapshot(checkout) { calls.push({ fn: "snapshot", args: [checkout] }); return { head: "h", statusSha256: "s", gitFingerprint: "f" }; },
    async prepareImplWorktree(root, taskId) {
      calls.push({ fn: "prepareImplWorktree", args: [root, taskId] });
      return { worktree: join(root, ".claude", "worktrees", `ab-${taskId}`), branch: `ab/${taskId}` };
    },
    async prepareVerifyCheckout(root, taskId, dispatchId) {
      calls.push({ fn: "prepareVerifyCheckout", args: [root, taskId, dispatchId] });
      return { worktree: join(root, ".claude", "worktrees", `ab-${taskId}-v-${dispatchId.slice(0, 8)}`) };
    },
    async removeVerifyCheckout(root, wt) { calls.push({ fn: "removeVerifyCheckout", args: [root, wt] }); return "removed"; },
  };
  return Object.assign(g, over);
}

export function fakePolicy(over: Partial<PolicyPort> = {}): PolicyPort {
  return {
    admit: () => ({ ok: true, provider: "claude/m-impl", modelId: "m-impl", revision: "r".repeat(64) }),
    rolePrompt: (_root, role) => ({ ok: true, parts: [`${role} 본문`, `${role} overlay`] }),
    dispatchPrompt: (i) => `${String(i.start.marker ?? "")}\n## 작업\n${String(i.task.id)}\n${i.handoffText ?? ""}\n${String(i.task.reason ?? "")}`,
    profile: (role) => (role === "implementer" ? { modeId: "acceptEdits", options: { disallowedTools: ["WebSearch", "WebFetch"] } } : { modeId: "default", options: {} }),
    ...over,
  };
}

export class RecordingGate implements LiveGate {
  log: string[] = [];
  throwOn: string | null = null;
  faults: string[] = [];
  private order: string[];
  constructor(order: string[] = []) {
    this.order = order;
  }
  async beforeSend(info: { kind: string; agentId: string }): Promise<void> {
    this.log.push(info.kind);
    this.order.push(`gate:${info.kind}`);
    if (this.throwOn === info.kind) throw new Error("budget exhausted");
  }
  fault(point: "dispatch.after_start" | "dispatch.after_create"): boolean {
    return this.faults.includes(point);
  }
}

export interface Fixture {
  base: string;
  root: string;
  commonDir: string;
  rt: Runtime;
  p: ProjectState;
  engine: FakeEngine;
  sdk: FakeSdk;
  git: ReturnType<typeof fakeGit>;
  logs: string[];
  cleanup(): void;
}

export function makeAttach(root: string, commonDir: string, epoch = 1, manager = "mgr-agent"): AttachInfo {
  return {
    epoch, fence: `paseo:${epoch}`, attachedAt: "2026-12-10T00:00:00.000Z", managerAgentId: manager, root, commonDir,
    coreDir: join(root, ".claude", "hooks"), python: process.execPath, gitBaseline: SHARED,
  };
}

/** 임시 폴더에 ledger를 둔 프로젝트와 Runtime. 실제 git 저장소는 만들지 않는다. */
export function makeFixture(opts: { epoch?: number; withLedger?: boolean } = {}): Fixture {
  const base = mkdtempSync(join(tmpdir(), "ab-dispatch-"));
  const root = join(base, "저장소 root");
  const commonDir = join(root, ".git");
  mkdirSync(commonDir, { recursive: true });
  const epoch = opts.epoch ?? 1;
  const attach = makeAttach(root, commonDir, epoch);
  const engine = new FakeEngine({ root, coreDir: attach.coreDir, python: attach.python, fence: attach.fence });
  const sdk = new FakeSdk();
  const git = fakeGit();
  const logs: string[] = [];
  const projectKey = projectKeyOf(commonDir);
  const p: ProjectState = {
    projectKey, commonDir, root, attach, engine: engine as unknown as ProjectState["engine"], managerToken: "fake-manager-token",
    verifierTokens: new Map(), detached: false, reconciled: false, mutex: createMutex(), managerBusy: false, wake: [],
    runningJobs: new Map(), tmpDir: join(base, "tmp"),
  };
  if (opts.withLedger !== false) updateLedger(commonDir, projectKey, (l) => { l.attach = attach; });
  let t = Date.parse("2026-12-10T00:00:00Z");
  const rt: Runtime = {
    p, now: () => new Date((t += 1000)), liveGate: null, sdk: () => sdk, git, policy: fakePolicy(),
    safeText: (s) => s.slice(0, 1000), log: (m) => logs.push(m),
    // 가짜 변환: RUNNER toToolCode 표(원 문서 §5.2.6)와 같은 규칙만 흉내 낸다.
    async core(kind, call) {
      const r = await call(engine as unknown as Parameters<typeof call>[0]);
      const map: Record<string, ResultCode> = { OK: "OK", REFUSED: "REFUSED", BUSY: "BUSY", NEEDS_USER: "NEEDS_USER", SPAWN_FAILED: "ENVIRONMENT" };
      const code = map[r.code] ?? (kind === "read" ? "ENVIRONMENT" : "UNKNOWN");
      return { code, json: r.json, safeMessage: r.safeMessage };
    },
  };
  return { base, root, commonDir, rt, p, engine, sdk, git, logs, cleanup: () => rmSync(base, { recursive: true, force: true }) };
}

/** ledger에 binding을 직접 넣는다(시험 준비). */
export function putBinding(f: Fixture, b: Partial<Binding> & { dispatchId: string }): Binding {
  const full: Binding = {
    operationId: "op-00000001", ownerEpoch: f.p.attach.epoch, taskId: "T1", role: "implementer", pool: "implement", taskAttempt: 1,
    assignmentName: "pi-T1-aaaaaaaa", marker: "m", baseSha: null, expectedSha: null, worktree: join(f.root, ".claude", "worktrees", "ab-T1"),
    branch: "ab/T1", providerId: "claude", modelId: "m", configRevision: "c", agentId: `agent-${b.dispatchId}`, workspaceId: "ws", lastTurnId: null,
    phase: "RUNNING", history: [{ at: "t", from: null, to: "INTENT", why: "" }], verifyJobId: null, gitBaseline: null, checkout: null,
    tainted: false, note: "", createdAt: "t", updatedAt: "t", ...b,
  };
  updateLedger(f.commonDir, f.p.projectKey, (l) => { l.dispatches[full.dispatchId] = full; });
  return full;
}
