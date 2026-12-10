// bridge ledger(M2-DESIGN §5.3). 잠금·원자 교체·손상 판정·변조 판정(journal hash chain, §5.3.5).
// host 패키지를 import하지 않는다(B-13). 잠금을 쥔 동안 await하지 않는다(fn은 동기).
import { closeSync, existsSync, fsyncSync, openSync, readFileSync, renameSync, statSync, unlinkSync, writeSync, mkdirSync, realpathSync } from "node:fs";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { hostname } from "node:os";
import path from "node:path";
import { LEDGER_SCHEMA } from "../shared/contracts.ts";
import type { DispatchPhase, Ledger } from "../shared/contracts.ts";

export class LedgerCorrupt extends Error {}
export class LedgerTampered extends Error {}
export class LedgerBusy extends Error {}

const LIMITS = { operations: 500, events: 1000, jobs: 100, history: 20, retiredManagers: 20 } as const;
const JOURNAL_MAX = 2000;
const JOURNAL_KEEP = 1000;
const LOCK_STALE_MS = 60_000;
const LOCK_WAIT_MS = 10_000;
const RETRY_MS = 50;
const LEDGER_KEYS = ["attach", "dispatches", "events", "integrity", "jobs", "operations", "projectKey", "retiredManagers", "schema"];
const PHASES: readonly DispatchPhase[] = ["INTENT", "RESERVED", "CREATED", "PROMPT_PENDING", "RUNNING", "ATTENTION", "FINISHED", "UNKNOWN", "ABANDONED"];

/** 이 프로세스의 writer id(UUID v4, 비밀 아님). */
export const instanceId: string = randomUUID();

/** 이 프로세스가 마지막으로 읽거나 쓴 (revision, bodySha256). ledger 파일(normPath)별. */
const seenByFile = new Map<string, { revision: number; body: string }>();

/** 파일이 아직 없을 때와 있을 때 같은 키가 되도록, 있는 폴더를 정규화한다. */
function seenKey(file: string): string {
  return normPath(path.dirname(file)) + "/" + path.basename(file);
}

function sleepSync(ms: number): void {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

/** §5.3.1: resolve → realpath.native(없으면 resolve 값) → win32 소문자 → `/` → 끝 `/` 제거. */
export function normPath(p: string): string {
  let s = path.resolve(p);
  try {
    const native = (realpathSync as unknown as { native?: (x: string) => string }).native;
    s = native ? native(s) : realpathSync(s);
  } catch {
    // 없는 경로는 resolve 값 그대로
  }
  if (process.platform === "win32") s = s.toLowerCase();
  s = s.replace(/\\/g, "/");
  while (s.length > 1 && s.endsWith("/") && !/^[a-z]:\/$/i.test(s)) s = s.slice(0, -1);
  return s;
}

export function projectKeyOf(commonDir: string): string {
  return sha256(hostname() + "\n" + normPath(commonDir)).slice(0, 16);
}

export function ledgerPaths(commonDir: string): { file: string; lock: string; attachDir: string } {
  const dir = path.join(commonDir, "claude-auto", "paseo-bridge");
  return { file: path.join(dir, "ledger.json"), lock: path.join(dir, "ledger.lock"), attachDir: path.join(dir, "attach") };
}

export function journalPath(commonDir: string): string {
  return path.join(commonDir, "claude-auto", "paseo-bridge", "ledger.journal");
}

export function emptyLedger(projectKey: string): Ledger {
  return {
    schema: 1,
    projectKey,
    integrity: { revision: 0, prevBodySha256: null, bodySha256: "", writer: instanceId },
    attach: null,
    retiredManagers: [],
    dispatches: {},
    operations: {},
    events: [],
    jobs: {},
  };
}

function sha256(s: string): string {
  return createHash("sha256").update(Buffer.from(s, "utf8")).digest("hex");
}

/** 정규 JSON: 객체 키 사전순 재귀 정렬, 공백 없음, JSON.stringify 값 규칙. */
export function canonicalJson(v: unknown): string {
  if (v === null || typeof v !== "object") {
    const s = JSON.stringify(v);
    return s === undefined ? "null" : s;
  }
  if (Array.isArray(v)) return "[" + v.map((x) => (x === undefined || typeof x === "function" ? "null" : canonicalJson(x))).join(",") + "]";
  const o = v as Record<string, unknown>;
  const parts: string[] = [];
  for (const k of Object.keys(o).sort()) {
    const x = o[k];
    if (x === undefined || typeof x === "function") continue;
    parts.push(JSON.stringify(k) + ":" + canonicalJson(x));
  }
  return "{" + parts.join(",") + "}";
}

/** integrity 키를 뺀 본문의 정규 JSON sha256. */
export function bodyHash(l: Ledger): string {
  const rest: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(l)) if (k !== "integrity") rest[k] = v;
  return sha256(canonicalJson(rest));
}

