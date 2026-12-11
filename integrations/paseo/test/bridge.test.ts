// bridge 조립·live gate 인수 테스트(M2-DESIGN §16 LG-*, BR-*, REV2 §R2-H BR-5~BR-12).
// 실제 git 임시 저장소(개발 저장소 밖)와 가짜 Core(FakeEngine) 또는 가짜 Core 스크립트(runner-fixtures/fake_core.py)를 쓴다.
// Paseo·claude·실제 Core를 띄우지 않는다(BR-3은 별도 파일 없이 아래 조립 시험에서 복사한 제품 Core를 쓴다). 비밀은 가짜 값만.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { copyFileSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { bridgeInternals, createBridge } from "../server/bridge.ts";
import { newBinding } from "../server/binding.ts";
import { fingerprint } from "../server/gitsafe.ts";
import { journalPath, LedgerTampered, ledgerPaths, projectKeyOf, readLedger, updateLedger } from "../server/ledger.ts";
import { core, FakeEngine, FakeSdk, makeAttach, RecordingGate } from "./fake-sdk.ts";
import type { BridgeDeps, HostHooks, ProjectState } from "../server/bridge.ts";
import type { Binding, CallerContext, ToolResult } from "../shared/contracts.ts";

const LIVE_GATE_TEXT = 'import type { LiveGate } from "../shared/contracts.ts";\nexport const LIVE_GATE: LiveGate | null = null;\n';

/** REV2 §R2-C: 바이트에서 CRLF만 LF로 바꾼 뒤 원문과 바이트 비교(BOM·끝 줄바꿈 누락 등은 다름). */
function sameAsLiveGateText(bytes: Buffer): boolean {
  const lf = Buffer.from(bytes.toString("latin1").replace(/\r\n/g, "\n"), "latin1");
  return lf.equals(Buffer.from(LIVE_GATE_TEXT, "utf8"));
}

test("LG-1 저장소 live-gate.ts 바이트가 §5.12 원문과 같다(CRLF → LF 뒤 비교) / CRLF 사본 PASS / BOM 사본 FAIL", () => {
  // 이 저장소는 core.autocrlf=true라 새 checkout(verifier·integrate worktree)에서 줄 끝이 CRLF가 된다.
  assert.ok(sameAsLiveGateText(readFileSync(resolve(import.meta.dirname, "..", "server", "live-gate.ts"))));
  assert.ok(sameAsLiveGateText(Buffer.from(LIVE_GATE_TEXT.replace(/\n/g, "\r\n"), "utf8")));
  assert.ok(!sameAsLiveGateText(Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), Buffer.from(LIVE_GATE_TEXT, "utf8")])));
  assert.ok(!sameAsLiveGateText(Buffer.from(LIVE_GATE_TEXT.trimEnd(), "utf8")));
});

// ---------------------------------------------------------------- 공통 도구

const ROLE_MD = (role: string): string => `---\nname: ${role}\ndescription: 시험용\n---\n${role} 본문\n`;
const MGR = "mgr-agent";
const OP1 = "op-br-0001";
const OP2 = "op-br-0002";

function git(cwd: string, ...args: string[]): string {
  const r = spawnSync("git", args, { cwd, encoding: "utf8", windowsHide: true });
  if (r.status !== 0) throw new Error(`git ${args.join(" ")}: ${r.stderr}`);
  return r.stdout.trim();
}

function initRepo(root: string): void {
  mkdirSync(root, { recursive: true });
  git(root, "init", "-q", "-b", "main");
  git(root, "config", "user.email", "test@example.com");
  git(root, "config", "user.name", "test");
  git(root, "config", "core.autocrlf", "false");
}

function sleep(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}

async function within<T>(p: Promise<T>, ms: number, what: string): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const t = new Promise<never>((_, rej) => { timer = setTimeout(() => rej(new Error(`시간 초과: ${what}`)), ms); });
  try {
    return await Promise.race([p, t]);
  } finally {
    clearTimeout(timer);
  }
}

interface BF {
  base: string;
  root: string;
  commonDir: string;
  key: string;
  head: string;
  engine: FakeEngine;
  sdk: FakeSdk;
  h: HostHooks;
  mgr: CallerContext;
  state(): ProjectState;
  put(b: Partial<Binding> & { dispatchId: string }): Binding;
  cleanup(): void;
}

