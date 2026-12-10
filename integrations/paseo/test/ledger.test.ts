// ledger.ts 인수 테스트 LE-1~LE-7(M2-DESIGN §16). 임시 폴더만 쓴다(개발 저장소 .git/claude-auto 불변).
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import * as fs from "node:fs";
import { appendFileSync, copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import {
  bodyHash, emptyLedger, journalPath, LedgerBusy, LedgerCorrupt, LedgerTampered, ledgerPaths, normPath, projectKeyOf, readLedger, updateLedger,
} from "../server/ledger.ts";
import type { Ledger, OperationRecord } from "../shared/contracts.ts";

const LEDGER_TS = resolve(import.meta.dirname, "..", "server", "ledger.ts");

function tmpCommon(name = "common"): string {
  const base = mkdtempSync(join(tmpdir(), "ab-ledger-"));
  const dir = join(base, name);
  mkdirSync(dir, { recursive: true });
  return dir;
}

function cleanup(dir: string): void {
  rmSync(resolve(dir, ".."), { recursive: true, force: true });
}

function bump(dir: string, n: number): void {
  const key = projectKeyOf(dir);
  for (let i = 0; i < n; i++) updateLedger(dir, key, (l) => { l.events.push(`e${l.events.length}`); });
}

function childEnv(): Record<string, string> {
  const env: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) if (v !== undefined && k !== "NODE_TEST_CONTEXT") env[k] = v;
  return env;
}

function runChild(dir: string, tag: string, n: number): Promise<{ code: number | null; out: string; err: string }> {
  const code = `
import { updateLedger, readLedger, projectKeyOf, LedgerTampered, instanceId } from ${JSON.stringify(pathToFileURL(LEDGER_TS).href)};
const dir = process.argv[1];
const key = projectKeyOf(dir);
let tampered = 0, other = 0;
for (let i = 0; i < ${n}; i++) {
  try {
    updateLedger(dir, key, (l) => { l.operations[${JSON.stringify(tag)} + "-op-" + i] = { tool: "t", argsSha256: "x", at: new Date().toISOString(), dispatchId: null, result: { ok: true, code: "OK", data: null, currentRevision: null, operationId: null, safeMessage: "" } }; });
    readLedger(dir);
  } catch (e) { if (e instanceof LedgerTampered) tampered++; else { other++; console.error(String(e)); } }
}
console.log(JSON.stringify({ tampered, other, instanceId }));
`;
  return new Promise((res) => {
    const p = spawn(process.execPath, ["--input-type=module", "-e", code, dir], { env: childEnv(), stdio: ["ignore", "pipe", "pipe"] });
    let out = "";
    let err = "";
    p.stdout!.on("data", (d: Buffer) => { out += d.toString(); });
    p.stderr!.on("data", (d: Buffer) => { err += d.toString(); });
    p.on("close", (c: number | null) => res({ code: c, out, err }));
  });
}

test("LE-0 최초: 없음 → null, 첫 쓰기 revision 1·prev null, journal 1줄", () => {
  const dir = tmpCommon();
  try {
    assert.equal(readLedger(dir), null);
    updateLedger(dir, projectKeyOf(dir), () => undefined);
    const l = readLedger(dir)!;
    assert.equal(l.integrity.revision, 1);
    assert.equal(l.integrity.prevBodySha256, null);
    assert.equal(l.integrity.bodySha256, bodyHash(l));
    assert.equal(readFileSync(journalPath(dir), "utf8").trim().split("\n").length, 1);
    assert.ok(!existsSync(ledgerPaths(dir).lock), "잠금은 풀린다");
    assert.throws(() => updateLedger(dir, projectKeyOf(dir), async () => undefined), /동기/);
    assert.equal(readLedger(dir)!.integrity.revision, 1, "비동기 fn은 쓰지 않는다");
  } finally {
    cleanup(dir);
  }
});

test("LE-1 두 프로세스가 100회씩 updateLedger: 변조 오판 0, revision 200, journal 체인 연속, 손실 없음", async () => {
  const dir = tmpCommon();
  try {
    const [a, b] = await Promise.all([runChild(dir, "A", 100), runChild(dir, "B", 100)]);
    for (const r of [a, b]) {
      assert.equal(r.code, 0, r.err);
      const j = JSON.parse(r.out.trim());
      assert.equal(j.tampered, 0, r.err);
      assert.equal(j.other, 0, r.err);
    }
    const l = readLedger(dir)!;
    assert.equal(l.integrity.revision, 200);
    const lines = readFileSync(journalPath(dir), "utf8").trim().split("\n").map((x) => JSON.parse(x));
    assert.equal(lines.length, 200);
    for (let i = 0; i < lines.length; i++) {
      assert.equal(lines[i].r, i + 1);
      if (i > 0) assert.equal(lines[i].prev, lines[i - 1].body);
    }
    assert.equal(new Set(lines.map((x: { w: string }) => x.w)).size, 2, "writer는 두 instanceId");
    assert.equal(Object.keys(l.operations).length, 200, "항목 손실 없음");
  } finally {
    cleanup(dir);
  }
});

