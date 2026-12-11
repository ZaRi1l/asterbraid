// L3 안전 시험(M4-SAFETY, M0-PLAN §8.4, M2-DESIGN §15): createBridge + fake-sdk + 실제 engine-client + 복사한 제품 Core + git 임시 저장소.
// 실제 Paseo·claude·agy·codex를 띄우지 않는다. 사람(사용자 세션)과 에이전트(구현자 커밋·검증 판정)는 시험이 흉내 낸다.
// 검사: 경로 겹침·forbid·deps·슬롯 초과 거부, 두 구현자 병렬, high-risk 2 verifier, 승인 hold(start·merge),
//       verify 실패 → RETRY → 다른 SHA 재제출 → PASS → 통합. 각 거부·전이는 Core가 정하고 bridge는 그대로 전한다.
// 시험들은 한 임시 저장소를 차례로 쓴다(저장소 준비·owner acquire를 한 번만 해서 시간을 줄인다). 작업 ID·경로는 시험마다 다르다.
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { copyFileSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createBridge } from "../server/bridge.ts";
import { ledgerPaths, readLedger } from "../server/ledger.ts";
import { FakeSdk } from "./fake-sdk.ts";
import type { HostHooks } from "../server/bridge.ts";
import type { Binding, CallerContext, ToolResult } from "../shared/contracts.ts";

const MGR = "mgr-agent";
const GOOD = "def add(a, b):\n    return a + b\n";
const SAMPLE_TEST = "import sys, unittest\nsys.path.insert(0, 'src')\nimport m\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(m.add(1, 2), 3)\n";
const CLEAN_ENV_KEYS = /^(ASTERBRAID_|PYTHONIOENCODING$|PYTHONUTF8$|GIT_DIR$|GIT_WORK_TREE$|GIT_INDEX_FILE$|GIT_COMMON_DIR$)/;
/** 구현 slot 한도(시험 준비에서 사용자가 `sched limit implement 2`로 정한다). */
const IMPL_SLOTS = 2;

function git(cwd: string, ...args: string[]): string {
  const r = spawnSync("git", args, { cwd, encoding: "utf8", windowsHide: true });
  if (r.status !== 0) throw new Error(`git ${args.join(" ")}: ${r.stderr}`);
  return r.stdout.trim();
}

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

function sleep(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}

// ---------------------------------------------------------------- 공유 저장소(before에서 만든다)

interface World {
  python: string;
  base: string;
  root: string;
  commonDir: string;
  devCommon: string;
  h: HostHooks;
  sdk: FakeSdk;
  mgr: CallerContext;
  managerToken: string;
  injected: string[];
}

let W: World;
let opn = 0;
const op = (): string => `op-l3-${String(++opn).padStart(4, "0")}`;

