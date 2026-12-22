import {
  $,
  all,
  S,
  api,
  h,
  main,
  personal,
  icon,
  action,
  go,
  route,
  pageLink,
  option,
  short,
  fmt,
  zhDate,
  dateOffset,
  clip,
  counter,
  stem,
  empty,
  panel,
  composer,
} from './ui.js'
import { dispatchHTML, leads, priorityGroups } from './reading.js'

const channels = {
  mail: '邮箱日报',
  groups: '微信群聊',
  canvas: '课程提醒',
  official: '公众号',
  ai: '每日阅读',
  week: '每周回顾',
}
const symbols = {
  mail: 'inbox',
  groups: 'chats',
  canvas: 'calendar',
  official: 'knowledge',
  ai: 'daily',
  week: 'timeline',
}
const href = (params = {}) => h(route('inbox', params))
let searchTerm = '',
  titleFilter = '',
  sourceFilter = '',
  timer,
  lastUse = 0
const inside = (view) => ['inbox', 'chats'].includes(view)

function doorway() {
  if (!personal) return ''
  return `<div class="dispatch-strip">
    <a href="#inbox" class="strip-title">${icon('inbox', 19)} 今日汇总 ${icon('right', 15)}</a>
    <div id="arrivals"><span>查看各栏更新</span></div>
    <a href="#chats" class="strip-chats">${icon('chats', 16)}对话结论</a>
  </div>`
}
async function arrivals() {
  const el = $('#arrivals')
  if (!el) return
  try {
    const { rows } = await api('personal/overview')
    if (!el.isConnected) return
    el.innerHTML = rows
      .filter((r) => r.state !== 'weekly')
      .map(
        (r) =>
          `<a class="arrived status-${h(r.state)}" href="${href({ source: r.key })}"><i></i>${h(r.label)}${r.state !== 'ready' ? `<small>${r.state === 'waiting' ? '待接入' : r.state === 'missing' ? '未到' : '需核对'}</small>` : ''}</a>`
      )
      .join('')
  } catch {
    el.innerHTML = '<span>更新状态暂不可用</span>'
  }
}
function head(title, subtitle, tools, canFind = false) {
  return `<div class="dispatch-heading"><div><div class="dispatch-kicker">${h(subtitle)}</div><h1>${h(title)}</h1></div><div class="dispatch-tools">${canFind ? action('find', '在文中查找（⌘F）', 'search', 'small-btn', 17) : ''}${tools}
    <button class="text-btn quiet" data-act="refresh">${icon('review', 16)}刷新</button>
    <a class="text-btn quiet" href="#home" title="收起私人内容，回到书桌">${icon('up', 16)}收起</a></div></div>`
}
function calendar(issue, source) {
  const { day, today } = issue
  const field = `<form class="edition-date" data-view="inbox">
    ${source ? `<input type="hidden" name="source" value="${h(source)}">` : ''}
    <label title="按汇总生成日期查看">${icon('calendar', 16)} <span aria-hidden="true">${fmt(day)}</span><input name="day" aria-label="汇总生成日期" type="date" min="2000-01-01" max="${today}" value="${day}" required></label>
  </form>`
  const shift = (n, label, glyph) =>
    `<a title="${label}" aria-label="${label}" href="${href({ day: dateOffset(n, day), source })}">${icon(glyph, 17)}</a>`
  return `<div class="edition-controls">${day > '2000-01-01' ? shift(-1, '前一天', 'left') : ''}${field}
   ${day < today ? shift(1, '后一天', 'right') + `<a class="back-today" href="${href({ source })}">今天</a>` : '<span></span>'}</div>`
}
function rail(issue, source, params) {
  const day = params.day || ''
  const count = issue.rows.filter((r) => r.body).length
  const links = issue.rows
    .map((row) => {
      const state = {
        ready: row.stamp || '已收录',
        warning: '请核对',
        waiting: '待接入',
        missing: '未收到',
        error: '未读到',
        weekly: '周日',
      }[row.state]
      return `<a href="${href({ day, source: row.key })}" class="status-${row.state}" ${source === row.key ? 'aria-current="page"' : ''}>
      ${icon(symbols[row.key], 17)}${h(row.label)}<span>${h(state)}</span></a>`
    })
    .join('')
  return `<aside class="dispatch-rail">${calendar(issue, source)}
    <nav aria-label="汇总栏目">
    <a href="${href({ day })}" ${!source && !params.find ? 'aria-current="page"' : ''}>${icon('list', 17)}全部汇总<span>${counter(count)}</span></a>
    ${links}</nav>
    <a class="text-btn dispatch-lookup" href="${href({ find: 1, day, source })}">${icon('search', 17)}搜历期汇总</a>
    ${S.desk.readOnly ? '' : `<button class="text-btn dispatch-start" aria-pressed="${!!S.desk.preferences.startInbox}" data-act="start-inbox"><span>${icon('check', 13)}</span>启动时先看汇总</button>`}
  </aside>`
}
function earlier(row) {
  return row.previous
    ? `<a class="dispatch-prev" href="${href({ day: row.previous, source: row.key })}">查看 ${short(row.previous)} ${icon('right', 14)}</a>`
    : ''
}
const note = (r) =>
  [r.source, r.stamp ? r.stamp + ' 生成' : '', r.period].filter(Boolean).map(h).join(' · ')
