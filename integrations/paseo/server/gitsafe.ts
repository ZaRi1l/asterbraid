// git 안전 장치(M2-DESIGN §5.10, ALT §6 패턴): 실행 키 지문, 검토 상태 스냅숏·복원, tree 일치, 평문 diff, 안전 git 호출.
// host 패키지(@getpaseo/plugin, zod)를 import하지 않는다(B-13). shell을 쓰지 않는다.
import { spawn } from "node:child_process";
import * as fs from "node:fs";
import { createHash } from "node:crypto";
import { homedir, tmpdir } from "node:os";
import { isAbsolute, join, resolve } from "node:path";
import { SHA40 } from "../shared/contracts.ts";
import type { CheckoutSnapshot } from "../shared/contracts.ts";

// ambient.d.ts(경로 A)에 없는 fs 기능만 좁혀 쓴다.
const fsx = fs as unknown as {
  lstatSync(p: string): { mode: number; isFile(): boolean; isDirectory(): boolean; isSymbolicLink(): boolean };
  readlinkSync(p: string): string;
  realpathSync: { native(p: string): string };
};

export interface Fingerprint {
  sha256: string;          // shared + worktree 전체
  sharedSha256: string;    // system·global·local·command 범위 설정 + hook + info/attributes
  worktreeSha256: string;  // worktree 범위 설정 + config.worktree 파일
  worktreeEntries: number; // worktree 범위의 실행 키 항목 수
  keys: Record<string, string>;  // "<scope>:<이름>" 또는 "hook:<상대경로>" → 값 sha256
}

export interface GitResult { exitCode: number | null; stdout: Buffer; stderr: string; timedOut: boolean; }

/** 지문이 기준과 다르다. 호출부는 REFUSED(UNSAFE_GIT)로 바꾸고 Core·git을 부르지 않는다. */
export class UnsafeGitError extends Error {
  readonly keys: string[];
  constructor(keys: string[], detail: string) {
    super(`UNSAFE_GIT: ${detail}${keys.length ? ` (바뀐 키 ${keys.join(", ")})` : ""}`);
    this.name = "UnsafeGitError";
    this.keys = keys;
  }
}

/** 허용하지 않는 path·rev 인자. 호출부는 INVALID로 바꾼다. git을 부르지 않는다. */
export class InvalidGitArg extends Error {
  constructor(message: string) {
    super(message);
    this.name = "InvalidGitArg";
  }
}

export const EMPTY_HOOKS_DIR: string = join(tmpdir(), "asterbraid-paseo", "empty-hooks");
export const DIFF_MAX_BYTES = 200 * 1024;
export const DIFF_TRUNCATED = "…(잘림)";
const HOOK_ENTRY_MAX = 5000;

const EXEC_PREFIXES = ["filter.", "diff.", "merge.", "include.", "includeif.", "commit.", "gpg.", "alias.", "remote.",
  "url.", "credential.", "http.", "rerere.", "trailer.", "extensions."];
const EXEC_EXACT = new Set(["core.hookspath", "core.attributesfile", "core.fsmonitor", "core.sshcommand", "core.askpass",
  "core.worktree"]);
const READ_COMMANDS = new Set(["status", "diff", "rev-parse", "config", "ls-files", "cat-file", "log", "show", "ls-tree"]);

