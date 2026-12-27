import {
  $,
  all,
  S,
  h,
  main,
  panel,
  composer,
  api,
  update,
  refreshDesk,
  action,
  icon,
  route,
  go,
  saveButton,
  saved,
  toast,
  problem,
  lock,
  host,
  post,
  unlocked,
  personal,
  launched,
} from './ui.js'
import { home, cover, commonplace, library, notes, timeline, review } from './views.js'
import { filterStories } from './following.js'
import { useVault } from './reading.js'
import * as reader from './reader.js'
import * as panels from './panels.js'
import * as talk from './talk.js'
import * as projects from './projects.js'
// A still-running older service need not provide any inbox resources.
const inbox = personal ? await import('./inbox.js') : null
const today = personal ? await import('./today.js') : null
const restricted = () =>
  '<div class="browse failure"><h1>这里是私人内容</h1><p>请通过第二大脑应用或「打开第二大脑.command」打开。</p><a href="#library">去资料库</a></div>'

const screens = {
  home,
  inbox: inbox?.edition || restricted,
  chats: inbox?.conversations || restricted,
  talk: personal ? talk.talk : restricted,
  projects: projects.projects,
  library: (p) => library(p, false),
  search: (p) => library(p, true),
  notes,
  timeline,
  review,
  note: reader.render,
}
const media = matchMedia('(prefers-color-scheme: dark)')
const navigation = personal
  ? [
      ['inbox', '今天', 'inbox'],
      ['talk', '对话', 'chats'],
      ['projects', '项目', 'project'],
      ['library', '资料库', 'library'],
    ]
  : [
      ['home', '书桌', 'home'],
      ['projects', '项目', 'project'],
      ['library', '资料库', 'library'],
    ]
const section = { chats: 'talk', note: 'library', search: 'library', review: 'library', timeline: 'library', notes: 'library' }
const historyMap = new Map()
const localPrefs = {}
let entryId = '',
  activeHash = '',
  lastScroll = 0,
  lockTimer,
  expires = 0,
  queuedCompose = null
history.scrollRestoration = 'manual'

