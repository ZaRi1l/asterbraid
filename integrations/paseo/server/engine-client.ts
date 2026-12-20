// Core runner(M2-DESIGN §5.2·§5.11). bridge가 Core(sched.py·verify.py·integrate.py)를 부르는 유일한 길이다.
// - 공개 API는 typed 함수 15개뿐이다. 문자열 argv를 받는 공개 함수는 없다(B-1).
// - shell 없이 argv 배열로만 spawn한다. 값은 spawn 전에 검사하고, 틀리면 InvalidArg를 던진다(spawn 없음).
// - 자식 환경은 childEnv로 정리한다. 토큰은 표의 "추가 env"에만 넣고 job(verify·integrate)에는 절대 넣지 않는다.
// - 이 파일은 process.env를 읽기만 한다(쓰지 않는다).
import { spawn as nodeSpawn } from "node:child_process";
import type { ChildProcess, SpawnOptions } from "node:child_process";
import { readFileSync, realpathSync, statSync } from "node:fs";
import { homedir, hostname, tmpdir } from "node:os";
import path from "node:path";
import { createHash, randomUUID } from "node:crypto";
import { ASSIGNMENT, SAFE_ID, SHA40, TEXT_MAX } from "../shared/contracts.ts";
import type { CoreCode, CoreResult, DispatchPool, ResultCode } from "../shared/contracts.ts";

export type SpawnFn = (command: string, args: readonly string[], options: SpawnOptions) => ChildProcess;

export interface CoreTarget { root: string; coreDir: string; python: string; fence: string; }

export class InvalidArg extends Error {
  constructor(message: string) {
    super(message);
    this.name = "InvalidArg";
  }
}

// Core sched_rules.DECISION_KINDS와 같다.
const DECISION_KINDS = ["ui", "ux", "architecture", "data", "breaking", "dependency", "requirements",
  "direction", "environment", "limit", "other"] as const;

// 서명은 M2-DESIGN-REV2 §R2-A.4 원문 그대로다.
export type DecideRequest =
  | { action: "add"; id: string; title: string; question: string; kind: string; tasks: string[];
      options: { key: string; label: string; pros?: string; cons?: string }[];
      recommend?: string; why?: string; hold: "start" | "merge"; askUser: boolean; replaces?: string }
  | { action: "answer"; id: string; choice: string; note: string }
  | { action: "comment"; id: string; note: string }
  | { action: "adopt"; id: string }
  | { action: "cancel"; id: string; reason: string };

export interface JobOutcome { code: ResultCode; summary: string; report: { status: string; scope: string; commit: string } | null; integrateStatus: string | null; }
export interface JobHandle { jobId: string; done: Promise<JobOutcome>; }   // done은 reject하지 않는다

export interface EngineClient {
  readonly target: CoreTarget;
  status(): Promise<CoreResult>;
  ownerStatus(): Promise<CoreResult>;
  next(pool: "implement" | "verify" | "merge"): Promise<CoreResult>;
  handoffShow(taskId: string): Promise<CoreResult>;
  cleanupDryRun(): Promise<CoreResult>;
  load(file: string): Promise<CoreResult>;
  start(taskId: string, pool: DispatchPool, agent: string, replace?: string): Promise<CoreResult>;
  submit(taskId: string, wt: string): Promise<CoreResult>;
  sync(taskId: string, wt: string): Promise<CoreResult>;
  evidence(taskId: string, verifier: string, verdict: "PASS" | "FAIL", sha: string, scope: string, notes: string, token: string): Promise<CoreResult>;
  fail(taskId: string, reason: string): Promise<CoreResult>;
  decide(req: DecideRequest, managerToken: string | null): Promise<CoreResult>;
  handoffWrite(taskId: string, file: string): Promise<CoreResult>;
  startVerifyJob(taskId: string, wt: string, sha: string): JobHandle;
  startIntegrateJob(taskId: string): JobHandle;
}

/** createEngineClient의 deps(시험 주입 전용, 다른 작업은 쓰지 않는다). type alias라 Record<string, unknown>에 대입된다. */
export type EngineDeps = {
  spawn?: SpawnFn;
  now?: () => number;
  /** 모든 호출의 시간 제한(ms)을 이 값으로 바꾼다(RU-8·RU-13·RU-14). */
  timeoutMs?: number;
};

