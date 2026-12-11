// attach.ts 인수 테스트 AT-1~AT-7. 가짜 engineFactory·git 포트, 임시 폴더. 토큰은 가짜 값.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { consumeAttach } from "../server/attach.ts";
import type { AttachDeps, AttachResult } from "../server/attach.ts";
import { createMutex } from "../server/events.ts";
import { ledgerPaths, readLedger } from "../server/ledger.ts";
import { FakeEngine, fakeGit, makeFixture, putBinding, SHARED } from "./fake-sdk.ts";
import type { Fixture } from "./fake-sdk.ts";
import type { DispatchPhase } from "../shared/contracts.ts";

const TOKEN = "fake-manager-token-AT";
const NONCE1 = "a".repeat(32);

function attachDir(f: Fixture): string {
  return ledgerPaths(f.commonDir).attachDir;
}

function writeAttach(f: Fixture, over: Record<string, unknown> = {}, nonce = NONCE1): string {
  mkdirSync(attachDir(f), { recursive: true });
  const body = {
    schema: 1, nonce, fence: "paseo:1", epoch: 1, managerToken: TOKEN, python: process.execPath,
    coreDir: join(f.root, ".claude", "hooks"), root: f.root, createdAt: new Date("2026-12-10T00:00:00Z").toISOString(), ...over,
  };
  const file = join(attachDir(f), `${nonce}.json`);
  writeFileSync(file, JSON.stringify(body));
  return file;
}

interface Harness { deps: AttachDeps; registered: AttachResult[]; engines: FakeEngine[] }

function harness(f: Fixture, over: Partial<AttachDeps> = {}, owner: Record<string, unknown> = { kind: "paseo", epoch: 1, fence: "paseo:1" }): Harness {
  const registered: AttachResult[] = [];
  const engines: FakeEngine[] = [];
  const git = fakeGit({
    async revParse(_cwd, args) {
      if (args.includes("--show-toplevel")) return f.root;
      return f.commonDir;
    },
  });
  const mutex = createMutex();
  const deps: AttachDeps = {
    now: () => new Date("2026-12-10T00:01:00Z"),
    git,
    engineFactory: (t) => {
      const e = new FakeEngine(t);
      e.owner = owner;
      engines.push(e);
      return e as unknown as ReturnType<AttachDeps["engineFactory"]>;
    },
    isLaunchAllowed: () => true,
    rolePrompt: () => ({ ok: true, parts: ["manager 본문", "manager overlay"] }),
    hostTools: (role) => [`tool:${role}`],
    register: (r) => registered.push(r),
    withMutex: (_k, fn) => mutex.run(fn),
    ...over,
  };
  return { deps, registered, engines };
}

function request(f: Fixture, nonce: string = NONCE1) {
  return { agentId: "mgr-new", cwd: f.root, purpose: "interactive", labels: { asterbraid_attach: nonce }, tools: ["host"], appendSystemPrompt: ["x"] };
}

function ack(f: Fixture, nonce = NONCE1): Record<string, unknown> | null {
  const p = join(attachDir(f), `${nonce}.ack.json`);
  return existsSync(p) ? JSON.parse(readFileSync(p, "utf8")) : null;
}

test("AT-1 정상 attach 파일 + owner paseo → ledger attach, 파일 삭제, ack ok, 도구·지침 반환, 토큰은 메모리만", async () => {
  const f = makeFixture({ withLedger: false });
  try {
    const file = writeAttach(f);
    const h = harness(f);
    const out = await consumeAttach(h.deps, request(f));
    assert.ok(!existsSync(file));
    assert.deepEqual(ack(f), { status: "ok", managerAgentId: "mgr-new" });
    assert.deepEqual(out.tools, ["host", "tool:manager"]);
    assert.deepEqual(out.appendSystemPrompt, ["x", "manager 본문", "manager overlay"]);
    const l = readLedger(f.commonDir)!;
    assert.equal(l.attach!.managerAgentId, "mgr-new");
    assert.equal(l.attach!.fence, "paseo:1");
    assert.equal(l.attach!.gitBaseline, SHARED);
    assert.equal(h.registered.length, 1);
    assert.equal(h.registered[0].managerToken, TOKEN);
    assert.equal(h.engines[0].target.fence, "paseo:1");
    for (const n of readdirSync(join(f.commonDir, "claude-auto", "paseo-bridge"))) {
      const p = join(f.commonDir, "claude-auto", "paseo-bridge", n);
      if (n !== "attach") assert.ok(!readFileSync(p, "utf8").includes(TOKEN), `${n}에 토큰 없음`);
    }
    assert.ok(!JSON.stringify(out).includes(TOKEN));
  } finally {
    f.cleanup();
  }
});