const priorityLabels = { do: '先处理', check: '待确认', optional: '可选', watch: '关注' }
function briefing(issue) {
  const { focus, day, rows } = issue
  if (!focus) return ''
  const { action, watch, elapsed } = priorityGroups(issue)
  const recap = focus.day !== day
  const attention = rows.filter((r) => ['missing', 'warning', 'error'].includes(r.state))
  const pending = rows.filter((r) => r.state === 'waiting' && r.due)
  const next = pending.map((r) => r.due).sort()[0]
  const linked = (key, date) =>
    `<a class="brief-source" href="${href({ day: date, source: key })}">${h(channels[key])}${icon('right', 12)}</a>`
  const notice = attention.length
    ? `<div class="brief-caution">${icon('review', 14)}<span>缺少结果或覆盖不全</span>${attention.map((r) => linked(r.key, day)).join('')}</div>`
    : ''
  const timing = next ? `下一栏预计 ${h(next)} 后更新` : ''
  if (!focus.items.length) {
    const fallback = rows.some((r) => r.body)
      ? '要点尚未生成，已到的报告可在下方查看。'
      : next
        ? `今天的报告预计从 ${h(next)} 起陆续更新。`
        : '添加第一份报告，把 Markdown 存到资料库的 reports/' + h(day) + '/mail.md，然后刷新。'
    return `<div class="brief-wait">${fallback}${notice}</div>`
  }
  const title = recap ? `昨日回顾 · ${short(focus.day)}` : day === issue.today ? '今日要点' : '当日要点'
  const status = focus.written
    ? `${h(focus.written.slice(11))} 整理${focus.partial ? ' · 有新内容' : ''}`
    : '报告摘录'
  const entry = (v, past = false) => {
    const label = past ? '已过时段' : priorityLabels[v.kind]
    const until = v.until && !past
      ? `<time>${v.until.startsWith(focus.day) ? '' : h(short(v.until.slice(0, 10))) + ' '}${h(v.until.slice(-5))} 止</time>`
      : ''
    const sources = v.sources.map((k) => linked(k, focus.day)).join('')
    return `<li class="brief-line brief-${past ? 'past' : h(v.kind)}">
      <div class="brief-type">${label}</div>
      <div class="brief-text"><h3>${h(v.title)}${until}</h3>
        <p>${h(v.detail)} <span class="brief-links">${v.excerpt ? '<small>摘录</small>' : ''}${sources}</span></p>
      </div></li>`
  }
  const list = (items, past = false) =>
    `<ul class="brief-list">${items.map((v) => entry(v, past)).join('')}</ul>`
  const lead = recap
    ? `<p class="brief-recap">今天的报告还没到。${timing ? timing + '。' : ''}以下是昨天的记录。</p>`
    : ''
  const closed = elapsed.length
    ? `<details class="brief-elapsed"><summary>已过时间 · ${elapsed.length} 项</summary>${list(elapsed, true)}</details>`
    : ''
  return `<section class="brief" aria-label="${title}">
    <div class="brief-title"><h2>${title}</h2><small>${status}</small></div>
    ${lead}${notice}
    ${action.length ? list(action) : ''}
    ${watch.length ? list(watch) : ''}
    ${closed}
  </section><h2 class="brief-more">各栏原文</h2>`
}
function overview(issue, params) {
  const rows = issue.rows
    .map((row) => {
      const { key, label, body } = row
      const target = href({ day: params.day || '', source: key })
      if (!body)
        return `<div class="dispatch-absent status-${row.state}">${icon(symbols[key], 16)}<strong>${h(label)}</strong><span>${h(row.message)}</span>${earlier(row)}</div>`
      const parts = leads(row)
      const headline =
        parts.length > 1
          ? `<ol>${parts.map((v) => `<li>${h(clip(v, 65))}</li>`).join('')}</ol>`
          : `<p>${h(clip(parts[0] || '查看本期内容', 154))}</p>`
      return `<a class="dispatch-entry status-${row.state}" href="${target}"><div class="dispatch-label"><h2>${h(label)}</h2>
        <small>${note(row)}</small>${row.state === 'warning' ? '<b>结果需核对</b>' : ''}${icon('right', 17)}</div>${headline}</a>`
    })
    .join('')
  return `<div class="dispatch-scan">${S.home.demo ? '<div class="demo-hint">示例库 · 以下内容均为虚构。运行 <code>./brain open</code> 打开个人库。</div>' : ''}${briefing(issue)}${rows}<p class="dispatch-disclaimer">按生成日归档，时间为北京时间。节选保留原报告的说法，点击栏目可读全文。</p></div>`
}
function section(issue, row, params) {
  const day = params.day || ''
  const index = issue.rows.indexOf(row)
  const next = issue.rows.slice(index + 1).find((v) => v.body)
  const target = href({ day })
  const info = row.intro
    ? `<details class="dispatch-range"><summary>本期微信统计与覆盖范围</summary>${dispatchHTML(row.intro)}</details>`
    : ''
  const body = row.body
    ? `<div class="dispatch-meta">${note(row)}${row.path ? go(pageLink(row.path), '阅读器打开') : ''}</div>
   ${info}<div class="dispatch-copy prose">${dispatchHTML(row.body)}</div>
   <div class="dispatch-after">${go(target, '返回全部', 'left')}${next ? go(route('inbox', { day, source: next.key }), '下一栏 · ' + next.label) : ''}</div>`
    : empty(row.message, earlier(row))
  return `<article class="dispatch-article"><div class="dispatch-label"><h2>${h(row.label)}</h2>${row.state === 'warning' ? '<b>请核对覆盖范围</b>' : ''}
    ${row.body ? earlier(row) : ''}</div>${body}</article>`
}
async function lookup(params) {
  const filter = Object.hasOwn(channels, params.source) ? params.source : ''
  let result = ''
  if (searchTerm) {
    const data = await api('personal/search', { q: searchTerm, source: filter })
    result = `<p class="dispatch-hint">找到 ${data.matches.length} 栏${data.unavailable.length ? ' · 部分记录不可用，涉及 ' + h(data.unavailable.join('、')) : ''}</p>`
    result += data.matches
      .map(
        (r) =>
          `<a class="dispatch-hit" href="${href({ day: r.day, source: r.key, hit: 1 })}"><b>${h(r.label)}</b><time>${fmt(r.day)}</time><p>${stem(r.snippet, searchTerm)}</p></a>`
      )
      .join('')
  }
  return `<div class="dispatch-search"><h2>搜历期汇总</h2>
    <form id="dispatch-find"><input type="search" name="q" maxlength="80" autocomplete="off" required placeholder="关键词或原句" aria-label="汇总关键词" value="${h(searchTerm)}">
    <select name="source" aria-label="搜索栏目">${option('', '全部栏目', filter)}${Object.entries(
      channels
    )
      .map(([key, name]) => option(key, name, filter))
      .join('')}</select>
    <button class="primary" type="submit">搜索</button></form>${result}
    ${searchTerm ? '' : '<p class="dispatch-hint">按原文查找本机已有的汇总，不包含普通对话。</p>'}</div>`
}
export async function edition(params) {
  const issue = await api('personal/edition', { day: params.day })
  const selected = issue.rows.find((i) => i.key === params.source)
  const top = head(
    params.find ? '汇总检索' : issue.day === issue.today ? '今日汇总' : '往日汇总',
    zhDate(issue.day, true) + '　·　' + issue.time + ' 查阅',
    `<a class="text-btn" href="#chats">${icon('chats', 17)}对话结论</a>`,
    !!(selected?.body && !params.find)
  )
  const content = params.find
    ? await lookup(params)
    : selected
      ? section(issue, selected, params)
      : overview(issue, params)
  return `<div class="dispatch">${top}<div class="dispatch-layout">${rail(issue, params.find ? '' : selected?.key || '', params)}<div class="dispatch-content">${content}</div></div></div>`
}

