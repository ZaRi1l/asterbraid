// 조립(composition root): 프로젝트 컨텍스트(ProjectState), hook, 도구 실행(M2-DESIGN §5.13, REV2 §R2-A.2·§R2-A.5).
// host 패키지를 import하지 않는다(index.server.ts만). 비밀은 ProjectState.managerToken·verifierTokens(메모리)에만 있다.
import { mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createEngineClient, InvalidArg, safeText, toToolCode } from "./engine-client.ts";
import { fingerprint, plainDiff, restore, safeGit, snapshot, treeOf } from "./gitsafe.ts";
import { handleTool, MUTATING_TOOLS, TOOL_SPECS } from "./tools.ts";
import { admit, isLaunchAllowed, LAUNCH_ROWS, ROLE_PROFILES } from "./policy.ts";
import { dispatchPrompt, rolePrompt } from "./roles.ts";
import { loadRoleConfig } from "./role-config.ts";
import { isTerminal } from "./binding.ts";
import { LedgerBusy, LedgerCorrupt, LedgerTampered, ledgerWarnings, normPath, projectKeyOf, readLedger, updateLedger } from "./ledger.ts";
import { consumeAttach } from "./attach.ts";
import { argsSha, dispatch, leftoverWarnings, message } from "./dispatch.ts";
import { createMutex, flushWake, handleTurnAfter, queueWake, setPhase } from "./events.ts";
import { reconcileBody } from "./reconcile.ts";
import { prepareImplWorktree, prepareVerifyCheckout, removeVerifyCheckout } from "./worktree.ts";
import type { AttachInfo, CallerContext, CoreResult, Ledger, LiveGate, ResultCode, Role, SdkAgentRef, SdkPort, ToolResult, ToolSpec } from "../shared/contracts.ts";
import type { EngineClient, JobHandle } from "./engine-client.ts";
import type { GitPort, Mutex, PolicyPort, Runtime, TurnAfterEvent } from "./events.ts";
import type { JobStart, LedgerView, ToolContext } from "./tool-context.ts";

export interface HostHooks {
  openBefore(request: any, sdk: SdkPort | null): Promise<any | undefined>;   // throw = open 거부
  turnBefore(ev: { agent: { id: string } }): Promise<void>;
  turnAfter(ev: { agent: { id: string; metadata?: unknown }; turnId: string | null; outcome: { kind: string } }, sdk: SdkPort | null): Promise<void>;
  runTool(name: string, input: unknown, caller: CallerContext, sdk: SdkPort | null): Promise<ToolResult>;
  toolSpecs(): readonly ToolSpec[];
  dispose(): void;
}

export interface ProjectState {                   // "bridge.ts의 프로젝트 컨텍스트 하나"(원 문서 §19). export는 시험용
  projectKey: string;
  commonDir: string;
  root: string;
  attach: AttachInfo;                             // 마지막으로 읽은 ledger attach
  engine: EngineClient;                           // engineFactory({root, coreDir, python, fence: attach.fence})
  managerToken: string | null;                    // attach 소비 때만 채운다. 재시작 뒤 null
  verifierTokens: Map<string, string>;            // dispatchId → verifier 토큰
  detached: boolean;
  reconciled: boolean;                            // 이 프로세스에서 첫 reconcile을 했는가
  mutex: Mutex;                                   // FIFO, 재진입 없음
  managerBusy: boolean;
  wake: { taskId: string; dispatchId: string | null; what: string }[];
  runningJobs: Map<string, JobHandle>;
  tmpDir: string;
}

export interface BridgeDeps {
  liveGate?: LiveGate | null;
  now?: () => Date;
  engineFactory?: typeof createEngineClient;
  hostTools?: (role: Role) => unknown[];          // D-41 A. 기본 () => []
}

/** 시험용: createBridge가 만든 내부 상태를 들여다본다(비밀 값은 시험의 가짜 값뿐). */
export interface BridgeInternals { projects: Map<string, ProjectState>; lastSdk(): SdkPort | null }
const INTERNALS = new WeakMap<HostHooks, BridgeInternals>();
export function bridgeInternals(h: HostHooks): BridgeInternals | undefined {
  return INTERNALS.get(h);
}

