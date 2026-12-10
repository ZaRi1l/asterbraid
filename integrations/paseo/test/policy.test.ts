// M2-TOOLS 인수 테스트 PO-1~PO-4 (M2-DESIGN §5.5·§5.5.1·§16).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { ALLOWED_PROVIDERS, CAPABILITY_ROWS_REQUIRED, LAUNCH_ROWS, ROLE_PROFILES, admit, isLaunchAllowed } from "../server/policy.ts";
import type { LaunchRow } from "../server/policy.ts";
import type { RoleConfigResult } from "../server/role-config.ts";

const PLUGIN_DIR = resolve(import.meta.dirname, "..");
const CAPS_FILE = resolve(PLUGIN_DIR, "..", "capabilities.json");

interface CapRow { mode: string; provider: string; role: string; capability: string; value: string;
  evidence: string | null; checkedAt: string | null; note: string; }

function caps(): CapRow[] {
  const data = JSON.parse(readFileSync(CAPS_FILE, "utf8")) as { schema: number; rows: CapRow[] };
  assert.equal(data.schema, 1);
  return data.rows;
}

function cfg(roles: Record<string, { provider: string; model: string }>): RoleConfigResult {
  return { ok: true, config: { schemaVersion: 1, roles }, revision: "a".repeat(64) };
}

test("PO-1 provider codex·antigravity 설정은 UNSUPPORTED", () => {
  for (const provider of ["codex", "antigravity"]) {
    for (const role of ["manager", "implementer", "verifier"] as const) {
      const a = admit(role, cfg({ [role]: { provider, model: "m-1" } }));
      assert.equal(a.ok, false);
      if (a.ok) return;
      assert.equal(a.code, "UNSUPPORTED");
      assert.match(a.message, /claude만/);
    }
  }
  assert.deepEqual([...ALLOWED_PROVIDERS], ["claude"]);
});

test("PO-2 역할 누락은 UNSUPPORTED(설정 필요), 설정 오류는 INVALID, 정상은 claude/<model>", () => {
  const missing = admit("verifier", cfg({ implementer: { provider: "claude", model: "m-1" } }));
  assert.deepEqual(missing, { ok: false, code: "UNSUPPORTED", message: "설정 필요: .asterbraid/paseo.json roles.verifier" });
  const bad = admit("manager", { ok: false, message: ".asterbraid/paseo.json: JSON이 아니다" });
  assert.deepEqual(bad, { ok: false, code: "INVALID", message: ".asterbraid/paseo.json: JSON이 아니다" });
  const good = admit("implementer", cfg({ implementer: { provider: "claude", model: "claude-opus-4" } }));
  assert.deepEqual(good, { ok: true, provider: "claude/claude-opus-4", modelId: "claude-opus-4", revision: "a".repeat(64) });
});

test("PO-3 ROLE_PROFILES 모드는 default·acceptEdits뿐이고 넓은 권한 모드 문자열이 policy.ts에 없다", () => {
  const modes = new Set(Object.values(ROLE_PROFILES).map((p) => p.modeId));
  for (const m of modes) assert.ok(m === "default" || m === "acceptEdits", `모드 ${m}`);
  assert.equal(ROLE_PROFILES.manager.modeId, "default");
  assert.equal(ROLE_PROFILES.implementer.modeId, "acceptEdits");
  assert.equal(ROLE_PROFILES.verifier.modeId, "default");
  assert.deepEqual(ROLE_PROFILES.implementer.options, { disallowedTools: ["WebSearch", "WebFetch"] });
  assert.deepEqual(ROLE_PROFILES.verifier.options, { disallowedTools: ["Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch"] });
  assert.deepEqual(ROLE_PROFILES.manager.options, {});
  const src = readFileSync(join(PLUGIN_DIR, "server", "policy.ts"), "utf8");
  for (const word of ["bypassPermissions", "full-access", "auto"]) {
    assert.ok(!src.toLowerCase().includes(word.toLowerCase()), `policy.ts에 ${word}`);
  }
});

