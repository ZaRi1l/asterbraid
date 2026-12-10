// AsterBraid role model policy: pure functions, independent of the Claude Code runtime.
export const ROLES = ['implementer', 'verifier', 'architect', 'researcher', 'designer', 'Explore'] as const
export const MODELS = ['haiku', 'sonnet', 'opus', 'fable'] as const
export const PRESETS = ['default', 'economy', 'balanced', 'performance'] as const
export type Role = typeof ROLES[number]
export type Model = typeof MODELS[number]
export type Preset = typeof PRESETS[number]
export type Models = Record<Role, Model>
export type Policy = { preset: Preset | 'custom'; models: Models }
export const LABELS: Record<Preset, string> = { default: '기존 기본값 복원', economy: '절약', balanced: '균형', performance: '고성능' }
const VALUES: Record<Preset, Models> = {
  default: { implementer: 'opus', verifier: 'sonnet', architect: 'fable', researcher: 'sonnet', designer: 'sonnet', Explore: 'haiku' },
  economy: { implementer: 'haiku', verifier: 'sonnet', architect: 'fable', researcher: 'haiku', designer: 'haiku', Explore: 'haiku' },
  balanced: { implementer: 'sonnet', verifier: 'opus', architect: 'fable', researcher: 'sonnet', designer: 'sonnet', Explore: 'haiku' },
  performance: { implementer: 'opus', verifier: 'fable', architect: 'fable', researcher: 'opus', designer: 'opus', Explore: 'sonnet' },
}
export const isRole = (s: unknown): s is Role => (ROLES as readonly unknown[]).includes(s)
export const isModel = (s: unknown): s is Model => (MODELS as readonly unknown[]).includes(s)
export const isPreset = (s: unknown): s is Preset => (PRESETS as readonly unknown[]).includes(s)
export const preset = (p: Preset): Policy => ({ preset: p, models: { ...VALUES[p] } })
export function normalize(raw: unknown): Policy {
  if (!raw || typeof raw !== 'object') return preset('default')
  const p = raw as Partial<Policy>
  const m = p.models
  if (!m || !ROLES.every(r => isModel(m[r])) || m.implementer === m.verifier) return preset('default')
  const name = isPreset(p.preset) && ROLES.every(r => m[r] === VALUES[p.preset as Preset][r]) ? p.preset : 'custom'
  return { preset: name, models: { ...m } }
}
export function change(p: Policy, role: Role, model: Model): Policy {
  if (!isRole(role) || !isModel(model)) throw new Error('지원하지 않는 역할 또는 모델')
  const models = { ...p.models, [role]: model }
  if (models.implementer === models.verifier) throw new Error('Implementer와 Verifier는 서로 다른 모델이어야 한다')
  return { preset: 'custom', models }
}
export const requested = (p: Policy, role: string) => isRole(role) ? p.models[role] : undefined

export const fileName = (role: Role) => role === 'Explore' ? 'asterbraid-explore.md' : role + '.md'
export function fromAgentFiles(files: string[]): Policy {
  if (files.length !== ROLES.length) throw new Error('에이전트 파일 수 불일치')
  const models = {} as Models
  ROLES.forEach((role, i) => {
    const front = /^---\r?\n([\s\S]*?)^---[ \t]*\r?(?:\n|$)/m.exec(files[i] ?? '')
    if (!front || front.index !== 0) throw new Error(fileName(role) + ': frontmatter 없음')
    const matches = [...front[1]!.matchAll(/^model:[ \t]*(haiku|sonnet|opus|fable)[ \t]*\r?$/gm)]
    if (matches.length !== 1 || (front[1]!.match(/^model[ \t]*:/gm) ?? []).length !== 1) throw new Error(fileName(role) + ': model 항목 오류')
    models[role] = matches[0]![1] as Model
  })
  return policyFor(models)
}

export const sameModels = (a: Models, b: Models) => ROLES.every(role => a[role] === b[role])
export function policyFor(models: Models): Policy {
  const match = PRESETS.find(p => sameModels(models, VALUES[p]))
  return { preset: match ?? 'custom', models: { ...models } }
}
export function validModels(raw: unknown): raw is Models {
  if (!raw || typeof raw !== 'object') return false
  const models = raw as Partial<Models>
  return Object.keys(models).length === ROLES.length && ROLES.every(r => isModel(models[r])) && models.implementer !== models.verifier
}
