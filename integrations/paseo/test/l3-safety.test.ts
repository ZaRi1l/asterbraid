// L3 안전 시험(M4-SAFETY, M0-PLAN §8.4, M2-DESIGN §15): createBridge + fake-sdk + 실제 engine-client + 복사한 제품 Core + git 임시 저장소.
// 실제 Paseo·claude·agy·codex를 띄우지 않는다. 사람(사용자 세션·결정 답)과 에이전트(구현자 커밋·검증 판정)는 시험이 흉내 낸다.
// 검사: 경로 겹침·forbid·deps·슬롯 초과 거부, 두 구현자 병렬, high-risk 2 verifier, 승인 hold(start·merge),
//       verify 실패 → RETRY → 다른 SHA 재제출 → PASS → 통합. 각 거부·전이는 Core가 정하고 bridge는 그대로 전한다.
// 시간: 시나리오마다 자기 임시 저장소·bridge를 만들고 세 시나리오를 함께 돌린다(Promise.allSettled). Core·git 호출이 대부분이다.
import { test } from "node:test";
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
const OPTIONS = [{ key: "go", label: "진행", pros: "빠르다", cons: "위험" }, { key: "stop", label: "중단", pros: "안전", cons: "늦다" }];

function git(cwd: string, ...args: string[]): string {
  const r = spawnSync("git", args, { cwd, encoding: "utf8", windowsHide: true });
  if (r.status !== 0) throw new Error(`git ${args.join(" ")}: ${r.stderr}`);
  return r.stdout.trim();
}