test("LE-2 손상 JSON / 키 추가 / phase 이상 → LedgerCorrupt, 파일 불변", () => {
  const cases: Array<(raw: string) => string> = [
    (raw) => raw.slice(0, raw.length - 5),
    (raw) => JSON.stringify({ ...JSON.parse(raw), extra: 1 }, null, 1),
    (raw) => {
      const j = JSON.parse(raw);
      j.dispatches.d1.phase = "DONE";
      return JSON.stringify(j, null, 1);
    },
  ];
  for (const mutate of cases) {
    const dir = tmpCommon();
    try {
      updateLedger(dir, projectKeyOf(dir), (l) => {
        l.dispatches.d1 = { phase: "INTENT", history: [] } as unknown as Ledger["dispatches"][string];
      });
      const { file } = ledgerPaths(dir);
      const bad = mutate(readFileSync(file, "utf8"));
      writeFileSync(file, bad);
      assert.throws(() => readLedger(dir), LedgerCorrupt);
      assert.throws(() => updateLedger(dir, projectKeyOf(dir), () => undefined), LedgerCorrupt);
      assert.equal(readFileSync(file, "utf8"), bad, "파일 불변");
    } finally {
      cleanup(dir);
    }
  }
});

test("LE-3 ledger.json만 수정(해시 미갱신) / 본문·bodySha256은 고쳤지만 journal 그대로 → LedgerTampered", () => {
  const dir = tmpCommon();
  try {
    bump(dir, 2);
    const { file } = ledgerPaths(dir);
    const orig = readFileSync(file, "utf8");
    const j = JSON.parse(orig) as Ledger;
    j.retiredManagers.push("evil");
    writeFileSync(file, JSON.stringify(j, null, 1));
    assert.throws(() => readLedger(dir), LedgerTampered);
    j.integrity.bodySha256 = bodyHash(j);
    writeFileSync(file, JSON.stringify(j, null, 1));
    assert.throws(() => readLedger(dir), LedgerTampered);
    assert.throws(() => updateLedger(dir, projectKeyOf(dir), () => undefined), LedgerTampered);
  } finally {
    cleanup(dir);
  }
});

test("LE-3r revision 5를 본 뒤 revision 3 시점의 파일·journal로 함께 되돌리기 → LedgerTampered(조건 4)", () => {
  const dir = tmpCommon();
  try {
    bump(dir, 3);
    const { file } = ledgerPaths(dir);
    const jf = journalPath(dir);
    copyFileSync(file, file + ".r3");
    copyFileSync(jf, jf + ".r3");
    bump(dir, 2);
    assert.equal(readLedger(dir)!.integrity.revision, 5);
    copyFileSync(file + ".r3", file);
    copyFileSync(jf + ".r3", jf);
    assert.throws(() => readLedger(dir), LedgerTampered);
  } finally {
    cleanup(dir);
  }
});

test("LE-3d ledger.json 삭제, journal 남음 → LedgerTampered(사라졌다), 새 파일 안 만듦", () => {
  const dir = tmpCommon();
  try {
    bump(dir, 2);
    const { file } = ledgerPaths(dir);
    unlinkSync(file);
    assert.throws(() => readLedger(dir), (e: unknown) => e instanceof LedgerTampered && /사라졌다/.test((e as Error).message));
    assert.throws(() => updateLedger(dir, projectKeyOf(dir), () => undefined), LedgerTampered);
    assert.ok(!existsSync(file));
  } finally {
    cleanup(dir);
  }
});

test("LE-3c journal r=6, 파일 r=5(rename 실패 모사) → LedgerCorrupt(쓰기 중단)", () => {
  const dir = tmpCommon();
  try {
    bump(dir, 5);
    const l = readLedger(dir)!;
    appendFileSync(journalPath(dir), JSON.stringify({ r: 6, prev: l.integrity.bodySha256, body: "f".repeat(64), w: "x", at: "t" }) + "\n");
    assert.throws(() => readLedger(dir), (e: unknown) => e instanceof LedgerCorrupt && /쓰기 중단/.test((e as Error).message));
  } finally {
    cleanup(dir);
  }
});

test("LE-7 journal 2000줄 초과 → 1000줄로 회전, 이후 판정 정상", () => {
  const dir = tmpCommon();
  try {
    const key = projectKeyOf(dir);
    const { file } = ledgerPaths(dir);
    mkdirSync(resolve(file, ".."), { recursive: true });
    // revision 2000까지의 일관된 체인을 직접 만든다(2000번 fsync를 피한다).
    const l = emptyLedger(key);
    const body = bodyHash(l);
    const lines: string[] = [];
    let prev: string | null = null;
    for (let r = 1; r <= 2000; r++) {
      const b = r === 2000 ? body : r.toString(16).padStart(64, "0");
      lines.push(JSON.stringify({ r, prev, body: b, w: "w", at: "t" }));
      prev = b;
    }
    const prevOfLast = JSON.parse(lines[1998]).body as string;
    l.integrity = { revision: 2000, prevBodySha256: prevOfLast, bodySha256: body, writer: "w" };
    writeFileSync(journalPath(dir), lines.join("\n") + "\n");
    writeFileSync(file, JSON.stringify(l, null, 1));
    assert.equal(readLedger(dir)!.integrity.revision, 2000);
    bump(dir, 1);
    const after = readFileSync(journalPath(dir), "utf8").trim().split("\n");
    assert.equal(after.length, 1000);
    assert.equal(JSON.parse(after[after.length - 1]).r, 2001);
    bump(dir, 2);
    assert.equal(readLedger(dir)!.integrity.revision, 2003);
  } finally {
    cleanup(dir);
  }
});

