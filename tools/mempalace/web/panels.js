import {
  $,
  all,
  S,
  h,
  api,
  personal,
  answerLink,
  icon,
  art,
  action,
  roles,
  label,
  position,
  saved,
  savedPages,
  dueNow,
  openTasks,
  unique,
  progressLabel,
  projectName,
  fmt,
  when,
  clip,
  stem,
  obsidian,
  panel,
  composer,
  route,
  pageLink,
  option,
  unquote,
  lacking,
  go,
  saveButton,
  update,
  dateOffset,
  toast,
  problem,
  empty,
} from './ui.js'
import { markdown, projectBrief, mixResults, arrange } from './reading.js'
import * as reader from './reader.js'
import { concise, noteCard } from './views.js'

let changePreferences, changed
let draft = null,
  pid = 0,
  busy = false,
  previewing = null,
  seq = 0,
  controller,
  debounce,
  pending = '',
  palette
// Never persist unfinished text, especially in a private window. Keep independent
// drafts here so a new selection or task cannot replace an earlier thought.
const drafts = new Map()
const meaningful = (d) => !!(d && (d.revision ? d.text !== d.original : (d.text || '').trim() || d.quote))
const pendingDrafts = () => [...drafts.values()].filter(meaningful).reverse()
export const draftState = () => (busy ? 'writing' : pendingDrafts().length ? 'unsaved' : '')
export function draftBadge() {
  const btn = $('#utilities [data-act=compose]')
  if (!btn) return
  const n = pendingDrafts().length
  btn.classList.toggle('has-draft', n > 0)
  btn.title = n ? `记一条（N）· ${n} 条草稿` : '记一条（N）'
}
const closeBtn = (act = 'dismiss') => action(act, '关闭', 'close', '', 19)
function preserveSelection() {
  const hud = $('#selection')
  if (hud && panel.contains(hud)) {
    hud.hidden = true
    document.body.append(hud)
  }
}
function show(cls, title, html) {
  preserveSelection()
  if (panel.open && panel.classList.contains('palette')) cancelSearch()
  panel.className = cls
  panel.setAttribute('aria-label', title)
  panel.innerHTML = html
  if (!panel.open) panel.showModal()
  panel.scrollTop = 0
}
function head(title) {
  return `<div class="dialog-head"><h2>${h(title)}</h2>${closeBtn()}</div>`
}
export function close() {
  if (panel.open) panel.close()
  if (composer.open && !busy) composer.close()
  closePreview()
}
export function outline(html, name = '目录') {
  show('outline', name, head(name) + `<div class="outline-list">${html}</div>`)
}
function cancelSearch() {
  controller?.abort()
  clearTimeout(debounce)
  seq++
  pending = ''
}
const prefix = (text, q) => text.toLocaleLowerCase().includes(q.toLocaleLowerCase())
const searchControls = () => {
  const q = $('#query').value.trim(),
    role = $('#scope').value
  return { q, role }
}
function localNotes(q) {
  const term = unquote(q)
  return S.desk.notes
    .flatMap((n) => {
      const direct = prefix(n.text, term) || prefix(n.quote, term)
      const context = S.cards.get(n.source)?.title || projectName(n.project) || ''
      if (!direct && !prefix([n.kind, projectName(n.project), context].join(' '), term)) return []
      const title = clip(n.text || n.quote || n.kind, 70)
      const snippet =
        n.text && n.quote
          ? n.quote
          : context || ((n.text || n.quote).length > title.length ? n.text || n.quote : '')
      return [{ title, snippet, role: 'jot', date: n.created, kind: n.kind, id: n.id, direct }]
    })
    .sort((a, b) => Number(b.direct) - Number(a.direct))
}
function shortcut(q) {
  const key = q.replace(/^(?:打开|转到|看看|最近的|我的)/, '')
  let link
  if (personal) {
    const names = new Map([
      ['邮件', 'mail'],
      ['邮箱', 'mail'],
      ['邮箱日报', 'mail'],
      ['邮件总结', 'mail'],
      ['群聊', 'groups'],
      ['微信', 'groups'],
      ['微信群聊', 'groups'],
      ['微信晨报', 'groups'],
      ['公众号', 'official'],
      ['微信群', 'groups'],
      ['课程', 'canvas'],
      ['作业', 'canvas'],
      ['Canvas', 'canvas'],
      ['课程提醒', 'canvas'],
      ['周报', 'week'],
      ['每周回顾', 'week'],
    ])
    if (names.has(key) || ['今天', '今日汇总', '汇总', '晨报', '要点'].includes(key)) {
      return {
        role: 'inbox',
        title: names.has(key) ? key : '今天',
        href: names.has(key) ? route('inbox', { source: names.get(key) }) : '#inbox',
        snippet: names.has(key) ? '看今天这一栏的全文。' : '要处理的事、项目和各来源。',
      }
    }
    if (['对话', 'T3', 'T3 Code', 'Antigravity', 'Gemini'].includes(key))
      return { role: 'chats', title: '对话', href: '#talk', snippet: '和 Codex、Claude、Antigravity 对话。' }
    if (['对话结论', '以前的结论', 'Claude', 'Codex'].includes(key)) {
      return {
        role: 'chats',
        title: '以前的结论',
        href: ['Claude', 'Codex'].includes(key)
          ? route('chats', { source: key.toLowerCase() })
          : '#chats',
        snippet: '查看 Claude 和 Codex 的最终答复。',
      }
    }
  }
  switch (key) {
    case '书桌':
      if (personal) return
      link = ['home', '书桌', '#home', '查看项目和最近的阅读。']
      break
    case '项目':
      link = ['project', '项目', '#projects', S.home.projects.length + ' 个项目']
      break
    case '待办':
    case '待办事项':
    case '未完成的待办':
      link = [
        'task',
        '待办',
        route('notes', { kind: '待办', done: 'no' }),
        openTasks().length + ' 项待办',
      ]
      break
    case '手记':
      link = ['notes', '手记', '#notes', S.desk.notes.length + ' 条手记']
      break
    case '摘录':
      link = ['quote', '摘录', route('notes', { kind: '摘录' }), '查看保存过的原句和想法。']
      break
    case '收藏':
    case '书签':
      link = ['bookmark', '收藏', '#library?role=saved', S.desk.saved.length + ' 篇笔记']
      break
    case '阅读足迹':
    case '历史记录':
      link = ['review', '阅读记录', '#library?role=history', S.desk.history.length + ' 篇笔记']
      break
    case '重读':
    case '到期重读':
      link = ['reread', '到期重读', '#library?role=due', dueNow().length + ' 篇到期']
      break
    case '专题书架':
    case '资料库':
    case '知识库':
      link = ['library', '资料库', '#library', '浏览专题和全部笔记。']
      break
    case '时间线':
      link = ['timeline', '时间线', '#timeline', '按日期回看事件和决定。']
      break
    case '日报回看':
      link = ['daily', '每日阅读', '#review', '查看近期 每日阅读和热门主题。']
      break
    case '关注':
    case '关注关键词':
      link = ['daily', '关注词', '#review?watch=0', '查看 每日阅读里提到关注词的内容。']
      break
    default:
      return
  }
  const [role, title, href, snippet] = link
  return { role, title, href, snippet }
}
function searchLink(item) {
  if (item.href) return item.href
  return item.id ? route('notes', { id: item.id }) : pageLink(item.vault_path)
}
function searchPrompt(item) {
  if (item.prompt) return item.prompt
  if (item.href) return '直达'
  return item.id ? '手记 · ' + item.kind : label(item)
}
const searchExcerpt = (item) =>
  item.matched_via?.includes('archive-date') ? concise(item) : item.snippet || item.summary || ''
