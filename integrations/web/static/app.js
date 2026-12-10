/* AsterBraid 웹 관제 화면: 서버(view.py)가 만든 블록을 그리기만 한다.
   계약: docs/asterbraid/design/2026-12-10-1640-W-DESIGN.md §5.3·§5.6·§5.9·§9.1.
   - 글은 모두 textContent로 넣는다. HTML 문자열을 DOM으로 바꾸는 API는 쓰지 않는다.
   - CSRF 값은 이 파일의 변수에만 둔다(저장소에 쓰지 않는다).
   - 행동의 종류별 규칙(단계 수·확인 문구·기록 글)은 서버가 준 Action 객체를 따른다. */
(() => {
  'use strict'

  const TABS = ['overview', 'tasks', 'agents', 'decisions', 'git', 'activity', 'commands', 'backlog', 'models']
  const FILTERS = ['all', 'active', 'waiting', 'blocked', 'done']
  const FILTER_LABEL = { all: '전체', active: '진행', waiting: '대기', blocked: '보류', done: '완료' }
  const INTERVALS = [1, 2, 5, 10]
  const TONES = ['ok', 'warn', 'err', 'dim', 'accent', 'info', 'plain']
  const NOTICE_LEVELS = ['unsupported', 'read_only', 'info', 'warn', 'error']
  const MODEL_RECORD = '기록: .claude/agents/*.md의 model 줄 수정(Git 변경이 남는다)'
  const EFFORT_RECORD = '기록: .claude/agents/*.md의 effort 줄 수정(Git 변경이 남는다)'
  const AUTH_LOST = '접속이 끊겼다. 서버 터미널에서 Enter를 눌러 새 접속 주소를 받는다'
  const AUTH_LOST_NO_TTY = '접속이 끊겼다. 서버를 다시 띄운다'

  const S = {
    csrf: null, // /api/session에서만 받는다. 메모리에만 둔다
    session: null,
    prefs: { tab: 'overview', filter: 'all', mode: 'list', done: false, errors: false, away_all: false, interval: 1 },
    data: null,
    seq: 0,
    open: {}, // 펼침 상태: '<tab>:<item|group>:<id>' -> bool
    ui: {}, // 행동 단계 상태: action.id -> {phase, text, value}
    busy: {}, // 요청 중인 행동: action.id -> true
    docs: {}, // 문서 상자: action.id -> {data}|{error}
    timer: null,
    stopped: false,
    viewError: null,
    models: null,
    modelsError: null,
    modelsLoading: false,
    mEdit: { draft: null, expected: null, phase: 'idle', message: '' },
    eEdit: { draft: null, expected: null, phase: 'idle', message: '' },
  }

  const $ = id => document.getElementById(id)

  // ------------------------------------------------------------ DOM 도구 (textContent만)

  const el = (tag, cls, text) => {
    const e = document.createElement(tag)
    if (cls) e.className = cls
    if (text !== undefined && text !== null) e.textContent = String(text)
    return e
  }
  const button = (label, cls, onClick, plain) => {
    const b = el('button', plain ? cls : (cls ? 'btn ' + cls : 'btn'), label)
    b.type = 'button'
    b.addEventListener('click', ev => {
      ev.stopPropagation()
      onClick(ev)
    })
    return b
  }
  const toneOf = t => (TONES.indexOf(t) >= 0 ? t : 'plain')
  const str = v => (v === undefined || v === null ? '' : String(v))

  // ------------------------------------------------------------ 시간 (Mod fmtDur과 같은 규칙)

  const fmtDur = msec => {
    const s = Math.max(0, Math.round(msec / 1000))
    if (s < 60) return `${s}s`
    if (s < 3600) return `${Math.floor(s / 60)}m${String(s % 60).padStart(2, '0')}s`
    return `${Math.floor(s / 3600)}h${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}m`
  }
  const nowMs = () => {
    const n = S.data ? Date.parse(S.data.now) : NaN
    return Number.isNaN(n) ? Date.now() : n
  }
  const agoText = iso => {
    const t = Date.parse(str(iso))
    return Number.isNaN(t) ? '?' : `${fmtDur(nowMs() - t)} 전`
  }

  // ------------------------------------------------------------ 설정 기억 (비밀 없음)

  const prefsKey = () => `asterbraid-web:${S.session ? S.session.port : location.port}`
  const loadPrefs = () => {
    let saved = null
    try { saved = JSON.parse(window.localStorage.getItem(prefsKey()) || 'null') } catch (e) { saved = null }
    if (!saved || typeof saved !== 'object') return
    const p = S.prefs
    if (TABS.indexOf(saved.tab) >= 0) p.tab = saved.tab
    if (FILTERS.indexOf(saved.filter) >= 0) p.filter = saved.filter
    if (saved.mode === 'list' || saved.mode === 'timeline') p.mode = saved.mode
    p.done = saved.done === true
    p.errors = saved.errors === true
    p.away_all = saved.away_all === true
    if (INTERVALS.indexOf(saved.interval) >= 0) p.interval = saved.interval
  }
  const savePrefs = () => {
    const p = S.prefs
    const keep = { tab: p.tab, filter: p.filter, mode: p.mode, done: p.done, errors: p.errors, away_all: p.away_all, interval: p.interval }
    try { window.localStorage.setItem(prefsKey(), JSON.stringify(keep)) } catch (e) { /* 저장 못 해도 화면은 쓴다 */ }
  }

  // ------------------------------------------------------------ HTTP

  const api = async (method, path, body) => {
    const opt = { method, credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } }
    if (method === 'POST') {
      opt.headers = { Accept: 'application/json', 'Content-Type': 'application/json', 'X-AsterBraid-CSRF': S.csrf || '' }
      opt.body = JSON.stringify(body || {})
    }
    let r
    try {
      r = await fetch(path, opt)
    } catch (e) {
      return { ok: false, status: 0, data: null, error: { code: 'network', message: '서버에 연결할 수 없다. 서버가 꺼졌으면 터미널에서 다시 띄운다' } }
    }
    let j = null
    try { j = await r.json() } catch (e) { j = null }
    if (r.status === 401) authLost()
    if (j && typeof j === 'object' && typeof j.ok === 'boolean') {
      if (!j.ok && (!j.error || typeof j.error !== 'object')) j.error = { code: 'failed', message: `요청 실패 (HTTP ${r.status})` }
      j.status = r.status
      return j
    }
    return { ok: false, status: r.status, data: null, error: { code: 'failed', message: `응답을 읽지 못했다 (HTTP ${r.status})` } }
  }

  const banner = text => {
    const b = $('banner')
    b.textContent = text || ''
    b.hidden = !text
  }

  const authLost = () => {
    if (S.stopped) return
    S.stopped = true
    clearTimeout(S.timer)
    const reason = S.session ? str(S.session.read_only_reason) : ''
    banner(reason.indexOf('대화형 터미널') >= 0 ? AUTH_LOST_NO_TTY : AUTH_LOST)
  }

  const setResult = (ok, message) => {
    const r = $('result')
    r.className = 'result ' + (ok ? 'tone-ok' : 'tone-err')
    r.textContent = message ? `마지막 결과: ${message}` : ''
  }

  // ------------------------------------------------------------ 갱신

  const paused = () => {
    if (Object.keys(S.ui).some(k => S.ui[k].phase !== 'idle')) return true
    const a = document.activeElement
    if (a && $('body').contains(a) && (a.tagName === 'INPUT' || a.tagName === 'SELECT' || a.tagName === 'TEXTAREA')) return true
    return false
  }

  const viewQuery = () => {
    const p = S.prefs
    const q = new URLSearchParams({
      tab: p.tab, filter: p.filter, mode: p.mode,
      done: p.done ? '1' : '0', errors: p.errors ? '1' : '0', away_all: p.away_all ? '1' : '0',
    })
    return '/api/view?' + q.toString()
  }

  const refreshView = async () => {
    if (S.stopped) return
    const seq = ++S.seq
    const tab = S.prefs.tab
    const res = await api('GET', viewQuery())
    if (seq !== S.seq || S.stopped) return
    if (res.ok && res.data) {
      S.data = res.data
      S.viewError = null
      render(tab)
    } else {
      S.viewError = res.error.message
      renderStatus()
    }
  }

  const schedule = () => {
    clearTimeout(S.timer)
    if (S.stopped) return
    S.timer = setTimeout(tick, S.prefs.interval * 1000)
  }
  const tick = async () => {
    if (!paused()) await refreshView()
    else renderStatus()
    schedule()
  }

  const switchTab = tab => {
    if (TABS.indexOf(tab) < 0) return
    if (S.prefs.tab !== tab) {
      S.ui = {}
      S.docs = {}
    }
    S.prefs.tab = tab
    savePrefs()
    renderTabs()
    renderToolbar()
    if (tab === 'models') {
      renderModelsBody()
      loadModels()
    } else if (S.data) {
      clearChildren($('body'))
    }
    refreshView()
    schedule()
  }

  const setView = patch => {
    Object.assign(S.prefs, patch)
    S.ui = {}
    savePrefs()
    renderToolbar()
    refreshView()
  }

  // ------------------------------------------------------------ 그리기

  const clearChildren = node => {
    while (node.firstChild) node.removeChild(node.firstChild)
  }

  const render = tab => {
    renderTabs()
    renderHead()
    renderToolbar()
    if (tab !== 'models') renderBody()
    renderStatus()
  }

  const renderTabs = () => {
    const tabs = (S.data && Array.isArray(S.data.tabs)) ? S.data.tabs : []
    document.querySelectorAll('#tabs [data-tab]').forEach(b => {
      const id = b.getAttribute('data-tab')
      const on = id === S.prefs.tab
      b.setAttribute('aria-selected', on ? 'true' : 'false')
      b.classList.toggle('on', on)
      const info = tabs.find(t => t && t.id === id)
      const badge = b.querySelector('.tab-badge')
      if (info && info.label) b.querySelector('.tab-label').textContent = str(info.label)
      const n = info ? info.badge : null
      badge.hidden = n === null || n === undefined
      badge.textContent = badge.hidden ? '' : str(n)
    })
  }

  const renderHead = () => {
    const head = $('head')
    clearChildren(head)
    const blocks = S.data && Array.isArray(S.data.header) ? S.data.header : []
    blocks.forEach(b => head.appendChild(renderBlock(b, 'header')))
  }

  const renderBody = () => {
    const body = $('body')
    clearChildren(body)
    const blocks = S.data && Array.isArray(S.data.blocks) ? S.data.blocks : []
    if (!S.data) {
      body.appendChild(el('div', 'line tone-dim', '불러오는 중…'))
      return
    }
    blocks.forEach(b => body.appendChild(renderBlock(b, S.prefs.tab)))
    if (!blocks.length) body.appendChild(el('div', 'line tone-dim', '보일 것이 없다'))
  }

  const renderStatus = () => {
    const st = $('status')
    const parts = []
    if (S.viewError) parts.push(`갱신 실패: ${S.viewError}`)
    if (!S.stopped && paused()) parts.push('입력 중이라 자동 갱신을 멈췄다. 입력을 끝내거나 취소하면 다시 갱신한다')
    st.textContent = parts.join(' · ')
    st.className = 'status ' + (S.viewError ? 'tone-err' : 'tone-dim')
  }

  // 탭별 보기 조작(서버 상태를 바꾸지 않는다)
  const renderToolbar = () => {
    const bar = $('toolbar')
    clearChildren(bar)
    const p = S.prefs
    const v = S.data && S.data.view ? S.data.view : {}
    if (p.tab === 'tasks') {
      const modes = el('div', 'seg-group')
      modes.appendChild(toggleButton('목록', p.mode === 'list', () => setView({ mode: 'list' })))
      modes.appendChild(toggleButton('타임라인', p.mode === 'timeline', () => setView({ mode: 'timeline' })))
      bar.appendChild(modes)
      if (p.mode === 'list') {
        const filters = el('div', 'seg-group')
        FILTERS.forEach(f => filters.appendChild(toggleButton(FILTER_LABEL[f], p.filter === f, () => setView({ filter: f }))))
        bar.appendChild(filters)
        if (v.done_toggle) bar.appendChild(button(p.done ? '완료 접기' : '완료 펼치기', '', () => setView({ done: !p.done })))
      }
      bar.appendChild(el('span', 'hint', p.mode === 'list' ? '줄을 누르면 담당 경로·완료 기준을 펼친다' : '기록된 시작·끝 시각으로 그린다'))
    } else if (p.tab === 'activity') {
      bar.appendChild(button(p.errors ? '전체 보기' : '오류·경고만', '', () => setView({ errors: !p.errors })))
    }
    bar.hidden = !bar.firstChild
  }

  const toggleButton = (label, on, onClick) => {
    const b = button(label, on ? 'on' : '', onClick)
    b.setAttribute('aria-pressed', on ? 'true' : 'false')
    return b
  }

  // ------------------------------------------------------------ 블록 (§5.6.0, 8종)

  const renderBlock = (b, tab) => {
    if (!b || typeof b !== 'object') return el('div')
    switch (b.type) {
      case 'section':
        return el('h3', 'section', b.title)
      case 'line':
        return renderLine(b, tab)
      case 'notice':
        return renderNotice(b)
      case 'item':
        return renderItem(b, tab)
      case 'group':
        return renderGroup(b, tab)
      case 'actions': {
        const box = el('div', 'actions')
        ;(Array.isArray(b.actions) ? b.actions : []).forEach(a => box.appendChild(renderAction(a)))
        return box
      }
      case 'bars':
        return renderBars(b)
      case 'timeline':
        return renderTimeline(b)
      default:
        return el('div', 'line tone-dim', `(모르는 블록: ${str(b.type)})`)
    }
  }

  const renderSeg = seg => {
    const tone = toneOf(seg && seg.tone)
    let text = str(seg && seg.text)
    if (seg && seg.ago) text += agoText(seg.ago)
    let node
    if (seg && seg.tab && TABS.indexOf(seg.tab) >= 0) {
      node = button(text, `seg seg-link tone-${tone}`, () => switchTab(seg.tab), true)
      node.title = '탭으로 이동'
    } else {
      node = el('span', `seg tone-${tone}`, text)
    }
    if (seg && seg.bold) node.classList.add('bold')
    return node
  }

  const segsLine = (segs, cls) => {
    const d = el('div', cls || 'line')
    ;(Array.isArray(segs) ? segs : []).forEach(s => d.appendChild(renderSeg(s)))
    return d
  }

  const lineText = segs => (Array.isArray(segs) ? segs.map(s => str(s && s.text)).join('') : '')

  const renderLine = (b, tab) => {
    const d = segsLine(b.segs)
    // 승인·결정 탭의 "모두 보기 (N건)"·"최근 것만 보기" 줄은 away_all 보기 조작이다(§5.6.3, tab 링크 아님)
    const t = lineText(b.segs).trim()
    if (tab === 'decisions' && (/^모두 보기 \(\d+건\)$/.test(t) || t === '최근 것만 보기')) {
      const btn = button(t, 'link-like', () => setView({ away_all: !S.prefs.away_all }), true)
      const wrap = el('div', 'line')
      wrap.appendChild(btn)
      return wrap
    }
    return d
  }

  const renderNotice = b => {
    const level = NOTICE_LEVELS.indexOf(b.level) >= 0 ? b.level : 'info'
    const d = el('div', `notice notice-${level}`)
    const tag = { unsupported: '미지원', read_only: '읽기 전용', info: '안내', warn: '주의', error: '오류' }[level]
    d.appendChild(el('span', 'notice-tag', tag))
    d.appendChild(el('span', 'notice-text', b.text))
    return d
  }

  const isOpen = (key, dflt) => (Object.prototype.hasOwnProperty.call(S.open, key) ? S.open[key] : dflt)

  const renderItem = (b, tab) => {
    const key = `${tab}:item:${str(b.id)}`
    const actions = Array.isArray(b.actions) ? b.actions : []
    const detail = Array.isArray(b.detail) ? b.detail : []
    const expandable = detail.length > 0 || actions.some(a => a && a.in_detail)
    const open = expandable && isOpen(key, false)
    const box = el('div', 'item' + (open ? ' open' : ''))
    const row = el('div', 'item-row' + (expandable ? ' expandable' : ''))
    if (expandable) {
      row.setAttribute('role', 'button')
      row.tabIndex = 0
      row.setAttribute('aria-expanded', open ? 'true' : 'false')
      row.appendChild(el('span', 'caret', open ? '▾' : '▸'))
      const flip = () => {
        S.open[key] = !open
        renderBody()
      }
      row.addEventListener('click', flip)
      row.addEventListener('keydown', ev => {
        if (ev.target === row && (ev.key === 'Enter' || ev.key === ' ')) {
          ev.preventDefault()
          flip()
        }
      })
    }
    ;(Array.isArray(b.segs) ? b.segs : []).forEach(s => row.appendChild(renderSeg(s)))
    box.appendChild(row)
    ;(Array.isArray(b.sub) ? b.sub : []).forEach(segs => box.appendChild(segsLine(segs, 'line sub')))
    const always = actions.filter(a => a && !a.in_detail)
    if (always.length) {
      const ab = el('div', 'actions')
      always.forEach(a => ab.appendChild(renderAction(a)))
      box.appendChild(ab)
    }
    if (open) {
      const det = el('div', 'detail')
      detail.forEach(d => det.appendChild(renderBlock(d, tab)))
      const inner = actions.filter(a => a && a.in_detail)
      if (inner.length) {
        const ab = el('div', 'actions')
        inner.forEach(a => ab.appendChild(renderAction(a)))
        det.appendChild(ab)
      }
      box.appendChild(det)
    }
    return box
  }

  const renderGroup = (b, tab) => {
    const key = `${tab}:group:${str(b.id)}`
    const toggle = Array.isArray(b.toggle) && b.toggle.length === 2 ? b.toggle : null
    const open = toggle ? isOpen(key, !b.collapsed) : !b.collapsed
    const box = el('div', 'group' + (open ? ' open' : ''))
    const title = segsLine(b.title, 'group-title')
    if (toggle) {
      const flip = () => {
        S.open[key] = !open
        renderBody()
      }
      const t = button(open ? toggle[1] : toggle[0], 'small', flip)
      t.setAttribute('aria-expanded', open ? 'true' : 'false')
      title.appendChild(t)
    }
    box.appendChild(title)
    if (open) {
      const inner = el('div', 'group-body')
      ;(Array.isArray(b.blocks) ? b.blocks : []).forEach(x => inner.appendChild(renderBlock(x, tab)))
      box.appendChild(inner)
    }
    return box
  }

  const clamp01 = r => (typeof r === 'number' && r > 0 ? Math.min(1, r) : 0)

  const renderBars = b => {
    const box = el('div', 'bars')
    ;(Array.isArray(b.items) ? b.items : []).forEach(it => {
      const row = el('div', 'bar')
      row.appendChild(el('span', 'bar-label', it.label))
      const track = el('span', 'bar-track')
      const fill = el('span', 'bar-fill')
      fill.style.width = `${(clamp01(it.ratio) * 100).toFixed(1)}%` // CSSOM은 CSP style-src에 걸리지 않는다
      track.appendChild(fill)
      row.appendChild(track)
      row.appendChild(el('span', 'bar-text', it.text))
      box.appendChild(row)
    })
    return box
  }

  const renderTimeline = b => {
    const box = el('div', 'timeline')
    const from = Date.parse(str(b.from))
    const to = Date.parse(str(b.to))
    const span = to - from
    const rows = Array.isArray(b.rows) ? b.rows : []
    if (Number.isNaN(from) || Number.isNaN(to) || span <= 0 || !rows.length) {
      box.appendChild(el('div', 'line tone-dim', '그릴 기록이 없다'))
    } else {
      rows.forEach(r => {
        const row = el('div', 'tl-row')
        row.appendChild(el('span', `tl-id tone-${toneOf(r.tone)}`, r.id))
        const track = el('span', 'tl-track')
        ;(Array.isArray(r.spans) ? r.spans : []).forEach(sp => {
          const s = Date.parse(str(sp.start))
          const e = sp.end ? Date.parse(str(sp.end)) : to
          if (Number.isNaN(s) || Number.isNaN(e)) return
          const left = Math.max(0, Math.min(1, (s - from) / span))
          const right = Math.max(left, Math.min(1, (e - from) / span))
          const seg = el('span', `tl-span tone-${toneOf(r.tone)}`, sp.char)
          seg.style.left = `${(left * 100).toFixed(2)}%`
          seg.style.width = `${Math.max(0.6, (right - left) * 100).toFixed(2)}%`
          seg.title = `${str(sp.state)} · ${str(sp.start)} ~ ${sp.end ? str(sp.end) : '지금'}`
          track.appendChild(seg)
        })
        row.appendChild(track)
        box.appendChild(row)
      })
      const axis = el('div', 'tl-axis tone-dim')
      axis.appendChild(el('span', '', `${fmtDur(span)} 전`))
      axis.appendChild(el('span', '', '지금'))
      box.appendChild(axis)
    }
    if (b.legend) box.appendChild(el('div', 'line tone-dim', b.legend))
    return box
  }

  // ------------------------------------------------------------ 행동 (§5.6.0 화면 동작 규칙)

  const uiOf = a => {
    if (!S.ui[a.id]) S.ui[a.id] = { phase: 'idle', text: '', value: a.select ? str(a.select.value) : '' }
    return S.ui[a.id]
  }
  const resetUi = a => {
    delete S.ui[a.id]
  }
  const safeEndpoint = (ep, method) => {
    const e = str(ep)
    if (e.charAt(0) !== '/' || e.charAt(1) === '/' || e.charAt(1) === '\\') return null
    if (method === 'LINK') return e.indexOf('/previews/') === 0 ? e : null
    if (method === 'GET') return e.indexOf('/api/doc?') === 0 ? e : null
    return e.indexOf('/api/') === 0 ? e : null
  }
  const confirmText = (a, text) => {
    const t = str(text)
    const cut = t.length > 40 ? t.slice(0, 40) + '…' : t
    return str(a.confirm && a.confirm.text).split('{text}').join(cut)
  }

  const renderAction = a => {
    const box = el('div', a && a.kind === 'doc' && S.docs[a.id] ? 'action wide' : 'action')
    if (!a || typeof a !== 'object' || !a.id) return box
    const busy = !!S.busy[a.id]
    const style = a.style === 'primary' ? 'primary' : a.style === 'current' ? 'current' : ''

    if (a.method === 'LINK') {
      const href = safeEndpoint(a.endpoint, 'LINK')
      if (href) {
        const link = el('a', 'btn link', a.label)
        link.href = href
        link.target = '_blank'
        link.rel = 'noopener noreferrer'
        box.appendChild(link)
      } else {
        box.appendChild(el('span', 'tone-err', `열 수 없는 주소다: ${str(a.label)}`))
      }
      return box
    }

    const ui = uiOf(a)
    const controls = el('div', 'action-controls')
    box.appendChild(controls)

    if (a.input) {
      if (ui.phase === 'idle') {
        controls.appendChild(actionButton(a, a.label, style, busy, () => {
          ui.phase = 'input'
          renderAfterUi(a)
        }))
      } else if (ui.phase === 'input') {
        const label = el('label', 'input-label')
        label.appendChild(el('span', '', a.input.label))
        const field = el('input', 'text-input')
        field.type = 'text'
        field.maxLength = Number(a.input.max) || 8000
        field.placeholder = str(a.input.placeholder)
        field.value = ui.text
        field.setAttribute('data-action', str(a.id))
        field.addEventListener('input', () => { ui.text = field.value })
        const go = () => {
          if (!ui.text.trim()) return
          ui.phase = 'confirm'
          renderAfterUi(a)
        }
        field.addEventListener('keydown', ev => {
          if (ev.key === 'Enter' && !ev.isComposing) {
            ev.preventDefault()
            go()
          } else if (ev.key === 'Escape') {
            resetUi(a)
            renderAfterUi(a)
          }
        })
        label.appendChild(field)
        controls.appendChild(label)
        controls.appendChild(button('확인', 'primary', go))
        controls.appendChild(button('취소', '', () => { resetUi(a); renderAfterUi(a) }))
      } else {
        controls.appendChild(el('span', 'confirm-text', confirmText(a, ui.text)))
        const field = a.input.field
        controls.appendChild(actionButton(a, a.confirm ? a.confirm.ok : '보내기', 'primary', busy, () => {
          const body = Object.assign({}, a.body || {})
          body[field] = ui.text.trim()
          runAction(a, body)
        }))
        controls.appendChild(button(a.confirm ? a.confirm.cancel : '취소', '', () => { resetUi(a); renderAfterUi(a) }))
      }
    } else if (a.select) {
      const label = el('label', 'input-label')
      label.appendChild(el('span', '', a.label))
      const sel = el('select', 'select')
      ;(Array.isArray(a.select.options) ? a.select.options : []).forEach(o => {
        const opt = el('option', '', o.label)
        opt.value = str(o.value)
        sel.appendChild(opt)
      })
      sel.value = ui.value
      sel.disabled = busy
      sel.addEventListener('change', () => {
        ui.value = sel.value
        ui.phase = ui.value === str(a.select.value) ? 'idle' : 'chosen'
        renderAfterUi(a)
      })
      label.appendChild(sel)
      controls.appendChild(label)
      if (ui.value !== str(a.select.value)) {
        const opt = (a.select.options || []).find(o => str(o.value) === ui.value)
        const field = a.select.field
        controls.appendChild(actionButton(a, `적용: ${opt ? str(opt.label) : ui.value}`, 'primary', busy, () => {
          const body = Object.assign({}, a.body || {})
          body[field] = ui.value
          runAction(a, body)
        }))
        controls.appendChild(button('취소', '', () => { resetUi(a); renderAfterUi(a) }))
        if (opt && opt.help) box.appendChild(el('div', 'help', opt.help))
      }
    } else if (a.steps === 2) {
      if (ui.phase === 'idle') {
        controls.appendChild(actionButton(a, a.label, style, busy, () => {
          ui.phase = 'confirm'
          renderAfterUi(a)
        }))
      } else {
        controls.appendChild(el('span', 'confirm-text', a.confirm ? confirmText(a, '') : `${str(a.label)}?`))
        controls.appendChild(actionButton(a, a.confirm ? a.confirm.ok : '확인', 'primary', busy, () => runAction(a, a.body || {})))
        controls.appendChild(button(a.confirm ? a.confirm.cancel : '취소', '', () => { resetUi(a); renderAfterUi(a) }))
      }
    } else {
      const isDoc = a.method === 'GET' && a.kind === 'doc'
      const label = isDoc && S.docs[a.id] ? '문서 다시 읽기' : a.label
      const b = actionButton(a, label, style, busy, () => runAction(a, a.body || {}))
      if (style === 'current') {
        b.disabled = true
        b.setAttribute('aria-pressed', 'true')
      }
      controls.appendChild(b)
      if (isDoc && S.docs[a.id]) controls.appendChild(button('닫기', '', () => { delete S.docs[a.id]; renderBody() }))
    }

    if (a.change && a.record) box.appendChild(el('div', 'record', a.record))
    if (a.kind === 'doc' && S.docs[a.id]) box.appendChild(docBox(S.docs[a.id]))
    return box
  }

  const actionButton = (a, label, style, busy, onClick) => {
    const b = button(busy ? `${str(label)} …` : label, style, onClick)
    b.disabled = busy
    return b
  }

  // 단계 상태가 바뀌면 그 행동이 있는 곳만 다시 그린다(모델 탭은 따로 그린다)
  const renderAfterUi = a => {
    renderBody()
    renderStatus()
    if (a && S.ui[a.id] && S.ui[a.id].phase === 'input') {
      const f = document.querySelector(`input[data-action="${CSS.escape(str(a.id))}"]`)
      if (f) {
        f.focus()
        f.setSelectionRange(f.value.length, f.value.length)
      }
    }
  }

  const docBox = doc => {
    const box = el('div', 'doc')
    if (doc.error) {
      box.appendChild(el('div', 'tone-err', doc.error))
      return box
    }
    const d = doc.data || {}
    box.appendChild(el('div', 'doc-title', `문서 · ${str(d.path)}`))
    const pre = el('pre', 'doc-lines')
    pre.textContent = (Array.isArray(d.lines) ? d.lines : []).map(str).join('\n')
    box.appendChild(pre)
    if (Number(d.more) > 0) box.appendChild(el('div', 'tone-dim', `외 ${Number(d.more)}줄`))
    return box
  }

  const runAction = async (a, body) => {
    if (S.busy[a.id]) return
    const method = a.method === 'GET' ? 'GET' : 'POST'
    const ep = safeEndpoint(a.endpoint, method)
    if (!ep) {
      setResult(false, `보낼 수 없는 주소다: ${str(a.endpoint)}`)
      return
    }
    // 새 창은 클릭과 같은 흐름에서 열어야 막히지 않는다. 새 창이 관제 화면을 되짚지 못하게 끊는다
    let w = null
    if (a.open) {
      w = window.open('', '_blank')
      if (w) w.opener = null
    }
    S.busy[a.id] = true
    renderBody()
    const res = method === 'GET' ? await api('GET', ep) : await api('POST', ep, body)
    delete S.busy[a.id]
    if (a.kind === 'doc' && method === 'GET') {
      S.docs[a.id] = res.ok ? { data: res.data } : { error: res.error.message }
      if (!res.ok) setResult(false, res.error.message)
      renderBody()
      return
    }
    const data = res.data && typeof res.data === 'object' ? res.data : {}
    if (res.ok) {
      resetUi(a)
      setResult(true, data.message || '완료')
      const href = a.open ? safeEndpoint(data.href, 'LINK') : null
      if (a.open) {
        if (w && href) w.location.href = href
        else if (w) w.close()
        if (!w && href) setResult(true, `${str(data.message)} · 새 창이 막혔다. 브라우저의 팝업 허용 뒤 다시 누른다`)
      }
      if (ep === '/api/shutdown') {
        S.stopped = true
        clearTimeout(S.timer)
        banner('서버를 껐다. 다시 쓰려면 터미널에서 서버를 다시 띄운다')
        renderBody()
        return
      }
    } else {
      if (w) w.close()
      setResult(false, res.error.message)
      if (res.error.code !== 'busy' && a.input) resetUi(a)
    }
    renderBody()
    if (!S.stopped) {
      await loadSession(true)
      refreshView()
    }
  }

  // ------------------------------------------------------------ 모델·effort (§5.9)

  const sameMap = (x, y) => {
    if (!x || !y) return false
    const kx = Object.keys(x)
    return kx.length === Object.keys(y).length && kx.every(k => x[k] === y[k])
  }
  const presetOf = (m, models) => {
    const keys = Object.keys(m.presets || {})
    const hit = keys.find(k => sameMap(m.presets[k], models))
    return hit ? str((m.preset_labels || {})[hit] || hit) : '사용자 지정'
  }
  const recordTail = () => {
    const s = S.session
    if (!s) return ''
    if (s.mode === 'write') return s.session_id ? ` · 사용자 세션 ${str(s.session_id)}로 실행` : ''
    if (s.mode === 'test') return ' · 테스트 모드'
    return ''
  }

  const loadModels = async () => {
    if (S.modelsLoading) return
    S.modelsLoading = true
    const res = await api('GET', '/api/models')
    S.modelsLoading = false
    if (res.ok && res.data) {
      S.models = res.data
      S.modelsError = null
    } else {
      S.modelsError = res.error.message
    }
    if (S.prefs.tab === 'models') renderModelsBody()
  }

  const renderModelsBody = () => {
    const body = $('body')
    clearChildren(body)
    body.appendChild(renderModels())
  }

  const line = (text, tone) => el('div', `line tone-${toneOf(tone)}`, text)

  const renderModels = () => {
    const root = el('div', 'models')
    const m = S.models
    if (S.modelsError) root.appendChild(renderNotice({ level: 'warn', text: `모델 설정을 불러오지 못했다: ${S.modelsError}` }))
    if (!m) {
      root.appendChild(line(S.modelsError ? '' : '불러오는 중…', 'dim'))
      return root
    }
    const can = m.can_apply === true
    const E = S.mEdit
    root.appendChild(el('h3', 'section', '서브에이전트 모델'))
    if (!m.current) {
      root.appendChild(line(m.error || '모델 설정을 읽을 수 없다.', 'warn'))
    } else {
      const roles = Array.isArray(m.roles) ? m.roles : Object.keys(m.current)
      const models = Array.isArray(m.models) ? m.models : []
      const selected = E.draft || m.current
      const dirty = !!E.draft && !sameMap(selected, m.current)
      const saving = E.phase === 'saving'
      const valid = selected.implementer !== selected.verifier
      root.appendChild(line(`현재 파일: ${presetOf(m, m.current)}`, 'plain'))
      root.appendChild(line(`선택: ${presetOf(m, selected)}${dirty ? ' · 미적용' : ' · 파일과 일치'}`, dirty ? 'warn' : 'dim'))
      if (E.message) root.appendChild(line(E.message, E.phase === 'error' ? 'err' : E.phase === 'saved' ? 'ok' : 'info'))
      if (!valid) root.appendChild(line('Implementer와 Verifier는 서로 다른 모델로 선택해야 한다.', 'warn'))
      if (can && !saving) {
        const presets = el('div', 'actions')
        Object.keys(m.presets || {}).forEach(p => {
          const on = sameMap(m.presets[p], selected)
          presets.appendChild(button(str((m.preset_labels || {})[p] || p), on ? 'primary' : '', () => editModels(() => Object.assign({}, m.presets[p]))))
        })
        root.appendChild(presets)
      }
      const grid = el('div', 'role-grid')
      roles.forEach(role => {
        const cell = el('div', 'role')
        if (can && !saving) {
          const label = el('label', 'input-label')
          label.appendChild(el('span', 'role-name', role))
          const sel = el('select', 'select')
          models.forEach(x => {
            const o = el('option', '', x)
            o.value = x
            sel.appendChild(o)
          })
          sel.value = str(selected[role])
          sel.addEventListener('change', () => editModels(d => Object.assign(d, { [role]: sel.value })))
          label.appendChild(sel)
          cell.appendChild(label)
        } else {
          cell.appendChild(line(`${role}: ${str(selected[role])}`, 'plain'))
        }
        if (selected[role] !== m.current[role]) cell.appendChild(line(`  파일: ${str(m.current[role])} → 선택: ${str(selected[role])}`, 'dim'))
        grid.appendChild(cell)
      })
      root.appendChild(grid)
      if (can && !saving && E.draft) {
        const act = el('div', 'action')
        const ctl = el('div', 'action-controls')
        if (dirty && valid) ctl.appendChild(button('모델 설정 적용', 'primary', saveModels))
        ctl.appendChild(button('선택 취소 · 파일 다시 읽기', '', discardModels))
        act.appendChild(ctl)
        if (dirty && valid) act.appendChild(el('div', 'record', MODEL_RECORD + recordTail()))
        root.appendChild(act)
      }
      root.appendChild(line('프리셋·개별 선택은 미리보기다. 적용 시 MD 파일을 수정하고 재확인한다. Git 변경으로 남으므로 통합 전 사용자가 커밋한다. 기존 실행은 그대로다.', 'dim'))
      root.appendChild(line('Manager는 메인 세션의 /model로 변경한다. OmniRoute의 실제 모델은 여기서 확인할 수 없다.', 'dim'))
      if (!can) root.appendChild(line('읽기 전용 설정', 'dim'))
    }
    if (m.owner_note) root.appendChild(line(m.owner_note, 'info'))
    root.appendChild(el('h3', 'section', '실행 모델 (Claude Code 보고)'))
    if (m.runtime_note) root.appendChild(renderNotice({ level: 'unsupported', text: m.runtime_note }))
    root.appendChild(renderEffort(m, can))
    return root
  }

  const editModels = fn => {
    const m = S.models
    if (!m || !m.current) return
    const E = S.mEdit
    if (!E.draft) {
      E.expected = Object.assign({}, m.current)
      E.draft = Object.assign({}, m.current)
    }
    E.draft = fn(Object.assign({}, E.draft))
    E.phase = 'idle'
    E.message = ''
    renderModelsBody()
  }

  const discardModels = () => {
    S.mEdit = { draft: null, expected: null, phase: 'idle', message: '' }
    renderModelsBody()
    loadModels()
  }

  const saveModels = async () => {
    const E = S.mEdit
    if (!E.draft || E.phase === 'saving') return
    E.phase = 'saving'
    E.message = 'MD 파일에 적용 중…'
    renderModelsBody()
    const res = await api('POST', '/api/actions/model-apply', { draft: E.draft, expected: E.expected })
    if (res.ok) {
      const msg = (res.data && res.data.message) || '적용 완료'
      S.mEdit = { draft: null, expected: null, phase: 'saved', message: msg }
      setResult(true, msg)
    } else {
      E.phase = 'error'
      E.message = res.error.message
      setResult(false, res.error.message)
    }
    await loadModels()
    renderModelsBody()
  }

  const renderEffort = (m, can) => {
    const box = el('div', 'effort')
    box.appendChild(el('h3', 'section', '서브에이전트 effort'))
    const ev = m.effort
    if (!ev || ev.available !== true) {
      box.appendChild(renderNotice({ level: 'warn', text: (ev && ev.reason) || 'effort 설정을 읽을 수 없다' }))
      return box
    }
    const roles = Array.isArray(ev.roles) ? ev.roles : []
    const levels = Array.isArray(ev.levels) ? ev.levels : []
    const E = S.eEdit
    const editable = ev.editable === true && can
    const saving = E.phase === 'saving'
    const current = ev.expected || {}
    const selected = E.draft || current
    const dirty = !!E.draft && !sameMap(selected, current)
    if (E.message) box.appendChild(line(E.message, E.phase === 'error' ? 'err' : E.phase === 'saved' ? 'ok' : 'info'))
    const grid = el('div', 'role-grid')
    roles.forEach(r => {
      const cell = el('div', 'role')
      if (editable && !saving) {
        const label = el('label', 'input-label')
        label.appendChild(el('span', 'role-name', r.role))
        const sel = el('select', 'select')
        const none = el('option', '', '미설정')
        none.value = ''
        sel.appendChild(none)
        levels.forEach(x => {
          const o = el('option', '', x)
          o.value = x
          sel.appendChild(o)
        })
        sel.value = str(selected[r.role])
        sel.addEventListener('change', () => editEffort(r.role, sel.value === '' ? null : sel.value))
        label.appendChild(sel)
        cell.appendChild(label)
        if (selected[r.role] !== current[r.role]) {
          cell.appendChild(line(`  파일: ${current[r.role] == null ? '미설정' : current[r.role]} → 선택: ${selected[r.role] == null ? '미설정' : selected[r.role]}`, 'dim'))
        }
      } else {
        cell.appendChild(line(`${str(r.role)}: ${str(r.label)}`, 'plain'))
      }
      grid.appendChild(cell)
    })
    box.appendChild(grid)
    if (ev.editable !== true) {
      box.appendChild(renderNotice({
        level: 'unsupported',
        text: `effort 편집: ${str(ev.support_label)} · Claude Code가 frontmatter를 읽는 것은 확인했지만 실제 적용은 확인하지 않았다`,
      }))
    } else if (editable && !saving && E.draft) {
      const act = el('div', 'action')
      const ctl = el('div', 'action-controls')
      if (dirty) ctl.appendChild(button('effort 적용', 'primary', saveEffort))
      ctl.appendChild(button('선택 취소 · 파일 다시 읽기', '', discardEffort))
      act.appendChild(ctl)
      if (dirty) act.appendChild(el('div', 'record', EFFORT_RECORD + recordTail()))
      box.appendChild(act)
    }
    return box
  }

  const editEffort = (role, value) => {
    const ev = S.models && S.models.effort
    if (!ev || !ev.expected) return
    const E = S.eEdit
    if (!E.draft) {
      E.expected = Object.assign({}, ev.expected)
      E.draft = Object.assign({}, ev.expected)
    }
    E.draft[role] = value
    E.phase = 'idle'
    E.message = ''
    renderModelsBody()
  }

  const discardEffort = () => {
    S.eEdit = { draft: null, expected: null, phase: 'idle', message: '' }
    renderModelsBody()
    loadModels()
  }

  const saveEffort = async () => {
    const E = S.eEdit
    if (!E.draft || E.phase === 'saving') return
    E.phase = 'saving'
    E.message = 'MD 파일에 적용 중…'
    renderModelsBody()
    const res = await api('POST', '/api/actions/effort-apply', { draft: E.draft, expected: E.expected })
    if (res.ok) {
      const msg = (res.data && res.data.message) || '적용 완료'
      S.eEdit = { draft: null, expected: null, phase: 'saved', message: msg }
      setResult(true, msg)
    } else {
      E.phase = 'error'
      E.message = res.error.message
      setResult(false, res.error.message)
    }
    await loadModels()
    renderModelsBody()
  }

  // ------------------------------------------------------------ 시작

  const renderMode = () => {
    const s = S.session
    const chip = $('mode')
    if (!s) {
      chip.hidden = true
      return
    }
    const text = s.mode === 'write' ? `변경 가능 · 기록 이름 ${str(s.by)}`
      : s.mode === 'test' ? `테스트 모드 · 기록 이름 ${str(s.by)}`
        : '읽기 전용'
    chip.textContent = text
    chip.title = s.mode === 'read-only' ? str(s.read_only_reason) : (s.session_expires ? `사용자 세션 만료 ${str(s.session_expires)}` : '')
    chip.className = 'chip chip-' + (s.mode === 'write' ? 'ok' : s.mode === 'test' ? 'warn' : 'dim')
    chip.hidden = false
    $('project').textContent = str(s.project_name)
    $('project').title = str(s.root)
    document.title = `AsterBraid · ${str(s.project_name)}`
  }

  const loadSession = async quiet => {
    const res = await api('GET', '/api/session')
    if (res.ok && res.data) {
      S.session = res.data
      S.csrf = res.data.csrf
      renderMode()
      return true
    }
    if (!quiet && res.status !== 401) banner(`접속 정보를 읽지 못했다: ${res.error.message}`)
    return false
  }

  const onKey = ev => {
    if (ev.altKey || ev.ctrlKey || ev.metaKey) return
    const t = ev.target
    if (t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
    const n = Number(ev.key)
    if (n >= 1 && n <= 9 && String(n) === ev.key) {
      ev.preventDefault()
      switchTab(TABS[n - 1])
    }
  }

  const start = async () => {
    document.querySelectorAll('#tabs [data-tab]').forEach(b => {
      b.addEventListener('click', () => switchTab(b.getAttribute('data-tab')))
    })
    document.addEventListener('keydown', onKey)
    const interval = $('interval')
    interval.addEventListener('change', () => {
      const v = Number(interval.value)
      if (INTERVALS.indexOf(v) >= 0) S.prefs.interval = v
      savePrefs()
      schedule()
    })
    const ok = await loadSession(false)
    if (!ok) return
    loadPrefs()
    interval.value = String(S.prefs.interval)
    switchTab(S.prefs.tab)
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start)
  else start()
})()
