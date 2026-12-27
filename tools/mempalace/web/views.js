import {
  S,
  h,
  api,
  icon,
  art,
  action,
  pageLink,
  linkFor,
  route,
  obsidian,
  roles,
  label,
  fmt,
  when,
  short,
  zhDate,
  counter,
  clip,
  unique,
  savedPages,
  saved,
  position,
  progressLabel,
  dueNow,
  openTasks,
  projectName,
  projectStep,
  projectArt,
  relatedNotes,
  dateOffset,
  dayDiff,
  option,
  empty,
  heading,
  go,
  preview,
  saveButton,
  stem,
  tabs,
  unquote,
} from './ui.js'
import { storyTarget, followButton, watchList, watchRail } from './following.js'

const up = `<a class="go quiet up-link" href="#library">${icon('left', 15)}资料库</a>`
const dayStamp = (day) => `<time datetime="${h(day)}">${fmt(day)}</time>`
const byType = (role) => S.items.filter((i) => i.role === role)
const priority = (item) => S.home.events.find((e) => e.project === item.project)?.day || ''
const byDate = (a, b) => (b.date || '').localeCompare(a.date || '')
export function concise(item) {
  let s = (item.snippet || item.summary || '').replace(/^\s*AI HOT (?:每日日报|每日早报|日报)[｜ ·\d-]+/, '')
  if (s.startsWith(item.title)) s = s.slice(item.title.length).trim()
  if (item.role === 'daily' && (!item.matched_via || item.matched_via.includes('archive-date'))) {
    s = s.replace(/([。！？])\s+1[.、]\s+.*$/, '$1')
  }
  return s.replace(/^据 AI HOT 本期日报，/, '')
}

function covers() {
  const backlog = savedPages(dueNow())
  // Opening a page for a moment is not the same as having started to read it.
  const unfinished = savedPages(S.desk.history.filter((i) => i.progress >= 0.03 && i.progress < 0.995))
  const curated = S.home.shelves.flatMap((group) => group.entries.map((e) => S.cards.get(e.page)))
  const archive = unique([...curated, ...byType('knowledge')]).filter(
    (i) =>
      i.role === 'knowledge' &&
      !['archived', 'superseded'].includes(i.status) &&
      !/-(dashboard|wake-up|spec)\.md$/.test(i.vault_path)
  )
  const offset = Math.abs(Math.floor(Date.parse(S.home.today) / 86400000)) % (archive.length || 1)
  const first = S.home.reviews[0]
  const recent = first && dayDiff(first.date) < 10 && !position(first.vault_path)
  const rotated = [...archive.slice(offset), ...archive.slice(0, offset)]
  return unique([
    unfinished[0],
    backlog[0],
    recent ? first : null,
    rotated[0],
    ...unfinished.slice(1, 4),
    ...backlog.slice(1, 3),
    ...S.home.decisions,
    first,
    S.home.latest[0],
    ...rotated.slice(1, 3),
    ...S.home.projects,
  ]).slice(0, 9)
}