before(async () => {
  const python = process.env.ASTERBRAID_TEST_PYTHON;
  assert.ok(python, "ASTERBRAID_TEST_PYTHON(run.ts가 넣는다)");
  const devCommon = git(resolve(import.meta.dirname), "rev-parse", "--path-format=absolute", "--git-common-dir");
  const base = mkdtempSync(join(tmpdir(), "ab-l3-"));
  const root = join(base, "저장소 root");
  mkdirSync(root, { recursive: true });
  git(root, "init", "-q", "-b", "main");
  git(root, "config", "user.email", "test@example.com");
  git(root, "config", "user.name", "test");
  git(root, "config", "core.autocrlf", "false");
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
  // 사용자 설정: 구현 slot 2개(owner 넘기기 전, 사용자가 직접)
  sched(python, root, ["limit", "implement", String(IMPL_SLOTS)]);
  if (git(root, "status", "--porcelain") !== "") {
    git(root, "add", "-A");
    git(root, "commit", "-qm", "init state");
  }
  const commonDir = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir");

  // 사용자 세션(시험 전용: 상태 파일에 직접) → owner acquire paseo. 토큰은 이 시험의 메모리에만.
  const statePath = join(commonDir, "claude-auto", "state.json");
  const st = JSON.parse(readFileSync(statePath, "utf8"));
  const secret = randomBytes(24).toString("hex");
  const at = new Date();
  (st.user_sessions ??= []).push({
    id: randomBytes(4).toString("hex"), sha256: createHash("sha256").update(secret, "utf8").digest("hex"),
    created: isoSeconds(at), expires: isoSeconds(new Date(at.getTime() + 3600_000)), closed: null, proof: "tty",
  });
  writeFileSync(statePath, JSON.stringify(st, null, 1), "utf8");
  const owner = sched(python, root, ["owner", "acquire", "paseo", "--id", "paseo", "--reason", "L3"], { ASTERBRAID_USER_SESSION: secret });
  assert.equal(owner.fence, "paseo:1");

  const h = createBridge({ liveGate: null, hostTools: (role) => [`tool:${role}`] });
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
  const injected: string[] = [];
  sdk.onCreate = async (req) => {
    const r = await h.openBefore({ agentId: req.agentId, cwd: req.workspaceId.replace(/^ws:/, ""), purpose: "interactive", labels: req.labels, tools: [], appendSystemPrompt: [] }, sdk);
    injected.push(...(r?.tools ?? []));
  };
  W = { python, base, root, commonDir, devCommon, h, sdk, mgr: { agentId: MGR, cwd: root, workspaceId: null }, managerToken: owner.manager_token, injected };
});

after(() => {
  if (!W) return;
  W.h.dispose();
  rmSync(W.base, { recursive: true, force: true });
});

// ---------------------------------------------------------------- 도우미

async function call(name: string, input: Record<string, unknown>, caller: CallerContext = W.mgr): Promise<ToolResult> {
  const r = await W.h.runTool(name, input, caller, W.sdk);
  assert.ok(!JSON.stringify(r).includes(W.managerToken), `${name} 응답에 manager 토큰`);
  return r;
}

/** Core 작업 상태. 읽기 전용으로 상태 파일을 직접 읽는다(Core는 원자적으로 바꿔 쓴다. sched status 프로세스보다 빠르다). */
function coreTask(id: string): any {
  return JSON.parse(readFileSync(join(W.commonDir, "claude-auto", "state.json"), "utf8")).tasks[id];
}

function binding(id: string): Binding {
  return readLedger(W.commonDir)!.dispatches[id];
}

function bindingsOf(taskId: string): Binding[] {
  return Object.values(readLedger(W.commonDir)!.dispatches).filter((b) => b.taskId === taskId);
}

function implCaller(b: Binding): CallerContext {
  return { agentId: b.agentId, cwd: b.worktree!, workspaceId: null };
}

async function waitJob(jobId: string): Promise<any> {
  for (let i = 0; i < 1200; i++) {
    const r = await call("ab_job", { jobId });
    assert.equal(r.code, "OK", r.safeMessage);
    const job = (r.data as any).job;
    if (job.state === "done") return job;
    await sleep(200);
  }
  throw new Error(`job ${jobId} 시간 초과`);
}

type Spec = { id: string; paths: string[]; forbid?: string[]; deps?: string[]; risk?: "low" | "medium" | "high" };

async function plan(...specs: Spec[]): Promise<void> {
  const tasks = specs.map((s) => ({ title: `L3 ${s.id}`, criteria: "테스트 통과", profile: "standard", ...s }));
  const r = await call("ab_plan_add", { operationId: op(), tasks });
  assert.equal(r.code, "OK", r.safeMessage);
  for (const s of specs) assert.equal(coreTask(s.id).state, "READY", `${s.id}는 READY`);
}

async function dispatchImpl(taskId: string): Promise<Binding> {
  const d = await call("ab_dispatch", { operationId: op(), taskId, pool: "implement" });
  assert.equal(d.code, "OK", `${taskId} dispatch: ${d.safeMessage}`);
  const b = binding((d.data as any).dispatchId);
  assert.equal(b.phase, "RUNNING");
  assert.equal(coreTask(taskId).state, "IMPLEMENTING");
  return b;
}

