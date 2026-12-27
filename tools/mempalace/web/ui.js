import { safe as h, pageLink, route, obsidian } from './reading.js'
export { h, pageLink, route, obsidian }

export const $ = (selector, node = document) => node.querySelector(selector)
export const all = (selector, node = document) => [...node.querySelectorAll(selector)]
export const main = $('#content')
export const host = (value) => window.webkit?.messageHandlers?.desk?.postMessage(value)
export const panel = $('#panel')
export const composer = $('#composer')
export const S = {
  home: null,
  desk: null,
  items: [],
  cards: new Map(),
  route: {},
  article: null,
  cover: 0,
  epoch: 0,
  locked: false,
  focus: false,
  back: false,
}
const embedded = $('meta[name=library-key]').content
export const launched = !!embedded && /^#desk=[\w-]{43}$/.test(location.hash)
if (launched) {
  sessionStorage.setItem('desk-window', embedded + '.' + location.hash.slice(6))
  history.replaceState(null, '', location.pathname + '#inbox')
}
const [owner, inboxKey] = (sessionStorage.getItem('desk-window') || '').split('.')
export const personal = !!(embedded && owner === embedded && inboxKey)
if (location.hash.startsWith('#key=')) {
  if (!embedded) {
    sessionStorage.setItem('local-key', location.hash.slice(5))
    sessionStorage.removeItem('local-until')
  }
  history.replaceState(null, '', location.pathname + (embedded ? '#home' : '#library?role=diary'))
}
const lastDeadline = !embedded && Number(sessionStorage.getItem('local-until'))
if (!embedded && lastDeadline && lastDeadline <= Date.now()) sessionStorage.removeItem('local-key')
let key = embedded || sessionStorage.getItem('local-key') || ''
export const unlocked = () => !!(embedded || (key && sessionStorage.getItem('local-key') === key))
export function lock() {
  key = ''
  sessionStorage.removeItem('local-key')
  sessionStorage.removeItem('local-until')
  S.locked = true
  document.body.replaceChildren()
  location.replace(location.pathname + '?locked')
}

export const roles = {
  project: '项目',
  knowledge: '知识',
  decision: '决定',
  review: '复盘',
  daily: '每日阅读',
  diary: '日记',
  source: '原始资料',
  evidence: '历史材料',
}
export const fmt = (day) => (day ? day.slice(0, 10).replaceAll('-', '.') : '')
export const short = (day) => fmt(day).slice(5)
export const zhDate = (day, year = false) =>
  new Date(day + 'T12:00:00').toLocaleDateString('zh-CN', {
    year: year ? 'numeric' : undefined,
    month: 'long',
    day: 'numeric',
    weekday: 'long',
  })
export function dateOffset(days, day = S.home.today) {
  const d = new Date(day + 'T00:00:00Z')
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}
export const dayDiff = (from, to = S.home.today) =>
  Math.round((Date.parse(to) - Date.parse(from.slice(0, 10))) / 86400000)
export function when(day) {
  const n = dayDiff(day)
  return n === 0 ? '今天' : n === 1 ? '昨天' : n > 1 && n < 7 ? n + ' 天前' : fmt(day)
}
export const counter = (n) => String(n).padStart(2, '0')
export const projectName = (id) =>
  id === 'diary' ? '私人日记' : S.home.projects.find((p) => p.project === id)?.title || id
export const clip = (s = '', n = 72) =>
  s.length > n
    ? Array.from(s)
        .slice(0, n)
        .join('')
        .trimEnd()
        .replace(/[。；，、：,.:]+$/u, '') + '…'
    : s
export const unique = (cards) => [...new Map(cards.filter(Boolean).map((c) => [c.vault_path, c])).values()]
export const linkFor = (page, anchor) => (anchor ? route('note', { p: page, at: anchor }) : pageLink(page))
// A hit inside a conversation knows its page and its place there. A title match does not.
export const answerLink = (hit) =>
  route('chats', { id: hit.id, ...(hit.at == null ? {} : { page: hit.page, n: hit.at, hit: 1 }) })
