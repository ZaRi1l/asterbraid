// Path A type declarations for tsc --noEmit of integrations/paseo (M2-DESIGN section 13).
// Hand-written: only the Node built-ins and host package parts the bridge uses. Not the real packages'
// types; they may differ from the real SDK (M2-LIVE checks the real load and tool calls).
// DOM globals (console, setTimeout, URL, TextEncoder, AbortController, ...) come from the default lib.
// Path B (approved @types/node, @getpaseo/plugin, zod) deletes this file.

interface ImportMeta {
  // url comes from the default lib (DOM).
  readonly dirname: string;
  readonly filename: string;
}

declare namespace NodeJS {
  type Signals = "SIGTERM" | "SIGKILL" | "SIGINT" | "SIGHUP";
  interface ErrnoException extends Error {
    errno?: number;
    code?: string;
    path?: string;
    syscall?: string;
  }
  interface Process {
    readonly argv: string[];
    readonly env: Record<string, string | undefined>;
    readonly execPath: string;
    readonly platform: string;
    readonly pid: number;
    exitCode: number | undefined;
    cwd(): string;
    exit(code?: number): never;
    kill(pid: number, signal?: Signals | number): true;
    on(event: string, listener: (...args: any[]) => void): Process;
  }
}
declare var process: NodeJS.Process;

interface Buffer extends Uint8Array {
  toString(encoding?: "utf8" | "utf-8" | "hex" | "base64" | "latin1"): string;
  equals(other: Uint8Array): boolean;
}
declare var Buffer: {
  from(data: string, encoding?: "utf8" | "utf-8" | "hex" | "base64" | "latin1"): Buffer;
  from(data: Uint8Array | readonly number[]): Buffer;
  alloc(size: number): Buffer;
  concat(list: readonly Uint8Array[]): Buffer;
  byteLength(s: string, encoding?: "utf8" | "utf-8"): number;
  isBuffer(v: unknown): v is Buffer;
};

declare module "node:fs" {
  type Encoding = "utf8" | "utf-8";
  export interface Stats {
    isFile(): boolean;
    isDirectory(): boolean;
    isSymbolicLink(): boolean;
    size: number;
    mtimeMs: number;
    ino: number;
    dev: number;
  }
  export interface Dirent {
    name: string;
    isFile(): boolean;
    isDirectory(): boolean;
    isSymbolicLink(): boolean;
  }
  export const constants: { O_CREAT: number; O_EXCL: number; O_WRONLY: number; O_RDONLY: number; F_OK: number };
  export function existsSync(path: string): boolean;
  export function readFileSync(path: string): Buffer;
  export function readFileSync(path: string, encoding: Encoding): string;
  export function readFileSync(path: string, options: { encoding: Encoding }): string;
  export function writeFileSync(path: string | number, data: string | Uint8Array, options?: Encoding | { encoding?: Encoding; mode?: number; flag?: string }): void;
  export function appendFileSync(path: string, data: string | Uint8Array, encoding?: Encoding): void;
  export function mkdirSync(path: string, options?: { recursive?: boolean; mode?: number }): string | undefined;
  export function mkdtempSync(prefix: string): string;
  export function rmSync(path: string, options?: { recursive?: boolean; force?: boolean }): void;
  export function readdirSync(path: string): string[];
  export function readdirSync(path: string, options: { withFileTypes: true }): Dirent[];
  export function statSync(path: string): Stats;
  export function lstatSync(path: string): Stats;
  export function renameSync(from: string, to: string): void;
  export function unlinkSync(path: string): void;
  export function copyFileSync(from: string, to: string): void;
  export function realpathSync(path: string): string;
  export function openSync(path: string, flags: string | number, mode?: number): number;
  export function closeSync(fd: number): void;
  export function fsyncSync(fd: number): void;
  export function writeSync(fd: number, data: string | Uint8Array): number;
}