const REFUSE_CALLER = "이 에이전트는 이 도구를 쓸 수 없다";
const UNSAFE_GIT = "UNSAFE_GIT: git 실행 설정·hook이 기준과 다르다. 사용자가 확인 뒤 ab_paseo.py attach로 기준을 다시 잡는다";

function ledgerError(e: unknown): string | null {
  if (e instanceof LedgerCorrupt) return "ledger 손상";
  if (e instanceof LedgerTampered) return "ledger가 bridge 밖에서 바뀌었다. 사용자가 확인한다";
  if (e instanceof LedgerBusy) return "ledger 잠금";
  return null;
}

function toolResult(code: ResultCode, msg: string): ToolResult {
  return { ok: code === "OK", code, data: null, currentRevision: null, operationId: null, safeMessage: code === "OK" ? "" : msg };
}

function knownSecrets(p: ProjectState): string[] {
  return [p.managerToken, ...p.verifierTokens.values()].filter((t): t is string => typeof t === "string" && t.length > 0);
}

/**
 * 응답·ledger 문자열에서 메모리에 든 토큰 값을 가린다(safeText의 모양 검사와 별개로, 값 그대로 대조).
 * 범위 밖: 토큰을 hex·base64 등으로 바꿔 되돌려 준 echo는 찾지 못한다(값 그대로의 부분 문자열만 대조).
 */
function redactKnown<T>(v: T, secrets: readonly string[]): T {
  if (secrets.length === 0) return v;
  const walk = (x: unknown): unknown => {
    if (typeof x === "string") return secrets.reduce((s, t) => s.split(t).join("[REDACTED]"), x);
    if (Array.isArray(x)) return x.map(walk);
    if (x !== null && typeof x === "object") return Object.fromEntries(Object.entries(x).map(([k, y]) => [k, walk(y)]));
    return x;
  };
  return walk(v) as T;
}

const workspaceHandles = new Map<string, any>();

/** context.paseo → SdkPort. 0.20.3 SDK 모양은 POC(tests/poc/plugin)와 같은 사용만 한다. */
export function wrapSdk(paseo: unknown): SdkPort {
  const s = paseo as any;
  return {
    async openWorkspace(p: string) {
      const ws = await s.workspaces.open(p);
      workspaceHandles.set(String(ws.id), ws);
      return { workspaceId: String(ws.id), cwd: String(ws.directory ?? ws.cwd ?? p) };
    },
    async createAgent(req) {
      const ws = workspaceHandles.get(req.workspaceId);
      if (!ws) throw new Error("workspace 핸들 없음");
      const a = await ws.agents.create({
        agentId: req.agentId, title: req.title, labels: req.labels, metadata: req.metadata,
        config: { provider: req.provider, modeId: req.modeId, options: req.options },
      });
      return { agentId: String(a.id), workspaceId: String(a.workspaceId ?? req.workspaceId), cwd: String(a.cwd ?? "") };
    },
    async send(agentId: string, text: string) {
      await s.agents.ref(agentId).send(text);
    },
    async getAgent(agentId: string): Promise<SdkAgentRef> {
      const ref = s.agents.ref(agentId);
      try {
        await ref.refresh();
      } catch (e) {
        const err = e as { code?: unknown; message?: unknown };
        if (err.code === "agent_not_found" || /not[ _]found/i.test(String(err.message))) {
          return { id: agentId, workspaceId: null, cwd: null, exists: false, archived: false };
        }
        throw e;
      }
      const cur = typeof ref.current === "function" ? ref.current() : null;
      return {
        id: agentId, workspaceId: ref.workspaceId ?? null, cwd: ref.cwd ?? null, exists: true,
        archived: Boolean(cur?.archivedAt ?? cur?.archived),
      };
    },
  };
}

