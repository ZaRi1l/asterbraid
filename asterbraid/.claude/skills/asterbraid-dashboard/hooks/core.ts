// 순수 함수만 둔다: 입력이 같으면 결과가 같고, $·파일·프로세스를 만지지 않는다. 테스트는 이 파일을 직접 검사한다.
import type { Activity, Anomaly, AwayEntry, Decision, Layout, Palette, QueueFilter, Run, SnapMeta, SnapTask, Snapshot, Tab, TaskMode, TaskTokens, Usage, View } from '../types'


import { translator, asLanguage } from './i18n'
import type { Language } from './i18n'

export type { Palette }

export type Tone = 'ok' | 'warn' | 'err' | 'dim' | 'accent' | 'info' | 'plain'

export type Seg = { text: string; tone?: Tone; bold?: boolean }

export type Line = Seg[]

export type Action =
  | { kind: 'open' }
  | { kind: 'close' }
  | { kind: 'tab'; tab: Tab; mode: TaskMode | null }
  | { kind: 'refresh' }
  | { kind: 'layout'; layout: Layout }
  | { kind: 'preview'; task: string | null; version: number | null }
  | { kind: 'approve'; task: string; version: number | null }
  | { kind: 'revise'; task: string; version: number | null; feedback: string }
  | { kind: 'decide'; id: string; choice: string; note: string }
  | { kind: 'comment'; id: string; note: string }
  | { kind: 'pause'; reason: string }
  | { kind: 'resume' }
  | { kind: 'limit'; pool: string; n: number }
  | { kind: 'priority'; task: string; n: number }
  | { kind: 'unblock'; task: string }
  | { kind: 'away'; previews: boolean }
  | { kind: 'back' }
  | { kind: 'awayReview'; key: string; redo: boolean }
  | { kind: 'reviewMode'; mode: string }
  | { kind: 'rate'; seconds: number }
  | { kind: 'palette'; palette: Palette }
  | { kind: 'help' }
  | { kind: 'error'; message: string }

export type AgentSeen = { readonly id: string; readonly status: string; readonly taskStatus: string; readonly tokenCount?: number }

export type ToolBatch = { count: number; last: string; errors: number; lastAt: number; tailFails: number; allFailed: boolean }

export type Row = { line: Line; id?: string }

export type Config = {
  openOnStart: boolean
  layout: Layout
  paneColumns: number
  refreshMs: number
  allowActions: boolean
  toolDetail: 'names' | 'masked'
  launcher: string
  maxEvents: number
  statusLine: boolean
  notify: boolean
  stallMs: number
  tellManager: boolean
  palette: Palette
  uiLanguage: Language
}

export const PALETTES = ['theme', 'night', 'campfire', 'forest', 'rose', 'charcoal', 'paper'] as const satisfies readonly Palette[]
// 뺀 파란 계열 테마(e2e7 뒤): 골라 둔 화면·설정은 남은 파란 테마인 밤하늘로 읽는다
const RETIRED_PALETTES: readonly string[] = ['dracula', 'nord', 'catppuccin-mocha', 'slate-dark']
export const asPalette = (v: unknown): Palette | null =>
  (PALETTES as readonly unknown[]).includes(v) ? (v as Palette) : RETIRED_PALETTES.includes(v as string) ? 'night' : null

function createCore(language: Language) {
const trUi = translator(language)
const SCHEMA_VERSION = 1
const TABS: readonly Tab[] = ['overview', 'tasks', 'agents', 'decisions', 'git', 'activity', 'commands', 'backlog', 'models']
const TAB_LABEL: Record<Tab, string> = {
  overview: trUi('현황'), tasks: trUi('작업'), agents: trUi('에이전트'), decisions: trUi('승인·결정'), git: trUi('통합·지표'), activity: trUi('활동'), commands: trUi('명령'), backlog: trUi('남은 일'), models: trUi('모델'),
}
const FILTERS: readonly QueueFilter[] = ['all', 'active', 'waiting', 'blocked', 'done']
const FILTER_LABEL: Record<QueueFilter, string> = { all: trUi('전체'), active: trUi('진행'), waiting: trUi('대기'), blocked: trUi('보류'), done: trUi('완료') }
const POOLS = ['research', 'design', 'preview', 'implement'] as const
const POOL_LABEL: Record<string, string> = {
  research: trUi('조사'), design: trUi('설계'), review: trUi('설계 검토'), preview: trUi('미리보기'), implement: trUi('구현'), verify: trUi('검증'), merge: trUi('통합'),
}
const REVIEW_MODES = ['off', 'deep', 'ask'] as const
const AWAY_SHOWN = 3 // 승인·결정 탭: 자동으로 정한 것은 최근 3건만(쌓이면 답할 것이 밀린다)
const REVIEW_LABEL: Record<string, string> = { off: trUi('끔'), deep: trUi('deep 설계만'), ask: trUi('deep마다 묻기') }
/** 우선순위는 배정 순서에만 쓰인다. 이미 배정된(진행 중) 작업에는 효과가 없어 버튼을 보이지 않는다. */
const PRIORITY_STATES = ['PENDING', 'READY', 'AWAITING_APPROVAL', 'RETRY', 'BLOCKED']
const canReprioritize = (t: SnapTask) => PRIORITY_STATES.includes(t.state)
const DEFAULT_VIEW: View = { tab: 'overview', layout: null, palette: null, filter: 'all', taskMode: 'list', expanded: null, errorsOnly: false, showDone: false, showDoneTasks: false, showAllAway: false, pendingRevise: null, lastAction: null }
const EMPTY_META: SnapMeta = { root: null, stateDir: null, readAtMs: 0, checkedMs: 0, mtimeMs: 0, error: null, stale: false }


// 색은 이 표 한 곳에서 정한다(6-1·4-15). theme는 터미널 테마 키(밝은 터미널도 맞는다), 나머지는 바탕까지 직접 칠한다.
// 기준(테스트가 지킨다): 본문 7:1·흐린 글씨와 상태색 4.5:1 이상 대비, 상태색 다섯 개(accent·info·ok·warn·err)는 서로 ΔE 20 이상.
// 바탕 색조를 테마마다 다르게 둔다(e2e7 뒤: 예전 다섯 테마는 바탕이 모두 남색 계열이었고 흐린 글씨가 2.4~3.8:1이었다).
const PALETTE_LABEL: Record<Palette, string> = {
  theme: trUi('테마'), night: trUi('밤하늘'), campfire: trUi('모닥불'), forest: trUi('숲'), rose: trUi('장미'), charcoal: trUi('숯'), paper: trUi('종이'),
}
const PALETTE_BG: Record<Palette, string | undefined> = {
  theme: undefined, night: '#141a2b', campfire: '#282624', forest: '#2d353b', rose: '#1f1d2a', charcoal: '#1e1e1e', paper: '#f5efe0',
}
const paletteBackground = (p: Palette): string | undefined => PALETTE_BG[p]
const TONES: Record<Palette, Record<Tone, string | undefined>> = {
  theme: { ok: 'success', warn: 'warning', err: 'error', accent: 'claude', info: 'suggestion', dim: undefined, plain: undefined },
  // 밤하늘: 덜 짙은 남색 바탕, 별빛 금색 제목, 하늘 검증, 연두 완료, 살구 경고, 분홍 오류
  night: { plain: '#dde3f0', dim: '#9aa4c0', accent: '#e8d28a', info: '#8cc4f2', ok: '#9fd39b', warn: '#f0a070', err: '#f08a9a' },
  // 모닥불: 따뜻한 무채색 갈색 바탕, 크림 글씨, 장밋빛 실행, 청록 검증, 올리브 완료, 호박 경고, 다홍 오류
  campfire: { plain: '#ebdbb2', dim: '#a89984', accent: '#d3869b', info: '#83b3a6', ok: '#a9b665', warn: '#e5b34f', err: '#ef6f5f' },
  // 숲: 녹회색 바탕, 미색 글씨, 연보라 실행, 청록 검증, 연두 완료, 모래 경고, 산호 오류
  forest: { plain: '#d8ccb0', dim: '#a3ada4', accent: '#d699b6', info: '#7fbbb3', ok: '#a7c080', warn: '#dbbc7f', err: '#ef8a84' },
  // 장미: 해 질 녘 보랏빛 먹색, 장밋빛 실행, 붓꽃 검증, 물빛 완료, 금빛 경고, 진분홍 오류
  rose: { plain: '#e0def4', dim: '#a19dbc', accent: '#ebbcba', info: '#c4a7e7', ok: '#9ccfd8', warn: '#f6c177', err: '#eb6f92' },
  // 숯: 무채색 바탕, 호박색 하나로 강조하고 나머지 상태색은 채도를 낮춘다
  charcoal: { plain: '#d4d4d4', dim: '#9e9e9e', accent: '#e3bd78', info: '#9db4cc', ok: '#94c294', warn: '#e09664', err: '#e08080' },
  // 종이: 밝은 미색 바탕(낮·밝은 방), 진갈색 글씨, 짙은 상태색
  paper: { plain: '#3b3428', dim: '#665d4d', accent: '#7a4f9a', info: '#2c6a8a', ok: '#3e7339', warn: '#9a5a00', err: '#b23a3a' },
}
const toneColor = (p: Palette, t: Tone) => TONES[p][t]
/** theme에서는 dim을 dimColor로 그린다(색을 정하지 않는다). 나머지는 표의 흐린 색을 직접 쓴다. */
const toneDim = (p: Palette, t: Tone) => p === 'theme' && t === 'dim'

// ---------------------------------------------------------------- 상태 표기 (색만으로 구분하지 않게 기호와 글자를 함께 쓴다)

const STATE_MARK: Record<string, { mark: string; label: string; tone: Tone }> = {
  PENDING: { mark: '○', label: trUi('대기'), tone: 'dim' },
  RESEARCHING: { mark: '◐', label: trUi('조사'), tone: 'info' },
  DESIGNING: { mark: '◐', label: trUi('설계'), tone: 'info' },
  PREVIEWING: { mark: '◐', label: trUi('미리보기'), tone: 'info' },
  AWAITING_APPROVAL: { mark: '?', label: trUi('승인대기'), tone: 'warn' },
  READY: { mark: '·', label: trUi('준비'), tone: 'plain' },
  IMPLEMENTING: { mark: '●', label: trUi('구현'), tone: 'accent' },
  VERIFYING: { mark: '◎', label: trUi('검증'), tone: 'info' },
  READY_TO_MERGE: { mark: '⇢', label: trUi('병합대기'), tone: 'info' },
  MERGING: { mark: '⇄', label: trUi('병합중'), tone: 'accent' },
  RETRY: { mark: '↻', label: trUi('재작업'), tone: 'warn' },
  BLOCKED: { mark: '✗', label: trUi('보류'), tone: 'err' },
  COMPLETED: { mark: '✓', label: trUi('완료'), tone: 'ok' },
  CANCELLED: { mark: '–', label: trUi('취소'), tone: 'dim' },
}
const mark = (state: string) => STATE_MARK[state] ?? { mark: '?', label: state, tone: 'plain' as Tone }

const ACTIVE = new Set(['RESEARCHING', 'DESIGNING', 'PREVIEWING', 'IMPLEMENTING', 'VERIFYING', 'READY_TO_MERGE', 'MERGING', 'RETRY'])
const WAITING = new Set(['PENDING', 'READY', 'AWAITING_APPROVAL'])
const RUNNING_STATES: Record<string, string> = { RESEARCHING: 'research', DESIGNING: 'design', PREVIEWING: 'preview', IMPLEMENTING: 'implement' }

const inFilter = (t: SnapTask, f: QueueFilter, runs: Run[] = []) =>
  f === 'all' ||
  (f === 'active' && (ACTIVE.has(t.state) || reviewing(t, runs))) ||
  (f === 'waiting' && !reviewing(t, runs) && (WAITING.has(t.state) || t.decisions_open.length > 0)) ||
  (f === 'blocked' && t.state === 'BLOCKED') ||
  (f === 'done' && (t.state === 'COMPLETED' || t.state === 'CANCELLED'))

// ---------------------------------------------------------------- 정규화

const listOf = <T>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : [])
const normalizeView = (v: unknown): View => {
  const x = (v && typeof v === 'object' ? v : {}) as Partial<View>
  return {
    tab: TABS.includes(x.tab as Tab) ? (x.tab as Tab) : 'overview',
    layout: (['auto', 'mini', 'compact', 'wide'] as const).includes(x.layout as Layout) ? (x.layout as Layout) : null,
    palette: asPalette(x.palette),
    filter: FILTERS.includes(x.filter as QueueFilter) ? (x.filter as QueueFilter) : 'all',
    taskMode: x.taskMode === 'timeline' ? 'timeline' : 'list',
    expanded: typeof x.expanded === 'string' ? x.expanded : null,
    errorsOnly: x.errorsOnly === true,
    showDone: x.showDone === true,
    showDoneTasks: x.showDoneTasks === true,
    showAllAway: x.showAllAway === true,
    pendingRevise: x.pendingRevise && typeof x.pendingRevise === 'object' && typeof x.pendingRevise.text === 'string' ? x.pendingRevise : null,
    pendingComment: x.pendingComment && typeof x.pendingComment === 'object' && typeof x.pendingComment.text === 'string' ? x.pendingComment : null,
    lastAction: typeof x.lastAction === 'string' ? x.lastAction : null,
  }
}