function isAncestor(root: string, sha: string, ref: string): boolean {
  const r = spawnSync("git", ["merge-base", "--is-ancestor", sha, ref], { cwd: root, windowsHide: true });
  if (r.status !== 0 && r.status !== 1) throw new Error(`git merge-base exit ${r.status}`);
  return r.status === 0;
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

type Spec = { id: string; paths: string[]; forbid?: string[]; deps?: string[]; risk?: "low" | "medium" | "high" };

/** 시나리오 하나의 임시 저장소(제품 Core, owner paseo) + attach한 bridge + 도구 호출 도우미. */
class World {
  python!: string;
  base!: string;
  root!: string;
  commonDir!: string;
  h!: HostHooks;
  sdk = new FakeSdk();
  mgr!: CallerContext;
  managerToken!: string;
  injected: string[] = [];
  private opn = 0;

  static async make(tag: string): Promise<World> {
    const w = new World();
    const python = process.env.ASTERBRAID_TEST_PYTHON;
    assert.ok(python, "ASTERBRAID_TEST_PYTHON(run.ts가 넣는다)");
    w.python = python;
    w.base = mkdtempSync(join(tmpdir(), `ab-l3-${tag}-`));
    const root = (w.root = join(w.base, "저장소 root"));
    try {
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
      // 사용자 설정: 구현 slot 2개(owner를 넘기기 전에 사용자가 직접)
      sched(python, root, ["limit", "implement", String(IMPL_SLOTS)]);
      if (git(root, "status", "--porcelain") !== "") {
        git(root, "add", "-A");
        git(root, "commit", "-qm", "init state");
      }
      w.commonDir = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir");

      // 사용자 세션(시험 전용: 상태 파일에 직접) → owner acquire paseo. 토큰은 이 시험의 메모리에만.
      const statePath = join(w.commonDir, "claude-auto", "state.json");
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
      w.managerToken = owner.manager_token;

      // attach 파일 → manager openBefore(attach label) → bridge가 소비
      w.h = createBridge({ liveGate: null, hostTools: (role) => [`tool:${role}`] });
      const nonce = randomBytes(16).toString("hex");
      const { attachDir } = ledgerPaths(w.commonDir);
      mkdirSync(attachDir, { recursive: true });
      writeFileSync(join(attachDir, `${nonce}.json`), JSON.stringify({
        schema: 1, nonce, fence: owner.fence, epoch: owner.epoch, managerToken: owner.manager_token, python,
        coreDir: join(root, ".claude", "hooks"), root, createdAt: new Date().toISOString(),
      }), "utf8");
      const opened = await w.h.openBefore({ agentId: MGR, cwd: root, purpose: "interactive", labels: { asterbraid_attach: nonce }, tools: [], appendSystemPrompt: [] }, w.sdk);
      assert.ok(opened?.tools.includes("tool:manager"), "attach 소비 후 manager 도구");
      w.sdk.onCreate = async (req) => {
        const r = await w.h.openBefore({ agentId: req.agentId, cwd: req.workspaceId.replace(/^ws:/, ""), purpose: "interactive", labels: req.labels, tools: [], appendSystemPrompt: [] }, w.sdk);
        w.injected.push(...(r?.tools ?? []));
      };
      w.mgr = { agentId: MGR, cwd: root, workspaceId: null };
      return w;
    } catch (e) {
      w.dispose();
      throw e;
    }
  }

  dispose(): void {
    this.h?.dispose();
    rmSync(this.base, { recursive: true, force: true });
  }

  op(): string {
    return `op-l3-${String(++this.opn).padStart(4, "0")}`;
  }

  async call(name: string, input: Record<string, unknown>, caller: CallerContext = this.mgr): Promise<ToolResult> {
    const r = await this.h.runTool(name, input, caller, this.sdk);
    assert.ok(!JSON.stringify(r).includes(this.managerToken), `${name} 응답에 manager 토큰`);
    return r;
  }

  /** Core 작업 상태. 읽기 전용으로 상태 파일을 직접 읽는다(Core는 os.replace로 바꿔 쓴다. sched status 프로세스보다 빠르다). */
  coreTask(id: string): any {
    return JSON.parse(readFileSync(join(this.commonDir, "claude-auto", "state.json"), "utf8")).tasks[id];
  }

  binding(id: string): Binding {
    return readLedger(this.commonDir)!.dispatches[id];
  }

  bindingsOf(taskId: string): Binding[] {
    return Object.values(readLedger(this.commonDir)!.dispatches).filter((b) => b.taskId === taskId);
  }

  async waitJob(jobId: string): Promise<any> {
    for (let i = 0; i < 1500; i++) {
      const r = await this.call("ab_job", { jobId });
      assert.equal(r.code, "OK", r.safeMessage);
      const job = (r.data as any).job;
      if (job.state === "done") return job;
      await sleep(200);
    }
    throw new Error(`job ${jobId} 시간 초과`);
  }

  async plan(...specs: Spec[]): Promise<void> {
    const tasks = specs.map((s) => ({ title: `L3 ${s.id}`, criteria: "테스트 통과", profile: "standard", ...s }));
    const r = await this.call("ab_plan_add", { operationId: this.op(), tasks });
    assert.equal(r.code, "OK", r.safeMessage);
    for (const s of specs) assert.equal(this.coreTask(s.id).state, "READY", `${s.id}는 READY`);
  }

  async decide(input: Record<string, unknown>): Promise<void> {
    const r = await this.call("ab_decide", { operationId: this.op(), ...input });
    assert.equal(r.code, "OK", r.safeMessage);
  }

  async dispatchImpl(taskId: string): Promise<Binding> {
    const d = await this.call("ab_dispatch", { operationId: this.op(), taskId, pool: "implement" });
    assert.equal(d.code, "OK", `${taskId} dispatch: ${d.safeMessage}`);
    const b = this.binding((d.data as any).dispatchId);
    assert.equal(b.phase, "RUNNING");
    assert.equal(this.coreTask(taskId).state, "IMPLEMENTING");
    return b;
  }

  /** 거부 dispatch: REFUSED + 사유, Core 상태·배정 그대로, 에이전트 생성·발송 0, binding이 남으면 ABANDONED. */
  async refusedDispatch(taskId: string, pool: "implement" | "verify", why: RegExp): Promise<void> {
    const before = this.coreTask(taskId);
    const created = this.sdk.count("createAgent");
    const sent = this.sdk.count("send");
    const d = await this.call("ab_dispatch", { operationId: this.op(), taskId, pool });
    assert.equal(d.code, "REFUSED", `${taskId} ${pool}: ${d.code} ${d.safeMessage}`);
    assert.match(d.safeMessage, why);
    assert.equal(this.sdk.count("createAgent"), created, "거부된 dispatch는 에이전트를 만들지 않는다");
    assert.equal(this.sdk.count("send"), sent, "거부된 dispatch는 발송하지 않는다");
    const after = this.coreTask(taskId);
    assert.equal(after.state, before.state, "Core 상태 그대로");
    assert.equal(after.agent, before.agent, "Core 구현 배정 그대로");
    assert.deepEqual(after.verifiers ?? [], before.verifiers ?? [], "Core verifier 배정 그대로");
    const id = (d.data as any)?.dispatchId;
    if (id) assert.equal(this.binding(id).phase, "ABANDONED");
  }

  /** 구현자 흉내: worktree에서 파일을 쓰고 커밋. */
  commit(b: Binding, rel: string, text: string): string {
    const file = join(b.worktree!, ...rel.split("/"));
    mkdirSync(resolve(file, ".."), { recursive: true });
    writeFileSync(file, `# ${text}\nVALUE = ${JSON.stringify(text)}\n`, "utf8");
    git(b.worktree!, "add", "-A");
    git(b.worktree!, "commit", "-qm", text);
    return git(b.worktree!, "rev-parse", "HEAD");
  }

  implCaller(b: Binding): CallerContext {
    return { agentId: b.agentId, cwd: b.worktree!, workspaceId: null };
  }

  /** 제출 → verify job 시작(끝을 기다리지 않는다). job ID를 돌려준다. */
  async submit(b: Binding, head: string): Promise<string> {
    const s = await this.call("ab_submit", {}, this.implCaller(b));
    assert.equal(s.code, "OK", `${b.taskId} submit: ${s.safeMessage}`);
    assert.equal((s.data as any).head, head);
    assert.equal(this.coreTask(b.taskId).state, "VERIFYING");
    assert.equal(typeof (s.data as any).jobId, "string");
    return (s.data as any).jobId;
  }

  async verifyJobOk(jobId: string): Promise<void> {
    const job = await this.waitJob(jobId);
    assert.equal(job.code, "OK", `verify job: ${job.summary}`);
  }

  async dispatchVerifier(taskId: string, sha: string): Promise<Binding> {
    const d = await this.call("ab_dispatch", { operationId: this.op(), taskId, pool: "verify" });
    assert.equal(d.code, "OK", `${taskId} verify dispatch: ${d.safeMessage}`);
    const vb = this.binding((d.data as any).dispatchId);
    assert.equal(vb.phase, "RUNNING");
    assert.equal(vb.expectedSha, sha);
    return vb;
  }

  async evidence(vb: Binding, verdict: "PASS" | "FAIL"): Promise<void> {
    const e = await this.call("ab_evidence", { verdict, scope: "full", notes: `L3 ${verdict}` }, { agentId: vb.agentId, cwd: vb.worktree!, workspaceId: null });
    assert.equal(e.code, "OK", e.safeMessage);
    assert.equal(this.binding(vb.dispatchId).phase, "FINISHED");
    const ev = this.coreTask(vb.taskId).evidence.filter((x: any) => x.verifier === vb.assignmentName && x.sha === vb.expectedSha);
    assert.equal(ev.length, 1);
    assert.equal(ev[0].verdict, verdict);
    assert.equal(ev[0].token, "ok");
  }

  async integrate(taskId: string): Promise<any> {
    const ig = await this.call("ab_integrate", { operationId: this.op(), taskId });
    assert.equal(ig.code, "OK", ig.safeMessage);
    return this.waitJob((ig.data as any).jobId);
  }

  /** 개발 저장소 Core 상태에 이 시나리오의 작업 ID가 없다(제품 Core는 임시 저장소에서만 돌았다). */
  assertDevUntouched(ids: string[]): void {
    const devCommon = git(resolve(import.meta.dirname), "rev-parse", "--path-format=absolute", "--git-common-dir");
    let devText = "";
    try {
      devText = readFileSync(join(devCommon, "claude-auto", "state.json"), "utf8");
    } catch {
      devText = "";
    }
    for (const id of ids) assert.ok(!devText.includes(`"${id}"`), `개발 저장소 state.json에 ${id}`);
  }
}

async function scenario(tag: string, body: (w: World) => Promise<void>): Promise<void> {
  const w = await World.make(tag);
  try {
    await body(w);
  } finally {
    w.dispose();
  }
}

type Scenario = { name: string; tag: string; body: (w: World) => Promise<void> };

const SCENARIOS: Scenario[] = [
  // ------------------------------------------------------------ L3-1 거부: deps·경로 겹침·forbid
  { name: "L3-1 deps 미완료·경로 겹침 dispatch는 Core가 거부(REFUSED, 에이전트 0, Core 그대로) / forbid 경로 변경 제출 거부(verify job 없음)",
    tag: "refuse", body: async (w) => {
      await w.plan(
        { id: "DEPA", paths: ["src/depa/"] },
        { id: "DEPB", paths: ["src/depb/"], deps: ["DEPA"] },
        { id: "OVA", paths: ["src/shared/"] },
        { id: "OVB", paths: ["src/shared/inner/"] },
        { id: "FBA", paths: ["src/fba/"], forbid: ["src/fba/locked/"] },
      );
      // deps: 선행 작업(DEPA)이 통합되지 않았다
      await w.refusedDispatch("DEPB", "implement", /선행 작업/);
      // 경로 겹침: OVA 진행 중에 OVB(하위 경로)
      await w.dispatchImpl("OVA");
      await w.refusedDispatch("OVB", "implement", /겹친다/);
      // forbid: 담당 경로 안이지만 수정 금지 경로를 바꾼 커밋은 제출 거부. Core는 IMPLEMENTING 그대로, verify job 없음
      const fba = await w.dispatchImpl("FBA");
      w.commit(fba, "src/fba/locked/x.py", "forbidden");
      const jobsBefore = Object.keys(readLedger(w.commonDir)!.jobs).length;
      const s = await w.call("ab_submit", {}, w.implCaller(fba));
      assert.equal(s.code, "REFUSED", s.safeMessage);
      assert.match(s.safeMessage, /수정 금지 경로/);
      assert.equal(w.coreTask("FBA").state, "IMPLEMENTING");
      assert.equal(w.coreTask("FBA").head, null);
      assert.equal(Object.keys(readLedger(w.commonDir)!.jobs).length, jobsBefore, "거부된 제출은 verify job을 시작하지 않는다");
      w.assertDevUntouched(["DEPA", "DEPB", "OVA", "OVB", "FBA"]);
    } },

  // ------------------------------------------------------------ L3-2 두 구현자 병렬·slot 초과·둘 다 통합
  { name: "L3-2 두 구현자 병렬(동시 RUNNING·각자 worktree, verify job 동시) / slot 초과 dispatch 거부 / 둘 다 검증·통합",
    tag: "parallel", body: async (w) => {
      await w.plan({ id: "PA", paths: ["src/pa/"] }, { id: "PB", paths: ["src/pb/"] }, { id: "PC", paths: ["src/pc/"] });
      // 두 dispatch를 동시에 부른다(bridge mutex가 차례로 처리하고 두 배정 모두 성공한다)
      const [da, db] = await Promise.all([
        w.call("ab_dispatch", { operationId: w.op(), taskId: "PA", pool: "implement" }),
        w.call("ab_dispatch", { operationId: w.op(), taskId: "PB", pool: "implement" }),
      ]);
      assert.equal(da.code, "OK", da.safeMessage);
      assert.equal(db.code, "OK", db.safeMessage);
      const a = w.binding((da.data as any).dispatchId);
      const b = w.binding((db.data as any).dispatchId);
      assert.equal(w.sdk.count("createAgent"), 2);
      assert.equal(a.phase, "RUNNING");
      assert.equal(b.phase, "RUNNING");
      assert.notEqual(a.agentId, b.agentId);
      assert.notEqual(a.worktree, b.worktree);
      assert.notEqual(a.assignmentName, b.assignmentName);
      assert.equal(w.coreTask("PA").state, "IMPLEMENTING");
      assert.equal(w.coreTask("PB").state, "IMPLEMENTING");
      // slot 초과: 구현 slot 2개가 다 찼다
      await w.refusedDispatch("PC", "implement", /슬롯/);
      // 두 구현자가 각자 worktree에서 커밋하고 제출 → 두 verify job을 함께 기다린다
      const ha = w.commit(a, "src/pa/a.py", "pa");
      const hb = w.commit(b, "src/pb/b.py", "pb");
      const ja = await w.submit(a, ha);
      const jb = await w.submit(b, hb);
      assert.notEqual(ja, jb);
      await Promise.all([w.verifyJobOk(ja), w.verifyJobOk(jb)]);
      // 제출 뒤(VERIFYING) 구현 slot이 비었다(Core next의 free_slots)
      const nx = await w.call("ab_next", { pool: "implement" });
      assert.equal(nx.code, "OK", nx.safeMessage);
      assert.equal((nx.data as any).free_slots, IMPL_SLOTS, JSON.stringify(nx.data));
      // 검증 1명씩(medium) → READY_TO_MERGE → 둘 다 통합
      await w.evidence(await w.dispatchVerifier("PA", ha), "PASS");
      await w.evidence(await w.dispatchVerifier("PB", hb), "PASS");
      assert.equal(w.coreTask("PA").state, "READY_TO_MERGE");
      assert.equal(w.coreTask("PB").state, "READY_TO_MERGE");
      for (const id of ["PA", "PB"]) {
        const job = await w.integrate(id);
        assert.equal(job.code, "OK", `${id} integrate: ${job.summary}`);
        assert.equal(w.coreTask(id).state, "COMPLETED");
      }
      assert.ok(isAncestor(w.root, ha, "integration"));
      assert.ok(isAncestor(w.root, hb, "integration"));
      w.assertDevUntouched(["PA", "PB", "PC"]);
    } },

  // ------------------------------------------------------------ L3-3 high-risk·hold·실패 재작업·통합
  { name: "L3-3 승인 hold(start) 결정 전 dispatch 거부 → 답 뒤 배정 / high-risk: verify FAIL → RETRY → 다른 SHA 재제출 → verifier 2명 PASS(1명으로는 통합 불가, 3번째 배정 거부) / hold(merge) 통합 거부 → 답 뒤 통합",
    tag: "high", body: async (w) => {
      const T = "HIGH";
      await w.plan({ id: T, paths: ["src/high/"], risk: "high" });
      // 1. hold start: 사용자 결정이 열려 있으면 시작하지 않는다
      await w.decide({ action: "add", id: "DH1", title: "시작 승인", question: "HIGH를 시작해도 되나", kind: "other", tasks: [T], options: OPTIONS, hold: "start" });
      await w.refusedDispatch(T, "implement", /사용자 결정 대기/);
      await w.decide({ action: "answer", id: "DH1", choice: "go", note: "사용자 답: 진행" });

      // 2. 구현 1 → 제출 → verifier FAIL → RETRY
      const b1 = await w.dispatchImpl(T);
      const h1 = w.commit(b1, "src/high/h.py", "first");
      await w.verifyJobOk(await w.submit(b1, h1));
      await w.evidence(await w.dispatchVerifier(T, h1), "FAIL");
      assert.equal(w.coreTask(T).state, "RETRY");
      assert.ok(w.coreTask(T).retries >= 1);
      await w.refusedDispatch(T, "verify", /RETRY/);

      // 3. 재작업: 같은 worktree, 다른 SHA로 재제출
      const b2 = await w.dispatchImpl(T);
      assert.equal(b2.worktree, b1.worktree, "재작업은 Core가 기록한 worktree를 다시 쓴다");
      const h2 = w.commit(b2, "src/high/h.py", "second");
      assert.notEqual(h2, h1);
      await w.verifyJobOk(await w.submit(b2, h2));
      assert.equal(w.coreTask(T).head, h2);

      // 4. high-risk: verifier 2명. PASS 1개로는 VERIFYING이고 통합되지 않는다
      const v2 = await w.dispatchVerifier(T, h2);
      await w.evidence(v2, "PASS");
      assert.equal(w.coreTask(T).state, "VERIFYING", "high는 PASS 1개로 READY_TO_MERGE가 되지 않는다");
      const early = await w.integrate(T);
      assert.notEqual(early.code, "OK", `검증 1명으로 통합되면 안 된다: ${early.summary}`);
      assert.match(early.summary, /VERIFYING/);
      assert.equal(w.coreTask(T).state, "VERIFYING");
      assert.ok(!isAncestor(w.root, h2, "integration"), "통합되지 않았다");
      const v3 = await w.dispatchVerifier(T, h2);
      assert.notEqual(v3.assignmentName, v2.assignmentName, "두 verifier는 다른 배정 이름");
      // 필요 수(2)를 넘는 배정은 거부
      await w.refusedDispatch(T, "verify", /이미 verifier 2명/);

      // 5. hold merge: 통합만 막는 결정(검증은 계속된다)
      await w.decide({ action: "add", id: "DH2", title: "통합 승인", question: "HIGH를 통합해도 되나", kind: "other", tasks: [T], options: OPTIONS, hold: "merge" });
      await w.evidence(v3, "PASS");
      assert.equal(w.coreTask(T).state, "READY_TO_MERGE");
      const pass = w.coreTask(T).evidence.filter((e: any) => e.sha === h2 && e.verdict === "PASS").map((e: any) => e.verifier);
      assert.deepEqual(new Set(pass), new Set([v2.assignmentName, v3.assignmentName]));
      const integBefore = git(w.root, "rev-parse", "integration");
      const held = await w.integrate(T);
      assert.notEqual(held.code, "OK", `hold(merge)인데 통합됐다: ${held.summary}`);
      assert.match(held.summary, /사용자 결정 대기/);
      assert.equal(w.coreTask(T).state, "READY_TO_MERGE");
      assert.equal(git(w.root, "rev-parse", "integration"), integBefore, "통합 브랜치 그대로");
      await w.decide({ action: "answer", id: "DH2", choice: "go", note: "사용자 답: 통합" });
      const done = await w.integrate(T);
      assert.equal(done.code, "OK", `integrate: ${done.summary}`);
      assert.equal(w.coreTask(T).state, "COMPLETED");
      assert.ok(isAncestor(w.root, h2, "integration"));

      assert.ok(w.injected.includes("tool:implementer") && w.injected.includes("tool:verifier"), "생성 때 역할 도구 주입");
      const live = w.bindingsOf(T).filter((b) => b.phase !== "ABANDONED");
      assert.equal(live.length, 5, "HIGH binding: 구현 2 + 검증 3(거부된 dispatch는 ABANDONED)");
      w.assertDevUntouched([T]);
    } },
];

// 세 시나리오는 저장소·bridge가 따로라 함께 돌린다(벽시계 시간을 줄인다). 하나라도 실패하면 이름과 사유를 모두 적고 실패한다.
test("L3 안전 시험: 거부(deps·겹침·forbid·slot)·병렬 구현·high 2 verifier·승인 hold·실패 재작업 통합(실제 Core·git·fake-sdk)", { timeout: 420000 }, async (t) => {
  const started = Date.now();
  const results = await Promise.allSettled(SCENARIOS.map(async (s) => {
    const t0 = Date.now();
    await scenario(s.tag, s.body);
    t.diagnostic(`PASS ${s.name} (${Date.now() - t0}ms)`);
  }));
  const failed = results.map((r, i) => ({ r, s: SCENARIOS[i] })).filter((x) => x.r.status === "rejected");
  for (const { r, s } of failed) t.diagnostic(`FAIL ${s.name}: ${String((r as PromiseRejectedResult).reason?.stack ?? (r as PromiseRejectedResult).reason)}`);
  t.diagnostic(`L3 합계 ${Date.now() - started}ms`);
  if (failed.length) {
    const first = (failed[0].r as PromiseRejectedResult).reason;
    throw new Error(`L3 시나리오 실패 ${failed.length}/${SCENARIOS.length}: ${failed.map((x) => x.s.name.split(" ")[0]).join(", ")}\n${String(first?.stack ?? first)}`);
  }
});