const targetAttrs = (item, q) =>
  item.term
    ? `data-term="${h(item.term)}"`
    : item.href || item.id || !q || item.matched_via?.includes('archive-date')
    ? ''
    : `data-seek="${h(q)}" data-snippet="${h(item.snippet || '')}"`
function selectHit(at, scroll = true) {
  const list = palette.items
  if (!list.length) return
  palette.active = (at + list.length) % list.length
  const item = list[palette.active]
  const results = $('#matches')
  const link = $(`#hit${palette.active}`, results)
  const old = $('[aria-selected=true]', results)
  if (old) old.setAttribute('aria-selected', 'false')
  link.setAttribute('aria-selected', 'true')
  $('#query').setAttribute('aria-activedescendant', link.id)
  if (scroll) link.scrollIntoView({ block: 'nearest' })
  const p = position(item.vault_path)
  const preview = $('#search-preview')
  preview.innerHTML = `<div class="meta"><strong>${h(searchPrompt(item))}</strong>${item.date ? `<span>${fmt(item.date)}</span>` : ''}</div>
    <h3>${stem(item.title, palette.q)}</h3>
    ${item.partial ? '<span class="partial">部分相关</span>' : ''}
    <p>${stem(clip(searchExcerpt(item), 245), palette.q)}</p>
    ${item.missing_terms?.length ? `<small>未提及「${h(item.missing_terms.slice(0, 4).join('、'))}」</small>` : ''}
    ${p ? `<div class="meta">${when(p.touched)} · ${progressLabel(p.progress)}</div>` : ''}
    <div class="actions"><a class="go" href="${h(searchLink(item))}" ${targetAttrs(item, palette.q)}>${item.href ? '前往' : item.id ? '打开手记' : !palette.q && p && p.progress < 0.995 ? '继续阅读' : '打开笔记'}${icon('arrow', 15)}</a>
      ${item.id || item.href ? '' : saveButton(item.vault_path)}</div>`
  preview.scrollTop = 0
}
function setResults(items, q, role, message = '', noteCount = 0, period = null) {
  palette = { items, q, role, active: 0, message, noteCount, period }
  panel.classList.toggle('no-hits', !items.length)
  if (items.some((v) => v.group)) panel.dataset.personal = '1'
  else delete panel.dataset.personal
  const box = $('#matches')
  box.inert = false
  $('#search-preview').inert = false
  $('#query').removeAttribute('aria-activedescendant')
  const latest = period?.role === 'daily' ? S.home.latest[0] : null
  box.innerHTML =
    items
      .map(
        (
          item,
          index
        ) => `${item.group && item.group !== items[index - 1]?.group ? `<h3 class="hit-group" role="presentation">${h(item.group)}</h3>` : ''}<a href="${h(searchLink(item))}" id="hit${index}" role="option" data-at="${index}" ${targetAttrs(item, q)} aria-selected="false">
    ${icon(item.id ? 'notes' : item.role, 17)}<div><b>${stem(item.title, q)}</b>
    <span>${h(searchPrompt(item))}${item.date ? ' · ' + fmt(item.date) : ''}${item.partial ? ' · 部分相关' : ''}</span>
    ${q && item.snippet ? `<p>${stem(clip(searchExcerpt(item), 130), q)}</p>` : ''}</div>${icon('right', 14)}
  </a>`
      )
      .join('') ||
    art('second-brain', 82) +
      empty(
        period ? message : !q && role === 'jot' ? '还没有手记。' : '没找到相关内容。',
        latest
          ? go(pageLink(latest.vault_path), '最新一期 · ' + fmt(latest.date))
          : period
            ? ''
            : q
              ? go(
                  route(role === 'jot' ? 'notes' : 'library', { q }),
                  role === 'jot' ? '查看手记' : '只搜标题和摘要'
                )
              : ''
      )
  box.scrollTop = 0
  $('#match-label').textContent = !q
    ? message
    : items.length
      ? (period ? '按日期 · ' : '匹配 ') + items.length + ' 条'
      : '暂无结果'
  $('#search-preview').innerHTML = ''
  $('#show-all').innerHTML =
    !q || (period && !items.length)
      ? ''
      : [
          role === 'jot' || noteCount
            ? go(route('notes', { q }), role === 'jot' ? '查看全部手记' : '手记 ' + noteCount)
            : '',
          role !== 'jot' ? go(route('search', { q, role }), noteCount ? '资料库结果' : '查看全部结果') : '',
        ].join('')
  if (items.length) selectHit(0, false)
  $('#query').setAttribute('aria-busy', 'false')
  if (pending) {
    pending = ''
    goToHit()
  }
}
async function doSearch({ q, role }, token) {
  try {
    const jots = role === '' || role === 'jot' ? localNotes(q) : []
    if (role === 'jot') return setResults(jots.slice(0, 40), q, role, '最近手记')
    if (!q) {
      const recent = savedPages(S.desk.history)
      const candidates = role
        ? S.items.filter((c) => c.role === role)
        : unique([
            ...recent,
            ...savedPages(S.desk.saved),
            ...S.home.projects,
            ...S.home.reviews,
            ...S.home.decisions,
            ...S.home.latest,
          ])
      return setResults(
        candidates.slice(0, 15),
        q,
        role,
        role ? '最近更新' : recent.length ? '最近看过' : '常用'
      )
    }
    controller = new AbortController()
    const data = await api('search', { q, role }, controller.signal)
    if (token !== seq || !panel.open) return
    if (data.window) return setResults(data.results, q, role, data.notice, 0, data.window)
    const items = mixResults(data.results, jots, unquote(q))
    const destination = !role && shortcut(q)
    if (destination) items.unshift(destination)
    setResults(items.slice(0, personal && !role ? 12 : 40), q, role, '', jots.length)
    if (personal && !role) elsewhere(q, token)
  } catch (error) {
    if (token !== seq || error.name === 'AbortError') return
    palette = { items: [], q, role, active: 0 }
    $('#match-label').textContent = '搜索失败'
    $('#matches').innerHTML = ''
    $('#search-preview').innerHTML = ''
    $('#show-all').innerHTML = ''
    $('#query').setAttribute('aria-busy', 'false')
    pending = ''
    problem(error)
  }
}
// Daily reports and past answers arrive after the notes, each on its own. One failing or
// slow group never hides the others, and the term stays out of the address bar.
function elsewhere(q, token) {
  if (q.length > 80) return
  const add = (rows) => {
    if (token !== seq || !panel.open || !rows.length || !palette) return
    const { items, role, message, noteCount, active } = palette
    // Rows may land above the chosen one. Keep the choice, not its position. A loose match that
    // was only selected because it came first gives way to a better one.
    const chosen = active || !items[0]?.partial ? items[active] : null
    const merged = arrange([...items, ...rows])
    setResults(merged, q, role, message, noteCount)
    if (chosen) selectHit(Math.max(merged.indexOf(chosen), 0), false)
  }
  const term = unquote(q)
  api('personal/notes', { q }, controller?.signal).then(
    ({ notes }) =>
      add(
        notes.slice(0, 4).map((n) => ({
          group: '记着的事',
          prompt: '去看看',
          role: 'project',
          title: n.text,
          date: n.day,
          snippet: lacking(n) + n.subject,
          partial: !!(n.missing?.length || n.loose),
          href: '#projects',
        }))
      ),
    () => {}
  )
  // The page behind a hit is searched for one word, so hand over the one that was found.
  api('personal/search', { q }, controller?.signal).then(
    ({ matches }) => {
      const rows = matches.slice(0, 8).map((m) => ({
        group: '每日汇总',
        prompt: '看当天全文',
        role: 'inbox',
        title: m.label + ' · ' + fmt(m.day),
        snippet: lacking(m) + m.snippet,
        href: route('inbox', { day: m.day, source: m.key, hit: 1 }),
        term: m.term,
      }))
      if (matches.length > 8)
        rows.push({
          group: '每日汇总',
          prompt: '看全部',
          role: 'inbox',
          title: `还有 ${matches.length - 8} 期提到`,
          href: route('inbox', { find: 1 }),
          term: q,
        })
      add(rows)
    },
    () => {}
  )
  api('personal/answers', { q }, controller?.signal).then(
    ({ answers }) =>
      add(
        answers.slice(0, 8).map((a) => ({
          group: '跟 AI 的对话',
          prompt: a.via,
          role: 'chats',
          title: a.title,
          date: a.time,
          snippet: lacking(a) + a.snippet,
          href: answerLink(a),
          term: a.term || term,
        }))
      ),
    () => {}
  )
}
function queueSearch(immediate = false) {
  cancelSearch()
  const token = seq,
    params = searchControls()
  $('.inline-error', panel)?.remove()
  if (!params.q) return doSearch(params, token)
  $('#query').setAttribute('aria-busy', 'true')
  $('#matches').inert = true
  $('#search-preview').inert = true
  $('#match-label').textContent = '搜索中…'
  if (immediate) return doSearch(params, token)
  debounce = setTimeout(() => doSearch(params, token), 160)
}
function goToHit() {
  if ($('#query').getAttribute('aria-busy') === 'true') {
    pending = 'enter'
    return
  }
  const item = palette?.items[palette.active]
  if (item) {
    $('#hit' + palette.active)?.click()
  }
}
export function search() {
  if (panel.open && panel.classList.contains('palette')) {
    $('#query').focus()
    $('#query').select()
    return
  }
  const choices = Object.entries(roles).filter(([r]) => S.home.counts[r])
  show(
    'palette',
    '搜索',
    `<div class="finder">${icon('search', 21)}
      <input id="query" role="combobox" aria-expanded="true" aria-autocomplete="list" aria-controls="matches" aria-label="搜索笔记和手记" placeholder="${personal ? '搜笔记、每日汇总、AI 对话…' : '搜笔记、手记…'}" maxlength="400" autocomplete="off" autofocus>
      <select aria-label="范围" id="scope">${option('', '全部', '')}${option('jot', '手记', '')}${choices.map(([r, t]) => option(r, t, '')).join('')}</select>${closeBtn()}
    </div>
    <div class="search-split"><div>
      <div id="match-label" role="status"></div><div id="matches" role="listbox" aria-label="相关结果"></div>
    </div><section id="search-preview" aria-label="内容预览"></section></div>
    <div class="key-guide"><span><kbd>↑</kbd><kbd>↓</kbd>选择</span><span><kbd>↵</kbd>打开</span><span><kbd>Esc</kbd>关闭</span><div id="show-all"></div></div>`
  )
  const input = $('#query')
  input.focus()
  input.addEventListener('input', (e) => {
    if (!e.isComposing) queueSearch()
  })
  input.addEventListener('compositionend', () => queueSearch())
  input.addEventListener('keydown', (e) => {
    if (e.isComposing) return
    if (e.key === 'Enter') {
      e.preventDefault()
      goToHit()
    }
    if (['ArrowUp', 'ArrowDown'].includes(e.key)) {
      e.preventDefault()
      if (input.getAttribute('aria-busy') === 'true') return
      selectHit(palette.active + (e.key === 'ArrowUp' ? -1 : 1))
    }
  })
  $('#scope').onchange = () => {
    queueSearch(true)
    input.focus()
  }
  $('#matches').onpointermove = (e) => {
    const hit = e.target.closest('[data-at]')
    if (hit && palette.active !== Number(hit.dataset.at) && e.pointerType !== 'touch')
      selectHit(Number(hit.dataset.at), false)
  }
  queueSearch(true)
}

