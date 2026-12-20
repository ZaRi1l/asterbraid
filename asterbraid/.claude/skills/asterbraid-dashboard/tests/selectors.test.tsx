import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import * as C from '../hooks/core'
import * as R from '../hooks/register'
import type { Snapshot } from '../types'

const SNAP: Snapshot = {
  schema: 'autonomous-dashboard', schema_version: 1, generated_at: '', generated_ms: 0,
  project: { root: '/repo', name: 'repo', state_dir: '/repo/.git/claude-auto' },
  integration: { branch: 'integration', head: null }, paused: null,
  total: 0, completed: 0, counts: {}, slots: {}, tasks: [], decisions: [], notes: [], backlog: [], events: [],
  integration_log: [], metrics: {}, anomalies: [], dashboard_html: '',
}
const setup = (on: On, snap = SNAP, failMode = false) => {
  mock.clock(on)
  const argv: string[][] = []
  const store = new Map<string, unknown>()
  on('command.register', () => ({ value: { command: 'asterbraid' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.machine', () => ({ value: { sysname: 'Linux', release: '6', machine: 'x86_64', packageManagers: [], runtimes: [] } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.status', () => ({ value: undefined }))
  on('store.get', (_, e) => ({ value: store.get(e.key) }))
  on('store.set', (_, e) => { store.set(e.key, e.value); return { value: undefined } })
  on('fs.stat', (_, e) => {
    if (e.path.endsWith('dashboard.error.json')) throw new Error('ENOENT')
    return { value: { kind: e.path.endsWith('.py') || e.path.endsWith('.json') ? 'file' : 'dir', size: 1, mtimeMs: 1, isLink: false, ...(e.resolve ? { realPath: e.path } : {}) } }
  })
  on('fs.read', () => ({ value: JSON.stringify(snap) }))
  on('process.run', (_, e) => {
    argv.push([...e.argv])
    if (failMode && e.argv.includes('decision-policy')) return { value: { exitCode: 1, stdout: '', stderr: 'refused', isStdoutTruncated: false, isStderrTruncated: false } }
    return { value: { exitCode: 0, stdout: e.argv[0] === 'git' ? '/repo/.git\n' : '{}', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  return argv
}
const start = async ($: Engine) => {
  await $.session.start({ cwd: '/repo', surface: 'terminal', isInteractive: true })
  await $.command.run({ command: 'asterbraid', args: 'commands', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 160 } })
}
const PANE = {
  plugin: 'asterbraid-dashboard', component: 'Pane', requestId: 'asterbraid',
  props: { title: 'AsterBraid', isFocused: false, bodyColumns: 72, placement: 'dock', scroll: { offset: 0, bodyRows: 30 }, view: {} },
} as const

test('색 선택기는 모든 표면에서 일곱 팔레트를 고르고 작업 상태를 바꾸지 않는다', async ($, on) => {
  const argv = setup(on)
  await start($)
  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect(await ui.find({ key: 'palette', type: 'Select' })).toBeDefined()
    expect(C.PALETTES).toEqual(['theme', 'night', 'campfire', 'forest', 'rose', 'charcoal', 'paper'])
    const before = argv.length
    for (const palette of C.PALETTES) {
      await ui.select({ key: 'palette', value: palette })
      expect((await ui.find({ key: 'palette' }))?.props.value).toBe(palette)
      expect((await ui.find({ type: 'Box' }))?.props.backgroundColor).toBe(C.paletteBackground(palette))
    }
    expect(argv.length).toBe(before)
    await ui.unmount()
  }
})

// 색 대비(WCAG)와 상태색 사이 거리(CIE76 ΔE). 상태를 색으로도 구분할 수 있고, 오래 읽어도 피로하지 않게
const lin = (h: string) => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255).map(c => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
const lum = (h: string) => { const [r = 0, g = 0, b = 0] = lin(h); return 0.2126 * r + 0.7152 * g + 0.0722 * b }
const contrast = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return ((x ?? 0) + 0.05) / ((y ?? 0) + 0.05) }
const lab = (h: string) => {
  const [r = 0, g = 0, b = 0] = lin(h)
  const f = (t: number) => (t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116)
  const fx = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047), fy = f(0.2126 * r + 0.7152 * g + 0.0722 * b), fz = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883)
  return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)]
}
const deltaE = (a: string, b: string) => Math.hypot(...lab(a).map((v, i) => v - (lab(b)[i] ?? 0)))

