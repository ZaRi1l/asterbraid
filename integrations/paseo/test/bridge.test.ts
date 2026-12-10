// bridge 조립·live gate 인수 테스트(M2-DESIGN §16 LG-*, BR-*).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const LIVE_GATE_TEXT = 'import type { LiveGate } from "../shared/contracts.ts";\nexport const LIVE_GATE: LiveGate | null = null;\n';

/** REV2 §R2-C: 바이트에서 CRLF만 LF로 바꾼 뒤 원문과 바이트 비교(BOM·끝 줄바꿈 누락 등은 다름). */
function sameAsLiveGateText(bytes: Buffer): boolean {
  const lf = Buffer.from(bytes.toString("latin1").replace(/\r\n/g, "\n"), "latin1");
  return lf.equals(Buffer.from(LIVE_GATE_TEXT, "utf8"));
}

test("LG-1 저장소 live-gate.ts 바이트가 §5.12 원문과 같다(CRLF → LF 뒤 비교) / CRLF 사본 PASS / BOM 사본 FAIL", () => {
  // 이 저장소는 core.autocrlf=true라 새 checkout(verifier·integrate worktree)에서 줄 끝이 CRLF가 된다.
  assert.ok(sameAsLiveGateText(readFileSync(resolve(import.meta.dirname, "..", "server", "live-gate.ts"))));
  assert.ok(sameAsLiveGateText(Buffer.from(LIVE_GATE_TEXT.replace(/\n/g, "\r\n"), "utf8")));
  assert.ok(!sameAsLiveGateText(Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), Buffer.from(LIVE_GATE_TEXT, "utf8")])));
  assert.ok(!sameAsLiveGateText(Buffer.from(LIVE_GATE_TEXT.trimEnd(), "utf8")));
});