const dialogNames = { codex: 'Codex', claude: 'Claude', other: '其他对话' }
const dialogLabel = (info) => dialogNames[info.source] + (info.via === 'T3' ? ' · T3' : '')
async function thread(params) {
  const {
    thread: info,
    answers,
    more,
    page,
  } = await api('personal/dialogs', { id: params.id, page: params.page })
  const entries = answers
    .map(
      (entry, i) => `<details class="answer" ${!i ? 'open' : ''}>
    <summary><time>${fmt(entry.time)} ${h(entry.time.slice(11, 16))}</time>
    <span>${h(clip(leads(entry)[0] || '查看答复', 56))}</span>${icon('down', 16)}</summary>
    <div class="dispatch-copy prose">${dispatchHTML(entry.body)}</div>
    </details>`
    )
    .join('')
  const older = (n) => route('chats', { id: info.id, page: n })
  return `<div class="dispatch-content answer-view">
      ${go('#chats', '对话列表', 'left')}
      <div class="dispatch-kicker">${dialogLabel(info)}　·　已结束的轮次</div>
      <h2>${h(info.title)}</h2>
      ${entries || empty('没有可读的最终答复。')}
      <div class="dispatch-after">${page ? go(older(page - 1), '较新答复', 'left') : ''}${more ? go(older(page + 1), '更早答复') : ''}</div>
    </div>`
}
export async function conversations(params) {
  const top = head(
    '对话结论',
    '按需查看 · 仅本机',
    `<a class="text-btn" href="#inbox">${icon('inbox', 17)}今日汇总</a>`,
    !!params.id
  )
  if (params.id) return `<div class="dispatch">${top}${await thread(params)}</div>`
  const { threads, unavailable } = await api('personal/dialogs')
  if (Object.hasOwn(dialogNames, params.source)) sourceFilter = params.source
  const rows = threads
    .map(
      (t) => `<a href="${h(route('chats', { id: t.id }))}" class="dialog-row" data-via="${t.source}">
    <span>${dialogLabel(t)}</span><strong>${h(t.title)}</strong>
    <time>${fmt(t.time)} ${h(t.time.slice(11, 16))}</time>${icon('right', 15)}</a>`
    )
    .join('')
  return `<div class="dispatch">${top}<div class="threads">
      <div class="thread-filter"><input id="dialog-name" type="search" autocomplete="off" placeholder="按对话标题查找" aria-label="按对话标题查找" value="${h(titleFilter)}">
      <select id="dialog-source" aria-label="对话来源">${option('', '全部来源', sourceFilter)}${Object.entries(dialogNames).map(([key, label]) => option(key, label, sourceFilter)).join('')}</select><span id="thread-count"></span></div>
      <p class="dispatch-hint">按本机最近活动排序。打开一个标题后才读取最终答复。${unavailable.length ? ' 暂时读不到 ' + h(unavailable.join('、')) + '。' : ''}</p>
      <div id="dialog-items">${rows}</div>
      <p id="no-matches" hidden>没有找到匹配的本机对话。</p></div></div>`
}
function filter() {
  titleFilter = $('#dialog-name').value
  sourceFilter = $('#dialog-source').value
  let count = 0
  for (const row of all('.dialog-row', main)) {
    row.hidden =
      (sourceFilter && row.dataset.via !== sourceFilter) ||
      !$('strong', row).textContent.toLowerCase().includes(titleFilter.trim().toLowerCase())
    if (!row.hidden) count++
  }
  $('#thread-count').textContent = count + ' 个对话'
  $('#no-matches').hidden = !!count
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
  if (!inside(view)) {
    titleFilter = sourceFilter = searchTerm = ''
    lastUse = 0
  }
  if (!stay && inside(S.route.view)) main.replaceChildren()
}
function touch() {
  if (!inside(S.route.view) || !personal) return
  lastUse = Date.now()
  clearTimeout(timer)
  timer = setTimeout(fold, 900001)
}
function fold() {
  if (lastUse && Date.now() - lastUse >= 900000 && inside(S.route.view)) {
    main.replaceChildren()
    location.replace('#home')
    return true
  }
  return false
}
export const query = () => searchTerm
export function mount(view, stay) {
  if (!personal) return
  if (view === 'home') {
    $('#cover')?.insertAdjacentHTML('afterend', doorway())
    arrivals()
  }
  if (inside(view) && (!stay || !lastUse)) touch()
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
    searchTerm = $('input', e.target).value.trim()
    const url = route('inbox', {
      find: 1,
      day: S.route.params.day || '',
      source: $('select', e.target).value,
    })
    if (location.hash === url) draw()
    else location.hash = url
  })
  for (const event of ['keydown', 'pointerdown', 'wheel', 'touchmove'])
    window.addEventListener(event, touch, { passive: true })
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) fold()
  })
  // Re-read completed reports while the desk is visible. No scraping or scheduler.
  setInterval(() => {
    if (document.hidden || fold() || panel.open || composer.open || main.hasAttribute('aria-busy')) return
    if (S.route.view === 'home') arrivals()
    if (atOverview() && scrollY < 80) checkHome(true)
  }, 120000)
}
