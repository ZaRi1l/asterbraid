// M2-SCAFFOLD 인수 테스트 SC-1·SC-2·SC-4·SC-5 (M2-DESIGN §16).
// 실제 Paseo·claude를 띄우지 않는다. 임시 파일은 os.tmpdir() 아래에만 만든다.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative, resolve, sep } from "node:path";
import { PLUGIN_ID, SAFE_ID } from "../shared/contracts.ts";
import type { Role, ToolResult } from "../shared/contracts.ts";

const PLUGIN_DIR: string = resolve(import.meta.dirname, "..");
const RUN_TS: string = join(PLUGIN_DIR, "test", "run.ts");

function childEnv(): Record<string, string> {
  const env: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) {
    // 바깥 node --test가 넣는 변수가 있으면 안쪽 node --test가 하위 보고 모드로 바뀐다.
    if (v !== undefined && k !== "NODE_TEST_CONTEXT") env[k] = v;
  }
  return env;
}

function tsFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === "node_modules") continue;
    const full = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...tsFiles(full));
    else if (entry.isFile() && entry.name.endsWith(".ts")) out.push(full);
  }
  return out;
}

test("SC-1 type stripping: 타입 주석·import type·.ts 상대 import가 있는 TS가 node --test에서 돈다", () => {
  const role: Role = "manager";
  const result: ToolResult = { ok: true, code: "OK", data: null, currentRevision: null, operationId: null, safeMessage: "" };
  const twice = (n: number): number => n * 2;
  assert.equal(PLUGIN_ID, "asterbraid");
  assert.equal(role, "manager");
  assert.equal(result.code, "OK");
  assert.equal(twice(21), 42);
  assert.ok(SAFE_ID.test("M2-SCAFFOLD"));
});

test("SC-2 run.ts: python 경로 인자가 자식 테스트의 ASTERBRAID_TEST_PYTHON이 되고 종료 코드가 전달된다", () => {
  const tmp = mkdtempSync(join(tmpdir(), "ab-sc2-"));
  try {
    const testDir = join(tmp, "integrations", "paseo", "test");
    mkdirSync(testDir, { recursive: true });
    const seen = join(tmp, "seen.txt");
    const probe = join(testDir, "probe.test.ts");
    const fakePython = join(tmp, "가짜 python", "python.exe");
    const writeProbe = (fail: boolean): void => {
      writeFileSync(
        probe,
        [
          'import { test } from "node:test";',
          'import { writeFileSync } from "node:fs";',
          'test("probe", () => {',
          `  writeFileSync(${JSON.stringify(seen)}, process.env.ASTERBRAID_TEST_PYTHON ?? "<unset>", "utf8");`,
          fail ? '  throw new Error("probe fails");' : "",
          "});",
          "",
        ].join("\n"),
        "utf8",
      );
    };
    const run = (args: string[]) =>
      spawnSync(process.execPath, [RUN_TS, ...args], { cwd: tmp, env: childEnv(), encoding: "utf8", timeout: 120000 });

    writeProbe(false);
    const ok = run([fakePython]);
    assert.equal(ok.status, 0, ok.stdout + ok.stderr);
    assert.equal(readFileSync(seen, "utf8"), fakePython);
    assert.match(ok.stdout, /^# tests 1$/m);

    writeProbe(true);
    const bad = run([fakePython]);
    assert.equal(bad.status, 1, bad.stdout + bad.stderr);
    assert.match(bad.stdout, /^# fail 1$/m);

    const none = run([]);
    assert.equal(none.status, 2);
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
});

test("SC-4 @getpaseo/plugin·zod import는 index.server.ts에만 있다", () => {
  const hostImport = /(?:\bfrom\s*|\bimport\s*\(\s*|\brequire\s*\(\s*|\bimport\s+)["'](?:zod|@getpaseo\/plugin)(?:\/[^"']*)?["']/;
  const files = tsFiles(PLUGIN_DIR);
  assert.ok(files.length >= 6, `ts 파일이 너무 적다: ${files.length}`);
  const importing = files
    .filter((f) => hostImport.test(readFileSync(f, "utf8")))
    .map((f) => relative(PLUGIN_DIR, f).split(sep).join("/"))
    .sort();
  assert.deepEqual(importing, ["index.server.ts"]);
});

test("SC-4 검사식이 import 형태를 잡는다(검사 자체의 회귀)", () => {
  const hostImport = /(?:\bfrom\s*|\bimport\s*\(\s*|\brequire\s*\(\s*|\bimport\s+)["'](?:zod|@getpaseo\/plugin)(?:\/[^"']*)?["']/;
  // 표본을 조각으로 만든다: 이 파일의 원문이 SC-4 검사에 걸리지 않게 한다.
  const zod = JSON.stringify("zod");
  const plugin = JSON.stringify("@getpaseo/plugin");
  const pluginServer = "'" + "@getpaseo/plugin/server" + "'";
  for (const line of [
    `import { z } from ${zod};`,
    `import { defineAgentTool } from ${pluginServer};`,
    `const m = await import(${zod});`,
    `import ${plugin};`,
    `export { z } from ${zod};`,
    `const r = require(${zod});`,
  ]) {
    assert.ok(hostImport.test(line), line);
  }
  for (const line of ['import { x } from "./zod.ts";', `const s = ${zod};`, 'import { y } from "zodiac";']) {
    assert.ok(!hostImport.test(line), line);
  }
});

test("SC-5 paseo-plugin.json: id asterbraid, requirements.paseo >=0.20.3", () => {
  const manifest = JSON.parse(readFileSync(join(PLUGIN_DIR, "paseo-plugin.json"), "utf8"));
  assert.equal(manifest.id, "asterbraid");
  assert.equal(manifest.id, PLUGIN_ID);
  assert.equal(manifest.requirements?.paseo, ">=0.20.3");
});
