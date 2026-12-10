// M2-GITSAFE 인수 테스트 GS-1~GS-11(GS-1w·GS-1f·GS-1d 포함) + CRLF·Windows 경로(M2-DESIGN §5.10, §16).
// git은 os.tmpdir() 아래 임시 저장소에서만 부른다. 개발 저장소의 .git·.git/claude-auto를 읽거나 쓰지 않는다.
// 사용자의 system·global git 설정은 기본으로 끊고(GIT_CONFIG_NOSYSTEM, 임시 GIT_CONFIG_GLOBAL) 이 PC처럼
// core.autocrlf=true를 임시 global에 둔다. GS-1d-real 하나만 실제 사용자 설정으로 돈다(값은 해시로만 다룬다).
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import * as fs from "node:fs";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import {
  DIFF_MAX_BYTES, DIFF_TRUNCATED, InvalidGitArg, UnsafeGitError, diffKeys, fingerprint, plainDiff, removeCheckout,
  restore, safeGit, snapshot, treeOf,
} from "../server/gitsafe.ts";
import type { Fingerprint } from "../server/gitsafe.ts";

const fsx = fs as unknown as {
  chmodSync(p: string, mode: number): void;
  symlinkSync(target: string, p: string, type?: string): void;
};
const WIN = process.platform === "win32";

// 임시 저장소 밖으로 git이 새지 않게, 바깥에서 물려받았을 수 있는 저장소 지정 변수를 지운다.
for (const name of ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
  "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"]) {
  delete process.env[name];
}
const TMP_ROOT: string = mkdtempSync(join(tmpdir(), "ab-gitsafe-"));
const REAL_GLOBAL = process.env.GIT_CONFIG_GLOBAL;
const REAL_NOSYSTEM = process.env.GIT_CONFIG_NOSYSTEM;
const TEST_GLOBAL = join(TMP_ROOT, "global.gitconfig");
writeFileSync(TEST_GLOBAL, [
  "[user]", "\tname = gitsafe-test", "\temail = gitsafe@example.invalid",
  "[core]", "\tautocrlf = true",
  "[init]", "\tdefaultBranch = main",
  "[commit]", "\tgpgsign = false", "",
].join("\n"));
process.env.GIT_CONFIG_GLOBAL = TEST_GLOBAL;
process.env.GIT_CONFIG_NOSYSTEM = "1";
process.on("exit", () => {
  try {
    rmSync(TMP_ROOT, { recursive: true, force: true });
  } catch {
    // 임시 폴더 정리 실패는 결과에 영향이 없다.
  }
});

function inTmp(p: string): void {
  const r = resolve(p).toLowerCase();
  if (!r.startsWith(resolve(TMP_ROOT).toLowerCase())) throw new Error(`테스트 git이 임시 폴더 밖을 가리킨다: ${p}`);
}

function git(cwd: string, ...args: string[]): string {
  inTmp(cwd);
  const r = spawnSync("git", args, { cwd, encoding: "utf8", env: process.env, windowsHide: true });
  if (r.status !== 0) throw new Error(`git ${args.join(" ")} (exit ${r.status}): ${r.stderr}`);
  return r.stdout.trim();
}

function gitExit(cwd: string, ...args: string[]): number | null {
  inTmp(cwd);
  return spawnSync("git", args, { cwd, encoding: "utf8", env: process.env, windowsHide: true }).status;
}

interface Repo { base: string; root: string; c1: string; }

/** 공백·한글이 든 경로에 저장소를 만들고 a.txt·dir/b.txt 커밋 하나를 둔다. */
function newRepo(autocrlf?: boolean): Repo {
  const base = mkdtempSync(join(TMP_ROOT, "r-"));
  const root = join(base, "임시 폴더 a", "repo");
  mkdirSync(root, { recursive: true });
  git(root, "init", "-q");
  if (autocrlf !== undefined) git(root, "config", "core.autocrlf", String(autocrlf));
  writeFileSync(join(root, "a.txt"), "line1\nline2\n");
  mkdirSync(join(root, "dir"));
  writeFileSync(join(root, "dir", "b.txt"), "b\n");
  git(root, "add", "-A");
  git(root, "commit", "-q", "-m", "c1");
  return { base, root, c1: git(root, "rev-parse", "HEAD") };
}

function addCheckout(repo: Repo, name: string, rev: string = repo.c1): string {
  const wt = join(repo.base, "임시 폴더 a", name);
  git(repo.root, "worktree", "add", "-q", "--detach", wt, rev);
  return wt;
}

function writeHook(dir: string, name: string, trace: string): string {
  mkdirSync(dir, { recursive: true });
  const p = join(dir, name);
  writeFileSync(p, `#!/bin/sh\necho ran >> "${trace.replace(/\\/g, "/")}"\n`);
  if (!WIN) fsx.chmodSync(p, 0o755);
  return p;
}