export function cover() {
  const list = covers()
  const count = list.length
  if (!count) return `<section class="cover"><h1>第二大脑</h1>${empty('还没有笔记。')}</section>`
  S.cover = ((S.cover % count) + count) % count
  const item = list[S.cover]
  const path = item.vault_path,
    read = position(path),
    due = dueNow().find((b) => b.page === path)
  const resume = read && read.progress < 0.995
  const section = resume
    ? '继续读'
    : due
      ? '到期重读'
      : item.role === 'review'
        ? '复盘'
        : item.role === 'decision'
          ? '旧决定'
          : '推荐重读'
  const issue = item.role === 'daily' && /^AI HOT/.test(item.title)
  const chapter = issue && resume && read.label?.match(/^\d+[.、)．]\s*(.+)$/)?.[1]
  const title = clip(chapter || (issue ? '每日阅读' : item.title), 50)
  const pieces = title.match(/^(.{6,16}?[，、：])(.{5,16})$/u)
  const size = title.replace(/[a-z0-9 ,.-]/gi, 'x').replace(/xx/g, 'x').length
  const lead = issue
    ? chapter
      ? '每日阅读 · ' + fmt(item.date)
      : fmt(item.date) + ' · ' + (read?.label || concise(item))
    : resume && read.label
      ? read.label
      : concise(item)
  const dt = new Date(S.home.today + 'T12:00:00')
  return `<section class="cover" aria-label="推荐阅读">
    <div class="landscape" aria-hidden="true"></div>
    <div class="cover-copy">
      <div class="dateline"><b>${h(section)}</b><i></i>${dt.getMonth() + 1} 月 ${dt.getDate()} 日<span>${dt.toLocaleDateString('zh-CN', { weekday: 'long' })}</span></div>
      <h1 data-length="${size > 26 ? 'long' : size > 18 ? 'mid' : 'short'}"><a href="${pageLink(path)}">${pieces ? h(pieces[1]) + '<span>' + h(pieces[2]) + '</span>' : h(title)}</a></h1>
      <p>${resume ? `<strong>${progressLabel(read.progress)}</strong>` : ''}${h(clip(lead, 80))}</p>
      <div class="cover-actions">
        <a class="primary" href="${pageLink(path)}">${resume ? '接着读' : due ? '重读' : '开始读'} ${icon('arrow', 17)}</a>
        ${saveButton(path)}
        ${count > 1 ? `<button class="text-btn quiet" data-act="rotate">${icon('shuffle', 16)}换一篇</button>` : ''}
      </div>
    </div>
  </section>`
}
function projectRow(item) {
  const event = priority(item),
    { active, completed, state, text } = projectStep(item)
  const image = projectArt(item.project)
  const control = active
    ? action('done', '标为完成', 'check', 'small-btn active-task', 16, `data-id="${active.id}"`)
    : action(
        'make-task',
        completed ? '记下一步' : '加入待办',
        'task',
        'small-btn',
        18,
        `data-page="${h(item.vault_path)}" ${completed ? 'data-next' : ''}`
      )
  return `<div class="project-row">
    <a class="project-link" href="${pageLink(item.vault_path)}">
      ${art(image, 82)}
      <div><div class="project-name"><h3>${h(item.title)}</h3>
        ${event ? `<time title="最近更新 ${fmt(event)}">${short(event)}</time>` : ''}</div>
        <p>${active || completed ? `<span class="small-label">${state}</span>` : ''}${h(text)}</p></div>
    </a>
    ${S.desk.readOnly ? '' : control}
  </div>`
}
function latest() {
  const issue = S.home.latest[0]
  if (!issue) return empty('还没有 每日阅读。')
  const leads = S.home.headlines.map((l, i) => {
    const hit = S.desk.digest?.find((row) => row.page === issue.vault_path && row.title === l.title)
    const topic = hit ? `<small title="${h(hit.terms.join(' · '))}">关注</small>` : ''
    return `<a ${storyTarget(l, issue.vault_path)}><em>${counter(i + 1)}</em><span>${h(l.title)}${topic}</span></a>`
  })
  const older = S.home.latest
    .slice(1)
    .map(
      (it) =>
        `<a href="${pageLink(it.vault_path)}"><time>${short(it.date)}</time>${h(clip(concise(it), 37))}</a>`
    )
  return `<section class="daily-rail">
    ${heading('每日阅读', go('#review', '全部'))}
    <div class="issue-line"><a href="${pageLink(issue.vault_path)}"><i></i>每日阅读<span>${fmt(issue.date)}</span></a>${saveButton(issue.vault_path)}</div>
    <div class="issue-links">${(leads.length ? leads : older).slice(0, 3).join('')}</div>
    <a class="read-issue" href="${pageLink(issue.vault_path)}">看全文 ${icon('arrow', 16)}</a>
  </section>`
}
function attention() {
  const pending = openTasks(),
    due = dueNow()
  const last = S.desk.history[0]?.touched
  const missed =
    last && dayDiff(last) > 2 ? byType('daily').filter((i) => i.date > last.slice(0, 10)).length : 0
  if (!pending.length && !due.length && !missed) return ''
  return `<section class="attention" aria-label="今天可以处理">
    ${pending.length ? `<a href="${h(route('notes', { kind: '待办', done: 'no' }))}">${icon('check', 16)}${pending.length} 项待办<span>${h(clip(pending[0].text, 36))}</span>${icon('right', 14)}</a>` : ''}
    ${due.length ? `<a href="#library?role=due">${icon('clock', 16)}${due.length} 篇到期重读${icon('right', 14)}</a>` : ''}
    ${missed ? `<a href="#review?days=30">${icon('daily', 16)}有 ${missed} 期新的每日阅读${icon('right', 14)}</a>` : ''}
  </section>`
}
export function decisions() {
  return `<section>${heading('做过的决定', go(route('timeline', { kind: '决定' }), '全部'))}
    ${
      S.home.decisions
        .slice(0, 3)
        .map(
          (i) => `<div class="decision-line">
    <a href="${pageLink(i.vault_path)}"><time>${fmt(i.date)}</time><span>${h(i.title)}</span></a>
    ${!S.desk.readOnly ? `<button class="text-btn" data-act="correct" data-page="${h(i.vault_path)}">更新看法</button>` : ''}</div>`
        )
        .join('') || empty('还没有记录过决定。')
    }
    </section>`
}
// Revisit one of the reader's own passages. A quote shared by several notes
// appears once, with the latest comment. No recommendations leave the device.
export function commonplace(offset = 0) {
  const seen = new Map()
  for (const n of S.desk.notes) {
    if (!n.quote || !S.cards.has(n.source)) continue
    const key = n.source + '\n' + n.quote
    if (!seen.has(key)) seen.set(key, n)
  }
  const count = seen.size
  if (!count) return ''
  const day = Math.floor(Date.parse(S.home.today) / 86400000)
  const note = [...seen.values()][(day + offset) % count]
  const title = S.cards.get(note.source).title
  const change =
    count > 1
      ? `<button type="button" class="quiet text-btn" data-act="revisit" data-offset="${(offset + 1) % count}">${icon('shuffle', 15)} 换一条</button>`
      : ''
  return `${heading('旧摘录', change)}
    <a class="excerpt-page" href="${h(route('note', { p: note.source, jot: note.id }))}" title="回到原句">
      <blockquote>${h(clip(note.quote, 112))}</blockquote>
      <span>${h(clip(title, 42))} ${icon('arrow', 15)}</span>
    </a>
    <div class="excerpt-date"><time>${fmt(note.created)}</time>
      ${go(route('notes', { id: note.id }), note.text ? '看想法' : '看手记')}</div>`
}

