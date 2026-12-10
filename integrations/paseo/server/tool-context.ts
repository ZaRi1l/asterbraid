// tools ↔ bridge 경계 포트(타입 전용, 런타임 코드 없음). 원문: docs/asterbraid/design/2026-12-10-2313-M2-DESIGN-REV2.md §R2-A.2.
// tools.ts는 이 포트만 쓰고, 구현은 DISPATCH의 bridge.ts가 한다. 함수별 계약(입력·출력·오류)은 §R2-A.2 표를 따른다.
// CallerContext는 shared/contracts.ts의 것을 handleTool이 직접 받는다(여기서 다시 정의하거나 내보내지 않는다).
import type { AttachInfo, Binding, CheckoutSnapshot, CoreResult, DispatchPhase, DispatchPool,
  Ledger, ResultCode, ToolResult } from "../shared/contracts.ts";
import type { EngineClient } from "./engine-client.ts";

export type LedgerState = "ok" | "missing" | "corrupt" | "tampered" | "busy";
export interface LedgerView {
  state: LedgerState;
  ledger: Ledger | null;   // ok일 때만 ledger가 null이 아니다
  warnings?: string[];     // (M2-DISPATCH 검토 R1 요청) 읽기 경고(사람용, 비밀 없음). ab_status가 그대로 싣는다
}
export interface CoreCall { code: ResultCode; json: unknown | null; safeMessage: string; }
export type BindingPatch = Partial<Pick<Binding, "note" | "tainted" | "verifyJobId">>;
export interface ReconcileReport {
  changed: { dispatchId: string; from: DispatchPhase; to: DispatchPhase }[];
  unknown: string[];       // 남은 UNKNOWN binding의 dispatchId
  lostJobs: string[];
}
export type OpBegin = { kind: "new" } | { kind: "replay"; result: ToolResult } | { kind: "conflict" };
export type JobStart = { code: "OK"; jobId: string } | { code: "BUSY" | "ENVIRONMENT"; safeMessage: string };
export interface DispatchInput { operationId: string; taskId: string; pool: DispatchPool; expectedState?: string; replace?: string; }
export type GitBaseline = { kind: "root" } | { kind: "binding"; sha256: string };

export interface ToolContext {
  readonly projectKey: string;
  readonly root: string;            // attach.root(정규화 전)
  readonly attach: AttachInfo;      // 호출 시점 ledger의 attach. ledger를 못 읽으면 메모리의 마지막 값
  readonly tmpDir: string;          // os.tmpdir()/asterbraid-paseo/<projectKey>/ (bridge가 만들어 둔다)
  normPath(p: string): string;      // M2-DESIGN §5.3.1
  safeText(s: string): string;      // M2-DESIGN §5.2.5(root 고정)
  ledger(): LedgerView;             // 잠금 아래 검증 읽기. 오류는 state로(throw하지 않는다)
  isDetached(): boolean;
  managerToken(): string | null;
  verifierToken(dispatchId: string): string | null;
  core(kind: "read" | "mutation", call: (e: EngineClient) => Promise<CoreResult>): Promise<CoreCall>;
  gitGuard(cwd: string, baseline: GitBaseline): Promise<{ ok: true } | { ok: false; safeMessage: string }>;
  git: {
    snapshot(checkout: string): Promise<CheckoutSnapshot>;
    restore(checkout: string, sha: string, expectedFingerprint: string): Promise<void>;
    treeOf(repo: string, rev: string): Promise<string>;
    plainDiff(repo: string, base: string, sha: string, path?: string): Promise<string>;
    untrackedCount(checkout: string): Promise<number>;
  };
  opBegin(tool: string, operationId: string, input: Record<string, unknown>): OpBegin;
  opFinish(operationId: string, result: ToolResult): void;
  setPhase(dispatchId: string, to: DispatchPhase, why: string, patch?: BindingPatch): Promise<Binding>;
  dispatch(input: DispatchInput): Promise<ToolResult>;
  message(dispatchId: string, text: string): Promise<{ code: ResultCode; phase: DispatchPhase; safeMessage: string }>;
  reconcile(): Promise<ReconcileReport>;
  startVerifyJob(dispatchId: string, sha: string): Promise<JobStart>;
  startIntegrateJob(taskId: string): Promise<JobStart>;
}
