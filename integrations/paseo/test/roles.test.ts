// M2-TOOLS 인수 테스트 RO-1~RO-4 (M2-DESIGN §5.6·§16, REV2 §R2-H RO-2 보강·§R2-K). 임시 폴더만 쓴다.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { HANDOFF_CUT, PASEO_OVERLAY, PROMPT_MAX_BYTES, dispatchPrompt, rolePrompt } from "../server/roles.ts";
import type { DispatchPromptInput } from "../server/roles.ts";
import { TOOL_SPECS } from "../server/tools.ts";

function withAgents(files: Record<string, string>, fn: (root: string) => void): void {
  const root = mkdtempSync(join(tmpdir(), "ab-ro 역할-"));
  try {
    mkdirSync(join(root, ".claude", "agents"), { recursive: true });
    for (const [name, body] of Object.entries(files)) writeFileSync(join(root, ".claude", "agents", name), body);
    fn(root);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}

test("RO-1 역할 MD의 frontmatter를 떼고 본문을 그대로 parts[0], overlay를 parts[1]에 둔다", () => {
  const body = "# Implementer\r\n\n본문 줄 1\n---\n본문 안의 구분선은 그대로\n";
  withAgents({ "implementer.md": `---\nname: implementer\nmodel: opus\n---\n${body}` }, (root) => {
    const r = rolePrompt(root, "implementer");
    if (!r.ok) throw new Error(r.message);
    assert.equal(r.parts.length, 2);
    assert.equal(r.parts[0], body);
    assert.ok(!r.parts[0].includes("name: implementer"));
    assert.equal(r.parts[1], PASEO_OVERLAY.implementer);
  });
  withAgents({ "verifier.md": "---\r\nname: verifier\r\n---\r\n본문\r\n" }, (root) => {
    const r = rolePrompt(root, "verifier");
    if (!r.ok) throw new Error(r.message);
    assert.equal(r.parts[0], "본문\r\n");
  });
});

test("RO-2 PASEO_OVERLAY: 셸 금지, 그 역할 도구 이름 전부, 작업 완료가 아니다, manager 사용자 결정 기록 규칙", () => {
  for (const role of ["manager", "implementer", "verifier"] as const) {
    const o = PASEO_OVERLAY[role];
    assert.ok(o.includes("이 세션은 Paseo 모드다. sched.py·verify.py·integrate.py를 셸로 실행하지 않는다. 아래 ab_* 도구가 그 일을 한다"), role);
    assert.ok(o.includes("작업 완료가 아니다"), role);
    assert.ok(o.includes("현재 폴더 밖에 쓰지 않는다"), role);
    assert.ok(o.includes("Agent·SendMessage·TaskStop"), role);
    assert.ok(o.includes("ab_handoff"), role);
    const own = TOOL_SPECS.filter((s) => s.roles.includes(role)).map((s) => s.name);
    assert.ok(own.length > 0);
    for (const name of own) assert.ok(o.includes(name), `${role} overlay에 ${name} 없음`);
    // 다른 역할만 쓰는 도구 이름을 "도구:" 줄에 넣지 않는다
    const toolLine = o.split("\n").find((l) => l.startsWith("- 도구:")) as string;
    for (const s of TOOL_SPECS) if (!s.roles.includes(role)) assert.ok(!toolLine.includes(`${s.name},`) && !toolLine.includes(`${s.name}.`), `${role}: ${s.name}`);
    assert.doesNotMatch(o, /token|토큰/i);
  }
  assert.ok(PASEO_OVERLAY.implementer.includes("ab_submit이 OK여야"));
  assert.ok(PASEO_OVERLAY.verifier.includes("ab_evidence가 OK여야"));
  const m = PASEO_OVERLAY.manager;
  assert.ok(m.includes("사용자가 실제로 한 답만"));
  assert.ok(m.includes("위임으로 고르는 것은 ab_decide adopt"));
  assert.ok(m.includes("NEEDS_USER") && m.includes("웹 관제 또는 터미널"));
});

function input(over: Partial<DispatchPromptInput> = {}): DispatchPromptInput {
  return {
    role: "implementer",
    start: { marker: "[asterbraid:T-1:implement:a1]", attempt: 1 },
    task: { id: "T-1", title: "제목", criteria: "기준", paths: ["src/a.ts", "src/b.ts"], forbid: [], risk: "high", reason: "" },
    worktree: "C:/repo 공백/.claude/worktrees/ab-T-1",
    branch: "ab/T-1",
    baseSha: "b".repeat(40),
    headSha: null,
    handoffText: null,
    verifyReport: null,
    ...over,
  };
}

test("RO-3 dispatchPrompt: 첫 줄 marker, 절 순서, 인계 노트 절, 96KiB 초과 시 잘림 문구", () => {
  const p = dispatchPrompt(input({ handoffText: "## 핵심 결정\n노트 본문", task: { ...input().task, reason: "이전 FAIL 사유" } }));
  const lines = p.split("\n");
  assert.equal(lines[0], "[asterbraid:T-1:implement:a1]");
  const order = ["## 작업", "## 위치", "## 이전 시도 사유", "## 인계 노트", "## 할 일"].map((h) => p.indexOf(h));
  for (let i = 0; i < order.length; i++) assert.ok(order[i] > 0 && (i === 0 || order[i] > order[i - 1]), `절 순서 ${i}`);
  assert.ok(p.includes("## 핵심 결정\n노트 본문"));
  assert.ok(p.includes("src/a.ts, src/b.ts"));
  assert.ok(p.includes("C:/repo 공백/.claude/worktrees/ab-T-1"));
  assert.ok(!p.includes("## 검증 보고서"));

  const noReason = dispatchPrompt(input());
  assert.ok(!noReason.includes("## 이전 시도 사유") && !noReason.includes("## 인계 노트"));

  const v = dispatchPrompt(input({ role: "verifier", branch: null, headSha: "c".repeat(40),
    verifyReport: { status: "PASS", scope: "full", commit: "c".repeat(40) } }));
  assert.ok(v.includes("## 검증 보고서") && v.includes("- scope: full") && v.includes("ab_evidence"));

  const big = "가".repeat(40000);   // 120000 바이트
  const cut = dispatchPrompt(input({ handoffText: big }));
  assert.ok(new TextEncoder().encode(cut).length <= PROMPT_MAX_BYTES);
  assert.ok(cut.includes(HANDOFF_CUT));
  assert.equal(cut.split("\n")[0], "[asterbraid:T-1:implement:a1]");
  assert.ok(cut.includes("## 할 일"));
  const small = dispatchPrompt(input({ handoffText: "가".repeat(100) }));
  assert.ok(!small.includes(HANDOFF_CUT));
});

test("RO-4 역할 MD 없음·frontmatter 없음은 ok:false", () => {
  withAgents({}, (root) => {
    const r = rolePrompt(root, "manager");
    assert.equal(r.ok, false);
  });
  withAgents({ "manager.md": "# 본문만\n" }, (root) => {
    assert.equal(rolePrompt(root, "manager").ok, false);
  });
  withAgents({ "manager.md": "---\nname: manager\n본문 닫는 줄 없음\n" }, (root) => {
    assert.equal(rolePrompt(root, "manager").ok, false);
  });
});