export function closePreview() {
  const pocket = $('#pocket')
  if (!previewing && !(panel.open && panel.className === 'drawer') && (!pocket || pocket.hidden)) return false
  pid++
  previewing = null
  if (panel.open && panel.className === 'drawer') panel.close()
  if (pocket && !pocket.hidden) {
    const snap = reader.here()
    document.body.classList.remove('comparing')
    pocket.hidden = true
    pocket.innerHTML = ''
    reader.adjust(snap)
  }
  return true
}
export async function openPreview(page, match = '') {
  const n = ++pid
  const epoch = S.epoch
  try {
    const item = await api('read', { page })
    if (n !== pid || epoch !== S.epoch) return
    previewing = item
    const path = item.vault_path
    const dock = !!S.article && matchMedia('(min-width:1120px)').matches && !S.focus
    const html = `<div class="pocket-head">
        <strong>${dock ? '对照阅读' : '笔记预览'}</strong>
        ${saveButton(path)}
        ${!S.desk.readOnly && S.cards.has(path) ? action('annotate', '记一条手记', 'capture', '', 18, `data-page="${h(path)}"`) : ''}
        ${go(pageLink(path), '打开全文', 'external')}${closeBtn('close-preview')}
      </div>
      <div class="pocket-content" tabindex="0">
        ${reader.articleMeta(item)}
        <h2>${h(item.title)}</h2>
        ${reader.warnings(item)}
        <div class="prose" data-source="${h(path)}">${markdown(item.body, path, item.title)}</div>
        <div class="refs">${go(obsidian(path), '在 Obsidian 打开', 'external')}</div>
      </div>`
    let target = panel
    if (dock) {
      if (panel.open) panel.close()
      const snap = reader.here()
      target = $('#pocket')
      target.innerHTML = html
      target.hidden = false
      document.body.classList.add('comparing')
      reader.adjust(snap)
    } else show('drawer', '预览 ' + item.title, html)
    const body = $('.prose', target)
    reader.indexBlocks(body)
    const found = reader.matchPassage(body, match)
    if (found) {
      found.classList.add('evidence-hit')
      const box = $('.pocket-content', target)
      box.scrollTop = found.getBoundingClientRect().top - box.getBoundingClientRect().top - 50
    }
  } catch (err) {
    problem(err)
  }
}
function settingGroup(name, label, choices) {
  const current = S.desk.preferences[name]
  return `<div class="pref-row"><span>${h(label)}</span><div class="switches">${choices.map(([key, title, glyph]) => `<button aria-pressed="${current === key}" data-act="set" data-key="${name}" data-value="${key}">${glyph ? icon(glyph, 16) : ''}${h(title)}</button>`).join('')}</div></div>`
}
function settingsContent() {
  const { size, history } = S.desk.preferences
  return `${settingGroup('theme', '外观', [
    ['auto', '跟随系统'],
    ['paper', '日间', 'sun'],
    ['night', '夜间', 'moon'],
  ])}
    ${settingGroup('font', '字体', [
      ['serif', '宋体'],
      ['sans', '黑体'],
    ])}
    <div class="pref-row"><span>字号</span><div class="sizer">
      ${action('smaller', '减小字号', 'minus', '', 16, size <= 16 ? 'disabled' : '')}<output>${size}</output>${action('larger', '增大字号', 'plus', '', 16, size >= 22 ? 'disabled' : '')}</div></div>
    ${
      S.desk.readOnly
        ? '<p class="hint">当前为只读模式。</p>'
        : `<div class="pref-row">
      <span>记住阅读位置</span><button role="switch" aria-label="记住阅读位置" aria-checked="${history}" data-act="record"><i></i></button></div>
      ${personal ? `<div class="pref-row"><span>启动时先看「今天」</span><button role="switch" aria-label="启动时先看「今天」" aria-checked="${!!S.desk.preferences.startInbox}" data-act="start-inbox"><i></i></button></div>` : ''}
      ${S.desk.history.length ? `<button class="text-btn quiet" data-act="clear-history">清除阅读记录（${S.desk.history.length}）</button>` : ''}`
    }
    <div class="type-sample">${h(clip($('#body-copy p')?.textContent.trim() || S.article?.title || '纸上得来终觉浅，绝知此事要躬行。', 38))}</div>`
}
export function syncSettings() {
  if (panel.open && $('#prefs')) $('#prefs').innerHTML = settingsContent()
}
function preferences() {
  const commands = [
    ['⌘ K', '搜索'],
    ['N', '记一条'],
    ['⌘ F', '页内查找'],
    ['B', '收藏'],
    ['F', '专注阅读'],
    ['T', '目录'],
    ['Esc', '关闭弹窗'],
    ['?', '偏好设置'],
    ['⌘ ↵', '保存手记'],
  ]
  const todo = [
    ['J  K', '下一条、上一条'],
    ['E', '完成'],
    ['S', '明天再看'],
    ['M', '不再提醒'],
    ['A', '交给 AI'],
  ]
  const keys = (list) =>
    `<div class="shortcuts">${list.map(([key, name]) => `<div><kbd>${key}</kbd>${name}</div>`).join('')}</div>`
  show(
    'prefs',
    '偏好设置',
    head('偏好设置') +
      `<div id="prefs">${settingsContent()}</div>
    <h3>快捷键</h3>${keys(commands)}
    ${personal ? `<h3>处理今天的事</h3>${keys(todo)}` : ''}
    <p class="hint">${S.home.private ? '私人模式，闲置 15 分钟自动锁定。' : '仅保存在本机。'}清除阅读记录会同时清除进度。</p>`
  )
}

