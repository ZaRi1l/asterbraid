// asterbraid-dashboard: sched.py가 쓴 읽기 전용 스냅샷과 이 세션에서 관측한 에이전트 이벤트를 보여 준다.
// 원칙: 관찰 Hook은 next(e)의 결과를 그대로 돌려준다. 작업 상태는 사용자가 직접 누르거나 입력한 행동만
// sched.py 명령(argv, 셸 없음)으로 바꾼다. 렌더링 중에는 파일·프로세스를 건드리지 않는다.
import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Activity, Decision, DecisionMode, DocView, ModelEdit, Palette, Run, SnapMeta, Snapshot, Tab, TaskTokens, Usage, View } from '../types'
import * as C from './core'
import * as M from './model-policy'
import { asLanguage, translator } from './i18n'
import type { Language } from './i18n'

const PANE = 'asterbraid'
const TITLE = 'AsterBraid'

// 저장한 값의 모양을 바꾸면 shape 태그를 올린다. 예전 모양은 초기값으로 읽힌다.
const snapA = atom({ plugin: 'asterbraid-dashboard', key: 'snap' } as const, null as Snapshot | null, { shape: 'snap-1' })
const metaA = atom({ plugin: 'asterbraid-dashboard', key: 'meta' } as const, C.EMPTY_META, { shape: 'meta-2' })
const runsA = atom({ plugin: 'asterbraid-dashboard', key: 'runs' } as const, [] as Run[], { shape: 'runs-3' })
const activityA = atom({ plugin: 'asterbraid-dashboard', key: 'activity' } as const, [] as Activity[], { shape: 'activity-1' })
const viewA = atom({ plugin: 'asterbraid-dashboard', key: 'view' } as const, C.DEFAULT_VIEW, { shape: 'view-4' })
const usageA = atom({ plugin: 'asterbraid-dashboard', key: 'usage' } as const, { costUsd: null, contextPct: null } as Usage, { shape: 'usage-1' })
const docA = atom({ plugin: 'asterbraid-dashboard', key: 'doc' } as const, null as DocView | null, { shape: 'doc-1' })
const EMPTY_MODEL_EDIT: ModelEdit = { root: '', draft: null, baseline: null, phase: 'idle', message: '' }
const modelEditA = atom({ plugin: 'asterbraid-dashboard', key: 'modelEdit' } as const, EMPTY_MODEL_EDIT, { shape: 'model-edit-1' })
const DOC_LINES = 60

// 팔레트는 core의 표 한 곳에서 정한다(색·바탕·뺀 테마 처리)
const { PALETTES, toneColor, toneDim, paletteBackground } = C

export const DECISION_MODES: readonly DecisionMode[] = ['direct', 'away', 'all'] as const
export const isDecisionMode = (m: unknown): m is DecisionMode => typeof m === 'string' && (DECISION_MODES as readonly string[]).includes(m)
export const DECISION_LABEL: Record<DecisionMode, string> = { direct: '직접 결정', away: '자리 비움', all: '전부 위임' }
export const DECISION_HELP: Record<DecisionMode, string> = {
  direct: '미리보기 승인과 사용자 결정을 직접 정한다.',
  away: '화면·방향은 추천안으로 진행한다. 의존성·호환 깨짐·환경·데이터는 기다린다.',
  all: '유효한 추천안이 있는 결정과 최신 미리보기 승인을 위임한다. 원래 안전 게이트는 유지한다.',
}

export const normalizeView = (v: unknown): View => {
  const raw = C.normalizeView(v)
  const x = (v && typeof v === 'object' ? v : {}) as Partial<View>
  const pendingDecisionMode = isDecisionMode(x.pendingDecisionMode) ? x.pendingDecisionMode : null
  return { ...raw, pendingDecisionMode }
}

// 모듈 변수는 리로드 때 사라진다. 다시 계산할 수 있는 것만 둔다.
let cfg: C.Config = C.parseConfig({})
let sysname = ''
let polling = false
const inflight = new Set<string>() // 실행 중인 상태 변경. 같은 버튼을 연달아 눌러도 한 번만 보낸다
let pollSince = 0 // 읽기가 걸려 끝나지 않으면 이 시각부터 30초 뒤 다시 허용한다
let tick = 0
let timer: { cancel: () => void } | null = null
type ApprovalBatch = { root: string; first: number; due: number; tasks: Map<string, number> }
let approvals: ApprovalBatch | null = null
let approvalTimer: { cancel: () => void } | null = null
let checkingApprovals = false
let recheckApprovals = false
let rateSec: number | null = null // Pane에서 고른 갱신 간격(초). 리로드 뒤에는 $.store에서 다시 읽는다
const RATE_KEY = 'refreshSeconds'
const LANGUAGE_KEY = 'uiLanguage'
const languageOf = async ($: EngineInterface): Promise<Language> => asLanguage(await $.store.get(LANGUAGE_KEY).catch(() => null)) ?? cfg.uiLanguage
const promptLanguageOf = async ($: EngineInterface, root: string | null): Promise<Language> => {
  if (!root) return 'ko'
  const text = await $.fs.read(`${root}/.claude/asterbraid.md`).catch(() => '')
  return text.split(/\r?\n/, 1)[0]?.trim() === '# AsterBraid harness rules' ? 'en' : 'ko'
}
const refreshMs = () => (rateSec ?? cfg.refreshMs / 1000) * 1000
const pendingTools = new Map<string, C.ToolBatch>() // 도구 호출마다 상태를 쓰지 않고 틱마다 모아 쓴다
const warned = new Set<string>() // 이미 알린 경고. 사라지면 지워 다시 생기면 또 알린다
const pendingActivity: Activity[] = []

const caseless = () => sysname === 'Windows_NT'

const log = (level: Activity['level'], source: Activity['source'], task: string | null, text: string, at: number) =>
  pendingActivity.push({ atMs: at, level, source, task, text: C.redact(C.stripControl(text)) })

async function flush($: EngineInterface) {
  if (pendingTools.size) {
    const batch = new Map(pendingTools)
    pendingTools.clear()
    await update($, runsA, list =>
      C.listOf<Run>(list).map(r => {
        const b = batch.get(r.agentId)
        return b ? C.applyBatch(r, b) : r
      }),
    )
  }
  if (pendingActivity.length) {
    const items = pendingActivity.splice(0)
    await update($, activityA, list => C.pushActivity(C.listOf<Activity>(list), items, cfg.maxEvents))
  }
}

/** git 없이 파일만으로 공통 git 폴더를 찾는다: 위로 올라가며 `.git` 폴더, 또는 worktree의 `.git` 파일 → commondir. */
async function commonDirFromFiles($: EngineInterface, start: string): Promise<string | null> {
  let next: string | null = C.joinPath(start, '.')
  for (let i = 0; next && i < 64; i++) {
    const dir: string = next
    next = C.parentDir(dir)
    const dotgit = `${dir === '/' || dir.endsWith('/') ? dir : `${dir}/`}.git`
    const st = await $.fs.stat(dotgit).catch(() => null)
    if (!st) continue
    if (st.kind === 'dir') return C.joinPath(dotgit, '.')
    const gitdir = C.gitdirOf(await $.fs.read(dotgit).catch(() => ''), dir)
    if (!gitdir) return null
    const common = (await $.fs.read(`${gitdir}/commondir`).catch(() => '')).trim()
    return common ? C.joinPath(gitdir, common) : gitdir
  }
  return null
}

/** 저장소의 공통 git 폴더를 찾는다. sched.py의 main_root()와 같은 규칙이다. git 실행이 안 되면 파일로 찾는다. */
async function discover($: EngineInterface, cwd?: string) {
  const trUi = translator(await languageOf($))
  const at = cwd ?? (await $.session.cwd().catch(() => '.'))
  let why = ''
  const r = await $.process
    .run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], { cwd: at, timeoutMs: 10_000 })
    .catch(err => {
      why = trUi`git 실행 실패: ${err instanceof Error ? err.message : String(err)}`
      return null
    })
  if (r && r.exitCode !== 0) why = trUi`git rev-parse 실패: ${C.fit(r.stderr.trim(), 120)}`
  const common = (r && r.exitCode === 0 ? r.stdout.trim() : '') || (await commonDirFromFiles($, at)) || ''
  if (!common) {
    const error = trUi`git 저장소를 찾지 못했다(${at}). ${why || trUi(".git이 없다")}. 저장소 루트에서 세션을 연다`
    await update($, metaA, m => ({ ...C.EMPTY_META, ...m, root: null, stateDir: null, error }))
    return
  }
  const c = C.joinPath(common, '.')
  const root = C.parentDir(c) ?? c
  await update($, metaA, m => ({ ...C.EMPTY_META, ...m, root, stateDir: `${c}/claude-auto`, error: null }))
}

