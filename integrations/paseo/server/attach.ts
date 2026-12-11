// attach 파일 소비(M2-DESIGN §5.4.3, REV2 §R2-B.8 epoch 규칙, §R2-C 만료 정리). agent.open.before에서 부른다.
// manager 토큰은 반환값의 메모리로만 넘긴다(ledger·로그·ack·오류 문장에 넣지 않는다).
import { existsSync, readdirSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import path from "node:path";
import { NONCE } from "../shared/contracts.ts";
import { isTerminal, transition } from "./binding.ts";
import { ledgerPaths, normPath, projectKeyOf, updateLedger } from "./ledger.ts";
import type { AttachInfo, Ledger, Role } from "../shared/contracts.ts";
import type { CoreTarget, EngineClient } from "./engine-client.ts";
import type { GitPort } from "./events.ts";

export const ATTACH_TIMEOUT_MS = 25_000;
const MAX_AGE_MS = 300_000;
const FILE_KEYS = ["coreDir", "createdAt", "epoch", "fence", "managerToken", "nonce", "python", "root", "schema"];
const EXPIRABLE = /^[0-9a-f]{32}\.(json|ack\.json)(\.tmp)?$/;

export interface AttachDeps {
  now(): Date;
  git: Pick<GitPort, "revParse" | "fingerprint">;
  engineFactory(t: CoreTarget): EngineClient;
  isLaunchAllowed(role: Role): boolean;
  rolePrompt(root: string, role: Role): { ok: true; parts: string[] } | { ok: false; message: string };
  hostTools(role: Role): unknown[];
  /** 메모리 등록(원 문서 §5.4.3 6단계). ack 전에 부른다. */
  register(r: AttachResult): void;
  /** 프로젝트 mutex 안에서 fn을 돌린다(REV2 §R2-A.5: attach 경로는 mutex를 잡는다). */
  withMutex<T>(projectKey: string, fn: () => Promise<T>): Promise<T>;
  timeoutMs?: number;
}

export interface AttachResult {
  projectKey: string;
  commonDir: string;
  root: string;
  attach: AttachInfo;
  engine: EngineClient;
  managerToken: string;
}

class Refuse extends Error {}

/** REV2 §R2-C: attach 폴더에서 300초 지난 attach·ack(tmp 포함)만 지운다. 그 밖의 이름은 건드리지 않는다. */
export function cleanExpired(attachDir: string, nowMs: number): void {
  let names: string[] = [];
  try {
    names = readdirSync(attachDir);
  } catch {
    return;
  }
  for (const n of names) {
    if (!EXPIRABLE.test(n)) continue;
    const f = path.join(attachDir, n);
    try {
      if (nowMs - statSync(f).mtimeMs > MAX_AGE_MS) unlinkSync(f);
    } catch {
      // 그 사이 사라졌으면 무시
    }
  }
}

function writeAck(attachDir: string, nonce: string, body: Record<string, unknown>): void {
  const final = path.join(attachDir, `${nonce}.ack.json`);
  const tmp = `${final}.tmp`;
  writeFileSync(tmp, JSON.stringify(body), { encoding: "utf8", flag: "w" });
  renameSync(tmp, final);
}

function validFile(j: unknown, nonce: string): j is Record<string, unknown> {
  if (j === null || typeof j !== "object" || Array.isArray(j)) return false;
  const o = j as Record<string, unknown>;
  const keys = Object.keys(o).sort();
  if (keys.length !== FILE_KEYS.length || keys.some((k, i) => k !== FILE_KEYS[i])) return false;
  const tok = o.managerToken;
  return o.schema === 1 && o.nonce === nonce && Number.isInteger(o.epoch) && (o.epoch as number) >= 1 && o.fence === `paseo:${o.epoch}`
    && typeof tok === "string" && tok.length >= 1 && tok.length <= 256 && !/[\s\x00-\x1f\x7f]/.test(tok)
    && typeof o.python === "string" && typeof o.coreDir === "string" && typeof o.root === "string" && typeof o.createdAt === "string";
}

/** REV2 §R2-B.8: epoch가 바뀐 재attach에서 비종결 binding 처리. */
export function applyEpochChange(l: Ledger, now: Date): void {
  for (const [id, b] of Object.entries(l.dispatches)) {
    if (isTerminal(b.phase)) continue;
    const note = "소유 epoch 바뀜";
    if (b.phase === "RESERVED" || b.phase === "CREATED" || b.phase === "PROMPT_PENDING" || b.phase === "RUNNING") {
      l.dispatches[id] = { ...transition(b, "ATTENTION", note, now), note };
    } else {
      l.dispatches[id] = { ...b, note, updatedAt: now.toISOString() };
    }
  }
}

/**
 * label asterbraid_attach가 있는 open 요청을 처리한다. 성공이면 도구·지침을 붙인 요청을 돌려준다.
 * 거부는 throw(open 실패 = 생성 거부). 파일을 찾은 뒤의 거부는 ack refused를 남긴다.
 */
export async function consumeAttach(deps: AttachDeps, request: any): Promise<any> {
  const nonce = request?.labels?.asterbraid_attach;
  if (typeof nonce !== "string" || !NONCE.test(nonce)) throw new Error("asterbraid: attach 거부");
  let timer: ReturnType<typeof setTimeout> | undefined;
  let expired = false;
  const timeout = new Promise<never>((_, rej) => {
    timer = setTimeout(() => {
      expired = true;
      rej(new Refuse("시간 초과"));
    }, deps.timeoutMs ?? ATTACH_TIMEOUT_MS);
  });
  let ackDir: string | null = null;
  let acked = false;
  try {
    return await Promise.race([timeout, run()]);
  } catch (e) {
    if (ackDir && !acked) {
      const msg = e instanceof Refuse ? e.message : "attach 처리 실패";
      try {
        writeAck(ackDir, nonce, { status: "refused", managerAgentId: null, message: msg });
      } catch {
        // ack를 못 써도 open은 거부한다
      }
    }
    if (e instanceof Refuse) throw new Error(`asterbraid: attach 거부: ${e.message}`);
    throw e instanceof Error && e.message.startsWith("asterbraid:") ? e : new Error("asterbraid: attach 거부");
  } finally {
    clearTimeout(timer);
  }

  async function run(): Promise<any> {
    const cwd = String(request.cwd ?? "");
    const top = await deps.git.revParse(cwd, ["--show-toplevel"]);
    const common = await deps.git.revParse(cwd, ["--path-format=absolute", "--git-common-dir"]);
    const gitDir = await deps.git.revParse(cwd, ["--path-format=absolute", "--git-dir"]);
    if (!top || !common || !gitDir) throw new Error("asterbraid: attach 거부(git 저장소 아님)");
    if (normPath(gitDir) !== normPath(common) || normPath(path.dirname(common)) !== normPath(top)) {
      throw new Error("asterbraid: attach 거부(메인 체크아웃이 아니다)");
    }
    const { attachDir } = ledgerPaths(common);
    const file = path.join(attachDir, `${nonce}.json`);
    if (!existsSync(file)) throw new Error("asterbraid: attach 거부(attach 파일 없음)");
    ackDir = attachDir;
    let raw: string;
    try {
      raw = readFileSync(file, "utf8");
    } finally {
      try {
        unlinkSync(file);
      } catch {
        throw new Refuse("attach 파일을 지우지 못했다");
      }
    }
    cleanExpired(attachDir, deps.now().getTime());
    let j: unknown;
    try {
      j = JSON.parse(raw);
    } catch {
      throw new Refuse("attach 파일 형식");
    }
    raw = "";
    if (!validFile(j, nonce)) throw new Refuse("attach 파일 형식");
    const created = Date.parse(j.createdAt as string);
    const age = deps.now().getTime() - created;
    if (!Number.isFinite(created) || age > MAX_AGE_MS || age < -MAX_AGE_MS) throw new Refuse("attach 파일이 만료됐다");
    const root = j.root as string;
    if (normPath(root) !== normPath(top)) throw new Refuse("attach 파일의 root가 다르다");
    if (normPath(j.coreDir as string) !== normPath(path.join(top, ".claude", "hooks"))) throw new Refuse("coreDir가 다르다");
    const python = j.python as string;
    if (!path.isAbsolute(python) || !existsSync(python)) throw new Refuse("python 경로가 없다");
    const epoch = j.epoch as number;
    const fence = j.fence as string;
    const managerToken = j.managerToken as string;
    const projectKey = projectKeyOf(common);
    return deps.withMutex(projectKey, async () => {
      const engine = deps.engineFactory({ root, coreDir: j.coreDir as string, python, fence });
      const os = await engine.ownerStatus();
      const oj = (os.json ?? {}) as Record<string, unknown>;
      if (os.code !== "OK" || oj.kind !== "paseo" || oj.fence !== fence || oj.epoch !== epoch) throw new Refuse("Core 실행 소유자가 이 attach와 다르다");
      const fp = await deps.git.fingerprint(root);
      if (fp.worktreeEntries > 0 || (fp.keys["config.worktree"] ?? "-") !== "-") {
        throw new Refuse("UNSAFE_GIT: 메인 체크아웃에 worktree 범위 실행 설정");
      }
      if (!deps.isLaunchAllowed("manager")) throw new Refuse("manager 역할 실행이 지원으로 확인되지 않았다");
      const prompt = deps.rolePrompt(root, "manager");
      if (!prompt.ok) throw new Refuse("역할 지침 없음");
      if (expired) throw new Refuse("시간 초과");
      const now = deps.now();
      const info: AttachInfo = {
        epoch, fence, attachedAt: now.toISOString(), managerAgentId: String(request.agentId), root, commonDir: common,
        coreDir: j.coreDir as string, python, gitBaseline: fp.sharedSha256,
      };
      updateLedger(common, projectKey, (l) => {
        const prev = l.attach;
        if (prev && prev.managerAgentId !== info.managerAgentId) l.retiredManagers.push(prev.managerAgentId);
        if (prev && prev.epoch !== epoch) applyEpochChange(l, now);
        l.attach = info;
      });
      deps.register({ projectKey, commonDir: common, root, attach: info, engine, managerToken });
      writeAck(attachDir, nonce, { status: "ok", managerAgentId: info.managerAgentId });
      acked = true;
      return {
        ...request,
        tools: [...(Array.isArray(request.tools) ? request.tools : []), ...deps.hostTools("manager")],
        appendSystemPrompt: [...(Array.isArray(request.appendSystemPrompt) ? request.appendSystemPrompt : []), ...prompt.parts],
      };
    });
  }
}
