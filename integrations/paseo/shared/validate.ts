// ToolSpec 입력 검증(순수). 계약: M2-DESIGN §5.1 `shared/validate.ts`.
// 모르는 키 거부, optional이 아닌 키 필수, 문자열 NUL 거부·min/max(문자 수), 정수는 Number.isInteger, 배열 길이.
// 메시지는 "<경로>: <이유>"이고 입력값은 넣지 않는다. 어떤 입력에도 예외를 던지지 않는다.
import type { FieldSpec } from "./contracts.ts";

export type ValidateResult =
  | { ok: true; value: Record<string, unknown> }
  | { ok: false; message: string };

class Invalid {
  readonly message: string;
  constructor(message: string) {
    this.message = message;
  }
}

const ROOT = "input";

function isPlainObject(v: unknown): v is Record<string, unknown> {
  if (v === null || typeof v !== "object" || Array.isArray(v)) return false;
  const proto = Object.getPrototypeOf(v);
  return proto === Object.prototype || proto === null;
}

function join(path: string, key: string): string {
  return path === ROOT ? key : `${path}.${key}`;
}

function checkObject(fields: Record<string, FieldSpec>, input: unknown, path: string): Record<string, unknown> {
  if (!isPlainObject(input)) throw new Invalid(`${path}: 객체가 아님`);
  const out: Record<string, unknown> = {};
  for (const key of Object.keys(input)) {
    if (!Object.prototype.hasOwnProperty.call(fields, key)) throw new Invalid(`${join(path, key)}: 모르는 키`);
  }
  for (const key of Object.keys(fields)) {
    const spec = fields[key];
    const present = Object.prototype.hasOwnProperty.call(input, key) && input[key] !== undefined;
    if (!present) {
      if (spec.optional === true) continue;
      throw new Invalid(`${join(path, key)}: 필수 값 없음`);
    }
    out[key] = checkField(spec, input[key], join(path, key));
  }
  return out;
}

function checkField(spec: FieldSpec, v: unknown, path: string): unknown {
  switch (spec.type) {
    case "string": {
      if (typeof v !== "string") throw new Invalid(`${path}: 문자열이 아님`);
      if (v.includes("\u0000")) throw new Invalid(`${path}: NUL 문자 포함`);
      const n = [...v].length;
      if (spec.min !== undefined && n < spec.min) throw new Invalid(`${path}: ${spec.min}자보다 짧음`);
      if (spec.max !== undefined && n > spec.max) throw new Invalid(`${path}: ${spec.max}자 초과`);
      if (spec.enum !== undefined && !spec.enum.includes(v)) throw new Invalid(`${path}: 허용 값이 아님`);
      if (spec.pattern !== undefined) {
        spec.pattern.lastIndex = 0;
        if (!spec.pattern.test(v)) throw new Invalid(`${path}: 형식이 맞지 않음`);
      }
      return v;
    }
    case "integer": {
      if (typeof v !== "number" || !Number.isInteger(v)) throw new Invalid(`${path}: 정수가 아님`);
      if (spec.min !== undefined && v < spec.min) throw new Invalid(`${path}: ${spec.min}보다 작음`);
      if (spec.max !== undefined && v > spec.max) throw new Invalid(`${path}: ${spec.max}보다 큼`);
      return v;
    }
    case "boolean": {
      if (typeof v !== "boolean") throw new Invalid(`${path}: 참/거짓 값이 아님`);
      return v;
    }
    case "array": {
      if (!Array.isArray(v)) throw new Invalid(`${path}: 배열이 아님`);
      if (spec.min !== undefined && v.length < spec.min) throw new Invalid(`${path}: 항목 ${spec.min}개 미만`);
      if (spec.max !== undefined && v.length > spec.max) throw new Invalid(`${path}: 항목 ${spec.max}개 초과`);
      return v.map((item, i) => checkField(spec.items, item, `${path}[${i}]`));
    }
    case "object":
      return checkObject(spec.fields, v, path);
  }
}

export function validateInput(spec: Record<string, FieldSpec>, input: unknown): ValidateResult {
  try {
    return { ok: true, value: checkObject(spec, input, ROOT) };
  } catch (e) {
    if (e instanceof Invalid) return { ok: false, message: e.message };
    return { ok: false, message: `${ROOT}: 검사할 수 없는 값` };
  }
}