function noValueLeak(fp: Fingerprint, value: string): void {
  assert.ok(!JSON.stringify(fp).includes(value), `지문 객체에 설정 값이 들어 있다: ${value}`);
}

test("GS-1 실행 키(filter·alias·core.hooksPath·include.path·remote.url·extensions.*) 추가는 지문을 바꾸고 값은 반환하지 않는다", async () => {
  const repo = newRepo();
  const inc = join(repo.base, "included.gitconfig");
  writeFileSync(inc, "[alias]\n\tinc = status #VAL-inc\n");
  const cases: Array<[string, string, string]> = [
    ["filter.x.clean", "cat #VAL-filter", "local:filter.x.clean"],
    ["alias.st", "status #VAL-alias", "local:alias.st"],
    ["core.hooksPath", "VAL-hooks-dir", "local:core.hookspath"],
    ["include.path", inc, "local:include.path"],
    ["remote.origin.url", "https://user:VAL-secret@example.invalid/r.git", "local:remote.origin.url"],
    ["extensions.foo", "VAL-ext", "local:extensions.foo"],
  ];
  let prev = await fingerprint(repo.root);
  for (const [name, value, key] of cases) {
    git(repo.root, "config", name, value);
    const next = await fingerprint(repo.root);
    assert.notEqual(next.sha256, prev.sha256, `${name}: sha 불변`);
    assert.notEqual(next.sharedSha256, prev.sharedSha256, `${name}: sharedSha256 불변`);
    assert.ok(diffKeys(prev, next).includes(key), `${name}: diffKeys ${JSON.stringify(diffKeys(prev, next))}`);
    noValueLeak(next, value);
    prev = next;
  }
  // include로 들어온 파일 안의 실행 키도 잡힌다.
  assert.ok("local:alias.inc" in prev.keys);
  noValueLeak(prev, "#VAL-inc");
  for (const v of Object.values(prev.keys)) assert.match(v, /^([0-9a-f]{64}|-)$/);
});

test("GS-1w worktree 범위 실행 설정은 그 worktree의 지문만 바꾼다(root의 worktree 부분 불변)", async () => {
  const repo = newRepo();
  const w = addCheckout(repo, "w");
  const traceDir = join(repo.base, "trace hooks");
  writeHook(traceDir, "pre-commit", join(repo.base, "trace.txt"));
  const w0 = await fingerprint(w);
  const r0 = await fingerprint(repo.root);
  assert.equal(w0.worktreeEntries, 0);

  git(repo.root, "config", "extensions.worktreeConfig", "true");
  git(w, "config", "--worktree", "core.hooksPath", traceDir);
  const w1 = await fingerprint(w);
  const r1 = await fingerprint(repo.root);
  assert.notEqual(w1.sha256, w0.sha256);
  assert.notEqual(w1.worktreeSha256, w0.worktreeSha256);
  assert.ok(w1.worktreeEntries >= 1);
  assert.ok(diffKeys(w0, w1).includes("worktree:core.hookspath"), JSON.stringify(diffKeys(w0, w1)));
  assert.equal(r1.worktreeSha256, r0.worktreeSha256, "root 지문에 다른 worktree 설정이 섞였다");
  assert.equal(r1.worktreeEntries, 0);

  git(w, "config", "--worktree", "filter.x.clean", "cat");
  const w2 = await fingerprint(w);
  const r2 = await fingerprint(repo.root);
  assert.notEqual(w2.worktreeSha256, w1.worktreeSha256);
  assert.ok(w2.worktreeEntries >= 2);
  assert.ok(diffKeys(w1, w2).includes("worktree:filter.x.clean"));
  assert.equal(r2.worktreeSha256, r0.worktreeSha256);
  noValueLeak(w2, traceDir.replace(/\\/g, "/"));
});

test("GS-1f extensions.worktreeConfig가 꺼진 채 config.worktree 파일만 써도 worktreeSha256이 바뀐다", async () => {
  const repo = newRepo();
  const w = addCheckout(repo, "w");
  const before = await fingerprint(w);
  const file = git(w, "rev-parse", "--path-format=absolute", "--git-path", "config.worktree");
  writeFileSync(file, "[core]\n\thooksPath = somewhere\n");
  assert.equal(gitExit(w, "config", "core.hooksPath"), 1, "확장이 꺼져 git은 파일을 읽지 않아야 한다");
  const after = await fingerprint(w);
  assert.notEqual(after.worktreeSha256, before.worktreeSha256);
  assert.notEqual(after.sha256, before.sha256);
  assert.equal(after.worktreeEntries, 0);
  assert.equal(after.sharedSha256, before.sharedSha256);
  assert.deepEqual(diffKeys(before, after), ["config.worktree"]);
  const root = await fingerprint(repo.root);
  assert.equal(root.keys["config.worktree"], "-", "root의 config.worktree는 따로다");
});

