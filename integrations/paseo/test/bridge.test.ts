// bridge 조립·live gate 인수 테스트(M2-DESIGN §16 LG-*, BR-*).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

test("LG-1 저장소 live-gate.ts 바이트가 §5.12 원문과 같다(줄 끝만 LF로 맞춘다)", () => {
  // 이 저장소는 core.autocrlf=true라 새 checkout(verifier·integrate worktree)에서 줄 끝이 CRLF가 된다.
  // 그 변환 하나만 되돌리고 나머지 바이트는 그대로 비교한다.
  const text = readFileSync(resolve(import.meta.dirname, "..", "server", "live-gate.ts"), "utf8").replace(/\r\n/g, "\n");
  const want = 'import type { LiveGate } from "../shared/contracts.ts";\nexport const LIVE_GATE: LiveGate | null = null;\n';
  assert.ok(Buffer.from(text, "utf8").equals(Buffer.from(want, "utf8")));
});