export const saved = (page) => S.desk.saved.find((s) => s.page === page)
export const position = (page) => S.desk.history.find((s) => s.page === page)
export const savedPages = (list) => list.map((row) => S.cards.get(row.page)).filter(Boolean)
export const dueNow = () =>
  S.desk.saved.filter((s) => s.due && s.due <= S.home.today).sort((a, b) => a.due.localeCompare(b.due))
export const noteText = (n) => (n.text || n.quote || '').split('\n')[0]
export const openTasks = () => S.desk.notes.filter((n) => n.kind === '待办' && !n.done)
export function projectStep(item) {
  const tasks = S.desk.notes.filter((n) => n.kind === '待办' && n.project === item.project)
  const active = tasks.find((n) => !n.done)
  // A finished task covers the step it came from, not one written on the page since. Within
  // one day only the wording can tell the two apart.
  const covers = (n) => {
    const written = (item.updated || item.date || '').slice(0, 10)
    const made = n.created.slice(0, 10)
    return written < made || (written === made && n.text.trim() === (item.next_step || '').trim())
  }
  const completed = tasks.find((n) => n.done && n.source === item.vault_path && covers(n))
  return {
    active,
    completed,
    text: active?.text || completed?.text || item.next_step || item.summary,
    state: active ? '待办' : completed ? '已完成' : '下一步',
  }
}
export const relatedNotes = (item) =>
  S.desk.notes.filter(
    (n) => n.source === item.vault_path || (item.role === 'project' && n.project === item.project)
  )