test("GS-1d 설정 없는 새 연결 worktree의 sharedSha256은 root와 같다", async () => {
  const repo = newRepo();
  writeHook(join(repo.root, ".git", "hooks"), "pre-push", join(repo.base, "t.txt"));
  git(repo.root, "config", "alias.st", "status");
  const root = await fingerprint(repo.root);
  const w = addCheckout(repo, "새 작업 w");
  const fw = await fingerprint(w);
  assert.equal(fw.sharedSha256, root.sharedSha256);
  assert.equal(fw.worktreeEntries, 0);
  assert.equal(fw.keys["config.worktree"], "-");
});

test("GS-1d-real 실제 사용자 system·global 설정에서도 새 worktree와 root의 sharedSha256이 같다", async () => {
  const repo = newRepo();
  const w = addCheckout(repo, "w");
  if (REAL_GLOBAL === undefined) delete process.env.GIT_CONFIG_GLOBAL;
  else process.env.GIT_CONFIG_GLOBAL = REAL_GLOBAL;
  if (REAL_NOSYSTEM === undefined) delete process.env.GIT_CONFIG_NOSYSTEM;
  else process.env.GIT_CONFIG_NOSYSTEM = REAL_NOSYSTEM;
  try {
    const root = await fingerprint(repo.root);
    const fw = await fingerprint(w);
    assert.equal(fw.sharedSha256, root.sharedSha256);
  } finally {
    process.env.GIT_CONFIG_GLOBAL = TEST_GLOBAL;
    process.env.GIT_CONFIG_NOSYSTEM = "1";
  }
});

test("GS-2 .git/hooks 추가·내용 변경·mode 변경은 지문을 바꾼다", async () => {
  const repo = newRepo();
  const hooks = join(repo.root, ".git", "hooks");
  const f0 = await fingerprint(repo.root);
  const hook = writeHook(hooks, "pre-commit", join(repo.base, "t.txt"));
  const f1 = await fingerprint(repo.root);
  assert.notEqual(f1.sha256, f0.sha256);
  assert.ok(diffKeys(f0, f1).includes("hook:hooks/pre-commit"));
  writeFileSync(hook, "#!/bin/sh\nexit 0\n");
  const f2 = await fingerprint(repo.root);
  assert.notEqual(f2.sha256, f1.sha256);
  // Windows에는 실행 비트가 없어 Node가 보는 mode 차이(읽기 전용 비트)로 같은 규칙을 확인한다.
  fsx.chmodSync(hook, WIN ? 0o444 : 0o644);
  const f3 = await fingerprint(repo.root);
  fsx.chmodSync(hook, WIN ? 0o666 : 0o755);
  assert.notEqual(f3.sha256, f2.sha256);
  assert.deepEqual(diffKeys(f2, f3), ["hook:hooks/pre-commit"]);
  // 하위 폴더의 파일도 본다.
  writeHook(join(hooks, "sub dir"), "x", join(repo.base, "t.txt"));
  const f4 = await fingerprint(repo.root);
  assert.ok(diffKeys(f3, f4).includes("hook:hooks/sub dir/x"));
});

test("GS-3 실행과 무관한 키(user.name) 변경은 지문을 바꾸지 않는다", async () => {
  const repo = newRepo();
  const f0 = await fingerprint(repo.root);
  git(repo.root, "config", "user.name", "다른 이름");
  git(repo.root, "config", "core.autocrlf", "false");
  const f1 = await fingerprint(repo.root);
  assert.equal(f1.sha256, f0.sha256);
  assert.deepEqual(diffKeys(f0, f1), []);
});