test("AT-2 nonce 형식 / 파일 없음 / 301초 / root 불일치 / owner legacy / fence 불일치 → throw, ack refused(파일이 있을 때)", async () => {
  const f = makeFixture({ withLedger: false });
  try {
    const h = harness(f);
    await assert.rejects(() => consumeAttach(h.deps, request(f, "xyz")), /attach 거부/);
    await assert.rejects(() => consumeAttach(h.deps, request(f)), /attach 거부/);
    assert.equal(ack(f), null, "파일이 없으면 ack 없음");
    const cases: Array<[Record<string, unknown>, Record<string, unknown> | undefined]> = [
      [{ createdAt: new Date("2026-12-09T23:55:59Z").toISOString() }, undefined],
      [{ root: join(f.base, "다른 root") }, undefined],
      [{}, { kind: "legacy-claude", epoch: 0, fence: null }],
      [{}, { kind: "paseo", epoch: 2, fence: "paseo:2" }],
    ];
    let i = 0;
    for (const [over, owner] of cases) {
      const nonce = String(++i).repeat(32).slice(0, 32).replace(/[^0-9a-f]/g, "b");
      const file = writeAttach(f, { ...over, nonce }, nonce);
      const hh = harness(f, {}, owner ?? { kind: "paseo", epoch: 1, fence: "paseo:1" });
      await assert.rejects(() => consumeAttach(hh.deps, request(f, nonce)), /attach 거부/);
      assert.ok(!existsSync(file), "파일은 소비(삭제)된다");
      assert.equal(ack(f, nonce)!.status, "refused");
      assert.ok(!JSON.stringify(ack(f, nonce)).includes(TOKEN));
      assert.equal(hh.registered.length, 0);
    }
    assert.equal(readLedger(f.commonDir), null, "ledger를 만들지 않는다");
  } finally {
    f.cleanup();
  }
});

test("AT-3 재attach(같은 epoch) → 이전 manager retired, binding 유지", async () => {
  const f = makeFixture();
  try {
    putBinding(f, { dispatchId: "d1", phase: "RUNNING" });
    writeAttach(f);
    await consumeAttach(harness(f).deps, request(f));
    const l = readLedger(f.commonDir)!;
    assert.deepEqual(l.retiredManagers, ["mgr-agent"]);
    assert.equal(l.attach!.managerAgentId, "mgr-new");
    assert.equal(l.dispatches.d1.phase, "RUNNING");
  } finally {
    f.cleanup();
  }
});

test("AT-4 재attach(epoch 다름): 4개 → ATTENTION, ATTENTION은 note만, INTENT·UNKNOWN은 phase 불변·note 갱신", async () => {
  const f = makeFixture();
  try {
    const phases: DispatchPhase[] = ["RESERVED", "CREATED", "PROMPT_PENDING", "RUNNING", "ATTENTION", "INTENT", "UNKNOWN"];
    for (const p of phases) putBinding(f, { dispatchId: p, phase: p, history: [{ at: "t", from: "INTENT", to: p, why: "" }] });
    writeAttach(f, { epoch: 2, fence: "paseo:2" });
    await consumeAttach(harness(f, {}, { kind: "paseo", epoch: 2, fence: "paseo:2" }).deps, request(f));
    const l = readLedger(f.commonDir)!;
    for (const p of phases.slice(0, 4)) assert.equal(l.dispatches[p].phase, "ATTENTION", p);
    for (const p of phases.slice(4)) {
      assert.equal(l.dispatches[p].phase, p);
      assert.equal(l.dispatches[p].history.length, 1);
    }
    for (const p of phases) assert.match(l.dispatches[p].note, /epoch/);
    assert.equal(l.attach!.epoch, 2);
  } finally {
    f.cleanup();
  }
});