function following(message = '') {
  if (S.desk.readOnly) return
  const terms = S.desk.preferences.following || []
  const remove = (t) =>
    `<button type="button" data-term="${h(t)}" aria-label="取消关注 ${h(t)}" title="取消关注">${h(t)}${icon('close', 14)}</button>`
  show(
    'follow-prefs',
    '关注关键词',
    head('关注关键词') +
      `
    <p class="hint">「每日阅读」页会列出提到这些词的报道。只匹配本机已有的日报，不联网推送。</p>
    <form id="follow-form">
      <input maxlength="36" aria-label="关键词" placeholder="例如 Blender" autocomplete="off" required autofocus>
      <button class="primary" type="submit">关注</button>
    </form>
    <div class="follow-terms">${terms.map(remove).join('')}</div>
    <div class="compose-bottom"><span role="status">${h(message || '每次一个词，最多 8 个。')}</span>
      <button class="secondary" data-act="dismiss">完成</button></div>`
  )
  const form = $('#follow-form')
  const input = $('input', form)
  const change = async (term, enabled) => {
    if (form.hasAttribute('aria-busy')) return
    form.setAttribute('aria-busy', 'true')
    input.readOnly = true
    try {
      const result = await update('follow', { term, enabled })
      if (S.locked) return
      const total = S.desk.digest?.filter((row) => row.terms.includes(term)).length || 0
      if (S.route.view === 'review') history.replaceState({ ...history.state, watchIndex: 0 }, '')
      await changed('following')
      if (panel.open && form.isConnected) {
        following(
          !enabled ? '已取消关注' : result.duplicate ? '已关注过这个词' : `近 7 天匹配 ${total} 条`
        )
      }
    } catch (error) {
      problem(error)
    } finally {
      form.removeAttribute('aria-busy')
      input.readOnly = false
    }
  }
  form.onsubmit = (e) => {
    e.preventDefault()
    change(input.value.trim().replace(/\s+/g, ' '), true)
  }
  $('.follow-terms').onclick = (e) => {
    const btn = e.target.closest('[data-term]')
    if (btn) change(btn.dataset.term, false)
  }
  input.focus()
}