declare module "node:fs/promises" {
  import type { Dirent, Stats } from "node:fs";
  type Encoding = "utf8" | "utf-8";
  export interface FileHandle {
    writeFile(data: string | Uint8Array, encoding?: Encoding): Promise<void>;
    readFile(encoding: Encoding): Promise<string>;
    sync(): Promise<void>;
    close(): Promise<void>;
  }
  export function readFile(path: string): Promise<Buffer>;
  export function readFile(path: string, encoding: Encoding): Promise<string>;
  export function readFile(path: string, options: { encoding: Encoding }): Promise<string>;
  export function writeFile(path: string, data: string | Uint8Array, options?: Encoding | { encoding?: Encoding; mode?: number; flag?: string }): Promise<void>;
  export function appendFile(path: string, data: string | Uint8Array, encoding?: Encoding): Promise<void>;
  export function mkdir(path: string, options?: { recursive?: boolean; mode?: number }): Promise<string | undefined>;
  export function mkdtemp(prefix: string): Promise<string>;
  export function rm(path: string, options?: { recursive?: boolean; force?: boolean }): Promise<void>;
  export function rename(from: string, to: string): Promise<void>;
  export function unlink(path: string): Promise<void>;
  export function readdir(path: string): Promise<string[]>;
  export function readdir(path: string, options: { withFileTypes: true }): Promise<Dirent[]>;
  export function stat(path: string): Promise<Stats>;
  export function lstat(path: string): Promise<Stats>;
  export function realpath(path: string): Promise<string>;
  export function copyFile(from: string, to: string): Promise<void>;
  export function access(path: string, mode?: number): Promise<void>;
  export function open(path: string, flags: string | number, mode?: number): Promise<FileHandle>;
}

declare module "node:child_process" {
  interface Readable {
    on(event: "data", listener: (chunk: Buffer) => void): Readable;
    on(event: string, listener: (...args: any[]) => void): Readable;
    setEncoding(encoding: "utf8"): Readable;
  }
  interface Writable {
    write(data: string | Uint8Array): boolean;
    end(data?: string | Uint8Array): void;
  }
  export interface SpawnOptions {
    cwd?: string;
    env?: Record<string, string | undefined>;
    stdio?: "pipe" | "inherit" | "ignore" | readonly ("pipe" | "inherit" | "ignore" | number)[];
    shell?: false;
    windowsHide?: boolean;
    detached?: boolean;
    timeout?: number;
  }
  export interface ChildProcess {
    readonly pid: number | undefined;
    readonly stdout: Readable | null;
    readonly stderr: Readable | null;
    readonly stdin: Writable | null;
    readonly exitCode: number | null;
    kill(signal?: NodeJS.Signals | number): boolean;
    on(event: "close" | "exit", listener: (code: number | null, signal: string | null) => void): ChildProcess;
    on(event: "error", listener: (err: Error) => void): ChildProcess;
    once(event: "close" | "exit", listener: (code: number | null, signal: string | null) => void): ChildProcess;
    once(event: "error", listener: (err: Error) => void): ChildProcess;
    unref(): void;
  }
  export interface SpawnSyncReturns<T> {
    pid: number;
    status: number | null;
    signal: string | null;
    stdout: T;
    stderr: T;
    error?: Error;
  }
  export interface SpawnSyncOptions extends SpawnOptions {
    input?: string | Uint8Array;
    maxBuffer?: number;
  }
  export function spawn(command: string, args: readonly string[], options?: SpawnOptions): ChildProcess;
  export function spawnSync(command: string, args: readonly string[], options: SpawnSyncOptions & { encoding: "utf8" | "utf-8" }): SpawnSyncReturns<string>;
  export function spawnSync(command: string, args: readonly string[], options?: SpawnSyncOptions): SpawnSyncReturns<Buffer>;
}

declare module "node:path" {
  interface ParsedPath { root: string; dir: string; base: string; ext: string; name: string }
  interface PlatformPath {
    readonly sep: "\\" | "/";
    readonly delimiter: ";" | ":";
    join(...parts: string[]): string;
    resolve(...parts: string[]): string;
    relative(from: string, to: string): string;
    dirname(p: string): string;
    basename(p: string, ext?: string): string;
    extname(p: string): string;
    isAbsolute(p: string): boolean;
    normalize(p: string): string;
    parse(p: string): ParsedPath;
    readonly win32: PlatformPath;
    readonly posix: PlatformPath;
  }
  const path: PlatformPath;
  export default path;
  export const sep: PlatformPath["sep"];
  export const delimiter: PlatformPath["delimiter"];
  export const join: PlatformPath["join"];
  export const resolve: PlatformPath["resolve"];
  export const relative: PlatformPath["relative"];
  export const dirname: PlatformPath["dirname"];
  export const basename: PlatformPath["basename"];
  export const extname: PlatformPath["extname"];
  export const isAbsolute: PlatformPath["isAbsolute"];
  export const normalize: PlatformPath["normalize"];
  export const parse: PlatformPath["parse"];
  export const win32: PlatformPath;
  export const posix: PlatformPath;
}

declare module "node:os" {
  export function tmpdir(): string;
  export function homedir(): string;
  export function platform(): string;
  export function hostname(): string;
  export const EOL: string;
}