const ENV_DROP_PREFIX = ["ASTERBRAID_", "CLAUDE_", "PASEO_"];
const ENV_DROP_EXACT = new Set(["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
  "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT",
  // §5.2.3보다 넓힌 것: 안전 git이 외부 프로그램을 부르는 길(실행 폴더·ssh·askpass·외부 diff).
  // GIT_CONFIG_GLOBAL·GIT_CONFIG_SYSTEM은 남긴다. Core가 부르는 git과 같은 설정을 지문에 담아야 한다.
  "GIT_EXEC_PATH", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_EXTERNAL_DIFF"]);
const ENV_DROP_PART = ["TOKEN", "SECRET", "PASSWORD", "PASSWD", "APIKEY", "API_KEY", "ACCESS_KEY", "PRIVATE_KEY",
  "CREDENTIAL", "COOKIE"];

function sha256(data: string | Uint8Array): string {
  return createHash("sha256").update(data).digest("hex");
}

const EMPTY_SHA256 = sha256("");

/** §5.2.3 childEnv와 같은 제거 규칙(토큰 없음). git에는 ASTERBRAID_OWNER가 필요 없어 넣지 않는다. */
function gitEnv(read: boolean): Record<string, string> {
  const env: Record<string, string> = {};
  for (const [name, value] of Object.entries(process.env)) {
    if (value === undefined) continue;
    const up = name.toUpperCase();
    if (ENV_DROP_PREFIX.some((p) => up.startsWith(p))) continue;
    if (ENV_DROP_EXACT.has(up)) continue;
    if (up.startsWith("VERIFY_") && up !== "VERIFY_TIMEOUT") continue;
    if (ENV_DROP_PART.some((p) => up.includes(p))) continue;
    env[name] = value;
  }
  env.GIT_TERMINAL_PROMPT = "0";
  if (read) env.GIT_OPTIONAL_LOCKS = "0";
  return env;
}

function emptyHooksDir(): string {
  fs.mkdirSync(EMPTY_HOOKS_DIR, { recursive: true });
  if (fs.readdirSync(EMPTY_HOOKS_DIR).length > 0) throw new Error(`빈 hook 폴더가 비어 있지 않다: ${EMPTY_HOOKS_DIR}`);
  return EMPTY_HOOKS_DIR;
}

/** §5.10.4: hook·fsmonitor·pager·외부 diff를 끈 git 호출. shell 없음, stdin 닫음. */
export function safeGit(cwd: string, args: readonly string[], timeoutMs: number = 60000): Promise<GitResult> {
  const argv = ["-c", `core.hooksPath=${emptyHooksDir()}`, "-c", "core.fsmonitor=false", "-c", "core.pager=cat",
    "-c", "diff.external=", "-c", "protocol.file.allow=user", ...args];
  let i = 0;
  while (args[i] === "-c") i += 2;
  const read = i < args.length && READ_COMMANDS.has(args[i]);
  return new Promise((done) => {
    const out: Buffer[] = [];
    const err: Buffer[] = [];
    let timedOut = false;
    let settled = false;
    const finish = (exitCode: number | null, extra: string): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      done({ exitCode, stdout: Buffer.concat(out), stderr: Buffer.concat(err).toString("utf8") + extra, timedOut });
    };
    const child = spawn("git", argv, { cwd, env: gitEnv(read), shell: false, windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"] });
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill("SIGKILL");
    }, timeoutMs);
    child.stdout?.on("data", (c: Buffer) => { out.push(c); });
    child.stderr?.on("data", (c: Buffer) => { err.push(c); });
    child.on("error", (e: Error) => finish(null, `\n${e.message}`));
    child.on("close", (code: number | null) => finish(timedOut ? null : code, timedOut ? "\ntimeout" : ""));
  });
}

async function gitOk(cwd: string, args: readonly string[]): Promise<Buffer> {
  const r = await safeGit(cwd, args);
  if (r.exitCode !== 0) {
    throw new Error(`git ${args[0]} 실패(${r.timedOut ? "시간 초과" : `exit ${r.exitCode}`}): ${r.stderr.trim().slice(0, 500)}`);
  }
  return r.stdout;
}

function isExecKey(name: string): boolean {
  return EXEC_EXACT.has(name) || EXEC_PREFIXES.some((p) => name.startsWith(p));
}

/** 드라이브 대소문자·`\`·junction·상대 경로 차이로 같은 파일이 다른 문자열이 되지 않게 한다. */
function canonPath(p: string, cwd: string): string {
  const abs = resolve(cwd, p);
  let real = abs;
  try {
    real = fsx.realpathSync.native(abs);
  } catch {
    // 없는 파일은 경로 문자열로만 비교한다.
  }
  return real.replace(/\\/g, "/").replace(/^([a-z]):/, (_m: string, d: string) => `${d.toUpperCase()}:`);
}

function canonOrigin(origin: string, cwd: string): string {
  return origin.startsWith("file:") ? `file:${canonPath(origin.slice(5), cwd)}` : origin;
}

interface ConfigEntry { scope: string; origin: string; name: string; value: string; }

function parseConfigList(raw: Buffer): ConfigEntry[] {
  const parts = raw.toString("utf8").split("\0");
  const entries: ConfigEntry[] = [];
  for (let i = 0; i + 2 < parts.length; i += 3) {
    const kv = parts[i + 2];
    const nl = kv.indexOf("\n");
    entries.push({ scope: parts[i], origin: parts[i + 1], name: (nl < 0 ? kv : kv.slice(0, nl)).toLowerCase(),
      value: nl < 0 ? "" : kv.slice(nl + 1) });
  }
  return entries;
}

function fileSha(p: string): string {
  try {
    return sha256(fs.readFileSync(p));
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code === "ENOENT") return "-";
    throw e;
  }
}