// ---------- 자식 환경 (§5.2.3) ----------

const STRIP_PREFIX = ["ASTERBRAID_", "CLAUDE_", "PASEO_"];
const STRIP_EXACT = new Set(["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
  "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT",
  "GIT_EXEC_PATH", "GIT_EDITOR", "PYTHONPATH"]);
const STRIP_PART = ["TOKEN", "SECRET", "PASSWORD", "PASSWD", "APIKEY", "API_KEY", "ACCESS_KEY", "PRIVATE_KEY",
  "CREDENTIAL", "COOKIE"];

function stripped(name: string): boolean {
  const u = name.toUpperCase();
  if (STRIP_PREFIX.some((p) => u.startsWith(p))) return true;
  if (STRIP_EXACT.has(u)) return true;
  if (u.startsWith("VERIFY_") && u !== "VERIFY_TIMEOUT") return true;
  return STRIP_PART.some((p) => u.includes(p));
}

/** 순수. base에서 규칙에 맞는 이름을 빼고 고정 값 3개와 extra(ASTERBRAID_OWNER·표의 추가 env)를 넣는다. */
export function childEnv(base: Record<string, string | undefined>, extra: Record<string, string>): Record<string, string> {
  const fixed: Record<string, string> = { PYTHONUTF8: "1", PYTHONIOENCODING: "utf-8", GIT_TERMINAL_PROMPT: "0" };
  const set = { ...fixed, ...extra };
  const setUpper = new Set(Object.keys(set).map((k) => k.toUpperCase()));
  const env: Record<string, string> = {};
  for (const [k, v] of Object.entries(base)) {
    if (v === undefined || stripped(k)) continue;
    if (setUpper.has(k.toUpperCase())) continue; // Windows에서 대소문자만 다른 중복 이름을 만들지 않는다
    env[k] = v;
  }
  for (const [k, v] of Object.entries(set)) env[k] = v;
  return env;
}

// ---------- 가림 (§5.2.5) ----------