function rhythm(end = S.home.today, days = 30) {
  const daily = byType('daily')
  const bars = Array.from({ length: days }, (_, n) => {
    const day = dateOffset(n + 1 - days, end)
    const issue = daily.find((i) => i.date === day)
    const notes = S.desk.notes.filter((n) => n.created.startsWith(day))
    const events = S.home.events.filter((e) => e.known === day)
    const count = Number(!!issue) + events.length + notes.length
    const detail = [
      issue ? '1 期 每日阅读' : '',
      events.length ? events.length + ' 条记录' : '',
      notes.length ? notes.length + ' 条手记' : '',
    ]
      .filter(Boolean)
      .join(' · ')
    const tip = fmt(day) + ' · ' + (detail || '无记录')
    const link = route('timeline', { as_of: day, day: 1 })
    return `<a href="${h(link)}" data-n="${Math.min(3, count)}" data-tip="${h(short(day) + ' · ' + (detail || '无记录'))}" aria-label="${h(tip)}"><i></i></a>`
  })
  return `<div class="rhythm" aria-label="按日期打开记录">
    <div>${bars.join('')}</div><div class="axis"><time>${short(dateOffset(1 - days, end))}</time>
    <span>点选查看当天</span><time>${short(end)}</time></div></div>`
}
export function home() {
  const projects = S.home.projects.slice().sort((a, b) => priority(b).localeCompare(priority(a)))
  return `<div class="front"><div id="cover">${cover()}</div>${attention()}
    <div class="spread">
      <div class="column">
        <section>${heading('项目', go('#library?role=project', '全部'), counter(projects.length))}
          <div class="projects">${projects.slice(0, 4).map(projectRow).join('') || empty('还没有项目。')}</div>
        </section>
        ${decisions()}
      </div>
      <div class="column"><div>${latest()}</div>
        ${watchRail()}
        <section>${heading('近 30 天', go('#timeline', '时间线'))}${rhythm()}</section>
        ${S.desk.notes.some((n) => n.quote && S.cards.has(n.source)) ? `<section id="revisit">${commonplace()}</section>` : ''}
      </div>
    </div>
  </div>`
}