test("PO-4 LAUNCH_ROWS와 capabilities.json의 같은 키 행이 value까지 같고, 허용 판정은 supported·partial만", () => {
  const rows = caps();
  const keyOf = (r: { mode: string; provider: string; role: string; capability: string }): string =>
    `${r.mode}|${r.provider}|${r.role}|${r.capability}`;
  const fileLaunch = rows.filter((r) => r.mode === "paseo" && r.capability === "role-launch");
  assert.deepEqual(
    fileLaunch.map((r) => `${keyOf(r)}=${r.value}`).sort(),
    LAUNCH_ROWS.map((r) => `${keyOf(r)}=${r.value}`).sort(),
  );
  // ROLE_PROFILES의 세 역할 모두 role-launch 행이 supported·partial이어야 한다.
  for (const role of Object.keys(ROLE_PROFILES) as ("manager" | "implementer" | "verifier")[]) {
    assert.equal(isLaunchAllowed(LAUNCH_ROWS, role), true, role);
  }
  // 이 모드가 기대는 capability가 표에 supported·partial로 있다(역할 행 또는 `*`).
  for (const need of CAPABILITY_ROWS_REQUIRED) {
    const row = rows.find((r) => r.mode === "paseo" && r.provider === "claude-code" && r.capability === need.capability
      && (r.role === need.role || r.role === "*"));
    assert.ok(row !== undefined && (row.value === "supported" || row.value === "partial"), `${need.role}/${need.capability}`);
  }
  // unverified·unsupported·없음 → false
  const base: LaunchRow = { mode: "paseo", provider: "claude-code", role: "verifier", capability: "role-launch", value: "partial" };
  assert.equal(isLaunchAllowed([{ ...base, value: "unverified" }], "verifier"), false);
  assert.equal(isLaunchAllowed([{ ...base, value: "unsupported" }], "verifier"), false);
  assert.equal(isLaunchAllowed([], "verifier"), false);
  assert.equal(isLaunchAllowed([{ ...base, role: "implementer" }], "verifier"), false);
  assert.equal(isLaunchAllowed([{ ...base, provider: "codex" }], "verifier"), false);
  assert.equal(isLaunchAllowed([{ ...base, value: "supported" }], "verifier"), true);
});

test("PO-5 capabilities.json paseo 행이 EFFORT §4.6 형식과 §5.5.1 표를 지킨다", () => {
  const rows = caps();
  const keys = ["mode", "provider", "role", "capability", "value", "evidence", "checkedAt", "note"];
  const seen = new Set<string>();
  for (const r of rows) {
    assert.deepEqual(Object.keys(r).sort(), [...keys].sort());
    const k = `${r.mode}|${r.provider}|${r.role}|${r.capability}`;
    assert.ok(!seen.has(k), `중복 ${k}`);
    seen.add(k);
    assert.ok(["supported", "partial", "unsupported", "unverified"].includes(r.value));
    if (r.value !== "unverified") assert.ok(r.evidence !== null && r.checkedAt !== null, k);
    if (r.value === "partial") assert.ok(r.note.length > 0, k);
    if (r.evidence !== null) assert.ok(!r.evidence.includes("..") && !r.evidence.startsWith("/") && !r.evidence.includes("\\"));
  }
  const paseo = rows.filter((r) => r.mode === "paseo");
  const want: Record<string, string> = {
    "implementer|role-launch": "partial", "verifier|role-launch": "partial", "manager|role-launch": "partial",
    "*|scoped-tools": "supported", "*|system-prompt-append": "supported", "*|per-role-effort": "unverified",
  };
  assert.deepEqual(Object.fromEntries(paseo.map((r) => [`${r.role}|${r.capability}`, r.value])), want);
  for (const r of paseo) assert.equal(r.provider, "claude-code");
  // (R-2) 실측 전 행은 note 첫머리에 [추정] 실측 전
  for (const role of ["verifier", "manager"]) {
    const r = paseo.find((x) => x.role === role && x.capability === "role-launch") as CapRow;
    assert.ok(r.note.startsWith("[추정] 실측 전"), role);
  }
});