async function brief() {
  const epoch = S.epoch
  const data = await api('resume', { project: S.article.project })
  if (epoch !== S.epoch || S.locked) return
  const notes = S.desk.notes.filter((n) => n.project === data.project || n.source === data.vault_path)
  show(
    'brief',
    '项目简报',
    head('项目简报') +
      `
    <p class="hint">${S.home.private ? '注意：可能含私人记录。' : ''}复制前可以直接改，不会影响原笔记。</p>
    <textarea aria-label="简报正文" id="brief-body" rows="14" spellcheck="false"></textarea>
    <div class="compose-bottom">
      <span>${notes.length ? `<label><input id="with-notes" type="checkbox">附上${notes.length > 5 ? '最近 ' : ' '}${Math.min(notes.length, 5)} 条相关手记</label>` : ''}</span>
      <button class="primary" data-act="copy-brief">${icon('copy', 15)}复制简报</button>
    </div>`
  )
  const box = $('#brief-body')
  box.value = projectBrief(data, S.home.today)
  const check = $('#with-notes')
  if (check) {
    check.onchange = () => {
      box.value = projectBrief(data, S.home.today, check.checked ? notes : [])
    }
    box.oninput = () => {
      check.disabled = true
      check.parentElement.title = '已手动修改，保留当前正文'
    }
  }
}
async function copyBrief() {
  const box = $('#brief-body')
  if (!box.value.trim()) return
  try {
    await navigator.clipboard.writeText(box.value)
    panel.close()
    toast('已复制')
  } catch {
    box.focus()
    box.select()
    problem(Error('已全选，请按 ⌘C 复制。'))
  }
}

