// AsterBraid role model policy: pure functions, independent of the Claude Code runtime.
import { translator, type Language } from './i18n'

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
export function fromAgentFiles(files: string[], language: Language = 'ko'): Policy {
  const trUi = translator(language)
  if (files.length !== ROLES.length) throw new Error(trUi('에이전트 파일 수 불일치'))
  const models = {} as Models
  ROLES.forEach((role, i) => {
    const front = /^---\r?\n([\s\S]*?)^---[ \t]*\r?(?:\n|$)/m.exec(files[i] ?? '')
    if (!front || front.index !== 0) throw new Error(fileName(role) + trUi(': frontmatter 없음'))
    const matches = [...front[1]!.matchAll(/^model:[ \t]*(haiku|sonnet|opus|fable)[ \t]*\r?$/gm)]
    if (matches.length !== 1 || (front[1]!.match(/^model[ \t]*:/gm) ?? []).length !== 1) throw new Error(fileName(role) + trUi(': model 항목 오류'))
    models[role] = matches[0]![1] as Model
  })
  return policyFor(models)
}

export const sameModels = (a: Models, b: Models) => ROLES.every(role => a[role] === b[role])
export function policyFor(models: Models): Policy {
  const match = PRESETS.find(p => sameModels(models, VALUES[p]))
  return { preset: match ?? 'custom', models: { ...models } }
}
// 역할별 effort: 에이전트 MD frontmatter의 `effort:` 줄(없으면 null = 공급자 기본값). model_config.py와 같은 규칙·상수.
export const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'] as const
export type Effort = typeof EFFORTS[number]
export type Efforts = Record<Role, Effort | null>
export type Support = 'supported' | 'partial' | 'unsupported' | 'unverified'
export const CLAUDE_EFFORT_SUPPORT: Support = 'unverified' // model_config.py와 같은 값
export const SUPPORT_LABELS: Record<Support, string> = { supported: '지원', partial: '부분 지원', unsupported: '미지원', unverified: '미지원(적용 확인 안 됨)' }
export const effortEditable = (s: Support) => s === 'supported'
export function effortsFromAgentFiles(files: string[]): Efforts {
  if (files.length !== ROLES.length) throw new Error('에이전트 파일 수 불일치')
  const efforts = {} as Efforts
  ROLES.forEach((role, i) => {
    const front = /^---\r?\n([\s\S]*?)^---[ \t]*\r?(?:\n|$)/m.exec(files[i] ?? '')
    if (!front || front.index !== 0) throw new Error(fileName(role) + ': frontmatter 없음')
    const keys = (front[1]!.match(/^effort[ \t]*:/gm) ?? []).length
    const matches = [...front[1]!.matchAll(/^effort:[ \t]*(low|medium|high|xhigh|max)[ \t]*\r?$/gm)]
    if (keys === 0) efforts[role] = null
    else if (keys === 1 && matches.length === 1) efforts[role] = matches[0]![1] as Effort
    else throw new Error(fileName(role) + ': effort 항목 오류')
  })
  return efforts
}

export function validModels(raw: unknown): raw is Models {
  if (!raw || typeof raw !== 'object') return false
  const models = raw as Partial<Models>
  return Object.keys(models).length === ROLES.length && ROLES.every(r => isModel(models[r])) && models.implementer !== models.verifier
}
