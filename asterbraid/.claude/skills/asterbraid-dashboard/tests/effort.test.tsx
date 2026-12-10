// 역할별 effort 표시(M1-EFFORT): 모델 탭은 MD frontmatter의 effort를 읽어 보여 주기만 한다.
// Claude Code 적용이 확인되지 않아(CLAUDE_EFFORT_SUPPORT = unverified) 편집 컨트롤을 만들지 않는다.
import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'

import * as M from '../hooks/model-policy'
import type { Snapshot } from '../types'

const ROOT = '/repo'
const SNAP: Snapshot = {
  schema: 'autonomous-dashboard', schema_version: 1, generated_at: '', generated_ms: 0,
  project: { root: ROOT, name: 'repo', state_dir: '/repo/.git/claude-auto' },
  integration: { branch: 'integration', head: null }, paused: null,
  total: 0, completed: 0, counts: {}, slots: {}, tasks: [], decisions: [], notes: [], backlog: [], events: [],
  integration_log: [], metrics: {}, anomalies: [], dashboard_html: '',
}
const PANE = {
  plugin: 'asterbraid-dashboard', component: 'Pane', requestId: 'asterbraid',
  props: { title: 'AsterBraid', isFocused: false, bodyColumns: 72, placement: 'dock', scroll: { offset: 0, bodyRows: 60 }, view: {} },
} as const

const agentFile = (role: M.Role, model: M.Model, extra: string) => `---\nname: ${role}\nmodel: ${model}\n${extra}---\nPrompt\n`