const SECRET_PATTERNS: readonly RegExp[] = [
  /\bBearer\s+[A-Za-z0-9._~+/=\-]{8,}/gi,
  /\bsk-[A-Za-z0-9_\-]{16,}/g,
  /\bgh[pousr]_[A-Za-z0-9]{20,}/g,
  /\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+/g,
  /:\/\/[^/\s:@]+:[^/\s@]+@/g,
  /\bAKIA[0-9A-Z]{16}\b/g,
  /-----BEGIN [A-Z ]*PRIVATE KEY-----/g,
  /\b[A-Za-z0-9_.\-]*(?:token|secret|password|passwd|api[_-]?key)[A-Za-z0-9_.\-]*\s*[:=]\s*['"]?[^\s'"]{8,}/gi,
];
const OPAQUE = /(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{32,}(?![A-Za-z0-9_\-])/g;

function pathPattern(p: string): RegExp | null {
  const parts = p.split(/[\\/]+/).filter((x) => x !== "");
  if (parts.length === 0) return null;
  const esc = parts.map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const lead = /^[\\/]/.test(p) ? "[\\\\/]+" : "";
  return new RegExp(lead + esc.join("[\\\\/]+") + "(?![A-Za-z0-9_.\\-])", "gi");
}

function cut(s: string, n: number): string {
  const cps = [...s];
  return cps.length <= n ? s : cps.slice(0, n).join("");
}

/** 순수. 비밀 모양 → [REDACTED], root → <root>, 홈 → %USERPROFILE%, 앞의 '[sched] 거부: ' 제거, 1000자. */
export function safeText(s: string, root: string): string {
  let out = s.replace(/^\[sched\] 거부: /, "");
  // root가 보통 홈 아래에 있으므로 root를 먼저 바꾼다.
  const rootRe = root ? pathPattern(root) : null;
  if (rootRe) out = out.replace(rootRe, "<root>");
  const homeRe = pathPattern(homedir());
  if (homeRe) out = out.replace(homeRe, "%USERPROFILE%");
  for (const re of SECRET_PATTERNS) out = out.replace(re, "[REDACTED]");
  out = out.replace(OPAQUE, (m) =>
    /[A-Z]/.test(m) && /[a-z]/.test(m) && !/^[0-9a-fA-F]+$/.test(m) ? "[REDACTED]" : m);
  return cut(out, 1000);
}

// ---------- 도구 코드 (§5.2.6) ----------

export function toToolCode(r: CoreResult, kind: "read" | "mutation"): ResultCode {
  switch (r.code) {
    case "OK": return "OK";
    case "REFUSED": return "REFUSED";
    case "BUSY": return "BUSY";
    case "NEEDS_USER": return "NEEDS_USER";
    case "SPAWN_FAILED": return "ENVIRONMENT";
    default: return kind === "read" ? "ENVIRONMENT" : "UNKNOWN";
  }
}

// ---------- 값 검사 ----------

function checkId(v: unknown, what: string): string {
  if (typeof v !== "string" || !SAFE_ID.test(v)) throw new InvalidArg(`${what}: 형식이 맞지 않다`);
  return v;
}
function checkName(v: unknown, what: string): string {
  if (typeof v !== "string" || !ASSIGNMENT.test(v)) throw new InvalidArg(`${what}: 배정 이름 형식이 맞지 않다`);
  return v;
}
function checkSha(v: unknown): string {
  if (typeof v !== "string" || !SHA40.test(v)) throw new InvalidArg("sha: 40자 소문자 hex가 아니다");
  return v;
}
function checkEnum<T extends string>(v: unknown, allowed: readonly T[], what: string): T {
  if (typeof v !== "string" || !(allowed as readonly string[]).includes(v)) throw new InvalidArg(`${what}: 허용 값이 아니다`);
  return v as T;
}
function checkText(v: unknown, what: string, max: number = TEXT_MAX): string {
  if (typeof v !== "string") throw new InvalidArg(`${what}: 문자열이 아니다`);
  if (v.includes("\u0000")) throw new InvalidArg(`${what}: NUL 문자 포함`);
  const n = [...v].length;
  if (n < 1 || n > max) throw new InvalidArg(`${what}: 1~${max}자여야 한다`);
  return v;
}
function checkToken(v: unknown, what: string): string {
  if (typeof v !== "string" || v.length < 1 || v.length > 512 || /[\u0000\r\n]/.test(v)) {
    throw new InvalidArg(`${what}: 토큰이 없거나 형식이 맞지 않다`);
  }
  return v;
}
function checkList(v: unknown, what: string, min: number, max: number): readonly unknown[] {
  if (!Array.isArray(v) || v.length < min || v.length > max) throw new InvalidArg(`${what}: 항목 수는 ${min}~${max}개다`);
  return v;
}

/** M2-DESIGN §5.3.1 normPath와 같은 규칙(resolve → realpath(없으면 resolve) → win32 소문자 → '/' → 끝 '/' 제거). */
function normPath(p: string): string {
  let r = path.resolve(p);
  try {
    r = realpathSync(r);
  } catch {
    // 없는 경로는 resolve 값으로 비교한다
  }
  if (process.platform === "win32") r = r.toLowerCase();
  r = r.replace(/\\/g, "/");
  while (r.endsWith("/")) r = r.slice(0, -1);
  return r;
}

function isFile(p: string): boolean {
  try {
    return statSync(p).isFile();
  } catch {
    return false;
  }
}
function isDir(p: string): boolean {
  try {
    return statSync(p).isDirectory();
  } catch {
    return false;
  }
}

// ---------- 프로세스 실행 ----------

type Raw =
  | { kind: "spawn_failed"; message: string }
  | { kind: "timeout"; stdout: string; stderr: string }
  | { kind: "exit"; code: number | null; stdout: string; stderr: string };

const KILL_GRACE_MS = 5000;

function decode(chunks: Buffer[]): string {
  return new TextDecoder("utf-8").decode(Buffer.concat(chunks));
}

function errCode(e: unknown): string {
  const c = (e as { code?: unknown } | null)?.code;
  return typeof c === "string" ? c : "spawn error";
}

function killTree(child: ChildProcess): Promise<void> {
  const pid = child.pid;
  if (pid === undefined) return Promise.resolve();
  if (process.platform === "win32") {
    return new Promise((resolve) => {
      try {
        const k = nodeSpawn("taskkill", ["/PID", String(pid), "/T", "/F"], { shell: false, windowsHide: true, stdio: "ignore" });
        k.once("error", () => resolve());
        k.once("close", () => resolve());
      } catch {
        resolve();
      }
    });
  }
  try {
    process.kill(-pid, "SIGKILL"); // detached로 띄운 자기 자식의 프로세스 그룹
  } catch {
    try {
      child.kill("SIGKILL");
    } catch {
      // 이미 끝났다
    }
  }
  return Promise.resolve();
}

function runProcess(spawnFn: SpawnFn, command: string, args: readonly string[], cwd: string,
  env: Record<string, string>, timeoutMs: number): Promise<Raw> {
  return new Promise((resolve) => {
    const out: Buffer[] = [];
    const err: Buffer[] = [];
    let settled = false;
    let timedOut = false;
    let spawnError: string | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let grace: ReturnType<typeof setTimeout> | undefined;
    const finish = (r: Raw): void => {
      if (settled) return;
      settled = true;
      if (timer !== undefined) clearTimeout(timer);
      if (grace !== undefined) clearTimeout(grace);
      resolve(r);
    };
    let child: ChildProcess;
    try {
      // stdin은 pipe로 열고 바로 닫는다. "ignore"(NUL 장치)는 Windows Python에서 isatty()가 True라
      // Core의 TTY 확인이 뜰 수 있다(RU-15). 닫힌 pipe는 isatty False, 읽기 즉시 EOF다.
      child = spawnFn(command, args, {
        cwd, env, shell: false, windowsHide: true, stdio: ["pipe", "pipe", "pipe"],
        detached: process.platform !== "win32",
      });
    } catch (e) {
      finish({ kind: "spawn_failed", message: errCode(e) });
      return;
    }
    child.on("error", (e: Error) => {
      if (child.pid === undefined) {
        spawnError = errCode(e);
        finish({ kind: "spawn_failed", message: spawnError });
      }
    });
    if (child.stdin) {
      (child.stdin as unknown as { on(ev: string, fn: () => void): void }).on("error", () => {});
      child.stdin.end();
    }
    child.stdout?.on("data", (c: Buffer) => { out.push(c); });
    child.stderr?.on("data", (c: Buffer) => { err.push(c); });
    child.on("close", (code: number | null) => {
      if (spawnError !== null) finish({ kind: "spawn_failed", message: spawnError });
      else if (timedOut) finish({ kind: "timeout", stdout: decode(out), stderr: decode(err) });
      else finish({ kind: "exit", code, stdout: decode(out), stderr: decode(err) });
    });
    timer = setTimeout(() => {
      timedOut = true;
      void killTree(child).then(() => {
        grace = setTimeout(() => finish({ kind: "timeout", stdout: decode(out), stderr: decode(err) }), KILL_GRACE_MS);
      });
    }, timeoutMs);
  });
}

const BUSY_PHRASE = "상태 잠금을 얻지 못했다";
const USER_PHRASES = ["사용자 확인이 필요하다", "user_only", "사용자만 답하는 결정"];

function coreResult(raw: Raw, durationMs: number, timeoutMs: number, root: string): CoreResult {
  const r = (code: CoreCode, exitCode: number | null, json: unknown | null, stdout: string, msg: string): CoreResult =>
    ({ code, exitCode, json, stdout, safeMessage: msg === "" ? "" : safeText(msg, root), durationMs });
  if (raw.kind === "spawn_failed") return r("SPAWN_FAILED", null, null, "", `Core를 실행하지 못했다(${raw.message})`);
  if (raw.kind === "timeout") {
    return r("TIMEOUT", null, null, raw.stdout, `Core 호출이 시간 제한(${Math.round(timeoutMs / 1000)}초)을 넘겨 중단했다`);
  }
  const detail = raw.stderr.trim() || raw.stdout.trim();
  if (raw.code === 0) {
    try {
      return r("OK", 0, JSON.parse(raw.stdout.trim()) as unknown, raw.stdout, "");
    } catch {
      return r("BAD_OUTPUT", 0, null, raw.stdout, "Core 출력이 JSON이 아니다");
    }
  }
  if (raw.code === 2) {
    if (raw.stderr.includes(BUSY_PHRASE)) return r("BUSY", 2, null, raw.stdout, detail);
    if (USER_PHRASES.some((p) => raw.stderr.includes(p))) return r("NEEDS_USER", 2, null, raw.stdout, detail);
    return r("REFUSED", 2, null, raw.stdout, detail || "Core가 거부했다");
  }
  return r("FAILED", raw.code, null, raw.stdout, detail || `Core가 종료 코드 ${String(raw.code)}로 끝났다`);
}

// ---------- 클라이언트 ----------

function checkDeps(deps: Record<string, unknown> | undefined): EngineDeps {
  if (deps === undefined) return {};
  for (const k of Object.keys(deps)) {
    if (!["spawn", "now", "timeoutMs"].includes(k)) throw new Error(`unknown engine deps key: ${k}`);
  }
  if (deps.spawn !== undefined && typeof deps.spawn !== "function") throw new Error("engine deps.spawn: function이 아니다");
  if (deps.now !== undefined && typeof deps.now !== "function") throw new Error("engine deps.now: function이 아니다");
  if (deps.timeoutMs !== undefined && !(typeof deps.timeoutMs === "number" && deps.timeoutMs > 0)) {
    throw new Error("engine deps.timeoutMs: 양수가 아니다");
  }
  return deps as EngineDeps;
}

const T30 = 30_000;
const T60 = 60_000;
const T120 = 120_000;
const T_VERIFY = 900_000;
const T_INTEGRATE = 3_600_000;

export function createEngineClient(t: CoreTarget, deps?: Record<string, unknown>): EngineClient {
  const d = checkDeps(deps);
  const spawnFn: SpawnFn = d.spawn ?? (nodeSpawn as SpawnFn);
  const now = d.now ?? Date.now;
  const root = path.resolve(t.root);
  if (normPath(t.coreDir) !== normPath(path.join(root, ".claude", "hooks"))) throw new Error("core not found: coreDir");
  const coreDir = path.resolve(t.coreDir);
  for (const name of ["sched.py", "verify.py", "integrate.py"]) {
    if (!isFile(path.join(coreDir, name))) throw new Error(`core not found: ${name}`);
  }
  if (typeof t.python !== "string" || !path.isAbsolute(t.python) || !isFile(t.python)) {
    throw new Error("core not found: python");
  }
  if (typeof t.fence !== "string" || t.fence === "" || /[\u0000\r\n]/.test(t.fence)) throw new Error("invalid fence");
  const python = t.python;
  const fence = t.fence;
  const worktrees = normPath(path.join(root, ".claude", "worktrees"));
  // 메인 체크아웃 조건(§5.3.1)에서 commonDir = <root>/.git 이다.
  const projectKey = createHash("sha256").update(hostname() + "\n" + normPath(path.join(root, ".git")), "utf8")
    .digest("hex").slice(0, 16);
  const fileBase = normPath(path.join(tmpdir(), "asterbraid-paseo", projectKey));
  const runningVerify = new Set<string>();
  let integrateRunning = false;

  const limit = (ms: number): number => d.timeoutMs ?? ms;

  function checkWt(v: unknown): string {
    if (typeof v !== "string" || !path.isAbsolute(v) || !isDir(v)) throw new InvalidArg("wt: 폴더가 아니다");
    const n = normPath(v);
    if (n.slice(0, n.lastIndexOf("/")) !== worktrees) throw new InvalidArg("wt: <root>/.claude/worktrees/ 바로 아래 폴더가 아니다");
    return v;
  }
  function checkFile(v: unknown): string {
    if (typeof v !== "string" || !path.isAbsolute(v) || !isFile(v)) throw new InvalidArg("file: 절대 경로 파일이 아니다");
    if (!normPath(v).startsWith(fileBase + "/")) throw new InvalidArg("file: bridge 임시 폴더 밖이다");
    return v;
  }

  function script(name: "sched" | "verify" | "integrate"): string {
    return path.join(coreDir, `${name}.py`);
  }

  async function runScript(name: "sched" | "verify" | "integrate", args: string[], cwd: string, timeoutMs: number,
    extra: Record<string, string>): Promise<{ raw: Raw; durationMs: number; timeoutMs: number }> {
    const env = childEnv(process.env, { ASTERBRAID_OWNER: fence, ...extra });
    const started = now();
    const ms = limit(timeoutMs);
    const raw = await runProcess(spawnFn, python, [script(name), ...args], cwd, env, ms);
    return { raw, durationMs: now() - started, timeoutMs: ms };
  }

  async function sched(args: string[], cwd: string, timeoutMs: number, extra: Record<string, string> = {}): Promise<CoreResult> {
    const { raw, durationMs, timeoutMs: ms } = await runScript("sched", args, cwd, timeoutMs, extra);
    return coreResult(raw, durationMs, ms, root);
  }

  function status(): Promise<CoreResult> {
    return sched(["status", "--json"], root, T30);
  }

  // §R2-A.4 토큰 규칙: answer·comment·adopt·cancel과 replaces가 있는 add에만 넣고, 그때 null이면 InvalidArg.
  // 토큰이 필요 없는 호출에 온 값은 넣지 않는다(무시).
  function managerEnv(token: string | null): Record<string, string> {
    if (token === null || token === undefined) throw new InvalidArg("manager token 필요");
    return { ASTERBRAID_MANAGER_TOKEN: checkToken(token, "managerToken") };
  }

  function decideArgs(req: DecideRequest, token: string | null): { args: string[]; extra: Record<string, string> } {
    if (req === null || typeof req !== "object") throw new InvalidArg("req: 객체가 아니다");
    const id = checkId(req.id, "id");
    switch (req.action) {
      case "add": {
        const kind = checkEnum(req.kind, DECISION_KINDS, "kind");
        const hold = checkEnum(req.hold, ["start", "merge"] as const, "hold");
        const tasks = checkList(req.tasks, "tasks", 0, 64).map((x, i) => checkId(x, `tasks[${i}]`));
        const options = checkList(req.options, "options", 2, 6);
        const opt: string[] = [];
        const pros: string[] = [];
        const cons: string[] = [];
        options.forEach((o, i) => {
          const r = (o ?? {}) as { key?: unknown; label?: unknown; pros?: unknown; cons?: unknown };
          const key = checkText(r.key, `options[${i}].key`, 64);
          // Core는 'KEY: 내용'을 첫 ':'에서 나누고 앞뒤 공백을 지운다. 키가 그대로 왕복하도록 ':'·앞뒤 공백을 거부한다.
          if (key.includes(":") || key.trim() !== key) throw new InvalidArg(`options[${i}].key: ':'나 앞뒤 공백을 쓸 수 없다`);
          checkText(r.label, `options[${i}].label`);
          opt.push(checkText(`${key}: ${String(r.label)}`, `options[${i}]`));
          if (r.pros !== undefined) pros.push(checkText(`${key}: ${checkText(r.pros, `options[${i}].pros`)}`, `options[${i}].pros`));
          if (r.cons !== undefined) cons.push(checkText(`${key}: ${checkText(r.cons, `options[${i}].cons`)}`, `options[${i}].cons`));
        });
        const args = ["decide", "add", `--id=${id}`, `--title=${checkText(req.title, "title")}`,
          `--question=${checkText(req.question, "question")}`, `--kind=${kind}`, `--tasks=${tasks.join(",")}`,
          ...opt.map((x) => `--option=${x}`), ...pros.map((x) => `--pros=${x}`), ...cons.map((x) => `--cons=${x}`)];
        if (req.recommend !== undefined) {
          args.push(`--recommend=${checkText(req.recommend, "recommend")}`, `--why=${checkText(req.why, "why")}`);
        } else if (req.why !== undefined) {
          throw new InvalidArg("why: recommend 없이 줄 수 없다");
        }
        args.push(`--hold=${hold}`);
        if (typeof req.askUser !== "boolean") throw new InvalidArg("askUser: boolean이 아니다");
        if (req.askUser) args.push("--ask-user");
        if (req.replaces !== undefined) {
          args.push(`--replaces=${checkId(req.replaces, "replaces")}`);
          return { args, extra: managerEnv(token) };
        }
        return { args, extra: {} };
      }
      case "answer":
        return {
          args: ["decide", "answer", id, `--choice=${checkText(req.choice, "choice")}`, `--note=${checkText(req.note, "note")}`, "--by=user"],
          extra: managerEnv(token),
        };
      case "comment":
        return { args: ["decide", "comment", id, `--note=${checkText(req.note, "note")}`, "--by=user"], extra: managerEnv(token) };
      case "adopt":
        return { args: ["decide", "adopt", id], extra: managerEnv(token) };
      case "cancel":
        return {
          args: ["decide", "cancel", id, `--reason=${checkText(req.reason, "reason")}`, "--by=user"],
          extra: managerEnv(token),
        };
      default:
        throw new InvalidArg("action: 허용 값이 아니다");
    }
  }

  function busyHandle(summary: string): JobHandle {
    return { jobId: randomUUID(), done: Promise.resolve({ code: "BUSY", summary, report: null, integrateStatus: null }) };
  }

  function outcome(code: ResultCode, summary: string, report: JobOutcome["report"] = null,
    integrateStatus: string | null = null): JobOutcome {
    return { code, summary: cut(safeText(summary, root), 300), report, integrateStatus };
  }

  async function readReport(wt: string): Promise<JobOutcome["report"]> {
    const env = childEnv(process.env, {});
    const raw = await runProcess(spawnFn, "git", ["-C", wt, "rev-parse", "--git-path", "claude-verify-report.json"],
      wt, env, limit(T30));
    if (raw.kind !== "exit" || raw.code !== 0 || raw.stdout.trim() === "") return null;
    try {
      const data = JSON.parse(readFileSync(path.resolve(wt, raw.stdout.trim()), "utf8")) as Record<string, unknown>;
      const s = (v: unknown): string => (typeof v === "string" ? v : "");
      return { status: s(data.status), scope: s(data.scope), commit: s(data.commit) };
    } catch {
      return null;
    }
  }

  async function verifyJob(wt: string, sha: string): Promise<JobOutcome> {
    const { raw } = await runScript("verify", ["--target", wt, "--force"], root, T_VERIFY, {});
    if (raw.kind === "timeout") return outcome("ENVIRONMENT", "verify가 시간 제한을 넘겨 중단했다");
    if (raw.kind === "spawn_failed") return outcome("ENVIRONMENT", `verify를 실행하지 못했다(${raw.message})`);
    const report = await readReport(wt);
    if (report === null) return outcome("ENVIRONMENT", "verify 보고서가 없다");
    const line = `verify ${report.status} scope=${report.scope} commit=${report.commit.slice(0, 10)}`;
    if (report.status === "BLOCKED") return outcome("ENVIRONMENT", line, report);
    if (report.status === "PASS" && report.scope === "full" && report.commit === sha) return outcome("OK", line, report);
    return outcome("TEST_FAILED", line, report);
  }

  async function integrateJob(id: string): Promise<JobOutcome> {
    const { raw } = await runScript("integrate", [id], root, T_INTEGRATE, {});
    const recover = "통합 결과를 모른다. 사용자가 'sched recover'로 확인한다";
    if (raw.kind !== "exit") return outcome("UNKNOWN", raw.kind === "timeout" ? `통합이 시간 제한을 넘겨 중단했다. ${recover}` : recover);
    const lines = raw.stdout.split(/\r?\n/).filter((l) => /^\[integrate\] [A-Z_]+:/.test(l));
    const last = lines.length > 0 ? lines[lines.length - 1] : null;
    if (last === null) return outcome("UNKNOWN", `통합 출력에 결과 줄이 없다. ${recover}`);
    const st = /^\[integrate\] ([A-Z_]+):/.exec(last)![1];
    switch (st) {
      case "MERGED": {
        const s = await status();
        const tasks = (s.json as { tasks?: unknown } | null)?.tasks;
        const task = Array.isArray(tasks)
          ? (tasks as unknown[]).find((x) => (x as { id?: unknown } | null)?.id === id) as { state?: unknown } | undefined
          : undefined;
        if (s.code === "OK" && task?.state === "COMPLETED") return outcome("OK", last, null, st);
        return outcome("UNKNOWN", `${last} (작업 상태를 COMPLETED로 확인하지 못했다. ${recover})`, null, st);
      }
      case "BUSY": return outcome("BUSY", last, null, st);
      case "REJECTED": case "BLOCKED": case "STALE": return outcome("REFUSED", last, null, st);
      case "CONFLICT": case "FAIL": return outcome("TEST_FAILED", last, null, st);
      default: return outcome("UNKNOWN", `${last} (${recover})`, null, st);
    }
  }

  const target: CoreTarget = Object.freeze({ root: t.root, coreDir: t.coreDir, python: t.python, fence: t.fence });

  return {
    target,
    status,
    ownerStatus: () => sched(["owner", "status"], root, T30),
    next: (pool) => sched(["next", "--pool", checkEnum(pool, ["implement", "verify", "merge"] as const, "pool")], root, T30),
    handoffShow: (id) => sched(["handoff", "show", checkId(id, "id")], root, T30),
    cleanupDryRun: () => sched(["cleanup", "--dry-run"], root, T60),
    load: (file) => sched(["load", checkFile(file)], root, T30),
    start: (id, pool, agent, replace) => {
      const args = ["start", checkId(id, "id"), "--pool", checkEnum(pool, ["implement", "verify"] as const, "pool"),
        `--agent=${checkName(agent, "agent")}`];
      if (replace !== undefined) args.push(`--replace=${checkName(replace, "replace")}`);
      return sched(args, root, T30);
    },
    submit: (id, wt) => {
      const args = ["submit", checkId(id, "id")];
      return sched(args, checkWt(wt), T60);
    },
    sync: (id, wt) => {
      const args = ["sync", checkId(id, "id")];
      return sched(args, checkWt(wt), T120);
    },
    evidence: (id, name, verdict, sha, scope, notes, token) => {
      const args = ["evidence", checkId(id, "id"), `--verifier=${checkName(name, "name")}`,
        `--verdict=${checkEnum(verdict, ["PASS", "FAIL"] as const, "verdict")}`,
        `--sha=${checkSha(sha)}`,
        `--scope=${checkText(scope, "scope", 200)}`, `--notes=${checkText(notes, "notes")}`];
      return sched(args, root, T30, { ASTERBRAID_VERIFIER_TOKEN: checkToken(token, "token") });
    },
    fail: (id, reason) => sched(["fail", checkId(id, "id"), `--reason=${checkText(reason, "reason")}`], root, T30),
    decide: (req, managerToken) => {
      const { args, extra } = decideArgs(req, managerToken);
      return sched(args, root, T30, extra);
    },
    handoffWrite: (id, file) => {
      const args = ["handoff", "write", checkId(id, "id"), `--file=${checkFile(file)}`];
      return sched(args, root, T30);
    },
    startVerifyJob: (id, wt, sha) => {
      checkId(id, "id");
      checkWt(wt);
      checkSha(sha);
      if (runningVerify.has(id)) return busyHandle("이 작업의 verify job이 이미 실행 중이다");
      runningVerify.add(id);
      const done = verifyJob(wt, sha)
        .catch(() => outcome("ENVIRONMENT", "verify job을 판정하지 못했다"))
        .finally(() => { runningVerify.delete(id); });
      return { jobId: randomUUID(), done };
    },
    startIntegrateJob: (id) => {
      checkId(id, "id");
      if (integrateRunning) return busyHandle("이 프로젝트의 integrate job이 이미 실행 중이다");
      integrateRunning = true;
      const done = integrateJob(id)
        .catch(() => outcome("UNKNOWN", "통합 결과를 모른다. 사용자가 'sched recover'로 확인한다"))
        .finally(() => { integrateRunning = false; });
      return { jobId: randomUUID(), done };
    },
  };
}
