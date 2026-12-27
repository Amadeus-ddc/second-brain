import {
  $,
  all,
  S,
  h,
  api,
  main,
  icon,
  action,
  pageLink,
  route,
  obsidian,
  label,
  fmt,
  clip,
  saveButton,
  position,
  post,
  saved,
  projectStep,
  relatedNotes,
  go,
  unquote,
  progressLabel,
  toast,
  problem,
  personal,
  projectArt,
  isWeb,
  composer,
  panel,
  heading,
} from './ui.js'
import { markdown, quoteLocator } from './reading.js'
import { eventList, noteCard } from './views.js'

let panels,
  content,
  blocks = [],
  titles = [],
  timer,
  tracking = false,
  active = '',
  finished = false
let scrollFrame,
  lastRecord,
  lastWrite = Promise.resolve(),
  selection,
  lastPaint = null

const textOnly = (data) =>
  data.body.replace(/<!--[\s\S]*?-->/g, '').replace(/\[[^\]]*\]\([^)]*\)|[^\w\u3400-\u9fff]/gi, '')
export const minutes = (item) => Math.max(1, Math.round(textOnly(item).length / 420))

function origin(item, index) {
  const daily = item.title?.match(/^AI HOT\s*(?:每日)?(?:日报|早报)[｜\s·-]*(\d{4}-\d{2}-\d{2})$/i)
  if (daily && item.vault_path)
    return `<button type="button" data-act="preview" data-page="${h(item.vault_path)}" title="${h(item.title)}">
    <time datetime="${daily[1]}">${fmt(daily[1])}</time><span>每日阅读</span>${icon('side', 15)}</button>`
  if (item.vault_path)
    return `<button type="button" data-act="preview" data-page="${h(item.vault_path)}">
    <small>${String(index + 1).padStart(2, '0')}</small><span>${h(item.title)}</span>${icon('side', 15)}</button>`
  const ref = item.reference || ''
  let label = ref.split('/').pop() || ref,
    url = ''
  if (isWeb(ref)) {
    url = ref
    try {
      label = new URL(ref).hostname
    } catch {
      url = ''
    }
  } else if (/^(raw|inbox|tools|docs)\//.test(ref) && !ref.includes('..') && !ref.startsWith('raw/audio/')) {
    url = obsidian(ref)
    if (/^raw\/web\/daily-brief-[0-9-]+-aihot-daily\.md$/.test(ref)) label = '原始网页'
  }
  return url
    ? `<a href="${h(url)}" title="${h(ref)}" target="_blank" rel="noreferrer noopener"><small>${String(index + 1).padStart(2, '0')}</small><span>${h(label)}</span>${icon('external', 15)}</a>`
    : `<span>${h(label)}</span>`
}