// extra: 역할별 frontmatter에 더할 줄(예: 'effort: high\n')
const engine = (on: On, extra: Partial<Record<M.Role, string>>) => {
  mock.clock(on)
  const argv: string[][] = []
  const store = new Map<string, unknown>()
  let policy = M.preset('default')
  on('command.register', () => ({ value: { command: 'asterbraid' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.machine', () => ({ value: { sysname: 'Linux', release: '6', machine: 'x86_64', packageManagers: [], runtimes: [] } }))
  on('session.usage', () => ({ value: { startedAt: 0, context: { window: 200000 }, rateLimits: [] } }))
  on('agent.list', () => ({ value: [] as never }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.close', () => ({ value: undefined }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('store.get', (_, e) => ({ value: store.get(e.key) }))
  on('store.set', (_, e) => { store.set(e.key, JSON.parse(JSON.stringify(e.value))); return { value: undefined } })
  on('fs.stat', (_, e) => {
    if (e.path.endsWith('dashboard.error.json')) throw new Error('ENOENT')
    const kind = e.path.endsWith('.py') || e.path.endsWith('.json') || e.path.endsWith('.html') ? 'file' : 'dir'
    return { value: { kind, size: 1, mtimeMs: 1, isLink: false, ...(e.resolve ? { realPath: e.path } : {}) } }
  })
  on('fs.read', (_, e) => {
    // 엔진은 Windows에서 경로를 \ 로 줄 수 있다
    const path = e.path.replace(/\\/g, '/')
    const role = M.ROLES.find(r => path.endsWith('/agents/' + M.fileName(r)))
    return { value: role ? agentFile(role, policy.models[role], extra[role] ?? '') : JSON.stringify(SNAP) }
  })
  on('process.run', (_, e) => {
    argv.push([...e.argv])
    const idx = e.argv.findIndex(v => v.endsWith('model_config.py'))
    if (idx >= 0 && e.argv[idx + 1] === 'apply') {
      const models = JSON.parse(e.argv[idx + 2] ?? '{}') as M.Models
      policy = M.policyFor(models)
      return { value: { exitCode: 0, stdout: JSON.stringify(models), stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
    }
    return { value: { exitCode: 0, stdout: e.argv[0] === 'git' ? `${ROOT}/.git\n` : '{}', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  return argv
}

const start = ($: Engine) => $.session.start({ cwd: ROOT, surface: 'terminal', isInteractive: true })
const usesModelConfig = (argv: string[][]) => argv.some(a => a.some(x => x.endsWith('model_config.py')))

// 설계 §9 P1~P9: Python get_effort(tests/core/test_core_effort.py)와 같은 기대값
const front = (lines: string) => `---\nname: x\nmodel: opus\n${lines}---\n`
const CASES: [string, string, M.Effort | null | 'error'][] = [
  ['P1', front(''), null],
  ['P2', front('effort: high\n'), 'high'],
  ['P3', front('effort:high  \n'), 'high'],
  ['P4', '---\r\nname: x\r\nmodel: opus\r\neffort: low\r\n---\r\n', 'low'],
  ['P5', front('effort: 7\n'), 'error'],
  ['P6', front('effort: HIGH\n'), 'error'],
  ['P7', front('effort: high\neffort: low\n'), 'error'],
  ['P8', front('effort : high\n'), 'error'],
  ['P9', front('') + 'effort: max\n', null],
]

test('effort 파싱 사례', async () => {
  for (const [name, text, want] of CASES) {
    const files = M.ROLES.map(r => r === 'verifier' ? text : front(''))
    let got: M.Effort | null | 'error'
    try { got = M.effortsFromAgentFiles(files).verifier } catch (err) {
      got = 'error'
      expect(String(err)).toContain('verifier.md: effort 항목 오류')
    }
    expect(`${name}:${got}`).toBe(`${name}:${want}`)
  }
  expect(M.EFFORTS).toEqual(['low', 'medium', 'high', 'xhigh', 'max'])
  expect(M.CLAUDE_EFFORT_SUPPORT).toBe('unverified')
  expect(M.effortEditable(M.CLAUDE_EFFORT_SUPPORT)).toBe(false)
  expect(M.effortEditable('supported')).toBe(true)
  for (const s of ['partial', 'unsupported', 'unverified'] as const) expect(M.SUPPORT_LABELS[s].startsWith('지원')).toBe(false)
})

test('모델 탭 effort 표시', async ($, on) => {
  engine(on, { implementer: 'effort: high\n' })
  await start($)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await ui.press({ key: 'tab-models' })
  expect(await ui.find({ type: 'Text', text: /^implementer: high$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^verifier: 미설정$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Explore: 미설정$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /effort 편집: 미지원\(적용 확인 안 됨\)/ })).toBeDefined()
  // 기존 테스트가 보호하는 문구를 effort 절이 쓰지 않는다
  expect(await ui.find({ type: 'Text', text: /미적용|실행 미확인|관측되지 않은/ })).toBeUndefined()
  await ui.unmount()
})

test('모델 탭 effort 편집 불가', async ($, on) => {
  const argv = engine(on, { implementer: 'effort: high\n' })
  await start($)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await ui.press({ key: 'tab-models' })
  expect(await ui.find({ type: 'Text', text: /^implementer: high$/ })).toBeDefined()
  expect(await ui.find({ key: 'model-implementer' })).toBeDefined() // 모델 편집 컨트롤은 그대로 있다
  for (const role of M.ROLES) expect(await ui.find({ key: `effort-${role}` })).toBeUndefined()
  expect(await ui.find({ key: 'effort-apply' })).toBeUndefined()
  expect(await ui.find({ key: 'effort-discard' })).toBeUndefined()
  expect(usesModelConfig(argv)).toBe(false)
  await ui.unmount()
})

test('모델 탭 effort 오류가 모델 편집을 막지 않는다', async ($, on) => {
  const argv = engine(on, { architect: 'effort: 7\n' })
  await start($)
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  await ui.press({ key: 'tab-models' })
  expect(await ui.find({ type: 'Text', text: /effort 설정을 읽을 수 없다: architect\.md: effort 항목 오류/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /모델 설정을 읽을 수 없다/ })).toBeUndefined()
  await ui.press({ key: 'model-preset-economy' })
  await ui.press({ key: 'model-apply' })
  expect(argv.some(a => a.includes('apply') && a.some(x => x.endsWith('model_config.py')))).toBe(true)
  expect(await ui.find({ type: 'Text', text: /적용 완료 · MD 파일 재확인 성공/ })).toBeDefined()
  await ui.unmount()
})