export function entry(item, q = '', detail = '') {
  const path = item.vault_path,
    read = position(path),
    mark = saved(path)
  const meta = [
    label(item),
    fmt(item.date),
    item.private ? '私人' : '',
    item.partial ? '部分相关' : '',
    item.missing_terms?.length ? '未提及 ' + item.missing_terms.slice(0, 3).join('、') : '',
    item.status === 'archived' ? '已归档' : '',
    mark?.due ? '重读 ' + fmt(mark.due) : '',
  ].filter(Boolean)
  return `<div class="entry">
    <a href="${pageLink(path)}" data-seek="${item.matched_via?.includes('archive-date') ? '' : h(q)}" data-snippet="${h(item.snippet || '')}"><div class="meta">${meta.map((m) => `<span>${h(m)}</span>`).join('')}
      ${read ? `<span class="progress-info">${progressLabel(read.progress)}</span>` : ''}</div>
      <h3>${stem(item.title, q)}</h3><p class="clamp">${stem(detail || concise(item), q)}</p></a>
    <div class="actions">${action('preview', '预览', 'side', '', 17, `data-page="${h(path)}" data-match="${h(item.snippet || '')}"`)}${saveButton(path)}</div>
  </div>`
}
function pager(total, page, limit, href) {
  if (total <= limit) return ''
  return `<nav aria-label="页码" class="pager">${page > 1 ? go(href(page - 1), '上一页', 'left') : '<span></span>'}<span>${page} / ${Math.ceil(total / limit)}</span>${page * limit < total ? go(href(page + 1), '下一页', 'right') : '<span></span>'}</nav>`
}
const pageNo = (req, total, limit) =>
  Math.min(Math.max(Math.trunc(Number(req)) || 1, 1), Math.ceil(total / limit) || 1)
const byProgress = { saved: '收藏', due: '到期重读', history: '阅读记录' }
function librarySide(role) {
  const buckets = { saved: S.desk.saved.length, history: S.desk.history.length, due: dueNow().length }
  const row = (r, t, glyph, count) =>
    `<a href="${h(route('library', { role: r }))}" ${role === r ? 'aria-current="page"' : ''}>${icon(glyph, 17)}${h(t)}${count != null ? `<small>${count}</small>` : ''}</a>`
  const place = (view, t, glyph, count) =>
    `<a href="#${view}">${icon(glyph, 17)}${h(t)}${count != null ? `<small>${count}</small>` : ''}</a>`
  return `<aside class="shelf">
    <h1>资料库</h1>
    <nav aria-label="笔记分类">
      ${S.home.shelves.length ? row('guide', '专题书架', 'knowledge') : ''}
      ${row('', '全部笔记', 'library', S.items.length)}
      <hr>
      ${place('review', '每日阅读', 'daily', S.home.counts.daily)}
      ${place('timeline', '时间线', 'timeline')}
      ${place('notes', '手记', 'notes', S.desk.notes.length)}
      ${personal ? place('chats', '以前的结论', 'chats') : ''}
      ${Object.entries(byProgress)
        .filter(([r]) => r !== 'due' || buckets.due)
        .map(([r, t]) => row(r, t, { saved: 'bookmark', due: 'clock', history: 'review' }[r], buckets[r]))
        .join('')}
      <hr>
      ${Object.entries(roles)
        .filter(([r]) => S.home.counts[r] && !['daily', 'project'].includes(r))
        .map(([r, t]) => row(r, t, r, S.home.counts[r]))
        .join('')}
    </nav></aside>`
}

