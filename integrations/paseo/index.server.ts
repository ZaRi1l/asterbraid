// AsterBraid Paseo 플러그인 host 어댑터(M2-DESIGN §5.13). 이 파일만 @getpaseo/plugin/server·zod를 import한다(B-13).
// 하는 일: createBridge 호출, hook 등록, ToolSpec → zod·defineAgentTool 변환. 판단은 bridge가 한다.
// 테스트는 이 파일을 import하지 않는다(§13). server/bridge.ts·server/live-gate.ts는 M2-DISPATCH가 만든다.
import { z } from "zod";
import { defineAgentTool, type PluginServerContext } from "@getpaseo/plugin/server";
import { createBridge, wrapSdk } from "./server/bridge.ts";
import { LIVE_GATE } from "./server/live-gate.ts";
import type { FieldSpec, Role, ToolResult, ToolSpec } from "./shared/contracts.ts";

function toZodField(spec: FieldSpec): any {
  let s: any;
  switch (spec.type) {
    case "string":
      s = z.string();
      if (spec.min !== undefined) s = s.min(spec.min);
      if (spec.max !== undefined) s = s.max(spec.max);
      if (spec.pattern !== undefined) s = s.regex(spec.pattern);
      if (spec.enum !== undefined) {
        const allowed = spec.enum;
        s = s.refine((v: string) => allowed.includes(v));
      }
      break;
    case "integer":
      s = z.number().int();
      if (spec.min !== undefined) s = s.min(spec.min);
      if (spec.max !== undefined) s = s.max(spec.max);
      break;
    case "boolean":
      s = z.boolean();
      break;
    case "array":
      s = z.array(toZodField(spec.items));
      if (spec.min !== undefined) s = s.min(spec.min);
      if (spec.max !== undefined) s = s.max(spec.max);
      break;
    case "object":
      s = toZod(spec.fields);
      break;
  }
  return spec.optional === true ? s.optional() : s;
}

function toZod(fields: Record<string, FieldSpec>): any {
  const shape: Record<string, any> = {};
  for (const [key, spec] of Object.entries(fields)) shape[key] = toZodField(spec);
  return z.object(shape).strict();
}

export default function contribute(server: PluginServerContext): () => void {
  type HostTool = { roles: readonly Role[]; tool: unknown };
  let defined: HostTool[] | null = null;
  const hostTools = (role: Role): unknown[] => {
    // 처음 부를 때 한 번 만든다(b가 만들어진 뒤에만 불린다).
    const tools: HostTool[] = (defined ??= b.toolSpecs().map((spec: ToolSpec): HostTool => ({
        roles: spec.roles,
        tool: defineAgentTool({
          name: spec.name,
          description: spec.description,
          input: toZod(spec.input),
          execute: (input: unknown, ctx: any) =>
            b
              .runTool(
                spec.name,
                input,
                { agentId: ctx.agent.id, cwd: ctx.agent.cwd, workspaceId: ctx.agent.workspaceId ?? null },
                ctx.paseo ? wrapSdk(ctx.paseo) : null,
              )
              .then((r: ToolResult) => ({ text: JSON.stringify(r) })),
        }),
      })));
    return tools.filter((t) => t.roles.includes(role)).map((t) => t.tool);
  };
  const b = createBridge({ liveGate: LIVE_GATE, hostTools });

  server.addHook("agent.open.before", ({ request }: any, ctx: any) =>
    b.openBefore(request, ctx?.paseo ? wrapSdk(ctx.paseo) : null),
  );
  server.addHook("agent.turn.before", (ev: any) => b.turnBefore(ev));
  server.addHook("agent.turn.after", (ev: any, ctx: any) => b.turnAfter(ev, ctx?.paseo ? wrapSdk(ctx.paseo) : null));
  return () => b.dispose();
}
