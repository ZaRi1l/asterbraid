// 역할 프로필(모드·options)·admission·capability 대조(M2-DESIGN §5.5·§5.5.1, B-14·B-15).
// 모드·options는 이 파일의 상수뿐이다(설정 파일로 바꾸지 못한다). 넓은 권한 모드는 어떤 경로로도 쓰지 않는다(PO-3).
// 런타임 허용 표는 코드(LAUNCH_ROWS)이고, integrations/capabilities.json의 같은 키 행과 value까지 같은지 테스트로 대조한다(PO-4).
// host 패키지를 import하지 않는다.
import type { Role } from "../shared/contracts.ts";
import type { RoleConfigResult } from "./role-config.ts";

export type RoleCwd = "root" | "task-worktree" | "verify-checkout";
export interface RoleProfile { modeId: string; options: Record<string, unknown>; cwd: RoleCwd; }

export const ROLE_PROFILES: Readonly<Record<Role, RoleProfile>> = {
  manager:     { modeId: "default",     options: {}, cwd: "root" },                       // paseo run 생성(options 못 줌)
  implementer: { modeId: "acceptEdits", options: { disallowedTools: ["WebSearch", "WebFetch"] }, cwd: "task-worktree" },
  verifier:    { modeId: "default",     options: { disallowedTools: ["Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch"] }, cwd: "verify-checkout" },
};

export const ALLOWED_PROVIDERS = ["claude"] as const;

export type CapabilityValue = "supported" | "partial" | "unsupported" | "unverified";
export interface LaunchRow { mode: string; provider: string; role: string; capability: string; value: CapabilityValue; }

// §5.5.1 표의 role-launch 3행(capabilities.json과 같은 키·value). 표가 바뀌면 이것도 바뀌어야 PO-4가 통과한다.
export const LAUNCH_ROWS: readonly LaunchRow[] = [
  { mode: "paseo", provider: "claude-code", role: "implementer", capability: "role-launch", value: "partial" },
  { mode: "paseo", provider: "claude-code", role: "verifier", capability: "role-launch", value: "partial" },
  { mode: "paseo", provider: "claude-code", role: "manager", capability: "role-launch", value: "partial" },
];

// 이 모드가 기대는 capability(§5.5.1). 각 (역할, capability)에 paseo/claude-code 행(역할 또는 `*`)이 supported·partial이어야 한다.
export const CAPABILITY_ROWS_REQUIRED: readonly { role: Role; capability: string }[] = [
  { role: "manager", capability: "role-launch" },
  { role: "implementer", capability: "role-launch" },
  { role: "verifier", capability: "role-launch" },
  { role: "manager", capability: "scoped-tools" },
  { role: "implementer", capability: "scoped-tools" },
  { role: "verifier", capability: "scoped-tools" },
  { role: "manager", capability: "system-prompt-append" },
  { role: "implementer", capability: "system-prompt-append" },
  { role: "verifier", capability: "system-prompt-append" },
];

export function isLaunchAllowed(rows: readonly LaunchRow[], role: Role): boolean {
  return rows.some((r) => r.mode === "paseo" && r.provider === "claude-code" && r.role === role
    && r.capability === "role-launch" && (r.value === "supported" || r.value === "partial"));
}

export type Admission =
  | { ok: true; provider: string; modelId: string; revision: string }
  | { ok: false; code: "UNSUPPORTED" | "INVALID"; message: string };

// 설정 오류 → INVALID. 역할 없음·provider가 claude 아님·실행 허용 행 없음 → UNSUPPORTED. provider 문자열은 "claude/<model>".
export function admit(role: Role, cfg: RoleConfigResult): Admission {
  if (!cfg.ok) return { ok: false, code: "INVALID", message: cfg.message };
  const entry = cfg.config.roles[role];
  if (entry === undefined) {
    return { ok: false, code: "UNSUPPORTED", message: `설정 필요: .asterbraid/paseo.json roles.${role}` };
  }
  if (!(ALLOWED_PROVIDERS as readonly string[]).includes(entry.provider)) {
    return { ok: false, code: "UNSUPPORTED", message: `지원하지 않는 공급자다(V0.1 Paseo는 claude만): roles.${role}.provider` };
  }
  if (!isLaunchAllowed(LAUNCH_ROWS, role)) {
    return { ok: false, code: "UNSUPPORTED", message: `이 역할의 Paseo 실행이 확인되지 않았다(capability role-launch): ${role}` };
  }
  if (cfg.revision === null) {
    // 역할 항목이 있으면 파일이 있으므로 revision이 있다. 없으면 설정 오류로 막는다(fail closed).
    return { ok: false, code: "INVALID", message: "설정 revision 없음" };
  }
  return { ok: true, provider: `claude/${entry.model}`, modelId: entry.model, revision: cfg.revision };
}