function shelfEntry(ref, idx, featured) {
  const item = S.cards.get(ref.page)
  if (!item) return ''
  const read = position(ref.page)
  const title = ref.title || item.title
  const description = ref.note || concise(item)
  return `<article>
    <a href="${pageLink(ref.page)}">
      ${featured ? `<em>${counter(idx + 1)}</em>` : ''}
      <div><h3>${h(title)}</h3>
      <p class="clamp">${read ? `<strong>${progressLabel(read.progress)}</strong>` : ''}${h(description)}</p></div>
    </a>${saveButton(ref.page)}
  </article>`
}
function guide() {
  const groups = S.home.shelves
  return `<div class="library layout">${librarySide('guide')}
    <div class="guide">
      <div class="shelf-intro">
        <div><h2>专题书架</h2>
        <button class="text-btn" data-act="search">${icon('search', 16)}搜全部 ${S.items.length} 篇笔记 <kbd>⌘ K</kbd></button></div>
        <svg class="art" viewBox="0 0 300 116" role="presentation" aria-hidden="true"><use href="/art.svg#shelf"/></svg>
      </div>
      ${groups
        .map((group, n) => {
          const featured = !n && group.entries.length <= 4
          return `<section class="reading-group ${featured ? 'featured' : ''}">
          ${heading(group.title, '', counter(group.entries.length))}
          <div>${group.entries.map((e, i) => shelfEntry(e, i, featured)).join('')}</div>
        </section>`
        })
        .join('')}
      <div class="guide-foot">${go(obsidian('wiki/index.md'), '在 Obsidian 打开目录', 'external')}
        ${go(route('library', { role: '' }), '全部笔记')}</div>
    </div></div>`
}
function queryBar(q, placeholder = '搜索') {
  return `<label class="filter-input">${icon('search', 17)}<input name="q" type="search" autocomplete="off" aria-label="${h(placeholder)}" placeholder="${h(placeholder)}" value="${h(q)}" maxlength="400"></label>`
}
export async function library(params, isSearch) {
  if (
    !isSearch &&
    !params.q &&
    (!Object.hasOwn(params, 'role') || params.role === 'guide') &&
    S.home.shelves.length
  )
    return guide()
  const { q = '', sort = '', role = '' } = params
  const title = byProgress[role] || roles[role] || '全部笔记'
  const custom = Object.hasOwn(byProgress, role)
  const response = isSearch && q ? await api('search', { q, role: custom ? '' : role }) : null
  let items =
    role === 'saved'
      ? savedPages(S.desk.saved)
      : role === 'due'
        ? savedPages(dueNow())
        : role === 'history'
          ? savedPages(S.desk.history)
          : role
            ? byType(role)
            : S.items.slice()
  if (response) {
    const allowed = new Set(items.map((c) => c.vault_path))
    items = response.results.filter((i) => allowed.has(i.vault_path))
  } else if (q.trim()) {
    const aliases = new Map(S.home.shelves.flatMap((group) => group.entries.map((e) => [e.page, e.title])))
    items = items.filter((c) =>
      [c.title, c.summary, c.vault_path, aliases.get(c.vault_path)]
        .join(' ')
        .toLowerCase()
        .includes(unquote(q).toLowerCase())
    )
  }
  if (sort === 'name') items.sort((a, b) => a.title.localeCompare(b.title, 'zh-CN'))
  if (sort === 'date') items.sort(byDate)
  if (sort === 'oldest') items.sort((a, b) => byDate(b, a))
  const limit = 16,
    page = pageNo(params.page, items.length, limit)
  const view = isSearch ? 'search' : 'library'
  const link = (n) => route(view, { q, sort, role, page: n })
  const reset = isSearch || q ? go(route('library', { role }), '清除搜索') : ''
  const blank = {
    history: '读过的笔记会记在这里。',
    saved: '点书签就能收藏笔记。',
    due: '没有到期的重读。阅读页可以安排重读日期。',
  }[role]
  return `<div class="library layout">${librarySide(role)}
    <section class="flow-list">
      ${heading(isSearch ? '搜索结果' : title, reset, items.length)}
      <form class="filters" data-view="${view}" role="search">
        <input type="hidden" name="role" value="${h(role)}">
        ${queryBar(q, isSearch ? '搜全文…' : '筛标题和摘要…')}
        <select name="sort" aria-label="排序">${option('', response?.window ? '按日期' : isSearch ? '按相关度' : custom ? '按保存顺序' : '最近更新', sort)}
         ${option('name', '按标题', sort)}${option('oldest', '最早在前', sort)}${custom || isSearch ? option('date', '最新在前', sort) : ''}</select>
        <button type="submit" class="secondary">${isSearch ? '搜索' : '筛选'}</button>
      </form>
      ${response?.notice ? `<p class="notice">${h(response.notice)}</p>` : ''}
      ${response?.window ? `<p class="hint">按日期筛选，最多显示 40 条。${response.window.role === 'daily' ? go('#review', '看 每日阅读') : ''}</p>` : isSearch ? `<p class="hint">最多显示 40 条。${go(route('library', { role, q }), '只筛标题和摘要')}</p>` : q && !custom ? `<p class="hint">${go(route('search', { role, q }), '搜全文')}</p>` : ''}
      <div class="entries">${
        items
          .slice((page - 1) * limit, page * limit)
          .map((i) => {
            const recent = position(i.vault_path)
            return entry(
              i,
              q,
              role === 'history' && recent ? when(recent.touched) + ' · ' + (recent.label || '开头') : ''
            )
          })
          .join('') ||
        empty(
          q ? '没找到相关笔记。' : blank || '还没有笔记。',
          q ? reset : go('#library', '浏览全部笔记')
        )
      }</div>
      ${pager(items.length, page, limit, link)}
    </section></div>`
}