interface JournalLine { r: number; prev: string | null; body: string; w: string; at: string }

function readJournal(file: string): JournalLine[] | null {
  if (!existsSync(file)) return null;
  const lines = readFileSync(file, "utf8").split("\n").filter((x) => x.trim() !== "");
  const out: JournalLine[] = [];
  for (const line of lines) {
    let j: unknown;
    try {
      j = JSON.parse(line);
    } catch {
      throw new LedgerTampered("ledger journal 줄을 읽지 못했다");
    }
    const o = j as Record<string, unknown>;
    if (!o || typeof o !== "object" || !Number.isInteger(o.r) || typeof o.body !== "string" || !(o.prev === null || typeof o.prev === "string")) {
      throw new LedgerTampered("ledger journal 줄 형식이 다르다");
    }
    out.push({ r: o.r as number, prev: o.prev as string | null, body: o.body as string, w: String(o.w), at: String(o.at) });
  }
  return out;
}

function isObj(v: unknown): v is Record<string, unknown> {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function validateShape(j: unknown, projectKey: string): Ledger {
  if (!isObj(j)) throw new LedgerCorrupt("ledger 손상: 객체가 아니다");
  const keys = Object.keys(j).sort();
  if (keys.length !== LEDGER_KEYS.length || keys.some((k, i) => k !== LEDGER_KEYS[i])) throw new LedgerCorrupt("ledger 손상: 최상위 키가 다르다");
  if (j.schema !== LEDGER_SCHEMA) throw new LedgerCorrupt("ledger 손상: schema가 다르다");
  if (j.projectKey !== projectKey) throw new LedgerCorrupt("ledger 손상: projectKey가 다르다");
  const integ = j.integrity;
  if (!isObj(integ) || !Number.isInteger(integ.revision) || (integ.revision as number) < 1 || typeof integ.bodySha256 !== "string"
    || !(integ.prevBodySha256 === null || typeof integ.prevBodySha256 === "string") || typeof integ.writer !== "string") {
    throw new LedgerCorrupt("ledger 손상: integrity 형식");
  }
  if (!(j.attach === null || isObj(j.attach))) throw new LedgerCorrupt("ledger 손상: attach 형식");
  if (!Array.isArray(j.retiredManagers) || !Array.isArray(j.events)) throw new LedgerCorrupt("ledger 손상: 목록 형식");
  if (!isObj(j.dispatches) || !isObj(j.operations) || !isObj(j.jobs)) throw new LedgerCorrupt("ledger 손상: 표 형식");
  for (const b of Object.values(j.dispatches)) {
    if (!isObj(b) || !PHASES.includes(b.phase as DispatchPhase)) throw new LedgerCorrupt("ledger 손상: dispatch phase");
  }
  return j as unknown as Ledger;
}

function verify(fileKey: string, l: Ledger, journal: JournalLine[] | null): void {
  const integ = l.integrity;
  if (journal !== null && journal.length > 0 && journal[journal.length - 1].r === integ.revision + 1) {
    throw new LedgerCorrupt("ledger 손상: 쓰기 중단(journal이 파일보다 1 앞선다)");
  }
  if (bodyHash(l) !== integ.bodySha256) throw new LedgerTampered("ledger가 bridge 밖에서 바뀌었다(본문 해시)");
  if (journal === null || journal.length === 0) throw new LedgerTampered("ledger가 bridge 밖에서 바뀌었다(journal 없음)");
  const last = journal[journal.length - 1];
  if (last.r !== integ.revision || last.body !== integ.bodySha256 || last.prev !== integ.prevBodySha256) {
    throw new LedgerTampered("ledger가 bridge 밖에서 바뀌었다(journal 불일치)");
  }
  if (journal[0].r === 1 && journal[0].prev !== null) throw new LedgerTampered("ledger journal 체인이 끊겼다");
  for (let i = 1; i < journal.length; i++) {
    if (journal[i].r !== journal[i - 1].r + 1 || journal[i].prev !== journal[i - 1].body) {
      throw new LedgerTampered("ledger journal 체인이 끊겼다");
    }
  }
  const seen = seenByFile.get(fileKey);
  if (seen) {
    if (integ.revision < seen.revision) throw new LedgerTampered("ledger가 이전 revision으로 되돌려졌다");
    if (seen.revision >= journal[0].r && !journal.some((x) => x.r === seen.revision && x.body === seen.body)) {
      throw new LedgerTampered("ledger가 bridge 밖에서 바뀌었다(본 revision이 journal에 없다)");
    }
  }
}

function readVerified(commonDir: string, projectKey: string): Ledger | null {
  const { file } = ledgerPaths(commonDir);
  const jfile = journalPath(commonDir);
  if (!existsSync(file)) {
    if (existsSync(jfile)) throw new LedgerTampered("ledger 파일이 사라졌다");
    return null;
  }
  let j: unknown;
  try {
    j = JSON.parse(readFileSync(file, "utf8"));
  } catch {
    throw new LedgerCorrupt("ledger 손상: JSON이 아니다");
  }
  const l = validateShape(j, projectKey);
  const key = seenKey(file);
  verify(key, l, readJournal(jfile));
  seenByFile.set(key, { revision: l.integrity.revision, body: l.integrity.bodySha256 });
  return l;
}

/**
 * 없음 → null, 손상 → LedgerCorrupt, 변조 → LedgerTampered, 잠금 10초 초과 → LedgerBusy. 자동 복구 없음.
 * 쓰기는 journal 추가 → 파일 교체 순서라 그 사이를 잠금 없이 읽으면 "쓰기 중단"으로 오판한다. 그래서 읽기도 잠금을 잠깐 잡는다.
 */
export function readLedger(commonDir: string): Ledger | null {
  const { file, lock } = ledgerPaths(commonDir);
  if (!existsSync(path.dirname(file))) return readVerified(commonDir, projectKeyOf(commonDir));
  acquireLock(lock);
  try {
    return readVerified(commonDir, projectKeyOf(commonDir));
  } finally {
    try {
      unlinkSync(lock);
    } catch {
      // 이미 없으면 무시
    }
  }
}

/**
 * 잠금이 오래된 것(§5.3: mtime이 60초보다 오래됨)이면 그 내용 원문, 아니면 null.
 * 경합 중의 활성 잠금을 잘못 회수하지 않도록 더 본다: stat·읽기 실패(방금 지워짐·삭제 대기)는 활성,
 * mtime이 0 이하·숫자 아님(삭제 대기 파일의 빈 정보 등)이면 활성, 내용의 at이 읽히고 60초 안이면 활성.
 * 활성 잠금은 쓰자마자 at이 현재 시각이고 잠금 구간은 동기라 짧다(fn은 await하지 않는다).
 */
function staleLock(lock: string): string | null {
  try {
    const now = Date.now();
    const mtime = statSync(lock).mtimeMs;
    if (!(mtime > 0) || !(now - mtime > LOCK_STALE_MS)) return null;
    const raw = readFileSync(lock, "utf8");
    let at = NaN;
    try {
      const info = JSON.parse(raw) as { at?: unknown };
      if (typeof info.at === "string") at = Date.parse(info.at);
    } catch {
      at = NaN; // 비었거나 형식이 다르면 mtime만으로 판정(쓰다 죽은 잠금)
    }
    if (Number.isFinite(at) && !(now - at > LOCK_STALE_MS)) return null;
    return raw;
  } catch {
    return null;
  }
}

/**
 * 오래된 잠금을 치운다. 바로 지우지 않고 고유 이름으로 옮긴 뒤 내용이 판정한 그 잠금인지 확인한다:
 * 그 사이 다른 프로세스가 회수하고 새 잠금을 만들었으면 옮긴 것은 활성 잠금이므로 제자리에 되돌린다(이미 새 잠금이 있으면 두지 않는다).
 */
function reclaim(lock: string, raw: string): boolean {
  const grave = `${lock}.${process.pid}.${randomBytes(4).toString("hex")}.stale`;
  try {
    renameSync(lock, grave);
  } catch {
    return false;
  }
  let moved = "";
  try {
    moved = readFileSync(grave, "utf8");
  } catch {
    moved = "";
  }
  if (moved === raw) {
    try {
      unlinkSync(grave);
    } catch {
      // 남은 .stale 파일은 잠금이 아니다
    }
    return true;
  }
  if (!existsSync(lock)) {
    try {
      renameSync(grave, lock);
      return false;
    } catch {
      // 되돌리지 못함: 아래에서 지운다
    }
  }
  try {
    unlinkSync(grave);
  } catch {
    // 무시
  }
  return false;
}

function acquireLock(lock: string): void {
  const started = Date.now();
  let reclaimed = false;
  for (;;) {
    try {
      const fd = openSync(lock, "wx");
      try {
        writeSync(fd, JSON.stringify({ pid: process.pid, at: new Date().toISOString() }));
      } finally {
        closeSync(fd);
      }
      return;
    } catch (e) {
      const code = (e as NodeJS.ErrnoException).code;
      // Windows: 다른 프로세스가 방금 unlink한 잠금 파일이 삭제 대기로 남으면 open이 EPERM·EBUSY·EACCES를 낸다.
      // writeAtomic의 rename 재시도와 같이 LOCK_WAIT_MS 안에서 기다린다. 넘기면 LedgerBusy(fail closed).
      if (process.platform === "win32" && (code === "EPERM" || code === "EBUSY" || code === "EACCES")) {
        if (Date.now() - started > LOCK_WAIT_MS) throw new LedgerBusy("ledger 잠금");
        sleepSync(RETRY_MS);
        continue;
      }
      if (code !== "EEXIST") throw e;
    }
    const raw = staleLock(lock);
    if (raw !== null && reclaim(lock, raw)) {
      if (!reclaimed) console.error("[asterbraid] 오래된 ledger 잠금을 회수했다");
      reclaimed = true;
      continue;
    }
    if (Date.now() - started > LOCK_WAIT_MS) throw new LedgerBusy("ledger 잠금");
    sleepSync(RETRY_MS);
  }
}

/**
 * 상한을 넘으면 keep이 아닌 항목 중 at이 오래된 것부터 버린다(같으면 삽입 순서). keep 항목은 버리지 않는다.
 * keep만으로 상한을 넘으면 넘긴 채 둔다(REV2 §R2-C 제외 규칙).
 */
function trimRecent<T>(rec: Record<string, T>, max: number, at: (v: T) => string, keep: (v: T) => boolean): Record<string, T> {
  const entries = Object.entries(rec);
  if (entries.length <= max) return rec;
  const candidates = entries.map((e, i) => ({ e, i })).filter(({ e }) => !keep(e[1])).sort((a, b) => {
    const x = at(a.e[1]);
    const y = at(b.e[1]);
    return x < y ? -1 : x > y ? 1 : a.i - b.i;
  });
  const drop = new Set(candidates.slice(0, Math.min(candidates.length, entries.length - max)).map(({ e }) => e[0]));
  const out: Record<string, T> = {};
  for (const [k, v] of entries) if (!drop.has(k)) out[k] = v;
  return out;
}

function liveBindings(l: Ledger): { ids: Set<string>; jobIds: Set<string> } {
  const ids = new Set<string>();
  const jobIds = new Set<string>();
  for (const b of Object.values(l.dispatches)) {
    if (b.phase === "FINISHED" || b.phase === "ABANDONED") continue;
    ids.add(b.dispatchId);
    if (b.verifyJobId) jobIds.add(b.verifyJobId);
  }
  return { ids, jobIds };
}

function trim(l: Ledger): void {
  const live = liveBindings(l);
  l.operations = trimRecent(l.operations, LIMITS.operations, (o) => o.at,
    (o) => o.result?.code === "UNKNOWN" || (o.dispatchId !== null && live.ids.has(o.dispatchId)));
  l.jobs = trimRecent(l.jobs, LIMITS.jobs, (j) => j.startedAt, (j) => j.state === "running" || live.jobIds.has(j.jobId));
  if (l.events.length > LIMITS.events) l.events = l.events.slice(l.events.length - LIMITS.events);
  if (l.retiredManagers.length > LIMITS.retiredManagers) l.retiredManagers = l.retiredManagers.slice(l.retiredManagers.length - LIMITS.retiredManagers);
  for (const b of Object.values(l.dispatches)) {
    if (b.history.length > LIMITS.history) b.history = b.history.slice(b.history.length - LIMITS.history);
  }
}

/** 검토 권장 R1: 제외 항목 때문에 상한의 2배를 넘으면 ab_status의 ledger 경고로 싣는다. 비밀 없음. */
export function ledgerWarnings(l: Ledger): string[] {
  const out: string[] = [];
  const ops = Object.keys(l.operations).length;
  const jobs = Object.keys(l.jobs).length;
  if (ops > LIMITS.operations * 2) out.push(`operations ${ops}개(상한 ${LIMITS.operations}의 2배 초과, 결과 불명·진행 중 기록이 쌓였다. ab_recover_status로 확인한다)`);
  if (jobs > LIMITS.jobs * 2) out.push(`jobs ${jobs}개(상한 ${LIMITS.jobs}의 2배 초과, 실행 중·진행 중 binding의 job이 쌓였다. ab_recover_status로 확인한다)`);
  return out;
}

function appendDurable(file: string, text: string): void {
  const fd = openSync(file, "a");
  try {
    writeSync(fd, Buffer.from(text, "utf8"));
    fsyncSync(fd);
  } finally {
    closeSync(fd);
  }
}

function writeAtomic(file: string, text: string): void {
  const tmp = `${file}.${process.pid}.${randomBytes(4).toString("hex")}.tmp`;
  const fd = openSync(tmp, "wx");
  try {
    writeSync(fd, Buffer.from(text, "utf8"));
    fsyncSync(fd);
  } finally {
    closeSync(fd);
  }
  for (let i = 0; ; i++) {
    try {
      renameSync(tmp, file);
      return;
    } catch (e) {
      const code = (e as NodeJS.ErrnoException).code;
      if (process.platform === "win32" && (code === "EPERM" || code === "EBUSY" || code === "EACCES") && i < 10) {
        sleepSync(RETRY_MS);
        continue;
      }
      try {
        unlinkSync(tmp);
      } catch {
        // tmp 정리 실패는 무시
      }
      throw e;
    }
  }
}

function rotateJournal(jfile: string): void {
  const lines = readFileSync(jfile, "utf8").split("\n").filter((x) => x.trim() !== "");
  if (lines.length <= JOURNAL_MAX) return;
  writeAtomic(jfile, lines.slice(lines.length - JOURNAL_KEEP).join("\n") + "\n");
}

/** 잠금 + 읽기(검증) + fn + 쓰기(journal → 원자 교체). fn은 동기여야 한다. */
export function updateLedger<T>(commonDir: string, projectKey: string, fn: (l: Ledger) => T): T {
  const { file, lock } = ledgerPaths(commonDir);
  const jfile = journalPath(commonDir);
  mkdirSync(path.dirname(file), { recursive: true });
  acquireLock(lock);
  try {
    const current = readVerified(commonDir, projectKey);
    const l = current ?? emptyLedger(projectKey);
    const prevBody = current ? current.integrity.bodySha256 : null;
    const prevRevision = current ? current.integrity.revision : 0;
    const result = fn(l);
    if (result !== null && typeof result === "object" && typeof (result as { then?: unknown }).then === "function") {
      throw new Error("updateLedger fn은 동기여야 한다");
    }
    trim(l);
    l.schema = 1;
    l.projectKey = projectKey;
    const body = bodyHash(l);
    l.integrity = { revision: prevRevision + 1, prevBodySha256: prevBody, bodySha256: body, writer: instanceId };
    const line: JournalLine = { r: l.integrity.revision, prev: prevBody, body, w: instanceId, at: new Date().toISOString() };
    appendDurable(jfile, JSON.stringify(line) + "\n");
    rotateJournal(jfile);
    writeAtomic(file, JSON.stringify(l, null, 1));
    seenByFile.set(seenKey(file), { revision: l.integrity.revision, body });
    return result;
  } finally {
    try {
      unlinkSync(lock);
    } catch {
      // 이미 없으면 무시
    }
  }
}