function preferences() {
  const prefs = S.desk.preferences
  if (S.desk.readOnly) Object.assign(prefs, localPrefs)
  const root = document.documentElement
  root.dataset.theme = prefs.theme === 'auto' ? (media.matches ? 'night' : 'paper') : prefs.theme
  host(root.dataset.theme)
  root.style.setProperty('--size', prefs.size + 'px')
  root.style.setProperty('--reading', prefs.font === 'serif' ? 'var(--serif)' : 'var(--sans)')
}
function chrome() {
  const { private: secret, built } = S.home
  const { readOnly } = S.desk
  const view = section[S.route.view] || S.route.view
  const night = document.documentElement.dataset.theme === 'night'
  const brand = $('.brand')
  brand.href = personal ? '#inbox' : '#home'
  brand.setAttribute('aria-label', personal ? '第二大脑 · 今天' : '第二大脑 · 书桌')
  $('#nav').innerHTML = navigation
    .map(
      ([id, name, glyph]) =>
        `<a href="#${id}" ${view === id ? 'aria-current="page"' : ''}>${icon(glyph, 20)}${name}</a>`
    )
    .join('')
  $('#utilities').innerHTML = `
    ${secret ? `<button id="access" class="text-btn" data-act="lock" title="锁定私人窗口">${icon('lock', 16)}<span>私人</span></button>` : ''}
    <button id="find" aria-label="搜索" data-act="search" title="搜索（⌘ K）">${icon('search', 18)}<span>${personal ? '搜笔记、每日汇总、AI 对话…' : '搜索笔记…'}</span><kbd>⌘ K</kbd></button>
    ${action('theme', night ? '切换到日间' : '切换到夜间', night ? 'sun' : 'moon', 'theme-btn', 19)}
    ${action('preferences', '偏好设置', 'tune', 'settings-btn', 19)}
    ${readOnly ? '<span class="quiet">只读</span>' : `<button class="primary" data-act="compose" title="记一条（N）" aria-label="记一条">${icon('capture', 17)}<span>记一条</span></button>`}`
  panels.draftBadge()
  $('#foot').innerHTML =
    `<span title="更新于 ${h(String(built).replace('T', ' ').slice(0, 16))}"><i class="dot"></i>${secret ? '私人模式' : '仅本机'} · ${S.items.length} 篇笔记</span>
    <div><button class="text-btn" data-act="preferences">${icon('keyboard', 16)}设置与快捷键</button>
    <button data-act="refresh">${icon('review', 15)} 刷新</button></div>`
}
function currentRoute() {
  const [name, raw] = location.hash.slice(1).split('?')
  return {
    view: Object.hasOwn(screens, name) ? name : 'home',
    params: Object.fromEntries(new URLSearchParams(raw)),
  }
}
async function load() {
  if (!unlocked()) throw Error('私人窗口已锁定')
  const [front, items, desk] = await Promise.all([api('front'), api('pages'), api('desk')])
  useVault(front.vaultName)
  S.home = front
  S.items = items
  S.cards = new Map(items.map((i) => [i.vault_path, i]))
  for (const project of front.projects) S.cards.set(project.vault_path, project)
  S.desk = desk
  S.home.shelves ??= []
  preferences()
  touchPrivate()
}
function leave() {
  const result = reader.leave()
  if (entryId)
    historyMap.set(entryId, {
      scroll: lastScroll,
      cover: S.cover,
      details: all('details', main).map((d) => d.open),
    })
  if (historyMap.size > 80) historyMap.delete(historyMap.keys().next().value)
  S.article = null
  return result
}
async function draw({ reload = false, stay = false, changed = false } = {}) {
  if (S.locked) return
  const epoch = ++S.epoch
  // The older desk page lives on only in windows without the daily summaries.
  if (personal && currentRoute().view === 'home') history.replaceState(history.state, '', '#inbox')
  const { view, params } = currentRoute()
  const previous = entryId
  const restore = stay
    ? { scroll: window.scrollY, cover: S.cover, details: all('details', main).map((d) => d.open) }
    : historyMap.get(history.state?.id)
  const position = leave()
  inbox?.leave(view, stay)
  if (!stay) panels.close()
  if (!history.state?.id) {
    const id = crypto.randomUUID()
    history.replaceState({ id, from: previous }, '')
  }
  entryId = history.state.id
  S.back = !!history.state.from && historyMap.has(history.state.from)
  activeHash = location.hash
  S.route = { view, params }
  S.cover = restore?.cover || 0
  document.body.dataset.view = view
  main.setAttribute('aria-busy', 'true')
  try {
    await position
    if (!S.home || reload) await load()
    else if (!changed) await refreshDesk()
    if (epoch !== S.epoch) return
    if (!previous && launched && view === 'inbox' && !S.desk.preferences.startInbox) {
      history.replaceState(history.state, '', '#library')
      return draw()
    }
    preferences()
    chrome()
    const result = await screens[view](params, epoch)
    if (epoch !== S.epoch || S.locked) return
    main.innerHTML = result
    inbox?.mount(view, stay)
    talk.mount(view)
    if (view === 'inbox') today?.badge()
    if (view === 'review') filterStories()
    if (restore?.details) all('details', main).forEach((d, n) => (d.open = restore.details[n] ?? d.open))
    const title =
      view === 'home'
        ? '书桌'
        : view === 'chats'
          ? '对话结论'
          : view === 'inbox'
            ? '今天'
            : $('h1', main)?.textContent
    document.title = S.home.private ? '私人窗口 · 第二大脑' : (title ? title + ' · ' : '') + '第二大脑'
    if (!panel.open && !composer.open && !stay) main.focus({ preventScroll: true })
    if (!restore && view === 'inbox' && params.find && !inbox?.query())
      $('#dispatch-find input')?.focus({ preventScroll: true })
    if (view === 'note') reader.mount(params, restore)
    else if (view === 'review' && Object.hasOwn(params, 'watch') && !restore) {
      const target = $('.watch-list', main) || $('.manage-follow', main)
      if (target) target.scrollIntoView({ block: 'start' })
      else window.scrollTo(0, 0)
    } else if (!restore && ['inbox', 'chats'].includes(view) && params.hit && inbox?.query()) {
      window.scrollTo(0, 0)
      reader.find(inbox.query(), true)
    } else window.scrollTo(0, restore?.scroll || 0)
    keepShelfVisible()
    lastScroll = scrollY
    if (view === 'home' && !reload) checkHome()
    return true
  } catch (error) {
    if (epoch !== S.epoch) return
    queuedCompose = null
    const locked = !unlocked()
    main.innerHTML = `<div class="browse failure"><h1>${locked ? '私人窗口已锁定' : '暂时无法打开'}</h1>
      <p>${locked ? '请重新从私人入口打开。' : h(error.message)}</p>
      ${locked ? '' : `<button class="secondary" data-act="refresh">重试</button> ${personal ? go('#library', '去资料库') : go('#home', '回到书桌')}`}</div>`
    talk.mount(view)
  } finally {
    if (epoch === S.epoch) {
      main.removeAttribute('aria-busy')
      host('ready')
      const pending = queuedCompose
      queuedCompose = null
      if (pending === location.hash && activeHash === pending && !composer.open && !S.locked) {
        $('#utilities [data-act=compose]')?.click()
      }
    }
  }
}
function keepShelfVisible() {
  if (!matchMedia('(max-width:760px)').matches) return
  const active = $('.shelf [aria-current]')
  if (active) active.parentElement.scrollLeft = active.offsetLeft - 14
}
window.addEventListener('resize', keepShelfVisible)
let refreshing = false,
  checking = false,
  checkedAt = 0
