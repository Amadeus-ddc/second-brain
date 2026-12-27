import {
  $,
  all,
  S,
  api,
  h,
  main,
  personal,
  answerLink,
  icon,
  action,
  go,
  route,
  pageLink,
  option,
  short,
  fmt,
  clip,
  counter,
  stem,
  lacking,
  empty,
  panel,
  composer,
} from './ui.js'
import { dispatchHTML, leads } from './reading.js'
import { dayHead, overview, sourceLink, badge } from './today.js'

const channels = {
  mail: '邮件',
  groups: '微信群',
  canvas: '课程',
  official: '公众号',
  ai: '每日阅读',
  week: '周报',
}
const symbols = {
  mail: 'inbox',
  groups: 'chats',
  canvas: 'calendar',
  official: 'knowledge',
  ai: 'daily',
  week: 'timeline',
}
let searchTerm = '',
  within = '', // The one word to find inside the page a hit opens.
  titleFilter = '',
  sourceFilter = '',
  timer,
  wait,
  lastUse = 0
const inside = (view) => ['inbox', 'chats'].includes(view)
// Project progress is drawn from conversations, so it does not stay on an idle screen either.
const guarded = (view) => inside(view) || view === 'projects'

function rail(issue, source) {
  const links = issue.rows
    .map((row) => {
      const state = {
        ready: row.stamp || '已更新',
        stale: row.message,
        warning: '有缺漏',
        waiting: row.due ? row.due + ' 后' : '待接入',
        missing: '没更新',
        error: '读不到',
        weekly: '周日',
      }[row.state]
      return `<a href="${sourceLink(row.key, issue.day)}" class="status-${row.state}" ${source === row.key ? 'aria-current="page"' : ''}>
      ${icon(symbols[row.key], 17)}${h(channels[row.key])}<span>${h(state)}</span></a>`
    })
    .join('')
  return `<aside class="dispatch-rail"><nav aria-label="来源">
    <a href="${h(issue.day === issue.today ? '#inbox' : route('inbox', { day: issue.day }))}">${icon('left', 17)}${issue.day === issue.today ? '今天' : short(issue.day)}<span></span></a>
    ${links}</nav></aside>`
}
function earlier(row) {
  return row.previous
    ? `<a class="dispatch-prev" href="${sourceLink(row.key, row.previous)}">上一期 ${short(row.previous)} ${icon('right', 14)}</a>`
    : ''
}
const note = (r) =>
  [r.source, r.stamp ? r.stamp + ' 更新' : '', r.period].filter(Boolean).map(h).join(' · ')
function section(issue, row) {
  const { day } = issue
  const index = issue.rows.indexOf(row)
  const next = issue.rows.slice(index + 1).find((v) => v.body)
  const info = row.intro
    ? `<details class="dispatch-range"><summary>统计与涵盖范围${icon('down', 15)}</summary>${dispatchHTML(row.intro)}</details>`
    : ''
  const body = row.body
    ? `<div class="dispatch-meta">${note(row)}${row.path ? go(pageLink(row.path), '在阅读页打开') : ''}</div>
   ${info}<div class="dispatch-copy prose">${dispatchHTML(row.body)}</div>
   <div class="dispatch-after">${go(day === issue.today ? '#inbox' : route('inbox', { day }), '返回', 'left')}${next ? `<a class="go" href="${sourceLink(next.key, day)}">下一个 · ${h(channels[next.key])}${icon('arrow', 15)}</a>` : ''}</div>`
    : empty(row.message, earlier(row))
  return `<article class="dispatch-article"><div class="dispatch-label"><h2>${h(channels[row.key])}</h2>${row.state === 'stale' ? `<b>${h(row.message)}</b>` : row.state === 'warning' ? '<b>部分内容可能不全</b>' : ''}
    ${row.body ? earlier(row) : ''}</div>${body}</article>`
}
async function lookup(params) {
  const filter = Object.hasOwn(channels, params.source) ? params.source : ''
  let result = ''
  if (searchTerm) {
    const data = await api('personal/search', { q: searchTerm, source: filter })
    result = `<p class="dispatch-hint">找到 ${data.matches.length} 条${data.unavailable.length ? '（' + h(data.unavailable.join('、')) + ' 暂时读不到）' : ''}</p>`
    result += data.matches
      .map(
        (r) =>
          `<a class="dispatch-hit" href="${sourceLink(r.key, r.day, { hit: 1 })}" data-term="${h(r.term)}"><b>${h(channels[r.key])}</b><time>${fmt(r.day)}</time><p>${h(lacking(r))}${stem(r.snippet, searchTerm)}</p></a>`
      )
      .join('')
  }
  return `<div class="dispatch-search"><h2>搜历史汇总</h2>
    <form id="dispatch-find"><input type="search" name="q" maxlength="80" autocomplete="off" required placeholder="搜历史汇总里的关键词…" aria-label="搜索历史汇总" value="${h(searchTerm)}">
    <select name="source" aria-label="按来源筛选">${option('', '全部来源', filter)}${Object.entries(
      channels
    )
      .map(([key, name]) => option(key, name, filter))
      .join('')}</select>
    <button class="primary" type="submit">搜索</button></form>${result}
    ${searchTerm ? '' : '<p class="dispatch-hint">只搜每天的汇总。想一起搜笔记和 AI 对话，按 ⌘ K。</p>'}</div>`
}
export async function edition(params, epoch) {
  const issue = await api('personal/edition', { day: params.day })
  if (epoch !== S.epoch) return ''
  const selected = !params.find && issue.rows.find((i) => i.key === params.source)
  if (!selected && !params.find) return `<div class="dispatch">${await overview(issue, epoch)}</div>`
  const find = selected?.body ? action('find', '页内查找（⌘F）', 'search', '', 17) : ''
  return `<div class="dispatch">${dayHead(issue, { source: selected?.key || ' ', tools: '' })}
    <div class="dispatch-layout">${rail(issue, selected?.key || '')}<div class="dispatch-content">${params.find ? await lookup(params) : section(issue, selected).replace('</h2>', '</h2>' + find)}</div></div></div>`
}

