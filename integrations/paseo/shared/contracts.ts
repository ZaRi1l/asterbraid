// AsterBraid Paseo bridge 공통 타입·상수. 원문: docs/asterbraid/design/2026-12-10-1714-M2-DESIGN.md §5.1.
// 다른 모듈은 이 이름을 import만 한다(다시 정의하지 않는다). host 패키지를 import하지 않는다.
export const PLUGIN_ID = "asterbraid";
export const LEDGER_SCHEMA = 1;
export const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;      // Core SAFE_ID와 같다
export const OPERATION_ID = /^[A-Za-z0-9_.:-]{8,80}$/;
export const SHA40 = /^[0-9a-f]{40}$/;
export const NONCE = /^[0-9a-f]{32}$/;
export const ASSIGNMENT = /^p[iv]-[A-Za-z0-9][A-Za-z0-9_.-]{0,63}-[0-9a-f]{8}$/;
export const TEXT_MAX = 4000;

export type Role = "manager" | "implementer" | "verifier";
export type DispatchPool = "implement" | "verify";
export type ResultCode = "OK" | "REFUSED" | "BUSY" | "STALE" | "UNSUPPORTED" | "NEEDS_USER"
  | "UNKNOWN" | "INVALID" | "ENVIRONMENT" | "TEST_FAILED";
export interface ToolResult {
  ok: boolean;                     // code === "OK"
  code: ResultCode;
  data: unknown;                   // 도구별(§5.9)
  currentRevision: number | null;  // ledger integrity.revision(읽지 못하면 null)
  operationId: string | null;
  safeMessage: string;             // 가린(§5.2.5) 1000자 이하 한국어 문장, OK면 ""
}

export type DispatchPhase = "INTENT" | "RESERVED" | "CREATED" | "PROMPT_PENDING" | "RUNNING"
  | "ATTENTION" | "FINISHED" | "UNKNOWN" | "ABANDONED";
export interface PhaseStep { at: string; from: DispatchPhase | null; to: DispatchPhase; why: string; }
export interface CheckoutSnapshot { head: string; statusSha256: string; gitFingerprint: string; }
export interface Binding {
  dispatchId: string;              // UUID v4
  operationId: string;
  ownerEpoch: number;
  taskId: string;
  role: "implementer" | "verifier";
  pool: DispatchPool;
  taskAttempt: number | null;      // Core start 출력 attempt
  assignmentName: string;          // ASSIGNMENT
  marker: string | null;           // Core start 출력 marker
  baseSha: string | null;
  expectedSha: string | null;      // verify: 배정 때 Core head
  worktree: string | null;         // 정규화 전 절대 경로(구현 worktree 또는 verifier checkout)
  branch: string | null;           // 구현: ab/<ID>, verify: null
  providerId: "claude";
  modelId: string;
  configRevision: string;          // .asterbraid/paseo.json 바이트 sha256
  agentId: string;                 // bridge가 미리 만든 UUID v4
  workspaceId: string | null;
  lastTurnId: string | null;
  phase: DispatchPhase;
  history: PhaseStep[];            // 최근 20
  verifyJobId: string | null;      // 구현: ab_submit이 시작한 job
  gitBaseline: string | null;      // dispatch 4단계에서 binding.worktree를 cwd로 계산한 fingerprint().sha256(§5.10.1)
  checkout: CheckoutSnapshot | null; // verify만
  tainted: boolean;                // verify checkout이 바뀌어 복원됨
  note: string;                    // 사람용 마지막 사유(가림)
  createdAt: string;
  updatedAt: string;
}
export interface AttachInfo {
  epoch: number;
  fence: string;                   // "paseo:<epoch>"
  attachedAt: string;
  managerAgentId: string;
  root: string;
  commonDir: string;
  coreDir: string;                 // <root>/.claude/hooks
  python: string;                  // 절대 경로
  gitBaseline: string;             // root를 cwd로 계산한 fingerprint().sharedSha256(§5.10.1)
}
export type JobKind = "verify" | "integrate";
export interface Job {
  jobId: string; kind: JobKind; taskId: string; sha: string | null;
  state: "running" | "done" | "lost";
  code: ResultCode | null;         // done일 때
  summary: string;                 // 가린 요약 300자
  startedAt: string; endedAt: string | null;
}
export interface OperationRecord { tool: string; argsSha256: string; at: string; dispatchId: string | null; result: ToolResult; }
export interface LedgerIntegrity {
  revision: number;                // 쓰기마다 +1, 1부터
  prevBodySha256: string | null;   // 직전 revision의 bodySha256(첫 쓰기 null)
  bodySha256: string;              // integrity 키를 뺀 본문의 정규 JSON(§5.3.5)의 sha256
  writer: string;                  // 쓴 bridge 프로세스 instanceId(UUID, 비밀 아님)
}
export interface Ledger {
  schema: 1;
  projectKey: string;
  integrity: LedgerIntegrity;      // revision은 여기 하나뿐
  attach: AttachInfo | null;
  retiredManagers: string[];       // 최근 20 agentId
  dispatches: Record<string, Binding>;
  operations: Record<string, OperationRecord>;   // 최근 500(오래된 것부터 버림)
  events: string[];                // 처리한 이벤트 키 최근 1000
  jobs: Record<string, Job>;       // 최근 100
}

export type CoreCode = "OK" | "REFUSED" | "BUSY" | "NEEDS_USER" | "TIMEOUT" | "BAD_OUTPUT"
  | "FAILED" | "SPAWN_FAILED";
export interface CoreResult {
  code: CoreCode; exitCode: number | null; json: unknown | null;
  stdout: string; safeMessage: string; durationMs: number;
}

export type FieldSpec =
  | { type: "string"; min?: number; max?: number; pattern?: RegExp; enum?: readonly string[]; optional?: boolean }
  | { type: "integer"; min?: number; max?: number; optional?: boolean }
  | { type: "boolean"; optional?: boolean }
  | { type: "array"; items: FieldSpec; min?: number; max?: number; optional?: boolean }
  | { type: "object"; fields: Record<string, FieldSpec>; optional?: boolean };
export interface ToolSpec { name: string; description: string; roles: readonly Role[]; input: Record<string, FieldSpec>; }
export interface CallerContext { agentId: string; cwd: string; workspaceId: string | null; }

export interface SdkAgentRef { id: string; workspaceId: string | null; cwd: string | null; exists: boolean; archived: boolean; }
export interface SdkPort {        // bridge.ts가 context.paseo를 감싸 만든다. 테스트는 fake-sdk.ts
  openWorkspace(path: string): Promise<{ workspaceId: string; cwd: string }>;
  createAgent(req: { workspaceId: string; agentId: string; provider: string; modeId: string;
    options: Record<string, unknown>; labels: Record<string, string>; metadata: Record<string, unknown>;
    title: string }): Promise<{ agentId: string; workspaceId: string; cwd: string }>;
  send(agentId: string, text: string): Promise<void>;
  getAgent(agentId: string): Promise<SdkAgentRef>;
}
export interface LiveGate {
  beforeSend(info: { taskId: string | null; role: Role; agentId: string; kind: "dispatch" | "wake" | "message" }): Promise<void>;
  fault(point: "dispatch.after_start" | "dispatch.after_create"): boolean;
}