/** 실제 git 저장소 + ledger attach + 가짜 Core로 만든 bridge. engine을 주지 않으면 FakeEngine. */
async function bridgeFixture(o: { gate?: RecordingGate | null; coreScripts?: boolean } = {}): Promise<BF> {
  const base = mkdtempSync(join(tmpdir(), "ab-bridge-"));
  const root = join(base, "저장소 root");
  initRepo(root);
  mkdirSync(join(root, ".claude", "agents"), { recursive: true });
  for (const r of ["manager", "implementer", "verifier"]) writeFileSync(join(root, ".claude", "agents", `${r}.md`), ROLE_MD(r), "utf8");
  mkdirSync(join(root, ".asterbraid"), { recursive: true });
  writeFileSync(join(root, ".asterbraid", "paseo.json"), JSON.stringify({
    schemaVersion: 1, roles: { implementer: { provider: "claude", model: "m-impl" }, verifier: { provider: "claude", model: "m-ver" } },
  }), "utf8");
  writeFileSync(join(root, ".gitignore"), ".claude/worktrees/\n", "utf8");
  writeFileSync(join(root, "README.md"), "시험\n", "utf8");
  if (o.coreScripts) {
    mkdirSync(join(root, ".claude", "hooks"), { recursive: true });
    const src = resolve(import.meta.dirname, "runner-fixtures", "fake_core.py");
    for (const n of ["sched.py", "verify.py", "integrate.py"]) copyFileSync(src, join(root, ".claude", "hooks", n));
    writeFileSync(join(root, ".gitignore"), ".claude/worktrees/\ncalls.jsonl\nfake-core.json\npids-*.json\n", "utf8");
  }
  git(root, "add", "-A");
  git(root, "commit", "-qm", "init");
  const head = git(root, "rev-parse", "HEAD");
  const commonDir = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir");
  const key = projectKeyOf(commonDir);
  const fp = await fingerprint(root);
  const python = process.env.ASTERBRAID_TEST_PYTHON && o.coreScripts ? process.env.ASTERBRAID_TEST_PYTHON : process.execPath;
  const attach = { ...makeAttach(root, commonDir, 1, MGR), gitBaseline: fp.sharedSha256, python };
  updateLedger(commonDir, key, (l) => { l.attach = attach; });
  const engine = new FakeEngine({ root, coreDir: attach.coreDir, python: attach.python, fence: attach.fence });
  const sdk = new FakeSdk();
  const deps: BridgeDeps = {
    liveGate: o.gate ?? null,
    hostTools: (role) => [`tool:${role}`],
    engineFactory: (() => engine as unknown as ProjectState["engine"]) as unknown as BridgeDeps["engineFactory"],
  };
  const h = createBridge(deps);
  const put = (b: Partial<Binding> & { dispatchId: string }): Binding => {
    const full: Binding = {
      ...newBinding({
        dispatchId: b.dispatchId, operationId: "op-put-0001", ownerEpoch: 1, taskId: "A", role: "implementer",
        assignmentName: `pi-A-${b.dispatchId.slice(0, 8)}`, modelId: "m-impl", configRevision: "c", agentId: `agent-${b.dispatchId}`, now: new Date(),
      }),
      phase: "RUNNING", worktree: join(root, ".claude", "worktrees", "ab-A"), branch: "ab/A", ...b,
    };
    updateLedger(commonDir, key, (l) => { l.dispatches[full.dispatchId] = full; });
    return full;
  };
  return {
    base, root, commonDir, key, head, engine, sdk, h, put,
    mgr: { agentId: MGR, cwd: root, workspaceId: null },
    state: () => bridgeInternals(h)!.projects.get(key)!,
    cleanup: () => {
      h.dispose();
      rmSync(base, { recursive: true, force: true });
    },
  };
}

function failInput(op: string, taskId = "A"): Record<string, unknown> {
  return { operationId: op, taskId, reason: "시험 사유" };
}

// ---------------------------------------------------------------- BR-1·BR-2·LG-2

test("BR-1 purpose history open → undefined(도구 없음)", async () => {
  const f = await bridgeFixture();
  try {
    const r = await f.h.openBefore({ agentId: MGR, cwd: f.root, purpose: "history", labels: {}, tools: [] }, f.sdk);
    assert.equal(r, undefined);
  } finally {
    f.cleanup();
  }
});

test("BR-2 바인딩 없는 에이전트 open → undefined / 현재 manager는 도구·역할 지침 주입(대조)", async () => {
  const f = await bridgeFixture();
  try {
    assert.equal(await f.h.openBefore({ agentId: "stranger", cwd: f.root, purpose: "interactive", labels: {}, tools: [] }, f.sdk), undefined);
    const other = join(f.base, "다른 저장소");
    initRepo(other);
    assert.equal(await f.h.openBefore({ agentId: MGR, cwd: other, purpose: "interactive", labels: {}, tools: [] }, f.sdk), undefined);
    const m = await f.h.openBefore({ agentId: MGR, cwd: f.root, purpose: "interactive", labels: {}, tools: ["host"], appendSystemPrompt: [] }, f.sdk);
    assert.deepEqual(m.tools, ["host", "tool:manager"]);
    assert.ok(m.appendSystemPrompt.some((s: string) => s.includes("manager 본문")));
  } finally {
    f.cleanup();
  }
});

test("LG-2 createBridge({liveGate: null}): dispatch가 gate 없이 끝난다(fault·beforeSend 없음) / gate를 주면 beforeSend dispatch 1회", async () => {
  for (const gate of [null, new RecordingGate()]) {
    const f = await bridgeFixture({ gate });
    try {
      f.engine.tasks = [{ id: "A", state: "READY", base: f.head }];
      f.engine.replies.start = () => core("OK", { attempt: 1, marker: "[m]" });
      const r = await f.h.runTool("ab_dispatch", { operationId: OP1, taskId: "A", pool: "implement" }, f.mgr, f.sdk);
      assert.equal(r.code, "OK", r.safeMessage);
      assert.equal(f.sdk.count("send"), 1);
      if (gate) assert.deepEqual(gate.log, ["dispatch"]);
    } finally {
      f.cleanup();
    }
  }
});

// ---------------------------------------------------------------- BR-5·BR-9·비밀 가림

