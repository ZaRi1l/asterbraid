// 구현 worktree·verifier checkout 생성·재사용·정리(M2-DESIGN §5.7.3, REV2 §R2-B.5 checkout 재사용). 생성 주체는 bridge(B-7).
// 모든 git은 gitsafe 안전 호출. --force·브랜치 삭제·worktree remove --force·reset --hard를 쓰지 않는다. 아무것도 지우지 않는다(정리 제외).
import { existsSync } from "node:fs";
import path from "node:path";
import { SAFE_ID, SHA40 } from "../shared/contracts.ts";
import { removeCheckout, safeGit } from "./gitsafe.ts";
import { normPath } from "./ledger.ts";

interface WorktreeEntry { path: string; head: string | null; branch: string | null; detached: boolean }

async function git(cwd: string, args: string[]): Promise<string> {
  const r = await safeGit(cwd, args);
  if (r.exitCode !== 0) throw new Error(`git ${args[0]} 실패(exit ${String(r.exitCode)})`);
  return r.stdout.toString("utf8");
}

/** `git worktree list --porcelain`의 항목. */
export async function listWorktrees(root: string): Promise<WorktreeEntry[]> {
  const out: WorktreeEntry[] = [];
  let cur: WorktreeEntry | null = null;
  for (const line of (await git(root, ["worktree", "list", "--porcelain"])).split(/\r?\n/)) {
    if (line.startsWith("worktree ")) {
      cur = { path: line.slice(9), head: null, branch: null, detached: false };
      out.push(cur);
    } else if (cur && line.startsWith("HEAD ")) cur.head = line.slice(5);
    else if (cur && line.startsWith("branch ")) cur.branch = line.slice(7);
    else if (cur && line === "detached") cur.detached = true;
  }
  return out;
}

function registered(list: WorktreeEntry[], p: string): WorktreeEntry | undefined {
  const n = normPath(p);
  return list.find((w) => normPath(w.path) === n);
}

function checkId(taskId: string): void {
  if (!SAFE_ID.test(taskId)) throw new Error("작업 ID 형식");
}

export function implWorktreePath(root: string, taskId: string): string {
  return path.join(root, ".claude", "worktrees", `ab-${taskId}`);
}

export function verifyCheckoutPath(root: string, taskId: string, dispatchId: string): string {
  return path.join(root, ".claude", "worktrees", `ab-${taskId}-v-${dispatchId.slice(0, 8)}`);
}

export async function prepareImplWorktree(root: string, taskId: string, base: string, coreBranch: string | null, coreWorktree: string | null): Promise<{ worktree: string; branch: string }> {
  checkId(taskId);
  const list = await listWorktrees(root);
  if (coreBranch && coreWorktree) {
    const w = registered(list, coreWorktree);
    if (w && w.branch === `refs/heads/${coreBranch}`) return { worktree: coreWorktree, branch: coreBranch };
  }
  const wt = implWorktreePath(root, taskId);
  const branch = `ab/${taskId}`;
  if (existsSync(wt)) {
    const w = registered(list, wt);
    if (w && w.branch === `refs/heads/${branch}`) return { worktree: wt, branch };
    throw new Error("경로 충돌");
  }
  const has = await safeGit(root, ["rev-parse", "--verify", "--quiet", `refs/heads/${branch}`]);
  if (has.exitCode === 0) await git(root, ["worktree", "add", wt, branch]);
  else {
    if (!/^[0-9a-fA-F]{7,40}$/.test(base) && !SAFE_ID.test(base)) throw new Error("base 형식");
    await git(root, ["worktree", "add", "-b", branch, wt, base]);
  }
  return { worktree: wt, branch };
}

export async function prepareVerifyCheckout(root: string, taskId: string, dispatchId: string, sha: string): Promise<{ worktree: string }> {
  checkId(taskId);
  if (!SHA40.test(sha)) throw new Error("sha 형식");
  const wt = verifyCheckoutPath(root, taskId, dispatchId);
  if (existsSync(wt)) {
    const w = registered(await listWorktrees(root), wt);
    if (w && w.detached && w.head === sha) return { worktree: wt };
    throw new Error("경로 충돌");
  }
  await git(root, ["worktree", "add", "--detach", wt, sha]);
  return { worktree: wt };
}

/** verifier binding FINISHED 때. 더러우면(추적 파일 수정 등) "kept". 구현 worktree는 지우지 않는다. */
export async function removeVerifyCheckout(root: string, worktree: string): Promise<"removed" | "kept"> {
  return removeCheckout(root, worktree);
}
