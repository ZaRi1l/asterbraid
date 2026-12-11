// worktree.ts 인수 테스트 WT-1~WT-5, DI-14(verifier checkout 재사용). 임시 git 저장소(공백·한글 경로).
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { prepareImplWorktree, prepareVerifyCheckout, removeVerifyCheckout } from "../server/worktree.ts";

function g(cwd: string, ...args: string[]): string {
  const r = spawnSync("git", args, { cwd, encoding: "utf8" });
  if (r.status !== 0) throw new Error(`git ${args.join(" ")}: ${r.stderr}`);
  return r.stdout.trim();
}

function repo(): { base: string; root: string; c1: string; c2: string } {
  const base = mkdtempSync(join(tmpdir(), "ab-wt-"));
  const root = join(base, "저장소 공백", "root");
  mkdirSync(root, { recursive: true });
  g(root, "init", "-q", "-b", "main");
  g(root, "config", "user.name", "t");
  g(root, "config", "user.email", "t@example.invalid");
  writeFileSync(join(root, "a.txt"), "1\n");
  g(root, "add", "a.txt");
  g(root, "commit", "-q", "-m", "c1");
  const c1 = g(root, "rev-parse", "HEAD");
  writeFileSync(join(root, "a.txt"), "2\n");
  g(root, "commit", "-q", "-am", "c2");
  return { base, root, c1, c2: g(root, "rev-parse", "HEAD") };
}

test("WT-1 새 작업 → ab/<ID> 브랜치, .claude/worktrees/ab-<ID>, base에서 분기 / 재호출은 재사용 / WT-5 공백·한글 root", async () => {
  const r = repo();
  try {
    const out = await prepareImplWorktree(r.root, "T1", r.c1, null, null);
    assert.equal(out.branch, "ab/T1");
    assert.equal(out.worktree, join(r.root, ".claude", "worktrees", "ab-T1"));
    assert.equal(g(out.worktree, "rev-parse", "HEAD"), r.c1);
    assert.equal(g(out.worktree, "rev-parse", "--abbrev-ref", "HEAD"), "ab/T1");
    const again = await prepareImplWorktree(r.root, "T1", r.c2, "ab/T1", out.worktree);
    assert.deepEqual(again, out);
    assert.equal(g(out.worktree, "rev-parse", "HEAD"), r.c1, "재사용은 base를 바꾸지 않는다");
  } finally {
    rmSync(r.base, { recursive: true, force: true });
  }
});

test("WT-2 경로가 등록 안 된 폴더로 이미 있음 → 오류, 폴더 그대로", async () => {
  const r = repo();
  try {
    const wt = join(r.root, ".claude", "worktrees", "ab-T2");
    mkdirSync(wt, { recursive: true });
    writeFileSync(join(wt, "keep.txt"), "x");
    await assert.rejects(() => prepareImplWorktree(r.root, "T2", r.c1, null, null), /경로 충돌/);
    assert.equal(readFileSync(join(wt, "keep.txt"), "utf8"), "x");
  } finally {
    rmSync(r.base, { recursive: true, force: true });
  }
});

test("WT-3 verifier checkout → detached HEAD == sha / DI-14 같은 sha 분리 worktree는 재사용, 다른 sha는 경로 충돌", async () => {
  const r = repo();
  try {
    const d = "0123abcd-0000-4000-8000-000000000000";
    const { worktree } = await prepareVerifyCheckout(r.root, "T1", d, r.c2);
    assert.equal(worktree, join(r.root, ".claude", "worktrees", "ab-T1-v-0123abcd"));
    assert.equal(g(worktree, "rev-parse", "HEAD"), r.c2);
    assert.equal(spawnSync("git", ["symbolic-ref", "-q", "HEAD"], { cwd: worktree }).status, 1, "detached");
    assert.deepEqual(await prepareVerifyCheckout(r.root, "T1", d, r.c2), { worktree });
    await assert.rejects(() => prepareVerifyCheckout(r.root, "T1", d, r.c1), /경로 충돌/);
  } finally {
    rmSync(r.base, { recursive: true, force: true });
  }
});

test("WT-4 더러운 verifier checkout 정리 → kept, 폴더 그대로 / 깨끗하면 removed", async () => {
  const r = repo();
  try {
    const a = await prepareVerifyCheckout(r.root, "T1", "aaaaaaaa-0000-4000-8000-000000000000", r.c2);
    writeFileSync(join(a.worktree, "a.txt"), "dirty\n");
    assert.equal(await removeVerifyCheckout(r.root, a.worktree), "kept");
    assert.ok(existsSync(a.worktree));
    const b = await prepareVerifyCheckout(r.root, "T1", "bbbbbbbb-0000-4000-8000-000000000000", r.c2);
    writeFileSync(join(b.worktree, "untracked.txt"), "x");
    assert.equal(await removeVerifyCheckout(r.root, b.worktree), "removed");
    assert.ok(!existsSync(b.worktree));
  } finally {
    rmSync(r.base, { recursive: true, force: true });
  }
});