const makers = { codex: 'Codex', claude: 'Claude', gemini: 'Gemini', other: '其他对话' }
const sourceName = (kind) => makers[kind] || kind
const dialogLabel = (info) => sourceName(info.source) + (info.via === 'T3' ? ' · T3' : '')
async function thread(params) {
  const {
    thread: info,
    answers,
    more,
    page,
  } = await api('personal/dialogs', { id: params.id, page: params.page })
  // A search hit names the answer it was found in, counted from the newest on its page.
  const shown = Math.min(Number(params.n) || 0, Math.max(answers.length - 1, 0))
  const entries = answers
    .map(
      (entry, i) => `<details class="answer" ${i === shown ? 'open' : ''}>
    <summary><time>${fmt(entry.time)} ${h(entry.time.slice(11, 16))}</time>
    <span>${h(clip(leads(entry)[0] || '展开答复', 56))}</span>${icon('down', 16)}</summary>
    <div class="dispatch-copy prose">${dispatchHTML(entry.body)}</div>
    </details>`
    )
    .join('')
  const older = (n) => route('chats', { id: info.id, page: n })
  return `<div class="dispatch-content answer-view">
      ${go('#chats', '返回列表', 'left')}
      <div class="dispatch-kicker">${dialogLabel(info)}　·　最终答复</div>
      <h2>${h(info.title)}</h2>
      ${entries || empty('这个对话里还没有最终答复。')}
      <div class="dispatch-after">${page ? go(older(page - 1), '较新', 'left') : ''}${more ? go(older(page + 1), '更早') : ''}</div>
    </div>`
}
export async function conversations(params) {
  const top = `<div class="page-heading"><h1>以前的结论</h1>${go('#talk', '去对话')}</div>`
  if (params.id) return `<div class="dispatch">${top}${await thread(params)}</div>`
  const { threads, unavailable } = await api('personal/dialogs')
  if (Object.hasOwn(makers, params.source)) sourceFilter = params.source
  const rows = threads
    .map(
      (t) => `<a href="${h(route('chats', { id: t.id }))}" class="dialog-row" data-via="${t.source}">
    <span>${dialogLabel(t)}</span><strong>${h(t.title)}</strong>
    <time>${fmt(t.time)} ${h(t.time.slice(11, 16))}</time>${icon('right', 15)}</a>`
    )
    .join('')
  return `<div class="dispatch">${top}<div class="threads">
      <div class="thread-filter"><input id="dialog-name" type="search" autocomplete="off" placeholder="搜标题和答复里的话…" aria-label="搜标题和答复里的话" value="${h(titleFilter)}">
      <select id="dialog-source" aria-label="来源">${option('', '全部来源', sourceFilter)}${Object.entries(makers).map(([key, name]) => option(key, name, sourceFilter)).join('')}</select><span id="thread-count"></span></div>
      ${unavailable.length ? `<p class="dispatch-hint">暂时读不到 ${h(unavailable.join('、'))}。</p>` : ''}
      <div id="dialog-items">${rows}</div>
      <p id="no-matches" hidden>没有标题匹配的对话。</p>
      <div id="dialog-answers" role="status"></div></div></div>`
}
function filter() {
  const typed = $('#dialog-name').value.trim()
  titleFilter = typed
  sourceFilter = $('#dialog-source').value
  let count = 0
  for (const row of all('#dialog-items .dialog-row', main)) {
    row.hidden =
      (sourceFilter && row.dataset.via !== sourceFilter) ||
      !$('strong', row).textContent.toLowerCase().includes(typed.toLowerCase())
    if (!row.hidden) count++
  }
  $('#thread-count').textContent = count + ' 个对话'
  $('#no-matches').hidden = !!count
  clearTimeout(wait)
  $('#dialog-answers').innerHTML = ''
  if (typed) wait = setTimeout(() => deeper(typed), 350)
}
// Titles filter at once. What was actually said is looked up a moment later.
async function deeper(term) {
  const source = sourceFilter
  const { answers } = await api('personal/answers', { q: term.slice(0, 80), source }).catch(() => ({ answers: [] }))
  const box = $('#dialog-answers')
  if (!box || $('#dialog-name').value.trim() !== term || sourceFilter !== source) return
  const rows = answers.filter((a) => !a.title.toLowerCase().includes(term.toLowerCase()))
  box.innerHTML = rows.length
    ? `<h3>答复里提到的</h3>${rows
        .map(
          (a) => `<a href="${h(answerLink(a))}" data-term="${h(a.term || term)}" class="dialog-row found"><span>${dialogLabel(a)}</span><strong>${h(a.title)}</strong>
      <time>${fmt(a.time)}</time>${icon('right', 15)}<p>${h(lacking(a))}${stem(clip(a.snippet, 120), term)}</p></a>`
        )
        .join('')}`
    : ''
}