function margins(data) {
  const sources = data.sources || [],
    related = data.related || []
  const notes = relatedNotes(data)
  const recorded = !!S.cards.get(data.vault_path)
  return `<div class="margin-inner">
    ${
      notes.length
        ? `<section class="margin-notes">${heading('相关手记', go(route('notes', { source: data.vault_path }), '全部'), notes.length)}
      ${notes
        .slice(0, 3)
        .map(
          (n) =>
            `<button data-act="linked-note" data-id="${h(n.id)}"><span>${h(n.kind)}</span>${h(clip(n.text || n.quote, 68))}</button>`
        )
        .join('')}</section>`
        : ''
    }
    ${
      sources.length || isWeb(data.url)
        ? `<section class="origins">
      ${heading('出处', '', sources.length || '')}
      ${isWeb(data.url) ? `<a href="${h(data.url)}" target="_blank" rel="noreferrer noopener">打开原文 ${icon('external', 15)}</a>` : ''}
      ${sources.map(origin).join('')}</section>`
        : ''
    }
    ${data.role === 'project' && !sources.length ? '<p class="hint">暂无可打开的来源页，录音资料仅在私人窗口可见。</p>' : ''}
    ${
      related.length
        ? `<section class="related">
      ${heading('接着看')}${related
        .slice(0, 6)
        .map((i) => `<a href="${pageLink(i.vault_path)}"><span>${h(i.title)}</span>${icon('right', 14)}</a>`)
        .join('')}
    </section>`
        : ''
    }
    ${recorded && !S.desk.readOnly ? `<button class="text-btn" data-act="compose">${icon('capture', 16)} 记一条手记</button>` : ''}
    <a class="go quiet" href="${obsidian(data.vault_path)}">在 Obsidian 打开 ${icon('external', 14)}</a>
  </div>`
}
function toolbar(data) {
  const path = data.vault_path,
    mark = saved(path),
    ready = S.cards.has(path)
  const info = (data.sources?.length || 0) + (data.related?.length || 0)
  return `<div class="read-bar">
    <button class="text-btn" data-act="back" aria-label="${S.back ? '返回' : personal ? '今天' : '书桌'}">${icon('back', 17)}<span>${S.back ? '返回' : personal ? '今天' : '书桌'}</span></button>
    <div class="actions">
      ${action('toc', '目录', 'list', 'toc-shortcut', 19)}
      ${action('sources', '出处与关联', 'side', 'source-shortcut', 19, `data-count="${info}"`)}
      ${action('find', '页内查找', 'search', 'find-trigger', 18)}
      ${saveButton(path)}
      ${ready && !S.desk.readOnly ? action('reminder', mark?.due ? '已约重读 ' + fmt(mark.due) : '安排重读', 'reread', mark?.due ? 'inked' : '', 19, `data-page="${h(path)}"`) : ''}
      <button class="icon-btn typography" title="外观与字体" aria-label="外观与字体" data-act="preferences">Aa</button>
      ${action('focus', S.focus ? '退出专注' : '专注阅读', S.focus ? 'exit' : 'focus', '', 18)}
    </div>
  </div>`
}
function projectPanel(item) {
  if (item.role !== 'project') return ''
  const { active, completed, text, state } = projectStep(item)
  return `<section class="project-plan">
    ${artwork(item.project)}
    <div><span>${active ? '正在做' : state}</span>
    <p>${h(text)}</p>
    <div class="actions">
      ${active ? go(route('notes', { id: active.id }), '看待办') : S.desk.readOnly ? '' : `<button class="text-btn" data-act="make-task" data-page="${h(item.vault_path)}" ${completed ? 'data-next' : ''}>${icon('task', 16)}${completed ? '记下一步' : '加待办'}</button>`}
      <button class="text-btn" data-act="brief">${icon('source', 15)}项目简报</button>
    </div>
    </div></section>`
}
function artwork(id) {
  if (projectArt(id) !== id) return ''
  return `<svg class="art" width="73" height="59" viewBox="0 0 100 80" aria-hidden="true"><use href="/art.svg#${id}"/></svg>`
}
export function articleMeta(data) {
  return `<div class="meta"><strong>${label(data)}</strong>${data.date ? `<span>${fmt(data.date)}</span>` : ''}
    <span>约 ${minutes(data)} 分钟</span>${data.private ? icon('lock', 15) : ''}
    ${['archived', 'superseded', 'stale'].includes(data.status) ? `<span>${h({ archived: '已归档', superseded: '已有新版', stale: '需更新' }[data.status])}</span>` : ''}
  </div>`
}
export function warnings(data) {
  return `${data.unverified ? '<p class="notice">这期 每日阅读缺少原始链接，内容仅供参考。</p>' : ''}
    ${data.status === 'superseded' ? `<div class="notice">这篇已有新版：${data.superseded_by.map((p) => go(pageLink(p), p)).join('')}</div>` : ''}`
}
function isDue(path) {
  const due = saved(path)?.due
  return due && due <= S.home.today
}
function endMark(path) {
  const writable = S.cards.has(path) && !S.desk.readOnly
  const due = saved(path)?.due
  return `${writable && (S.desk.preferences.history || isDue(path)) ? `<button class="text-btn" data-act="finish">${icon('check', 17)}<span></span></button>` : ''}
    ${writable && due ? `<button class="text-btn" data-act="reminder" data-page="${h(path)}">重读 · ${fmt(due)}</button>` : ''}
    <button class="text-btn" data-act="jump" data-at="top">回顶部 ${icon('up', 15)}</button>`
}
export async function render(params, epoch) {
  const data = await api('read', { page: params.p })
  if (epoch !== S.epoch) return ''
  S.article = data
  const events =
    data.role === 'project' && data.project ? S.home.events.filter((e) => e.project === data.project) : []
  const path = data.vault_path
  return `<div id="read-tools">${toolbar(data)}</div>
    <div class="reading-layout">
      <aside class="chapters"><nav id="toc" aria-label="文章目录"></nav></aside>
      <article id="paper">
        <div class="title-block">${articleMeta(data)}<h1>${h(data.title)}</h1>${warnings(data)}<div id="plan">${projectPanel(data)}</div></div>
        <div class="prose" data-source="${h(path)}" id="body-copy">${markdown(data.body, path, data.title)}</div>
        <div class="end-mark">${endMark(path)}</div>
        ${events.length ? `<section class="history-block">${heading('项目时间线', go(route('timeline', { project: data.project }), '看全部'))}${eventList(events, true)}</section>` : ''}
        <section id="my-notes">${inlineNotes(data)}</section>
      </article>
      <aside class="margins" id="margins">${margins(data)}</aside>
    </div>
    <div id="pocket" hidden></div>`
}
function inlineNotes(data) {
  const notes = relatedNotes(data)
  if (!notes.length) return ''
  return (
    heading('相关手记', go(route('notes', { source: data.vault_path }), '全部'), notes.length) +
    notes
      .slice(0, 4)
      .map((n) => noteCard(n, true))
      .join('')
  )
}
export function refresh() {
  if (!S.article || !content) return
  const snap = here()
  $('.read-bar').outerHTML = toolbar(S.article)
  $('.end-mark').innerHTML = endMark(S.article.vault_path)
  $('#margins').innerHTML = margins(S.article)
  $('#my-notes').innerHTML = inlineNotes(S.article)
  $('#plan').innerHTML = projectPanel(S.article)
  markExcerpts()
  adjust(snap)
  paint()
}