/** 스냅샷 텍스트를 검사한다. 스키마가 다르면 읽지 않는다(필드 뜻이 달라졌을 수 있다). */
const parseSnapshot = (text: string): { snap: Snapshot } | { error: string } => {
  let data: unknown
  try {
    data = JSON.parse(text)
  } catch (err) {
    return { error: trUi`스냅샷 JSON이 손상됐다: ${err instanceof Error ? err.message : String(err)}` }
  }
  const s = data as Partial<Snapshot> | null
  if (!s || typeof s !== 'object' || s.schema !== 'autonomous-dashboard') return { error: trUi('스냅샷 형식이 아니다') }
  if (s.schema_version !== SCHEMA_VERSION) {
    return { error: trUi`스냅샷 스키마 v${String(s.schema_version)}를 이 Mod(v${SCHEMA_VERSION})가 모른다. sched.py와 Mod를 같은 버전으로 맞춘다` }
  }
  if (!Array.isArray(s.tasks) || !s.project || !s.slots) return { error: trUi('스냅샷 필수 필드가 없다') }
  return { snap: { ...s, decisions: listOf(s.decisions), notes: listOf(s.notes), backlog: listOf(s.backlog), events: listOf(s.events), integration_log: listOf(s.integration_log), anomalies: listOf(s.anomalies) } as Snapshot }
}

// ---------------------------------------------------------------- 에이전트 ↔ 작업 연결

const MARKER = /^\s*\[auto-task id=([A-Za-z0-9][A-Za-z0-9_.-]{0,63}) pool=(research|design|review|preview|implement|verify|merge) attempt=(\d{1,6})\]/m

/** 지시문 앞부분의 marker만 믿는다. 역할 이름이 같다는 이유로 작업을 추측해 잇지 않는다. */
const parseMarker = (prompt: string): { task: string; pool: string; attempt: number } | null => {
  const m = MARKER.exec(prompt.slice(0, 600))
  return m && m[1] && m[2] ? { task: m[1], pool: m[2], attempt: Number(m[3]) } : null
}

/** 상한을 넘으면 끝난 것부터, 그다음 대기, 마지막에 실행 중인 것을 오래된 순으로 버린다. */
const upsertRun = (runs: Run[], run: Run, max = 60): Run[] => {
  const all = [...runs.filter(r => r.agentId !== run.agentId), run]
  for (const drop of [(r: Run) => r.status !== 'running' && r.status !== 'idle', (r: Run) => r.status === 'idle', () => true]) {
    while (all.length > max) {
      const i = all.findIndex(drop)
      if (i < 0) break
      all.splice(i, 1)
    }
  }
  return all
}

/** 스케줄러 슬롯을 차지한 작업 중 이 세션에서 실행이 관측되지 않은 것. 배정과 실제 실행을 구분해 보여 준다. */
const GHOST_GRACE_MS = 60_000
/** 슬롯은 잡혔는데 이 세션에서 실행이 안 보이는 작업. now를 주면 잡은 지 1분 안은 빼다(manager가 에이전트를 띄우는 중). */
const unobservedHolders = (snap: Snapshot | null, runs: Run[], now?: number) =>
  (snap?.tasks ?? []).filter(t => {
    if (!RUNNING_STATES[t.state] || runs.some(r => r.status === 'running' && r.task === t.id && r.pool === RUNNING_STATES[t.state])) return false
    const since = now === undefined ? null : ms(t.updated)
    return !(since !== null && now !== undefined && now - since >= 0 && now - since < GHOST_GRACE_MS)
  })

// ---------------------------------------------------------------- 민감 정보 마스킹