export const progressLabel = (p) => (p >= 0.995 ? '已读完' : p < 0.03 ? '刚开始' : Math.round(p * 100) + '%')
export const isWeb = (url) => /^https?:\/\/[^/\s]+/i.test(url || '')
export const paths = {
  inbox: 'M3 5h18v14H3zM3 6l9 7 9-7M3 18l6-6m6 0 6 6',
  chats: 'M4 4h13v11H9l-5 4zM18 9h3v12l-4-3h-5v-2M8 8h5m-5 3h3',
  search: 'M20.5 20.5 16 16 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0',
  arrow: 'M4 12h15m-6-6 6 6-6 6',
  back: 'M20 12H5m6 6-6-6 6-6',
  left: 'm15 6-6 6 6 6',
  down: 'm6 9 6 6 6-6',
  up: 'm6 15 6-6 6 6',
  right: 'm9 6 6 6-6 6',
  external: 'M6 18 18 6M7 6h11v11',
  home: 'M3 9 12 2l9 7v11a1 1 0 0 1-1 1h-5v-8H9v8H4a1 1 0 0 1-1-1Z',
  bookmark: 'M6 3h12a.7.7 0 0 1 .7.7V21L12 16.4 5.3 21V3.7A.7.7 0 0 1 6 3Z',
  plus: 'M5 12h14M12 5v14',
  minus: 'M5 12h14',
  task: 'M4 5h15M4 11h9M4 17h6M18 13v8m-4-4h8',
  capture: 'M20 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h6M10 11 18 3a2.2 2.2 0 0 1 3 3l-8 8-4 1z',
  notes: 'M5 3h14a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1ZM8 3v18m3-13h6m-6 4h4',
  library: 'M4 4v16M8 4v16m4-14v14m3-16 5 15',
  project: 'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18',
  decision: 'M5 3v7a3 3 0 0 0 3 3h8a3 3 0 0 1 3 3v4m-4-4 4 4 4-4M5 20V9m14-5v3a3 3 0 0 1-3 3h-4',
  knowledge: 'M3 5q5-2 9 2v14q-4-4-9-2ZM21 5q-5-2-9 2v14q4-4 9-2Z',
  review: 'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l3 2',
  daily: 'M4 5h13v14H5a2 2 0 0 1-2-2V5m14 3h4v9a2 2 0 0 1-2 2h-2M7 9h6m-6 4h5',
  diary: 'M6 3h12v18H6zm3 0v18m3-14h3',
  timeline: 'M5 3v4m0 4v3m0 3v4m5-15h10M10 12h7m-7 6h9M3 9h4M3 16h4',
  source: 'M6 3h8l5 5v13H6zm8 0v6h5m-10 4h7m-7 4h5',
  clock: 'M12 7v5l3 2M3 12a9 9 0 1 1 18 0 9 9 0 1 1-18 0',
  lock: 'M6 10h12v10H6zM8 10V7a4 4 0 0 1 8 0v3m-4 4v2',
  check: 'm4 12 5 5L20 6',
  calendar: 'M4 5h16v16H4zM4 10h16M8 3v4M16 3v4',
  close: 'm6 6 12 12m0-12L6 18',
  copy: 'M9 8h11v13H9zM15 5V3H4v13h2',
  moon: 'M20.8 14A9.2 9.2 0 1 1 10 3.2 8 8 0 0 0 20.8 14Z',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
  tune: 'M3 7h4m5 0h9M3 17h9m5 0h4M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0m5 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
  shuffle: 'M4 6h3c5 0 5 12 10 12h4m-3-3 3 3-3 3M4 18h3c2 0 3-2 4-3m3-6c1-2 2-3 4-3h3m-3-3 3 3-3 3',
  quote: 'M5 17c5-1 5-4 5-10H4v6h5m6 4c5-1 5-4 5-10h-6v6h5',
  link: 'M10 13a4.8 4.8 0 0 0 7 .2l3-3a4.6 4.6 0 1 0-6.5-6.5l-1.8 1.8M14 11a4.8 4.8 0 0 0-7-.2l-3 3a4.6 4.6 0 1 0 6.5 6.5l1.8-1.8',
  focus: 'M3 9V4h6m6 0h6v5m0 6v5h-6m-6 0H3v-5',
  exit: 'M9 4v5H3m18 0h-6V4M3 15h6v5m6 0v-5h6',
  list: 'M4 6h1m0 6H4m0 6h1M9 6h11m-11 6h11M9 18h11',
  keyboard: 'M3 5h18v14H3zM7 9h.5M11 9h.5M15 9h1M7 12h.5m3.5 0h.5m3.5 0h1M8 15h8',
  edit: 'M4 16 16.5 3.5a2.8 2.8 0 0 1 4 4L8 20l-5 1zM14 6l4 4',
  info: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0m-9-1v5m0-9v.2',
  reread: 'M16 9a7 7 0 1 1-7-7h1a7 7 0 0 1 6 7ZM9 5.5v4l2.5 1.5M18 14v8m-4-4h8',
  side: 'M3 4h18v16H3ZM14 4v16m3-12h1m-1 4h1',
  ellipsis: 'M5 12h.5m6.2 0h.5m6.2 0h.5',
}
export const icon = (name, size = 18) =>
  `<svg class="ico i-${h(name)}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name] || paths.source}"/></svg>`
export const action = (id, label, glyph, extra = '', size = 18, attrs = '') =>
  `<button type="button" class="icon-btn ${extra}" data-act="${id}" aria-label="${h(label)}" title="${h(label)}" ${attrs}>${icon(glyph, size)}</button>`
export const saveButton = (page) => {
  if (S.desk.readOnly || !S.cards.has(page)) return ''
  const on = !!saved(page)
  return action(
    'save',
    on ? '取消收藏' : '收藏',
    'bookmark',
    on ? 'inked' : '',
    18,
    `data-page="${h(page)}" aria-pressed="${on}"`
  )
}
export const go = (url, label, glyph = 'arrow') =>
  `<a class="go" href="${h(url)}">${glyph === 'left' ? icon(glyph, 15) + h(label) : h(label) + icon(glyph, 15)}</a>`
export const empty = (text, action = '') => `<div class="empty"><p>${h(text)}</p>${action}</div>`
export const heading = (title, aside = '', count = '') =>
  `<div class="heading"><h2>${h(title)}${count !== '' ? `<small>${h(count)}</small>` : ''}</h2>${aside}</div>`