/** 스냅샷 파일이 바뀌었을 때만 읽는다. 읽기에 실패하면 이전 스냅샷을 두고 stale로 표시한다(작업 상태로 바꾸지 않는다). */
async function poll($: EngineInterface, force = false) {
  const now = await $.clock.now()
  if (polling && now - pollSince < 30_000) return
  polling = true
  pollSince = now
  try {
    const m = await read($, metaA)
    if (!m.stateDir) return
    await update($, metaA, x => ({ ...x, checkedMs: now })) // 바뀐 것이 없어도 확인했다는 표시(화면의 실시간 표시가 돈다)
    const file = `${m.stateDir}/dashboard.json`
    const [st, errSt] = await Promise.all([
      $.fs.stat(file).catch(() => null),
      $.fs.stat(`${m.stateDir}/dashboard.error.json`).catch(() => null),
    ])
    const had = (await read($, snapA)) !== null
    if (!st) {
      const trUi = translator(await languageOf($))
      await update($, metaA, x => ({ ...x, readAtMs: now, error: trUi("아직 시작 전이다. manager가 시작 준비를 하면 자동으로 보인다(바로 보려면 /asterbraid refresh)"), stale: had }))
      return
    }
    const errText = errSt && errSt.mtimeMs >= st.mtimeMs ? await $.fs.read(`${m.stateDir}/dashboard.error.json`).catch(() => '') : ''
    if (!force && st.mtimeMs === m.mtimeMs && !errText) return
    const language = await languageOf($)
    const trUi = translator(language)
    const P = C.presentation(language)
    const parsed = P.parseSnapshot(await $.fs.read(file))
    if ('error' in parsed) {
      if (m.error !== parsed.error) log('error', 'mod', null, parsed.error, now)
      await update($, metaA, x => ({ ...x, readAtMs: now, mtimeMs: st.mtimeMs, error: parsed.error, stale: had }))
      return
    }
    const before = await read($, snapA)
    await update($, snapA, () => parsed.snap)
    const staleErr = errText ? trUi`스냅샷 갱신 실패: ${C.fit(errText, 120)}` : null
    await update($, metaA, x => ({ ...x, readAtMs: now, mtimeMs: st.mtimeMs, error: staleErr, stale: staleErr !== null }))
    for (const c of P.changes(before, parsed.snap)) {
      log('warn', 'mod', null, c, now)
      if (cfg.notify) $.ui.toast(`AsterBraid: ${c}`)
    }
    await showStatus($)
  } catch (err) {
    const now = await $.clock.now()
    const trUi = translator(await languageOf($))
    const text = trUi`스냅샷 읽기 실패: ${err instanceof Error ? err.message : String(err)}`
    log('error', 'mod', null, text, now)
    await update($, metaA, x => ({ ...x, readAtMs: now, error: text, stale: true }))
  } finally {
    polling = false
  }
}

async function showStatus($: EngineInterface) {
  if (!cfg.statusLine) return
  const [snap, meta, runs, now] = await Promise.all([read($, snapA), read($, metaA), read($, runsA), $.clock.now()])
  const P = C.presentation(await languageOf($))
  $.ui.status(P.statusText(snap, meta, runs, P.anomalies(snap, runs, now, cfg.stallMs)))
}

/** 새로 생긴 경고만 알린다. tellManager를 켰을 때만 manager가 읽는 메모로 덧붙인다(기본은 화면·토스트만). */
async function checkAnomalies($: EngineInterface) {
  const [snap, runs, now] = await Promise.all([read($, snapA), read($, runsA), $.clock.now()])
  const language = await languageOf($)
  const trUi = translator(language)
  const warns = C.presentation(language).anomalies(snap, runs, now, cfg.stallMs)
  const keys = new Set(warns.map(C.anomalyKey))
  for (const k of [...warned]) if (!keys.has(k)) warned.delete(k)
  const fresh = warns.filter(w => !warned.has(C.anomalyKey(w)))
  for (const w of fresh) {
    warned.add(C.anomalyKey(w))
    log('warn', 'mod', w.task, trUi`경고: ${w.text}`, now)
    if (cfg.notify) $.ui.toast(`AsterBraid ⚠ ${w.text}`)
  }
  if (fresh.length && cfg.tellManager) {
    const language = await promptLanguageOf($, (await read($, metaA)).root)
    const trPrompt = translator(language)
    const freshKeys = new Set(fresh.map(C.anomalyKey))
    const messages = C.presentation(language).anomalies(snap, runs, now, cfg.stallMs).filter(w => freshKeys.has(C.anomalyKey(w)))
    const text = trPrompt`[asterbraid-dashboard 관측 경고] ${messages.map(w => w.text).join(' / ')}. 원인을 확인하고 필요하면 sched recover·재배정·사용자 보고를 판단한다.`
    await $.session.append({ message: { type: 'user', content: [{ type: 'text', text }] } }).catch(() => undefined)
  }
}

/** 관측 값(에이전트 토큰·상태, 세션 비용·컨텍스트)을 Claude Code에서 읽는다. 추정하지 않는다. */
async function observe($: EngineInterface) {
  const runs = await read($, runsA)
  if (runs.some(r => r.status === 'running' || r.status === 'idle')) {
    const agents = await $.agent.list().catch(() => null) // 목록을 못 읽으면 바꾸지 않는다(모두 끝난 것으로 오해하지 않게)
    const now = await $.clock.now()
    if (agents) await update($, runsA, list => C.applyAgentList(C.listOf<Run>(list), agents, now))
    // turn.complete를 놓친 실행은 스케줄러 기록(완료 작업·검토 판정)으로만 정리한다
    const snap = await read($, snapA)
    await update($, runsA, list => C.settleBySnapshot(C.listOf<Run>(list), snap, now))
  }
  // 작업별 토큰은 세션을 다시 열어도 남게 $.store에 둔다
  const root = (await read($, metaA)).root
  const runsNow = C.listOf<Run>(await read($, runsA))
  if (root && runsNow.some(r => r.task)) {
    const key = `tok:${root}`
    const stored = ((await $.store.get(key).catch(() => null)) ?? {}) as TaskTokens
    const merged = C.mergeTaskTokens(stored, runsNow)
    if (JSON.stringify(merged) !== JSON.stringify(stored)) await $.store.set(key, merged).catch(() => undefined)
  }
  const u = await $.session.usage().catch(() => null)
  if (u) await update($, usageA, () => ({ costUsd: u.cost?.usd ?? null, contextPct: u.context.percent ?? null }))
}

/**
 * 갱신 타이머를 켠다. 파일을 고치면 Mod가 다시 불러와지고(리로드) 그때 타이머가 멈춘다.
 * 세션 시작이 다시 오지 않아도 되살아나게 자주 오는 Hook(도구 호출, 에이전트, 명령, 그리기)에서 부른다.
 */
function ensureTimer($: EngineInterface) {
  if (timer) return
  timer = $.clock.every(refreshMs(), () => void onTick($).catch(() => undefined))
  if (rateSec === null) {
    void $.store.get(RATE_KEY).then(v => {
      if (typeof v === 'number' && (C.RATES as readonly number[]).includes(v) && v * 1000 !== refreshMs()) void setRate($, v)
    }).catch(() => undefined)
  }
  if (!sysname) void $.session.machine().then(m => { sysname = m?.sysname ?? sysname }).catch(() => undefined)
}

async function setRate($: EngineInterface, seconds: number) {
  const trUi = translator(await languageOf($))
  rateSec = seconds
  await $.store.set(RATE_KEY, seconds)
  timer?.cancel()
  timer = null
  ensureTimer($)
  return trUi`화면 갱신 ${seconds}초`
}

async function onTick($: EngineInterface) {
  tick += 1
  await flush($)
  // 시작할 때 저장소가 없었으면(manager가 git init하기 전) 몇 틱마다 다시 찾는다
  if (!(await read($, metaA)).root && tick % 5 === 0) await discover($)
  await poll($)
  if (tick % 3 === 0) {
    await observe($)
    await checkAnomalies($)
    await showStatus($)
  }
}

/** 프로젝트 안의 sched.py만 argv로 실행한다. 사용자 입력은 인수 하나하나로만 들어간다. */
async function runSched($: EngineInterface, args: string[], expectedRoot?: string): Promise<{ ok: boolean; text: string }> {
  const trUi = translator(await languageOf($))
  const m = await read($, metaA)
  if (!m.root || (expectedRoot && m.root !== expectedRoot)) return { ok: false, text: m.error ?? trUi("프로젝트가 바뀌었거나 찾지 못했다") }
  const [script, root] = await Promise.all([
    $.fs.stat(`${m.root}/.claude/hooks/sched.py`, { resolve: true }).catch(() => null),
    $.fs.stat(m.root, { resolve: true }).catch(() => null),
  ])
  if (!script?.realPath || !root?.realPath || script.kind !== 'file' || !C.isInside(script.realPath, root.realPath, caseless())) {
    return { ok: false, text: trUi("sched.py를 프로젝트 안(.claude/hooks/)에서 찾지 못했다") }
  }
  const r = await $.process
    .run([...C.launcherArgv(cfg.launcher), script.realPath, ...args], { cwd: root.realPath, timeoutMs: 60_000 })
    .catch(err => ({ exitCode: -1, stdout: '', stderr: err instanceof Error ? err.message : String(err) }))
  const text = (r.exitCode === 0 ? r.stdout : r.stderr || r.stdout).trim()
  await poll($, true)
  return { ok: r.exitCode === 0, text: C.fit(C.redact(text), 600) }
}

function clearApprovals() {
  approvalTimer?.cancel()
  approvalTimer = null
  approvals = null
}

function recordApproval($: EngineInterface, root: string, task: string, version: number, now: number) {
  if (approvals?.root !== root) approvals = { root, first: now, due: now, tasks: new Map() }
  approvals.tasks.set(task, version)
  approvals.due = Math.min(approvals.first + 30_000, now + 15_000)
  approvalTimer?.cancel()
  approvalTimer = $.clock.after(Math.max(0, approvals.due - now), () => {
    approvalTimer = null
    void tryNotifyApprovals($)
  })
}