// Block identifiers follow the text across changes to type size, width and nearby paragraphs.
export function indexBlocks(parent) {
  const seen = new Map()
  let index = 0
  for (const node of parent.children) {
    let key = 0
    for (const c of node.textContent.trim().replace(/\s+/g, ' '))
      key = (Math.imul(key, 31) + c.codePointAt(0)) >>> 0
    const n = seen.get(key) || 0
    seen.set(key, n + 1)
    node.dataset.block = 'b' + key.toString(36) + '-' + n
    if (node.matches('h2,h3')) node.dataset.section = 's' + index++
  }
}
const atTop = () => $('#mast').offsetHeight + ($('#read-tools')?.offsetHeight || 0) + 24
const nodeTop = (el) => el.getBoundingClientRect().top + window.scrollY
const atEnd = () => Math.max(nodeTop(content) + content.offsetHeight - innerHeight + 65, 1)
export function toc() {
  return `<button data-act="jump" data-at="top" class="toc-start">目录 <span id="percentage"></span></button>
    <div class="toc-links">${titles.map((node) => `<button type="button" data-act="jump" data-at="${node.dataset.block}" class="${node.tagName === 'H3' ? 'nested' : ''}">${h(clip(node.textContent, 95))}</button>`).join('')}</div>`
}
function current(nodes, y) {
  let from = 0,
    to = nodes.length
  while (from < to) {
    const m = (from + to) >> 1
    if (nodeTop(nodes[m]) <= y) from = m + 1
    else to = m
  }
  return nodes[from - 1]
}
export function here() {
  if (!content || !S.article) return
  const y = scrollY + atTop() + 2
  const limit = atEnd()
  const progress = finished ? 1 : scrollY <= 4 ? 0 : scrollY >= limit - 5 ? 1 : Math.min(0.99, scrollY / limit)
  const el = scrollY > 4 ? current(blocks, y) : null
  const heading = current(titles, y)
  const block = el?.dataset.block || ''
  const offset = el ? Math.max(0, Math.min(1, (y - nodeTop(el) - 2) / Math.max(1, el.offsetHeight))) : 0
  const section = heading?.textContent.trim() || ''
  return { page: S.article.vault_path, anchor: block, offset, progress, label: clip(section, 165) }
}
function findBlock(id) {
  if (/^item-[A-Za-z0-9_-]+$/.test(id)) {
    const story = all('a', content).find(
      (a) => a.href.match(/^https?:\/\/aihot\.news\/items\/([A-Za-z0-9_-]+)/)?.[1] === id.slice(5)
    )
    return story?.closest('h2, h3, li, p, blockquote')
  }
  return blocks.find((b) => b.dataset.block === id || b.dataset.section === id)
}

