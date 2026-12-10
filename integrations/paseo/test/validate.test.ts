// M2-SCAFFOLD 인수 테스트 SC-3: validateInput (M2-DESIGN §5.1, §16).
import { test } from "node:test";
import assert from "node:assert/strict";
import { validateInput } from "../shared/validate.ts";
import { OPERATION_ID, SAFE_ID } from "../shared/contracts.ts";
import type { FieldSpec } from "../shared/contracts.ts";

const SECRET = "SECRET-VALUE-7f3a";

const SPEC: Record<string, FieldSpec> = {
  taskId: { type: "string", pattern: SAFE_ID },
  operationId: { type: "string", pattern: OPERATION_ID },
  text: { type: "string", min: 1, max: 10, optional: true },
  pool: { type: "string", enum: ["implement", "verify"], optional: true },
  count: { type: "integer", min: 0, max: 5, optional: true },
  force: { type: "boolean", optional: true },
  ids: { type: "array", items: { type: "string", max: 8 }, min: 1, max: 2, optional: true },
  nested: { type: "object", fields: { name: { type: "string" } }, optional: true },
};

const BASE = { taskId: "M2-SCAFFOLD", operationId: "op-00000001" };

function refused(input: unknown, path: string): string {
  const r = validateInput(SPEC, input);
  assert.equal(r.ok, false, `ok여야 하지 않음: ${JSON.stringify(input)}`);
  if (r.ok) throw new Error("unreachable");
  assert.ok(r.message.startsWith(`${path}: `), `경로 ${path}가 메시지 앞에 없음: ${r.message}`);
  assert.ok(!r.message.includes(SECRET), `메시지에 값이 들어감: ${r.message}`);
  return r.message;
}

test("SC-3 정상 입력은 ok이고 주어진 키만 돌려준다", () => {
  const r = validateInput(SPEC, { ...BASE, text: "가나다", count: 3, force: false, ids: ["a"], nested: { name: "n" } });
  assert.equal(r.ok, true);
  if (!r.ok) return;
  assert.deepEqual(r.value, { ...BASE, text: "가나다", count: 3, force: false, ids: ["a"], nested: { name: "n" } });
  const minimal = validateInput(SPEC, { ...BASE });
  assert.deepEqual(minimal, { ok: true, value: { ...BASE } });
});

test("SC-3 모르는 키는 거부한다(중첩 포함)", () => {
  refused({ ...BASE, extra: SECRET }, "extra");
  refused({ ...BASE, nested: { name: "n", other: SECRET } }, "nested.other");
});

test("SC-3 모르는 키 메시지는 키 경로만 담고 값은 담지 않는다", () => {
  const m = refused({ ...BASE, extra: SECRET }, "extra");
  assert.equal(m, "extra: 모르는 키");
});

test("SC-3 필수 키 누락", () => {
  refused({ operationId: BASE.operationId }, "taskId");
  refused({ ...BASE, nested: {} }, "nested.name");
  refused({ ...BASE, taskId: undefined }, "taskId");
});

test("SC-3 NUL 문자 거부", () => {
  refused({ ...BASE, text: "a\u0000b" }, "text");
  refused({ ...BASE, taskId: `M2\u0000${SECRET}` }, "taskId");
  refused({ ...BASE, ids: [`x\u0000`] }, "ids[0]");
});

test("SC-3 길이 초과·미만(문자 수)", () => {
  refused({ ...BASE, text: SECRET + SECRET }, "text");
  refused({ ...BASE, text: "" }, "text");
  // 문자 수로 센다: 10개의 보조 평면 문자(UTF-16 20단위)는 max 10 안이다.
  assert.equal(validateInput(SPEC, { ...BASE, text: "😀".repeat(10) }).ok, true);
  refused({ ...BASE, text: "😀".repeat(11) }, "text");
  refused({ ...BASE, ids: ["123456789"] }, "ids[0]");
});

test("SC-3 정수가 아님·범위 밖", () => {
  refused({ ...BASE, count: 1.5 }, "count");
  refused({ ...BASE, count: "3" }, "count");
  refused({ ...BASE, count: Number.NaN }, "count");
  refused({ ...BASE, count: 6 }, "count");
  refused({ ...BASE, count: -1 }, "count");
});

test("SC-3 배열 길이·배열 아님", () => {
  refused({ ...BASE, ids: [] }, "ids");
  refused({ ...BASE, ids: ["a", "b", "c"] }, "ids");
  refused({ ...BASE, ids: SECRET }, "ids");
});

test("SC-3 형식·enum·타입 불일치", () => {
  refused({ ...BASE, taskId: `-${SECRET}` }, "taskId");
  refused({ ...BASE, taskId: "a b" }, "taskId");
  refused({ ...BASE, operationId: "short" }, "operationId");
  refused({ ...BASE, pool: "design" }, "pool");
  refused({ ...BASE, force: "true" }, "force");
  refused({ ...BASE, nested: [SECRET] }, "nested");
});

test("SC-3 입력이 객체가 아니면 거부", () => {
  for (const bad of [null, undefined, 1, SECRET, [BASE], new Date(0)]) refused(bad, "input");
});

test("SC-3 임의 JSON 표본에 예외 없이 ok/false로 답한다", () => {
  let seed = 12345;
  const rand = (): number => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };
  const keys = [...Object.keys(SPEC), "other", "__proto__", "constructor"];
  const anyValue = (depth: number): unknown => {
    const k = Math.floor(rand() * 8);
    if (k === 0) return null;
    if (k === 1) return rand() < 0.5;
    if (k === 2) return Math.floor(rand() * 20) - 5;
    if (k === 3) return rand() * 10;
    if (k === 4) return "x".repeat(Math.floor(rand() * 12)) + (rand() < 0.1 ? "\u0000" : "");
    if (k === 5 && depth < 3) return Array.from({ length: Math.floor(rand() * 4) }, () => anyValue(depth + 1));
    if (k === 6 && depth < 3) {
      const o: Record<string, unknown> = {};
      for (let i = Math.floor(rand() * 4); i > 0; i--) o[keys[Math.floor(rand() * keys.length)]] = anyValue(depth + 1);
      return o;
    }
    return "M2-X";
  };
  for (let i = 0; i < 2000; i++) {
    const input = rand() < 0.7 ? { ...BASE, ...(anyValue(0) as object) } : anyValue(0);
    const r = validateInput(SPEC, input);
    assert.equal(typeof r.ok, "boolean");
    if (!r.ok) assert.match(r.message, /^[^:]+: /);
  }
});