export function reminder(page) {
  if (S.desk.readOnly || !S.cards.has(page)) return
  const mark = saved(page)
  const date = mark?.due || dateOffset(1)
  show(
    'reminder',
    '安排重读',
    head('安排重读') +
      `
    <h3>${h(S.cards.get(page).title)}</h3>
    <p class="hint">到期那天会出现在首页，不发系统通知。</p>
    <div class="date-options">${[
      [1, '明天'],
      [7, '一周后'],
      [30, '30 天后'],
    ]
      .map(
        ([n, t]) =>
          `<button class="secondary" data-act="schedule" data-page="${h(page)}" data-due="${dateOffset(n)}">${t}</button>`
      )
      .join('')}</div>
    <form id="remind-form">
      <input type="date" aria-label="重读日期" min="${S.home.today}" value="${date < S.home.today ? S.home.today : h(date)}" required>
      <button class="primary" type="submit">保存</button>
    </form>
    ${
      mark?.due
        ? `<div class="reminder-reset"><span class="hint">已安排 ${fmt(mark.due)}</span>
      <button class="text-btn" data-act="schedule" data-page="${h(page)}">清除日期</button>
      <button class="text-btn quiet" data-act="unsave" data-page="${h(page)}">取消收藏</button></div>`
        : ''
    }`
  )
  $('#remind-form').onsubmit = (e) => {
    e.preventDefault()
    schedule(page, $('input', e.target).value).catch(problem)
  }
}
async function schedule(page, due, keep = true) {
  await update('bookmark', { page, saved: keep, due: due || null })
  panel.close()
  await changed('bookmark')
  toast(
    !keep ? '已取消收藏' : due ? '已安排 ' + fmt(due) + ' 重读' : '已清除日期，仍在收藏中',
    '#library?role=saved',
    '查看收藏'
  )
}