// Highlight live ranges without changing the article DOM, block hashes or selection.
const excerpts = new Map()
let flash
function clearExcerpts() {
  clearTimeout(flash)
  excerpts.clear()
  CSS.highlights?.delete('desk-excerpts')
  CSS.highlights?.delete('desk-current')
}
function markExcerpts() {
  clearExcerpts()
  if (!content || !S.article || findHits.length) return
  const notes = S.desk.notes.filter((n) => n.source === S.article.vault_path && n.quote)
  if (!notes.length) return
  const locate = quoteLocator(blocks.map((b) => ({ anchor: b.dataset.block, text: b.textContent })))
  const nodes = []
  const walker = document.createTreeWalker(content, NodeFilter.SHOW_TEXT)
  let offset = 0
  while (walker.nextNode()) {
    const node = walker.currentNode
    if (node.length) nodes.push({ node, offset })
    offset += node.length
  }
  for (const note of notes) {
    const match = locate(note.quote, note.anchor)
    if (!match) continue
    const start = nodes.find((n) => n.offset + n.node.length > match.start)
    const end = nodes.find((n) => n.offset + n.node.length >= match.end)
    if (!start || !end) continue
    const range = new Range()
    range.setStart(start.node, match.start - start.offset)
    range.setEnd(end.node, match.end - end.offset)
    excerpts.set(note.id, range)
  }
  if (CSS.highlights && window.Highlight && excerpts.size) {
    CSS.highlights.set('desk-excerpts', new Highlight(...excerpts.values()))
  }
}
export function returnToQuote(id) {
  if (!content || !S.article) return
  if (panel.open) panel.close()
  stopFinding()
  const range = excerpts.get(id)
  const ref = relatedNotes(S.article).find((n) => n.source === S.article.vault_path && n.id === id)
  if (!range) {
    const block = ref?.anchor && findBlock(ref.anchor)
    jump(block ? ref.anchor : 'top')
    toast(block ? '已跳到原段，原句可能已修改。' : '原文已变动，找不到对应句子。')
    return
  }
  finished = false
  const top = range.getBoundingClientRect().top + scrollY
  window.scrollTo(0, Math.max(0, top - Math.max(atTop() + 36, innerHeight * 0.31)))
  if (CSS.highlights && window.Highlight) {
    const selected = new Highlight(range)
    selected.priority = 1
    CSS.highlights.set('desk-current', selected)
    clearTimeout(flash)
    flash = setTimeout(() => CSS.highlights.delete('desk-current'), 4200)
  } else {
    const sel = getSelection()
    sel.removeAllRanges()
    sel.addRange(range)
  }
  onScroll()
}
export function adjust(snap) {
  if (!content || !snap) return
  const el = snap.anchor ? findBlock(snap.anchor) : null
  const top = el ? nodeTop(el) - atTop() + el.offsetHeight * snap.offset : Math.max(0, snap.progress * atEnd())
  window.scrollTo(0, top)
}
export function jump(id) {
  if (!content) return
  if (panel.open) panel.close()
  const target = findBlock(id)
  if (id !== 'top' && !target) return toast('原段落已变动，已打开当前版本。')
  finished = false
  window.scrollTo(0, target ? Math.max(0, nodeTop(target) - atTop()) : 0)
  if (target && !matchMedia('(prefers-reduced-motion:reduce)').matches) {
    target.animate([{ backgroundColor: 'var(--warm)' }, { backgroundColor: 'transparent' }], { duration: 1400 })
  }
  onScroll()
}
function paint() {
  if (!content || !S.article || S.locked) return
  const snap = here()
  lastPaint = { snap, width: innerWidth }
  const indicator = $('#measure')
  indicator.style.transform = `scaleX(${snap.progress})`
  const p = $('#percentage')
  if (p) p.textContent = progressLabel(snap.progress)
  const key = current(titles, scrollY + atTop() + 2)?.dataset.block || 'top'
  if (active !== key) {
    $('#toc .reading-now')?.classList.remove('reading-now')
    const node = $(`#toc [data-at="${key}"]`)
    node?.classList.add('reading-now')
    if (node && node.parentElement.classList.contains('toc-links')) {
      const list = node.parentElement
      if (
        node.offsetTop < list.scrollTop ||
        node.offsetTop + node.offsetHeight > list.clientHeight + list.scrollTop
      )
        list.scrollTop = Math.max(0, node.offsetTop - list.clientHeight * 0.33)
    }
    active = key
  }
  const label = $('[data-act=finish] span', main)
  if (label) {
    const text = isDue(snap.page) ? '完成本次重读' : snap.progress === 1 ? '已读完' : '标为读完'
    if (label.textContent !== text) label.textContent = text
  }
}
function canWrite(explicit) {
  return (
    S.article &&
    content &&
    !S.locked &&
    S.cards.has(S.article.vault_path) &&
    (S.desk.preferences.history || (explicit && isDue(S.article.vault_path))) &&
    !S.desk.readOnly
  )
}
export function flush(closing = false, explicit = false) {
  clearTimeout(timer)
  if (!canWrite(explicit)) return lastWrite
  const snapshot = here()
  if (
    !explicit &&
    lastRecord &&
    lastRecord.page === snapshot.page &&
    lastRecord.anchor === snapshot.anchor &&
    Math.abs(lastRecord.progress - snapshot.progress) < 0.001 &&
    Math.abs(lastRecord.offset - snapshot.offset) < 0.01
  )
    return lastWrite
  if (!explicit && lastRecord == null && position(snapshot.page)?.progress === 1 && snapshot.progress === 0)
    return lastWrite
  lastRecord = snapshot
  const write = async () => {
    try {
      const result = await post('position', { ...snapshot, finish: explicit }, closing)
      if (result.stored && S.desk) {
        S.desk.history = [
          { ...snapshot, touched: result.touched },
          ...S.desk.history.filter((p) => p.page !== snapshot.page),
        ]
      }
      if (result.reviewed && isDue(snapshot.page)) saved(snapshot.page).due = null
      return result
    } catch (err) {
      if (lastRecord === snapshot) lastRecord = null
      problem(err)
    }
  }
  lastWrite = lastWrite.then(write)
  return lastWrite
}
function onScroll() {
  if (!tracking || !content) return
  if (!scrollFrame)
    scrollFrame = requestAnimationFrame(() => {
      scrollFrame = null
      paint()
    })
  clearTimeout(timer)
  timer = setTimeout(() => flush(), 480)
}
export function mount(params, restore) {
  content = $('#body-copy')
  indexBlocks(content)
  blocks = [...content.children]
  titles = blocks.filter((n) => n.dataset.section)
  markExcerpts()
  $('#toc').innerHTML = toc()
  $('#measure').hidden = false
  const resume = position(S.article.vault_path)
  if (restore) window.scrollTo(0, restore.scroll)
  else if (params.jot && history.state?.followed !== params.jot) {
    returnToQuote(params.jot)
    history.replaceState({ ...history.state, followed: params.jot }, '')
  } else if (params.at && (!resume || history.state?.followed !== params.at)) {
    jump(params.at)
    history.replaceState({ ...history.state, followed: params.at }, '')
  } else if (resume && resume.progress > 0 && resume.progress < 0.995) adjust(resume)
  else window.scrollTo(0, 0)
  const target = S.seek
  S.seek = null
  if (target) seek(target)
  tracking = true
  paint()
  timer = setTimeout(() => flush(), 1350)
}
export function leave() {
  const pending = flush()
  stopFinding()
  clearExcerpts()
  tracking = false
  clearTimeout(timer)
  cancelAnimationFrame(scrollFrame)
  scrollFrame = null
  active = ''
  lastRecord = null
  content = null
  selection = null
  blocks = []
  titles = []
  lastPaint = null
  S.focus = false
  finished = false
  $('#measure').hidden = true
  $('#selection').hidden = true
  document.body.classList.remove('focusing', 'comparing')
  return pending
}