declare module "node:crypto" {
  interface Hash {
    update(data: string | Uint8Array, encoding?: "utf8"): Hash;
    digest(encoding: "hex" | "base64"): string;
    digest(): Buffer;
  }
  export function createHash(algorithm: "sha256" | "sha1"): Hash;
  export function randomUUID(): string;
  export function randomBytes(size: number): Buffer;
  export function timingSafeEqual(a: Uint8Array, b: Uint8Array): boolean;
}

declare module "node:url" {
  export function fileURLToPath(url: string | URL): string;
  export function pathToFileURL(path: string): URL;
}

declare module "node:test" {
  interface TestContext {
    readonly name: string;
    after(fn: () => unknown): void;
    skip(message?: string): void;
    diagnostic(message: string): void;
  }
  type TestFn = (t: TestContext) => unknown;
  interface TestOptions { timeout?: number; concurrency?: number | boolean }
  export function test(name: string, fn: TestFn): Promise<void>;
  export function test(name: string, options: TestOptions, fn: TestFn): Promise<void>;
  export function describe(name: string, fn: () => unknown): Promise<void>;
  export function it(name: string, fn: TestFn): Promise<void>;
  export function before(fn: () => unknown): void;
  export function after(fn: () => unknown): void;
  export function beforeEach(fn: () => unknown): void;
  export function afterEach(fn: () => unknown): void;
  export default test;
}

declare module "node:assert/strict" {
  type ErrorMatcher = RegExp | (new (...args: any[]) => Error) | ((err: unknown) => boolean) | Record<string, unknown>;
  interface Assert {
    (value: unknown, message?: string): asserts value;
    ok(value: unknown, message?: string): asserts value;
    equal<T>(actual: unknown, expected: T, message?: string): asserts actual is T;
    notEqual(actual: unknown, expected: unknown, message?: string): void;
    strictEqual<T>(actual: unknown, expected: T, message?: string): asserts actual is T;
    deepEqual<T>(actual: unknown, expected: T, message?: string): asserts actual is T;
    deepStrictEqual<T>(actual: unknown, expected: T, message?: string): asserts actual is T;
    notDeepEqual(actual: unknown, expected: unknown, message?: string): void;
    match(value: string, pattern: RegExp, message?: string): void;
    doesNotMatch(value: string, pattern: RegExp, message?: string): void;
    throws(fn: () => unknown, expected?: ErrorMatcher, message?: string): void;
    doesNotThrow(fn: () => unknown, message?: string): void;
    rejects(fn: Promise<unknown> | (() => Promise<unknown>), expected?: ErrorMatcher, message?: string): Promise<void>;
    doesNotReject(fn: Promise<unknown> | (() => Promise<unknown>), message?: string): Promise<void>;
    fail(message?: string): never;
  }
  const assert: Assert;
  export default assert;
}

// Host packages: only the parts index.server.ts uses (Paseo 0.20.3 plugin server API, zod schema builders).
declare module "zod" {
  interface ZodType {
    optional(): ZodType;
    refine(check: (value: any) => boolean, message?: string): ZodType;
  }
  interface ZodString extends ZodType {
    min(n: number): ZodString;
    max(n: number): ZodString;
    regex(pattern: RegExp): ZodString;
  }
  interface ZodNumber extends ZodType {
    int(): ZodNumber;
    min(n: number): ZodNumber;
    max(n: number): ZodNumber;
  }
  interface ZodArray extends ZodType {
    min(n: number): ZodArray;
    max(n: number): ZodArray;
  }
  interface ZodObject extends ZodType {
    strict(): ZodObject;
  }
  export const z: {
    string(): ZodString;
    number(): ZodNumber;
    boolean(): ZodType;
    array(item: ZodType): ZodArray;
    object(shape: Record<string, ZodType>): ZodObject;
  };
}

declare module "@getpaseo/plugin/server" {
  export interface AgentToolContext {
    agent: { id: string; cwd: string; workspaceId?: string | null; provider?: string; metadata?: unknown };
    paseo?: unknown;
  }
  export interface AgentToolDefinition<I> {
    name: string;
    description: string;
    input: unknown;
    execute(input: I, context: AgentToolContext): Promise<{ text: string }> | { text: string };
  }
  export interface AgentTool {
    readonly name: string;
  }
  export function defineAgentTool<I = unknown>(definition: AgentToolDefinition<I>): AgentTool;
  export interface HookContext {
    paseo?: unknown;
  }
  export interface PluginServerContext {
    addHook(name: string, handler: (payload: any, context: HookContext | undefined) => unknown): void;
  }
}