for (const autocrlf of [true, false]) {
  test(`GS-4 restore: 편집·스테이징·커밋·브랜치 생성 뒤 head == sha, status 비어 있음, .asterbraid-tmp 보존 (core.autocrlf=${autocrlf})`, async () => {
    const repo = newRepo(autocrlf);
    const v = addCheckout(repo, "검증 v");
    const snap0 = await snapshot(v);
    assert.equal(snap0.head, repo.c1);
    const onDisk0 = readFileSync(join(v, "a.txt"), "utf8");
    assert.equal(onDisk0, autocrlf ? "line1\r\nline2\r\n" : "line1\nline2\n", "checkout 줄 끝이 설정을 따르지 않는다");

    mkdirSync(join(v, ".asterbraid-tmp"));
    writeFileSync(join(v, ".asterbraid-tmp", "note.txt"), "keep");
    writeFileSync(join(v, "a.txt"), "changed\n");
    writeFileSync(join(v, "new.txt"), "new\n");
    git(v, "add", "-A");
    git(v, "commit", "-q", "-m", "verifier commit");
    // 브랜치를 만들고 거기서 커밋한 뒤 다시 detached로 돌아온다(붙은 채면 GS-4b가 거부를 확인한다).
    git(v, "switch", "-q", "-c", "side");
    writeFileSync(join(v, "a.txt"), "on side\n");
    git(v, "commit", "-q", "-am", "side commit");
    const sideHead = git(v, "rev-parse", "HEAD");
    git(v, "checkout", "-q", "--detach");
    writeFileSync(join(v, "dir", "b.txt"), "b2\n");
    git(v, "add", "dir/b.txt");
    writeFileSync(join(v, "untracked.txt"), "u\n");
    rmSync(join(v, "dir", "b.txt"));
    const refsBefore = git(repo.root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads");

    await restore(v, repo.c1, snap0.gitFingerprint);
    assert.equal(git(v, "rev-parse", "HEAD"), repo.c1);
    assert.equal(git(repo.root, "rev-parse", "side"), sideHead, "restore가 브랜치 ref를 움직였다");
    assert.equal(git(repo.root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads"), refsBefore);
    assert.equal(git(v, "status", "--porcelain=v1", "--untracked-files=no"), "");
    assert.equal(readFileSync(join(v, ".asterbraid-tmp", "note.txt"), "utf8"), "keep");
    assert.ok(!existsSync(join(v, "new.txt")));
    assert.ok(!existsSync(join(v, "untracked.txt")));
    assert.equal(readFileSync(join(v, "a.txt"), "utf8"), onDisk0);
    assert.equal(readFileSync(join(v, "dir", "b.txt"), "utf8").replace(/\r\n/g, "\n"), "b\n");
    const snap1 = await snapshot(v);
    assert.deepEqual(snap1, snap0);
  });
}

test("GS-4r restore는 SHA40이 아닌 sha를 git 호출 없이 거부한다", async () => {
  const repo = newRepo();
  const fp = await fingerprint(repo.root);
  await assert.rejects(restore(repo.root, "HEAD", fp.sha256), InvalidGitArg);
  await assert.rejects(restore(repo.root, "--hard", fp.sha256), InvalidGitArg);
});

function headsOf(repo: Repo): string {
  return git(repo.root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads");
}

test("GS-4b 검증자가 다른 브랜치로 switch한 checkout은 restore가 거부하고 어떤 브랜치 ref도 움직이지 않는다", async () => {
  const repo = newRepo();
  writeFileSync(join(repo.root, "a.txt"), "c2\n");
  git(repo.root, "commit", "-q", "-am", "c2");
  const c2 = git(repo.root, "rev-parse", "HEAD");
  git(repo.root, "branch", "other", c2);
  const v = addCheckout(repo, "v");
  const snap0 = await snapshot(v);
  git(v, "switch", "-q", "other");
  const before = headsOf(repo);
  const err = await restore(v, repo.c1, snap0.gitFingerprint).then(() => null, (e: unknown) => e);
  assert.ok(err instanceof UnsafeGitError, String(err));
  assert.match(err.message, /^UNSAFE_GIT/);
  assert.equal(git(repo.root, "rev-parse", "other"), c2, "other ref가 제출 sha로 되감겼다");
  assert.equal(headsOf(repo), before);
});

test("GS-4c 검증자가 통합 브랜치를 --ignore-other-worktrees로 checkout해도 restore는 거부하고 main·root status를 건드리지 않는다", async () => {
  const repo = newRepo();
  writeFileSync(join(repo.root, "a.txt"), "c2\n");
  git(repo.root, "commit", "-q", "-am", "c2");
  const c2 = git(repo.root, "rev-parse", "HEAD");
  const v = addCheckout(repo, "v", repo.c1);
  const snap0 = await snapshot(v);
  git(v, "checkout", "-q", "--ignore-other-worktrees", "main");
  const before = headsOf(repo);
  await assert.rejects(restore(v, repo.c1, snap0.gitFingerprint), UnsafeGitError);
  assert.equal(git(repo.root, "rev-parse", "main"), c2, "통합 브랜치 main이 되감겼다");
  assert.equal(headsOf(repo), before);
  assert.equal(git(repo.root, "status", "--porcelain=v1"), "", "root status가 더러워졌다");
});

test("GS-5 checkout 설정·hook이 바뀐 뒤 restore는 복원하지 않고 UNSAFE_GIT", async () => {
  const repo = newRepo();
  const v = addCheckout(repo, "v");
  const snap0 = await snapshot(v);
  writeFileSync(join(v, "a.txt"), "tampered\n");
  git(v, "config", "filter.evil.smudge", "sh -c 'echo pwned'");
  const err = await restore(v, repo.c1, snap0.gitFingerprint).then(() => null, (e: unknown) => e);
  assert.ok(err instanceof UnsafeGitError, String(err));
  assert.match(err.message, /^UNSAFE_GIT/);
  assert.equal(readFileSync(join(v, "a.txt"), "utf8"), "tampered\n", "복원하지 않아야 한다");

  git(v, "config", "--unset", "filter.evil.smudge");
  assert.equal((await snapshot(v)).gitFingerprint, snap0.gitFingerprint);
  writeHook(join(repo.root, ".git", "hooks"), "post-checkout", join(repo.base, "t.txt"));
  await assert.rejects(restore(v, repo.c1, snap0.gitFingerprint), UnsafeGitError);
  assert.equal(readFileSync(join(v, "a.txt"), "utf8"), "tampered\n");
});

test("GS-6 treeOf: 제출 SHA tree와 checkout HEAD tree의 같음·다름", async () => {
  const repo = newRepo();
  const v = addCheckout(repo, "v");
  const submitted = await treeOf(repo.root, repo.c1);
  assert.match(submitted, /^[0-9a-f]{40}$/);
  assert.equal(await treeOf(v, "HEAD"), submitted);
  writeFileSync(join(v, "a.txt"), "other\n");
  git(v, "commit", "-q", "-am", "other");
  assert.notEqual(await treeOf(v, "HEAD"), submitted);
  await assert.rejects(treeOf(v, "--output=x"), InvalidGitArg);
});

test("GS-7 plainDiff: diff.external·textconv·color.ui=always가 있어도 평문·색 없음·외부 도구 미실행·경로 원문", async () => {
  const repo = newRepo();
  const traceExt = join(repo.base, "ext-trace.txt");
  const traceTc = join(repo.base, "tc-trace.txt");
  const ext = join(repo.base, "ext.sh");
  const tc = join(repo.base, "tc.sh");
  writeFileSync(ext, `#!/bin/sh\necho ext >> "${traceExt.replace(/\\/g, "/")}"\n`);
  writeFileSync(tc, `#!/bin/sh\necho tc >> "${traceTc.replace(/\\/g, "/")}"\necho TEXTCONV-OUTPUT\n`);
  if (!WIN) {
    fsx.chmodSync(ext, 0o755);
    fsx.chmodSync(tc, 0o755);
  }
  writeFileSync(join(repo.root, ".gitattributes"), "*.txt diff=tc\n");
  writeFileSync(join(repo.root, "한글 파일.txt"), "가나다\n");
  writeFileSync(join(repo.root, "space name.txt"), "one\n");
  git(repo.root, "add", "-A");
  git(repo.root, "commit", "-q", "-m", "c2");
  const c2 = git(repo.root, "rev-parse", "HEAD");
  writeFileSync(join(repo.root, "한글 파일.txt"), "가나다\n라마바\n");
  writeFileSync(join(repo.root, "space name.txt"), "one\ntwo\n");
  git(repo.root, "commit", "-q", "-am", "c3");
  const c3 = git(repo.root, "rev-parse", "HEAD");
  git(repo.root, "config", "diff.external", `"${ext.replace(/\\/g, "/")}"`);
  git(repo.root, "config", "diff.tc.textconv", `"${tc.replace(/\\/g, "/")}"`);
  git(repo.root, "config", "color.ui", "always");

  // 양성 대조: 보호 없는 git diff는 실제로 외부 도구·textconv를 부른다(흔적 검사가 의미 있음을 확인).
  git(repo.root, "diff", c2, c3);
  assert.ok(existsSync(traceExt), "양성 대조 실패: diff.external이 불리지 않았다");
  git(repo.root, "diff", "--no-ext-diff", c2, c3);
  assert.ok(existsSync(traceTc), "양성 대조 실패: textconv가 불리지 않았다");
  rmSync(traceExt);
  rmSync(traceTc);

  const out = await plainDiff(repo.root, c2, c3);
  assert.ok(!existsSync(traceExt), "외부 diff가 실행됐다");
  assert.ok(!existsSync(traceTc), "textconv가 실행됐다");
  assert.ok(!out.includes("\u001b"), "색 코드가 있다");
  assert.ok(!out.includes("TEXTCONV-OUTPUT"));
  assert.ok(out.includes("diff --git a/한글 파일.txt b/한글 파일.txt"), out);
  assert.ok(out.includes("diff --git a/space name.txt b/space name.txt"), out);
  assert.ok(out.includes("+라마바"));
  assert.ok(out.includes("+two"));

  const only = await plainDiff(repo.root, c2, c3, "한글 파일.txt");
  assert.ok(only.includes("+라마바"));
  assert.ok(!only.includes("space name.txt"));
});

test("GS-7b plainDiff는 200KB를 넘으면 자르고 …(잘림)을 붙인다", async () => {
  const repo = newRepo();
  writeFileSync(join(repo.root, "big.txt"), "0123456789abcdef\n".repeat(16 * 1024));
  git(repo.root, "add", "big.txt");
  git(repo.root, "commit", "-q", "-m", "big");
  const out = await plainDiff(repo.root, repo.c1, git(repo.root, "rev-parse", "HEAD"));
  assert.ok(out.endsWith(DIFF_TRUNCATED));
  assert.ok(Buffer.byteLength(out.slice(0, -DIFF_TRUNCATED.length)) <= DIFF_MAX_BYTES + 3);
});

test("GS-8 safeGit: 저장소 core.hooksPath와 .git/hooks의 hook을 실행하지 않는다", async () => {
  const repo = newRepo();
  const trace = join(repo.base, "hook-trace.txt");
  const hp = join(repo.base, "planted hooks");
  writeHook(hp, "pre-commit", trace);
  git(repo.root, "config", "core.hooksPath", hp);
  git(repo.root, "commit", "-q", "--allow-empty", "-m", "control");
  assert.ok(existsSync(trace), "양성 대조 실패: hook이 불리지 않았다");
  rmSync(trace);

  const r = await safeGit(repo.root, ["commit", "-q", "--allow-empty", "-m", "safe"]);
  assert.equal(r.exitCode, 0, r.stderr);
  assert.ok(!existsSync(trace), "core.hooksPath의 hook이 실행됐다");

  git(repo.root, "config", "--unset", "core.hooksPath");
  writeHook(join(repo.root, ".git", "hooks"), "pre-commit", trace);
  const r2 = await safeGit(repo.root, ["commit", "-q", "--allow-empty", "-m", "safe2"]);
  assert.equal(r2.exitCode, 0, r2.stderr);
  assert.ok(!existsSync(trace), ".git/hooks의 hook이 실행됐다");
});

test("GS-8e safeGit 자식 환경에 토큰·ASTERBRAID_ 변수가 없고 GIT_TERMINAL_PROMPT=0이다", async () => {
  const repo = newRepo();
  const out = join(repo.base, "env.txt");
  git(repo.root, "config", "alias.envdump", `!env > "${out.replace(/\\/g, "/")}"`);
  process.env.ASTERBRAID_MANAGER_TOKEN = "tok-manager-value";
  process.env.GITHUB_TOKEN = "tok-github-value";
  process.env.PASEO_X = "paseo-value";
  try {
    const r = await safeGit(repo.root, ["envdump"]);
    assert.equal(r.exitCode, 0, r.stderr);
  } finally {
    delete process.env.ASTERBRAID_MANAGER_TOKEN;
    delete process.env.GITHUB_TOKEN;
    delete process.env.PASEO_X;
  }
  const env = readFileSync(out, "utf8");
  assert.ok(!env.includes("tok-manager-value"));
  assert.ok(!env.includes("tok-github-value"));
  assert.ok(!env.includes("paseo-value"));
  assert.match(env, /^GIT_TERMINAL_PROMPT=0$/m);
});

test("GS-9 plainDiff path 인자: ..·절대 경로·pathspec 마법·NUL·200자 초과는 거부", async () => {
  const repo = newRepo();
  const bad = ["../x", "a/../../x", "..\\x", "dir\\..\\..\\x", "C:/x", "c:\\x", "/etc/passwd", "\\\\server\\share\\x",
    ":(top)x", "a\0b", "x".repeat(201), ""];
  for (const p of bad) {
    await assert.rejects(plainDiff(repo.root, repo.c1, repo.c1, p), InvalidGitArg, JSON.stringify(p));
  }
  await assert.rejects(plainDiff(repo.root, "--output=x", repo.c1), InvalidGitArg);
  assert.equal(await plainDiff(repo.root, repo.c1, repo.c1, "dir/b.txt"), "");
});

test("GS-10 추적되지 않은 산출물은 스냅숏을 바꾸지 않고, 추적 파일 수정·스테이징은 바꾼다", async () => {
  const repo = newRepo();
  const v = addCheckout(repo, "v");
  const s0 = await snapshot(v);
  mkdirSync(join(v, "build"));
  writeFileSync(join(v, "build", "out.txt"), "artifact");
  writeFileSync(join(v, ".coverage"), "cov");
  assert.deepEqual(await snapshot(v), s0);

  const original = readFileSync(join(v, "a.txt"));
  writeFileSync(join(v, "a.txt"), "edited\n");
  const s1 = await snapshot(v);
  assert.notEqual(s1.statusSha256, s0.statusSha256);
  git(v, "add", "a.txt");
  const s2 = await snapshot(v);
  assert.notEqual(s2.statusSha256, s0.statusSha256);
  assert.notEqual(s2.statusSha256, s1.statusSha256);
  git(v, "reset", "-q", "a.txt");
  writeFileSync(join(v, "a.txt"), original);
  assert.deepEqual(await snapshot(v), s0);
});

// 관측(git 2.55): core.autocrlf=true에서 CRLF→LF만 바꿔도 git은 파일 크기가 달라 수정으로 본다(내용 비교 전).
// 그래서 줄 끝만 바꾼 편집도 오염으로 잡히고(안전 쪽), restore가 checkout 때의 줄 끝으로 되돌린다.
for (const autocrlf of [true, false]) {
  test(`GS-10c 줄 끝만 바꾼 추적 파일은 수정으로 잡히고 restore 뒤 스냅숏이 처음과 같다 (core.autocrlf=${autocrlf})`, async () => {
    const repo = newRepo(autocrlf);
    const v = addCheckout(repo, "v");
    const s0 = await snapshot(v);
    const before = readFileSync(join(v, "a.txt"), "utf8");
    assert.equal(before.includes("\r\n"), autocrlf);
    writeFileSync(join(v, "a.txt"), autocrlf ? "line1\nline2\n" : "line1\r\nline2\r\n");
    assert.notEqual((await snapshot(v)).statusSha256, s0.statusSha256);
    await restore(v, repo.c1, s0.gitFingerprint);
    assert.equal(readFileSync(join(v, "a.txt"), "utf8"), before);
    assert.deepEqual(await snapshot(v), s0);
  });
}

test("GS-11 checkout 정리: 추적되지 않은 파일은 clean 뒤 removed, 추적 파일 수정이 있으면 kept", async (t) => {
  const repo = newRepo();
  const v1 = addCheckout(repo, "v one");
  mkdirSync(join(v1, "build"));
  writeFileSync(join(v1, "build", "out.txt"), "artifact");
  writeFileSync(join(v1, ".coverage"), "cov");
  assert.equal(await removeCheckout(repo.root, v1), "removed");
  assert.ok(!existsSync(v1));

  const v2 = addCheckout(repo, "v two");
  writeFileSync(join(v2, "a.txt"), "edited\n");
  writeFileSync(join(v2, "untracked.txt"), "u");
  assert.equal(await removeCheckout(repo.root, v2), "kept");
  assert.ok(existsSync(v2));
  assert.equal(readFileSync(join(v2, "a.txt"), "utf8"), "edited\n");

  // [미확인] 설계 §5.10.2: ignored 파일이 remove를 막는지는 WT-4가 판정한다. 여기서는 관측만 남긴다.
  writeFileSync(join(repo.root, ".gitignore"), "*.log\n");
  git(repo.root, "add", ".gitignore");
  git(repo.root, "commit", "-q", "-m", "ignore");
  const v3 = addCheckout(repo, "v three", git(repo.root, "rev-parse", "HEAD"));
  writeFileSync(join(v3, "x.log"), "ignored");
  t.diagnostic(`git worktree remove with only an ignored file: ${await removeCheckout(repo.root, v3)}`);
});

test("GS-11b removeCheckout은 등록된 연결 worktree가 아니면 아무것도 지우지 않고 kept", async () => {
  const repo = newRepo();
  writeFileSync(join(repo.root, "root-untracked.txt"), "keep");
  writeFileSync(join(repo.root, "dir", "sub-untracked.txt"), "keep");
  // root 자신, root의 하위 폴더
  assert.equal(await removeCheckout(repo.root, repo.root), "kept");
  assert.equal(await removeCheckout(repo.root, join(repo.root, "dir")), "kept");
  assert.ok(existsSync(join(repo.root, "root-untracked.txt")), "root의 untracked 파일이 지워졌다");
  assert.ok(existsSync(join(repo.root, "dir", "sub-untracked.txt")), "root 하위 폴더의 untracked 파일이 지워졌다");
  // 다른 저장소(common dir이 다름)와 그 연결 worktree
  const other = newRepo();
  writeFileSync(join(other.root, "o.txt"), "keep");
  const ow = addCheckout(other, "ow");
  writeFileSync(join(ow, "o.txt"), "keep");
  assert.equal(await removeCheckout(repo.root, other.root), "kept");
  assert.equal(await removeCheckout(repo.root, ow), "kept");
  assert.ok(existsSync(join(other.root, "o.txt")) && existsSync(join(ow, "o.txt")));
  // git 저장소가 아닌 폴더
  const plain = join(repo.base, "plain dir");
  mkdirSync(plain);
  writeFileSync(join(plain, "p.txt"), "keep");
  assert.equal(await removeCheckout(repo.root, plain), "kept");
  assert.ok(existsSync(join(plain, "p.txt")));
  // 연결 worktree 안의 하위 폴더(자기 toplevel이 아님)
  const v = addCheckout(repo, "v");
  writeFileSync(join(v, "dir", "v-untracked.txt"), "keep");
  assert.equal(await removeCheckout(repo.root, join(v, "dir")), "kept");
  assert.ok(existsSync(join(v, "dir", "v-untracked.txt")));
  // 같은 common dir이지만 worktree 목록에서 빠진(prune된) 폴더
  const pruned = addCheckout(repo, "pruned");
  writeFileSync(join(pruned, "x.txt"), "keep");
  const admin = git(pruned, "rev-parse", "--path-format=absolute", "--git-dir");
  rmSync(admin, { recursive: true, force: true });
  assert.equal(await removeCheckout(repo.root, pruned), "kept");
  assert.ok(existsSync(join(pruned, "x.txt")));
  // 정상 대상은 여전히 removed
  assert.equal(await removeCheckout(repo.root, v), "removed");
  assert.ok(!existsSync(v));
});

test("GS-11c junction 경로로 준 checkout은 등록된 실제 경로를 지우고, checkout 안의 junction 너머 파일은 남긴다", async () => {
  const repo = newRepo();
  const outside = join(repo.base, "바깥 폴더");
  mkdirSync(outside);
  writeFileSync(join(outside, "keep.txt"), "keep");
  const v = addCheckout(repo, "v");
  mkdirSync(join(v, "dirj"));
  fsx.symlinkSync(outside, join(v, "dirj", "lnk"), "junction");
  writeFileSync(join(v, "junk.txt"), "j");
  const link = join(repo.base, "v 링크");
  fsx.symlinkSync(v, link, "junction");
  const result = await removeCheckout(repo.root, link);
  assert.ok(existsSync(join(outside, "keep.txt")), "junction 너머 파일이 지워졌다");
  assert.equal(result, "removed");
  assert.ok(!existsSync(v));
});

test("GS-W1 드라이브 문자 대소문자가 달라도 지문이 같다", async (t) => {
  if (!WIN) {
    t.skip("Windows 전용");
    return;
  }
  const repo = newRepo();
  const w = addCheckout(repo, "w");
  const flip = (p: string): string => (/^[A-Z]:/.test(p) ? p[0].toLowerCase() : p[0].toUpperCase()) + p.slice(1);
  assert.deepEqual(await fingerprint(flip(repo.root)), await fingerprint(repo.root));
  assert.deepEqual(await fingerprint(flip(w)), await fingerprint(w));
  const s = await snapshot(flip(w));
  assert.deepEqual(s, await snapshot(w));
});

test("GS-W2 junction(디렉터리 링크)을 거친 cwd의 지문이 실제 경로와 같다", async () => {
  const repo = newRepo();
  const w = addCheckout(repo, "w");
  const link = join(repo.base, "연결 j");
  fsx.symlinkSync(join(repo.base, "임시 폴더 a"), link, "junction");
  const viaRoot = join(link, "repo");
  const viaW = join(link, "w");
  assert.deepEqual(await fingerprint(viaRoot), await fingerprint(repo.root));
  assert.deepEqual(await fingerprint(viaW), await fingerprint(w));
  assert.equal(await treeOf(viaW, "HEAD"), await treeOf(w, "HEAD"));
});

test("GS-W3 hook 폴더 안의 junction은 따라가지 않고 링크 대상으로 기록한다", async () => {
  const repo = newRepo();
  const hooks = join(repo.root, ".git", "hooks");
  mkdirSync(hooks, { recursive: true });
  const t1 = join(repo.base, "target one");
  const t2 = join(repo.base, "target two");
  mkdirSync(t1);
  mkdirSync(t2);
  const f0 = await fingerprint(repo.root);
  const link = join(hooks, "linked");
  fsx.symlinkSync(t1, link, "junction");
  const f1 = await fingerprint(repo.root);
  assert.ok(diffKeys(f0, f1).includes("hook:hooks/linked"));
  writeFileSync(join(t1, "inside.txt"), "x");
  const f2 = await fingerprint(repo.root);
  assert.deepEqual(diffKeys(f1, f2), [], "링크 대상 안을 따라갔다");
  rmSync(link, { recursive: false, force: true });
  fsx.symlinkSync(t2, link, "junction");
  const f3 = await fingerprint(repo.root);
  assert.deepEqual(diffKeys(f2, f3), ["hook:hooks/linked"]);
});