function setFocus(value) {
  const old = here()
  if (value) panels.closePreview()
  S.focus = value
  document.body.classList.toggle('focusing', value)
  $('.read-bar').outerHTML = toolbar(S.article)
  adjust(old)
  paint()
  if (value) toast('专注阅读中，按 Esc 退出')
}
export function escape() {
  if (selection) {
    getSelection()?.removeAllRanges()
    return
  }
  if (stopFinding(true)) return
  if (panels.closePreview()) return
  if (S.focus) setFocus(false)
}
export function handle(btn) {
  const { act, at } = btn.dataset
  if (act === 'copy-selection') {
    const item = selection
    if (!item) return true
    const title = S.cards.get(item.source)?.title || item.source
    const txt =
      '> ' +
      item.quote.replaceAll('\n', '\n> ') +
      '\n\n来自 [[' +
      item.source.replace(/\.md$/, '') +
      '|' +
      title +
      ']]'
    navigator.clipboard
      .writeText(txt)
      .then(() => {
        toast('已复制')
        getSelection()?.removeAllRanges()
      })
      .catch(() => problem(Error('无法写入剪贴板，请按 ⌘C 复制。')))
    return true
  }
  if (!content && !(act.startsWith('find') && canFind())) return false
  switch (act) {
    case 'find':
      find()
      break
    case 'find-next':
      showMatch(findAt + 1)
      break
    case 'find-last':
      showMatch(findAt - 1)
      break
    case 'find-stop':
      stopFinding()
      break
    case 'jump':
      jump(at)
      break
    case 'focus':
      setFocus(!S.focus)
      break
    case 'finish': {
      finished = true
      btn.disabled = true
      paint()
      const page = S.article.vault_path
      flush(false, true).then((result) => {
        btn.disabled = false
        if (S.article?.vault_path !== page) return
        if (!result) {
          finished = false
          paint()
          return
        }
        if (result.reviewed) refresh()
        if (result.stored || result.reviewed)
          toast(result.reviewed ? '已完成重读' : '已标为读完', ...(personal ? ['#inbox', '回到今天'] : ['#home', '回到书桌']))
      })
      break
    }
    case 'toc':
      panels.outline($('.toc-links', main)?.outerHTML || '')
      break
    case 'sources':
      panels.outline(margins(S.article), '出处与关联')
      break
    default:
      return false
  }
  return true
}
export function picked() {
  return selection
}
function updateSelection() {
  const hud = $('#selection')
  const range = getSelection()
  if (!hud) return
  hud.hidden = true
  selection = null
  if (!range || range.isCollapsed || !range.rangeCount || composer.open || S.desk?.readOnly) return
  const first = range.getRangeAt(0)
  const root = first.startContainer.parentElement?.closest('.prose[data-source]')
  if (!root || !root.contains(first.endContainer)) return
  const source = root.dataset.source
  const quote = range.toString().trim()
  if (!S.cards.has(source) || !quote || quote.includes('〔私人资料〕')) return
  const anchor = first.startContainer.parentElement?.closest('[data-block]')?.dataset.block || ''
  selection = { source, anchor, quote }
  if (hud.parentElement !== (panel.open ? panel : document.body))
    (panel.open ? panel : document.body).append(hud)
  hud.innerHTML = `<button data-act="quote">${icon('capture', 15)} 摘录</button><button data-act="copy-selection">${icon('copy', 15)} 带出处复制</button>`
  positionSelection()
}
let selectionFrame
function positionSelection() {
  selectionFrame = null
  const range = getSelection(),
    hud = $('#selection')
  if (!selection || !range?.rangeCount || range.isCollapsed || composer.open) return
  const box = range.getRangeAt(0).getBoundingClientRect()
  if (box.bottom < 0 || box.top > innerHeight) {
    hud.hidden = true
    return
  }
  hud.hidden = false
  if (matchMedia('(pointer:coarse),(max-width:760px)').matches) {
    hud.style.removeProperty('top')
    hud.style.removeProperty('left')
    return
  }
  hud.style.left = `${Math.max(9, Math.min(innerWidth - hud.offsetWidth - 9, (box.left + box.right - hud.offsetWidth) / 2))}px`
  hud.style.top = `${Math.max(10, box.top < 90 ? Math.min(innerHeight - hud.offsetHeight - 16, box.bottom + 10) : box.top - hud.offsetHeight - 10)}px`
}
export function setup(integration) {
  panels = integration.panels
  window.addEventListener('scroll', onScroll, { passive: true })
  window.addEventListener(
    'resize',
    () => {
      if (lastPaint && tracking && lastPaint.width !== innerWidth && !S.locked) adjust(lastPaint.snap)
      onScroll()
    },
    { passive: true }
  )
  document.addEventListener('selectionchange', updateSelection)
  document.addEventListener('pointerdown', (e) => {
    if (selection && e.target.closest('#selection,[data-act=compose],[data-act=annotate]')) e.preventDefault()
  })
  const reposition = () => {
    if (selection && !selectionFrame) selectionFrame = requestAnimationFrame(positionSelection)
  }
  document.addEventListener('scroll', reposition, { capture: true, passive: true })
  window.addEventListener('resize', reposition)
  main.addEventListener('click', (e) => {
    const link = e.target.closest('#body-copy a')
    if (!link || e.metaKey || e.ctrlKey || !link.hash.startsWith('#note?') || link.origin !== location.origin)
      return
    const page = new URLSearchParams(link.hash.split('?')[1]).get('p')
    if (page && S.cards.has(page)) {
      e.preventDefault()
      panels.openPreview(page)
    }
  })
}

