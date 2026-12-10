// 역할 설정 `.asterbraid/paseo.json` 읽기·검증(M2-DESIGN §5.4.1, REV2 §R2-D.2 #3).
// ab_paseo.py의 load_role_config와 같은 규칙이다(같은 테스트 표 RC-*).
// - 파일 없음: ok이고 roles는 비어 있다(revision null). 기본값으로 채우지 않는다. 역할이 필요한 쪽이 "설정 필요"로 거부한다.
// - provider는 형식만 검사한다(대문자 등은 설정 오류). claude 제한은 쓰는 쪽(policy.admit, helper의 manager)이 한다.
// host 패키지를 import하지 않는다.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { createHash } from "node:crypto";
import type { Role } from "../shared/contracts.ts";

export const ROLE_NAMES: readonly Role[] = ["manager", "implementer", "verifier"];
export const MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$/;
export const PROVIDER_RE = /^[a-z][a-z0-9-]{0,31}$/;

export interface RoleEntry { provider: string; model: string; }
export interface RoleConfig { schemaVersion: 1; roles: Partial<Record<Role, RoleEntry>>; }
export type RoleConfigResult =
  | { ok: true; config: RoleConfig; revision: string | null }
  | { ok: false; message: string };

const FILE = ".asterbraid/paseo.json";

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function sameKeys(o: Record<string, unknown>, keys: readonly string[]): boolean {
  const have = Object.keys(o);
  return have.length === keys.length && keys.every((k) => Object.prototype.hasOwnProperty.call(o, k));
}

export function loadRoleConfig(root: string): RoleConfigResult {
  let data: Buffer;
  try {
    data = readFileSync(join(root, ".asterbraid", "paseo.json"));
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code === "ENOENT") {
      return { ok: true, config: { schemaVersion: 1, roles: {} }, revision: null };
    }
    return { ok: false, message: `${FILE}을 읽지 못했다` };
  }
  const revision = createHash("sha256").update(data).digest("hex");
  let cfg: unknown;
  try {
    // BOM과 잘못된 UTF-8은 JSON 오류다(Python json.loads(data.decode("utf-8"))와 같게).
    cfg = JSON.parse(new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(data));
  } catch {
    return { ok: false, message: `${FILE}: JSON이 아니다` };
  }
  if (!isPlainObject(cfg) || !sameKeys(cfg, ["schemaVersion", "roles"])) {
    return { ok: false, message: `${FILE}: 키는 schemaVersion, roles다` };
  }
  if (cfg.schemaVersion !== 1) return { ok: false, message: `${FILE} schemaVersion: 1이어야 한다` };
  const roles = cfg.roles;
  if (!isPlainObject(roles)) return { ok: false, message: `${FILE} roles: 객체여야 한다` };
  const out: Partial<Record<Role, RoleEntry>> = {};
  for (const [role, entry] of Object.entries(roles)) {
    if (!(ROLE_NAMES as readonly string[]).includes(role)) return { ok: false, message: `${FILE} roles: 모르는 역할` };
    const where = `${FILE} roles.${role}`;
    if (!isPlainObject(entry) || !sameKeys(entry, ["provider", "model"])) {
      return { ok: false, message: `${where}: 키는 provider, model이다` };
    }
    if (typeof entry.provider !== "string" || !PROVIDER_RE.test(entry.provider)) {
      return { ok: false, message: `${where}.provider: 형식이 맞지 않다` };
    }
    if (typeof entry.model !== "string" || !MODEL_RE.test(entry.model)) {
      return { ok: false, message: `${where}.model: 형식이 맞지 않다` };
    }
    out[role as Role] = { provider: entry.provider, model: entry.model };
  }
  const imp = out.implementer;
  const ver = out.verifier;
  if (imp && ver && imp.model === ver.model) {
    return { ok: false, message: `${FILE}: implementer와 verifier는 서로 다른 모델이다` };
  }
  return { ok: true, config: { schemaVersion: 1, roles: out }, revision };
}