/** 폴더 아래 모든 항목: `상대경로\0종류\0mode\0(내용 sha256 | 링크 대상)`. 링크·junction은 따라가지 않는다. */
function hookEntries(dir: string, label: string, keys: Record<string, string>): string[] {
  const out: string[] = [];
  let top: fs.Stats;
  try {
    top = fs.statSync(dir);
  } catch {
    return out;
  }
  if (!top.isDirectory()) return out;
  const walk = (abs: string, rel: string): void => {
    for (const name of fs.readdirSync(abs).sort()) {
      if (out.length >= HOOK_ENTRY_MAX) throw new Error(`hook 항목이 너무 많다(${HOOK_ENTRY_MAX} 초과): ${label}`);
      const full = join(abs, name);
      const r = rel ? `${rel}/${name}` : name;
      const st = fsx.lstatSync(full);
      const mode = (st.mode & 0o7777).toString(8);
      let entry: string;
      if (st.isSymbolicLink()) entry = `${label}/${r}\0symlink\0${mode}\0${fsx.readlinkSync(full)}`;
      else if (st.isDirectory()) entry = `${label}/${r}\0dir\0${mode}\0`;
      else entry = `${label}/${r}\0file\0${mode}\0${sha256(fs.readFileSync(full))}`;
      out.push(entry);
      keys[`hook:${label}/${r}`] = sha256(entry);
      if (st.isDirectory() && !st.isSymbolicLink()) walk(full, r);
    }
  };
  walk(dir, "");
  return out;
}

/** §5.10.1: cwd(실제 실행 위치)의 실행 키 지문. 값 자체는 돌려주지 않는다. */
export async function fingerprint(cwd: string): Promise<Fingerprint> {
  const rp = (await gitOk(cwd, ["rev-parse", "--path-format=absolute", "--git-common-dir", "--git-path",
    "config.worktree", "--show-toplevel"])).toString("utf8").split(/\r?\n/);
  const [commonDir, configWorktree, toplevel] = rp;
  if (!commonDir || !configWorktree || !toplevel) throw new Error("git rev-parse 출력이 예상과 다르다");
  const list = parseConfigList(await gitOk(cwd, ["config", "--list", "--show-origin", "--show-scope", "-z"]));

  const keys: Record<string, string> = {};
  const multi: Record<string, string[]> = {};
  const shared: string[] = [];
  const worktree: string[] = [];
  let hooksPath: string | null = null;
  let hooksPathScope = "";
  for (const e of list) {
    if (!isExecKey(e.name)) continue;
    const origin = canonOrigin(e.origin, cwd);
    const line = `${e.scope}\0${origin}\0${e.name}\0${e.value}`;
    (e.scope === "worktree" ? worktree : shared).push(line);
    const k = `${e.scope}:${e.name}`;
    (multi[k] ??= []).push(`${origin}\0${e.value}`);
    // 안전 git이 넣는 command 범위 값은 실제 hook 폴더가 아니다.
    if (e.name === "core.hookspath" && e.scope !== "command") {
      hooksPath = e.value;
      hooksPathScope = e.scope;
    }
  }
  for (const [k, vals] of Object.entries(multi)) keys[k] = sha256(vals.join("\0"));
  const worktreeEntries = worktree.length;

  const hooks = hookEntries(join(commonDir, "hooks"), "hooks", keys);
  if (hooksPath) {
    const hp: string = hooksPath;
    const dir = hp.startsWith("~/") ? join(homedir(), hp.slice(2)) : isAbsolute(hp) ? hp : resolve(toplevel, hp);
    // worktree 범위 설정이 고른 hook 폴더는 그 worktree 부분에 넣는다(다른 worktree에 섞이지 않게).
    (hooksPathScope === "worktree" ? worktree : hooks).push(...hookEntries(dir, "hookspath", keys));
  }
  const attributes = fileSha(join(commonDir, "info", "attributes"));
  keys["info/attributes"] = attributes;
  const cw = fileSha(configWorktree);
  keys["config.worktree"] = cw;

  shared.sort();
  hooks.sort();
  worktree.sort();
  const sharedSha256 = sha256([...shared, ...hooks, `info/attributes\0${attributes}`].join("\n"));
  const worktreeSha256 = sha256([...worktree, `config.worktree\0${cw}`].join("\n"));
  return { sha256: sha256(`${sharedSha256}\n${worktreeSha256}`), sharedSha256, worktreeSha256, worktreeEntries, keys };
}