test('직접 칠하는 팔레트는 본문 7:1·나머지 4.5:1 이상 대비이고, 상태색 다섯 개가 서로 구분된다', async () => {
  const status = ['accent', 'info', 'ok', 'warn', 'err'] as const
  for (const p of C.PALETTES.filter(x => x !== 'theme')) {
    const bg = C.paletteBackground(p) ?? ''
    expect(bg).toMatch(/^#[0-9a-f]{6}$/)
    expect(contrast(C.toneColor(p, 'plain') ?? '', bg)).toBeGreaterThanOrEqual(7)
    for (const t of ['dim', ...status] as const) expect(contrast(C.toneColor(p, t) ?? '', bg)).toBeGreaterThanOrEqual(4.5)
    for (const [i, a] of status.entries()) for (const b of status.slice(i + 1)) {
      expect(deltaE(C.toneColor(p, a) ?? '', C.toneColor(p, b) ?? '')).toBeGreaterThanOrEqual(20)
    }
  }
})

test('뺀 파란 계열 팔레트를 골라 둔 화면·설정은 밤하늘로 읽고, 명령·설정으로도 새 팔레트를 고른다', async () => {
  for (const old of ['dracula', 'nord', 'catppuccin-mocha', 'slate-dark']) {
    expect(C.normalizeView({ palette: old }).palette).toBe('night')
    expect(C.parseConfig({ palette: old }).palette).toBe('night')
  }
  expect(C.normalizeView({ palette: 'pink' }).palette).toBeNull()
  expect(C.parseConfig({ palette: 'forest' }).palette).toBe('forest')
  expect(C.parseCommand('palette campfire')).toEqual({ kind: 'palette', palette: 'campfire' })
  expect(C.parseCommand('palette nord').kind).toBe('error')
})

test('결정 모드는 고르기만 해서는 실행되지 않고 적용만 명령을 보낸다', async ($, on) => {
  const argv = setup(on)
  await start($)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  const before = argv.length
  await ui.select({ key: 'decision-mode', value: 'all' })
  expect(argv.length).toBe(before)
  expect(await ui.find({ type: 'Text', text: /현재: 직접 결정.*선택: 전부 위임/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /권한.*auto/ })).toBeDefined()
  await ui.press({ key: 'decision-mode-apply' })
  expect(argv.some(a => a.includes('decision-policy') && a.includes('all'))).toBe(true)
  expect(await ui.find({ key: 'cmd-pause' })).toBeDefined()
  expect(await ui.find({ key: 'cmd-away' })).toBeUndefined()
  await ui.unmount()
})

test('적용 실패는 현재 모드를 바꾸지 않고 선택한 초안을 남긴다', async ($, on) => {
  setup(on, SNAP, true)
  await start($)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await ui.select({ key: 'decision-mode', value: 'all' })
  await ui.press({ key: 'decision-mode-apply' })
  expect(await ui.find({ type: 'Text', text: /현재: 직접 결정.*선택: 전부 위임/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /refused/ })).toBeDefined()
  expect(await ui.find({ key: 'decision-mode-apply' })).toBeDefined()
  await ui.unmount()
})

test('읽기 전용에서도 색은 고르지만 결정 위임과 적용은 숨긴다', { options: { allowActions: false } }, async ($, on) => {
  setup(on)
  await start($)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ key: 'palette' })).toBeDefined()
  expect(await ui.find({ key: 'decision-mode' })).toBeUndefined()
  expect(await ui.find({ key: 'decision-mode-apply' })).toBeUndefined()
  await ui.unmount()
})

test('Pane language is independent, persisted, and does not issue scheduler commands', async ($, on) => {
  const argv = setup(on)
  await start($)
  let ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect((await ui.find({ key: 'ui-language', type: 'Select' }))?.props.value).toBe('ko')
  const before = argv.length
  await ui.select({ key: 'ui-language', value: 'en' })
  expect((await ui.find({ key: 'ui-language' }))?.props.value).toBe('en')
  expect((await ui.find({ key: 'cmd-refresh' }))?.props.label).toBe('Refresh')
  expect(argv.length).toBe(before)
  await ui.unmount()
  ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect((await ui.find({ key: 'ui-language' }))?.props.value).toBe('en')
  await ui.select({ key: 'ui-language', value: 'ko' })
  expect((await ui.find({ key: 'cmd-refresh' }))?.props.label).toBe('새로고침')
  expect(argv.length).toBe(before)
  await ui.unmount()
})

test('Language selector is available even in read-only mode', { options: { allowActions: false } }, async ($, on) => {
  setup(on)
  await start($)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ key: 'ui-language', type: 'Select' })).toBeDefined()
  await ui.select({ key: 'ui-language', value: 'en' })
  expect(await ui.find({ key: 'decision-mode-apply' })).toBeUndefined()
  await ui.unmount()
})

test('Localized presentation keeps command IDs and user-authored content intact', async () => {
  const en = C.presentation('en')
  expect(C.parseConfig({}).uiLanguage).toBe('ko')
  expect(C.parseConfig({ uiLanguage: 'en' }).uiLanguage).toBe('en')
  expect(C.parseConfig({ uiLanguage: 'invalid' }).uiLanguage).toBe('ko')
  expect(en.TABS).toEqual(C.TABS)
  expect(en.TAB_LABEL.commands).toBe('Commands')
  expect(en.parseCommand('pause')).toEqual(C.parseCommand('pause'))
  const snap = { ...SNAP, backlog: [{ item: '사용자 작성 원문', kind: 'User action', source: 'reports/a.md' }] }
  expect(en.backlogLines(snap, 90).flat().map(s => s.text).join(' ')).toContain('사용자 작성 원문')
  expect(en.backlogLines(snap, 90).flat().map(s => s.text).join(' ')).toContain('User action')
})

test('Backlog keeps authored Korean kind distinct from an empty kind', async () => {
  const en = C.presentation('en')
  const snap = { ...SNAP, backlog: [{ item: 'one', kind: '기타', source: '' }, { item: 'two', kind: '', source: '' }] }
  const text = en.backlogLines(snap, 90).flat().map(s => s.text).join(' ')
  expect(text).toContain('기타')
  expect(text).toContain('Other')
  expect(C.backlogLines(snap, 90).flat().map(s => s.text).join(' ')).toContain('기타 2건')
})