const kindIcons = { 想法: 'edit', 修正: 'decision', 待办: 'check', 问题: 'info', 摘录: 'quote' }
export function noteCard(n, compact = false) {
  const item = S.cards.get(n.source)
  const url = item ? (n.quote ? route('note', { p: n.source, jot: n.id }) : linkFor(n.source, n.anchor)) : ''
  const context = [
    n.kind,
    n.project ? projectName(n.project) : '',
    when(n.created) + ' ' + n.created.slice(11, 16),
  ].filter(Boolean)
  const toggler = action(
    'done',
    n.done ? '移回待处理' : n.kind === '待办' ? '标为完成' : '标为已处理',
    'check',
    n.done ? 'checked' : '',
    15,
    `aria-pressed="${n.done}" data-id="${n.id}"`
  )
  return `<article class="jot ${n.done ? 'done' : ''}" id="j${h(n.id)}">
    <div class="meta">${icon(kindIcons[n.kind], 15)}
      ${context.map((c) => `<span>${h(c)}</span>`).join('')}
      ${n.done ? `<span>${n.kind === '待办' ? '已完成' : '已处理'}</span>` : ''}
      ${S.desk.readOnly ? '' : toggler}
    </div>
    ${n.quote ? `<blockquote>${h(compact ? clip(n.quote, 90) : n.quote)}</blockquote>` : ''}
    ${n.text ? `<p>${h(compact ? clip(n.text, 120) : n.text)}</p>` : ''}
    <div class="refs">${url ? go(url, n.quote ? '回到原句 · ' + item.title : item.title, n.quote ? 'quote' : 'link') : ''}
    ${
      compact
        ? go(route('notes', { id: n.id }), '详情')
        : `<div class="actions">
      ${n.revision && !S.desk.readOnly ? `<button class="text-btn" type="button" data-act="edit-note" data-id="${n.id}">${icon('edit', 15)}编辑</button>` : ''}
      ${go(obsidian(n.path), '在 Obsidian 打开', 'external')}</div>`
    }</div>
  </article>`
}
export function notes(params) {
  const { kind = '', q = '', project = '', done = '', id = '', source = '' } = params
  const { notes, unavailable } = S.desk
  const origin = S.cards.get(source)
  const scoped = source ? (origin ? relatedNotes(origin) : []) : notes
  const allNotes = scoped
    .filter((n) => !project || n.project === project)
    .filter((n) => done === '' || n.done === (done === 'yes'))
  const kinds = ['', '待办', '想法', '问题', '摘录', '修正']
  const filters = kinds.map((k) => [k, (k || '全部') + ' ' + allNotes.filter((n) => !k || k === n.kind).length])
  const list = allNotes.filter(
    (n) =>
      (!id || n.id === id) &&
      (!kind || n.kind === kind) &&
      [n.quote, n.text, S.cards.get(n.source)?.title, n.kind, n.project ? projectName(n.project) : '']
        .join(' ')
        .toLowerCase()
        .includes(unquote(q).toLowerCase())
  )
  const limit = 18,
    page = pageNo(params.page, list.length, limit)
  const link = (n) => route('notes', { kind, q, project, done, source, page: n })
  const clear = id || q || project || done || source ? go('#notes', '清除筛选') : ''
  return `<div class="browse">
    ${up}<div class="page-heading"><h1>手记</h1><div class="actions">${clear}${!S.desk.readOnly ? `<button class="secondary" data-act="new-draft">${icon('plus', 16)}记一条</button>` : ''}</div></div>
    <p class="intro">${origin ? `关联 ${go(pageLink(source), origin.title, 'link')} · ${scoped.length} 条` : notes.length ? `共 ${notes.length} 条${openTasks().length ? ` · ${openTasks().length} 项待办` : ''}` : S.desk.readOnly ? '当前为只读模式。' : '选中文字可摘录，按 N 随时记一条。'}</p>
    ${unavailable ? `<p class="notice">有 ${unavailable} 条手记的原文件读不到，可在 inbox/markdown 查看。</p>` : ''}
    ${tabs('notes', filters, { kind, q, project, done, source }, 'kind')}
    <form class="filters" data-view="notes" role="search">
      <input type="hidden" name="source" value="${h(source)}">
      <input type="hidden" name="kind" value="${h(kind)}">
      ${queryBar(q, '搜手记…')}
      <select name="project" aria-label="按项目筛选">${option('', '全部项目', project)}
        ${S.home.projects.map((p) => option(p.project, p.title, project)).join('')}</select>
      <select name="done" aria-label="按进度筛选">${option('', '全部状态', done)}${option('no', '待处理', done)}${option('yes', '已处理', done)}</select>
      <button type="submit" class="secondary">筛选</button>
    </form>
    <div class="notes-list">${
      list
        .slice((page - 1) * limit, page * limit)
        .map((n) => noteCard(n))
        .join('') ||
      empty(
        notes.length ? '没有符合条件的手记。' : '还没有手记，按 N 记第一条。',
        notes.length ? go('#notes', '查看全部') : go('#library', '去资料库看看')
      )
    }</div>
    ${pager(list.length, page, limit, link)}
    <p class="hint">手记存在 inbox/markdown，勾选不会改写原 Markdown 文件。</p></div>`
}
function dateInput(name, value) {
  return `<label class="date">截至<input type="date" aria-label="截止日期" name="${name}" value="${h(value || S.home.today)}" max="${S.home.today}" min="2000-01-01" required></label>`
}
export function eventList(events, projectPage = false) {
  if (!events.length) return empty('这段时间没有记录。')
  return `<div class="events">${events
    .map(
      (evt) => `<article class="event">
    ${dayStamp(evt.day)}
    <div class="trail">
      <div class="meta"><strong>${h(evt.kind)}</strong>${projectPage ? '' : `<span>${h(projectName(evt.project))}</span>`}
      ${evt.private ? icon('lock', 14) : ''}${evt.known !== evt.day ? `<span>${fmt(evt.known)} 记录</span>` : ''}</div>
      <p>${h(evt.summary)}</p>
      <div class="refs">${evt.evidence ? preview(evt.evidence.split('#')[0], evt.kind === '日记' ? '查看日记' : '查看来源') : '<span>私人记录</span>'}
      ${(!projectPage || evt.path.includes('decisions/')) && evt.path !== evt.evidence ? go(pageLink(evt.path), '相关笔记') : ''}</div>
    </div></article>`
    )
    .join('')}</div>`
}
export async function timeline(params) {
  const { project = '', kind = '', as_of = '', since = '', day = '' } = params
  const response = await api('timeline', { project, kind, as_of, since: day ? '' : since })
  const end = response.as_of
  const kinds = [
    ...new Set([
      ...S.home.events.map((e) => e.kind),
      '决定',
      '项目',
      '复核',
      '计划',
      '判断',
      '实验',
      '观察',
      '修正',
    ]),
  ]
  const projects = S.home.projects.map((i) => [i.project, i.title])
  if (S.home.private) projects.push(['diary', '私人日记'])
  const select = (key, selected, name, options) =>
    `<select aria-label="${name}" name="${key}">${option('', name, '')}${options.map(([v, t]) => option(v, t, selected)).join('')}</select>`
  const events = response.events.filter((e) => !day || e.known === end)
  const issue = day && !project && !kind ? byType('daily').find((i) => i.date === end) : null
  const jots =
    day && !kind
      ? S.desk.notes.filter((n) => n.created.startsWith(end) && (!project || n.project === project))
      : []
  return `<div class="browse timeline">${up}<div class="page-heading"><h1>时间线</h1>
    ${tabs(
      'timeline',
      [
        ['', '截至当天'],
        ['1', '只看当天'],
      ],
      { day, project, kind, as_of: end },
      'day'
    )}</div>
    <form class="filters" data-view="timeline">
      <input type="hidden" name="day" value="${h(day)}">
      ${dateInput('as_of', end)}
      ${select('project', project, '全部项目', projects)}${select(
        'kind',
        kind,
        '全部类型',
        kinds.map((k) => [k, k])
      )}
      ${since && !day ? `<input name="since" aria-label="起始日期" type="date" value="${h(since)}">` : ''}
      <a class="reset" href="#timeline">重置</a>
    </form>
    ${
      day
        ? `<div class="day-picker">
      ${end > '2000-01-01' ? go(route('timeline', { day: 1, as_of: dateOffset(-1, end), project, kind }), '前一天', 'left') : '<span></span>'}
      <h2>${h(zhDate(end, true))}</h2>
      ${end < S.home.today ? go(route('timeline', { day: 1, as_of: dateOffset(1, end), project, kind }), '后一天', 'right') : '<span></span>'}
    </div>`
        : ''
    }
    ${issue ? entry(issue) : ''}
    ${jots.map((n) => noteCard(n, true)).join('')}
    ${events.length || (!issue && !jots.length) ? eventList(events) : ''}
    ${response.events.length >= 500 ? '<p class="hint">最多显示 500 条，可缩短时间范围。</p>' : ''}
    </div>`
}

