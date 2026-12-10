// M2-RUNNER 인수 테스트 RU-1~RU-15 (M2-DESIGN §16). 가짜 Core = runner-fixtures/fake_core.py를
// os.tmpdir() 아래 임시 <root>/.claude/hooks/{sched,verify,integrate}.py로 복사해 쓴다.
// 실제 Core·Paseo·claude를 띄우지 않고 개발 저장소의 .git/claude-auto/를 건드리지 않는다. 토큰은 가짜 값만 쓴다.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import type { ChildProcess, SpawnOptions } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { homedir, hostname, tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { childEnv, createEngineClient, InvalidArg, safeText, toToolCode } from "../server/engine-client.ts";
import type { DecideRequest, EngineClient, EngineDeps, SpawnFn } from "../server/engine-client.ts";
import type { CoreCode, CoreResult } from "../shared/contracts.ts";

const PYTHON: string = process.env.ASTERBRAID_TEST_PYTHON ?? "";
const FIXTURE: string = resolve(import.meta.dirname, "runner-fixtures", "fake_core.py");
const FENCE = "paseo:7";
const SHA_A = "a".repeat(40);
const SHA_B = "b".repeat(40);
const NAME_V = "pv-T1-0123abcd";
const NAME_I = "pi-T1-89abcdef";
const FAKE_VTOKEN = "fake-verifier-token-value";
const FAKE_MTOKEN = "fake-manager-token-value";

interface Project { tmp: string; root: string; coreDir: string; }
interface Call { script: string; argv: string[]; cwd: string; env: Record<string, string>; stdin_isatty: boolean | null; stdin: string | null; }

function requirePython(): string {
  assert.ok(PYTHON !== "" && existsSync(PYTHON), "ASTERBRAID_TEST_PYTHON이 없다(test/run.ts <python>으로 실행한다)");
  return PYTHON;
}

function mkProject(...segments: string[]): Project {
  const tmp = mkdtempSync(join(tmpdir(), "ab-ru-"));
  const root = join(tmp, ...(segments.length > 0 ? segments : ["proj"]));
  const coreDir = join(root, ".claude", "hooks");
  mkdirSync(coreDir, { recursive: true });
  mkdirSync(join(root, ".claude", "worktrees"), { recursive: true });
  for (const n of ["sched", "verify", "integrate"]) copyFileSync(FIXTURE, join(coreDir, `${n}.py`));
  return { tmp, root, coreDir };
}

function client(p: Project, deps?: EngineDeps): EngineClient {
  return createEngineClient({ root: p.root, coreDir: p.coreDir, python: requirePython(), fence: FENCE }, deps);
}

function control(p: Project, c: Record<string, unknown>): void {
  writeFileSync(join(p.root, "fake-core.json"), JSON.stringify(c), "utf8");
}

function calls(p: Project): Call[] {
  const f = join(p.root, "calls.jsonl");
  if (!existsSync(f)) return [];
  return readFileSync(f, "utf8").split("\n").filter((l) => l !== "").map((l) => JSON.parse(l) as Call);
}
function lastCall(p: Project): Call {
  const all = calls(p);
  assert.ok(all.length > 0, "가짜 Core가 불리지 않았다");
  return all[all.length - 1];
}
function envUpper(c: Call): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(c.env)) out[k.toUpperCase()] = v;
  return out;
}

function cleanup(p: Project): void {
  rmSync(join(tmpdir(), "asterbraid-paseo", projectKey(p.root)), { recursive: true, force: true });
  rmSync(p.tmp, { recursive: true, force: true });
}

function mkWorktree(p: Project, name: string): string {
  const wt = join(p.root, ".claude", "worktrees", name);
  mkdirSync(wt, { recursive: true });
  const r = spawnSync("git", ["init", "-q", wt], { encoding: "utf8", timeout: 60000 });
  assert.equal(r.status, 0, r.stderr);
  return wt;
}

function projectKey(root: string): string {
  let n = resolve(root, ".git");
  try { n = realpathSync(n); } catch { /* 없으면 resolve 값 */ }
  if (process.platform === "win32") n = n.toLowerCase();
  n = n.replace(/\\/g, "/").replace(/\/+$/, "");
  return createHash("sha256").update(hostname() + "\n" + n, "utf8").digest("hex").slice(0, 16);
}
function bridgeFile(p: Project, name: string): string {
  const dir = join(tmpdir(), "asterbraid-paseo", projectKey(p.root));
  mkdirSync(dir, { recursive: true });
  const f = join(dir, name);
  writeFileSync(f, "[]", "utf8");
  return f;
}

function alive(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}
async function waitDead(pids: number[], ms: number): Promise<number[]> {
  const until = Date.now() + ms;
  for (;;) {
    const live = pids.filter(alive);
    if (live.length === 0 || Date.now() > until) return live;
    await new Promise((r) => setTimeout(r, 100));
  }
}

function countingSpawn(): { fn: SpawnFn; count: () => number } {
  let n = 0;
  const fn: SpawnFn = (command: string, args: readonly string[], options: SpawnOptions): ChildProcess => {
    n += 1;
    return spawn(command, args, options);
  };
  return { fn, count: () => n };
}