const SECRETS: [RegExp, string][] = [
  [/\bsk-[A-Za-z0-9_-]{12,}/g, 'sk-***'],
  [/\b(gh[pousr]_[A-Za-z0-9]{12,})/g, 'gh*_***'],
  [/\bAKIA[0-9A-Z]{12,}/g, 'AKIA***'],
  [/\b(xox[abpr]-[A-Za-z0-9-]{8,})/g, 'xox*-***'],
  [/(authorization:\s*)(bearer|basic)\s+[^\s"'`]+/gi, '$1$2 ***'],
  [/\b(bearer)\s+[A-Za-z0-9._~+/=-]{12,}/gi, '$1 ***'],
  [/\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)(\s*[=:]\s*)("[^"]*"|'[^']*'|\S+)/gi, '$1$2***'],
  [/-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----/g, '[private key]'],
]
const redact = (s: string) => SECRETS.reduce((t, [re, to]) => t.replace(re, to), s)
const stripControl = (s: string) => s.replace(/[\u0000-\u0008\u000b-\u001f\u007f\u001b]/g, '')

const base = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() ?? p

/** 도구 호출 한 줄 요약. 기본은 이름과 파일 이름만 보이고, masked면 명령 앞부분을 마스킹해 보인다. */
const toolSummary = (tool: string, input: Record<string, unknown>, detail: 'names' | 'masked') => {
  const file = typeof input.file_path === 'string' ? input.file_path : typeof input.path === 'string' ? input.path : null
  if (file) return `${tool} ${base(file)}`
  if (detail === 'masked' && typeof input.command === 'string') return `${tool} ${fit(redact(stripControl(input.command)).replace(/\s+/g, ' '), 48)}`
  return tool
}

// ---------------------------------------------------------------- 문자 폭 (한글·한자·전각은 2칸)

const WIDE: [number, number][] = [
  [0x1100, 0x115f], [0x2e80, 0x303e], [0x3041, 0x33ff], [0x3400, 0x4dbf], [0x4e00, 0x9fff], [0xa000, 0xa4cf],
  [0xac00, 0xd7a3], [0xf900, 0xfaff], [0xfe30, 0xfe4f], [0xff00, 0xff60], [0xffe0, 0xffe6], [0x1f300, 0x1f64f],
  [0x1f900, 0x1f9ff], [0x20000, 0x3fffd],
]
const charWidth = (cp: number) => {
  if (cp === 0 || (cp >= 0x300 && cp <= 0x36f) || cp === 0x200b || (cp >= 0xfe00 && cp <= 0xfe0f)) return 0
  return WIDE.some(([a, b]) => cp >= a && cp <= b) ? 2 : 1
}
const strWidth = (s: string) => [...s].reduce((n, ch) => n + charWidth(ch.codePointAt(0) ?? 0), 0)

/** 칸 폭에 맞게 자른다. 잘랐으면 끝에 …를 붙인다. */
const fit = (s: string, width: number) => {
  if (width <= 0) return ''
  if (strWidth(s) <= width) return s
  let out = ''
  let used = 0
  for (const ch of s) {
    const w = charWidth(ch.codePointAt(0) ?? 0)
    if (used + w > width - 1) break
    out += ch
    used += w
  }
  return out + '…'
}
const pad = (s: string, width: number) => {
  const t = fit(s, width)
  return t + ' '.repeat(Math.max(0, width - strWidth(t)))
}
const lineWidth = (l: Line) => l.reduce((n, s) => n + strWidth(s.text), 0)

/** 줄 전체를 폭에 맞춘다. 앞 조각부터 남기고 넘치는 조각을 자른다. */
const fitLine = (l: Line, width: number): Line => {
  const out: Line = []
  let room = width
  for (const s of l) {
    if (room <= 0) break
    const w = strWidth(s.text)
    if (w <= room) {
      out.push(s)
      room -= w
    } else {
      out.push({ ...s, text: fit(s.text, room) })
      room = 0
    }
  }
  return out
}

// ---------------------------------------------------------------- 레이아웃

const pickLayout = (setting: Layout, placement: string, columns: number): 'mini' | 'compact' | 'wide' => {
  if (setting !== 'auto') return setting
  if (placement === 'inline' || placement === 'widget') return 'mini'
  return columns >= 100 ? 'wide' : 'compact'
}

// ---------------------------------------------------------------- 시간

const ms = (iso: string | null | undefined) => {
  if (!iso) return null
  const t = Date.parse(iso)
  return Number.isNaN(t) ? null : t
}
const fmtDur = (msec: number) => {
  const s = Math.max(0, Math.round(msec / 1000))
  if (s < 60) return `${s}s`
  if (s < 3600) return `${Math.floor(s / 60)}m${String(s % 60).padStart(2, '0')}s`
  return `${Math.floor(s / 3600)}h${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}m`
}
const ago = (msec: number | null, now: number) => (msec === null ? '?' : trUi`${fmtDur(now - msec)} 전`)
const short = (sha: string | null | undefined, n = 7) => (sha ? sha.slice(0, n) : '-')

// ---------------------------------------------------------------- 명령


const TAB_WORDS: Record<string, [Tab, TaskMode | null]> = {
  status: ['overview', null], overview: ['overview', null], tasks: ['tasks', null], queue: ['tasks', 'list'],
  timeline: ['tasks', 'timeline'], agents: ['agents', null], decisions: ['decisions', null], git: ['git', null],
  metrics: ['git', null], errors: ['activity', null], activity: ['activity', null], commands: ['commands', null],
  backlog: ['backlog', null], todo: ['backlog', null], models: ['models', null],
}
const version = (w: string | undefined) => {
  if (w === undefined) return null
  const m = /^v?(\d{1,4})$/.exec(w)
  return m ? Number(m[1]) : NaN
}
const ID = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/

const HELP = [
  trUi('/asterbraid                       관제 Pane 열기 (open과 같다)'),
  trUi('/asterbraid close                 Pane만 닫는다. 개발은 계속된다'),
  trUi('/asterbraid status|tasks|agents|decisions|git|activity|commands   해당 탭 (queue·timeline·metrics·errors도 된다)'),
  trUi('/asterbraid preview [ID [vN]]     브라우저로 미리보기 대시보드 / 작업의 최신·특정 버전 열기'),
  trUi('/asterbraid models                서브에이전트 모델·프리셋 설정'),
  trUi('/asterbraid refresh               스냅샷을 다시 만들고 읽는다'),
  '/asterbraid layout auto|mini|compact|wide',
  trUi('/asterbraid approve ID vN         사용자가 본 버전 승인 (해시를 함께 기록)'),
  trUi('/asterbraid revise ID vN 피드백    수정 요청'),
  trUi('/asterbraid decide D-ID KEY [메모] 사용자 결정 기록'),
  trUi('/asterbraid pause [사유] | resume  새 배정만 멈춤 / 재개 (실행 중인 에이전트는 계속)'),
  '/asterbraid limit POOL N | priority ID N',
  trUi('/asterbraid unblock ID            보류 해제 (sched.py가 재작업·준비 상태로 되돌린다)'),
  trUi('/asterbraid away [previews] | back  자리 비움(화면·방향 결정은 추천안, previews면 미리보기도 자동 승인) / 복귀'),
  trUi('/asterbraid rate 1|2|5|10         화면 갱신 간격(초)'),
  trUi`/asterbraid palette ${PALETTES.join('|')}   색: ${PALETTES.map(p => PALETTE_LABEL[p]).join(' / ')}`,
  trUi('/asterbraid review off|deep|ask   설계 검토(deep 설계를 다른 검토자가 PASS해야 구현) 끔 / 켬 / 매번 묻기'),
]

/** 갱신 간격 단계(초). − + 버튼은 한 단계씩 움직이고 끝에서 멈춘다. */
const RATES = [1, 2, 5, 10] as const
const stepRate = (cur: number, dir: 1 | -1): number => {
  const i = RATES.findIndex(r => r >= cur)
  const at = i < 0 ? RATES.length - 1 : i
  return RATES[Math.min(RATES.length - 1, Math.max(0, at + dir))] ?? cur
}

const parseCommand = (args: string): Action => {
  const words = args.trim().split(/\s+/).filter(Boolean)
  const [head, ...rest] = words
  if (!head || head === 'open') return { kind: 'open' }
  if (head === 'close') return { kind: 'close' }
  if (head === 'help') return { kind: 'help' }
  if (head === 'refresh') return { kind: 'refresh' }
  const tw = TAB_WORDS[head]
  if (tw) return { kind: 'tab', tab: tw[0], mode: tw[1] }
  if (head === 'layout') {
    const l = rest[0] as Layout
    return ['auto', 'mini', 'compact', 'wide'].includes(l) ? { kind: 'layout', layout: l } : { kind: 'error', message: trUi('layout은 auto|mini|compact|wide다') }
  }
  if (head === 'preview') {
    const [task, v] = rest
    if (task !== undefined && !ID.test(task)) return { kind: 'error', message: trUi`작업 ID 형식이 아니다: ${task}` }
    const n = version(v)
    if (Number.isNaN(n)) return { kind: 'error', message: trUi`버전은 v2처럼 쓴다: ${v}` }
    return { kind: 'preview', task: task ?? null, version: n }
  }
  if (head === 'approve' || head === 'revise') {
    const [task, v, ...fb] = rest
    if (!task || !ID.test(task)) return { kind: 'error', message: trUi`${head} 뒤에 작업 ID를 쓴다` }
    const n = version(v)
    if (n === null || Number.isNaN(n)) return { kind: 'error', message: trUi`${head}는 사용자가 본 버전을 함께 쓴다: /asterbraid ${head} ${task} v2` }
    if (head === 'approve') return { kind: 'approve', task, version: n }
    const feedback = fb.join(' ').trim()
    return feedback ? { kind: 'revise', task, version: n, feedback } : { kind: 'error', message: trUi('수정 요청 내용을 쓴다') }
  }
  if (head === 'decide') {
    const [id, choice, ...note] = rest
    if (!id || !ID.test(id) || !choice) return { kind: 'error', message: trUi('/asterbraid decide D-1 A [메모]') }
    return { kind: 'decide', id, choice, note: note.join(' ') }
  }
  if (head === 'unblock') {
    const [task] = rest
    return task && ID.test(task) ? { kind: 'unblock', task } : { kind: 'error', message: '/asterbraid unblock ID' }
  }
  if (head === 'away') return { kind: 'away', previews: rest[0] === 'previews' || rest[0] === '--previews' }
  if (head === 'back') return { kind: 'back' }
  if (head === 'rate') {
    const k = Number(rest[0])
    return (RATES as readonly number[]).includes(k) ? { kind: 'rate', seconds: k } : { kind: 'error', message: '/asterbraid rate 1|2|5|10' }
  }
  if (head === 'palette') {
    const p = (PALETTES as readonly string[]).includes(rest[0] ?? '') ? (rest[0] as Palette) : null
    return p ? { kind: 'palette', palette: p } : { kind: 'error', message: `/asterbraid palette ${PALETTES.join('|')}` }
  }
  if (head === 'review') {
    const m = rest[0] ?? ''
    return (REVIEW_MODES as readonly string[]).includes(m) ? { kind: 'reviewMode', mode: m } : { kind: 'error', message: '/asterbraid review off|deep|ask' }
  }
  if (head === 'pause') return { kind: 'pause', reason: rest.join(' ') }
  if (head === 'resume') return { kind: 'resume' }
  if (head === 'limit') {
    const [pool, n] = rest
    const k = Number(n)
    return pool && [...POOLS, 'verify'].includes(pool as never) && Number.isInteger(k) && k >= 1 && k <= 16
      ? { kind: 'limit', pool, n: k }
      : { kind: 'error', message: '/asterbraid limit research|design|preview|implement|verify N(1~16)' }
  }
  if (head === 'priority') {
    const [task, n] = rest
    const k = Number(n)
    return task && ID.test(task) && Number.isInteger(k) && Math.abs(k) <= 1000
      ? { kind: 'priority', task, n: k }
      : { kind: 'error', message: '/asterbraid priority ID N' }
  }
  return { kind: 'error', message: trUi`모르는 명령: ${head}. /asterbraid help` }
}

const canReviseAutoPreview = (t: SnapTask, version: number) =>
  t.state !== 'CANCELLED' && t.preview.approved === version && t.preview.versions[t.preview.versions.length - 1]?.n === version

/**
 * 상태를 바꾸는 행동을 sched.py 인수로 바꾼다. 스냅샷에서 대상과 버전·해시를 확인하고, 없는 대상은 거부한다.
 * 실제 규칙(상태 전이, 이미 응답한 결정 등)은 sched.py가 다시 검사한다.
 */
const schedArgs = (a: Action, snap: Snapshot | null): { args: string[] } | { error: string } => {
  const task = (id: string) => snap?.tasks.find(t => t.id === id)
  switch (a.kind) {
    case 'approve':
    case 'revise': {
      const t = task(a.task)
      if (!t) return { error: trUi`스냅샷에 작업이 없다: ${a.task}` }
      if (t.state !== 'AWAITING_APPROVAL' && !(a.kind === 'revise' && a.version !== null && canReviseAutoPreview(t, a.version)
        && snap?.away_log?.some(x => x.kind === 'preview' && x.key === t.id && x.version === a.version))) return { error: trUi`${a.task}는 승인 대기가 아니다(${t.state})` }
      const v = t.preview.versions.find(x => x.n === a.version)
      if (!v) return { error: trUi`${a.task} v${a.version}이 없다. 있는 버전: ${t.preview.versions.map(x => `v${x.n}`).join(', ')}` }
      const latest = t.preview.versions[t.preview.versions.length - 1]
      if (latest && v.n !== latest.n) return { error: trUi`v${v.n}이 아니라 v${latest.n}이 최신이다. v${latest.n}을 보고 다시 판단한다` }
      // 자유 입력은 --옵션=값으로 붙여 보낸다. -로 시작해도 argparse가 옵션으로 읽지 않는다
      return a.kind === 'approve'
        ? { args: ['approve', a.task, '--version', String(v.n), '--sha', v.sha256.slice(0, 16), '--by', 'tui'] }
        : { args: ['revise', a.task, '--version', String(v.n), `--feedback=${a.feedback}`, '--by', 'tui'] }
    }
    case 'comment': {
      const d = snap?.decisions.find(x => x.id === a.id)
      if (!d) return { error: trUi`스냅샷에 결정이 없다: ${a.id}` }
      if (d.state !== 'OPEN') return { error: trUi`${a.id}는 이미 ${d.state}다` }
      if (!a.note.trim()) return { error: trUi('의견을 쓴다') }
      return { args: ['decide', 'comment', a.id, `--note=${a.note.trim()}`, '--by=tui'] }
    }
    case 'decide': {
      const d = snap?.decisions.find(x => x.id === a.id)
      if (!d) return { error: trUi`스냅샷에 결정이 없다: ${a.id}` }
      if (d.state !== 'OPEN') return { error: trUi`${a.id}는 이미 ${d.state}다` }
      if (!d.options.some(o => o.key === a.choice)) return { error: trUi`선택지가 아니다: ${a.choice} (${d.options.map(o => o.key).join(', ')})` }
      return { args: ['decide', 'answer', a.id, `--choice=${a.choice}`, '--by', 'tui', ...(a.note ? [`--note=${a.note}`] : [])] }
    }
    case 'unblock': {
      const t = task(a.task)
      if (!t) return { error: trUi`스냅샷에 작업이 없다: ${a.task}` }
      if (t.state !== 'BLOCKED') return { error: trUi`${a.task}는 보류 상태가 아니다(${t.state})` }
      return { args: ['unblock', a.task, '--reason=TUI에서 보류 해제'] }
    }
    case 'away':
      return { args: ['away', ...(a.previews ? ['--previews'] : []), '--reason=TUI에서 자리 비움'] }
    case 'back':
      return { args: ['back'] }
    case 'awayReview': {
      const e = pendingAway(snap).find(x => x.key === a.key)
      if (!e) return { error: trUi`확인할 자동 결정이 없다: ${a.key}` }
      if (a.redo && e.kind !== 'decision') return { error: trUi('미리보기는 다시 정하기를 지원하지 않는다. manager에게 수정을 요청한다') }
      return { args: ['away-review', a.key, a.redo ? '--redo' : '--keep'] }
    }
    case 'reviewMode':
      return (REVIEW_MODES as readonly string[]).includes(a.mode) ? { args: ['review-mode', a.mode] } : { error: trUi`설계 검토 설정은 ${REVIEW_MODES.join('|')}다` }
    case 'pause':
      return { args: ['pause', `--reason=${a.reason || 'TUI에서 일시 중지'}`] }
    case 'resume':
      return { args: ['resume'] }
    case 'limit':
      return { args: ['limit', a.pool, String(a.n)] }
    case 'priority':
      return task(a.task) ? { args: ['priority', a.task, String(a.n)] } : { error: trUi`스냅샷에 작업이 없다: ${a.task}` }
    default:
      return { error: trUi('상태를 바꾸는 명령이 아니다') }
  }
}

const launcherArgv = (launcher: string): string[] =>
  launcher === 'python' ? ['python'] : launcher === 'python3' ? ['python3'] : launcher === 'py' ? ['py', '-3'] : ['uv', 'run', '--no-project', '--offline', 'python']

// ---------------------------------------------------------------- 경로와 브라우저

const norm = (p: string) => p.replace(/\\/g, '/').replace(/\/+$/, '')

const isAbsolute = (p: string) => /^([A-Za-z]:)?[\\/]/.test(p)
/** base 기준으로 rel을 잇고 `.`·`..`를 정리한다. rel이 절대 경로면 rel을 쓴다. 구분자는 /. */
const joinPath = (base: string, rel: string) => {
  const raw = isAbsolute(rel) ? norm(rel) : `${norm(base)}/${rel.replace(/\\/g, '/')}`
  const drive = /^[A-Za-z]:/.exec(raw)?.[0] ?? ''
  const out: string[] = []
  for (const part of raw.slice(drive.length).split('/')) {
    if (part === '' || part === '.') continue
    if (part === '..') out.pop()
    else out.push(part)
  }
  return `${drive}/${out.join('/')}`
}
/** 상위 폴더. 드라이브·파일 시스템 루트면 null. */
const parentDir = (p: string) => {
  const n = joinPath(p, '.')
  const drive = /^[A-Za-z]:/.exec(n)?.[0] ?? ''
  const rest = n.slice(drive.length)
  if (rest === '/') return null
  const cut = rest.lastIndexOf('/')
  return drive + (cut === 0 ? '/' : rest.slice(0, cut))
}
/** linked worktree의 `.git` 파일(`gitdir: …`)에서 git 폴더를 읽는다. */
const gitdirOf = (gitFile: string, dir: string) => {
  const m = /^gitdir:\s*(.+?)\s*$/m.exec(gitFile)
  return m?.[1] ? joinPath(dir, m[1]) : null
}
/** 같은 폴더이거나 그 아래인지. Windows는 대소문자를 가리지 않는다. */
const isInside = (child: string, parent: string, caseless: boolean) => {
  const c = caseless ? norm(child).toLowerCase() : norm(child)
  const p = caseless ? norm(parent).toLowerCase() : norm(parent)
  return c === p || c.startsWith(p + '/')
}

const isPreviewFile = (file: string) => /\.html?$/i.test(file)
/** Pane에서 열어 볼 AI 문서(설계·조사 노트). 저장소 기준 상대 경로가 docs/asterbraid/ 안의 .md일 때만 전체 경로를 준다. */
const docPath = (root: string, rel: string): string | null => {
  const full = joinPath(root, rel)
  return /\.md$/i.test(rel) && isInside(full, joinPath(root, 'docs/asterbraid'), false) ? full : null
}

/** 열 미리보기 파일. 작업이 없으면 대시보드, 버전이 없으면 최신 버전. */
const previewTarget = (snap: Snapshot | null, task: string | null, version: number | null): { file: string; label: string } | { error: string } => {
  if (!snap) return { error: trUi('스케줄러 스냅샷이 없다. /asterbraid refresh') }
  if (!task) return { file: snap.dashboard_html, label: trUi('미리보기 대시보드') }
  const t = snap.tasks.find(x => x.id === task)
  if (!t) return { error: trUi`작업이 없다: ${task}` }
  const vs = t.preview.versions
  if (vs.length === 0) return { error: trUi`${task}에 등록된 미리보기가 없다` }
  const v = version === null ? vs[vs.length - 1] : vs.find(x => x.n === version)
  if (!v) return { error: trUi`${task} v${version}이 없다. 있는 버전: ${vs.map(x => `v${x.n}`).join(', ')}` }
  if (!isPreviewFile(v.file)) return { error: trUi`.html/.htm 미리보기만 연다(OS 기본 프로그램으로 다른 형식을 실행하지 않는다): ${v.file}` }
  return { file: v.file, label: `${task} v${v.n}` }
}

/**
 * 기본 브라우저로 파일을 여는 명령 후보(앞에서부터 시도). 셸을 거치지 않는다.
 * Windows는 설정의 PATH에 C:\\Windows가 빠져 있어도 열리게 절대 경로를 다음 후보로 둔다.
 */
const openerArgv = (sysname: string, file: string): string[][] | null => {
  if (sysname === 'Windows_NT') {
    const f = file.replace(/\//g, '\\')
    return [['explorer.exe', f], ['C:\\Windows\\explorer.exe', f]]
  }
  if (sysname === 'Darwin') return [['open', file]]
  if (sysname === 'Linux' || sysname.endsWith('BSD')) return [['xdg-open', file]]
  return null
}

// ---------------------------------------------------------------- 요약

const runningRuns = (runs: Run[]) => runs.filter(r => r.status === 'running')

/** `$.agent.list()`의 한 줄 중 여기서 쓰는 것. */

/**
 * Claude Code가 보고한 에이전트 목록으로 실행 기록을 맞춘다.
 * 팀원은 일을 마쳐도 taskStatus가 running으로 남으니 status(idle)를 본다. 목록에 없는 것은 그대로 둔다(끝은 agent.report로 안다).
 */
const applyAgentList = (runs: Run[], agents: readonly AgentSeen[], now: number): Run[] => {
  const byId = new Map(agents.map(a => [a.id, a]))
  return runs.map(r => {
    if (r.status !== 'running' && r.status !== 'idle') return r
    const a = byId.get(r.agentId)
    // 실행 중인데 목록에 없으면 그대로 둔다(격리 실행 등은 목록에 안 보일 수 있다. 끝은 agent.report로 안다).
    // 일을 마치고 기다리던 팀원이 목록에서 사라졌으면 끝난 것이다
    if (!a) return r.status === 'idle' ? { ...r, status: 'completed', endedMs: r.endedMs ?? now } : r
    const tokens = typeof a.tokenCount === 'number' ? a.tokenCount : r.tokens
    const end = a.status === 'completed' || a.taskStatus === 'completed' ? 'completed'
      : a.status === 'failed' || a.taskStatus === 'failed' ? 'failed'
      : a.status === 'killed' || a.taskStatus === 'killed' ? 'stopped' : null
    if (end) return { ...r, tokens, status: end, endedMs: now }
    const status: Run['status'] = a.status === 'idle' || a.status === 'waiting' ? 'idle' : 'running'
    return { ...r, tokens, status, endedMs: status === 'idle' ? (r.status === 'idle' ? r.endedMs : now) : null, lastActiveMs: status === 'running' && r.status === 'idle' ? now : r.lastActiveMs }
  })
}
/** turn.complete는 한 번의 일을 마친 관측이다. 팀원은 다시 불릴 수 있으므로 종료가 아닌 대기로 둔다. */
const applyTurnComplete = (runs: Run[], agentId: string, now: number): Run[] =>
  runs.map(r => r.agentId === agentId && r.status === 'running' ? { ...r, status: 'idle', endedMs: now } : r)

/**
 * turn.complete를 놓친 실행(리로드 전, 다른 경로로 끝남)을 스케줄러 기록으로만 정리한다.
 * 작업이 완료·취소됐거나, 설계 검토 판정이 그 검토 실행이 시작된 뒤에 기록됐으면 일을 마친 것이다(대기로 둔다).
 * 목록에 없다는 이유만으로는 끝난 것으로 보지 않는다(격리 실행은 목록에 안 보일 수 있다). 판정 뒤 다시 시작한 검토는 그대로 둔다.
 */
const settleBySnapshot = (runs: Run[], snap: Snapshot | null, now: number): Run[] => {
  if (!snap) return runs
  const byId = new Map(snap.tasks.map(t => [t.id, t]))
  let changed = false
  const next = runs.map(r => {
    const t = r.status === 'running' && r.task ? byId.get(r.task) : undefined
    if (!t) return r
    const reviewedAt = r.pool === 'review' ? ms(t.design_review?.at ?? null) : null
    const done = isDone(t) || (reviewedAt !== null && reviewedAt >= r.startedMs)
    if (!done) return r
    changed = true
    return { ...r, status: 'idle' as const, endedMs: now }
  })
  return changed ? next : runs
}

const slotUsed = (snap: Snapshot) => POOLS.reduce((n, p) => n + (snap.slots[p]?.used ?? 0), 0)
/** 사용자가 답할 결정. 의견을 남긴 결정은 manager 차례라 빼고 reviewingDecisions로 따로 보인다(Silo). */
const openDecisions = (snap: Snapshot | null): Decision[] => (snap?.decisions ?? []).filter(d => d.state === 'OPEN' && !d.comments?.length)
const reviewingDecisions = (snap: Snapshot | null): Decision[] => (snap?.decisions ?? []).filter(d => d.state === 'OPEN' && !!d.comments?.length)
const awaiting = (snap: Snapshot | null) => (snap?.tasks ?? []).filter(t => t.state === 'AWAITING_APPROVAL')
/** 자리 비운 동안 추천안으로 정했고 사용자가 아직 확인하지 않은 것. */
const pendingAway = (snap: Snapshot | null): AwayEntry[] => (snap?.away_log ?? []).filter(x => x.reviewed === null)

/**
 * 자리 비운 동안 정한 것 하나. 고른 안은 자르지 않고 줄바꿈해 보이고, 펼치면 질문·다른 안·추천 이유·묶인 작업을 보인다
 * (다시 정할지 판단하려면 다른 안도 봐야 한다).
 */
const awayLines = (snap: Snapshot | null, e: AwayEntry, width: number, open: boolean): Line[] => {
  const w = Math.max(16, width - 4)
  const out: Line[] = []
  const wrap = (text: string, tone: Tone = 'plain', lines = 3) => wrapText(text, w, lines).forEach(t => out.push([{ text: `    ${t}`, tone }]))
  if (e.kind === 'decision') {
    const d = snap?.decisions.find(x => x.id === e.key)
    const pick = d?.options.find(o => o.key === (e.choice ?? d?.choice))
    out.push([{ text: trUi`결정 ${e.key} `, bold: true }, { text: d?.title ?? e.text }])
    wrap(pick ? `→ ${pick.key}: ${pick.label}` : `→ ${e.text}`, 'ok')
    if (open && d) {
      wrap(trUi`질문: ${d.question}`, 'dim', 4)
      for (const o of d.options.filter(o => o.key !== pick?.key)) wrap(trUi`다른 안 ${o.key}: ${o.label}${o.cons ? trUi` (단점: ${o.cons})` : ''}`, 'dim')
      if (d.why) wrap(trUi`추천 이유: ${d.why}`, 'dim')
      out.push([{ text: trUi`    종류 ${d.kind} · 작업 ${d.tasks.join(', ') || '-'}`, tone: 'dim' }])
    }
  } else {
    const t = snap?.tasks.find(x => x.id === e.key)
    out.push([{ text: trUi`미리보기 ${e.key} `, bold: true }, { text: t?.title ?? e.text }])
    wrap(trUi`→ v${e.version ?? t?.preview.approved ?? '?'} 자동 승인`, 'ok', 1)
  }
  return out.map(l => fitLine(l, width))
}

/** 이 실행의 작업에서 같은 단계가 몇 번째인지(스냅샷 이벤트 기준). 모르면 null. */
const poolRound = (snap: Snapshot | null, r: Run): number | null => {
  if (!snap || !r.task || !r.pool || r.attempt === null) return null
  const n = snap.events.filter(e => e.task === r.task && e.pool === r.pool && (e.attempt ?? 0) <= (r.attempt ?? 0)).length
  return n || null
}

/**
 * 대기(idle) 팀원이 더 쓰일 일이 없는지: 자기 작업이 완료·취소됐고, 그 작업에 기대는 작업도 모두 끝났다.
 * 예: 계약 설계 architect는 계약을 쓰는 구현들이 끝날 때까지 다시 불릴 수 있다.
 */
const retired = (snap: Snapshot | null, r: Run): boolean => {
  if (r.status !== 'idle' || !snap || !r.task) return false
  const over = (id: string) => ['COMPLETED', 'CANCELLED'].includes(snap.tasks.find(t => t.id === id)?.state ?? '')
  return over(r.task) && snap.tasks.filter(t => t.deps.includes(r.task ?? '')).every(t => over(t.id))
}

/** 작업별 토큰 기록에 지금 실행들을 더한다(같은 에이전트는 최신 값으로). */
const mergeTaskTokens = (stored: TaskTokens, runs: Run[]): TaskTokens => {
  const out: TaskTokens = {}
  for (const [k, v] of Object.entries(stored ?? {})) out[k] = { ...v }
  for (const r of runs) {
    if (!r.task) continue
    const t = (out[r.task] ??= {})
    t[r.agentId] = r.tokens ?? t[r.agentId] ?? null
  }
  return out
}

const taskTokenSummary = (tok: TaskTokens, task: string) => {
  const by = Object.values(tok[task] ?? {})
  return by.length ? { tokens: by.reduce<number>((n, x) => n + (x ?? 0), 0), agents: by.length, partial: by.some(x => x === null) } : null
}

/** 완료율은 작업 수 기준이다. 작업 크기가 달라 공수 진행률이 아니다. */
const progress = (snap: Snapshot) => {
  const live = snap.tasks.filter(t => t.state !== 'CANCELLED').length
  return { done: snap.completed, of: live, pct: live ? Math.round((snap.completed / live) * 100) : null }
}

/** 상태 줄 한 줄. 기호만 쓰지 않고 낱말로 쓴다(기호만으로는 뜻을 알기 어렵다). */
const statusText = (snap: Snapshot | null, meta: SnapMeta, runs: Run[], warns: Anomaly[] = []) => {
  if (!snap) return meta.error ? trUi`자율 · ${fit(meta.error, 40)}` : trUi('자율 · 상태 없음')
  const p = progress(snap)
  const blocked = snap.counts.BLOCKED ?? 0
  const parts = [trUi`자율 완료 ${p.done}/${p.of}`, trUi`실행 ${runningRuns(runs).length}/배정 ${slotUsed(snap)}`]
  const wait = awaiting(snap).length + openDecisions(snap).length
  if (wait) parts.push(trUi`답 필요 ${wait}`)
  if (blocked) parts.push(trUi`보류 ${blocked}`)
  if (warns.length) parts.push(trUi`경고 ${warns.length}`)
  if (snap.paused) parts.push(trUi('일시 중지'))
  if (meta.stale) parts.push(trUi('갱신 실패'))
  return parts.join(' · ')
}

/** 지금 무엇이 흐름을 막는지. 스냅샷의 숫자만으로 정한다(추측하지 않는다). */
const bottlenecks = (snap: Snapshot): string[] => {
  const c = (s: string) => snap.counts[s] ?? 0
  const out: string[] = []
  const impl = snap.slots.implement
  const readyWaiting = snap.tasks.filter(t => (t.state === 'READY' || t.state === 'RETRY') && t.waiting?.includes('슬롯')).length
  if (impl && readyWaiting > 0) out.push(trUi`구현 슬롯 ${impl.used ?? 0}/${impl.limit} 가득, 준비된 작업 ${readyWaiting}개 대기`)
  const verify = snap.slots.verify
  if (verify && c('VERIFYING') > verify.limit) out.push(trUi`검증 대기 ${c('VERIFYING')}개 > 검증 슬롯 ${verify.limit}`)
  if (c('READY_TO_MERGE') > 1) out.push(trUi`통합 대기 ${c('READY_TO_MERGE')}개 (통합은 한 번에 하나)`)
  const userWait = awaiting(snap).length + openDecisions(snap).length
  if (userWait > 0) out.push(trUi`사용자 검토·결정 대기 ${userWait}건`)
  if (c('BLOCKED') > 0) out.push(trUi`보류 ${c('BLOCKED')}개`)
  if (snap.paused) out.push(trUi`새 배정 일시 중지: ${snap.paused.reason}`)
  return out
}

const changes = (before: Snapshot | null, after: Snapshot): string[] => {
  if (!before) return []
  const was = new Map(before.tasks.map(t => [t.id, t.state]))
  const out: string[] = []
  for (const t of after.tasks) {
    if (was.get(t.id) === t.state) continue
    if (t.state === 'AWAITING_APPROVAL') out.push(trUi`${t.id} 미리보기 검토 대기`)
    if (t.state === 'BLOCKED') out.push(trUi`${t.id} 보류: ${fit(t.reason, 40)}`)
  }
  const open = new Set(openDecisions(before).map(d => d.id))
  for (const d of openDecisions(after)) if (!open.has(d.id)) out.push(trUi`${d.id} 결정 필요: ${fit(d.title, 30)}`)
  return out
}

// ---------------------------------------------------------------- 이상 감지 (판단하지 않고 숫자로만 경고한다)

const REPEAT_FAILS = 3

/** 도구 호출 묶음을 실행 기록에 더한다. 연속 실패는 묶음 안의 순서를 따른다. */
const applyBatch = (r: Run, b: ToolBatch): Run => ({
  ...r,
  tools: r.tools + b.count,
  lastTool: b.last || r.lastTool,
  errors: r.errors + b.errors,
  lastActiveMs: Math.max(r.lastActiveMs, b.lastAt),
  failStreak: b.allFailed ? r.failStreak + b.tailFails : b.tailFails,
})
const addCall = (b: ToolBatch | undefined, summary: string, failed: boolean, at: number): ToolBatch => {
  const x = b ?? { count: 0, last: '', errors: 0, lastAt: 0, tailFails: 0, allFailed: true }
  return {
    count: x.count + 1, last: summary, errors: x.errors + (failed ? 1 : 0), lastAt: Math.max(x.lastAt, at),
    tailFails: failed ? x.tailFails + 1 : 0, allFailed: x.allFailed && failed,
  }
}

const anomalies = (snap: Snapshot | null, runs: Run[], now: number, stallMs: number): Anomaly[] => {
  const out: Anomaly[] = (snap?.anomalies ?? []).map(a => ({ kind: 'long-stage', task: a.task, agentId: null, text: a.text }))
  for (const r of runningRuns(runs)) {
    const who = `${r.role}${r.task ? ` ${r.task}` : ''}`
    const idle = now - r.lastActiveMs
    if (idle >= stallMs) out.push({ kind: 'stall', task: r.task, agentId: r.agentId, text: trUi`${who} ${fmtDur(idle)}째 도구 호출 없음` })
    if (r.failStreak >= REPEAT_FAILS) out.push({ kind: 'repeat-fail', task: r.task, agentId: r.agentId, text: trUi`${who} 도구 호출 ${r.failStreak}번 연속 실패·거부 (${r.lastTool})` })
  }
  for (const t of unobservedHolders(snap, runs, now)) {
    out.push({ kind: 'ghost', task: t.id, agentId: null, text: trUi`${t.id} ${mark(t.state).label} 슬롯을 잡았지만 이 세션에서 실행이 보이지 않는다` })
  }
  return out
}
const anomalyKey = (a: Anomaly) => `${a.kind}:${a.task ?? ''}:${a.agentId ?? ''}`

const pushActivity = (list: Activity[], items: Activity[], max: number) => [...list, ...items].slice(-Math.max(50, Math.min(1000, max)))

// ---------------------------------------------------------------- 패널 줄

const head = (text: string): Line => [{ text, tone: 'accent', bold: true }]
const kv = (k: string, v: string, tone: Tone = 'plain'): Line => [{ text: `${k} `, tone: 'dim' }, { text: v, tone }]

// 확인할 때마다 한 칸씩 반짝이는 별(aster). 모두 한 칸 문자다
const SPIN = ['·', '✧', '✦', '✧']
/** `── 제목 ─────` 구분선. */
const section = (title: string, width: number): Line => [
  { text: `── ${title} `, tone: 'accent', bold: true },
  { text: '─'.repeat(Math.max(0, width - strWidth(title) - 4)), tone: 'dim' },
]
const rule = (width: number): Line => [{ text: '─'.repeat(Math.max(0, width)), tone: 'dim' }]
const bar = (done: number, of: number, cells: number) => {
  const n = of ? Math.min(cells, Math.round((done / of) * cells)) : 0
  return '█'.repeat(n) + '░'.repeat(cells - n)
}
/** 폭에 맞춰 낱말 단위로 여러 줄로 나눈다(한 낱말이 폭보다 길면 자른다). 넘치면 마지막 줄 끝에 …를 붙인다. */
const wrapText = (s: string, w: number, maxLines: number): string[] => {
  const width = Math.max(4, w)
  const out: string[] = []
  let cur = ''
  for (let word of s.split(/\s+/).filter(Boolean)) {
    const next = cur ? `${cur} ${word}` : word
    if (strWidth(next) <= width) {
      cur = next
      continue
    }
    if (cur) out.push(cur)
    while (strWidth(word) > width) {
      const head = fit(word, width + 1).slice(0, -1) // …를 붙이지 않고 폭만큼 자른다
      out.push(head)
      word = word.slice(head.length)
    }
    cur = word
  }
  if (cur) out.push(cur)
  if (out.length <= maxLines) return out
  const kept = out.slice(0, maxLines)
  kept[maxLines - 1] = fit(`${kept[maxLines - 1]}${out[maxLines]}`, width)
  return kept
}

/**
 * 모든 탭 위에 놓는 머리말. 오른쪽 위 회전 표시는 Mod가 스냅샷 파일을 확인할 때마다 한 칸 돈다.
 * 숫자가 그대로여도 표시가 돌면 자동 갱신이 살아 있다는 뜻이다.
 */
/** 아무것도 돌지 않고 시작할 것도 없이 2분 넘게 그대로면 왜 멈췄는지(e2e5: 밤새 13시간 멈춘 것을 아침에야 알았다). */
const STUCK_MS = 120_000
const stuckReason = (snap: Snapshot, runs: Run[], now: number): string | null => {
  const live = snap.tasks.filter(t => t.state !== 'COMPLETED' && t.state !== 'CANCELLED')
  if (!live.length || runningRuns(runs).length || slotUsed(snap) || snap.tasks.some(t => t.runnable)) return null
  const at = ms(snap.generated_at)
  if (at === null || now - at < STUCK_MS) return null
  const dec = openDecisions(snap).map(d => d.id)
  const wait = awaiting(snap).map(t => t.id)
  const parts = [...(dec.length ? [trUi`결정 ${dec.join(',')}`] : []), ...(wait.length ? [trUi`승인 ${wait.join(',')}`] : [])]
  if (parts.length) return trUi`사용자 답 필요: ${parts.join(' · ')}  → 4 승인·결정 탭`
  const blocked = live.filter(t => t.state === 'BLOCKED').map(t => t.id)
  if (blocked.length === live.length) return trUi`남은 작업이 모두 보류: ${blocked.join(',')}  → 2 작업 탭`
  return trUi('manager가 다음 일을 배정하지 않고 있다(manager 창 확인)')
}

const headerLines = (snap: Snapshot, meta: SnapMeta, runs: Run[], now: number, warns: Anomaly[], width: number, refreshMs: number, usage: Usage | null = null): Line[] => {
  const p = progress(snap)
  const live: Seg = meta.stale
    ? { text: trUi('✗ 갱신 실패'), tone: 'err', bold: true }
    : { text: trUi`${SPIN[Math.floor(meta.checkedMs / Math.max(1, refreshMs)) % SPIN.length]} 실시간 · 변화 ${ago(ms(snap.generated_at), now)}`, tone: 'ok' }
  const left = fitLine(
    [{ text: '✦ ASTERBRAID ', tone: 'accent', bold: true }, { text: `${snap.project.name} · ${snap.integration.branch ?? trUi('통합 브랜치 없음')} ${short(snap.integration.head)}`, tone: 'dim' }],
    Math.max(0, width - strWidth(live.text) - 1),
  )
  const lines: Line[] = [[...left, { text: ' '.repeat(Math.max(1, width - lineWidth(left) - strWidth(live.text))) }, live]]
  lines.push([
    { text: trUi('진행 '), tone: 'dim' },
    { text: bar(p.done, p.of, 14), tone: 'ok' },
    { text: trUi` ${p.done}/${p.of} 완료`, bold: true },
    { text: p.pct === null ? '' : trUi` ${p.pct}% (작업 수 기준)`, tone: 'dim' },
  ])
  const missing = unobservedHolders(snap, runs, now).length
  lines.push([
    { text: trUi`실행 ${runningRuns(runs).length} · 배정 ${slotUsed(snap)} · 검증 ${snap.counts.VERIFYING ?? 0} · 통합 대기 ${snap.counts.READY_TO_MERGE ?? 0}`, tone: 'dim' },
    ...(missing ? [{ text: trUi` · 실행 미확인 ${missing}`, tone: 'warn' as Tone }] : []),
    // 메인 세션(manager)의 컨텍스트. 값을 못 받으면 숨긴다
    ...(usage?.contextPct != null ? [{ text: trUi` · 컨텍스트 ${Math.round(usage.contextPct)}%`, tone: (usage.contextPct >= 80 ? 'warn' : 'dim') as Tone, bold: usage.contextPct >= 80 }] : []),
  ])
  const stuck = stuckReason(snap, runs, now)
  if (stuck) lines.push([{ text: trUi`■ 멈춤 ${fmtDur(now - (ms(snap.generated_at) ?? now))}째 — ${stuck}`, tone: 'err', bold: true }])
  const wait = awaiting(snap).length
  const dec = openDecisions(snap).length
  if (wait || dec) lines.push([{ text: trUi`▶ 사용자 차례: 미리보기 승인 ${wait} · 결정 ${dec}`, tone: 'warn', bold: true }, { text: trUi('  → 4 승인·결정 탭'), tone: 'dim' }])
  if (snap.away) lines.push([{ text: trUi`☾ 자리 비움 중${snap.away.previews ? trUi(' · 미리보기 자동 승인') : ''}`, tone: 'info', bold: true }, { text: trUi('  → 7 명령 탭에서 복귀'), tone: 'dim' }])
  else if (pendingAway(snap).length) lines.push([{ text: trUi`☾ 자리 비운 동안 정한 것 ${pendingAway(snap).length}건 확인`, tone: 'info', bold: true }, { text: trUi('  → 4 승인·결정 탭'), tone: 'dim' }])
  if (snap.paused) lines.push([{ text: trUi`⏸ 새 배정 일시 중지: ${snap.paused.reason}`, tone: 'warn' }, { text: trUi('  → 7 명령 탭에서 재개'), tone: 'dim' }])
  const blocked = snap.counts.BLOCKED ?? 0
  if (blocked) lines.push([{ text: trUi`✗ 보류 ${blocked}건`, tone: 'err', bold: true }, { text: trUi('  → 2 작업 탭'), tone: 'dim' }])
  for (const w of warns.slice(0, 2)) lines.push([{ text: `⚠ ${w.text}`, tone: 'warn' }])
  if (warns.length > 2) lines.push([{ text: trUi`⚠ 외 ${warns.length - 2}건 → 6 활동 탭`, tone: 'warn' }])
  if (meta.stale) lines.push([{ text: trUi`✗ ${meta.error ?? trUi('스냅샷 읽기 실패')} (이전 화면을 보이는 중)`, tone: 'err' }])
  return [...lines.map(l => fitLine(l, width)), rule(width)]
}

const ORDER: Record<string, number> = { IMPLEMENTING: 0, RETRY: 0, VERIFYING: 1, MERGING: 1, READY_TO_MERGE: 1, PREVIEWING: 2, DESIGNING: 2, RESEARCHING: 2, AWAITING_APPROVAL: 3, READY: 4, PENDING: 5, BLOCKED: 6, COMPLETED: 7 }
const reviewing = (t: SnapTask, runs: Run[]) => !isDone(t) && runs.some(r => r.task === t.id && r.pool === 'review' && r.status === 'running')
const taskMark = (t: SnapTask, runs: Run[]) => reviewing(t, runs) ? { mark: '◎', label: trUi('설계 검토'), tone: 'info' as Tone } : mark(t.state)
const taskOrder = (t: SnapTask, runs: Run[]) => reviewing(t, runs) ? 2 : ORDER[t.state] ?? 9
const compareTasks = (runs: Run[]) => (a: SnapTask, b: SnapTask) => taskOrder(a, runs) - taskOrder(b, runs) || Number(b.runnable) - Number(a.runnable) || b.priority - a.priority

/** 현황 탭: 작업 표, manager 설명, 병목, 최근 변화. 숫자 요약은 머리말에 있다. */
const overviewLines = (snap: Snapshot, runs: Run[], now: number, width: number): Line[] => {
  const lines: Line[] = [section(trUi('작업'), width)]
  const sorted = snap.tasks.filter(t => t.state !== 'CANCELLED').sort(compareTasks(runs))
  const live = sorted.filter(t => t.state !== 'COMPLETED')
  const doneN = sorted.length - live.length
  // 진행 중인 것이 있으면 완료는 한 줄로 접는다(쌓이면 진행 중인 것이 안 보인다)
  const tasks = live.length ? live : sorted
  if (!sorted.length) lines.push([{ text: trUi('등록된 작업이 없다. manager가 sched add로 등록한다'), tone: 'dim' }])
  const idW = Math.min(32, Math.max(8, ...tasks.slice(0, 8).map(t => strWidth(t.id)))) // ID는 자르지 않고 제목을 줄인다
  const stateW = language === 'en' ? 15 : 8
  const titleW = Math.max(8, width - 2 - (idW + 1) - (stateW + 1) - 22)
  for (const t of tasks.slice(0, 8)) {
    const m = taskMark(t, runs)
    const r = runningRuns(runs).find(x => x.task === t.id)
    const latest = t.preview.versions[t.preview.versions.length - 1]
    const who = r
      ? `${r.role} · ${fmtDur(now - r.startedMs)}`
      : t.decisions_open.length ? trUi`결정 대기 ${t.decisions_open.join(',')}`
      : t.state === 'AWAITING_APPROVAL' && latest ? trUi`v${latest.n} 검토 대기`
      : RUNNING_STATES[t.state] ? trUi('실행 안 보임')
      : t.state === 'BLOCKED' ? fit(t.reason, 22)
      : t.state === 'COMPLETED' ? ''
      : t.runnable ? trUi('시작 가능') : fit(t.waiting ?? '', 22)
    const whoTone: Tone = r ? 'accent' : RUNNING_STATES[t.state] || t.state === 'BLOCKED' ? 'warn' : 'dim'
    lines.push([
      { text: `${m.mark} `, tone: m.tone },
      { text: `${pad(t.id, idW)} `, bold: true },
      { text: `${pad(m.label, Math.max(stateW, strWidth(m.label)))} `, tone: m.tone },
      { text: `${pad(t.title, titleW)} `, tone: t.state === 'COMPLETED' ? 'dim' : 'plain' },
      { text: who, tone: whoTone },
    ])
  }
  if (tasks.length > 8) lines.push([{ text: trUi`  외 ${tasks.length - 8}개 → 2 작업 탭`, tone: 'dim' }])
  if (live.length && doneN) lines.push([{ text: trUi`✓ 완료 ${doneN}개 → 2 작업 탭`, tone: 'dim' }])
  const note = snap.notes[snap.notes.length - 1]
  if (note) {
    lines.push(section(`manager · ${note.kind}${note.task ? ` · ${note.task}` : ''}`, width))
    for (const t of wrapText(note.text, width, 3)) lines.push([{ text: t }])
  }
  const b = bottlenecks(snap)
  if (b.length) {
    lines.push(section(trUi('병목'), width))
    for (const x of b) lines.push([{ text: `· ${x}`, tone: 'warn' }])
  }
  if (snap.events.length) {
    lines.push(section(trUi('최근 변화'), width))
    for (const ev of snap.events.slice(-3).reverse()) {
      const m = mark(ev.to)
      lines.push([
        { text: `${m.mark} `, tone: m.tone },
        { text: `${ev.task} ${mark(ev.from).label}→${m.label} `, bold: true },
        { text: `${ago(ms(ev.at), now)}${ev.reason ? ` · ${ev.reason}` : ''}`, tone: 'dim' },
      ])
    }
  }
  if (snap.backlog.length) lines.push(backlogPointer(snap))
  return lines.map(l => fitLine(l, width))
}

/** 현황·작업 탭 끝에 붙이는 안내: 아직 작업으로 등록하지 않은 남은 일. */
const backlogPointer = (snap: Snapshot): Line =>
  [{ text: trUi`☰ 남은 일 ${snap.backlog.length}건`, tone: 'info', bold: true }, { text: trUi('  → 8 남은 일 탭'), tone: 'dim' }]

/**
 * 8 남은 일 탭: INDEX.md의 `## 남은 일` 표를 종류별로 묶어 보인다. 읽기만 한다(표는 manager가 끝·중간 인계 때 고친다).
 */
const backlogLines = (snap: Snapshot, width: number): Line[] => {
  const w = Math.max(16, width - 4)
  const out: Line[] = [[{ text: trUi('읽기 전용: 바꾸려면 manager에게 말한다. 원본 docs/asterbraid/INDEX.md'), tone: 'dim' }]]
  if (!snap.backlog.length) {
    out.push([{ text: trUi('남은 일이 없다. manager가 끝·중간 인계 때 `## 남은 일` 표를 채운다'), tone: 'dim' }])
    return out.map(l => fitLine(l, width))
  }
  const kindOf = (b: Snapshot['backlog'][number]) => b.kind || (language === 'ko' ? '기타' : '')
  const kinds = [...new Set(snap.backlog.map(kindOf))].sort((a, b) => backlogRank(a) - backlogRank(b))
  for (const k of kinds) {
    const items = snap.backlog.filter(b => kindOf(b) === k)
    const m = BACKLOG_MARK[backlogRank(k)]!
    out.push(section(trUi`${k || trUi('기타')} ${items.length}건`, width))
    for (const b of items) {
      wrapText(b.item, w - 2, 3).forEach((t, i) => out.push(i ? [{ text: `  ${t}` }] : [{ text: m.mark, tone: m.tone }, { text: t }]))
      if (b.source) wrapText(trUi`출처 ${b.source}`, w, 2).forEach(t => out.push([{ text: `    ${t}`, tone: 'dim' }]))
    }
  }
  return out.map(l => fitLine(l, width))
}

/** 종류는 manager가 쓰는 자유 글이라 낱말로 나눈다: 사용자가 할 일 → 결정·승인 → 나머지(사용자 손이 필요한 것부터). */
const backlogRank = (kind: string) => (/사용자|\buser\b/i.test(kind) && !/결정|승인|decision|approval/i.test(kind) ? 0 : /결정|승인|정할|decid|decision|approval/i.test(kind) ? 1 : 2)
/** 승인·결정 탭과 같은 뜻의 기호: ▶ 사용자 차례, ? 답할 결정, · 나머지. */
const BACKLOG_MARK: { mark: string; tone: Tone }[] = [{ mark: '▶ ', tone: 'warn' }, { mark: '? ', tone: 'warn' }, { mark: '· ', tone: 'dim' }]

/** 대기열 행. id가 있는 행은 작업의 첫 줄이라 눌러서 펼칠 수 있다. */

const DONE_SHOWN = 20
const isDone = (t: SnapTask) => t.state === 'COMPLETED' || t.state === 'CANCELLED'

/** 완료 작업의 걸린 시간(첫 배정→완료, 대기 포함)과 토큰. 모르면 빈 문자열. */
const costText = (t: SnapTask, tok: TaskTokens) => {
  const a = ms(t.started ?? null)
  const b = ms(t.completed)
  const s = taskTokenSummary(tok, t.id)
  const parts = [
    ...(a !== null && b !== null && b >= a ? [`⏱ ${fmtDur(b - a)}`] : []),
    ...(s ? [trUi`${s.partial ? '≥' : ''}${Math.round(s.tokens / 1000)}k tok · 에이전트 ${s.agents}`] : []),
  ]
  return parts.join(' · ')
}

/**
 * 진행 중·대기·보류를 위에, 완료·취소는 아래에 접어 둔다(showDone이면 최근 완료 20개까지).
 * 필터가 '완료'면 완료만 펼친다.
 */
const queueLines = (snap: Snapshot, filter: QueueFilter, expanded: string | null, width: number, showDone = false, tok: TaskTokens = {}, runs: Run[] = []): Row[] => {
  const matched = snap.tasks.filter(t => inFilter(t, filter, runs))
  if (matched.length === 0) return [{ line: [{ text: trUi('해당하는 작업이 없다'), tone: 'dim' }] }]
  const live = matched.filter(t => !isDone(t)).sort(compareTasks(runs))
  const done = matched.filter(isDone).sort((a, b) => (b.completed ?? b.updated).localeCompare(a.completed ?? a.updated))
  const out: Row[] = []
  const push = (line: Line, id?: string) => out.push({ line: fitLine(line, width), id })
  const open = filter === 'done' || showDone
  const idW = Math.min(32, Math.max(4, ...matched.map(t => strWidth(t.id)))) + 1 // ID는 자르지 않고 제목을 줄인다
  const draw = (t: SnapTask) => {
    const m = taskMark(t, runs)
    const cost = t.state === 'COMPLETED' ? costText(t, tok) : ''
    push([
      { text: `${m.mark} `, tone: m.tone },
      { text: pad(t.id, idW), bold: true },
      { text: pad(m.label, Math.max(language === 'en' ? 15 : 10, strWidth(m.label) + 1)), tone: m.tone },
      { text: `p${t.priority} ${t.risk}/${t.profile} ↻${t.retries} `, tone: 'dim' },
      ...(t.profile === 'fast' ? [{ text: trUi('작게 '), tone: 'accent' as Tone }] : []),
      { text: t.title },
      ...(cost ? [{ text: `  ${cost}`, tone: 'dim' as Tone }] : []),
    ], t.id)
    const why = t.decisions_open.length ? trUi`결정 대기 ${t.decisions_open.join(',')}` : t.waiting
    if (reviewing(t, runs)) push([{ text: trUi('    ⋯ 설계 검토 진행 중'), tone: 'ok' }])
    else if (why) push([{ text: `    ⋯ ${why}`, tone: t.runnable ? 'ok' : 'warn' }])
    else if (t.runnable) push([{ text: trUi`    ▶ ${POOL_LABEL[t.pool ?? ''] ?? t.pool} 시작 가능`, tone: 'ok' }])
    if (t.deps.length) push([{ text: `    ← ${t.deps.map(d => `${d}${mark(snap.tasks.find(x => x.id === d)?.state ?? '').mark}`).join(' ')}`, tone: 'dim' }])
    if (expanded === t.id) {
      if (t.branch) wrapText(t.branch, Math.max(12, width - 14), 10).forEach((line, i) => push(kv(i === 0 ? trUi('    브랜치') : '          ', line)))
      if (t.worktree) wrapText(t.worktree, Math.max(12, width - 16), 10).forEach((line, i) => push(kv(i === 0 ? '    worktree' : '            ', line)))
      push(kv(trUi('    담당'), t.paths.join(', ')))
      if (t.forbid.length) push(kv(trUi('    금지'), t.forbid.join(', ')))
      wrapText(t.criteria, Math.max(12, width - 16), 60).forEach((line, i) => push(kv(i === 0 ? trUi('    완료 기준') : '             ', line)))
      if (t.design_depth) push(kv(trUi('    설계'), `${t.design_depth}${t.notes?.length ? trUi` · 노트 ${t.notes[t.notes.length - 1]}` : ''}`))
      else if (t.notes?.length) push(kv(trUi('    노트'), t.notes[t.notes.length - 1] ?? ''))
      const rv = t.design_review
      if (rv) push(kv(trUi('    설계 검토'), `${rv.verdict}${rv.by ? ` · ${rv.by}` : ''}${rv.decision ? trUi` · 결정 ${rv.decision}` : ''}${rv.notes ? ` · ${rv.notes}` : ''}`,
        rv.verdict === 'PASS' ? 'ok' : rv.verdict === 'FAIL' ? 'err' : 'plain'))
      else if (t.review_pending) push(kv(trUi('    설계 검토'), trUi('기다리는 중(구현 전에 PASS가 필요하다)'), 'warn'))
      push(kv(trUi('    배정'), trUi`${t.agent ?? '-'} · 시도 ${t.attempts ?? 0}`))
      if (t.reason) push(kv(trUi('    사유'), t.reason))
    }
  }
  live.forEach(draw)
  if (done.length && filter !== 'done') {
    const c = done.filter(t => t.state === 'CANCELLED').length
    push([{ text: trUi`완료 ${done.length - c}${c ? trUi` · 취소 ${c}` : ''}${open ? '' : trUi(' (접힘)')}`, tone: 'accent', bold: true }])
  }
  if (open) done.slice(0, DONE_SHOWN).forEach(draw)
  if (open && done.length > DONE_SHOWN) push([{ text: trUi`  이전 ${done.length - DONE_SHOWN}개는 sched status로 본다`, tone: 'dim' }])
  return out
}

/** 대기(다시 쓰일 수 있는 idle)·끝남(끝났거나 더 쓰일 일이 없는 idle) 에이전트. */
const doneGroups = (snap: Snapshot | null, runs: Run[]) => {
  const rest = runs.filter(r => r.status !== 'running').reverse()
  return {
    idle: rest.filter(r => r.status === 'idle' && !retired(snap, r)),
    ended: rest.filter(r => r.status !== 'idle' || retired(snap, r)),
  }
}

const padL = (s: string, w: number) => ' '.repeat(Math.max(0, w - strWidth(s))) + s
const ROLE_W = 12
const STEP_W = language === 'en' ? 32 : 24

/** Claude Code가 보고한 모델을 표시한다. 요청만 알면 ~, 둘 다 없으면 ?로 구분한다. */
const agentModelLabel = (r: Run, wide: boolean): string => {
  const reported = typeof r.model === 'string' ? stripControl(r.model).trim() : ''
  const requested = typeof r.requestedModel === 'string' ? stripControl(r.requestedModel).trim() : ''
  const value = reported || requested
  if (!value) return wide ? trUi('[미확인]') : '[?]'
  const lower = value.toLowerCase()
  const family = /^(haiku|sonnet|opus|fable)$/.exec(lower)?.[1]
    ?? (/^claude-/.test(lower) ? /(?:^|-)(haiku|sonnet|opus|fable)(?:-|$)/.exec(lower)?.[1] : undefined)
  const aliases: Record<string, string> = { haiku: 'HAI', sonnet: 'SON', opus: 'OPU', fable: 'FAB' }
  const label = family ? (wide ? family[0]!.toUpperCase() + family.slice(1) : aliases[family]) : fit(redact(value), wide ? 6 : 3)
  return '[' + (reported ? '' : '~') + label + ']'
}

/** 완료된 작업인데 그 작업에 기대는 작업이 아직 진행 중이면 그 ID들(팀원을 남겨 둔 이유). */
const liveDependents = (snap: Snapshot | null, task: string) =>
  (snap?.tasks ?? []).filter(t => t.deps.includes(task) && !['COMPLETED', 'CANCELLED'].includes(t.state)).map(t => t.id)

/**
 * 에이전트 탭: 작업별 트리. 작업 순서는 실행 중 에이전트가 있는 작업 → 대기 팀원만 있는 작업 → 끝난 작업(showDone일 때만),
 * 작업 안에서는 실행 중 → 대기 → 끝남. 모델 열을 확보하고, 좁으면 마지막 도구 → 토큰 → 도구 수 순으로 뺀다.
 */
/** maxRows를 주면(넓은 배치의 옆 열) 작업 묶음 단위로만 담고, 못 담은 작업 수를 마지막 줄에 알린다(줄 중간에서 끊지 않는다). */
const agentLines = (snap: Snapshot | null, runs: Run[], now: number, expanded: string | null, showDone = false, width = 90, maxRows = Infinity): Line[] => {
  const out: Line[] = []
  const push = (line: Line) => out.push(fitLine(line, width))
  const g = doneGroups(snap, runs)
  const running = runningRuns(runs)
  if (runs.length === 0) push([{ text: trUi('이 세션에서 관측한 서브에이전트가 없다'), tone: 'dim' }])
  else push(head(trUi`실행 중 ${running.length} · 대기 ${g.idle.length} · 끝남 ${g.ended.length}`))
  const ended = new Set(g.ended.map(r => r.agentId))
  const rank = (r: Run) => (r.status === 'running' ? 0 : ended.has(r.agentId) ? 2 : 1)
  const wideModel = width >= 90
  const modelW = wideModel ? 10 : 7 // 공백 포함, [Sonnet] / [~SON]도 들어간다
  const roleW = Math.min(ROLE_W, Math.max(8, width - 7 - modelW))
  const showTime = width >= 7 + roleW + modelW + 8
  const row = (r: Run, branch: string) => {
    const done = ended.has(r.agentId)
    const tone: Tone = r.status === 'running' ? 'accent' : r.status === 'completed' || done ? 'ok' : r.status === 'idle' ? 'dim' : 'err'
    const sym = r.status === 'running' ? '●' : r.status === 'completed' || done ? '✓' : r.status === 'idle' ? '◌' : '✗'
    const round = poolRound(snap, r)
    // English rows use a compact waiting label in narrow panes and reserve only the step width needed.
    // Korean keeps its original fixed grid. Optional metrics use the remaining columns.
    const waiting = r.status === 'idle' && !done
    const waitingLabel = language === 'en' && width < 90 ? ' (waiting)' : trUi(' (팀원 대기)')
    const step = r.task
      ? `${POOL_LABEL[r.pool ?? ''] ?? r.pool ?? ''}${round && round > 1 ? trUi` ${round}회차` : ''}${waiting ? waitingLabel : ''}`
      : fit(r.description || trUi('미연결'), STEP_W)
    const toolText = trUi`도구 ${r.tools}`
    const tokenText = r.tokens !== null ? `${Math.round(r.tokens / 1000)}k` : '-'
    const toolsW = language === 'en' ? Math.max(8, strWidth(toolText) + 1) : 8
    const tokensW = language === 'en' ? Math.max(6, strWidth(tokenText) + 1) : 6
    const rowBase = 7 + roleW + modelW + 1 + (showTime ? 7 : 0)
    const originalRowBase = 5 + 2 + ROLE_W + 1 + 7
    // If metrics need more room, give up optional step padding before dropping their columns.
    const metricSpace = width - Math.max(rowBase, originalRowBase) - toolsW - tokensW
    const stepLimit = language === 'en'
      ? Math.min(STEP_W, Math.max(strWidth(step), Math.min(23, metricSpace)))
      : STEP_W
    const stepW = Math.max(0, Math.min(stepLimit, width - 7 - roleW - modelW - (showTime ? 8 : 1)))
    const base = rowBase + stepW
    const originalBase = originalRowBase + stepLimit
    const available = width - Math.max(base, originalBase)
    const cols = { tools: available >= toolsW, tokens: available >= toolsW + tokensW, last: available >= toolsW + tokensW + 12 }
    push([
      { text: `  ${branch} `, tone: 'dim' },
      { text: `${sym} `, tone },
      { text: pad(r.role, roleW), bold: true },
      { text: ' ' + pad(agentModelLabel(r, wideModel), modelW - 1), tone: 'info' },
      ...(stepW > 0 ? [{ text: ` ${pad(step, stepW)}`, tone: (r.task ? 'plain' : 'warn') as Tone }] : showTime ? [{ text: ' ' }] : []),
      ...(showTime ? [{ text: padL(fmtDur((r.endedMs ?? now) - r.startedMs), 7), tone: 'dim' as Tone }] : []),
      ...(cols.tools ? [{ text: padL(toolText, toolsW), tone: (r.errors ? 'warn' : 'dim') as Tone }] : []),
      ...(cols.tokens ? [{ text: padL(tokenText, tokensW), tone: 'dim' as Tone }] : []),
      ...(cols.last ? [{ text: `  ${r.lastTool || ''}${r.errors ? trUi` · 오류 ${r.errors}` : ''}`, tone: 'dim' as Tone }] : []),
    ])
    if (expanded === r.agentId) {
      push(kv('       id', r.agentId))
      if (r.model || r.requestedModel) {
        wrapText(redact(stripControl(r.model || trUi('미확인'))), Math.max(8, width - 15), 5).forEach((v, i) => push(kv(i ? '            ' : trUi('       모델'), v)))
        if (r.requestedModel && r.requestedModel !== r.model) wrapText(redact(stripControl(r.requestedModel)), Math.max(8, width - 15), 5).forEach((v, i) => push(kv(i ? '            ' : trUi('       요청'), v)))
      }
      push(kv(trUi('       폴더'), r.cwd || '-'))
      const t = r.task ? snap?.tasks.find(x => x.id === r.task) : undefined
      if (t) {
        if (t.worktree) wrapText(t.worktree, Math.max(12, width - 16), 5).forEach((line, i) => push(kv(i === 0 ? '       worktree' : '               ', line)))
        if (t.branch) wrapText(t.branch, Math.max(12, width - 16), 5).forEach((line, i) => push(kv(i === 0 ? trUi('       브랜치') : '             ', line)))
        push(kv(trUi('       상태'), `${t.state} @ ${short(t.head)}`))
      }
    }
  }
  const group = (id: string, rs: Run[]) => {
    const t = snap?.tasks.find(x => x.id === id)
    const m = t ? mark(t.state) : { mark: '?', label: trUi('스냅샷에 없음'), tone: 'warn' as Tone }
    const waitFor = t && ['COMPLETED', 'CANCELLED'].includes(t.state) && rs.some(r => r.status === 'idle' && !ended.has(r.agentId)) ? liveDependents(snap, id) : []
    const headLine: Line = [
      { text: `${m.mark} `, tone: m.tone },
      { text: `${id}  `, bold: true }, // ID는 자르지 않는다(무슨 작업인지 알아보게)
      { text: m.label, tone: m.tone },
      ...(waitFor.length ? [{ text: ` · ${waitFor.join('·')}${rs.some(r => r.pool === 'design') ? trUi('가 이 계약을 쓰는 중') : trUi('가 이 작업 뒤에 이어짐')}`, tone: 'dim' as Tone }] : []),
    ]
    if (t?.title) {
      const titleLines = wrapText(`· ${t.title}`, Math.max(12, width - 4), 3)
      if (titleLines.length === 1 && lineWidth(headLine) + strWidth(titleLines[0] ?? '') + 1 <= width) {
        headLine.push({ text: ` ${titleLines[0]}` })
        push(headLine)
      } else {
        push(headLine)
        for (const tl of titleLines) push([{ text: `  ${tl}`, tone: 'dim' }])
      }
    } else {
      push(headLine)
    }
    const sorted = [...rs].sort((a, b) => rank(a) - rank(b) || b.startedMs - a.startedMs)
    sorted.forEach((r, i) => row(r, i === sorted.length - 1 ? '└─' : '├─'))
  }

  const byTask = new Map<string, Run[]>()
  for (const r of runs) {
    if (r.task) byTask.set(r.task, [...(byTask.get(r.task) ?? []), r])
  }
  const tasks = [...byTask.entries()]
    .map(([id, rs]) => ({ id, rs, rank: Math.min(...rs.map(rank)), last: Math.max(...rs.map(r => r.startedMs)) }))
    .sort((a, b) => a.rank - b.rank || b.last - a.last)
  const active = tasks.filter(x => x.rank < 2)
  for (const [i, t] of active.entries()) {
    const before = out.length
    group(t.id, t.rs)
    if (out.length > maxRows - 1) { // 마지막 한 줄은 안내 자리
      out.length = before
      push([{ text: trUi`  외 작업 ${active.length - i}개 → 3 에이전트 탭`, tone: 'dim' }])
      return out
    }
  }
  const doneTasks = tasks.filter(x => x.rank === 2)
  const doneAgents = doneTasks.reduce((n, x) => n + x.rs.length, 0)
  if (doneTasks.length) {
    push(section(trUi`끝남 ${doneAgents}${showDone ? '' : trUi(' (접힘)')}`, width))
    if (showDone) doneTasks.slice(0, 12).forEach(t => group(t.id, t.rs))
  }
  const unlinked = runs.filter(r => !r.task)
  if (unlinked.length && (showDone || unlinked.some(r => r.status === 'running'))) {
    push(section(trUi('미연결(marker 없음)'), width))
    const shown = [...unlinked].sort((a, b) => rank(a) - rank(b)).filter(r => showDone || r.status === 'running')
    shown.forEach((r, i) => row(r, i === shown.length - 1 ? '└─' : '├─'))
  }
  const missing = unobservedHolders(snap, runs, now)
  if (missing.length) {
    push(section(trUi('슬롯은 잡혔지만 이 세션에서 실행이 관측되지 않은 작업'), width))
    for (const t of missing) push([{ text: trUi`○ ${t.id} ${mark(t.state).label} · 배정 ${t.agent ?? '-'} #${t.attempts ?? 0}`, tone: 'warn' }])
    push([{ text: trUi('  다른 세션에서 실행 중이거나, 세션이 끊겼을 수 있다(manager가 sched recover로 확인)'), tone: 'dim' }])
  }
  // 뒤쪽 절(끝남·미연결·미관측)도 넘치면 자르고 어디서 다 보는지 알린다
  return out.length > maxRows ? [...out.slice(0, maxRows - 1), fitLine([{ text: trUi('  … 나머지 → 3 에이전트 탭'), tone: 'dim' }], width)] : out
}

const LANE: Record<string, string> = {
  PENDING: '·', READY: '·', RESEARCHING: 'r', DESIGNING: 'd', PREVIEWING: 'p', AWAITING_APPROVAL: '?', IMPLEMENTING: '█',
  RETRY: '↻', VERIFYING: '▒', READY_TO_MERGE: '⇢', MERGING: '≡', BLOCKED: 'x', COMPLETED: ' ', CANCELLED: ' ',
}

/** 기록된 시작·끝 시각만으로 그린 레인. 칸 하나는 (전체 구간 / 폭)이다. */
const timelineLines = (snap: Snapshot, now: number, width: number): Line[] => {
  const tasks = snap.tasks.filter(t => t.timeline.length).slice(0, 16)
  if (!tasks.length) return [[{ text: trUi('기록된 상태 변화가 없다'), tone: 'dim' }]]
  const starts = tasks.map(t => ms(t.timeline[0]?.start) ?? now)
  const from = Math.min(...starts)
  const span = Math.max(1000, now - from)
  const idW = Math.min(32, Math.max(6, ...tasks.map(t => strWidth(t.id)))) // ID는 자르지 않고 칸을 줄인다(6-1)
  const cols = Math.max(10, width - idW - 2)
  const out: Line[] = [[{ text: trUi`${pad('', idW + 1)}${fmtDur(span)} 전 → 지금 (칸당 ${fmtDur(span / cols)})`, tone: 'dim' }]]
  for (const t of tasks) {
    const cells = Array<string>(cols).fill(' ')
    for (const seg of t.timeline) {
      const a = ms(seg.start)
      if (a === null) continue
      const b = ms(seg.end) ?? now
      const i0 = Math.floor(((a - from) / span) * cols)
      const i1 = Math.max(i0 + 1, Math.ceil(((b - from) / span) * cols))
      for (let i = Math.max(0, i0); i < Math.min(cols, i1); i++) cells[i] = LANE[seg.state] ?? '?'
    }
    out.push([{ text: `${pad(t.id, idW)} `, bold: true }, { text: cells.join(''), tone: mark(t.state).tone }])
  }
  const legend = trUi('r 조사 d 설계 p 미리보기 ? 승인대기 █ 구현 ↻ 재작업 ▒ 검증 ⇢ 병합대기 ≡ 병합 x 보류 · 대기')
  for (const text of language === 'en' ? wrapText(legend, width, Infinity) : [legend]) out.push([{ text, tone: 'dim' }])
  return out
}

/** 통합 기록 메시지에서 커밋 범위만 꺼낸다('integration' a -> b, …). 없으면 첫 줄. */
const mergeRange = (message: string) => {
  const m = /([0-9a-f]{7,40})\s*->\s*([0-9a-f]{7,40})/.exec(message)
  return m ? `${short(m[1])} → ${short(m[2])}` : (message.split('\n')[0] ?? '')
}

const gitLines = (snap: Snapshot, width: number, now = 0): Line[] => {
  const out: Line[] = [section(trUi('통합'), width)]
  const queue = snap.tasks.filter(t => t.state === 'READY_TO_MERGE' || t.state === 'MERGING')
  out.push([
    { text: `${snap.integration.branch ?? '-'} @ ${short(snap.integration.head)}`, bold: true },
    { text: trUi` · 대기열 ${queue.length ? queue.map(t => `${mark(t.state).mark}${t.id}`).join(' → ') : trUi('비었음')}`, tone: 'dim' },
  ])
  const log = snap.integration_log.slice(-5).reverse()
  const idW = Math.min(32, Math.max(6, ...log.map(e => strWidth(e.task)))) // ID는 자르지 않는다(6-1)
  if (!log.length) out.push([{ text: trUi('통합 기록 없음'), tone: 'dim' }])
  for (const e of log) {
    const ok = e.status === 'MERGED'
    out.push([
      { text: ok ? '✓ ' : e.status === 'BUSY' ? '· ' : '✗ ', tone: ok ? 'ok' : e.status === 'BUSY' ? 'dim' : 'err' },
      { text: `${pad(e.task, idW)} `, bold: true },
      { text: ok ? mergeRange(e.message) : `${e.status} ${e.message.split('\n')[0] ?? ''}`, tone: ok ? 'plain' : 'err' },
      { text: `  ${ago(ms(e.time), now)}`, tone: 'dim' },
    ])
  }
  const live = snap.tasks.filter(t => t.branch && t.state !== 'CANCELLED' && !(t.state === 'COMPLETED' && t.cleaned))
  out.push(section(trUi('작업 브랜치'), width))
  if (!live.length) out.push([{ text: trUi('없음'), tone: 'dim' }])
  const tW = Math.min(32, Math.max(6, ...live.map(t => strWidth(t.id))))
  for (const t of live) {
    const m = mark(t.state)
    const tail = t.state === 'COMPLETED' ? trUi('정리 가능') : t.evidence.valid === null ? m.label : trUi`검증 ${t.evidence.valid}/${t.evidence.required}`
    out.push([{ text: `${m.mark} `, tone: m.tone }, { text: `${pad(t.id, tW)} `, bold: true }, { text: `${short(t.base)}→${short(t.head)}  `, tone: 'dim' }, { text: tail, tone: t.state === 'COMPLETED' ? 'dim' : 'plain' }])
  }
  return out.map(l => fitLine(l, width))
}

const metricLines = (snap: Snapshot, runs: Run[], usage: { costUsd: number | null; contextPct: number | null }, width = 80): Line[] => {
  const m = snap.metrics as Record<string, unknown>
  const num = (k: string) => (typeof m[k] === 'number' ? (m[k] as number) : null)
  const p = progress(snap)
  const out: Line[] = [section(trUi('지표 (스케줄러 기록)'), width)]
  const wrap = (parts: string[]) => wrapText(parts.filter(Boolean).join(' · '), width, 3).forEach(t => out.push([{ text: t }]))
  const lead = num('avg_lead_time_s')
  const fail = num('verify_fail_rate')
  wrap([
    trUi`완료 ${p.done}/${p.of}`, lead === null ? '' : trUi`평균 리드타임 ${fmtDur(lead * 1000)}`, trUi`재시도 ${num('retries_total') ?? 0}`,
    fail === null ? '' : trUi`검증 실패 ${Math.round(fail * 100)}%`, trUi`병합 충돌 ${num('merge_conflicts') ?? 0}`, trUi`통합 테스트 실패 ${num('integration_test_failures') ?? 0}`,
  ])
  const util = num('implement_slot_utilization')
  wrap([trUi`구현 동시 최대 ${num('implement_peak_parallel') ?? '-'}/${num('implement_slot_limit') ?? '-'}`, util === null ? '' : trUi`슬롯 활용 ${Math.round(util * 100)}%`])
  const by = Object.entries((m.seconds_by_state ?? {}) as Record<string, number>).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]).slice(0, 6)
  const top = by[0]?.[1] ?? 0
  const stateW = language === 'en' ? 15 : 8
  const cells = Math.max(4, Math.min(24, width - stateW - 14))
  for (const [k, v] of by) {
    const n = top ? Math.max(1, Math.round((v / top) * cells)) : 0
    out.push([{ text: `${pad(mark(k).label, stateW)} ` }, { text: '█'.repeat(n).padEnd(cells), tone: 'accent' }, { text: ` ${fmtDur(v * 1000)}`, tone: 'dim' }])
  }
  out.push(section(trUi('이 세션 (Mod 관측)'), width))
  const tok = runs.reduce((n, r) => n + (r.tokens ?? 0), 0)
  wrap([trUi`에이전트 동시 최대 ${peakRunning(runs)}`, tok ? trUi`토큰 ${Math.round(tok / 1000)}k` : '', usage.costUsd === null ? '' : trUi`비용 $${usage.costUsd.toFixed(2)} (추정, 청구액 아님)`])
  return out.map(l => fitLine(l, width))
}

const peakRunning = (runs: Run[]) => {
  const pts = runs.flatMap(r => [[r.startedMs, 1], [r.endedMs ?? Number.MAX_SAFE_INTEGER, -1]] as [number, number][]).sort((a, b) => a[0] - b[0] || a[1] - b[1])
  let cur = 0
  let peak = 0
  for (const [, d] of pts) {
    cur += d
    peak = Math.max(peak, cur)
  }
  return peak
}

const activityLines = (snap: Snapshot | null, activity: Activity[], errorsOnly: boolean, now: number, width: number): Line[] => {
  type Row = { at: number; level: Activity['level']; text: string }
  const rows: Row[] = activity.map(a => ({ at: a.atMs, level: a.level, text: `${a.task ? `${a.task} ` : ''}${a.text}` }))
  for (const e of snap?.events ?? []) {
    const level = e.to === 'BLOCKED' ? 'error' : e.to === 'RETRY' ? 'warn' : 'info'
    rows.push({ at: ms(e.at) ?? 0, level, text: `${e.task} ${e.from}→${e.to}${e.reason ? `: ${e.reason}` : ''}` })
  }
  for (const e of snap?.integration_log ?? []) {
    rows.push({ at: ms(e.time) ?? 0, level: e.status === 'MERGED' ? 'info' : e.status === 'BUSY' ? 'warn' : 'error', text: trUi`통합 ${e.status} ${e.task}: ${e.message.split('\n')[0] ?? ''}` })
  }
  for (const d of snap?.decisions ?? []) {
    if (d.state === 'ANSWERED') rows.push({ at: ms(d.answered_at) ?? 0, level: 'info', text: trUi`결정 ${d.id} → ${d.choice} (${d.by})` })
  }
  const shown = rows.filter(r => !errorsOnly || r.level !== 'info').sort((a, b) => b.at - a.at).slice(0, 40)
  if (!shown.length) return [[{ text: errorsOnly ? trUi('오류·경고가 없다') : trUi('활동이 없다'), tone: 'dim' }]]
  const textW = Math.max(10, width - 12)
  return shown.flatMap(r => {
    const [first = '', ...rest] = wrapText(redact(stripControl(r.text)).replace(/\s+/g, ' '), textW, 2)
    return [
      fitLine([
        { text: r.level === 'error' ? '✗ ' : r.level === 'warn' ? '! ' : '· ', tone: r.level === 'error' ? 'err' : r.level === 'warn' ? 'warn' : 'dim' },
        { text: `${pad(ago(r.at, now), 9)} `, tone: 'dim' },
        { text: first },
      ], width),
      ...rest.map(t => fitLine([{ text: `${' '.repeat(12)}${t}` }], width)),
    ]
  })
}

const miniLines = (snap: Snapshot, meta: SnapMeta, runs: Run[], width: number, warns: Anomaly[] = []): Line[] => {
  const p = progress(snap)
  const lines: Line[] = [
    [
      { text: '✦ AsterBraid ', tone: 'accent', bold: true },
      { text: `✓ ${p.done}/${p.of}`, tone: 'ok' },
      { text: trUi` · 실행 ${runningRuns(runs).length} · 슬롯 ${slotUsed(snap)} · 검증 ${snap.counts.VERIFYING ?? 0} · 통합대기 ${snap.counts.READY_TO_MERGE ?? 0}` },
    ],
  ]
  const userWait = awaiting(snap).length + openDecisions(snap).length
  const blocked = snap.counts.BLOCKED ?? 0
  if (userWait || blocked || warns.length || snap.paused || meta.stale) {
    lines.push([
      ...(userWait ? [{ text: trUi`? 사용자 차례 ${userWait} `, tone: 'warn' as Tone, bold: true }] : []),
      ...(blocked ? [{ text: trUi`✗ 보류 ${blocked} `, tone: 'err' as Tone }] : []),
      ...(warns.length ? [{ text: trUi`⚠ 경고 ${warns.length} `, tone: 'warn' as Tone }] : []),
      ...(snap.paused ? [{ text: trUi('⏸ 일시 중지 '), tone: 'warn' as Tone }] : []),
      ...(meta.stale ? [{ text: `! stale ${meta.error ?? ''}`, tone: 'err' as Tone }] : []),
    ])
  }
  return lines.map(l => fitLine(l, width))
}
return { SCHEMA_VERSION, TABS, TAB_LABEL, FILTERS, FILTER_LABEL, POOLS, POOL_LABEL, REVIEW_MODES, AWAY_SHOWN, REVIEW_LABEL, PRIORITY_STATES, canReprioritize, DEFAULT_VIEW, EMPTY_META, PALETTES, PALETTE_LABEL, paletteBackground, toneColor, toneDim, asPalette, STATE_MARK, mark, inFilter, listOf, normalizeView, parseSnapshot, parseMarker, upsertRun, GHOST_GRACE_MS, unobservedHolders, redact, stripControl, toolSummary, charWidth, strWidth, fit, pad, lineWidth, fitLine, pickLayout, ms, fmtDur, ago, short, HELP, RATES, stepRate, parseCommand, canReviseAutoPreview, schedArgs, launcherArgv, joinPath, parentDir, gitdirOf, isInside, isPreviewFile, docPath, previewTarget, openerArgv, runningRuns, applyAgentList, applyTurnComplete, settleBySnapshot, slotUsed, openDecisions, reviewingDecisions, awaiting, pendingAway, awayLines, poolRound, retired, mergeTaskTokens, taskTokenSummary, progress, statusText, bottlenecks, changes, REPEAT_FAILS, applyBatch, addCall, anomalies, anomalyKey, pushActivity, section, rule, bar, wrapText, STUCK_MS, stuckReason, headerLines, overviewLines, backlogPointer, backlogLines, costText, queueLines, parseConfig, doneGroups, agentModelLabel, liveDependents, agentLines, timelineLines, gitLines, metricLines, peakRunning, activityLines, miniLines }
}
// ---------------------------------------------------------------- 설정