test("BR-5 runTool: 모르는 도구 INVALID / attach 안 된 저장소 REFUSED / handleTool 안 LedgerTampered ENVIRONMENT, host로 throw 없음", async () => {
  const f = await bridgeFixture();
  try {
    const r1 = await f.h.runTool("ab_nope", {}, f.mgr, f.sdk);
    assert.equal(r1.code, "INVALID");
    const other = join(f.base, "attach 없는 저장소");
    initRepo(other);
    const r2 = await f.h.runTool("ab_status", {}, { agentId: MGR, cwd: other, workspaceId: null }, f.sdk);
    assert.equal(r2.code, "REFUSED");
    const r2b = await f.h.runTool("ab_status", {}, { agentId: MGR, cwd: join(f.base, "없는 폴더"), workspaceId: null }, f.sdk);
    assert.equal(r2b.code, "REFUSED");
    // ToolContext(Core 호출)가 LedgerTampered를 던짐 → handleTool은 그대로 올리고 runTool이 ENVIRONMENT로 바꾼다.
    f.engine.fail = async () => { throw new LedgerTampered("ledger가 bridge 밖에서 바뀌었다(본문 해시)"); };
    const r3 = await f.h.runTool("ab_fail", failInput(OP1), f.mgr, f.sdk);
    assert.equal(r3.code, "ENVIRONMENT");
    assert.match(r3.safeMessage, /bridge 밖에서 바뀌었다/);
    // ledger 파일 자체를 바깥에서 고침 → ctx.ledger()가 tampered 상태 → ENVIRONMENT
    const { file } = ledgerPaths(f.commonDir);
    const j = JSON.parse(readFileSync(file, "utf8"));
    j.events = ["바깥 수정"];
    writeFileSync(file, JSON.stringify(j), "utf8");
    const r4 = await f.h.runTool("ab_fail", failInput(OP2), f.mgr, f.sdk);
    assert.equal(r4.code, "ENVIRONMENT");
    assert.equal(r4.currentRevision, null);
  } finally {
    f.cleanup();
  }
});

test("BR-9 결과의 currentRevision == 호출 뒤 ledger revision(읽기·변경 도구)", async () => {
  const f = await bridgeFixture();
  try {
    const a = await f.h.runTool("ab_status", {}, f.mgr, f.sdk);
    assert.equal(a.code, "OK", a.safeMessage);
    assert.equal(a.currentRevision, readLedger(f.commonDir)!.integrity.revision);
    const b = await f.h.runTool("ab_fail", failInput(OP1), f.mgr, f.sdk);
    assert.equal(b.code, "OK", b.safeMessage);
    const rev = readLedger(f.commonDir)!.integrity.revision;
    assert.equal(b.currentRevision, rev);
    assert.ok(rev > (a.currentRevision as number), "operation 기록으로 revision이 올랐다");
  } finally {
    f.cleanup();
  }
});

test("BR-5s 토큰이 든 예외 메시지·Core 출력이 도구 응답(safeMessage·data)과 ledger(operation 결과·note)에 나가지 않는다", async () => {
  const f = await bridgeFixture();
  const MTOK = "fake-mgr-token-zz9";
  const VTOK = "fake-ver-token-qq7";
  const LONG = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_long";
  try {
    assert.equal((await f.h.runTool("ab_status", {}, f.mgr, f.sdk)).code, "OK");
    f.state().managerToken = MTOK;
    f.state().verifierTokens.set("d-1", VTOK);
    // 1. ctx(Core 호출)가 토큰·경로를 담은 예외를 던짐 → handleTool은 전파, runTool이 ENVIRONMENT로 바꾸고 가린다
    f.engine.fail = async () => { throw new Error(`spawn 실패 ASTERBRAID_MANAGER_TOKEN=${MTOK} v=${VTOK} k=${LONG} at ${f.root}`); };
    const r1 = await f.h.runTool("ab_fail", failInput(OP1), f.mgr, f.sdk);
    assert.equal(r1.code, "ENVIRONMENT");
    // 2. Core 거부 문장·OK 출력(data)에 토큰
    f.engine.replies.next = () => core("OK", { note: `토큰 ${MTOK}`, list: [{ t: VTOK }] });
    const r2 = await f.h.runTool("ab_next", { pool: "implement" }, f.mgr, f.sdk);
    assert.equal(r2.code, "OK", r2.safeMessage);
    f.engine.replies.decide = () => core("REFUSED", null, `거부 ${MTOK}`);
    const r3 = await f.h.runTool("ab_decide", { operationId: OP2, action: "adopt", id: "D-1" }, f.mgr, f.sdk);
    assert.equal(r3.code, "REFUSED");
    for (const r of [r1, r2, r3]) {
      const text = JSON.stringify(r);
      for (const s of [MTOK, VTOK, LONG, f.root]) assert.ok(!text.includes(s), `응답에 비밀·경로: ${text}`);
    }
    assert.match(JSON.stringify(r2.data), /\[REDACTED\]/);
    // 3. ledger에 남는 문자열(operation 결과·binding note): Core 거부 문장·예외에 든 토큰 값도 가린다
    f.engine.tasks = [{ id: "A", state: "READY", base: f.head }];
    f.engine.replies.start = () => core("REFUSED", null, `start 거부 ${MTOK}`);
    const r4 = await f.h.runTool("ab_dispatch", { operationId: "op-br-0004", taskId: "A", pool: "implement" }, f.mgr, f.sdk);
    assert.equal(r4.code, "REFUSED");
    const l = readLedger(f.commonDir)!;
    assert.equal(l.dispatches[(r4.data as any).dispatchId].phase, "ABANDONED");
    const stored = readFileSync(ledgerPaths(f.commonDir).file, "utf8") + readFileSync(journalPath(f.commonDir), "utf8");
    for (const s of [MTOK, VTOK]) assert.ok(!stored.includes(s), "ledger·journal에 토큰 평문");
    assert.match(JSON.stringify(l.operations["op-br-0004"].result), /\[REDACTED\]/, "operation 결과는 가린 문장");
    assert.match(JSON.stringify(l.operations[OP2].result), /\[REDACTED\]/);
  } finally {
    f.cleanup();
  }
});

// ---------------------------------------------------------------- BR-6·BR-7·BR-8