/** 거부 dispatch: 결과 코드, Core 상태 그대로, 에이전트 생성·발송 0, binding ABANDONED. */
async function refusedDispatch(taskId: string, pool: "implement" | "verify", why: RegExp): Promise<void> {
  const before = coreTask(taskId);
  const created = W.sdk.count("createAgent");
  const sent = W.sdk.count("send");
  const d = await call("ab_dispatch", { operationId: op(), taskId, pool });
  assert.equal(d.code, "REFUSED", `${taskId} ${pool}: ${d.code} ${d.safeMessage}`);
  assert.match(d.safeMessage, why);
  assert.equal(W.sdk.count("createAgent"), created, "거부된 dispatch는 에이전트를 만들지 않는다");
  assert.equal(W.sdk.count("send"), sent, "거부된 dispatch는 발송하지 않는다");
  const after = coreTask(taskId);
  assert.equal(after.state, before.state, "Core 상태 그대로");
  assert.deepEqual(after.verifiers ?? [], before.verifiers ?? [], "Core 배정 그대로");
  const id = (d.data as any)?.dispatchId;
  if (id) assert.equal(binding(id).phase, "ABANDONED");
}

/** 구현자 흉내: worktree에서 파일을 쓰고 커밋. */
function commit(b: Binding, rel: string, text: string): string {
  const file = join(b.worktree!, ...rel.split("/"));
  mkdirSync(resolve(file, ".."), { recursive: true });
  writeFileSync(file, `# ${text}\nVALUE = ${JSON.stringify(text)}\n`, "utf8");
  git(b.worktree!, "add", "-A");
  git(b.worktree!, "commit", "-qm", text);
  return git(b.worktree!, "rev-parse", "HEAD");
}

/** 제출 → verify job 시작(끝을 기다리지 않는다). */
async function submit(b: Binding, head: string): Promise<string> {
  const s = await call("ab_submit", {}, implCaller(b));
  assert.equal(s.code, "OK", `${b.taskId} submit: ${s.safeMessage}`);
  assert.equal((s.data as any).head, head);
  assert.equal(coreTask(b.taskId).state, "VERIFYING");
  return (s.data as any).jobId;
}

async function verifyJobOk(jobId: string): Promise<void> {
  const job = await waitJob(jobId);
  assert.equal(job.code, "OK", `verify job: ${job.summary}`);
}

async function dispatchVerifier(taskId: string, sha: string): Promise<Binding> {
  const d = await call("ab_dispatch", { operationId: op(), taskId, pool: "verify" });
  assert.equal(d.code, "OK", `${taskId} verify dispatch: ${d.safeMessage}`);
  const vb = binding((d.data as any).dispatchId);
  assert.equal(vb.phase, "RUNNING");
  assert.equal(vb.expectedSha, sha);
  return vb;
}

async function evidence(vb: Binding, verdict: "PASS" | "FAIL"): Promise<void> {
  const e = await call("ab_evidence", { verdict, scope: "full", notes: `L3 ${verdict}` }, { agentId: vb.agentId, cwd: vb.worktree!, workspaceId: null });
  assert.equal(e.code, "OK", e.safeMessage);
  assert.equal(binding(vb.dispatchId).phase, "FINISHED");
  const ev = coreTask(vb.taskId).evidence.filter((x: any) => x.verifier === vb.assignmentName && x.sha === vb.expectedSha);
  assert.equal(ev.length, 1);
  assert.equal(ev[0].verdict, verdict);
  assert.equal(ev[0].token, "ok");
}

async function integrate(taskId: string): Promise<any> {
  const ig = await call("ab_integrate", { operationId: op(), taskId });
  assert.equal(ig.code, "OK", ig.safeMessage);
  return waitJob((ig.data as any).jobId);
}

