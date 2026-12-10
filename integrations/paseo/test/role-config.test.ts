// M2-TOOLS 인수 테스트 RC-1~RC-6(TS) (M2-DESIGN §5.4.1·§16, REV2 §R2-D.2 #3·§R2-H RC-6 변경).
// ab_paseo.py load_role_config와 같은 규칙이다. 임시 폴더만 쓴다.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createHash } from "node:crypto";
import { loadRoleConfig } from "../server/role-config.ts";
import type { RoleConfigResult } from "../server/role-config.ts";
import { admit } from "../server/policy.ts";

function withConfig(body: string | Uint8Array | null, fn: (root: string, bytes: Uint8Array | null) => void): void {
  const root = mkdtempSync(join(tmpdir(), "ab-rc 설정-"));
  try {
    let bytes: Uint8Array | null = null;
    if (body !== null) {
      mkdirSync(join(root, ".asterbraid"));
      bytes = typeof body === "string" ? new TextEncoder().encode(body) : body;
      writeFileSync(join(root, ".asterbraid", "paseo.json"), bytes);
    }
    fn(root, bytes);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

const GOOD = {
  schemaVersion: 1,
  roles: {
    manager: { provider: "claude", model: "claude-opus-4" },
    implementer: { provider: "claude", model: "claude-opus-4" },
    verifier: { provider: "claude", model: "claude-sonnet-4.5" },
  },
};

function load(cfg: unknown): RoleConfigResult {
  let out: RoleConfigResult | null = null;
  withConfig(JSON.stringify(cfg), (root) => { out = loadRoleConfig(root); });
  return out as unknown as RoleConfigResult;
}

function errorOf(cfg: unknown): string {
  const r = load(cfg);
  if (r.ok) throw new Error(`오류여야 함: ${JSON.stringify(cfg)}`);
  return r.message;
}

test("RC-1 정상 설정: ok, 역할 셋, revision = 파일 바이트 sha256", () => {
  withConfig(JSON.stringify(GOOD, null, 1) + "\n", (root, bytes) => {
    const r = loadRoleConfig(root);
    if (!r.ok) throw new Error(r.message);
    assert.deepEqual(r.config, GOOD);
    assert.equal(r.revision, createHash("sha256").update(bytes as Uint8Array).digest("hex"));
  });
});

test("RC-2 모르는 키·모르는 역할·항목의 모르는 키는 설정 오류", () => {
  assert.match(errorOf({ ...GOOD, extra: 1 }), /키는 schemaVersion, roles다/);
  assert.match(errorOf({ schemaVersion: 1, roles: { ...GOOD.roles, architect: { provider: "claude", model: "x" } } }), /모르는 역할/);
  assert.match(errorOf({ schemaVersion: 1, roles: { manager: { provider: "claude", model: "m", effort: "high" } } }),
    /roles\.manager: 키는 provider, model이다/);
  assert.match(errorOf({ schemaVersion: 2, roles: {} }), /schemaVersion: 1이어야 한다/);
  assert.match(errorOf({ schemaVersion: true, roles: {} }), /schemaVersion: 1이어야 한다/);
  assert.match(errorOf({ schemaVersion: 1, roles: [] }), /roles: 객체여야 한다/);
  assert.match(errorOf([]), /키는 schemaVersion, roles다/);
});

test("RC-3 provider 대문자는 설정 오류(형식), claude 아닌 provider는 로더가 받고 admit이 UNSUPPORTED", () => {
  assert.match(errorOf({ schemaVersion: 1, roles: { manager: { provider: "Claude", model: "m" } } }),
    /roles\.manager\.provider: 형식이 맞지 않다/);
  const r = load({ schemaVersion: 1, roles: { manager: { provider: "codex", model: "gpt-5" } } });
  assert.equal(r.ok, true);
  const a = admit("manager", r);
  assert.equal(a.ok, false);
  if (a.ok) return;
  assert.equal(a.code, "UNSUPPORTED");
});

test("RC-4 model 규칙 위반은 설정 오류", () => {
  for (const model of ["", "-lead", "has space", "a/b", "x".repeat(101), "끝\n", 7]) {
    assert.match(errorOf({ schemaVersion: 1, roles: { verifier: { provider: "claude", model } } }),
      /roles\.verifier\.model: 형식이 맞지 않다/, `model ${JSON.stringify(model)}`);
  }
  assert.equal(load({ schemaVersion: 1, roles: { verifier: { provider: "claude", model: "A" + "x".repeat(99) } } }).ok, true);
});

test("RC-5 implementer와 verifier가 같은 모델이면 설정 오류", () => {
  const cfg = { schemaVersion: 1, roles: { implementer: { provider: "claude", model: "m1" }, verifier: { provider: "claude", model: "m1" } } };
  assert.match(errorOf(cfg), /implementer와 verifier는 서로 다른 모델이다/);
});

test("RC-6 파일 없음: ok, roles {}, revision null → admit UNSUPPORTED(설정 필요)", () => {
  withConfig(null, (root) => {
    const r = loadRoleConfig(root);
    assert.deepEqual(r, { ok: true, config: { schemaVersion: 1, roles: {} }, revision: null });
    for (const role of ["manager", "implementer", "verifier"] as const) {
      const a = admit(role, r);
      assert.equal(a.ok, false);
      if (a.ok) return;
      assert.equal(a.code, "UNSUPPORTED");
      assert.equal(a.message, `설정 필요: .asterbraid/paseo.json roles.${role}`);
    }
  });
});

test("RC-7 JSON 아님·BOM·잘못된 UTF-8은 설정 오류(Python json.loads(bytes.decode('utf-8'))와 같다)", () => {
  withConfig("{not json", (root) => assert.deepEqual(loadRoleConfig(root), { ok: false, message: ".asterbraid/paseo.json: JSON이 아니다" }));
  const bom = new Uint8Array([0xef, 0xbb, 0xbf, ...new TextEncoder().encode(JSON.stringify(GOOD))]);
  withConfig(bom, (root) => assert.equal(loadRoleConfig(root).ok, false));
  withConfig(new Uint8Array([0x7b, 0xff, 0x7d]), (root) => assert.equal(loadRoleConfig(root).ok, false));
});

test("RC-8 설정 파일 자리가 폴더면 읽기 실패 오류", () => {
  const root = mkdtempSync(join(tmpdir(), "ab-rc-dir-"));
  try {
    mkdirSync(join(root, ".asterbraid", "paseo.json"), { recursive: true });
    assert.deepEqual(loadRoleConfig(root), { ok: false, message: ".asterbraid/paseo.json을 읽지 못했다" });
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