export function atOverview() {
  return (
    personal &&
    S.route.view === 'inbox' &&
    !S.route.params.day &&
    !S.route.params.source &&
    !S.route.params.find
  )
}
export function leave(view, stay) {
  if (!stay) clearTimeout(timer)
  if (!inside(view)) titleFilter = sourceFilter = searchTerm = within = ''
  if (!guarded(view)) lastUse = 0
  if (!stay && inside(S.route.view)) main.replaceChildren()
}
function touch() {
  if (!personal || !(guarded(S.route.view) || panel.dataset.personal)) return
  lastUse = Date.now()
  clearTimeout(timer)
  timer = setTimeout(fold, 900001)
}
// Left alone for a quarter of an hour, private text leaves the screen. The library is the
// safe place to land. Search results that quote a report or an answer are closed as well.
function fold() {
  if (!lastUse || Date.now() - lastUse < 900000) return false
  if (panel.dataset.personal && panel.open) panel.close()
  if (!guarded(S.route.view)) return false
  main.replaceChildren()
  location.replace('#library')
  return true
}
export const query = () => within || searchTerm
// Opening one result must not replace what was typed, or going back would search for less.
export function remember(term, opening) {
  if (opening) within = term
  else [searchTerm, within] = [term, '']
}
export function mount(view, stay) {
  if (!personal) return
  if (guarded(view) && (!stay || !lastUse)) touch()
  if ($('#dialog-name')) filter()
}
export function setup({ draw, checkHome }) {
  if (!personal) return
  main.addEventListener('input', (e) => {
    if (e.target.id === 'dialog-name' || e.target.id === 'dialog-source') filter()
  })
  main.addEventListener('submit', (e) => {
    if (e.target.id !== 'dispatch-find') return
    e.preventDefault()
    remember($('input', e.target).value.trim())
    const url = route('inbox', { find: 1, source: $('select', e.target).value })
    if (location.hash === url) draw()
    else location.hash = url
  })
  // Private results can arrive after the last key press. They start the clock themselves.
  new MutationObserver(touch).observe(panel, { attributes: true, attributeFilter: ['data-personal'] })
  for (const event of ['keydown', 'pointerdown', 'wheel', 'touchmove'])
    window.addEventListener(event, touch, { passive: true })
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) fold()
  })
  // Re-read completed reports while the window is visible. No scraping or scheduler.
  setInterval(() => {
    if (document.hidden || fold() || panel.open || composer.open || main.hasAttribute('aria-busy')) return
    badge()
    if (atOverview() && scrollY < 80 && !document.activeElement.closest?.('.todo-item')) checkHome(true)
  }, 120000)
}