async function verifyPass(taskId: string, sha: string): Promise<void> {
  const vb = await dispatchVerifier(taskId, sha);
  await evidence(vb, "PASS");
}

// ---------------------------------------------------------------- L3-1 거부: deps·경로 겹침·forbid

test("L3-1 deps 미완료·경로 겹침 dispatch는 Core가 거부(REFUSED, 에이전트 0, Core 그대로) / forbid 경로 변경 제출 거부", { timeout: 300000 }, async () => {
  await plan(
    { id: "DEPA", paths: ["src/depa/"] },
    { id: "DEPB", paths: ["src/depb/"], deps: ["DEPA"] },
    { id: "OVA", paths: ["src/shared/"] },
    { id: "OVB", paths: ["src/shared/inner/"] },
    { id: "FBA", paths: ["src/fba/"], forbid: ["src/fba/locked/"] },
  );
  // deps: 선행 작업(DEPA)이 통합되지 않았다
  await refusedDispatch("DEPB", "implement", /선행 작업/);
  // 경로 겹침: OVA 진행 중에 OVB(하위 경로)
  const ova = await dispatchImpl("OVA");
  await refusedDispatch("OVB", "implement", /겹친다/);
  // forbid: 담당 경로 안이지만 수정 금지 경로를 바꾼 커밋은 제출 거부, Core는 IMPLEMENTING 그대로, verify job 없음
  const fba = await dispatchImpl("FBA");
  commit(fba, "src/fba/locked/x.py", "forbidden");
  const jobsBefore = Object.keys(readLedger(W.commonDir)!.jobs).length;
  const s = await call("ab_submit", {}, implCaller(fba));
  assert.equal(s.code, "REFUSED", s.safeMessage);
  assert.match(s.safeMessage, /수정 금지 경로/);
  assert.equal(coreTask("FBA").state, "IMPLEMENTING");
  assert.equal(coreTask("FBA").head, null);
  assert.equal(Object.keys(readLedger(W.commonDir)!.jobs).length, jobsBefore, "거부된 제출은 verify job을 시작하지 않는다");
  // 다음 시험이 slot을 쓰도록 manager가 실패로 돌린다(Core RETRY: slot을 비운다)
  for (const id of [ova.taskId, fba.taskId]) {
    const f = await call("ab_fail", { operationId: op(), taskId: id, reason: "L3 정리" });
    assert.equal(f.code, "OK", f.safeMessage);
    assert.equal(coreTask(id).state, "RETRY");
  }
});

// ---------------------------------------------------------------- L3-2 두 구현자 병렬·slot 초과·둘 다 통합