/** 바뀐(더해진·빠진 포함) `scope:이름`·hook 경로·`config.worktree`·`info/attributes`. */
export function diffKeys(a: Fingerprint, b: Fingerprint): string[] {
  const names = new Set([...Object.keys(a.keys), ...Object.keys(b.keys)]);
  return [...names].filter((k) => a.keys[k] !== b.keys[k]).sort();
}

function checkRev(rev: string, what: string): void {
  if (!rev || rev.startsWith("-") || /[\0\s]/.test(rev) || rev.length > 200) throw new InvalidGitArg(`${what}: 허용하지 않는 rev`);
}

/** §5.10.2: HEAD, index·추적 파일 상태(추적되지 않은 파일 제외), 지문. */
export async function snapshot(checkout: string): Promise<CheckoutSnapshot> {
  const head = (await gitOk(checkout, ["rev-parse", "HEAD"])).toString("utf8").trim();
  const status = await gitOk(checkout, ["status", "--porcelain=v1", "-z", "--untracked-files=no", "--ignored=no"]);
  const fp = await fingerprint(checkout);
  return { head, statusSha256: sha256(status), gitFingerprint: fp.sha256 };
}

/**
 * §5.10.2: 검토 상태를 sha로 되돌린다(ALT restoreReviewedState 순서).
 * expectedFingerprint(dispatch 때 스냅숏의 gitFingerprint)와 지금 지문이 다르면 복원하지 않고 UnsafeGitError.
 */
export async function restore(checkout: string, sha: string, expectedFingerprint: string): Promise<void> {
  if (!SHA40.test(sha)) throw new InvalidGitArg("sha: 40자 소문자 16진수가 아니다");
  const fp = await fingerprint(checkout);
  if (fp.sha256 !== expectedFingerprint) {
    throw new UnsafeGitError([], "checkout의 git 실행 설정·hook이 바뀌어 복원하지 않는다");
  }
  // HEAD가 브랜치를 가리키면 reset --soft가 그 브랜치 ref(통합 브랜치일 수도 있다)를 움직인다.
  // detached HEAD일 때만 복원한다. 어떤 브랜치 ref도 bridge가 움직이지 않는다.
  const sym = await safeGit(checkout, ["symbolic-ref", "-q", "HEAD"]);
  if (sym.exitCode === 0) {
    throw new UnsafeGitError([], "검증 checkout의 HEAD가 브랜치에 붙어 있어 복원하지 않는다(브랜치 ref를 움직이지 않는다)");
  }
  if (sym.exitCode !== 1) throw new Error(`git symbolic-ref 실패: ${sym.stderr.trim().slice(0, 500)}`);
  await gitOk(checkout, ["reset", "-q", "--soft", sha]);
  await gitOk(checkout, ["read-tree", sha]);
  await gitOk(checkout, ["checkout-index", "-a", "-f"]);
  await gitOk(checkout, ["clean", "-fdq", "-e", ".asterbraid-tmp/"]);
  const after = await snapshot(checkout);
  if (after.head !== sha || after.statusSha256 !== EMPTY_SHA256) throw new Error("복원 실패");
}