test("BR-6 변경 도구 두 개를 동시에: 두 번째는 첫 번째가 끝난 뒤 시작", async () => {
  const f = await bridgeFixture();
  try {
    const order: string[] = [];
    f.engine.fail = async (...a: unknown[]) => {
      const id = String(a[0]);
      order.push(`start:${id}`);
      await sleep(300);
      order.push(`end:${id}`);
      return core("OK", {});
    };
    const [x, y] = await Promise.all([
      f.h.runTool("ab_fail", failInput(OP1, "A"), f.mgr, f.sdk),
      f.h.runTool("ab_fail", failInput(OP2, "B"), f.mgr, f.sdk),
    ]);
    assert.equal(x.code, "OK", x.safeMessage);
    assert.equal(y.code, "OK", y.safeMessage);
    assert.deepEqual(order, ["start:A", "end:A", "start:B", "end:B"]);
    assert.equal(f.state().mutex.stats.maxActive, 1);
  } finally {
    f.cleanup();
  }
});

test("BR-7 dispatch 5단계 createAgent 안에서 같은 프로세스의 openBefore: 교착 없음, 도구·역할 지침 주입", async () => {
  const f = await bridgeFixture();
  try {
    f.engine.tasks = [{ id: "A", state: "READY", base: f.head }];
    f.engine.replies.start = () => core("OK", { attempt: 1, marker: "[m]" });
    let injected: any = "not-called";
    f.sdk.onCreate = async (req) => {
      injected = await f.h.openBefore({
        agentId: req.agentId, cwd: req.workspaceId.replace(/^ws:/, ""), purpose: "interactive", labels: req.labels, tools: [], appendSystemPrompt: [],
      }, f.sdk);
    };
    const r = await within(f.h.runTool("ab_dispatch", { operationId: OP1, taskId: "A", pool: "implement" }, f.mgr, f.sdk), 20000, "dispatch");
    assert.equal(r.code, "OK", r.safeMessage);
    assert.deepEqual(injected.tools, ["tool:implementer"]);
    assert.ok(injected.appendSystemPrompt.some((s: string) => s.includes("implementer 본문")));
    const b = Object.values(readLedger(f.commonDir)!.dispatches)[0];
    assert.equal(b.phase, "RUNNING");
    assert.equal(git(b.worktree!, "rev-parse", "--abbrev-ref", "HEAD"), "ab/A");
  } finally {
    f.cleanup();
  }
});

test("BR-8 openBefore 중 ledger 잠금 점유(LedgerBusy): label asterbraid_dispatch 있음 → throw / 없음 → undefined", { timeout: 60000 }, async () => {
  const f = await bridgeFixture();
  try {
    const { lock } = ledgerPaths(f.commonDir);
    writeFileSync(lock, JSON.stringify({ pid: 0, at: new Date().toISOString() }), "utf8");
    try {
      await assert.rejects(f.h.openBefore({ agentId: "x", cwd: f.root, purpose: "interactive", labels: { asterbraid_dispatch: "d" }, tools: [] }, f.sdk));
      writeFileSync(lock, JSON.stringify({ pid: 0, at: new Date().toISOString() }), "utf8"); // mtime 갱신(회수되지 않게)
      assert.equal(await f.h.openBefore({ agentId: MGR, cwd: f.root, purpose: "interactive", labels: {}, tools: [] }, f.sdk), undefined);
    } finally {
      rmSync(lock, { force: true });
    }
  } finally {
    f.cleanup();
  }
});

// ---------------------------------------------------------------- BR-10·BR-11

test("BR-10 send 전에 같은 에이전트 turnAfter(대기 안 함), 그 처리 중 다른 에이전트 turnAfter: 교착 없음, 순서·phase·중첩 0", async () => {
  const f = await bridgeFixture();
  try {
    f.engine.tasks = [{ id: "A", state: "READY", base: f.head }];
    f.engine.replies.start = () => {
      // start 뒤 Core는 이 배정으로 IMPLEMENTING이다(turnAfter의 coreLeft가 false가 되게).
      const b = Object.values(readLedger(f.commonDir)!.dispatches)[0];
      f.engine.tasks = [{ id: "A", state: "IMPLEMENTING", base: f.head, agent: b.assignmentName }];
      return core("OK", { attempt: 1, marker: "[m]" });
    };
    let release!: () => void;
    f.sdk.sendGate = new Promise<void>((r) => { release = r; });
    const order: string[] = [];
    const d = f.h.runTool("ab_dispatch", { operationId: OP1, taskId: "A", pool: "implement" }, f.mgr, f.sdk).then((r) => { order.push("dispatch"); return r; });
    while (f.sdk.count("send") === 0) await sleep(10);
    const b = Object.values(readLedger(f.commonDir)!.dispatches)[0];
    const t1 = f.h.turnAfter({ agent: { id: b.agentId }, turnId: "turn-1", outcome: { kind: "completed" } }, f.sdk).then(() => order.push("turn1"));
    await sleep(20);
    const t2 = f.h.turnAfter({ agent: { id: MGR }, turnId: "turn-m", outcome: { kind: "completed" } }, f.sdk).then(() => order.push("turn2"));
    await sleep(20);
    release();
    const [r] = await within(Promise.all([d, t1, t2]), 20000, "BR-10");
    assert.equal(r.code, "OK", r.safeMessage);
    assert.deepEqual(order, ["dispatch", "turn1", "turn2"]);
    const hist = readLedger(f.commonDir)!.dispatches[b.dispatchId].history.map((x) => x.to);
    assert.deepEqual(hist.slice(-2), ["RUNNING", "ATTENTION"]);
    assert.equal(f.state().mutex.stats.maxActive, 1, "mutex 중첩 없음");
  } finally {
    f.cleanup();
  }
});