test("AT-5 attach 처리 시간 초과(가짜 engine 지연) → throw, 등록·ack ok 없음", async () => {
  const f = makeFixture({ withLedger: false });
  try {
    writeAttach(f);
    const h = harness(f, { timeoutMs: 100 });
    const factory = h.deps.engineFactory;
    h.deps.engineFactory = (t) => {
      const e = factory(t) as unknown as FakeEngine;
      e.ownerDelay = 400;
      return e as unknown as ReturnType<AttachDeps["engineFactory"]>;
    };
    await assert.rejects(() => consumeAttach(h.deps, request(f)), /attach 거부/);
    assert.equal(ack(f)!.status, "refused");
    await new Promise((r) => setTimeout(r, 600));
    assert.equal(h.registered.length, 0, "시간 초과 뒤에도 등록하지 않는다");
    assert.equal(ack(f)!.status, "refused");
    assert.equal(readLedger(f.commonDir), null);
  } finally {
    f.cleanup();
  }
});

test("AT-6 root에 worktree 범위 실행 설정(config.worktree) / manager role-launch 미확인 → attach 거부(ack refused)", async () => {
  const f = makeFixture({ withLedger: false });
  try {
    writeAttach(f);
    const h1 = harness(f);
    h1.deps.git = fakeGit({
      revParse: h1.deps.git.revParse,
      async fingerprint() { return { sha256: "x", sharedSha256: SHARED, worktreeSha256: "w", worktreeEntries: 0, keys: { "config.worktree": "abc" } }; },
    });
    await assert.rejects(() => consumeAttach(h1.deps, request(f)), /UNSAFE_GIT/);
    assert.equal(ack(f)!.status, "refused");
    writeAttach(f);
    const h2 = harness(f, { isLaunchAllowed: () => false });
    await assert.rejects(() => consumeAttach(h2.deps, request(f)), /attach 거부/);
    assert.equal(ack(f)!.status, "refused");
    assert.equal(h1.registered.length + h2.registered.length, 0);
  } finally {
    f.cleanup();
  }
});

test("AT-7 attach 폴더의 301초 지난 .json.tmp·.ack.json.tmp·.json 삭제, readme.txt·새 파일 유지", async () => {
  const f = makeFixture({ withLedger: false });
  try {
    const dir = attachDir(f);
    mkdirSync(dir, { recursive: true });
    const old = ["b".repeat(32) + ".json.tmp", "c".repeat(32) + ".ack.json.tmp", "d".repeat(32) + ".json", "readme.txt"];
    const t = (Date.parse("2026-12-10T00:01:00Z") - 301_000) / 1000;
    for (const n of old) {
      writeFileSync(join(dir, n), "{}");
      (fs as unknown as { utimesSync(p: string, a: number, m: number): void }).utimesSync(join(dir, n), t, t);
    }
    writeFileSync(join(dir, "e".repeat(32) + ".json.tmp"), "{}");
    writeAttach(f);
    await consumeAttach(harness(f).deps, request(f));
    const left = readdirSync(dir).sort();
    assert.ok(left.includes("readme.txt"));
    assert.ok(left.includes("e".repeat(32) + ".json.tmp"), "최근 파일은 남는다");
    for (const n of old.slice(0, 3)) assert.ok(!left.includes(n), n);
  } finally {
    f.cleanup();
  }
});

test("AT-8 같은 nonce 재사용(소비된 파일) → 거부", async () => {
  const f = makeFixture({ withLedger: false });
  try {
    writeAttach(f);
    const h = harness(f);
    await consumeAttach(h.deps, request(f));
    await assert.rejects(() => consumeAttach(h.deps, { ...request(f), agentId: "evil" }), /attach 파일 없음/);
    assert.equal(readLedger(f.commonDir)!.attach!.managerAgentId, "mgr-new");
  } finally {
    f.cleanup();
  }
});