async function withEnv<T>(vars: Record<string, string>, body: () => Promise<T>): Promise<T> {
  const saved: Record<string, string | undefined> = {};
  for (const k of Object.keys(vars)) {
    saved[k] = process.env[k];
    process.env[k] = vars[k];
  }
  try {
    return await body();
  } finally {
    for (const k of Object.keys(vars)) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  }
}

const ADD: DecideRequest & { action: "add" } = {
  action: "add", id: "D-1", title: "t", question: "q", kind: "ui", tasks: [],
  options: [{ key: "A", label: "a", pros: "p" }, { key: "B", label: "b", cons: "c" }], hold: "start", askUser: false,
};

function coreResult(code: CoreCode): CoreResult {
  return { code, exitCode: null, json: null, stdout: "", safeMessage: "", durationMs: 0 };
}

// ---------------------------------------------------------------- RU-1

test("RU-1 허용 밖 값은 spawn 없이 InvalidArg", () => {
  const p = mkProject();
  try {
    const sp = countingSpawn();
    const e = client(p, { spawn: sp.fn });
    const wt = mkWorktree(p, "w1");
    const bad: Array<[string, () => unknown]> = [
      ["ID -x", () => e.submit("-x", wt)],
      ["ID a b", () => e.fail("a b", "r")],
      ["ID 65자", () => e.handoffShow("a".repeat(65))],
      ["ID 비문자열", () => e.fail(3 as unknown as string, "r")],
      ["NAME 위반", () => e.start("T1", "implement", "worker-1")],
      ["replace NAME 위반", () => e.start("T1", "verify", NAME_V, "--force")],
      ["SHA 39자", () => e.evidence("T1", NAME_V, "PASS", "a".repeat(39), "full", "n", FAKE_VTOKEN)],
      ["SHA 대문자", () => e.startVerifyJob("T1", wt, "A".repeat(40))],
      ["pool design(next)", () => e.next("design" as unknown as "implement")],
      ["pool merge(start)", () => e.start("T1", "merge" as unknown as "implement", NAME_I)],
      ["verdict", () => e.evidence("T1", NAME_V, "SKIP" as unknown as "PASS", SHA_A, "full", "n", FAKE_VTOKEN)],
      ["reason NUL", () => e.fail("T1", "a\u0000b")],
      ["reason 빈 값", () => e.fail("T1", "")],
      ["reason 4001자", () => e.fail("T1", "가".repeat(4001))],
      ["scope 201자", () => e.evidence("T1", NAME_V, "PASS", SHA_A, "s".repeat(201), "n", FAKE_VTOKEN)],
      ["evidence 토큰 없음", () => e.evidence("T1", NAME_V, "PASS", SHA_A, "full", "n", "")],
      ["kind", () => e.decide({ ...ADD, kind: "bogus" }, null)],
      ["hold", () => e.decide({ ...ADD, hold: "now" as unknown as "start" }, null)],
      ["askUser 아님", () => e.decide({ ...ADD, askUser: "yes" as unknown as boolean }, null)],
      ["option 1개", () => e.decide({ ...ADD, options: [{ key: "A", label: "a", pros: "p" }] }, null)],
      ["option 7개", () => e.decide({ ...ADD, options: [1, 2, 3, 4, 5, 6, 7].map((n) => ({ key: `K${n}`, label: "a", pros: "p" })) }, null)],
      ["option key ':'", () => e.decide({ ...ADD, options: [{ key: "A:x", label: "a" }, { key: "B", label: "b" }] }, null)],
      ["option key 공백", () => e.decide({ ...ADD, options: [{ key: " A", label: "a" }, { key: "B", label: "b" }] }, null)],
      ["option label 빈 값", () => e.decide({ ...ADD, options: [{ key: "A", label: "" }, { key: "B", label: "b" }] }, null)],
      ["option pros NUL", () => e.decide({ ...ADD, options: [{ key: "A", label: "a", pros: "p\u0000" }, { key: "B", label: "b" }] }, null)],
      ["tasks ID", () => e.decide({ ...ADD, tasks: ["a,b"] }, null)],
      ["why without recommend", () => e.decide({ ...ADD, why: "w" }, null)],
      ["recommend without why", () => e.decide({ ...ADD, recommend: "A" }, null)],
      ["answer 토큰 빈 값", () => e.decide({ action: "answer", id: "D-1", choice: "A", note: "n" }, "")],
      ["action", () => e.decide({ action: "drop", id: "D-1" } as unknown as { action: "adopt"; id: string }, FAKE_MTOKEN)],
      ["wt 밖", () => e.submit("T1", p.tmp)],
      ["wt 깊은 폴더", () => e.sync("T1", join(wt, "sub"))],
      ["wt 상대 경로", () => e.submit("T1", "w1")],
      ["load 임시 폴더 밖", () => e.load(join(p.root, "fake-core.json"))],
      ["handoff 상대 경로", () => e.handoffWrite("T1", "note.md")],
    ];
    mkdirSync(join(wt, "sub"), { recursive: true });
    writeFileSync(join(p.root, "fake-core.json"), "{}", "utf8");
    for (const [what, fn] of bad) assert.throws(fn, InvalidArg, what);
    assert.equal(sp.count(), 0);
    assert.equal(calls(p).length, 0);
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-2

test("RU-2 '-'로 시작하는 값은 --opt=value 한 요소로 그대로 간다", async () => {
  const p = mkProject();
  try {
    const e = client(p);
    const notes = "--force --verdict=PASS";
    const r = await e.evidence("T1", NAME_V, "FAIL", SHA_A, "-full", notes, FAKE_VTOKEN);
    assert.equal(r.code, "OK");
    const c = lastCall(p);
    assert.deepEqual(c.argv, ["evidence", "T1", `--verifier=${NAME_V}`, "--verdict=FAIL", `--sha=${SHA_A}`, "--scope=-full",
      `--notes=${notes}`]);
    assert.ok(!c.argv.some((a) => a.includes(FAKE_VTOKEN)), "토큰이 argv에 있다");

    await e.start("T1", "verify", NAME_V, NAME_I);
    assert.deepEqual(lastCall(p).argv, ["start", "T1", "--pool", "verify", `--agent=${NAME_V}`, `--replace=${NAME_I}`]);
    await e.fail("T1", "-x reason");
    assert.deepEqual(lastCall(p).argv, ["fail", "T1", "--reason=-x reason"]);
    await e.next("merge");
    assert.deepEqual(lastCall(p).argv, ["next", "--pool", "merge"]);
    await e.status();
    assert.deepEqual(lastCall(p).argv, ["status", "--json"]);
    await e.ownerStatus();
    assert.deepEqual(lastCall(p).argv, ["owner", "status"]);
    await e.handoffShow("T1");
    assert.deepEqual(lastCall(p).argv, ["handoff", "show", "T1"]);
    await e.cleanupDryRun();
    assert.deepEqual(lastCall(p).argv, ["cleanup", "--dry-run"]);
    const lf = bridgeFile(p, "load.json");
    await e.load(lf);
    assert.deepEqual(lastCall(p).argv, ["load", lf]);
    const hf = bridgeFile(p, "note.md");
    await e.handoffWrite("T1", hf);
    assert.deepEqual(lastCall(p).argv, ["handoff", "write", "T1", `--file=${hf}`]);
    await e.decide({ action: "add", id: "D-1", title: "-t", question: "q?", kind: "architecture", tasks: ["T1", "T2"],
      options: [{ key: "A", label: "하나", pros: "빠르다", cons: "-비싸다" }, { key: "B", label: "-둘", cons: "느리다" }],
      recommend: "A", why: "-빠름", hold: "merge", askUser: true }, null);
    assert.deepEqual(lastCall(p).argv, ["decide", "add", "--id=D-1", "--title=-t", "--question=q?", "--kind=architecture",
      "--tasks=T1,T2", "--option=A: 하나", "--option=B: -둘", "--pros=A: 빠르다", "--cons=A: -비싸다", "--cons=B: 느리다",
      "--recommend=A", "--why=-빠름", "--hold=merge", "--ask-user"]);
    await e.decide({ ...ADD, replaces: "D-0" }, FAKE_MTOKEN);
    assert.deepEqual(lastCall(p).argv, ["decide", "add", "--id=D-1", "--title=t", "--question=q", "--kind=ui", "--tasks=",
      "--option=A: a", "--option=B: b", "--pros=A: p", "--cons=B: c", "--hold=start", "--replaces=D-0"]);
    await e.decide({ action: "answer", id: "D-1", choice: "A", note: "-사용자 답" }, FAKE_MTOKEN);
    assert.deepEqual(lastCall(p).argv, ["decide", "answer", "D-1", "--choice=A", "--note=-사용자 답", "--by=user"]);
    await e.decide({ action: "comment", id: "D-1", note: "의견" }, FAKE_MTOKEN);
    assert.deepEqual(lastCall(p).argv, ["decide", "comment", "D-1", "--note=의견", "--by=user"]);
    await e.decide({ action: "adopt", id: "D-1" }, FAKE_MTOKEN);
    assert.deepEqual(lastCall(p).argv, ["decide", "adopt", "D-1"]);
    await e.decide({ action: "cancel", id: "D-1", reason: "취소" }, FAKE_MTOKEN);
    assert.deepEqual(lastCall(p).argv, ["decide", "cancel", "D-1", "--reason=취소", "--by=user"]);
    for (const c of calls(p)) assert.ok(!c.argv.some((a) => a.includes(FAKE_MTOKEN)), "manager 토큰이 argv에 있다");
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-3

test("RU-3 coreDir 밖 스크립트·없는 스크립트·없는 python은 createEngineClient 오류", () => {
  const p = mkProject();
  const other = mkProject();
  try {
    const py = requirePython();
    assert.throws(() => createEngineClient({ root: p.root, coreDir: other.coreDir, python: py, fence: FENCE }), /core not found/);
    assert.throws(() => createEngineClient({ root: p.root, coreDir: p.root, python: py, fence: FENCE }), /core not found/);
    assert.throws(() => createEngineClient({ root: p.root, coreDir: join(p.coreDir, ".."), python: py, fence: FENCE }), /core not found/);
    unlinkSync(join(p.coreDir, "integrate.py"));
    assert.throws(() => createEngineClient({ root: p.root, coreDir: p.coreDir, python: py, fence: FENCE }), /core not found: integrate\.py/);
    copyFileSync(FIXTURE, join(p.coreDir, "integrate.py"));
    assert.throws(() => createEngineClient({ root: p.root, coreDir: p.coreDir, python: join(p.tmp, "no-python.exe"), fence: FENCE }), /core not found: python/);
    assert.throws(() => createEngineClient({ root: p.root, coreDir: p.coreDir, python: "python", fence: FENCE }), /core not found: python/);
    // 같은 폴더를 다른 표기(구분자·끝 '/')로 줘도 통과한다
    const alt = p.coreDir.replace(/\\/g, "/") + "/";
    assert.doesNotThrow(() => createEngineClient({ root: p.root, coreDir: alt, python: py, fence: FENCE }));
  } finally {
    cleanup(p);
    cleanup(other);
  }
});

// ---------------------------------------------------------------- RU-4

test("RU-4 루트 경로에 공백·한글: cwd·argv 정상, 출력 한글 왕복", async () => {
  const p = mkProject("임시 폴더", "작업 a");
  try {
    const e = client(p);
    const wt = mkWorktree(p, "작업 트리 가");
    control(p, { "sched fail": { stdout: "@echo" }, "sched submit": { stdout: "@echo" } });
    const reason = "한글 사유 — 공백 포함 ✓";
    const r = await e.fail("T1", reason);
    assert.equal(r.code, "OK", r.safeMessage);
    const j = r.json as { argv: string[]; cwd: string };
    assert.deepEqual(j.argv, ["fail", "T1", `--reason=${reason}`]);
    assert.equal(realpathSync(j.cwd), realpathSync(p.root));
    const s = await e.submit("T1", wt);
    assert.equal(s.code, "OK", s.safeMessage);
    assert.equal(realpathSync((s.json as { cwd: string }).cwd), realpathSync(wt));
    assert.ok(lastCall(p).argv.every((a) => typeof a === "string"));
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-5

test("RU-5 exit 0 + JSON은 OK(json), exit 0 + 비JSON은 BAD_OUTPUT", async () => {
  const p = mkProject();
  try {
    const e = client(p);
    control(p, {
      "sched status": { stdout: "\n {\"tasks\": [{\"id\": \"T1\", \"state\": \"READY\"}]} \n" },
      "sched owner": { stdout: "owner: none" },
      "sched cleanup": { stdout: "" },
    });
    const ok = await e.status();
    assert.equal(ok.code, "OK");
    assert.equal(ok.exitCode, 0);
    assert.deepEqual(ok.json, { tasks: [{ id: "T1", state: "READY" }] });
    assert.equal(ok.safeMessage, "");
    assert.equal(toToolCode(ok, "read"), "OK");
    const bad = await e.ownerStatus();
    assert.equal(bad.code, "BAD_OUTPUT");
    assert.equal(bad.json, null);
    assert.equal(toToolCode(bad, "read"), "ENVIRONMENT");
    const empty = await e.cleanupDryRun();
    assert.equal(empty.code, "BAD_OUTPUT");
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-6

test("RU-6 exit 2: 잠금 → BUSY, 사용자 확인 → NEEDS_USER, 그 밖 → REFUSED", async () => {
  const p = mkProject();
  try {
    const e = client(p);
    const cases: Array<[string, CoreCode]> = [
      ["[sched] 거부: 상태 잠금을 얻지 못했다(30초)", "BUSY"],
      ["[sched] 거부: 사용자 확인이 필요하다(decide answer). 이 명령은 사용자만 한다", "NEEDS_USER"],
      ["[sched] 거부: 사용자만 답하는 결정이다(user_only). 위임으로 채택하지 않는다", "NEEDS_USER"],
      ["[sched] 거부: 작업이 없다: T9", "REFUSED"],
      ["[sched] 거부: 알 수 없는 새 문구", "REFUSED"],
    ];
    for (const [stderr, code] of cases) {
      control(p, { "sched fail": { exit: 2, stderr } });
      const r = await e.fail("T1", "r");
      assert.equal(r.code, code, stderr);
      assert.equal(r.exitCode, 2);
      assert.ok(!r.safeMessage.startsWith("[sched] 거부: "), r.safeMessage);
      assert.ok(r.safeMessage.length > 0);
    }
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-7

test("RU-7 exit 1 → FAILED, spawn ENOENT → SPAWN_FAILED", async () => {
  const p = mkProject();
  try {
    control(p, { "sched fail": { exit: 1, stderr: "Traceback: boom" } });
    const r = await client(p).fail("T1", "r");
    assert.equal(r.code, "FAILED");
    assert.equal(r.exitCode, 1);
    assert.equal(toToolCode(r, "mutation"), "UNKNOWN");

    const gone = join(p.tmp, "사라진 python.exe");
    copyFileSync(requirePython(), gone);
    const e = createEngineClient({ root: p.root, coreDir: p.coreDir, python: gone, fence: FENCE });
    unlinkSync(gone);
    const s = await e.status();
    assert.equal(s.code, "SPAWN_FAILED");
    assert.equal(s.exitCode, null);
    assert.equal(toToolCode(s, "read"), "ENVIRONMENT");
    assert.equal(toToolCode(s, "mutation"), "ENVIRONMENT");
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-8

test("RU-8 무한 대기 + 시간 제한 0.5s → TIMEOUT, 자식 프로세스 종료됨", async () => {
  const p = mkProject();
  try {
    control(p, { "sched status": { sleep: 60 } });
    const started = Date.now();
    const r = await client(p, { timeoutMs: 500 }).status();
    assert.equal(r.code, "TIMEOUT");
    assert.ok(Date.now() - started < 20000, "시간 제한 뒤 바로 돌아오지 않았다");
    assert.equal(toToolCode(r, "read"), "ENVIRONMENT");
    assert.equal(toToolCode(r, "mutation"), "UNKNOWN");
    const pidFile = join(p.root, "pids-sched.json");
    if (existsSync(pidFile)) {
      const pids = JSON.parse(readFileSync(pidFile, "utf8")) as Record<string, number>;
      assert.deepEqual(await waitDead(Object.values(pids), 10000), []);
    }
  } finally {
    cleanup(p);
  }
});

test("RU-8 시간 초과는 프로세스 트리(손자 포함)를 끝낸다", async () => {
  const p = mkProject();
  try {
    control(p, { "sched status": { sleep: 60, grandchild: true } });
    const r = await client(p, { timeoutMs: 4000 }).status();
    assert.equal(r.code, "TIMEOUT");
    const pids = JSON.parse(readFileSync(join(p.root, "pids-sched.json"), "utf8")) as Record<string, number>;
    assert.ok(typeof pids.grandchild === "number");
    assert.deepEqual(await waitDead([pids.self, pids.grandchild], 10000), []);
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-9

const RU9_PARENT: Record<string, string> = {
  ASTERBRAID_USER_SESSION: "fake-session",
  asterbraid_manager_token: "fake-lower-manager",
  GITHUB_TOKEN: "fake-gh",
  PASEO_X: "fake-paseo",
  VERIFY_CONFIG: "fake-config",
  VERIFY_TIMEOUT: "77",
};

test("RU-9 자식 환경: 비밀·소유 변수 제거, VERIFY_TIMEOUT·PATH 유지, ASTERBRAID_OWNER = fence", async () => {
  const pure = childEnv({ ...RU9_PARENT, PATH: "/bin", GIT_DIR: "x", git_config_count: "1", Claude_Code: "x",
    MY_API_KEY: "x", Cookie_Jar: "x", HOME: "/h" }, { ASTERBRAID_OWNER: FENCE });
  assert.deepEqual(Object.keys(pure).sort(), ["ASTERBRAID_OWNER", "GIT_TERMINAL_PROMPT", "HOME", "PATH", "PYTHONIOENCODING",
    "PYTHONUTF8", "VERIFY_TIMEOUT"]);
  assert.equal(pure.ASTERBRAID_OWNER, FENCE);
  assert.equal(pure.PYTHONUTF8, "1");
  assert.equal(pure.PYTHONIOENCODING, "utf-8");
  assert.equal(pure.GIT_TERMINAL_PROMPT, "0");
  assert.equal(pure.VERIFY_TIMEOUT, "77");

  const p = mkProject();
  try {
    await withEnv(RU9_PARENT, async () => {
      const r = await client(p).status();
      assert.equal(r.code, "OK");
    });
    const env = envUpper(lastCall(p));
    for (const k of ["ASTERBRAID_USER_SESSION", "ASTERBRAID_MANAGER_TOKEN", "GITHUB_TOKEN", "PASEO_X", "VERIFY_CONFIG"]) {
      assert.ok(!(k in env), `${k}가 자식 환경에 있다`);
    }
    assert.equal(env.VERIFY_TIMEOUT, "77");
    assert.ok("PATH" in env);
    assert.equal(env.ASTERBRAID_OWNER, FENCE);
    assert.equal(env.PYTHONUTF8, "1");
  } finally {
    cleanup(p);
  }
});

test("RU-9 childEnv 속성: 임의 이름 집합에서 규칙표대로만 뺀다", () => {
  let seed = 12345;
  const rnd = (n: number): number => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed % n;
  };
  const parts = ["ASTERBRAID_", "CLAUDE_", "PASEO_", "VERIFY_", "GIT_", "MY_", "path", "Home", "token", "Secret", "PASSWD",
    "api_key", "APIKEY", "ACCESS_KEY", "private_key", "Credential", "cookie", "DIR", "TIMEOUT", "CONFIG", "X", "_", "Work_Tree"];
  const expectStrip = (name: string): boolean => {
    const u = name.toUpperCase();
    if (u.startsWith("ASTERBRAID_") || u.startsWith("CLAUDE_") || u.startsWith("PASEO_")) return true;
    if (["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
      "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"].includes(u)) return true;
    if (u.startsWith("VERIFY_") && u !== "VERIFY_TIMEOUT") return true;
    return ["TOKEN", "SECRET", "PASSWORD", "PASSWD", "APIKEY", "API_KEY", "ACCESS_KEY", "PRIVATE_KEY", "CREDENTIAL", "COOKIE"]
      .some((s) => u.includes(s));
  };
  const fixed = new Set(["PYTHONUTF8", "PYTHONIOENCODING", "GIT_TERMINAL_PROMPT"]);
  for (let i = 0; i < 300; i += 1) {
    const base: Record<string, string> = {};
    for (let j = 0; j < 8; j += 1) {
      let name = "";
      for (let k = 0, n = 1 + rnd(3); k < n; k += 1) name += parts[rnd(parts.length)];
      base[name] = "v";
    }
    const out = childEnv(base, {});
    for (const name of Object.keys(base)) {
      if (fixed.has(name.toUpperCase())) continue;
      assert.equal(name in out, !expectStrip(name), name);
    }
  }
});

// ---------------------------------------------------------------- RU-10

test("RU-10 토큰은 표의 호출에만: evidence는 t만, decide answer는 m만, decide add·verify job은 둘 다 없음", async () => {
  const p = mkProject();
  try {
    const wt = mkWorktree(p, "w1");
    control(p, { verify: { report: { status: "PASS", scope: "full", commit: SHA_A } } });
    const e = client(p);
    const parent = { ASTERBRAID_MANAGER_TOKEN: "fake-parent-m", ASTERBRAID_VERIFIER_TOKEN: "fake-parent-v" };
    const tokensOf = (c: Call): [string | undefined, string | undefined] => {
      const env = envUpper(c);
      return [env.ASTERBRAID_VERIFIER_TOKEN, env.ASTERBRAID_MANAGER_TOKEN];
    };
    await withEnv(parent, async () => {
      await e.evidence("T1", NAME_V, "PASS", SHA_A, "full", "n", FAKE_VTOKEN);
      assert.deepEqual(tokensOf(lastCall(p)), [FAKE_VTOKEN, undefined]);

      await e.decide({ action: "answer", id: "D-1", choice: "A", note: "n" }, FAKE_MTOKEN);
      assert.deepEqual(tokensOf(lastCall(p)), [undefined, FAKE_MTOKEN]);
      const needToken: DecideRequest[] = [
        { action: "comment", id: "D-1", note: "n" },
        { action: "adopt", id: "D-1" },
        { action: "cancel", id: "D-1", reason: "r" },
      ];
      for (const req of needToken) {
        await e.decide(req, FAKE_MTOKEN);
        assert.deepEqual(tokensOf(lastCall(p)), [undefined, FAKE_MTOKEN], req.action);
      }

      // replaces 없는 add: 토큰 m을 넘겨도 넣지 않는다(무시)
      await e.decide({ ...ADD, id: "D-2" }, FAKE_MTOKEN);
      assert.deepEqual(tokensOf(lastCall(p)), [undefined, undefined]);
      await e.decide({ ...ADD, id: "D-2" }, null);
      assert.deepEqual(tokensOf(lastCall(p)), [undefined, undefined]);
      await e.decide({ ...ADD, id: "D-3", replaces: "D-2" }, FAKE_MTOKEN);
      assert.deepEqual(tokensOf(lastCall(p)), [undefined, FAKE_MTOKEN]);

      for (const fn of [() => e.status(), () => e.fail("T1", "r"), () => e.start("T1", "verify", NAME_V)]) {
        await fn();
        assert.deepEqual(tokensOf(lastCall(p)), [undefined, undefined]);
      }

      const job = e.startVerifyJob("T1", wt, SHA_A);
      const o = await job.done;
      assert.equal(o.code, "OK", o.summary);
      const vc = calls(p).filter((c) => c.script === "verify");
      assert.equal(vc.length, 1);
      assert.deepEqual(tokensOf(vc[0]), [undefined, undefined]);
      assert.equal(envUpper(vc[0]).ASTERBRAID_OWNER, FENCE);
    });
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-11

test("RU-11 toToolCode: TIMEOUT·BAD_OUTPUT·FAILED는 읽기 ENVIRONMENT, 변경 UNKNOWN", () => {
  for (const c of ["TIMEOUT", "BAD_OUTPUT", "FAILED"] as const) {
    assert.equal(toToolCode(coreResult(c), "read"), "ENVIRONMENT", c);
    assert.equal(toToolCode(coreResult(c), "mutation"), "UNKNOWN", c);
  }
  const same: Array<[CoreCode, string]> = [["OK", "OK"], ["REFUSED", "REFUSED"], ["BUSY", "BUSY"], ["NEEDS_USER", "NEEDS_USER"],
    ["SPAWN_FAILED", "ENVIRONMENT"]];
  for (const [c, want] of same) {
    assert.equal(toToolCode(coreResult(c), "read"), want, c);
    assert.equal(toToolCode(coreResult(c), "mutation"), want, c);
  }
});

// ---------------------------------------------------------------- RU-12

test("RU-12 safeText: 비밀 가림, 홈·root 치환, 접두 제거, 1000자", () => {
  const root = join(homedir(), "Work Space", "proj");
  const bearer = "Bearer " + "abcDEF0123456789xyz";
  const sk = "sk-" + "fakeFAKE0123456789abcd";
  const gh = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1";
  const jwt = "eyJ" + "hbGciOi.eyJzdWIi.c2lnbmF0dXJl";
  const aws = "AKIA" + "ABCDEFGHIJKLMNOP";
  const opaque = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-Q";
  const sha = "0123456789abcdef0123456789abcdef01234567";
  const input = [
    `[sched] 거부: Authorization: ${bearer}`,
    `key ${sk} gh ${gh} jwt ${jwt} aws ${aws}`,
    `url https://user:fakepass@example.com/x`,
    `-----BEGIN RSA PRIVATE KEY-----`,
    `api_key = "fakevalue123"`,
    `opaque ${opaque} sha ${sha}`,
    `root ${root.toUpperCase().replace(/\\/g, "/")}${"/"}sub`,
    `home ${homedir().replace(/[\\/]/g, "\\\\")}\\\\other`,
  ].join("\n");
  const out = safeText(input, root);
  assert.ok(out.startsWith("Authorization: "), out);
  for (const secret of [bearer.slice(7), sk, gh, jwt, aws, "fakepass", "PRIVATE KEY", "fakevalue123", opaque]) {
    assert.ok(!out.includes(secret), `${secret} 남음: ${out}`);
  }
  assert.ok(out.includes("[REDACTED]"));
  assert.ok(out.includes(sha), "40자 SHA는 가리지 않는다");
  assert.ok(out.includes("<root>/sub"), out);
  assert.ok(out.includes("%USERPROFILE%"), out);
  assert.ok(!out.toLowerCase().includes(homedir().toLowerCase().replace(/\\/g, "/")), out);
  assert.ok(!out.includes(homedir()), out);

  const long = safeText("가".repeat(2000), root);
  assert.equal([...long].length, 1000);
  assert.equal(safeText("짧은 문장", root), "짧은 문장");
});

// ---------------------------------------------------------------- RU-13

test("RU-13 verify job: PASS·full·일치 OK / commit 불일치·FAIL TEST_FAILED / 없음·BLOCKED·시간 초과 ENVIRONMENT", async () => {
  const p = mkProject();
  try {
    const wt = mkWorktree(p, "w1");
    const e = client(p);
    const cases: Array<[unknown, string]> = [
      [{ status: "PASS", scope: "full", commit: SHA_A }, "OK"],
      [{ status: "PASS", scope: "full", commit: SHA_B }, "TEST_FAILED"],
      [{ status: "FAIL", scope: "full", commit: SHA_A }, "TEST_FAILED"],
      [{ status: "PASS", scope: "scoped", commit: SHA_A }, "TEST_FAILED"],
      [null, "ENVIRONMENT"],
      [{ status: "BLOCKED", scope: null, commit: null }, "ENVIRONMENT"],
    ];
    for (const [report, want] of cases) {
      control(p, { verify: { report, exit: report === null ? 2 : 0 } });
      const h = e.startVerifyJob("T1", wt, SHA_A);
      assert.match(h.jobId, /^[0-9a-f-]{36}$/);
      const o = await h.done;
      assert.equal(o.code, want, JSON.stringify(report));
      assert.ok([...o.summary].length <= 300);
      if (report !== null) assert.equal(o.report?.status, (report as { status: string }).status);
      else assert.equal(o.report, null);
    }
    const vc = calls(p).filter((c) => c.script === "verify");
    assert.deepEqual(vc[0].argv, ["--target", wt, "--force"]);
    assert.equal(realpathSync(vc[0].cwd), realpathSync(p.root));
    // 실패해도 Core(sched) 호출 없음(B-11)
    assert.equal(calls(p).filter((c) => c.script === "sched").length, 0);

    control(p, { verify: { sleep: 60 } });
    const slow = client(p, { timeoutMs: 1500 });
    const h1 = slow.startVerifyJob("T1", wt, SHA_A);
    const busy = await slow.startVerifyJob("T1", wt, SHA_A).done;
    assert.equal(busy.code, "BUSY");
    const o1 = await h1.done;
    assert.equal(o1.code, "ENVIRONMENT");
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-14

test("RU-14 integrate job: MERGED+COMPLETED OK / BUSY / CONFLICT TEST_FAILED / REJECTED REFUSED / 시간 초과 UNKNOWN", async () => {
  const p = mkProject();
  try {
    const e = client(p);
    const status = (state: string) => ({ stdout: JSON.stringify({ tasks: [{ id: "T0", state: "READY" }, { id: "T1", state }] }) });
    const cases: Array<[Record<string, unknown>, string, string | null]> = [
      [{ integrate: { stdout: "[integrate] 시작\n[integrate] MERGED: T1 - 통합했다\n" }, "sched status": status("COMPLETED") }, "OK", "MERGED"],
      [{ integrate: { stdout: "[integrate] MERGED: T1 - 통합했다\n" }, "sched status": status("MERGING") }, "UNKNOWN", "MERGED"],
      [{ integrate: { exit: 2, stdout: "[integrate] BUSY: T1 - 다른 통합이 진행 중이다\n" } }, "BUSY", "BUSY"],
      [{ integrate: { exit: 2, stdout: "[integrate] CONFLICT: T1 - 충돌\n" } }, "TEST_FAILED", "CONFLICT"],
      [{ integrate: { exit: 2, stdout: "[integrate] FAIL: T1 - 테스트 실패\n" } }, "TEST_FAILED", "FAIL"],
      [{ integrate: { exit: 2, stdout: "[integrate] REJECTED: T1 - 검증 안 됨\n" } }, "REFUSED", "REJECTED"],
      [{ integrate: { exit: 2, stdout: "[integrate] STALE: T1 - 바뀜\n" } }, "REFUSED", "STALE"],
      [{ integrate: { exit: 2, stdout: "[integrate] BLOCKED: 설정\n" } }, "REFUSED", "BLOCKED"],
      [{ integrate: { exit: 1, stdout: "Traceback\n" } }, "UNKNOWN", null],
    ];
    for (const [ctrl, want, st] of cases) {
      control(p, ctrl);
      const o = await e.startIntegrateJob("T1").done;
      assert.equal(o.code, want, JSON.stringify(ctrl));
      assert.equal(o.integrateStatus, st);
      assert.ok([...o.summary].length <= 300);
    }
    const ic = calls(p).filter((c) => c.script === "integrate");
    assert.deepEqual(ic[0].argv, ["T1"]);
    assert.ok(!("ASTERBRAID_MANAGER_TOKEN" in envUpper(ic[0])));

    control(p, { integrate: { sleep: 60 } });
    const slow = client(p, { timeoutMs: 1500 });
    const h = slow.startIntegrateJob("T1");
    const busy = await slow.startIntegrateJob("T2").done;
    assert.equal(busy.code, "BUSY");
    const o = await h.done;
    assert.equal(o.code, "UNKNOWN");
    assert.match(o.summary, /sched recover/);
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-15

test("RU-15 stdin: 가짜 Core에서 isatty False, 읽기 즉시 EOF", async () => {
  const p = mkProject();
  try {
    const r = await client(p, { timeoutMs: 20000 }).status();
    assert.equal(r.code, "OK");
    const c = lastCall(p);
    assert.equal(c.stdin_isatty, false);
    assert.equal(c.stdin, "");
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-16 (REV2 §R2-H)

test("RU-16 manager 토큰이 필요한 decide에 null이면 spawn 0, InvalidArg", () => {
  const p = mkProject();
  try {
    const sp = countingSpawn();
    const e = client(p, { spawn: sp.fn });
    const reqs: DecideRequest[] = [
      { action: "answer", id: "D-1", choice: "A", note: "n" },
      { action: "comment", id: "D-1", note: "n" },
      { action: "adopt", id: "D-1" },
      { action: "cancel", id: "D-1", reason: "r" },
      { ...ADD, replaces: "D-0" },
    ];
    for (const req of reqs) {
      assert.throws(() => e.decide(req, null),
        (err: unknown) => err instanceof InvalidArg && /manager token 필요/.test(err.message), req.action);
    }
    assert.equal(sp.count(), 0);
    assert.equal(calls(p).length, 0);
  } finally {
    cleanup(p);
  }
});

// ---------------------------------------------------------------- RU-17 (REV2 §R2-H)

test("RU-17 job 내부 오류: done은 reject하지 않고 verify ENVIRONMENT / integrate UNKNOWN", async () => {
  const p = mkProject();
  try {
    const wt = mkWorktree(p, "w1");
    const throwing: SpawnFn = () => { throw new Error("spawn boom"); };
    const noSpawn = client(p, { spawn: throwing });
    assert.equal((await noSpawn.startVerifyJob("T1", wt, SHA_A).done).code, "ENVIRONMENT");
    assert.equal((await noSpawn.startIntegrateJob("T1").done).code, "UNKNOWN");

    const badClock = client(p, { now: () => { throw new Error("clock boom"); } });
    const v = badClock.startVerifyJob("T1", wt, SHA_A);
    const i = badClock.startIntegrateJob("T1");
    await assert.doesNotReject(v.done);
    await assert.doesNotReject(i.done);
    assert.equal((await v.done).code, "ENVIRONMENT");
    assert.equal((await i.done).code, "UNKNOWN");
    // 실패 뒤 실행 중 표시가 풀려 다음 job을 막지 않는다
    control(p, { verify: { report: { status: "PASS", scope: "full", commit: SHA_A } } });
    const again = badClock.startVerifyJob("T1", wt, SHA_A);
    assert.equal((await again.done).code, "ENVIRONMENT"); // BUSY가 아니다
    assert.equal((await client(p).startVerifyJob("T1", wt, SHA_A).done).code, "OK");

    // 보고서 읽기 예외(보고서 자리가 폴더)
    control(p, { verify: { exit: 0 } });
    const gp = spawnSync("git", ["-C", wt, "rev-parse", "--git-path", "claude-verify-report.json"], { encoding: "utf8", timeout: 60000 });
    const reportPath = resolve(wt, gp.stdout.trim());
    rmSync(reportPath, { force: true });
    mkdirSync(reportPath, { recursive: true });
    const o = await client(p).startVerifyJob("T1", wt, SHA_A).done;
    assert.equal(o.code, "ENVIRONMENT");
    assert.equal(o.report, null);
  } finally {
    cleanup(p);
  }
});

test("REV2 target은 받은 CoreTarget이고 deps는 정한 키만 받는다", () => {
  const p = mkProject();
  try {
    const t = { root: p.root, coreDir: p.coreDir, python: requirePython(), fence: FENCE };
    const e = createEngineClient(t);
    assert.deepEqual(e.target, t);
    assert.throws(() => createEngineClient(t, { spawnz: () => null }), /unknown engine deps key/);
    assert.throws(() => createEngineClient(t, { timeoutMs: 0 }), /timeoutMs/);
  } finally {
    cleanup(p);
  }
});