test("LE-4 60초 지난 lock은 회수 후 진행 / 새 lock 10초 점유 → LedgerBusy", () => {
  const dir = tmpCommon();
  try {
    bump(dir, 1);
    const { lock } = ledgerPaths(dir);
    writeFileSync(lock, JSON.stringify({ pid: 1, at: "old" }));
    const old = (Date.now() - 120_000) / 1000;
    (fs as unknown as { utimesSync(p: string, a: number, m: number): void }).utimesSync(lock, old, old);
    bump(dir, 1);
    assert.equal(readLedger(dir)!.integrity.revision, 2);
    assert.ok(!existsSync(lock));
    writeFileSync(lock, JSON.stringify({ pid: 1, at: "now" }));
    const t0 = Date.now();
    assert.throws(() => updateLedger(dir, projectKeyOf(dir), () => undefined), LedgerBusy);
    assert.ok(Date.now() - t0 >= 9_500);
    assert.ok(existsSync(lock), "남의 잠금은 지우지 않는다");
    unlinkSync(lock);
    assert.equal(readLedger(dir)!.integrity.revision, 2);
  } finally {
    cleanup(dir);
  }
});

test("LE-5 목록 상한: operations 501개 → 500개, 오래된 것부터 버림 / events·retiredManagers·jobs·history", () => {
  const dir = tmpCommon();
  try {
    const rec = (i: number): OperationRecord => ({
      tool: "ab_fail", argsSha256: "a", at: new Date(Date.UTC(2026, 0, 1, 0, 0, i)).toISOString(), dispatchId: null,
      result: { ok: true, code: "OK", data: null, currentRevision: null, operationId: null, safeMessage: "" },
    });
    updateLedger(dir, projectKeyOf(dir), (l) => {
      // 숫자 키(객체 순서가 바뀌는 경우)도 시간 순으로 자른다
      for (let i = 0; i < 501; i++) l.operations[String(10_000_000 + (500 - i))] = rec(i);
      for (let i = 0; i < 1001; i++) l.events.push(`k${i}`);
      for (let i = 0; i < 21; i++) l.retiredManagers.push(`m${i}`);
      for (let i = 0; i < 101; i++) {
        l.jobs[`j${i}`] = { jobId: `j${i}`, kind: "verify", taskId: "T", sha: null, state: "done", code: "OK", summary: "", startedAt: new Date(i * 1000).toISOString(), endedAt: null };
      }
      l.dispatches.d = { phase: "RUNNING", history: Array.from({ length: 25 }, (_, i) => ({ at: String(i), from: null, to: "RUNNING", why: "" })) } as unknown as Ledger["dispatches"][string];
    });
    const l = readLedger(dir)!;
    assert.equal(Object.keys(l.operations).length, 500);
    assert.ok(!("10000500" in l.operations), "가장 오래된 것(i=0)이 버려진다");
    assert.ok("10000000" in l.operations);
    assert.equal(l.events.length, 1000);
    assert.equal(l.events[0], "k1");
    assert.deepEqual(l.retiredManagers[0], "m1");
    assert.equal(l.retiredManagers.length, 20);
    assert.equal(Object.keys(l.jobs).length, 100);
    assert.ok(!("j0" in l.jobs));
    assert.equal(l.dispatches.d.history.length, 20);
    assert.equal(l.dispatches.d.history[0].at, "5");
  } finally {
    cleanup(dir);
  }
});

test("LE-6 공백·한글 commonDir 정상, normPath 정규화", () => {
  const dir = tmpCommon(join("임시 폴더", "작업 a", ".git"));
  try {
    bump(dir, 3);
    const l = readLedger(dir)!;
    assert.equal(l.integrity.revision, 3);
    assert.equal(l.projectKey, projectKeyOf(dir));
    assert.match(l.projectKey, /^[0-9a-f]{16}$/);
    const n = normPath(dir + "/");
    assert.ok(!n.endsWith("/"));
    assert.ok(!n.includes("\\"));
    if (process.platform === "win32") {
      assert.equal(normPath(dir.toUpperCase()), normPath(dir));
      assert.equal(normPath(dir.replace(/\\/g, "/")), n);
    }
  } finally {
    cleanup(resolve(dir, "..", ".."));
  }
});