/** §5.10.3 */
export async function treeOf(repo: string, rev: string): Promise<string> {
  checkRev(rev, "rev");
  return (await gitOk(repo, ["rev-parse", "--verify", "--end-of-options", `${rev}^{tree}`])).toString("utf8").trim();
}

function checkDiffPath(p: string): void {
  if (p.length === 0 || p.length > 200) throw new InvalidGitArg("path: 1~200자여야 한다");
  if (p.includes("\0")) throw new InvalidGitArg("path: NUL");
  if (isAbsolute(p) || /^[A-Za-z]:/.test(p) || p.startsWith("/") || p.startsWith("\\")) {
    throw new InvalidGitArg("path: 절대 경로");
  }
  if (p.split(/[\\/]/).includes("..")) throw new InvalidGitArg("path: ..");
  if (p.startsWith(":")) throw new InvalidGitArg("path: pathspec 마법 문법");
}

/** §5.10.3: 외부 diff·textconv·색 없는 평문 diff. 200KB를 넘으면 자르고 `…(잘림)`. */
export async function plainDiff(repo: string, base: string, sha: string, path?: string): Promise<string> {
  checkRev(base, "base");
  checkRev(sha, "sha");
  if (path !== undefined) checkDiffPath(path);
  const args = ["-c", "core.quotepath=false", "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames",
    "--end-of-options", base, sha];
  if (path !== undefined) args.push("--", path);
  const out = await gitOk(repo, args);
  if (out.length <= DIFF_MAX_BYTES) return out.toString("utf8");
  return Buffer.from(out.subarray(0, DIFF_MAX_BYTES)).toString("utf8") + DIFF_TRUNCATED;
}

/**
 * §5.10.2·§5.7.3 checkout 정리: 그 checkout에서만 `git clean -fdq`(-x 없음) 뒤 `git worktree remove`(force 없음).
 * remove가 거부되면(추적 파일 수정 등) 지우지 않고 "kept".
 * 대상 확인을 못 맞추면 아무것도 지우지 않고 "kept": checkout ≠ root, 같은 common dir, checkout이 자기 toplevel,
 * root의 `git worktree list`에 연결 worktree(첫 항목 = 메인 제외)로 등록. 경로는 realpath·드라이브 대소문자로 맞춘다.
 */
export async function removeCheckout(root: string, checkout: string): Promise<"removed" | "kept"> {
  const target = await registeredLinkedWorktree(root, checkout);
  if (target === null) return "kept";
  const cleaned = await safeGit(target, ["clean", "-fdq"]);
  if (cleaned.exitCode !== 0) return "kept";
  const r = await safeGit(root, ["worktree", "remove", "--end-of-options", target]);
  return r.exitCode === 0 ? "removed" : "kept";
}

function samePath(a: string, b: string): boolean {
  return process.platform === "win32" ? a.toLowerCase() === b.toLowerCase() : a === b;
}

/** checkout이 root 저장소에 등록된 연결 worktree면 git이 기록한 경로, 아니면 null. */
async function registeredLinkedWorktree(root: string, checkout: string): Promise<string | null> {
  const cwdRoot = process.cwd();
  const rootCanon = canonPath(root, cwdRoot);
  const checkoutCanon = canonPath(checkout, cwdRoot);
  if (samePath(rootCanon, checkoutCanon)) return null;
  const info = async (dir: string): Promise<string[] | null> => {
    const r = await safeGit(dir, ["rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel"]);
    if (r.exitCode !== 0) return null;
    const lines = r.stdout.toString("utf8").split(/\r?\n/);
    return lines[0] && lines[1] ? [canonPath(lines[0], dir), canonPath(lines[1], dir)] : null;
  };
  const ri = await info(root);
  const ci = await info(checkout);
  if (ri === null || ci === null) return null;
  if (!samePath(ri[0], ci[0]) || !samePath(ci[1], checkoutCanon)) return null;
  const list = await safeGit(root, ["worktree", "list", "--porcelain", "-z"]);
  if (list.exitCode !== 0) return null;
  const paths = list.stdout.toString("utf8").split("\0").filter((l) => l.startsWith("worktree ")).map((l) => l.slice(9));
  for (const p of paths.slice(1)) {
    if (samePath(canonPath(p, root), checkoutCanon)) return p;
  }
  return null;
}