async function tryNotifyApprovals($: EngineInterface) {
  const batch = approvals
  if (!batch || approvalTimer) return
  if (checkingApprovals) { recheckApprovals = true; return }
  checkingApprovals = true
  recheckApprovals = false
  const dueAtStart = batch.due
  try {
    const session = await $.session.info()
    if (approvals !== batch || approvalTimer) return
    if (session.agentType !== 'manager' || (await read($, metaA)).root !== batch.root) { clearApprovals(); return }
    if (session.state?.status !== 'idle') return
    const rev = batch.due
    const refreshed = await runSched($, ['snapshot'], batch.root)
    const meta = await read($, metaA)
    const parsed = refreshed.ok && meta.root === batch.root && meta.stateDir
      ? C.parseSnapshot(await $.fs.read(`${meta.stateDir}/dashboard.json`)) : null
    const trPrompt = translator(await promptLanguageOf($, batch.root))
    const latest = await $.session.info()
    if (approvals !== batch || approvalTimer || batch.due !== rev) return
    if (latest.state?.status !== 'idle') return
    clearApprovals()
    if (!parsed || 'error' in parsed || latest.agentType !== 'manager') return
    const root = parsed.snap.project.root
    if (!C.isInside(root, batch.root, caseless()) || !C.isInside(batch.root, root, caseless())) return
    const ready = parsed.snap.tasks.filter(t => t.pool === 'implement' && t.runnable
      && batch.tasks.has(t.id) && t.preview.approved === batch.tasks.get(t.id))
    if (ready.length) await $.prompt.submit({ text: trPrompt`AsterBraid 미리보기 승인: ${ready.map(t => `${t.id} v${t.preview.approved}`).join(', ')}. sched에서 다음 배정을 확인해 주세요.` })
  } catch {
    if (approvals === batch) clearApprovals()
  } finally {
    checkingApprovals = false
    if (approvals && !approvalTimer) {
      if (recheckApprovals || approvals !== batch || approvals.due !== dueAtStart) void tryNotifyApprovals($)
      else {
        // session.state는 Claude Code 2.1.331의 Hook 이벤트가 아니다. 대기 중인 승인만 다시 확인한다.
        approvalTimer = $.clock.after(2_000, () => {
          approvalTimer = null
          void tryNotifyApprovals($)
        })
      }
    }
  }
}

/** 사용자가 고른 상태 변경 하나. 읽기 전용 설정이면 거부한다. */
async function act($: EngineInterface, a: C.Action | { kind: 'decisionMode'; mode: DecisionMode }): Promise<string> {
  const trUi = translator(await languageOf($))
  if (!cfg.allowActions) return trUi("읽기 전용 설정(allowActions=false)이다. manager에게 말하거나 CLI로 실행한다")
  const built = a.kind === 'decisionMode'
    ? { args: ['decision-policy', a.mode] }
    : C.presentation(await languageOf($)).schedArgs(a, await read($, snapA))
  if ('error' in built) return built.error
  const key = built.args.join('\u0000')
  if (inflight.has(key)) return trUi("같은 요청을 처리하는 중이다")
  inflight.add(key)
  const root = a.kind === 'approve' ? (await read($, metaA)).root : null
  const r = await runSched($, built.args).finally(() => inflight.delete(key))
  const now = await $.clock.now()
  if (r.ok && root && a.kind === 'approve' && a.version !== null) recordApproval($, root, a.task, a.version, now)
  const label = `sched ${built.args.slice(0, 3).join(' ')}`
  log(r.ok ? 'info' : 'error', 'mod', 'task' in a ? a.task : null, `${label}: ${r.ok ? trUi("완료") : C.fit(r.text, 120)}`, now)
  await update($, viewA, v => ({
    ...normalizeView(v),
    ...(a.kind === 'decisionMode' && r.ok ? { pendingDecisionMode: null } : {}),
    lastAction: `${r.ok ? '✓' : '✗'} ${label}${r.ok ? '' : `: ${C.fit(r.text, 80)}`}`,
  }))
  await flush($)
  return r.ok ? trUi`${label} 완료` : trUi`${label} 거부: ${r.text}`
}

async function openPreview($: EngineInterface, task: string | null, version: number | null): Promise<string> {
  const trUi = translator(await languageOf($))
  if (!task) {
    const r = await runSched($, ['dashboard']) // 읽기 전용 HTML을 새로 만든다. 작업 상태는 바꾸지 않는다
    if (!r.ok) return trUi`대시보드를 만들지 못했다: ${r.text}`
  }
  const m = await read($, metaA)
  const target = C.presentation(await languageOf($)).previewTarget(await read($, snapA), task, version)
  if ('error' in target) return target.error
  return openManagedHtml($, target.file, `${m.stateDir}/previews`, target.label)
}

const comparisonHref = (d: Decision): string | undefined => {
  const href = d.comparison?.href
  return d.kind === 'ui' && typeof href === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(d.id)
    && /^decision-comparisons\/[A-Za-z0-9_.-]+-[a-f0-9]{64}\.html$/.test(href)
    && href.slice('decision-comparisons/'.length, -70) === d.id ? href : undefined
}

async function openComparison($: EngineInterface, id: string) {
  const trUi = translator(await languageOf($))
  const m = await read($, metaA)
  const d = (await read($, snapA))?.decisions.find(x => x.id === id && x.state === 'OPEN')
  const href = d && comparisonHref(d)
  if (!m.stateDir || !href) return trUi("등록된 비교 화면이 없다")
  const r = await runSched($, ['dashboard', '--comparison', id], m.root ?? undefined)
  if (!r.ok) return trUi`비교 화면을 열지 못했다: ${r.text}`
  const base = `${m.stateDir}/previews`
  return openManagedHtml($, `${base}/comparison-view-${id}.html`, base, trUi("비교 화면"), m.stateDir)
}

async function openManagedHtml($: EngineInterface, target: string, folder: string, label: string, stateDir?: string): Promise<string> {
  const trUi = translator(await languageOf($))
  const [file, dir, state] = await Promise.all([
    $.fs.stat(target, { resolve: true }).catch(() => null),
    $.fs.stat(folder, { resolve: true }).catch(() => null),
    stateDir ? $.fs.stat(stateDir, { resolve: true }).catch(() => null) : null,
  ])
  if (stateDir && (!state?.realPath || !dir?.realPath || dir.isLink || file?.isLink
    || !C.isInside(dir.realPath, state.realPath, caseless()))) return trUi("관리 폴더 밖의 비교 화면은 열지 않는다")
  if (!file?.realPath || file.kind !== 'file' || !dir?.realPath || !C.isInside(file.realPath, dir.realPath, caseless()) || !C.isPreviewFile(file.realPath)) {
    return trUi`등록된 미리보기 폴더 밖의 파일이라 열지 않는다: ${target}`
  }
  const candidates = C.openerArgv(sysname, file.realPath)
  if (!candidates) return trUi`이 환경에서는 브라우저를 열 수 없다. 직접 연다: ${file.realPath}`
  let why = ''
  for (const argv of candidates) {
    const r = await $.process.run(argv, { timeoutMs: 15_000 }).catch(err => {
      why = trUi`${argv[0]} 실행 실패: ${err instanceof Error ? err.message : String(err)}`
      return null
    })
    if (!r) continue
    // explorer.exe는 성공해도 1을 돌려준다. 실행조차 못 했을 때만 실패로 본다
    if (r.exitCode !== 0 && sysname !== 'Windows_NT') {
      why = trUi`${argv[0]} 종료 코드 ${r.exitCode}`
      continue
    }
    return trUi`기본 브라우저로 열었다(${label}): ${file.realPath}`
  }
  return trUi`브라우저를 열지 못했다(${why}). 직접 연다: ${file.realPath}`
}

/** 저장소를 다시 찾고 sched.py로 스냅샷을 새로 만든다. 작업 상태는 바꾸지 않는다. */
async function refreshNow($: EngineInterface) {
  const trUi = translator(await languageOf($))
  await discover($)
  const r = await runSched($, ['snapshot'])
  return r.ok ? trUi("스냅샷을 다시 만들고 읽었다") : trUi`스냅샷을 만들지 못했다: ${r.text}`
}

const paletteOf = (v: View): Palette => v.palette ?? cfg.palette

async function openPane($: EngineInterface) {
  const pal = paletteOf(normalizeView(await read($, viewA)))
  const backgroundColor = paletteBackground(pal)
  return $.ui.open({ id: PANE, title: TITLE, columns: cfg.paneColumns, rows: 12, ...(backgroundColor ? { backgroundColor } : {}) })
}

/** 작업의 설계·조사 문서를 Pane 안에서 읽는다(docs/asterbraid/ 안의 .md만, 링크로 밖을 가리키면 열지 않는다). 상태는 바꾸지 않는다. */
async function openDoc($: EngineInterface, task: string, rel: string) {
  const trUi = translator(await languageOf($))
  const root = (await read($, metaA)).root
  const full = root ? C.docPath(root, rel) : null
  const set = (d: DocView) => update($, docA, () => d)
  if (!root || !full) return set({ task, path: rel, lines: [], error: trUi`docs/asterbraid 밖이거나 .md가 아니라 열지 않는다: ${rel}` })
  const [file, dir] = await Promise.all([
    $.fs.stat(full, { resolve: true }).catch(() => null),
    $.fs.stat(C.joinPath(root, 'docs/asterbraid'), { resolve: true }).catch(() => null),
  ])
  if (!file?.realPath || !dir?.realPath || !C.isInside(file.realPath, dir.realPath, caseless())) {
    return set({ task, path: rel, lines: [], error: trUi`문서를 찾지 못했거나 docs/asterbraid 밖을 가리킨다: ${rel}` })
  }
  const text = await $.fs.read(file.realPath).catch(() => null)
  if (text === null) return set({ task, path: rel, lines: [], error: trUi`읽지 못했다: ${rel}` })
  const all = text.split("\n").map(line => C.stripControl(line.replace(/\r/g, '').replace(/\t/g, '  ')))
  return set({ task, path: rel, lines: all.slice(0, DOC_LINES), more: Math.max(0, all.length - DOC_LINES), error: null })
}

// effort는 표시만 한다(Claude Code 적용 미확인, M.CLAUDE_EFFORT_SUPPORT). model_config.py를 부르지 않는다.
async function readEfforts($: EngineInterface, root: string): Promise<M.Efforts> {
  return M.effortsFromAgentFiles(await Promise.all(M.ROLES.map(role => $.fs.read(`${root}/.claude/agents/${M.fileName(role)}`))))
}