function issueCalendar(r, days) {
  const week = days === 7
  const brief = new Map(r.briefs.map((i) => [i.date, i]))
  const labels = '日一二三四五六'
  const cells = Array.from({ length: days }, (_, n) => {
    const day = dateOffset(n, r.since),
      b = brief.get(day),
      read = position(b?.vault_path)
    const weekday = labels[new Date(day + 'T12:00:00').getDay()]
    const percent = !read ? 0 : read.progress >= 0.995 ? 100 : Math.max(1, Math.round(read.progress * 100))
    const status = !b ? '无记录' : b.unverified ? '缺来源' : !read ? '未读' : progressLabel(read.progress)
    const tip = zhDate(day) + ' · ' + status
    const tag = b ? 'a' : 'span'
    const href = b ? `href="${pageLink(b.vault_path)}"` : ''
    return `<${tag} ${href} title="${h(tip)}" aria-label="${h(tip)}" class="${!b ? 'gap' : b.unverified ? 'needs-source' : percent === 100 ? 'was-read' : read ? 'in-progress' : 'available'}">
      ${week ? `<small>${weekday}</small>` : ''}<time datetime="${day}">${day.slice(-2)}</time>
      ${week ? `<span>${!b ? '—' : b.unverified ? '缺源' : percent === 100 ? icon('check', 14) : !read ? '未读' : progressLabel(read.progress)}</span>` : ''}
    </${tag}>`
  })
  const totalRead = r.briefs.filter((b) => position(b.vault_path)?.progress >= 0.995).length
  const next = dateOffset(days, r.end)
  const range = (end, label, arrow) => go(route('review', { days, end }), label, arrow)
  return `<div class="issue-calendar ${week ? 'week' : 'month'}">${cells.join('')}</div>
    <nav class="period-nav" aria-label="切换日报时间段">
      ${r.since > '2000-01-01' ? range(dateOffset(-1, r.since), '前 ' + days + ' 天', 'left') : '<span></span>'}
      <span>${S.desk.preferences.history ? '读完 ' + totalRead + ' 期' : '点日期阅读'}</span>
      ${r.end < S.home.today ? range(next < S.home.today ? next : S.home.today, next < S.home.today ? '后 ' + days + ' 天' : '回到今天', 'right') : '<span></span>'}
    </nav>`
}
export async function review(params) {
  const days = params.days === '30' ? '30' : '7'
  const r = await api('review', { days, end: params.end })
  const briefs = r.briefs.map((b) => S.cards.get(b.vault_path) || b)
  return `<div class="browse review">
    ${up}<div class="page-heading"><h1>每日阅读</h1>${go('#library?role=daily', '全部 ' + (S.home.counts.daily || 0) + ' 期')}</div>
    <form class="filters spaced" data-view="review">
      ${tabs(
        'review',
        [
          ['7', '近 7 天'],
          ['30', '近 30 天'],
        ],
        { days, end: r.end },
        'days'
      )}
      <input type="hidden" name="days" value="${days}">${dateInput('end', r.end)}
    </form>
    <section class="period">
      <div class="period-copy">
        <span>${fmt(r.since)} — ${fmt(r.end)}</span>
        <strong>${r.issues}<span> / ${days} 期</span></strong>
        <span>上个周期 ${r.previous_issues} 期</span>
        ${briefs.length ? go(pageLink(briefs[0].vault_path), '看最新一期（' + short(briefs[0].date) + '）') : ''}
      </div>
      <div>${issueCalendar(r, Number(days))}</div>
      ${r.missing.length ? `<p class="hint">缺期：${r.missing.map(short).join('、')}</p>` : ''}
      ${r.unverified.length ? `<p class="notice">缺少来源（不计入统计）：${r.unverified.map(fmt).join('、')}</p>` : ''}
    </section>
    ${watchList(r)}
    ${heading('近期高频主题', S.desk.preferences.following?.length ? '' : followButton())}
    <p class="hint">按日报正文里的关键词分组，同一主题每期只算一次。</p>
    <div class="themes">${
      r.themes
        .map(
          (topic, n) => `<details ${n === 0 ? 'open' : ''}>
      <summary><h3>${h(topic.title)}</h3>
      <meter aria-label="本期覆盖" min="0" max="${r.eligible || 1}" value="${topic.count}"></meter>
      <span>${topic.count} / ${r.eligible} 期</span><span>上期 ${topic.previous} / ${r.previous_eligible}</span>${icon('down', 16)}</summary>
      <div class="inset">
        <div class="question">${h(topic.question)} ${topic.topic ? go(pageLink(topic.topic), '当前判断') : ''}</div>
        ${topic.evidence
          .map(
            (
              row
            ) => `<button class="excerpt" data-act="preview" data-page="${h(row.vault_path)}" data-match="${h(row.excerpt)}">
          <time>${short(row.date)}</time><span>${h(row.excerpt)}</span>${icon('side', 15)}</button>`
          )
          .join('')}
      </div>
    </details>`
        )
        .join('') || empty('这段时间没有整理出高频主题。')
    }</div>
    <section>${heading('按期看')}<div class="entries">${briefs.map((b) => entry(b)).join('') || empty('这段时间没有 每日阅读。')}</div></section></div>`
}