const clamp = (v: unknown, lo: number, hi: number, d: number) => (typeof v === 'number' && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : d)
export const parseConfig = (o: Readonly<Record<string, unknown>>): Config => ({
  openOnStart: o.openOnStart !== false,
  layout: (['auto', 'mini', 'compact', 'wide'] as const).includes(o.layout as Layout) ? (o.layout as Layout) : 'auto',
  paneColumns: clamp(o.paneColumns, 40, 200, 90),
  refreshMs: clamp(o.refreshSeconds, 1, 30, 1) * 1000,
  allowActions: o.allowActions !== false,
  toolDetail: o.toolDetail === 'masked' ? 'masked' : 'names',
  launcher: ['uv', 'python', 'python3', 'py'].includes(o.launcher as string) ? (o.launcher as string) : 'uv',
  maxEvents: clamp(o.maxEvents, 50, 1000, 300),
  statusLine: o.statusLine !== false,
  notify: o.notify !== false,
  stallMs: clamp(o.stallMinutes, 1, 120, 10) * 60_000,
  tellManager: o.tellManager === true,
  palette: asPalette(o.palette) ?? 'theme',
  uiLanguage: asLanguage(o.uiLanguage) ?? 'ko',
})

const koreanCore = createCore('ko')
const englishCore = createCore('en')
export const presentation = (language: Language) => language === 'en' ? englishCore : koreanCore
export const { SCHEMA_VERSION, TABS, TAB_LABEL, FILTERS, FILTER_LABEL, POOLS, POOL_LABEL, REVIEW_MODES, AWAY_SHOWN, REVIEW_LABEL, PRIORITY_STATES, canReprioritize, DEFAULT_VIEW, EMPTY_META, PALETTE_LABEL, paletteBackground, toneColor, toneDim, STATE_MARK, mark, inFilter, listOf, normalizeView, parseSnapshot, parseMarker, upsertRun, GHOST_GRACE_MS, unobservedHolders, redact, stripControl, toolSummary, charWidth, strWidth, fit, pad, lineWidth, fitLine, pickLayout, ms, fmtDur, ago, short, HELP, RATES, stepRate, parseCommand, canReviseAutoPreview, schedArgs, launcherArgv, joinPath, parentDir, gitdirOf, isInside, isPreviewFile, docPath, previewTarget, openerArgv, runningRuns, applyAgentList, applyTurnComplete, settleBySnapshot, slotUsed, openDecisions, reviewingDecisions, awaiting, pendingAway, awayLines, poolRound, retired, mergeTaskTokens, taskTokenSummary, progress, statusText, bottlenecks, changes, REPEAT_FAILS, applyBatch, addCall, anomalies, anomalyKey, pushActivity, section, rule, bar, wrapText, STUCK_MS, stuckReason, headerLines, overviewLines, backlogPointer, backlogLines, costText, queueLines, doneGroups, agentModelLabel, liveDependents, agentLines, timelineLines, gitLines, metricLines, peakRunning, activityLines, miniLines } = koreanCore
