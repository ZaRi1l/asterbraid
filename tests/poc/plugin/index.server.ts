// AsterBraid M0 PoC measurement plugin (server-only). Not the product bridge.
// Contract: docs/asterbraid/design/2026-12-10-1213-M0-STRATEGY.md section 7.3.
// The repository copy is inert: RUN_DIR is "" there, so nothing is registered.
// live.py copies this folder into the run folder and fills server/rundir.ts in the copy only.
import { appendFile, mkdir, readdir, readFile, rename, writeFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { z } from "zod";
import { defineAgentTool, type PluginServerContext } from "@getpaseo/plugin/server";
import { RUN_DIR, RUN_ID } from "./server/rundir";

const now = () => new Date().toISOString();

export default function contribute(server: PluginServerContext) {
  if (!RUN_DIR) return () => {};

  const jobs = `${RUN_DIR}/jobs`;
  const record = async (file: string, entry: Record<string, unknown>) => {
    await mkdir(jobs, { recursive: true });
    await appendFile(`${jobs}/${file}`, `${JSON.stringify({ ...entry, at: now() })}\n`, "utf8");
  };
  const isRunAgent = (metadata: unknown) => {
    const m = metadata as { abpoc?: { runId?: unknown } } | null | undefined;
    return !!m && typeof m === "object" && !!m.abpoc && m.abpoc.runId === RUN_ID;
  };

  const whoami = defineAgentTool({
    name: "abpoc_whoami",
    description: "Records which agent called it. Takes no input.",
    input: z.object({}),
    async execute(_input, { agent }) {
      await record("whoami.jsonl", {
        agentId: agent.id,
        cwd: agent.cwd,
        workspaceId: agent.workspaceId,
        provider: agent.provider,
      });
      return { text: "recorded" };
    },
  });

  // The server context has no SDK handle in 0.20.3; hooks receive one. live.py triggers
  // workspace.create.before once (a "boot" workspace) so the job loop can use the SDK.
  let currentPaseo: any = null;
  const capture = (context: { paseo?: unknown } | undefined) => {
    if (context?.paseo) currentPaseo = context.paseo;
  };
  server.addHook("workspace.create.before", async (_payload, context) => {
    capture(context);
    return undefined;
  });

  server.addHook("agent.open.before", async ({ request }, context) => {
    capture(context);
    if (request.labels?.abpoc_run !== RUN_ID) return;
    const base = {
      agentId: request.agentId,
      reason: request.reason,
      purpose: request.purpose,
      provider: request.provider,
      cwd: request.cwd,
    };
    if (request.purpose !== "interactive") {
      await record("opens.jsonl", { ...base, action: "none" });
      return;
    }
    const mode = request.labels.abpoc_hook;
    if (mode === "deny") {
      await record("opens.jsonl", { ...base, action: "deny" });
      throw new Error("abpoc: denied");
    }
    if (mode === "inject") {
      const meta = request.metadata?.abpoc as { appendNonce?: unknown } | undefined;
      const nonce = meta && typeof meta.appendNonce === "string" ? meta.appendNonce : "";
      const withTools = request.labels.abpoc_tools === "1";
      await record("opens.jsonl", { ...base, action: withTools ? "inject+tools" : "inject" });
      return {
        ...request,
        appendSystemPrompt: [
          ...(request.appendSystemPrompt ?? []),
          `Your append code is ABPOC-APPEND-${nonce}.`,
        ],
        tools: withTools ? [...request.tools, whoami] : request.tools,
      };
    }
    await record("opens.jsonl", { ...base, action: "none" });
    return;
  });

  server.addHook("agent.turn.after", async ({ agent, turnId, outcome }, context) => {
    capture(context);
    if (!isRunAgent(agent.metadata)) return;
    await record("turns.jsonl", { agentId: agent.id, turnId, outcome });
  });

  server.addHook("agent.permission.before", async ({ agent, request }, context) => {
    capture(context);
    if (!isRunAgent(agent.metadata)) return;
    const r = request as any;
    const input = (r && typeof r.input === "object" && r.input) || {};
    const detail = (r && typeof r.detail === "object" && r.detail) || {};
    const pick = (...values: unknown[]) => {
      const v = values.find((x) => typeof x === "string");
      return typeof v === "string" ? v.slice(0, 2000) : null;
    };
    await record("permissions.jsonl", {
      agentId: agent.id,
      phase: "before",
      requestId: typeof r?.id === "string" ? r.id : null,
      summary: JSON.stringify(request).slice(0, 500),
      // The CLI shows no request input (permit ls / inspect); the approver reads these fields.
      request: {
        id: typeof r?.id === "string" ? r.id : null,
        name: pick(r?.name),
        kind: pick(r?.kind),
        description: pick(r?.description),
        command: pick(input.command, detail.command),
        filePath: pick(input.file_path, input.filePath, input.path, detail.filePath),
        cwd: pick(input.cwd, input.workdir, detail.cwd),
      },
    });
  });

  server.addHook("agent.permission.after", async ({ agent, requestId, resolution }, context) => {
    capture(context);
    if (!isRunAgent(agent.metadata)) return;
    await record("permissions.jsonl", {
      agentId: agent.id,
      phase: "after",
      requestId,
      summary: JSON.stringify(resolution).slice(0, 500),
    });
  });

  // File request/response channel: jobs/req -> jobs/res, processed one at a time in name order.
  const workspaces = new Map<string, any>();
  const fail = (message: string, code: string | null = null, outcome: string | null = null) => ({
    ok: false,
    error: { message, code, outcome },
  });
  const sdkError = (e: unknown) => {
    const err = e as { message?: unknown; code?: unknown; outcome?: unknown };
    return fail(
      String(err?.message ?? e),
      typeof err?.code === "string" ? err.code : null,
      typeof err?.outcome === "string" ? err.outcome : null,
    );
  };

  async function handle(op: string, input: any): Promise<unknown> {
    const paseo = currentPaseo;
    if (op === "ping") return { ok: true, data: { pluginId: "abpoc", runId: RUN_ID, sdk: !!paseo } };
    if (!paseo) return fail("no paseo SDK handle yet", "NO_SDK");
    if (op === "open_workspace") {
      if (typeof input?.path !== "string") return fail("path required", "INVALID");
      const ws = await paseo.workspaces.open(input.path);
      workspaces.set(ws.id, ws);
      return { ok: true, data: { workspaceId: ws.id, cwd: ws.directory ?? ws.cwd ?? null } };
    }
    if (op === "create_agent") {
      const ws = workspaces.get(input?.workspaceId);
      if (!ws) return fail(`unknown workspaceId ${input?.workspaceId}`, "INVALID");
      const options: Record<string, unknown> = {
        config: {
          provider: input.provider,
          ...(input.modeId ? { modeId: input.modeId } : {}),
          ...(input.options ? { options: input.options } : {}),
          ...(input.systemPrompt ? { systemPrompt: input.systemPrompt } : {}),
        },
        labels: input.labels ?? {},
        metadata: input.metadata ?? {},
      };
      for (const key of ["idempotencyKey", "agentId", "prompt", "title"]) {
        if (input[key] !== undefined && input[key] !== null) options[key] = input[key];
      }
      const agent = await ws.agents.create(options);
      return { ok: true, data: { agentId: agent.id, workspaceId: agent.workspaceId, cwd: agent.cwd } };
    }
    if (op === "get_agent") {
      if (typeof input?.agentId !== "string") return fail("agentId required", "INVALID");
      const ref = paseo.agents.ref(input.agentId);
      await ref.refresh();
      const cur = ref.current?.() ?? null;
      return {
        ok: true,
        data: {
          agentId: ref.id,
          workspaceId: ref.workspaceId,
          cwd: ref.cwd,
          provider: cur?.provider ?? null,
          metadata: ref.metadata,
          labels: cur?.labels ?? null,
          currentModeId: cur?.currentModeId ?? null,
        },
      };
    }
    return fail(`unknown op ${op}`, "INVALID");
  }

  let busy = false;
  const tick = async () => {
    if (busy) return;
    busy = true;
    try {
      const reqDir = `${jobs}/req`;
      if (!existsSync(reqDir)) return;
      const names = (await readdir(reqDir)).filter((n) => n.endsWith(".json")).sort();
      const name = names[0];
      if (!name) return;
      await mkdir(`${jobs}/res`, { recursive: true });
      await mkdir(`${jobs}/done`, { recursive: true });
      const resPath = `${jobs}/res/${name}`;
      if (!existsSync(resPath)) {
        let result: unknown;
        try {
          const parsed = JSON.parse(await readFile(`${reqDir}/${name}`, "utf8"));
          const op = String(parsed?.op ?? "");
          result = await handle(op, parsed?.input ?? {});
        } catch (e) {
          result = e instanceof SyntaxError ? fail(`bad json: ${e.message}`, "INVALID") : sdkError(e);
        }
        await writeFile(`${resPath}.tmp`, JSON.stringify(result), "utf8");
        await rename(`${resPath}.tmp`, resPath);
      }
      await rename(`${reqDir}/${name}`, `${jobs}/done/${name}`);
    } catch (e) {
      console.error("abpoc job loop:", (e as Error)?.message ?? e);
    } finally {
      busy = false;
    }
  };
  const timer = setInterval(() => void tick(), 500);
  return () => clearInterval(timer);
}