test("BR-11 첫 접촉 reconcile 1회: 변경 도구·turn.after는 같은 mutex 구간, 읽기 도구는 구간 뒤 / 두 번째 접촉부터 0회", async () => {
  type Seen = { status: number; runs: number; active: number };
  const setup = async (): Promise<{ f: BF; agent: string; seen: Seen[] }> => {
    const f = await bridgeFixture();
    // reconcile 본문이 Core status를 읽게 비종료 binding 하나(Core에서도 그대로 IMPLEMENTING).
    const b = f.put({ dispatchId: "11111111-1111-4111-8111-111111111111" });
    f.engine.tasks = [{ id: "A", state: "IMPLEMENTING", agent: b.assignmentName, base: f.head }];
    const seen: Seen[] = [];
    const snap = (): void => {
      const p = bridgeInternals(f.h)!.projects.get(f.key)!;
      seen.push({ status: f.engine.count("status"), runs: p.mutex.stats.runs, active: p.mutex.stats.active });
    };
    f.engine.replies.fail = () => { snap(); return core("OK", {}); };
    f.engine.replies.next = () => { snap(); return core("OK", {}); };
    return { f, agent: b.agentId, seen };
  };

  // 변경 도구
  {
    const { f, seen } = await setup();
    try {
      assert.equal((await f.h.runTool("ab_fail", failInput(OP1), f.mgr, f.sdk)).code, "OK");
      assert.deepEqual(seen[0], { status: 1, runs: 1, active: 1 }, "reconcile 뒤 같은 구간에서 처리");
      assert.equal((await f.h.runTool("ab_fail", failInput(OP2), f.mgr, f.sdk)).code, "OK");
      assert.deepEqual(seen[1], { status: 1, runs: 2, active: 1 }, "두 번째 접촉 reconcile 0회");
    } finally {
      f.cleanup();
    }
  }
  // 읽기 도구
  {
    const { f, seen } = await setup();
    try {
      assert.equal((await f.h.runTool("ab_next", { pool: "implement" }, f.mgr, f.sdk)).code, "OK");
      assert.deepEqual(seen[0], { status: 1, runs: 1, active: 0 }, "reconcile 구간이 끝난 뒤 handleTool");
      assert.equal((await f.h.runTool("ab_next", { pool: "verify" }, f.mgr, f.sdk)).code, "OK");
      assert.deepEqual(seen[1], { status: 1, runs: 1, active: 0 });
    } finally {
      f.cleanup();
    }
  }
  // turn.after
  {
    const { f, agent, seen } = await setup();
    try {
      // 재시작 직후: 메모리에 프로젝트가 없다. 이벤트에는 agent.id뿐이라 bridge가 SDK에서 cwd를 읽는다.
      const wt = join(f.root, ".claude", "worktrees", "ab-A");
      mkdirSync(wt, { recursive: true });
      f.sdk.agents.set(agent, { id: agent, workspaceId: "ws", cwd: wt, exists: true, archived: false });
      await f.h.turnAfter({ agent: { id: agent }, turnId: "turn-1", outcome: { kind: "completed" } }, f.sdk);
      const p = f.state();
      assert.equal(p.mutex.stats.runs, 1, "reconcile과 turn.after 처리가 한 구간");
      assert.equal(p.reconciled, true);
      const statusAfterTurn = f.engine.count("status");
      assert.equal((await f.h.runTool("ab_fail", failInput(OP1), f.mgr, f.sdk)).code, "OK");
      assert.equal(seen[0].status, statusAfterTurn, "두 번째 접촉 reconcile 0회");
    } finally {
      f.cleanup();
    }
  }
});

// ---------------------------------------------------------------- BR-3·BR-4 (조립: 실제 engine-client + 복사한 제품 Core)

const GOOD = "def add(a, b):\n    return a + b\n";
const SAMPLE_TEST = "import sys, unittest\nsys.path.insert(0, 'src')\nimport m\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(m.add(1, 2), 3)\n";
const CLEAN_ENV_KEYS = /^(ASTERBRAID_|PYTHONIOENCODING$|PYTHONUTF8$|GIT_DIR$|GIT_WORK_TREE$|GIT_INDEX_FILE$|GIT_COMMON_DIR$)/;

function cleanEnv(extra: Record<string, string> = {}): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) if (v !== undefined && !CLEAN_ENV_KEYS.test(k)) out[k] = v;
  return { ...out, ...extra };
}

function sched(python: string, root: string, args: string[], env: Record<string, string> = {}): any {
  const r = spawnSync(python, [join(root, ".claude", "hooks", "sched.py"), ...args], {
    cwd: root, env: cleanEnv(env), encoding: "utf8", windowsHide: true, stdio: ["ignore", "pipe", "pipe"],
  });
  if (r.status !== 0) throw new Error(`sched ${args[0]} exit ${r.status}: ${r.stderr}`);
  return JSON.parse(r.stdout);
}

/** 제품 템플릿 복사(__pycache__ 제외). */
function copyTree(from: string, to: string): void {
  mkdirSync(to, { recursive: true });
  for (const name of readdirSync(from)) {
    if (name === "__pycache__") continue;
    const s = join(from, name);
    if (statSync(s).isDirectory()) copyTree(s, join(to, name));
    else copyFileSync(s, join(to, name));
  }
}

function isoSeconds(d: Date): string {
  return d.toISOString().replace(/\.\d{3}Z$/, "+00:00");
}