// In-document search lives entirely in the current tab. No selections or queries are uploaded.
let findHits = [],
  findAt = -1,
  findStart = null
function unmark() {
  for (const m of findHits) {
    const parent = m.parentNode
    m.replaceWith(document.createTextNode(m.textContent))
    parent.normalize()
  }
  findHits = []
  findAt = -1
}
function stopFinding(restore = false) {
  const box = $('#inside-search')
  if (!box) return false
  unmark()
  markExcerpts()
  box.remove()
  if (restore && findStart != null) window.scrollTo(0, findStart)
  findStart = null
  return true
}
function showMatch(index) {
  const count = findHits.length
  const output = $('#find-count')
  if (!output) return
  if (!count) {
    output.textContent = '0 / 0'
    return
  }
  findHits[findAt]?.classList.remove('current')
  findAt = (index + count) % count
  const el = findHits[findAt]
  const answer = el.closest('.answer')
  if (answer) answer.open = true
  el.classList.add('current')
  output.textContent = `${findAt + 1} / ${count}${count === 1000 ? '+' : ''}`
  const top = nodeTop(el)
  const section = current(titles, top + 2)
  const offset = Math.max(atTop() + 60, innerHeight * 0.31)
  const nearStart = section && top - nodeTop(section) < offset - atTop() + 60
  window.scrollTo(0, Math.max(0, nearStart ? nodeTop(section) - atTop() : top - offset))
}
// A report is searchable in place, but never becomes an indexed article or a reading record.
const findRoot = () => content || $('.dispatch-article .dispatch-copy, .answer-view')
export const canFind = () => !!findRoot()
function matchText(value) {
  unmark()
  clearExcerpts()
  const word = value.trim()
  if (word) {
    const pattern = new RegExp(word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'ig')
    const it = document.createTreeWalker(findRoot(), NodeFilter.SHOW_TEXT)
    const nodes = []
    while (it.nextNode()) {
      if (content || it.currentNode.parentElement.closest('.dispatch-copy')) nodes.push(it.currentNode)
    }
    for (const node of nodes) {
      if (findHits.length >= 1000) break
      const text = node.nodeValue
      let start = 0
      const frag = document.createDocumentFragment()
      for (const m of text.matchAll(pattern)) {
        if (findHits.length >= 1000) break
        frag.append(text.slice(start, m.index))
        const item = document.createElement('mark')
        item.textContent = m[0]
        findHits.push(item)
        frag.append(item)
        start = m.index + m[0].length
      }
      if (start) {
        frag.append(text.slice(start))
        node.replaceWith(frag)
      }
    }
  }
  showMatch(0)
  if (!findHits.length) markExcerpts()
}
export function find(value = '', quiet = false) {
  if (!canFind()) return
  const term = unquote(value)
  const tools = $('#read-tools') || $('.dispatch')
  let pop = $('#inside-search')
  if (!pop) {
    findStart = scrollY
    pop = document.createElement('div')
    pop.id = 'inside-search'
    pop.setAttribute('role', 'search')
    pop.innerHTML = `<input aria-label="页内查找" maxlength="400" placeholder="页内查找…">
      <output id="find-count">0 / 0</output>${action('find-last', '上一个', 'up', '', 16)}${action('find-next', '下一个', 'down', '', 16)}${action('find-stop', '关闭查找', 'close', '', 16)}`
    tools.append(pop)
    pop.oninput = (e) => {
      if (!e.isComposing) matchText(e.target.value)
    }
    pop.oncompositionend = (e) => matchText(e.target.value)
    pop.onkeydown = (e) => {
      if (e.key === 'Enter' && !e.isComposing && e.target.tagName === 'INPUT') {
        e.preventDefault()
        showMatch(findAt + (e.shiftKey ? -1 : 1))
      }
    }
  }
  const input = $('input', pop)
  if (term) {
    input.value = term
    matchText(term)
    if (!findHits.length && quiet) {
      stopFinding()
      return
    }
  }
  if (!quiet) {
    input.focus({ preventScroll: true })
    input.select()
  }
}

export function seek({ page, q, snippet }) {
  if (!content || page !== S.article?.vault_path || !q) return
  find(q, true)
  if (findHits.length) return
  // Natural-language queries are rarely present verbatim. Only jump to a passage
  // when an actual fragment of the returned excerpt occurs in the article.
  const block = matchPassage(content, snippet)
  if (block) jump(block.dataset.block)
}
export function matchPassage(root, snippet = '') {
  const norm = (s) =>
    s
      .normalize('NFKC')
      .toLowerCase()
      .replace(/[\s·…]+/g, '')
  const line = norm(snippet).replace(/^\.+|\.+$/g, '')
  if (line.length < 5) return
  const fragments = [line.slice(0, 22), line.slice(23, 45), line.slice(-20)].filter((s) => s.length >= 5)
  return [...root.children].find((b) => {
    const text = norm(b.textContent)
    return fragments.some((s) => text.includes(s)) || (text.length >= 13 && line.includes(text))
  })
}