async function readModels($: EngineInterface, root: string, language: Language = 'ko'): Promise<M.Policy> {
  return M.fromAgentFiles(await Promise.all(M.ROLES.map(role => $.fs.read(`${root}/.claude/agents/${M.fileName(role)}`))), language)
}

async function editModels($: EngineInterface, root: string, saved: M.Models, edit: (draft: M.Models) => M.Models) {
  if (!cfg.allowActions || (await read($, metaA)).root !== root) return
  await update($, modelEditA, (old): ModelEdit => {
    const current = old.root === root ? old : EMPTY_MODEL_EDIT
    if (current.phase === 'saving') return current
    const baseline = current.baseline ?? saved
    const draft = edit(current.draft ?? saved)
    return { root, baseline: M.sameModels(draft, saved) ? null : baseline, draft: M.sameModels(draft, saved) ? null : draft, phase: 'idle', message: '' }
  })
}

async function discardModels($: EngineInterface, root: string) {
  if (!cfg.allowActions) return
  await update($, modelEditA, (old): ModelEdit => old.root === root && old.phase !== 'saving' ? { ...EMPTY_MODEL_EDIT, root } : old)
}

async function saveModels($: EngineInterface, root: string): Promise<void> {
  const language = await languageOf($)
  const trUi = translator(language)
  if (!cfg.allowActions) return
  const lock = `models:${root}`
  if (inflight.has(lock)) return
  inflight.add(lock)
  try {
    const edit = await read($, modelEditA)
    if (edit.root !== root || !edit.draft || !edit.baseline) return
    const draft = edit.draft
    if (!M.validModels(draft)) throw new Error(trUi("지원하지 않는 역할 또는 모델"))
    if ((await read($, metaA)).root !== root) throw new Error(trUi("프로젝트가 바뀌었다"))
    await update($, modelEditA, (old): ModelEdit => ({ ...old, phase: 'saving', message: 'MD 파일에 적용 중…' }))
    const [script, base] = await Promise.all([
      $.fs.stat(`${root}/.claude/hooks/model_config.py`, { resolve: true }),
      $.fs.stat(root, { resolve: true }),
    ])
    if (!script?.realPath || !base?.realPath || script.kind !== 'file' || !C.isInside(script.realPath, base.realPath, caseless())) throw new Error(trUi("model_config.py를 프로젝트에서 찾지 못했다. update를 확인한다"))
    const r = await $.process.run([...C.launcherArgv(cfg.launcher), script.realPath, 'apply', JSON.stringify(draft), '--expected', JSON.stringify(edit.baseline)], { cwd: base.realPath, timeoutMs: 60_000 })
    if (r.exitCode !== 0) throw new Error(C.fit(C.redact((r.stderr || r.stdout || (trUi("Python 실행 실패: ") + r.exitCode)).trim()), 800))
    const reported: unknown = JSON.parse(r.stdout)
    if (!M.validModels(reported) || !M.sameModels(reported, draft)) throw new Error(trUi("Python 응답이 요청한 모델과 다르다. MD 파일을 확인한다"))
    const actual = await readModels($, root, language)
    if (!M.sameModels(actual.models, draft)) throw new Error(trUi("MD 파일 재확인 실패: 변경값이 파일과 일치하지 않는다. 선택 취소 후 다시 읽는다"))
    await update($, modelEditA, (old): ModelEdit => old.root === root ? { ...EMPTY_MODEL_EDIT, root, phase: 'saved', message: '적용 완료 · MD 파일 재확인 성공' } : old)
  } catch (err) {
    const message = C.fit(C.redact(C.stripControl(err instanceof Error ? err.message : String(err))), 800)
    await update($, modelEditA, (old): ModelEdit => old.root === root ? { ...old, phase: 'error', message: trUi("적용 실패: ") + message } : old)
  } finally {
    inflight.delete(lock)
  }
}

function setView($: EngineInterface, fn: (v: View) => View) {
  return update($, viewA, v => fn(normalizeView(v)))
}