test("BR-3 조립: 실제 engine-client + 복사한 제품 Core(owner paseo) + fake-sdk로 implement→submit→verify job→verify dispatch(verifier_token 메모리)→ab_evidence FAIL→재dispatch→…→ab_evidence PASS→integrate, 토큰 평문 없음 / BR-4 turn 이벤트는 Core 상태를 바꾸지 않는다", { timeout: 600000 }, async () => {
  const python = process.env.ASTERBRAID_TEST_PYTHON;
  assert.ok(python, "ASTERBRAID_TEST_PYTHON(run.ts가 넣는다)");
  const devCommon = git(resolve(import.meta.dirname), "rev-parse", "--path-format=absolute", "--git-common-dir");
  const base = mkdtempSync(join(tmpdir(), "ab-br3-"));
  const root = join(base, "저장소 root");
  const TID = `BR3${randomBytes(3).toString("hex").toUpperCase()}`;
  const h = createBridge({ liveGate: null, hostTools: (role) => [`tool:${role}`] });
  // bridge 로그(console.error)를 모은다(토큰 평문 검사용). 끝에서 되돌린다.
  const logs: string[] = [];
  const origError = console.error;
  console.error = (...a: unknown[]) => { logs.push(a.map(String).join(" ")); };
  try {
    // 1. 임시 저장소: 제품 템플릿 .claude 복사, 시험 코드, 통합 브랜치, sched init
    initRepo(root);
    copyTree(resolve(import.meta.dirname, "..", "..", "..", "asterbraid", ".claude"), join(root, ".claude"));
    mkdirSync(join(root, "src"), { recursive: true });
    mkdirSync(join(root, "tests"), { recursive: true });
    writeFileSync(join(root, "src", "m.py"), GOOD, "utf8");
    writeFileSync(join(root, "tests", "__init__.py"), "", "utf8");
    writeFileSync(join(root, "tests", "test_m.py"), SAMPLE_TEST, "utf8");
    writeFileSync(join(root, ".gitignore"), ".claude/worktrees/\n.no-pycache/\n__pycache__/\n", "utf8");
    mkdirSync(join(root, ".asterbraid"), { recursive: true });
    writeFileSync(join(root, ".asterbraid", "paseo.json"), JSON.stringify({
      schemaVersion: 1, roles: { implementer: { provider: "claude", model: "m-impl" }, verifier: { provider: "claude", model: "m-ver" } },
    }), "utf8");
    git(root, "add", "-A");
    git(root, "commit", "-qm", "init");
    git(root, "switch", "-qc", "integration");
    sched(python, root, ["init"]);
    if (git(root, "status", "--porcelain") !== "") {
      git(root, "add", "-A");
      git(root, "commit", "-qm", "init state");
    }
    const commonDir = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir");

    // 2. 사용자 세션(시험 전용: 상태 파일에 직접) → owner acquire paseo. 토큰은 이 시험의 메모리에만.
    const statePath = join(commonDir, "claude-auto", "state.json");
    const st = JSON.parse(readFileSync(statePath, "utf8"));
    const secret = randomBytes(24).toString("hex");
    const at = new Date();
    (st.user_sessions ??= []).push({
      id: randomBytes(4).toString("hex"), sha256: createHash("sha256").update(secret, "utf8").digest("hex"),
      created: isoSeconds(at), expires: isoSeconds(new Date(at.getTime() + 3600_000)), closed: null, proof: "tty",
    });
    writeFileSync(statePath, JSON.stringify(st, null, 1), "utf8");
    const owner = sched(python, root, ["owner", "acquire", "paseo", "--id", "paseo", "--reason", "BR-3"], { ASTERBRAID_USER_SESSION: secret });
    assert.equal(owner.fence, "paseo:1");
    assert.equal(typeof owner.manager_token, "string");

    // 3. attach 파일 → openBefore(attach label) → bridge가 소비(manager 토큰은 bridge 메모리로)
    const nonce = randomBytes(16).toString("hex");
    const { attachDir } = ledgerPaths(commonDir);
    mkdirSync(attachDir, { recursive: true });
    writeFileSync(join(attachDir, `${nonce}.json`), JSON.stringify({
      schema: 1, nonce, fence: owner.fence, epoch: owner.epoch, managerToken: owner.manager_token, python,
      coreDir: join(root, ".claude", "hooks"), root, createdAt: new Date().toISOString(),
    }), "utf8");
    const sdk = new FakeSdk();
    const opened = await h.openBefore({ agentId: MGR, cwd: root, purpose: "interactive", labels: { asterbraid_attach: nonce }, tools: [], appendSystemPrompt: [] }, sdk);
    assert.ok(opened?.tools.includes("tool:manager"), "attach 소비 후 manager 도구");
    const mgr: CallerContext = { agentId: MGR, cwd: root, workspaceId: null };
    // fake-sdk: 생성 때 같은 프로세스 openBefore(BR-7)로 역할 도구가 붙는지 본다
    const injected: string[] = [];
    sdk.onCreate = async (req) => {
      const r = await h.openBefore({ agentId: req.agentId, cwd: req.workspaceId.replace(/^ws:/, ""), purpose: "interactive", labels: req.labels, tools: [], appendSystemPrompt: [] }, sdk);
      injected.push(...(r?.tools ?? []));
    };

    let opn = 0;
    const op = (): string => `op-br3-${String(++opn).padStart(4, "0")}`;
    const responses: string[] = [];
    const call = async (name: string, input: Record<string, unknown>, caller: CallerContext = mgr): Promise<ToolResult> => {
      const r = await h.runTool(name, input, caller, sdk);
      responses.push(JSON.stringify(r));
      assert.ok(!JSON.stringify(r).includes(owner.manager_token), `${name} 응답에 manager 토큰`);
      return r;
    };
    const coreTask = (): any => sched(python, root, ["status", "--json"]).tasks.find((t: any) => t.id === TID);
    const binding = (id: string): Binding => readLedger(commonDir)!.dispatches[id];
    const waitJob = async (jobId: string): Promise<any> => {
      for (let i = 0; i < 1200; i++) {
        const r = await call("ab_job", { jobId });
        assert.equal(r.code, "OK", r.safeMessage);
        const job = (r.data as any).job;
        if (job.state === "done") return job;
        await sleep(250);
      }
      throw new Error(`job ${jobId} 시간 초과`);
    };
    const implement = async (text: string): Promise<{ b: Binding; head: string }> => {
      const d = await call("ab_dispatch", { operationId: op(), taskId: TID, pool: "implement" });
      assert.equal(d.code, "OK", d.safeMessage);
      const b = binding((d.data as any).dispatchId);
      assert.equal(b.phase, "RUNNING");
      // 구현자 흉내: worktree에서 고치고 커밋(테스트는 통과)
      writeFileSync(join(b.worktree!, "src", "m.py"), `${GOOD}\n# ${text}\n`, "utf8");
      git(b.worktree!, "add", "-A");
      git(b.worktree!, "commit", "-qm", text);
      const head = git(b.worktree!, "rev-parse", "HEAD");
      // BR-4: 구현자 turn 완료(제출 전) → binding ATTENTION, Core 작업 상태 그대로
      const before = coreTask();
      await h.turnAfter({ agent: { id: b.agentId }, turnId: `turn-${text}`, outcome: { kind: "completed" } }, sdk);
      assert.deepEqual(coreTask(), before, "turn 이벤트만으로 Core 상태가 바뀌지 않는다");
      assert.equal(binding(b.dispatchId).phase, "ATTENTION");
      const s = await call("ab_submit", {}, { agentId: b.agentId, cwd: b.worktree!, workspaceId: null });
      assert.equal(s.code, "OK", s.safeMessage);
      assert.equal((s.data as any).head, head);
      const job = await waitJob((s.data as any).jobId);
      assert.equal(job.code, "OK", `verify job: ${job.summary}`);
      return { b, head };
    };
    // verify: Core(M1-EVID, enforced)가 start 출력에 낸 verifier_token을 bridge가 메모리에만 두고,
    // verifier 에이전트의 ab_evidence → 실제 engine-client → Core evidence(ASTERBRAID_VERIFIER_TOKEN)로 판정을 남긴다.
    const verifierTokens: string[] = [];
    const verify = async (verdict: "PASS" | "FAIL", sha: string): Promise<void> => {
      const d = await call("ab_dispatch", { operationId: op(), taskId: TID, pool: "verify" });
      assert.equal(d.code, "OK", d.safeMessage);
      const vb = binding((d.data as any).dispatchId);
      assert.equal(vb.phase, "RUNNING");
      assert.equal(vb.expectedSha, sha);
      const tok = bridgeInternals(h)!.projects.get(projectKeyOf(commonDir))!.verifierTokens.get(vb.dispatchId);
      assert.ok(typeof tok === "string" && tok.length >= 32, "verifier 토큰은 bridge 메모리에");
      verifierTokens.push(tok!);
      const coreEntry = coreTask().verifiers.find((v: any) => v.agent === vb.assignmentName);
      assert.equal(coreEntry.token_sha256, createHash("sha256").update(tok!, "utf8").digest("hex"), "Core에는 해시만");
      const e = await call("ab_evidence", { verdict, scope: "full", notes: `시험 ${verdict}` }, { agentId: vb.agentId, cwd: vb.worktree!, workspaceId: null });
      assert.equal(e.code, "OK", e.safeMessage);
      const done = binding(vb.dispatchId);
      assert.equal(done.phase, "FINISHED");
      assert.equal(bridgeInternals(h)!.projects.get(projectKeyOf(commonDir))!.verifierTokens.has(vb.dispatchId), false, "FINISHED 뒤 토큰 삭제");
      const ev = coreTask().evidence.filter((x: any) => x.verifier === vb.assignmentName && x.sha === sha);
      assert.equal(ev.length, 1);
      assert.equal(ev[0].verdict, verdict);
      assert.equal(ev[0].token, "ok");
    };

    // 4. 계획 → 구현 1 → 검증 FAIL → 재구현 → 검증 PASS → 통합
    const plan = await call("ab_plan_add", { operationId: op(), tasks: [{ id: TID, title: "조립 시험", criteria: "테스트 통과", paths: ["src/"] }] });
    assert.equal(plan.code, "OK", plan.safeMessage);
    const r1 = await implement("first");
    assert.equal(coreTask().state, "VERIFYING");
    await verify("FAIL", r1.head);
    assert.equal(coreTask().state, "RETRY");
    const r2 = await implement("second");
    assert.equal(r2.b.worktree, r1.b.worktree, "재작업은 Core가 기록한 worktree를 다시 쓴다");
    await verify("PASS", r2.head);
    assert.equal(coreTask().state, "READY_TO_MERGE");
    const ig = await call("ab_integrate", { operationId: op(), taskId: TID });
    assert.equal(ig.code, "OK", ig.safeMessage);
    const job = await waitJob((ig.data as any).jobId);
    assert.equal(job.code, "OK", `integrate job: ${job.summary}`);
    assert.equal(coreTask().state, "COMPLETED");
    git(root, "merge-base", "--is-ancestor", r2.head, "integration");
    assert.ok(injected.includes("tool:implementer") && injected.includes("tool:verifier"), "생성 때 역할 도구 주입");

    // 토큰 평문: 응답(call에서 manager 토큰 검사), 프롬프트·발송, 로그, ledger·journal에 없다
    assert.equal(verifierTokens.length, 2);
    const secrets = [owner.manager_token as string, ...verifierTokens];
    const sent = JSON.stringify(sdk.calls);
    const ledgerText = readFileSync(ledgerPaths(commonDir).file, "utf8") + readFileSync(journalPath(commonDir), "utf8");
    for (const s of secrets) {
      assert.ok(!sent.includes(s), "SDK 호출(프롬프트·라벨·metadata)에 토큰");
      assert.ok(!logs.join("\n").includes(s), "bridge 로그에 토큰");
      assert.ok(!ledgerText.includes(s), "ledger·journal에 토큰");
      assert.ok(!responses.join("\n").includes(s), "도구 응답에 토큰");
    }

    // 5. 개발 저장소 Core 상태를 건드리지 않았다(이 시험 작업 ID가 없다)
    const devState = join(devCommon, "claude-auto", "state.json");
    let devText = "";
    try {
      devText = readFileSync(devState, "utf8");
    } catch {
      devText = "";
    }
    assert.ok(!devText.includes(TID), "개발 저장소 state.json에 시험 작업이 있다");
  } finally {
    console.error = origError;
    h.dispose();
    rmSync(base, { recursive: true, force: true });
  }
});