export function createBridge(deps: BridgeDeps = {}): HostHooks {
  const liveGate = deps.liveGate ?? null;
  const now = deps.now ?? (() => new Date());
  const engineFactory = deps.engineFactory ?? createEngineClient;
  const hostTools = deps.hostTools ?? (() => []);
  const projects = new Map<string, ProjectState>();
  const mutexes = new Map<string, Mutex>();
  let lastSdk: SdkPort | null = null;
  const log = (m: string): void => console.error(`[asterbraid] ${m}`);

  const mutexFor = (key: string): Mutex => {
    let m = mutexes.get(key);
    if (!m) {
      m = createMutex();
      mutexes.set(key, m);
    }
    return m;
  };

  const gitPort: GitPort = {
    async revParse(cwd, args) {
      try {
        const r = await safeGit(cwd, ["rev-parse", ...args]);
        return r.exitCode === 0 ? r.stdout.toString("utf8").trim() : null;
      } catch {
        return null;
      }
    },
    fingerprint, snapshot, prepareImplWorktree, prepareVerifyCheckout, removeVerifyCheckout,
  };

  const policyPort: PolicyPort = {
    admit(root, role) {
      const r = admit(role, loadRoleConfig(root));
      return r.ok ? { ok: true, provider: r.provider, modelId: r.modelId, revision: String(r.revision) } : r;
    },
    rolePrompt,
    dispatchPrompt,
    profile: (role) => ROLE_PROFILES[role],
  };

  async function coreCall(p: ProjectState, kind: "read" | "mutation", call: (e: EngineClient) => Promise<CoreResult>) {
    let r;
    try {
      r = await call(p.engine);
    } catch (e) {
      if (e instanceof InvalidArg) return { code: "INVALID" as ResultCode, json: null, safeMessage: `입력 값: ${safeText(e.message, p.root)}` };
      throw e;
    }
    const code = toToolCode(r, kind);
    if (code === "REFUSED" && r.safeMessage.includes("실행 소유자가")) {
      p.detached = true;
      return { code: "STALE" as ResultCode, json: null, safeMessage: "소유권이 바뀌었다. 사용자가 ab_paseo.py attach를 다시 한다" };
    }
    return { code, json: r.json, safeMessage: r.safeMessage };
  }

  function runtime(p: ProjectState): Runtime {
    return {
      p, now, liveGate, sdk: () => lastSdk, git: gitPort, policy: policyPort, log,
      // binding note·wake·job 요약 등 ledger·발송 문자열: 모양 검사(safeText) 뒤 메모리의 알려진 토큰 값 대조
      safeText: (s) => redactKnown(safeText(s, p.root), knownSecrets(p)),
      core: (kind, call) => coreCall(p, kind, call),
    };
  }

  function newState(key: string, commonDir: string, attach: AttachInfo, engine: EngineClient, managerToken: string | null, prev?: ProjectState): ProjectState {
    const tmp = path.join(tmpdir(), "asterbraid-paseo", key);
    mkdirSync(tmp, { recursive: true });
    const sameEpoch = prev !== undefined && prev.attach.epoch === attach.epoch;
    return {
      projectKey: key, commonDir, root: attach.root, attach, engine, managerToken,
      verifierTokens: sameEpoch ? prev!.verifierTokens : new Map(), detached: false, reconciled: prev?.reconciled ?? false,
      mutex: mutexFor(key), managerBusy: false, wake: prev?.wake ?? [], runningJobs: prev?.runningJobs ?? new Map(), tmpDir: tmp,
    };
  }

  type Found = { kind: "ok"; p: ProjectState } | { kind: "none" } | { kind: "ledger"; message: string };

  /** REV2 §R2-A.5 projectOf(cwd). */
  async function projectOf(cwd: string): Promise<Found> {
    const commonDir = await gitPort.revParse(cwd, ["--path-format=absolute", "--git-common-dir"]);
    if (!commonDir) return { kind: "none" };
    const key = projectKeyOf(commonDir);
    const have = projects.get(key);
    if (have) return { kind: "ok", p: have };
    let l: Ledger | null;
    try {
      l = readLedger(commonDir);
    } catch (e) {
      const m = ledgerError(e);
      if (m) return { kind: "ledger", message: m };
      throw e;
    }
    if (!l?.attach) return { kind: "none" };
    const a = l.attach;
    const engine = engineFactory({ root: a.root, coreDir: a.coreDir, python: a.python, fence: a.fence });
    const p = newState(key, commonDir, a, engine, null);
    projects.set(key, p);
    return { kind: "ok", p };
  }

  /** 호출 시점 ledger의 attach로 맞춘다(다른 bridge가 다시 attach했으면 fence가 바뀐다). */
  function refreshAttach(p: ProjectState, l: Ledger | null): void {
    const a = l?.attach;
    if (!a) return;
    if (a.fence !== p.attach.fence || a.python !== p.attach.python || a.coreDir !== p.attach.coreDir) {
      p.engine = engineFactory({ root: a.root, coreDir: a.coreDir, python: a.python, fence: a.fence });
      if (a.epoch !== p.attach.epoch) {
        p.managerToken = null;
        p.verifierTokens.clear();
      }
    }
    p.attach = a;
    p.root = a.root;
  }

  function startJob(p: ProjectState, rt: Runtime, kind: "verify" | "integrate", taskId: string, sha: string | null, dispatchId: string | null, start: () => JobHandle): JobStart {
    let handle: JobHandle;
    try {
      handle = start();
    } catch (e) {
      return { code: "ENVIRONMENT", safeMessage: rt.safeText(`job을 시작하지 못했다: ${String((e as Error).message)}`) };
    }
    const at = now().toISOString();
    updateLedger(p.commonDir, p.projectKey, (l) => {
      l.jobs[handle.jobId] = { jobId: handle.jobId, kind, taskId, sha, state: "running", code: null, summary: "", startedAt: at, endedAt: null };
      if (dispatchId && l.dispatches[dispatchId]) l.dispatches[dispatchId] = { ...l.dispatches[dispatchId], verifyJobId: handle.jobId };
    });
    p.runningJobs.set(handle.jobId, handle);
    void handle.done.then(async (o) => {
      try {
        updateLedger(p.commonDir, p.projectKey, (l) => {
          const j = l.jobs[handle.jobId];
          if (j) l.jobs[handle.jobId] = { ...j, state: "done", code: o.code, summary: rt.safeText(o.summary).slice(0, 300), endedAt: now().toISOString() };
        });
      } catch (e) {
        log(`job 기록 실패: ${rt.safeText(String((e as Error).message))}`);
      }
      p.runningJobs.delete(handle.jobId);
      queueWake(p, taskId, dispatchId, kind === "verify" ? `verify ${o.code} (${String(sha).slice(0, 8)})` : `integrate ${o.code}`);
      await flushWake(rt);
    });
    return { code: "OK", jobId: handle.jobId };
  }

  /** REV2 §R2-A.2 ToolContext 구현. */
  function toolContext(p: ProjectState): ToolContext {
    const rt = runtime(p);
    let l0: Ledger | null = null;
    try {
      l0 = readLedger(p.commonDir);
    } catch {
      l0 = null;
    }
    refreshAttach(p, l0);
    const ctx: ToolContext = {
      projectKey: p.projectKey,
      root: p.root,
      attach: p.attach,
      tmpDir: p.tmpDir,
      normPath,
      safeText: rt.safeText,
      ledger(): LedgerView {
        try {
          const l = readLedger(p.commonDir);
          return l ? { state: "ok", ledger: l, warnings: [...ledgerWarnings(l), ...leftoverWarnings(l)] } :{ state: "missing", ledger: null };
        } catch (e) {
          if (e instanceof LedgerCorrupt) return { state: "corrupt", ledger: null };
          if (e instanceof LedgerTampered) return { state: "tampered", ledger: null };
          if (e instanceof LedgerBusy) return { state: "busy", ledger: null };
          throw e;
        }
      },
      isDetached: () => p.detached,
      managerToken: () => p.managerToken,
      verifierToken: (id) => p.verifierTokens.get(id) ?? null,
      core: (kind, call) => coreCall(p, kind, call),
      async gitGuard(cwd, b) {
        let fp;
        try {
          fp = await fingerprint(cwd);
        } catch {
          return { ok: false, safeMessage: `${UNSAFE_GIT} (지문 계산 실패)` };
        }
        const ok = b.kind === "root"
          ? fp.sharedSha256 === p.attach.gitBaseline && fp.worktreeEntries === 0 && (fp.keys["config.worktree"] ?? "-") === "-"
          : fp.sha256 === b.sha256;
        return ok ? { ok: true } : { ok: false, safeMessage: UNSAFE_GIT };
      },
      git: {
        snapshot, restore, treeOf, plainDiff,
        async untrackedCount(checkout) {
          const r = await safeGit(checkout, ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored=no"]);
          if (r.exitCode !== 0) throw new Error("git status 실패");
          return r.stdout.toString("utf8").split("\0").filter((x) => x.startsWith("?? ")).length;
        },
      },
      opBegin(tool, operationId, input) {
        const sha = argsSha(input);
        return updateLedger(p.commonDir, p.projectKey, (l) => {
          const rec = l.operations[operationId];
          if (!rec) {
            l.operations[operationId] = {
              tool, argsSha256: sha, at: now().toISOString(), dispatchId: null,
              result: { ok: false, code: "UNKNOWN", data: null, currentRevision: null, operationId, safeMessage: "처리 중이거나 결과를 모른다" },
            };
            return { kind: "new" as const };
          }
          return rec.tool === tool && rec.argsSha256 === sha ? { kind: "replay" as const, result: rec.result } : { kind: "conflict" as const };
        });
      },
      opFinish(operationId, result) {
        updateLedger(p.commonDir, p.projectKey, (l) => {
          const rec = l.operations[operationId];
          if (rec) l.operations[operationId] = { ...rec, result: redactKnown(result, knownSecrets(p)) };
        });
      },
      setPhase: (id, to, why, patch) => setPhase(rt, id, to, why, patch ?? {}),
      dispatch: (input) => dispatch(rt, input),
      message: (id, text) => message(rt, id, text),
      reconcile: () => reconcileBody(rt),
      async startVerifyJob(dispatchId, sha) {
        const l = readLedger(p.commonDir);
        const b = l?.dispatches[dispatchId];
        if (!l || !b || !b.worktree) return { code: "ENVIRONMENT", safeMessage: "binding 없음" };
        if (Object.values(l.jobs).some((j) => j.kind === "verify" && j.taskId === b.taskId && j.state === "running")) {
          return { code: "BUSY", safeMessage: "같은 작업의 verify job이 실행 중이다" };
        }
        return startJob(p, rt, "verify", b.taskId, sha, dispatchId, () => p.engine.startVerifyJob(b.taskId, b.worktree!, sha));
      },
      async startIntegrateJob(taskId) {
        const l = readLedger(p.commonDir);
        if (l && Object.values(l.jobs).some((j) => j.kind === "integrate" && j.state === "running")) {
          return { code: "BUSY", safeMessage: "integrate job이 실행 중이다" };
        }
        return startJob(p, rt, "integrate", taskId, null, null, () => p.engine.startIntegrateJob(taskId));
      },
    };
    return ctx;
  }

  async function firstReconcile(p: ProjectState): Promise<void> {
    if (p.reconciled) return;
    try {
      await reconcileBody(runtime(p));
    } catch (e) {
      log(`reconcile 실패: ${safeText(String((e as Error).message), p.root)}`);
    }
    p.reconciled = true;
  }

  async function runTool(name: string, input: unknown, caller: CallerContext, sdk: SdkPort | null): Promise<ToolResult> {
    if (sdk) lastSdk = sdk;
    let p: ProjectState | null = null;
    let r: ToolResult;
    try {
      const found = await projectOf(caller.cwd);
      if (found.kind === "none") return toolResult("REFUSED", REFUSE_CALLER);
      if (found.kind === "ledger") return toolResult("ENVIRONMENT", found.message);
      const proj = found.p;
      p = proj;
      if (MUTATING_TOOLS.has(name)) {
        r = await proj.mutex.run(async () => {
          await firstReconcile(proj);
          return handleTool(toolContext(proj), name, input, caller);
        });
      } else {
        if (!proj.reconciled) await proj.mutex.run(() => firstReconcile(proj));
        r = await handleTool(toolContext(proj), name, input, caller);
      }
    } catch (e) {
      const m = ledgerError(e);
      r = toolResult("ENVIRONMENT", m ?? (p ? safeText(String((e as Error)?.message ?? e), p.root) : "bridge 오류"));
    }
    let rev: number | null = null;
    if (p) {
      try {
        rev = readLedger(p.commonDir)?.integrity.revision ?? null;
      } catch {
        rev = null;
      }
      await flushWake(runtime(p)).catch(() => undefined);
    }
    const out: ToolResult = { ...r, currentRevision: rev, safeMessage: p ? safeText(r.safeMessage, p.root) : r.safeMessage };
    return p ? redactKnown(out, knownSecrets(p)) : out;
  }

  async function openBefore(request: any, sdk: SdkPort | null): Promise<any | undefined> {
    if (sdk) lastSdk = sdk;
    if (request?.purpose !== "interactive") return undefined;
    if (request?.labels?.asterbraid_attach !== undefined) {
      return consumeAttach({
        now, git: gitPort,
        engineFactory: (t) => engineFactory(t),
        isLaunchAllowed: (role) => isLaunchAllowed(LAUNCH_ROWS, role),
        rolePrompt, hostTools,
        withMutex: (key, fn) => mutexFor(key).run(fn),
        register: (a) => {
          const p = newState(a.projectKey, a.commonDir, a.attach, a.engine, a.managerToken, projects.get(a.projectKey));
          projects.set(a.projectKey, p);
        },
      }, request);
    }
    const dispatchLabel = request?.labels?.asterbraid_dispatch;
    const commonDir = await gitPort.revParse(String(request?.cwd ?? ""), ["--path-format=absolute", "--git-common-dir"]);
    if (!commonDir) {
      if (dispatchLabel !== undefined) throw new Error("asterbraid: ledger를 읽지 못했다");
      return undefined;
    }
    let l: Ledger | null;
    try {
      l = readLedger(commonDir);
    } catch {
      if (dispatchLabel !== undefined) throw new Error("asterbraid: ledger를 읽지 못했다");
      return undefined;
    }
    if (!l?.attach) return undefined;
    const agentId = String(request?.agentId ?? "");
    let role: Role | null = null;
    if (agentId === l.attach.managerAgentId && normPath(String(request.cwd)) === normPath(l.attach.root)) role = "manager";
    else {
      const b = Object.values(l.dispatches).find((x) => x.agentId === agentId && !isTerminal(x.phase));
      if (b) role = b.role;
    }
    if (!role) return undefined;
    const rp = rolePrompt(l.attach.root, role);
    if (!rp.ok) return undefined;
    return {
      ...request,
      tools: [...(Array.isArray(request.tools) ? request.tools : []), ...hostTools(role)],
      appendSystemPrompt: [...(Array.isArray(request.appendSystemPrompt) ? request.appendSystemPrompt : []), ...rp.parts],
    };
  }

  async function projectOfAgent(ev: { agent: { id: string } }, sdk: SdkPort | null): Promise<ProjectState | null> {
    const byCwd = async (cwd: unknown): Promise<ProjectState | null> => {
      if (typeof cwd !== "string" || cwd === "") return null;
      const f = await projectOf(cwd).catch(() => ({ kind: "none" as const }));
      return f.kind === "ok" ? f.p : null;
    };
    const direct = await byCwd((ev.agent as { cwd?: unknown }).cwd);
    if (direct) return direct;
    for (const p of projects.values()) {
      if (p.attach.managerAgentId === ev.agent.id) return p;
      try {
        const l = readLedger(p.commonDir);
        if (l && Object.values(l.dispatches).some((b) => b.agentId === ev.agent.id)) return p;
      } catch {
        // 다음 프로젝트
      }
    }
    // 재시작 직후처럼 메모리에 프로젝트가 없으면 agent.id로 SDK에서 cwd를 읽어 찾는다(읽기만).
    if (!sdk) return null;
    try {
      return await byCwd((await sdk.getAgent(ev.agent.id)).cwd);
    } catch {
      return null;
    }
  }

  async function turnBefore(ev: { agent: { id: string } }): Promise<void> {
    for (const p of projects.values()) if (p.attach.managerAgentId === ev.agent.id) p.managerBusy = true;
  }

  async function turnAfter(ev: TurnAfterEvent, sdk: SdkPort | null): Promise<void> {
    if (sdk) lastSdk = sdk;
    try {
      const p = await projectOfAgent(ev, sdk);
      if (!p) return;
      const rt = runtime(p);
      const kind = await p.mutex.run(async () => {
        await firstReconcile(p);
        const k = await handleTurnAfter(rt, ev);
        if (k === "reconcile") await reconcileBody(rt);
        return k;
      });
      if (kind === "manager") p.managerBusy = false;
      await flushWake(rt);
    } catch (e) {
      log(`turn.after 처리 실패: ${String((e as Error)?.name ?? "Error")}`);
    }
  }

  const hooks: HostHooks = {
    openBefore,
    turnBefore,
    turnAfter,
    runTool,
    toolSpecs: () => TOOL_SPECS,
    dispose() {
      projects.clear();
      mutexes.clear();
      lastSdk = null;
    },
  };
  INTERNALS.set(hooks, { projects, lastSdk: () => lastSdk });
  return hooks;
}