function atDesk() {
  return (
    S.home &&
    !document.hidden &&
    !S.locked &&
    (S.route.view === 'home' || inbox?.atOverview()) &&
    !panel.open &&
    !composer.open
  )
}
// A Mac is often left asleep with the desk open through the morning brief.
// External reports can change independently of the wiki index.
async function checkHome(fromBackground = false) {
  if (!atDesk() || checking || refreshing) return
  const due = Date.now() - checkedAt >= 90000
  if (!due && !fromBackground) return
  checking = true
  try {
    const epoch = S.epoch
    if (due) {
      checkedAt = Date.now()
      if (!S.desk.readOnly) {
        const { built, today } = await post('refresh', {})
        if (!fromBackground && built === S.home.built && today === S.home.today && !personal) return
      } else if (!fromBackground) return
    }
    if (epoch === S.epoch && atDesk() && !refreshing) await draw({ reload: true, stay: true })
  } catch {
    if (atDesk()) toast('没读到最新内容，先显示上次的，点页底可手动刷新。')
  } finally {
    checking = false
  }
}
async function refresh() {
  if (refreshing) return
  refreshing = true
  const btn = $('#foot [data-act=refresh]')
  if (btn) btn.disabled = true
  const before = S.home?.built
  const notice = setTimeout(() => toast('正在刷新…'), 450)
  try {
    if (S.desk && !S.desk.readOnly) await post('refresh', {})
    checkedAt = Date.now()
    const ok = await draw({ reload: true, stay: true })
    if (ok) toast(S.home.built !== before ? '已更新到最新内容' : '已是最新')
  } finally {
    clearTimeout(notice)
    refreshing = false
    if (btn) btn.disabled = false
  }
}
async function changePreferences(data) {
  const snap = reader.here()
  if (S.desk.readOnly) Object.assign(localPrefs, data)
  else await update('settings', data)
  preferences()
  chrome()
  if (snap) {
    reader.adjust(snap)
    if ('history' in data) reader.refresh()
  }
  panels.syncSettings()
}
async function changed() {
  all('[data-act=save]').forEach((el) => (el.outerHTML = saveButton(el.dataset.page)))
  if (S.route.view === 'note') reader.refresh()
  else await draw({ stay: true, changed: true })
  panels.syncSettings()
}
function expired() {
  if (!S.home?.private || (unlocked() && (!expires || Date.now() < expires))) return false
  if (!S.locked) lock()
  return true
}
function touchPrivate() {
  if (!S.home?.private || S.locked || expired()) return
  if (expires - Date.now() > 15 * 60 * 1000 - 1000) return
  clearTimeout(lockTimer)
  expires = Date.now() + 15 * 60 * 1000
  sessionStorage.setItem('local-until', String(expires))
  lockTimer = setTimeout(expired, 15 * 60 * 1000 + 1)
}
async function act(btn) {
  const { act, page, id } = btn.dataset
  if (act === 'compose' && (main.hasAttribute('aria-busy') || activeHash !== location.hash)) {
    queuedCompose = location.hash
    return
  }
  if (act === 'refresh') return refresh()
  if (act === 'mark' || act === 'ask') return today?.handle(btn)
  if (act === 'open-talk') return talk.handle(btn)
  if (['carry-on', 'adopt', 'confirm-adopt', 'wrong'].includes(act))
    return projects.handle(btn, () => draw({ reload: true, stay: true }))
  if (act === 'filter-follow') return filterStories(btn)
  if (act === 'lock') return lock()
  if (act === 'revisit') {
    $('#revisit').innerHTML = commonplace(Number(btn.dataset.offset))
    $('#revisit [data-act=revisit]')?.focus({ preventScroll: true })
    return
  }
  if (act === 'rotate') {
    S.cover++
    $('#cover').innerHTML = cover()
    $('#cover [data-act=rotate]')?.focus({ preventScroll: true })
    return
  }
  if (act === 'theme')
    return changePreferences({ theme: document.documentElement.dataset.theme === 'night' ? 'paper' : 'night' })
  if (act === 'save') {
    const mark = saved(page)
    btn.disabled = true
    try {
      await update('bookmark', { page, saved: !mark })
      await changed('bookmark')
      toast(
        mark?.due ? '已取消收藏和重读' : mark ? '已取消收藏' : '已收藏',
        '#library?role=saved',
        '查看收藏'
      )
    } finally {
      btn.disabled = false
    }
    return
  }
  if (act === 'done') {
    const item = S.desk.notes.find((n) => n.id === id)
    if (!item || btn.disabled) return
    const done = !item.done
    btn.disabled = true
    try {
      await update('done', { id, done })
      await changed('note')
      if (panel.open && panel.classList.contains('outline')) panel.close()
      toast(
        done ? (item.kind === '待办' ? '已完成' : '已处理') : '已移回待处理',
        route('notes', { id }),
        '查看手记'
      )
    } finally {
      btn.disabled = false
    }
    return
  }
  if (act === 'back') return S.back ? history.back() : (location.hash = personal ? 'inbox' : 'home')
  if (reader.handle(btn)) return
  return panels.handle(btn)
}
document.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-act]')
  if (btn) {
    e.preventDefault()
    act(btn).catch(problem)
    return
  }
  const a = e.target.closest('a')
  if (!a || !a.getAttribute('href')?.startsWith('#') || e.metaKey || e.ctrlKey || e.button !== 0) return
  if (a.classList.contains('skip')) {
    e.preventDefault()
    main.focus()
    return
  }
  const seek = a.dataset.seek
    ? {
        page: new URLSearchParams(a.hash.split('?')[1]).get('p'),
        q: a.dataset.seek,
        snippet: a.dataset.snippet,
      }
    : null
  S.seek = null
  if (a.dataset.term) inbox?.remember(a.dataset.term, /[?&]hit=1/.test(a.hash))
  if (a.hash === location.hash) {
    e.preventDefault()
    panels.close()
    if (seek) reader.seek(seek)
    else if (S.route.view === 'note' && S.route.params.jot) reader.returnToQuote(S.route.params.jot)
    else if (S.route.view === 'note') reader.jump(S.route.params.at || 'top')
    else {
      window.scrollTo(0, 0)
      if (S.route.view === 'inbox' || S.route.view === 'chats') draw()
      else checkHome()
    }
  } else S.seek = seek
})
main.addEventListener('submit', (e) => {
  if (!e.target.dataset.view) return
  e.preventDefault()
  const params = Object.fromEntries(new FormData(e.target))
  if (params.q) params.q = params.q.trim()
  location.hash = route(e.target.dataset.view, params)
})
main.addEventListener('change', (e) => {
  const f = e.target.form
  if (f?.dataset.view && f.checkValidity() && !e.target.matches('[type=search]')) f.requestSubmit()
})
window.addEventListener('keydown', (e) => {
  if (e.isComposing || e.defaultPrevented || !S.home || S.locked) return
  touchPrivate()
  const key = e.key.toLowerCase()
  const typing = e.target.closest('input,textarea,select,[contenteditable]')
  if ((e.ctrlKey || e.metaKey) && key === 'f' && reader.canFind() && !panel.open && !composer.open) {
    e.preventDefault()
    reader.find()
    return
  }
  if ((e.ctrlKey || e.metaKey) && key === 'k' && !composer.open) {
    e.preventDefault()
    panels.search()
    return
  }
  if (composer.open || panel.open) return
  if (!typing && today?.keydown(e)) {
    e.preventDefault()
    return
  }
  if (e.key === 'Escape') {
    reader.escape()
    return
  }
  if (typing || e.altKey || e.ctrlKey || e.metaKey) return
  const shortcut = { '/': 'search', n: 'compose', '?': 'preferences', f: 'focus', b: 'save', t: 'toc' }[key]
  if (!shortcut) return
  e.preventDefault()
  const btn = $(`[data-act="${shortcut}"]`, ['focus', 'save', 'toc'].includes(shortcut) ? main : document)
  if (shortcut === 'save' && !S.article) return
  btn?.click()
})
document.addEventListener('pointerdown', touchPrivate, { passive: true })
window.addEventListener('hashchange', () => draw())
window.addEventListener(
  'scroll',
  () => {
    if (location.hash === activeHash) lastScroll = window.scrollY
    touchPrivate()
  },
  { passive: true }
)
window.addEventListener('pagehide', () => reader.flush(true))
document.addEventListener('visibilitychange', () => {
  if (document.hidden) reader.flush(true)
  else if (expired()) return
  else checkHome(true)
})
window.addEventListener('pageshow', expired)
window.addEventListener('focus', () => {
  if (!expired()) checkHome()
})
media.addEventListener('change', () => {
  if (S.desk && !S.locked) {
    preferences()
    chrome()
  }
})
window.addEventListener('desk-command', async (event) => {
  const cmd = event.detail
  if (cmd === 'quit') {
    const state = panels.draftState()
    if (state) return host(state)
    await reader.flush(true)
    host('flushed')
    return
  }
  if (!S.home) {
    if (cmd === 'refresh') location.reload()
    return
  }
  if (cmd === 'resume') {
    panels.resumeDraft()
    return
  }
  if (composer.open) {
    $('#memo')?.focus()
    return
  }
  if (['home', 'talk', 'projects', 'timeline', 'library', 'review', 'notes', 'saved'].includes(cmd)) {
    panels.close()
    location.hash = cmd === 'saved' ? 'library?role=saved' : cmd === 'home' && personal ? 'inbox' : cmd
  }
  if (cmd === 'compose') $('#utilities [data-act=compose]')?.click()
  if (cmd === 'search' || (cmd === 'find' && !reader.canFind())) panels.search()
  if (cmd === 'refresh') refresh().catch(problem)
  if (cmd === 'preferences') $('#utilities [data-act=preferences]').click()
  if (cmd === 'focus' && S.article) $('[data-act=focus]', main)?.click()
  if (cmd === 'find' && reader.canFind()) {
    panels.close()
    reader.find()
  }
  if (cmd === 'larger' || cmd === 'smaller') {
    const size = S.desk.preferences.size + (cmd === 'larger' ? 1 : -1)
    if (size >= 16 && size <= 22) changePreferences({ size }).catch(problem)
  }
})
panels.setup({ changePreferences, changed })
reader.setup({ panels })
talk.setup()
inbox?.setup({ draw, checkHome })
draw()