test("L3-2 두 구현자 병렬(동시 RUNNING·각자 worktree·verify job 동시) / slot 초과 dispatch 거부 / 둘 다 검증·통합", { timeout: 300000 }, async () => {
  await plan({ id: "PA", paths: ["src/pa/"] }, { id: "PB", paths: ["src/pb/"] }, { id: "PC", paths: ["src/pc/"] });
  const created = W.sdk.count("createAgent");
  // 두 dispatch를 동시에 부른다(bridge mutex가 차례로 처리하지만 두 배정 모두 성공해야 한다)
  const [da, db] = await Promise.all([
    call("ab_dispatch", { operationId: op(), taskId: "PA", pool: "implement" }),
    call("ab_dispatch", { operationId: op(), taskId: "PB", pool: "implement" }),
  ]);
  assert.equal(da.code, "OK", da.safeMessage);
  assert.equal(db.code, "OK", db.safeMessage);
  const a = binding((da.data as any).dispatchId);
  const b = binding((db.data as any).dispatchId);
  assert.equal(W.sdk.count("createAgent"), created + 2);
  assert.equal(a.phase, "RUNNING");
  assert.equal(b.phase, "RUNNING");
  assert.notEqual(a.agentId, b.agentId);
  assert.notEqual(a.worktree, b.worktree);
  assert.notEqual(a.assignmentName, b.assignmentName);
  assert.equal(coreTask("PA").state, "IMPLEMENTING");
  assert.equal(coreTask("PB").state, "IMPLEMENTING");
  // slot 초과: 구현 slot 2개가 다 찼다
  await refusedDispatch("PC", "implement", /슬롯/);
  // 두 구현자가 각자 worktree에서 커밋하고 제출 → 두 verify job이 함께 돈다
  const ha = commit(a, "src/pa/a.py", "pa");
  const hb = commit(b, "src/pb/b.py", "pb");
  const ja = await submit(a, ha);
  const jb = await submit(b, hb);
  const running = Object.values(readLedger(W.commonDir)!.jobs).filter((j) => j.state === "running" && j.kind === "verify").map((j) => j.jobId);
  assert.ok(running.includes(ja) || running.includes(jb), "verify job이 실행 중");
  await Promise.all([verifyJobOk(ja), verifyJobOk(jb)]);
  // 제출 뒤(VERIFYING) 구현 slot이 비었다(Core next의 free_slots)
  const nx = await call("ab_next", { pool: "implement" });
  assert.equal(nx.code, "OK", nx.safeMessage);
  assert.equal((nx.data as any).free_slots, IMPL_SLOTS, JSON.stringify(nx.data));
  // 검증 1명씩(medium) → READY_TO_MERGE → 통합 둘 다
  await verifyPass("PA", ha);
  await verifyPass("PB", hb);
  assert.equal(coreTask("PA").state, "READY_TO_MERGE");
  assert.equal(coreTask("PB").state, "READY_TO_MERGE");
  for (const id of ["PA", "PB"]) {
    const job = await integrate(id);
    assert.equal(job.code, "OK", `${id} integrate: ${job.summary}`);
    assert.equal(coreTask(id).state, "COMPLETED");
  }
  git(W.root, "merge-base", "--is-ancestor", ha, "integration");
  git(W.root, "merge-base", "--is-ancestor", hb, "integration");
});

// ---------------------------------------------------------------- L3-3 high-risk·hold·실패 재작업·통합