function updateFields() {
  if (!draft) return
  const input = $('#memo')
  const guide = {
    想法: '记下想法…',
    摘录: '补充几句想法（可留空）…',
    问题: '记下还没搞清楚的问题…',
    修正: '哪里需要改？新的结论是什么…',
    待办: '要做什么…',
  }
  input.placeholder = guide[draft.kind]
  input.value = draft.text
  $('#memo-kind').value = draft.kind
  $('#memo-project').value = draft.project
  $('#context').innerHTML =
    `${draft.source ? `<div class="source-tag">${icon('link', 15)}<span>${h(S.cards.get(draft.source)?.title)}</span>${draft.revision ? '' : action('detach', '移除关联', 'close', '', 14)}</div>` : ''}
    ${draft.quote ? `<blockquote>${h(draft.quote)}${draft.revision ? '' : action('unquote', '去掉摘录', 'close', '', 14)}</blockquote>` : ''}`
  updateCount()
}
function updateCount() {
  const tooLong = draft.quote.length > 1200
  $('#memo-count').textContent = tooLong ? '摘录不能超过 1200 字' : draft.text.length + ' / 6000'
  $('#memo-save').disabled =
    busy || tooLong || !meaningful(draft) || (!draft.text.trim() && !(draft.kind === '摘录' && draft.quote))
}
function compose(extra = {}) {
  if (S.desk.readOnly || busy) return
  if (draft && !meaningful(draft)) drafts.delete(draft.id)
  const selected = reader.picked()
  const filter = S.route.view === 'notes' ? S.route.params : {}
  const source =
    extra.source ?? (selected?.source || previewing?.vault_path || S.article?.vault_path || filter.source || '')
  const path = S.cards.has(source) ? source : ''
  const article =
    path === S.article?.vault_path ? S.article : previewing?.vault_path === path ? previewing : null
  const project =
    extra.project ??
    (article?.project || S.home.projects.find((p) => p.vault_path === path)?.project || filter.project || '')
  const quote = extra.quote ?? (path && selected?.source === path ? selected.quote : '')
  const kinds = ['想法', '待办', '问题', '摘录', '修正']
  const kind = extra.kind || (quote ? '摘录' : kinds.includes(filter.kind) ? filter.kind : '')
  const list = pendingDrafts()
  const general = !path && !project && !kind && !quote && !extra.source
  const match = list.find(
    (d) =>
      !d.revision &&
      d.source === path &&
      (!quote || d.quote === quote) &&
      (!kind || d.kind === kind) &&
      (!project || d.project === project) &&
      (!extra.kind || !d.quote || d.quote === quote)
  )
  const recover = extra.id ? drafts.get(extra.id) : extra.fresh ? null : general ? list[0] : match
  const existing = extra.edit
  draft = recover ||
    (existing ? { ...existing, original: existing.text } : null) || {
      id: crypto.randomUUID().replaceAll('-', ''),
      kind: kind || '想法',
      text: extra.text || '',
      source: path,
      quote,
      project: S.home.projects.some((p) => p.project === project) ? project : '',
      anchor:
        extra.anchor ??
        (quote
          ? selected?.anchor || ''
          : path && path === S.article?.vault_path
            ? reader.here()?.anchor || ''
            : ''),
    }
  drafts.delete(draft.id)
  drafts.set(draft.id, draft)
  const others = list.filter((d) => d !== draft)
  const switcher = list.length
    ? `<div class="draft-bar">
    <select id="draft-picker" aria-label="切换草稿">
      ${option(draft.id, recover ? '继续编辑 · ' + clip(draft.text || draft.quote, 20) : '当前草稿', draft.id)}
      ${others.map((d) => option(d.id, d.kind + ' · ' + clip(d.text || d.quote, 24), draft.id)).join('')}
    </select>
    <button class="text-btn" type="button" data-act="new-draft">${icon('plus', 15)}新建</button>
  </div>`
    : ''
  const editing = !!draft.revision
  const title = editing ? '修改手记' : '记一条'
  composer.setAttribute('aria-label', title)
  composer.innerHTML = `<form id="capture">
    <div class="dialog-head"><h2>${title}</h2>
      <select id="memo-kind" aria-label="手记类型" ${editing ? 'disabled' : ''}>${kinds.map((k) => option(k, k, draft.kind)).join('')}</select>
      ${closeBtn('later')}</div>
    ${switcher}
    <div id="context"></div>
    <textarea id="memo" aria-label="手记内容" rows="6" maxlength="6000" autofocus></textarea>
    <div class="compose-meta">
      <select id="memo-project" aria-label="关联项目" ${editing ? 'disabled' : ''}>${option('', '不关联项目', draft.project)}
        ${S.home.projects.map((p) => option(p.project, p.title, draft.project)).join('')}</select>
      <span id="memo-count"></span></div>
    <div class="compose-bottom">
      <span>${S.home.private ? icon('lock', 14) + ' ' : ''}${editing ? '修改前会保留旧稿' : S.home.private ? '仅存私人手记' : '保存到手记'}</span>
      <button class="text-btn quiet" type="button" data-act="discard">放弃</button>
      <button class="primary" type="submit" id="memo-save">保存 <span>⌘ ↵</span></button></div>
    ${S.home.private ? '<p class="hint">闲置 15 分钟会锁定，未保存草稿会丢失。</p>' : ''}
    <div id="discard-warning" hidden>放弃这条草稿？<button type="button" data-act="keep">继续编辑</button><button type="button" data-act="confirm-discard">确认放弃</button></div>
  </form>`
  getSelection()?.removeAllRanges()
  updateFields()
  if (!composer.open) composer.showModal()
  if ($('#draft-picker')) $('#draft-picker').onchange = (e) => compose({ id: e.target.value })
  const input = $('#memo')
  input.focus()
  input.setSelectionRange(input.value.length, input.value.length)
  input.oninput = () => {
    draft.text = input.value
    updateCount()
  }
  $('#memo-kind').onchange = (e) => {
    draft.kind = e.target.value
    updateFields()
    input.focus()
  }
  $('#memo-project').onchange = (e) => (draft.project = e.target.value)
  $('#capture').onsubmit = saveNote
}
async function saveNote(e) {
  e.preventDefault()
  if (busy || !draft || $('#memo-save').disabled) return
  busy = true
  updateCount()
  const enabled = all('textarea,select,button', composer).filter((c) => !c.disabled)
  for (const control of enabled) control.disabled = true
  try {
    const { id, revision, text } = draft
    const result = revision ? await update('edit', { id, revision, text }) : await update('capture', draft)
    drafts.delete(draft.id)
    draft = null
    composer.close()
    await changed('note')
    if (panel.open && panel.classList.contains('outline')) panel.close()
    toast(revision ? '已更新，旧稿已保留' : '已保存到手记', route('notes', { id: result.id }), '查看')
  } catch (error) {
    problem(error)
    if (error.status === 409 && draft?.revision) {
      const tip = $('.inline-error', composer)
      tip.innerHTML = `原文件在别处改过。你的内容还在，可以另存为一条新手记。
        <button class="text-btn" data-act="separate">另存为新手记 ${icon('arrow', 14)}</button>`
      tip.scrollIntoView({ block: 'nearest' })
    }
  } finally {
    busy = false
    if (draft) {
      for (const control of enabled) control.disabled = false
      updateCount()
    }
  }
}
function discard() {
  drafts.delete(draft.id)
  draft = null
  composer.close()
}
function finishDialog() {
  if (panel.open) return
  preserveSelection()
  cancelSearch()
  if (panel.className === 'drawer') previewing = null
  panel.innerHTML = ''
  delete panel.dataset.personal
}
export function setup(integration) {
  changePreferences = integration.changePreferences
  changed = integration.changed
  const viewport = window.visualViewport
  if (viewport) {
    const fit = () => document.documentElement.style.setProperty('--visible-height', viewport.height + 'px')
    viewport.addEventListener('resize', fit)
    fit()
  }
  for (const dialog of [panel, composer]) {
    let backdrop = false
    dialog.addEventListener('pointerdown', (e) => {
      const r = dialog.getBoundingClientRect()
      backdrop =
        e.target === dialog &&
        (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
    })
    dialog.addEventListener('click', (e) => {
      if (e.target === dialog && backdrop && !busy) dialog.close()
      backdrop = false
    })
  }
  panel.addEventListener('close', finishDialog)
  composer.addEventListener('cancel', (e) => {
    if (busy) e.preventDefault()
  })
  composer.addEventListener('close', () => {
    if (composer.open) return
    composer.innerHTML = ''
    if (draft && !meaningful(draft)) drafts.delete(draft.id)
    if (meaningful(draft)) toast(`${pendingDrafts().length} 条草稿暂存于当前窗口，按 N 继续。`)
    draft = null
    draftBadge()
  })
  composer.addEventListener('keydown', (e) => {
    if (e.isComposing || !(e.metaKey || e.ctrlKey) || e.key !== 'Enter') return
    e.preventDefault()
    $('#capture')?.requestSubmit()
  })
  window.addEventListener('beforeunload', (e) => {
    if (!S.locked && draftState()) {
      e.preventDefault()
      e.returnValue = ''
    }
  })
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && panel.open && panel.classList.contains('drawer') && !composer.open) closePreview()
  })
}
export async function handle(btn) {
  const { act, page, key, value, id, due, match } = btn.dataset
  if (act === 'search') return search()
  if (act === 'preferences') return preferences()
  if (act === 'following') return following()
  if (act === 'brief') return brief()
  if (act === 'copy-brief') return copyBrief()
  if (act === 'dismiss') return panel.close()
  if (act === 'set') return changePreferences({ [key]: value })
  if (act === 'start-inbox') return changePreferences({ startInbox: !S.desk.preferences.startInbox })
  if (act === 'record') return changePreferences({ history: !S.desk.preferences.history })
  if (act === 'larger' || act === 'smaller')
    return changePreferences({ size: S.desk.preferences.size + (act === 'larger' ? 1 : -1) })
  if (act === 'clear-history') {
    show(
      'prefs',
      '清除阅读记录',
      head('清除阅读记录') +
        `<p class="hint">将清除 ${S.desk.history.length} 篇笔记的阅读记录和进度，不影响收藏、手记和原文。</p>
      <div class="actions"><button class="secondary" data-act="preferences">取消</button>
        <button class="primary" data-act="confirm-clear">清除</button></div>`
    )
    return
  }
  if (act === 'confirm-clear') {
    await reader.flush()
    await update('clear-history', { confirmed: true })
    panel.close()
    await changed('history')
    return toast('已清除阅读记录')
  }
  if (act === 'preview') return openPreview(page, match)
  if (act === 'close-preview') return closePreview()
  if (act === 'reminder') return reminder(page)
  if (act === 'schedule' || act === 'unsave') return schedule(page, due, act !== 'unsave')
  if (act === 'linked-note') {
    const n = S.desk.notes.find((n) => n.id === id)
    return show('outline', '查看手记', head('手记') + noteCard(n))
  }
  if (act === 'compose' || act === 'quote') return compose()
  if (act === 'edit-note') {
    const note = S.desk.notes.find((n) => n.id === id)
    if (note?.revision) return compose({ id, edit: note })
    return
  }
  if (act === 'separate' && draft?.revision) {
    const { kind, quote, source, text, project, anchor } = draft
    drafts.delete(draft.id)
    draft = null
    compose({ kind, quote, source, text, project, anchor, fresh: true })
    return
  }
  if (act === 'new-draft')
    return compose({
      fresh: true,
      quote: '',
      source: S.article?.vault_path || (S.route.view === 'notes' ? S.route.params.source : '') || '',
    })
  if (act === 'annotate') return compose({ source: page })
  if (act === 'make-task') {
    const item = S.home.projects.find((p) => p.vault_path === page)
    return compose({
      source: page,
      kind: '待办',
      text: btn.hasAttribute('data-next') ? '' : item.next_step,
      project: item.project,
      quote: '',
    })
  }
  if (act === 'correct')
    return compose({ source: page, kind: '修正', project: (await api('read', { page })).project, quote: '' })
  if (act === 'unquote' || act === 'detach') {
    if (act === 'detach') draft.source = ''
    draft.anchor = ''
    draft.quote = ''
    if (draft.kind === '摘录') draft.kind = '想法'
    updateFields()
    $('#memo').focus()
  }
  if (act === 'later') composer.close()
  if (act === 'discard') {
    if (!meaningful(draft)) return discard()
    $('#discard-warning').hidden = false
  }
  if (act === 'keep') $('#discard-warning').hidden = true
  if (act === 'confirm-discard') discard()
}

export function resumeDraft() {
  const last = pendingDrafts()[0]
  if (last && !composer.open) compose({ id: last.id })
  else $('#memo')?.focus()
}