export const art = (name, w = 80) =>
  `<svg class="art" width="${w}" height="${Math.round(w * 0.8)}" viewBox="0 0 100 80" aria-hidden="true"><use href="/art.svg#${h(name)}"/></svg>`
// Each project has its own small drawing. An unknown one gets the shared stack of books.
const drawn = ['second-brain', 'field-notes', 'board-games']
export const projectArt = (id) => (drawn.includes(id) ? id : 'second-brain')
export const preview = (page, title, extra = '', attrs = '') =>
  `<button type="button" class="preview ${extra}" data-act="preview" data-page="${h(page)}" ${attrs}>${h(title)}${icon('side', 15)}</button>`
export const label = (item) => h(roles[item.role] || item.room || '笔记')
export const tabs = (view, values, params, key) =>
  `<div class="tabs">${values.map(([value, text]) => `<a ${String(params[key] || '') === value ? 'aria-current="page"' : ''} href="${h(route(view, { ...params, [key]: value }))}">${h(text)}</a>`).join('')}</div>`
export const option = (id, name, current) =>
  `<option value="${h(id)}" ${id === current ? 'selected' : ''}>${h(name)}</option>`
// A looser match says first which of the words it does not have.
export const lacking = (hit) => (hit.missing?.length ? `没提到「${hit.missing.join('」「')}」 · ` : '')
export const unquote = (s) => s.trim().replace(/^(?:"(.+)"|“(.+)”|「(.+)」)$/, '$1$2$3')
export const stem = (s, q) => {
  if (!q) return h(s)
  const words = unquote(q)
    .split(/\s+/)
    .slice(0, 8)
    .map((x) => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
    .filter(Boolean)
  if (!words.length) return h(s)
  const parts = String(s).split(new RegExp('(' + words.join('|') + ')', 'ig'))
  return parts.map((x, i) => (i % 2 ? '<mark>' + h(x) + '</mark>' : h(x))).join('')
}

async function request(path, config = {}) {
  let res
  try {
    res = await fetch('/api/' + path, {
      ...config,
      cache: 'no-store',
      headers: {
        'X-Library-Key': key,
        ...(personal && (path.startsWith('personal/') || path === 'desk/settings')
          ? { 'X-Inbox-Key': inboxKey }
          : {}),
        ...(config.body ? { 'Content-Type': 'application/json' } : {}),
      },
    })
  } catch (err) {
    if (err.name === 'AbortError') throw err
    throw Error('连接断开了，请重新打开第二大脑。')
  }
  if (!res.ok) throw Object.assign(Error(await res.text()), { status: res.status })
  return res.json()
}
export function api(name, params = {}, signal) {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== '' && v != null) qs.set(k, v)
  return request(name + '?' + qs, { signal })
}
export const post = (name, data, keepalive = false, space = 'desk') =>
  request(space + '/' + name, { method: 'POST', body: JSON.stringify(data), keepalive })
let change = 0
export async function refreshDesk() {
  const version = ++change
  const desk = await api('desk')
  if (change === version) S.desk = desk
}
export async function update(name, data) {
  const result = await post(name, data)
  await refreshDesk()
  return result
}
let hide
export function toast(message, link = '', label = '', undo = null) {
  const node = $('#toast')
  clearTimeout(hide)
  node.innerHTML = `<span>${h(message)}</span>${link ? `<a href="${h(link)}">${h(label)}</a>` : undo ? `<button type="button">${h(label)}</button>` : ''}`
  if (undo)
    $('button', node).onclick = () => {
      node.hidden = true
      Promise.resolve(undo()).catch(problem)
    }
  node.hidden = false
  hide = setTimeout(() => (node.hidden = true), link || undo ? 6000 : 3000)
}
export function problem(error) {
  if (error.name === 'AbortError') return
  const active = composer.open ? composer : panel.open ? panel : null
  if (!active) return toast(error.message)
  let box = $('.inline-error', active)
  if (!box) {
    box = document.createElement('p')
    box.className = 'inline-error'
    box.setAttribute('role', 'alert')
    active.append(box)
  }
  box.textContent = error.message
}