test("L3-3 승인 hold(start): 결정 전 dispatch 거부 → 답 뒤 배정 / high-risk: verify 실패 → RETRY → 다른 SHA 재제출 → verifier 2명 PASS(1명으로는 통합 불가, 3번째 거부) / hold(merge): 통합 거부 → 답 뒤 통합", { timeout: 300000 }, async () => {
  const T = "HIGH";
  await plan({ id: T, paths: ["src/high/"], risk: "high" });
  const options = [{ key: "go", label: "진행", pros: "빠르다", cons: "위험" }, { key: "stop", label: "중단", pros: "안전", cons: "늦다" }];
  // 1. hold start: 사용자 결정이 열려 있으면 시작하지 않는다
  const d1 = await call("ab_decide", { operationId: op(), action: "add", id: "DH1", title: "시작 승인", question: "HIGH를 시작해도 되나", kind: "other", tasks: [T], options, hold: "start" });
  assert.equal(d1.code, "OK", d1.safeMessage);
  await refusedDispatch(T, "implement", /사용자 결정 대기/);
  const a1 = await call("ab_decide", { operationId: op(), action: "answer", id: "DH1", choice: "go", note: "사용자 답: 진행" });
  assert.equal(a1.code, "OK", a1.safeMessage);

  // 2. 구현 1 → 제출 → verifier FAIL → RETRY
  const b1 = await dispatchImpl(T);
  const h1 = commit(b1, "src/high/h.py", "first");
  await verifyJobOk(await submit(b1, h1));
  const v1 = await dispatchVerifier(T, h1);
  await evidence(v1, "FAIL");
  assert.equal(coreTask(T).state, "RETRY");
  const retries = coreTask(T).retries;
  assert.ok(retries >= 1);
  await refusedDispatch(T, "verify", /RETRY/);

  // 3. 재작업: 같은 worktree, 다른 SHA로 재제출
  const b2 = await dispatchImpl(T);
  assert.equal(b2.worktree, b1.worktree, "재작업은 Core가 기록한 worktree를 다시 쓴다");
  const h2 = commit(b2, "src/high/h.py", "second");
  assert.notEqual(h2, h1);
  await verifyJobOk(await submit(b2, h2));
  assert.equal(coreTask(T).head, h2);

  // 4. high-risk: verifier 2명. 1명 PASS로는 VERIFYING, 통합 대상 아님
  const v2 = await dispatchVerifier(T, h2);
  await evidence(v2, "PASS");
  assert.equal(coreTask(T).state, "VERIFYING", "high는 PASS 1개로 READY_TO_MERGE가 되지 않는다");
  const early = await integrate(T);
  assert.notEqual(early.code, "OK", `검증 1명으로 통합되면 안 된다: ${early.summary}`);
  assert.match(early.summary, /VERIFYING/);
  assert.equal(coreTask(T).state, "VERIFYING");
  assert.equal(spawnSync("git", ["merge-base", "--is-ancestor", h2, "integration"], { cwd: W.root, windowsHide: true }).status, 1, "통합되지 않았다");
  const v3 = await dispatchVerifier(T, h2);
  assert.notEqual(v3.assignmentName, v2.assignmentName, "두 verifier는 다른 배정 이름");
  // 필요 수(2)를 넘는 배정은 거부
  await refusedDispatch(T, "verify", /이미 verifier 2명/);
  // 5. hold merge: 증거가 다 모이기 전에 통합만 막는 결정
  const d2 = await call("ab_decide", { operationId: op(), action: "add", id: "DH2", title: "통합 승인", question: "HIGH를 통합해도 되나", kind: "other", tasks: [T], options, hold: "merge" });
  assert.equal(d2.code, "OK", d2.safeMessage);
  await evidence(v3, "PASS");
  assert.equal(coreTask(T).state, "READY_TO_MERGE");
  const pass = coreTask(T).evidence.filter((e: any) => e.sha === h2 && e.verdict === "PASS").map((e: any) => e.verifier);
  assert.deepEqual(new Set(pass), new Set([v2.assignmentName, v3.assignmentName]));
  const integBefore = git(W.root, "rev-parse", "integration");
  const held = await integrate(T);
  assert.notEqual(held.code, "OK", `hold(merge)인데 통합됐다: ${held.summary}`);
  assert.match(held.summary, /사용자 결정 대기/);
  assert.equal(coreTask(T).state, "READY_TO_MERGE");
  assert.equal(git(W.root, "rev-parse", "integration"), integBefore, "통합 브랜치 그대로");
  const a2 = await call("ab_decide", { operationId: op(), action: "answer", id: "DH2", choice: "go", note: "사용자 답: 통합" });
  assert.equal(a2.code, "OK", a2.safeMessage);
  const done = await integrate(T);
  assert.equal(done.code, "OK", `integrate: ${done.summary}`);
  assert.equal(coreTask(T).state, "COMPLETED");
  git(W.root, "merge-base", "--is-ancestor", h2, "integration");
  assert.ok(W.injected.includes("tool:implementer") && W.injected.includes("tool:verifier"), "생성 때 역할 도구 주입");
});

// ---------------------------------------------------------------- 분리: 개발 저장소 Core 상태

test("L3-4 개발 저장소 Core 상태에 시험 작업이 없다", () => {
  let devText = "";
  try {
    devText = readFileSync(join(W.devCommon, "claude-auto", "state.json"), "utf8");
  } catch {
    devText = "";
  }
  for (const id of ["DEPA", "OVA", "FBA", "PA", "PB", "PC", "HIGH"]) assert.ok(!devText.includes(`"${id}"`), `개발 저장소 state.json에 ${id}`);
  const live = bindingsOf("HIGH").filter((b) => b.phase !== "ABANDONED");
  assert.equal(live.length, 5, "HIGH binding: 구현 2 + 검증 3(거부된 dispatch는 ABANDONED)");
});