export const register: Register = (on, options) => {
  cfg = C.parseConfig(options)

  // ---------------------------------------------------------------- 수명 주기

  on('session.start', async ($, e, next) => {
    const trUi = translator(await languageOf($))
    await $.command.register({
      name: 'asterbraid',
      description: trUi('AsterBraid 관제 Pane과 미리보기: open|close|status|agents|queue|timeline|git|decisions|metrics|errors|backlog|models|preview|refresh|help'),
      argumentHint: trUi('[open|close|<탭>|preview [ID [vN]]|refresh|away|back|rate N|help]'),
      immediate: true,
    })
    sysname = (await $.session.machine().catch(() => null))?.sysname ?? ''
    await discover($, e.cwd)
    await poll($, true)
    const m = await read($, metaA)
    if (!(await read($, snapA)) && m.stateDir) {
      // 시작 준비 전(sched init 전)이어도 빈 스냅샷을 만들어 탭·버튼을 그린다(자리 비움을 먼저 켤 수 있게). 작업 상태는 바꾸지 않는다
      await runSched($, ['snapshot'])
    }
    timer?.cancel()
    timer = null
    ensureTimer($)
    if (cfg.openOnStart && e.isInteractive) void openPane($).catch(() => undefined)
    await showStatus($)
    return next(e)
  })

  on('session.stop', ($, e, next) => {
    clearApprovals()
    return next(e)
  })

  on('session.end', async ($, e, next) => {
    clearApprovals()
    timer?.cancel()
    timer = null
    return next(e)
  })

  // ---------------------------------------------------------------- 관찰 (결과를 바꾸지 않는다)

  on('agent.spawn', async ($, e, next) => {
    const started = await next(e)
    try {
      const trUi = translator(await languageOf($))
      ensureTimer($)
      // agentId가 없으면 팀원 주소로 대신 잇는다(자기 터미널 Pane에서 도는 팀원은 주소가 곧 id다)
      const id = started.deny === undefined ? (started.agentId ?? started.teammateId) : undefined
      if (started.deny === undefined && !id) log('warn', 'mod', null, trUi`${e.subagentType} 시작을 기록하지 못했다: 엔진이 에이전트 id를 주지 않았다`, await $.clock.now())
      if (id) {
        const now = await $.clock.now()
        const mk = C.parseMarker(e.prompt)
        const runs = await read($, runsA)
        const known = runs.find(r => r.agentId === id)
        const run: Run = known
          ? { ...known, status: 'running', endedMs: null, lastActiveMs: now, failStreak: 0, ...(mk ? { task: mk.task, pool: mk.pool, attempt: mk.attempt } : {}) }
          : {
              agentId: id, role: e.subagentType, description: C.fit(C.redact(C.stripControl(e.description ?? '')), 80),
              task: mk?.task ?? null, pool: mk?.pool ?? null, attempt: mk?.attempt ?? null, status: 'running', startedMs: now,
              endedMs: null, tools: 0, lastTool: '', errors: 0, lastActiveMs: now, failStreak: 0, tokens: null, cwd: e.cwd ?? '', requestedModel: e.model ?? null,
              model: started.model ?? null,
            }
        await update($, runsA, list => C.upsertRun(C.listOf<Run>(list), run))
        log('info', 'agent', run.task, `${run.role} ${known ? trUi("재개") : trUi("시작")}${mk ? ` (${mk.pool} #${mk.attempt})` : trUi(" · 미연결")}`, now)
        await flush($)
      }
    } catch (err) {
      // 관찰 실패가 에이전트 실행을 막으면 안 된다. 원인은 활동 탭에 남긴다
      const trUi = translator(await languageOf($))
      log('error', 'mod', null, trUi`에이전트 시작 기록 실패: ${err instanceof Error ? err.message : String(err)}`, Date.now())
    }
    return started
  }).catch(($, e, next) => next(e))

  on('agent.report', async ($, e, next) => {
    const done = await next(e)
    try {
      ensureTimer($)
      const now = await $.clock.now()
      const status: Run['status'] = e.status === 'completed' ? 'completed' : e.status === 'stopped' ? 'stopped' : 'failed'
      let task: string | null = null
      await update($, runsA, list =>
        C.listOf<Run>(list).map(r => {
          if (r.agentId !== e.agentId) return r
          task = r.task
          return { ...r, status, endedMs: now }
        }),
      )
      const trUi = translator(await languageOf($))
      log(status === 'completed' ? 'info' : 'error', 'agent', task, `${e.subagentType} ${status === 'completed' ? trUi("끝남") : status}`, now)
      await flush($)
    } catch {
      // 보고서 전달은 그대로 둔다
    }
    return done
  }).catch(($, e, next) => next(e))

  // 서브에이전트가 한 번의 일을 마쳤다(spawn은 시작 때 끝나고, 답은 여기로 온다). 다시 불릴 수 있어 종료가 아닌 대기로 둔다
  on('turn.complete', async ($, e, next) => {
    const done = await next(e)
    try {
      if (e.agentId) {
        ensureTimer($)
        const now = await $.clock.now()
        const id = e.agentId
        await update($, runsA, list => C.applyTurnComplete(C.listOf<Run>(list), id, now))
        await flush($)
      }
    } catch {
      // 답 전달은 그대로 둔다
    }
    return done
  }).catch(($, e, next) => next(e))

  on('tool.call', async ($, e, next) => {
    const ran = await next(e)
    try {
      ensureTimer($)
      const failed = ran.deny !== undefined || ran.isError === true
      if (e.agentId) {
        const summary = C.toolSummary(String(e.tool), e as unknown as Record<string, unknown>, cfg.toolDetail)
        pendingTools.set(e.agentId, C.addCall(pendingTools.get(e.agentId), summary, failed, await $.clock.now()))
      }
      if (ran.deny !== undefined) {
        const trUi = translator(await languageOf($))
        log('warn', 'tool', null, trUi`${String(e.tool)} 거부${e.agentId ? trUi("(서브에이전트)") : ''}: ${C.fit(ran.deny, 100)}`, await $.clock.now())
      }
    } catch {
      // 도구 결과는 그대로 둔다
    }
    return ran
  }).catch(($, e, next) => next(e))

  // ---------------------------------------------------------------- 명령

  on('command.run', { command: 'asterbraid' }, async ($, e) => {
    ensureTimer($)
    if (!(await read($, metaA)).stateDir) await discover($) // 리로드 뒤 처음 명령이면 저장소를 다시 찾는다
    const language = await languageOf($)
    const trUi = translator(language)
    const P = C.presentation(language)
    const a = P.parseCommand(e.args)
    const say = (text: string) => ({ text, isTextDisplayOnly: true as const })
    switch (a.kind) {
      case 'help':
        return say(P.HELP.join('\n'))
      case 'error':
        return say(a.message)
      case 'open': {
        const r = await openPane($)
        return say(r.isPlaced ? trUi("관제 Pane을 열었다") : trUi`Pane이 아직 자리를 잡지 못했다: ${r.reason ?? trUi("터미널 폭 부족")}`)
      }
      case 'close':
        await $.ui.close({ id: PANE })
        return say(trUi("관제 Pane을 닫았다. 개발 작업은 계속된다"))
      case 'tab':
        await setView($, v => ({ ...v, tab: a.tab, ...(a.mode ? { taskMode: a.mode } : {}) }))
        await openPane($)
        return say(trUi`${P.TAB_LABEL[a.tab]} 탭`)
      case 'layout':
        await setView($, v => ({ ...v, layout: a.layout }))
        return say(trUi`레이아웃: ${a.layout}`)
      case 'refresh':
        return say(await refreshNow($))
      case 'preview':
        return say(await openPreview($, a.task, a.version))
      case 'rate':
        return say(await setRate($, a.seconds))
      case 'palette':
        await setView($, v => ({ ...v, palette: a.palette }))
        await openPane($)
        return say(trUi`색: ${P.PALETTE_LABEL[a.palette]}`)
      default:
        return say(await act($, a))
    }
  })

  // ---------------------------------------------------------------- 그리기 (읽기만 한다)

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    ensureTimer($) // 그리기는 상태를 쓰지 않는다. 타이머만 켠다(이미 있으면 아무것도 안 한다)
    const language = await languageOf($)
    const trUi = translator(language)
    const P = C.presentation(language)
    const PALETTE_LABEL = P.PALETTE_LABEL
    const els = $.ui.resolve(e)
    const { Box, Text, Button, Select } = els
    const Input = 'Input' in els ? els.Input : null
    const [snap, meta, runs, activity, view0, usage, doc, now] = await Promise.all([
      read($, snapA), read($, metaA), read($, runsA), read($, activityA), read($, viewA), read($, usageA), read($, docA), $.clock.now(),
    ])
    const view = normalizeView(view0)
    const modelRead = view.tab === 'models' && meta.root
      ? await readModels($, meta.root, language).then(policy => ({ policy, error: '' })).catch(err => ({ policy: null, error: P.fit(P.redact(P.stripControl(err instanceof Error ? err.message : String(err))), 800) }))
      : { policy: null, error: '' }
    const modelPolicy = modelRead.policy
    const effortRead = view.tab === 'models' && meta.root
      ? await readEfforts($, meta.root).then(efforts => ({ efforts, error: '' })).catch(err => ({ efforts: null, error: P.fit(P.redact(P.stripControl(err instanceof Error ? err.message : String(err))), 800) }))
      : { efforts: null, error: '' }
    const modelEdit = view.tab === 'models' ? await read($, modelEditA) : EMPTY_MODEL_EDIT
    // 6-1: 글자는 세 단계(제목 = section 구분선, 본문 = plain, 설명 = dim)만 쓴다. 색은 core의 표 한 곳에서 온다(4-15 밤하늘)
    const pal = paletteOf(view)
    const toneP = (t: C.Tone) => ({ color: toneColor(pal, t), dimColor: toneDim(pal, t) })
    const dimP = toneP('dim')
    const plainP = pal !== 'theme' ? { color: toneColor(pal, 'plain') } : {}
    const backgroundColor = paletteBackground(pal)
    const bg = backgroundColor ? { backgroundColor } : {}
    const rate = (await $.store.get(RATE_KEY).catch(() => null)) as number | null
    const curRate = typeof rate === 'number' ? rate : cfg.refreshMs / 1000
    const tok = (snap ? ((await $.store.get(`tok:${snap.project.root}`).catch(() => null)) ?? {}) : {}) as TaskTokens
    const W = Math.max(24, e.props.bodyColumns)
    const layout = P.pickLayout(view.layout ?? cfg.layout, e.props.placement, W)

    const seg = (s: C.Seg) => (
      <Text {...toneP(s.tone ?? 'plain')} bold={s.bold}>
        {s.text}
      </Text>
    )
    const line = (l: C.Line) => <Text wrap="truncate">{l.map(seg)}</Text>
    /** 잘리면 판단이 안 되는 줄(결정 안·장단점)은 줄바꿈해 다 보인다. */
    const wline = (l: C.Line) => <Text wrap="wrap">{l.map(seg)}</Text>
    const lines = (ls: C.Line[]) => <Box flexDirection="column">{ls.map(line)}</Box>
    const can = cfg.allowActions

    const languageSelect = (
      <Select key="ui-language" label={trUi('화면 언어')} value={language}
        options={[{ value: 'ko', label: '한국어' }, { value: 'en', label: 'English' }]}
        onSelect={async value => {
          const next = asLanguage(value)
          if (!next || next === language) return
          await $.store.set(LANGUAGE_KEY, next)
          await setView($, v => ({ ...v, lastAction: translator(next)('언어 설정 변경') }))
          if (!snap || meta.stale) await poll($, true)
          await showStatus($)
        }} />
    )

    if (!snap) {
      return (
        <Box flexDirection="column" width={W} {...bg}>
          <Text bold {...toneP('accent')}>✦ ASTERBRAID</Text>
          <Text {...toneP(meta.error ? 'warn' : 'plain')} wrap="wrap">{meta.error ?? trUi('스냅샷을 읽는 중')}</Text>
          <Text {...dimP} wrap="wrap">{trUi("manager가 `sched init` 뒤 작업을 등록하면 여기에 보인다. /asterbraid refresh")}</Text>
          {languageSelect}
        </Box>
      )
    }

    const warns = P.anomalies(snap, runs, now, cfg.stallMs)
    if (layout === 'mini') return <Box flexDirection="column" width={W} {...bg}>{lines(P.miniLines(snap, meta, runs, W, warns))}</Box>

    const say = (text: string) => setView($, v => ({ ...v, lastAction: `ℹ ${P.fit(text, 400)}` }))
    const userWait = P.awaiting(snap).length + P.openDecisions(snap).length
    const tabs = (
      <Box flexWrap="wrap" columnGap={1}>
        {P.TABS.map((t, i) => {
          const active = view.tab === t
          const badge = t === 'decisions' && userWait ? ` ${userWait}` : ''
          const count = t === 'backlog' && snap.backlog.length ? ` ${snap.backlog.length}` : '' // 알림이 아니라 개수라 흐린 색 그대로
          return (
            <Button key={`tab-${t}`} plain hotkey={String(i + 1)} onPress={() => setView($, v => ({ ...v, tab: t as Tab }))}>
              <Text bold={active} inverse={active} {...toneP(active ? 'accent' : badge ? 'warn' : 'dim')}>{` ${P.TAB_LABEL[t]}${badge}${count} `}</Text>
            </Button>
          )
        })}
      </Box>
    )

    const LAYOUT_LABEL: Record<string, string> = { auto: trUi('자동'), compact: trUi('좁게'), wide: trUi('넓게'), mini: trUi('요약') }
    const nextLayout = (l: string) => (l === 'auto' ? 'compact' : l === 'compact' ? 'wide' : 'auto') as 'auto' | 'compact' | 'wide'

    const commands = () => {
      const curLayout = view.layout ?? cfg.layout
      return (
        <Box flexDirection="column">
          {line(P.section(trUi('화면'), W))}
          <Box flexWrap="wrap" columnGap={1}>
            <Button key="cmd-refresh" label={trUi("새로고침")} onPress={() => refreshNow($).then(say)} />
            <Button key="cmd-dashboard" label={trUi("브라우저 대시보드")} onPress={() => openPreview($, null, null).then(say)} />
            <Button key="cmd-layout" label={trUi`배치: ${LAYOUT_LABEL[curLayout] ?? curLayout}`} onPress={() => setView($, v => ({ ...v, layout: nextLayout(curLayout) }))} />
            <Button key="cmd-close" label={trUi("Pane 닫기")} onPress={() => $.ui.close({ id: PANE })} />
          </Box>
          <Box columnGap={1}>
            <Text {...plainP}>{trUi`갱신 ${curRate}초`}</Text>
            <Button key="rate-down" label="−" plain onPress={() => setRate($, P.stepRate(curRate, -1)).then(say)} />
            <Button key="rate-up" label="+" plain onPress={() => setRate($, P.stepRate(curRate, 1)).then(say)} />
          </Box>
          <Select key="palette" label={trUi("색")} value={pal}
            options={PALETTES.map(p => ({ value: p, label: PALETTE_LABEL[p] }))}
            onSelect={p => { const next = P.asPalette(p); if (next) void setView($, v => ({ ...v, palette: next })).then(() => openPane($)) }} />
          {languageSelect}
          {line(P.section(trUi('사용자 차례'), W))}
          <Box columnGap={1}>
            <Button key="cmd-decisions" label={trUi`승인·결정 열기 (${userWait}건)`} variant={userWait ? 'primary' : undefined} onPress={() => setView($, v => ({ ...v, tab: 'decisions' }))} />
            <Text {...dimP}>{trUi("미리보기 승인·수정 요청과 결정은 그탭의 버튼으로 한다")}</Text>
          </Box>
          {can && line(P.section(trUi('진행'), W))}
          {can && (
            <Box columnGap={1}>
              {snap.paused ? (
                <Button key="cmd-resume" label={trUi("배정 재개")} variant="primary" onPress={() => act($, { kind: 'resume' })} />
              ) : (
                <Button key="cmd-pause" label={trUi("새 배정 일시 중지")} onPress={() => act($, { kind: 'pause', reason: 'TUI에서 일시 중지' })} />
              )}
              <Text {...dimP}>{snap.paused ? trUi`중지됨: ${snap.paused.reason}` : trUi('실행 중인 에이전트는 계속된다')}</Text>
            </Box>
          )}
          {can && line(P.section(trUi('사용자 결정 위임'), W))}
          {can && (() => {
            const current: DecisionMode = isDecisionMode(snap.decision_policy)
              ? snap.decision_policy
              : (snap.away ? 'away' : 'direct')
            const draft: DecisionMode = isDecisionMode(view.pendingDecisionMode) ? view.pendingDecisionMode : current
            return (
              <Box flexDirection="column">
                <Text {...plainP} wrap="wrap">{trUi`현재: ${trUi(DECISION_LABEL[current])} · 선택: ${trUi(DECISION_LABEL[draft])}${draft === current ? trUi(' (변경 없음)') : trUi(' (아직 적용 안 함)')}`}</Text>
                <Select key="decision-mode" label={trUi("결정 모드")} value={draft}
                  options={DECISION_MODES.map(mode => ({ value: mode, label: trUi(DECISION_LABEL[mode]) }))}
                  onSelect={mode => { if (isDecisionMode(mode)) void setView($, v => ({ ...v, pendingDecisionMode: mode })) }} />
                <Text {...dimP} wrap="wrap">{trUi(DECISION_HELP[draft])}</Text>
                {draft !== current && <Button key="decision-mode-apply" label={trUi`적용: ${trUi(DECISION_LABEL[draft])}`} variant="primary" onPress={() => act($, { kind: 'decisionMode', mode: draft })} />}
                <Text {...dimP} wrap="wrap">{trUi("고른 뒤 적용해야 바뀐다. Claude Code 도구 권한 auto 모드와는 다르며, 일시 중지·안전 게이트·검증·통합 제한을 바꾸지 않는다.")}</Text>
              </Box>
            )
          })()}
          {can && line(P.section(trUi('설계 검토 (큰 설계를 다른 검토자가 먼저 본다)'), W))}
          {can && (
            <Box columnGap={1} flexWrap="wrap">
              {P.REVIEW_MODES.map(m => (
                (snap.design_review_mode ?? 'deep') === m
                  ? <Button key={`review-${m}`} label={`● ${P.REVIEW_LABEL[m]}`} variant="primary" onPress={() => act($, { kind: 'reviewMode', mode: m })} />
                  : <Button key={`review-${m}`} label={P.REVIEW_LABEL[m] ?? m} plain onPress={() => act($, { kind: 'reviewMode', mode: m })} />
              ))}
              <Text {...dimP}>{trUi("deep 설계는 검토 PASS 뒤 구현한다. 묻기면 manager가 매번 결정으로 묻는다")}</Text>
            </Box>
          )}
          {can && line(P.section(trUi('동시 실행 한도'), W))}
          {can && (
            <Box flexWrap="wrap" columnGap={3}>
              {[...P.POOLS, 'verify'].map(pool => {
                const sl = snap.slots[pool]
                const lim = sl?.limit ?? 1
                return (
                  <Box key={`slot-${pool}`} columnGap={1}>
                    <Text {...plainP}>{`${P.POOL_LABEL[pool]} ${pool === 'verify' ? trUi`대기 ${sl?.queued ?? 0}` : `${sl?.used ?? 0}`}/${sl?.limit ?? '?'}`}</Text>
                    <Button key={`dec-${pool}`} label="−" plain onPress={() => act($, { kind: 'limit', pool, n: Math.max(1, lim - 1) })} />
                    <Button key={`inc-${pool}`} label="+" plain onPress={() => act($, { kind: 'limit', pool, n: Math.min(16, lim + 1) })} />
                  </Box>
                )
              })}
            </Box>
          )}
          {!can && <Text {...dimP}>{trUi("읽기 전용 설정(allowActions=false)이라 상태를 바꾸는 버튼은 숨겼다")}</Text>}
          {line(P.section(trUi('같은 일을 하는 명령'), W))}
          <Button key="toggle-help" label={view.expanded === 'help' ? trUi('명령어 접기') : trUi('명령어 보기')} onPress={() => setView($, v => ({ ...v, expanded: v.expanded === 'help' ? null : 'help' }))} />
          {view.expanded === 'help' && P.HELP.flatMap((text, i) => P.wrapText(text, W, 3).map((t, j) => (
            <Text key={`help-${i}-${j}`} dimColor wrap="truncate">{j ? `    ${t}` : t}</Text>
          )))}
        </Box>
      )
    }

    const revisionInput = (id: string, version: number) => (
      <Box flexDirection="column">
        {can && Input && (view.pendingRevise?.task !== id || view.pendingRevise.version !== version) && (
          <Input key={`fb-${id}`} label={trUi`v${version} 수정 요청`} placeholder={trUi("무엇을 바꿀지 쓰고 Enter")}
            onSubmit={text => text.trim() ? setView($, x => ({ ...x, pendingRevise: { task: id, version, text: text.trim() } })) : undefined} />
        )}
        {can && view.pendingRevise?.task === id && view.pendingRevise.version === version && (
          <Box columnGap={1} flexWrap="wrap">
            {line([{ text: trUi`수정 요청으로 보낼까? "${P.fit(view.pendingRevise.text, 40)}" `, tone: 'warn' }])}
            <Button key={`fb-send-${id}`} label={trUi("수정 요청 보내기")} onPress={() => {
              const pr = view.pendingRevise
              return setView($, x => ({ ...x, pendingRevise: null })).then(() => pr ? act($, { kind: 'revise', task: id, version, feedback: pr.text }) : undefined)
            }} />
            <Button key={`fb-cancel-${id}`} label={trUi("취소")} onPress={() => setView($, x => ({ ...x, pendingRevise: null }))} />
          </Box>
        )}
      </Box>
    )

    const decisions = () => {
      const waiting = P.awaiting(snap)
      const open = P.openDecisions(snap)
      const reviewing = P.reviewingDecisions(snap)
      const decisionCard = (d: Decision) => (
        <Box key={`dec-${d.id}`} flexDirection="column" marginBottom={1}>
          {line([{ text: `? ${d.id} `, tone: 'warn', bold: true }, { text: d.title }, { text: trUi` · ${d.kind} · 작업 ${d.tasks.join(',') || '-'}`, tone: 'dim' },
            ...(d.hold === 'merge' ? [{ text: trUi(' · 통합만 대기(구현은 진행)'), tone: 'info' as C.Tone }] : []),
            ...(d.ask_user ? [{ text: trUi(' · 직접 정함'), tone: 'warn' as C.Tone }] : [])])}
          <Text {...plainP} wrap="wrap">{d.question}</Text>
          {comparisonHref(d) && <Button key={`comparison-${d.id}`} label={trUi("비교 화면 열기")} onPress={() => openComparison($, d.id).then(say)} />}
          {d.options.map(o => (
            <Box key={`opt-${d.id}-${o.key}`} flexDirection="column">
              {wline([{ text: `  ${o.key}${o.key === d.recommend ? trUi(' ★추천') : ''} `, bold: true, tone: o.key === d.recommend ? 'ok' : 'plain' }, { text: o.label }])}
              {(o.pros || o.cons) && wline([{ text: `    + ${o.pros || '-'}  − ${o.cons || '-'}`, tone: 'dim' }])}
            </Box>
          ))}
          {d.why && <Text {...dimP} wrap="wrap">{trUi("추천 이유: ")}{d.why}</Text>}
          {d.replaces && (d.prior_comments ?? []).map(c => wline([{ text: trUi`  ↺ ${d.replaces} 대신 · 반영한 의견: `, tone: 'info' }, { text: c.note }]))}
          {(d.comments ?? []).map(c => wline([{ text: trUi('  ✎ 내 의견: '), tone: 'info', bold: true }, { text: c.note }, { text: trUi(' · manager 확인 대기'), tone: 'dim' }]))}
          {can && Input && view.pendingComment?.id !== d.id && (
            <Input
              key={`opinion-${d.id}`}
              label={trUi("다른 안·의견")}
              placeholder={trUi("예: 상한 500개, 넘으면 경고만. Enter")}
              onSubmit={text => (text.trim() ? setView($, x => ({ ...x, pendingComment: { id: d.id, text: text.trim() } })) : undefined)}
            />
          )}
          {can && view.pendingComment?.id === d.id && (
            <Box columnGap={1} flexWrap="wrap">
              {line([{ text: trUi`${d.id}에 의견으로 남길까? "${P.fit(view.pendingComment.text, 40)}" (결정은 열린 채로, manager가 반영해 다시 연다) `, tone: 'warn' }])}
              <Button key={`opinion-send-${d.id}`} label={trUi("의견 남기기")} onPress={() => {
                const pc = view.pendingComment
                return setView($, x => ({ ...x, pendingComment: null })).then(() => (pc ? act($, { kind: 'comment', id: d.id, note: pc.text }) : undefined))
              }} />
              <Button key={`opinion-cancel-${d.id}`} label={trUi("취소")} onPress={() => setView($, x => ({ ...x, pendingComment: null }))} />
            </Box>
          )}
          {can && (
            <Box columnGap={1} flexWrap="wrap">
              {d.options.map(o => (
                <Button key={`pick-${d.id}-${o.key}`} label={trUi`${o.key} 선택`} onPress={() => act($, { kind: 'decide', id: d.id, choice: o.key, note: '' })} />
              ))}
            </Box>
          )}
        </Box>
      )
      return (
        <Box flexDirection="column">
          <Button key="open-dashboard" label={trUi("미리보기 대시보드 열기(브라우저)")} onPress={async () => setView($, v => ({ ...v, lastAction: 'ℹ ' }))
            .then(() => openPreview($, null, null))
            .then(text => setView($, v => ({ ...v, lastAction: `ℹ ${P.fit(text, 100)}` })))} />
          {line(P.section(trUi`사용자 결정 ${open.length}건`, W))}
          {open.length === 0 && <Text {...dimP}>{trUi("열린 결정이 없다")}</Text>}
          {open.map(d => decisionCard(d))}
          {reviewing.length > 0 && line(P.section(trUi`의견 검토 중 ${reviewing.length}건 (manager가 반영해 다시 연다)`, W))}
          {reviewing.map(d => {
            const shown = view.expanded === `dec:${d.id}`
            return (
              <Box key={`rev-${d.id}`} flexDirection="column">
                {wline([{ text: `✎ ${d.id} `, tone: 'info', bold: true }, { text: d.title }, { text: trUi` · 내 의견: ${d.comments?.[d.comments.length - 1]?.note ?? ''}`, tone: 'dim' }])}
                <Button key={`rev-toggle-${d.id}`} label={shown ? trUi('접기') : trUi('선택지 보기·바로 선택')} onPress={() => setView($, v => ({ ...v, expanded: shown ? null : `dec:${d.id}` }))} />
                {shown && decisionCard(d)}
              </Box>
            )
          })}
          {line(P.section(trUi`미리보기 검토 ${waiting.length}건`, W))}
          {waiting.length === 0 && <Text {...dimP}>{trUi("검토를 기다리는 미리보기가 없다")}</Text>}
          {waiting.map(t => {
            const v = t.preview.versions[t.preview.versions.length - 1]
            if (!v) return null
            const fb = t.preview.feedback[t.preview.feedback.length - 1]
            return (
              <Box key={`pv-${t.id}`} flexDirection="column" marginBottom={1}>
                {line([{ text: `? ${t.id} `, tone: 'warn', bold: true }, { text: t.title }, { text: ` · v${v.n} ${v.sha256.slice(0, 10)} · ${v.summary ?? ''}`, tone: 'dim' }])}
                {fb && line([{ text: trUi`  이전 요청(v${fb.on}): ${fb.text}`, tone: 'dim' }])}
                <Box columnGap={1}>
                  <Button key={`open-${t.id}`} label={trUi`열기 v${v.n}`} onPress={() => openPreview($, t.id, v.n).then(text => setView($, x => ({ ...x, lastAction: `ℹ ${P.fit(text, 100)}` })))} />
                  {can && <Button key={`ok-${t.id}`} label={trUi`승인 v${v.n}`} variant="primary" onPress={() => act($, { kind: 'approve', task: t.id, version: v.n })} />}
                </Box>
                {revisionInput(t.id, v.n)}
              </Box>
            )
          })}
          {P.pendingAway(snap).length > 0 && (
            <Box columnGap={1} flexWrap="wrap">
              {line(P.section(trUi`☾ 자리 비운 동안 자동으로 정한 것 ${P.pendingAway(snap).length}건`, Math.max(10, W - 16)))}
              {can && <Button key="keep-all" label={trUi("모두 이대로 둠")} onPress={async () => { for (const x of P.pendingAway(snap)) await act($, { kind: 'awayReview', key: x.key, redo: false }) }} />}
            </Box>
          )}
          {(view.showAllAway ? P.pendingAway(snap) : P.pendingAway(snap).slice(-P.AWAY_SHOWN)).map(x => {
            const open = view.expanded === `away:${x.key}`
            const target = x.kind === 'preview' && x.version ? snap?.tasks.find(t => t.id === x.key && P.canReviseAutoPreview(t, x.version!)) : undefined
            return (
              <Box key={`aw-${x.key}`} flexDirection="column" marginBottom={1}>
                {lines(P.awayLines(snap, x, W, open))}
                <Box columnGap={1} flexWrap="wrap">
                  {can && <Button key={`keep-${x.key}`} label={trUi("이대로 둠")} onPress={() => act($, { kind: 'awayReview', key: x.key, redo: false })} />}
                  {can && x.kind === 'decision' && <Button key={`redo-${x.key}`} label={trUi("다시 정하기")} onPress={() => act($, { kind: 'awayReview', key: x.key, redo: true })} />}
                  {x.kind === 'decision' && <Button key={`more-${x.key}`} label={open ? trUi('접기') : trUi('자세히')} onPress={() => setView($, v => ({ ...v, expanded: open ? null : `away:${x.key}` }))} />}
                  {can && target && <Button key={`revise-aw-${x.key}`} label={trUi("수정 요청")} onPress={() => setView($, v => ({ ...v, expanded: open ? null : `away:${x.key}`, pendingRevise: null }))} />}
                  {x.kind === 'preview' && x.version && <Button key={`open-aw-${x.key}`} label={trUi`열기 v${x.version}`} onPress={() => openPreview($, x.key, x.version ?? null).then(say)} />}
                </Box>
                {open && target && x.version && revisionInput(x.key, x.version)}
              </Box>
            )
          })}
          {P.pendingAway(snap).length > P.AWAY_SHOWN && (
            <Button key="away-all" label={view.showAllAway ? trUi('최근 것만 보기') : trUi`모두 보기 (${P.pendingAway(snap).length}건)`} onPress={() => setView($, v => ({ ...v, showAllAway: !v.showAllAway }))} />
          )}
        </Box>
      )
    }

    const docBox = (d: DocView) => (
      <Box key={`docbox-${d.task}`} flexDirection="column" marginBottom={1}>
        {line(P.section(trUi`문서 · ${d.path}`, W))}
        {d.error
          ? <Text {...toneP('err')} wrap="wrap">{d.error}</Text>
          : d.lines.map((t, i) => <Text key={`doc-l-${i}`} {...(t.startsWith('#') ? { ...toneP('accent'), bold: true } : plainP)} wrap="wrap">{t || ' '}</Text>)}
        {!d.error && (d.more ?? 0) > 0 && <Text {...dimP}>{trUi`… 아래 ${d.more}줄은 파일에서 본다`}</Text>}
        <Button key="doc-close" label={trUi("문서 닫기")} onPress={() => update($, docA, () => null)} />
      </Box>
    )

    const tasksTab = () => (
      <Box flexDirection="column">
        <Box columnGap={1}>
          <Button
            key="task-mode"
            label={view.taskMode === 'list' ? trUi('보기: 목록') : trUi('보기: 타임라인')}
            onPress={() => setView($, v => ({ ...v, taskMode: v.taskMode === 'list' ? 'timeline' : 'list' }))}
          />
          {view.taskMode === 'list' && (
            <Button
              key="filter"
              label={trUi`필터: ${P.FILTER_LABEL[view.filter]}`}
              onPress={() => setView($, v => ({ ...v, filter: P.FILTERS[(P.FILTERS.indexOf(v.filter) + 1) % P.FILTERS.length] ?? 'all' }))}
            />
          )}
          {view.taskMode === 'list' && view.filter === 'all' && snap.tasks.some(t => t.state === 'COMPLETED' || t.state === 'CANCELLED') && (
            <Button key="toggle-done-tasks" label={view.showDoneTasks ? trUi('완료 접기') : trUi('완료 펼치기')} onPress={() => setView($, v => ({ ...v, showDoneTasks: !v.showDoneTasks }))} />
          )}
          <Text {...dimP}>{view.taskMode === 'list' ? trUi('줄을 누르면 담당 경로·완료 기준을 펼친다') : trUi('기록된 시작·끝 시각으로 그린다')}</Text>
        </Box>
        {view.taskMode === 'timeline'
          ? lines(P.timelineLines(snap, now, W))
          : P.queueLines(snap, view.filter, view.expanded, W, view.showDoneTasks, tok, runs).map((r, i) =>
              r.id ? (
                <Box key={`qr-${r.id}`} flexDirection="column">
                  <Button key={`q-${r.id}`} plain onPress={() => setView($, v => ({ ...v, expanded: v.expanded === r.id ? null : (r.id ?? null) }))}>
                    {r.line.map(seg)}
                  </Button>
                  {can && view.expanded === r.id && (() => {
                    const t = snap.tasks.find(x => x.id === r.id)
                    return t && P.canReprioritize(t) ? (
                      <Box columnGap={1}>
                        <Text {...plainP}>{trUi`   우선순위 p${t.priority}`}</Text>
                        <Button key={`pri-up-${t.id}`} label="▲" plain onPress={() => act($, { kind: 'priority', task: t.id, n: t.priority + 1 })} />
                        <Button key={`pri-down-${t.id}`} label="▼" plain onPress={() => act($, { kind: 'priority', task: t.id, n: t.priority - 1 })} />
                        <Text {...dimP}>{trUi("높을수록 먼저 배정")}</Text>
                      </Box>
                    ) : null
                  })()}
                  {view.expanded === r.id && (() => {
                    const t = snap.tasks.find(x => x.id === r.id)
                    const note = t?.notes?.[t.notes.length - 1]
                    return note ? (
                      <Box columnGap={1}>
                        <Text {...plainP}>{'   '}</Text>
                        <Button key={`doc-${r.id}`} label={doc?.task === r.id ? trUi('문서 다시 읽기') : trUi('설계·조사 문서 보기')} onPress={() => openDoc($, r.id ?? '', note)} />
                        <Text {...dimP}>{trUi("Pane 안에서 읽기만 한다")}</Text>
                      </Box>
                    ) : null
                  })()}
                  {view.expanded === r.id && doc?.task === r.id && docBox(doc)}
                  {can && view.expanded === r.id && snap.tasks.find(t => t.id === r.id)?.state === 'BLOCKED' && (
                    <Box columnGap={1}>
                      <Text {...plainP}>{'   '}</Text>
                      <Button key={`unblock-${r.id}`} label={trUi("보류 해제")} onPress={() => act($, { kind: 'unblock', task: r.id ?? '' })} />
                      <Text {...dimP}>{trUi("원인이 풀렸을 때만 누른다. manager가 다시 배정한다")}</Text>
                    </Box>
                  )}
                </Box>
              ) : (
                <Box key={`ql-${i}`}>{line(r.line)}</Box>
              ),
            )}
        {snap.backlog.length > 0 && line(P.fitLine(P.backlogPointer(snap), W))}
      </Box>
    )

    const modelsTab = () => {
      const root = meta.root
      const policy = modelPolicy
      if (!root || !policy) return <Text {...toneP('warn')} wrap="wrap">{trUi("모델 설정을 읽을 수 없다. ")}{modelRead.error || trUi('프로젝트 루트를 확인한다')} · /asterbraid refresh</Text>
      const edit = modelEdit.root === root ? modelEdit : EMPTY_MODEL_EDIT
      const selected = edit.draft ? M.policyFor(edit.draft) : policy
      const dirty = !!edit.draft && !M.sameModels(selected.models, policy.models)
      const saving = edit.phase === 'saving'
      const valid = M.validModels(selected.models)
      return (
        <Box flexDirection="column">
          {line(P.section(trUi('서브에이전트 모델'), W))}
          <Text {...plainP}>{trUi("현재 파일: ")}{policy.preset === 'custom' ? trUi('사용자 지정') : trUi(M.LABELS[policy.preset])}</Text>
          <Text {...toneP(dirty ? 'warn' : 'dim')} wrap="wrap">{trUi("선택: ")}{selected.preset === 'custom' ? trUi('사용자 지정') : trUi(M.LABELS[selected.preset])}{dirty ? trUi(' · 미적용') : trUi(' · 파일과 일치')}</Text>
          {edit.message && <Text {...toneP(edit.phase === 'error' ? 'err' : edit.phase === 'saved' ? 'ok' : 'info')} wrap="wrap">{edit.phase === "saving" || edit.phase === "saved" ? trUi(edit.message) : edit.message}</Text>}
          {!valid && <Text {...toneP('warn')} wrap="wrap">{trUi("지원하지 않는 역할 또는 모델 설정이다.")}</Text>}
          {valid && selected.models.implementer === selected.models.verifier && <Text {...toneP('warn')} wrap="wrap">{trUi("Implementer와 Verifier가 같은 모델이다. 검증 다양성이 낮아질 수 있지만 적용할 수 있다.")}</Text>}
          {can && !saving && <Box flexWrap="wrap" columnGap={1}>
            {M.PRESETS.map(p => <Button key={`model-preset-${p}`} label={trUi(M.LABELS[p])}
              variant={selected.preset === p ? 'primary' : undefined}
              onPress={() => editModels($, root, policy.models, () => M.preset(p).models)} />)}
          </Box>}
          {M.ROLES.map(role => (
            <Box key={`model-role-${role}`} flexDirection="column">
              {can && !saving
                ? <Select key={`model-${role}`} label={role} value={selected.models[role]}
                    options={M.MODELS.map(m => ({ value: m, label: m }))}
                    onSelect={m => { if (M.isModel(m)) void editModels($, root, policy.models, draft => ({ ...draft, [role]: m })) }} />
                : <Text {...plainP}>{role}: {selected.models[role]}</Text>}
              {selected.models[role] !== policy.models[role] && <Text {...dimP}>{trUi("  파일: ")}{policy.models[role]}{trUi(" → 선택: ")}{selected.models[role]}</Text>}
            </Box>
          ))}
          {can && !saving && <Box flexWrap="wrap" columnGap={1}>
            {dirty && valid && <Button key="model-apply" label={trUi("모델 설정 적용")} variant="primary" onPress={() => saveModels($, root)} />}
            {edit.draft && <Button key="model-discard" label={trUi("선택 취소 · 파일 다시 읽기")} onPress={() => discardModels($, root)} />}
          </Box>}
          <Text {...dimP} wrap="wrap">{trUi("프리셋·개별 선택은 미리보기다. 적용 시 MD 파일을 수정하고 재확인한다. Git 변경으로 남으므로 통합 전 사용자가 커밋한다. 기존 실행은 그대로다.")}</Text>
          <Text {...dimP} wrap="wrap">{trUi("Manager는 메인 세션의 /model로 변경한다. OmniRoute의 실제 모델은 여기서 확인할 수 없다.")}</Text>
          {!can && <Text {...dimP}>{trUi("읽기 전용 설정")}</Text>}
          {line(P.section('서브에이전트 effort', W))}
          {effortRead.efforts
            ? M.ROLES.map(role => <Text key={`effort-role-${role}`} {...plainP}>{`${role}: ${effortRead.efforts?.[role] ?? '미설정'}`}</Text>)
            : <Text key="effort-error" {...toneP('warn')} wrap="wrap">{`effort 설정을 읽을 수 없다: ${effortRead.error}`}</Text>}
          {!M.effortEditable(M.CLAUDE_EFFORT_SUPPORT) && <Text key="effort-support" {...dimP} wrap="wrap">{`effort 편집: ${M.SUPPORT_LABELS[M.CLAUDE_EFFORT_SUPPORT]} · Claude Code가 frontmatter를 읽는 것은 확인했지만 실제 적용은 확인하지 않았다`}</Text>}
          {line(P.section(trUi('실행 모델 (Claude Code 보고)'), W))}
          {runs.filter(r => r.status === 'running' || r.status === 'idle').map(r =>
            <Text key={`model-run-${r.agentId}`} {...plainP} wrap="wrap">{r.role}:{trUi(" 요청 ")}{r.requestedModel ?? trUi('미확인')}{trUi(" / 실행 ")}{r.model ?? trUi('미확인')}</Text>)}
        </Box>
      )
    }

    const errors = () => (
      <Box flexDirection="column">
        <Button key="errors-only" label={view.errorsOnly ? trUi('전체 보기') : trUi('오류·경고만')} onPress={() => setView($, v => ({ ...v, errorsOnly: !v.errorsOnly }))} />
        {lines(P.activityLines(snap, activity, view.errorsOnly, now, W))}
      </Box>
    )

    const body = (tab: Tab, width: number) => {
      switch (tab) {
        case 'overview':
          return lines(P.overviewLines(snap, runs, now, width))
        case 'tasks':
          return tasksTab()
        case 'agents':
          return (
            <Box flexDirection="column">
              {runs.some(r => r.status !== 'running') && (
                <Button key="toggle-done" label={view.showDone ? trUi('대기·끝남 접기') : trUi`대기·끝남 펼치기 (${runs.filter(r => r.status !== 'running').length})`}
                  onPress={() => setView($, v => ({ ...v, showDone: !v.showDone }))} />
              )}
              {lines(P.agentLines(snap, runs, now, view.expanded, view.showDone, width).map(l => P.fitLine(l, width)))}
            </Box>
          )
        case 'decisions':
          return decisions()
        case 'git':
          return lines([...P.gitLines(snap, width, now), ...P.metricLines(snap, runs, usage, width)])
        case 'activity':
          return errors()
        case 'commands':
          return commands()
        case 'backlog':
          return lines(P.backlogLines(snap, width))
        case 'models':
          return modelsTab()
      }
    }

    const currentDecisionMode: DecisionMode = isDecisionMode(snap.decision_policy)
      ? snap.decision_policy
      : (snap.away ? 'away' : 'direct')
    const baseHeader = P.headerLines(snap, meta, runs, now, warns, W, curRate * 1000, usage)
    const headerLines = currentDecisionMode === 'all' && !snap.away
      ? [
          ...baseHeader.slice(0, -1),
          P.fitLine([{ text: trUi('✦ 결정 전부 위임 중 (안전 게이트 유지)'), tone: 'info', bold: true }, { text: trUi('  → 7 명령 탭'), tone: 'dim' }], W),
          baseHeader[baseHeader.length - 1] ?? P.rule(W),
        ]
      : baseHeader
    const header = lines(headerLines)
    const footer = view.lastAction ? <Text {...dimP} wrap="wrap">{view.lastAction}</Text> : null // 경로를 자르지 않는다

    // 넓은 자리에서는 표 위주 탭 옆에 에이전트 목록을 붙인다. 버튼이 많은 탭은 한 줄로 쓴다
    if (layout === 'wide' && view.tab !== 'commands' && view.tab !== 'decisions' && view.tab !== 'models') {
      const left = Math.floor(W * 0.62)
      const right = W - left - 2
      return (
        <Box flexDirection="column" width={W} {...bg}>
          {header}
          {tabs}
          <Box columnGap={2}>
            <Box flexDirection="column" width={left}>{body(view.tab, left)}</Box>
            <Box flexDirection="column" width={right}>
              {line(P.section(trUi('에이전트'), right))}
              {lines(P.agentLines(snap, runs, now, null, false, right, 14).map(l => P.fitLine(l, right)))}
            </Box>
          </Box>
          {footer}
        </Box>
      )
    }
    return (
      <Box flexDirection="column" width={W} {...bg}>
        {header}
        {tabs}
        {body(view.tab, W)}
        {footer}
      </Box>
    )
  }).catch(($, e, next) => {
    // 그리기가 실패해도 빈 Pane을 남기지 않는다. 작업 상태와는 무관하다
    const { Box, Text } = $.ui.resolve(e)
    return (
      <Box flexDirection="column" width={Math.max(20, e.props.bodyColumns)}>
        <Text bold>✦ ASTERBRAID</Text>
        <Text color="error" wrap="wrap">{`그리기 실패(${next.error.kind}): ${next.error.message ?? ''}. /asterbraid refresh 또는 manager에게 상태를 묻는다`}</Text>
      </Box>
    )
  })
}