// ---------------------------------------------------------------- BR-3n (토큰 없는 verify start: fail closed, 남은 배정 경고)

test("BR-3n 실제 engine-client, 가짜 Core start verify 출력에 verifier_token 없음 → ENVIRONMENT·ABANDONED, 생성·발송 0 / Core 배정은 자동 해제 안 함, ab_status warnings에 replace 안내 / 재배정 뒤 경고 사라짐", async () => {
  const f = await bridgeFixture({ coreScripts: true });
  f.h.dispose();
  const h = createBridge({ liveGate: null });
  try {
    const sha = "a".repeat(40);
    writeFileSync(join(f.root, "fake-core.json"), JSON.stringify({
      "sched status": { exit: 0, stdout: JSON.stringify({ tasks: [{ id: "A", state: "VERIFYING", head: sha, base: f.head }] }) },
      "sched owner": { exit: 0, stdout: JSON.stringify({ kind: "paseo", epoch: 1, fence: "paseo:1", enforced: true }) },
      "sched start": { exit: 0, stdout: JSON.stringify({ id: "A", state: "VERIFYING", attempt: 1, marker: "[m]", verifiers_assigned: ["x"], required: 1 }) },
    }), "utf8");
    const d = await h.runTool("ab_dispatch", { operationId: OP1, taskId: "A", pool: "verify" }, f.mgr, f.sdk);
    assert.equal(d.code, "ENVIRONMENT", d.safeMessage);
    const b = readLedger(f.commonDir)!.dispatches[(d.data as any).dispatchId];
    assert.equal(b.phase, "ABANDONED");
    assert.equal(f.sdk.count("createAgent"), 0);
    assert.equal(f.sdk.count("send"), 0);
    const calls = readFileSync(join(f.root, "calls.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l).argv as string[]);
    assert.equal(calls.filter((a) => a[0] === "start").length, 1, "Core start 1회(해제 호출 없음)");
    assert.ok(!calls.some((a) => ["fail", "block", "recover", "cleanup"].includes(a[0])), "자동 해제·정리 호출 없음");
    const s = await h.runTool("ab_status", {}, f.mgr, f.sdk);
    assert.equal(s.code, "OK", s.safeMessage);
    const w: string[] = (s.data as any).warnings;
    assert.ok(w.some((x) => x.includes(b.assignmentName) && x.includes(`replace=${b.assignmentName}`)), JSON.stringify(w));
    // manager가 replace로 다시 배정해 새 verifier binding이 생기면 경고는 나오지 않는다
    updateLedger(f.commonDir, f.key, (l) => {
      l.dispatches["22222222-2222-4222-8222-222222222222"] = {
        ...b, dispatchId: "22222222-2222-4222-8222-222222222222", phase: "RUNNING", note: "", createdAt: new Date(Date.parse(b.createdAt) + 1000).toISOString(),
      };
    });
    const s2 = await h.runTool("ab_status", {}, f.mgr, f.sdk);
    assert.ok(!((s2.data as any).warnings as string[]).some((x) => x.includes(b.assignmentName)));
  } finally {
    h.dispose();
    f.cleanup();
  }
});

// ---------------------------------------------------------------- BR-12 (실제 engine-client + 가짜 Core 스크립트)

test("BR-12 실제 engine-client, 가짜 Core exit 2 + E-OWN-1 문구 → STALE·detached, 다음 도구도 STALE(Core 0회) / 구 없으면 REFUSED", async () => {
  const python = process.env.ASTERBRAID_TEST_PYTHON;
  assert.ok(python, "ASTERBRAID_TEST_PYTHON(run.ts가 넣는다)");
  const own = "[sched] 거부: 실행 소유자가 paseo(epoch 2)다. 이 호출자(paseo:1)는 소유자가 아니다";
  for (const [stderr, want] of [[own, "STALE"], [own.replace("실행 소유자가 ", ""), "REFUSED"]] as const) {
    const f = await bridgeFixture({ coreScripts: true });
    try {
      // engineFactory 기본값(실제 createEngineClient)을 쓰려고 새 bridge를 만든다.
      f.h.dispose();
      const h = createBridge({ liveGate: null });
      writeFileSync(join(f.root, "fake-core.json"), JSON.stringify({
        "sched status": { exit: 0, stdout: JSON.stringify({ tasks: [] }) },
        "sched fail": { exit: 2, stdout: "", stderr },
        "sched next": { exit: 0, stdout: "{}" },
      }), "utf8");
      const r1 = await h.runTool("ab_fail", failInput(OP1), f.mgr, f.sdk);
      assert.equal(r1.code, want, r1.safeMessage);
      const p = bridgeInternals(h)!.projects.get(f.key)!;
      assert.equal(p.detached, want === "STALE");
      const calls = (): string[] => readFileSync(join(f.root, "calls.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l).argv[0]);
      const before = calls().length;
      const r2 = await h.runTool("ab_next", { pool: "implement" }, f.mgr, f.sdk);
      if (want === "STALE") {
        assert.equal(r2.code, "STALE");
        assert.equal(calls().length, before, "Core 0회");
      } else {
        assert.equal(r2.code, "OK", r2.safeMessage);
        assert.equal(calls().length, before + 1);
      }
      h.dispose();
    } finally {
      f.cleanup();
    }
  }
});
