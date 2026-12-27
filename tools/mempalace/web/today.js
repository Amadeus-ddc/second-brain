import {
  $,
  all,
  S,
  api,
  h,
  main,
  icon,
  art,
  route,
  pageLink,
  short,
  when,
  dateOffset,
  clip,
  post,
  personal,
  host,
  panel,
  composer,
  projectArt,
  projectStep,
  toast,
  problem,
  openTasks,
  dueNow,
  noteText,
} from './ui.js'
import { leads, priorityGroups } from './reading.js'
import { handOver } from './talk.js'

export const names = { mail: '邮件', groups: '微信群', canvas: '课程', official: '公众号', ai: '每日阅读', week: '周报' }
let issue = null
export const sourceLink = (key, day, extra = {}) =>
  h(route('inbox', { ...(day && day !== issue?.today ? { day } : {}), source: key, ...extra }))
// Where something was said: a day's report, or a conversation with one of the AIs.
export const originLink = (v) =>
  v.key === 'chat'
    ? `<a href="${h(route('chats', { id: v.id }))}" title="${h(v.title)}">${h(clip(v.title, 18))}</a>`
    : `<a href="${sourceLink(v.key, v.day)}">${h(names[v.key] || v.key)}</a>`
const dayLink = (day) => h(day && day !== issue?.today ? route('inbox', { day }) : '#inbox')

// "明晚 23:59" is easier to act on than a full date. Fall back to the date beyond two days.
export function deadline(until, today) {
  if (!until) return ''
  const [day, time] = until.split(' ')
  const evening = Number(time.slice(0, 2)) >= 18
  if (day === today) return (evening ? '今晚 ' : '今天 ') + time
  if (day === dateOffset(1, today)) return (evening ? '明晚 ' : '明天 ') + time
  return short(day) + ' ' + time
}
export function askPrompt(item, today) {
  const from = item.from.map((v) => short(v.day) + ' ' + (v.key === 'chat' ? `对话「${v.title}」` : names[v.key] || v.key))
  return [
    '这是我第二大脑里的一件事，请帮我往前推一步：',
    '',
    item.title,
    item.detail,
    item.until ? '截止：' + deadline(item.until, today) : '',
    '来源：' + [...new Set(from)].join('、'),
    '',
    '请用 second-brain 工具看来源原文和相关项目，弄清背景，再给我能直接用的结果，要回复的就把回复写好。',
    '要发送、提交或会影响别人的动作，给我看过再做。',
  ]
    .filter((line, n) => line || n === 1 || n === 6)
    .join('\n')
}

function sources(item) {
  return item.from.slice(0, 3).map(originLink).join('<i>·</i>')
}
function row(item, { live = true, past = false } = {}) {
  const tags = [
    item.until ? `<span class="due">${h(deadline(item.until, issue.today))}${past ? '' : ' 截止'}</span>` : '',
    item.recheck ? '<span class="nth" title="整理之后来源有更新，请看原文">来源有更新</span>' : '',
    item.kind === 'watch' ? '<span class="nth">留意</span>' : item.kind === 'optional' ? '<span class="nth">可选</span>' : '',
    item.days > 1 ? `<span class="nth ${item.days > 3 ? 'hot' : ''}">连续 ${item.days} 天</span>` : '',
  ].join('')
  const button = (action, text) =>
    `<button type="button" data-act="mark" data-id="${h(item.id)}" data-mark="${action}">${text}</button>`
  return `<li class="todo-item" ${live ? 'tabindex="0"' : ''} data-id="${h(item.id)}">
    ${live ? `<button type="button" class="tick" data-act="mark" data-id="${h(item.id)}" data-mark="done" title="完成（E）" aria-label="完成 ${h(item.title)}">${icon('check', 14)}</button>` : '<span class="tick still"></span>'}
    <div><h3>${h(item.title)}</h3><p>${item.detail ? h(item.detail) : ''}<span class="from ${item.detail ? 'after' : ''}">${item.excerpt ? '原文摘录 · ' : ''}${sources(item)}</span></p></div>
    <div class="side">${tags}${live ? `<div class="acts"><button type="button" class="ask" data-act="ask" data-id="${h(item.id)}">交给 AI</button>${button('later', '明天再看')}${button('mute', '不再提醒')}</div>` : ''}</div>
  </li>`
}
// What the reader wrote down belongs in the same list as what the reports found.
function own(note, live) {
  return `<li class="todo-item own" ${live ? 'tabindex="0"' : ''} data-note="${h(note.id)}">
    ${live ? `<button type="button" class="tick" data-act="done" data-id="${h(note.id)}" title="完成（E）" aria-label="完成 ${h(noteText(note))}">${icon('check', 14)}</button>` : '<span class="tick still"></span>'}
    <div><h3>${h(clip(noteText(note), 60))}</h3><p><span class="from"><a href="${h(route('notes', { id: note.id }))}">自己记的 · ${h(when(note.created))}</a></span></p></div>
    <div class="side">${live ? `<div class="acts"><button type="button" class="ask" data-act="ask" data-note="${h(note.id)}">交给 AI</button></div>` : ''}</div></li>`
}
// The button carries the decision it takes back, so another window's newer one is left alone.
function settled(item, live) {
  const label = item.state === 'later' ? (item.again > dateOffset(1, issue.today) ? short(item.again) + ' 再提醒' : '明天再看') : item.state === 'muted' ? '不再提醒' : '完成'
  return `<li><span>${h(item.title)}</span><small>${item.by === 'report' ? '报告里已有结果：' + h(clip(item.reason, 40)) : label}</small>
    ${live && item.action ? `<button type="button" class="text-btn" data-act="mark" data-id="${h(item.id)}" data-mark="undo" data-expect="${item.action}">撤销</button>` : ''}</li>`
}
const fold = (title, rows, kind = 'todo', open = false) =>
  rows.length
    ? `<details class="more" ${open ? 'open' : ''}><summary>${title}${icon('down', 15)}</summary><ul class="${kind}">${rows.join('')}</ul></details>`
    : ''
const upcoming = () =>
  issue.rows
    .filter((r) => r.state === 'waiting' && r.due)
    .map((r) => r.due)
    .sort()[0]

export function agenda() {
  const { focus, today, day } = issue
  const current = day === today && focus.status !== 'recap'
  const live = current && !S.desk.readOnly
  const { action, watch, elapsed } = priorityGroups(issue)
  const open = [...action, ...watch]
  // What the reader wrote down does not wait for the reports.
  const mine = day === today ? openTasks() : []
  const due = day === today ? dueNow().length : 0
  const next = upcoming()
  // "Nothing to do" only holds for the sources that were read.
  const named = (keys) => (keys || []).map((key) => names[key] || key).join('、')
  const unread = [
    focus.gaps?.length ? named(focus.gaps) + '没读全' : '',
    focus.waiting?.length ? named(focus.waiting) + '还没到' : '',
  ]
    .filter(Boolean)
    .join('，')
  const later = focus.written && focus.partial ? '之后又有新内容，还没整理。' : ''
  const nothing = later ? '上次整理时没有要处理的事。' : '今天没有要处理的事。'
  const blank = {
    pending: issue.rows.some((r) => r.body)
      ? '今天的还没整理好，已经到的在右边。'
      : next
        ? `今天的内容预计 ${next} 起陆续更新。`
        : issue.rows.every((r) => r.body || ['waiting', 'weekly'].includes(r.state))
          ? '还没接入来源。让 AI 读仓库里的首次配置技能带你接，或者先放一份摘要到 reports/' + day + '/mail.md。'
          : day === today
            ? '今天的内容还没到。'
            : '这天没有记录。',
    clear: (unread ? `读到的里面没有要处理的事。${unread}。` : nothing) + later,
    later: '今天没有别的要处理，推迟的到时候再提醒。' + (unread ? unread + '。' : '') + later,
    done: (unread || later ? '整理出来的都处理完了。' : '今天的都处理完了。') + (unread ? unread + '。' : '') + later,
  }[focus.status]
  const title = focus.status === 'recap' ? '先看昨天的' : day === today ? '要处理的' : '那天要处理的'
  const lead = focus.status === 'recap' ? `<p class="lead">今天的还没到${next ? '，预计 ' + next + ' 起更新' : ''}。</p>` : ''
  return `<div class="sec"><h2>${title}</h2>${focus.written ? `<span>${h(focus.written.slice(11))} 整理${focus.partial ? '，之后有新内容' : ''}</span>` : ''}</div>
    ${lead}
    ${open.length || mine.length ? `<ul class="todo">${open.map((v) => row(v, { live })).join('')}${mine.map((v) => own(v, !S.desk.readOnly)).join('')}</ul>` : blank ? `<p class="clear">${icon(unread || later ? 'info' : 'check', 18)}${h(blank)}</p>` : ''}
    ${fold(`前几天没处理完的 ${focus.carry.length} 件`, focus.carry.map((v) => row(v, { live })), 'todo', !open.length)}
    ${due ? `<a class="due-reading" href="#library?role=due">${icon('clock', 16)}${due} 篇到了重读的日子${icon('right', 14)}</a>` : ''}
    ${fold(`时间已过 ${elapsed.length} 件`, elapsed.map((v) => row(v, { live, past: true })))}
    ${fold(`已处理 ${focus.handled.length} 件`, focus.handled.map((v) => settled(v, live)), 'settled')}
    ${fold(`推迟的 ${focus.later.length} 件`, focus.later.map((v) => settled(v, live)), 'settled')}`
}
function summary() {
  const { focus, today, day } = issue
  if (focus.status === 'recap') return '今天的还没到'
  if (day !== today) return ''
  // The number in the Dock counts the same things. See briefing.badge.
  const { action, watch } = priorityGroups(issue)
  const must = (v) => v.kind === 'do' || v.kind === 'check'
  const todo = action.filter(must).length + focus.carry.filter(must).length + openTasks().length
  const optional = action.length - action.filter(must).length
  return [
    todo ? todo + ' 件要处理' : focus.status === 'done' && !focus.gaps?.length && !focus.waiting?.length && !focus.partial ? '都处理完了' : '',
    optional ? optional + ' 件可选' : '',
    watch.length ? watch.length + ' 件留意' : '',
  ]
    .filter(Boolean)
    .join('，')
}
function dateTitle(day) {
  const d = new Date(day + 'T12:00:00')
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日 星期${'日一二三四五六'[d.getDay()]}`
}
// The same slim masthead sits above the day, each source and the history search.
export function dayHead(data, { source = '', tools = '' } = {}) {
  issue = data
  const { day, today } = data
  const to = (date) => (source ? sourceLink(source, date) : dayLink(date))
  return `<div class="day"><h1><a href="${dayLink(day)}">${h(dateTitle(day))}</a></h1>
    <div class="day-tools">${tools}
      <a class="icon-btn" href="${to(dateOffset(-1, day))}" title="前一天" aria-label="前一天">${icon('left', 18)}</a>
      <form class="day-pick" data-view="inbox">${source ? `<input type="hidden" name="source" value="${h(source)}">` : ''}<label title="选一天">${icon('calendar', 17)}<input type="date" name="day" aria-label="选一天" min="2000-01-01" max="${today}" value="${day}" required></label></form>
      ${day < today ? `<a class="icon-btn" href="${to(dateOffset(1, day))}" title="后一天" aria-label="后一天">${icon('right', 18)}</a><a class="to-today" href="${source ? sourceLink(source) : '#inbox'}">回到今天</a>` : ''}
    </div><p id="day-sum">${source === '' ? h(summary()) : ''}</p></div>`
}
function sourceRow(r) {
  const text =
    r.state === 'stale'
      ? r.message
      : r.body
        ? clip(leads(r)[0] || '看全文', 40)
        : r.state === 'waiting'
          ? r.due
            ? `预计 ${r.due} 更新`
            : '还没接入'
          : r.state === 'missing'
            ? issue.day === issue.today
              ? '今天的还没到'
              : '那天没有'
            : r.message
  const alert = ['stale', 'warning', 'error'].includes(r.state)
  return `<a class="${alert ? 'stale' : r.body ? '' : 'idle'}" href="${sourceLink(r.key, issue.day)}"><i></i><b>${h(names[r.key])}</b><span>${h(text)}</span></a>`
}
const clock = (stamp) =>
  !stamp
    ? ''
    : stamp.length > 10
      ? (when(stamp.slice(0, 10)) === '今天' ? '今天 ' + stamp.slice(11, 16) : when(stamp.slice(0, 10)))
      : when(stamp)
export function projectLine(p) {
  const running = p.live?.running
  return `<a href="${h(pageLink(p.page))}">${art(projectArt(p.project), 48)}<div><h3>${h(p.title)}<time>${running ? '<i class="run"></i>正在跑' : h(clock(p.live?.time || p.day))}</time></h3>
    <p>${h(clip(p.progress, 52))}</p></div></a>`
}
function talks(threads) {
  const rows = threads.filter((t) => t.time.slice(0, 10) < issue.today)
  const last = rows[0]?.time.slice(0, 10)
  if (!last) return threads.length ? '<p class="talk-list"><a href="#chats">以前的结论</a></p>' : ''
  const title = last === dateOffset(-1, issue.today) ? '昨天跟 AI 聊的' : '最近跟 AI 聊的'
  return `<div class="talk-list"><div class="sec"><h2>${title}</h2><a href="#chats">以前的结论</a></div>
    ${rows
      .filter((t) => t.time.slice(0, 10) === last)
      .slice(0, 3)
      .map(
        (t) =>
          `<a href="${h(route('chats', { id: t.id }))}"><b>${h(t.title)}</b><span>${h(t.via)}</span><time>${h(t.time.slice(11, 16))}</time></a>`
      )
      .join('')}</div>`
}
export async function overview(data, epoch) {
  const now = data.day === data.today
  const [projects, dialogs] = now
    ? await Promise.all([
        api('personal/projects').then((r) => r.projects, () => []),
        api('personal/dialogs').then((r) => r.threads, () => []),
      ])
    : [[], []]
  if (epoch !== S.epoch) return '' // Another page was opened meanwhile. Leave its state alone.
  issue = data
  const list = projects.length
    ? projects.slice().sort((a, b) => (b.live?.time || b.day).localeCompare(a.live?.time || a.day))
    : S.home.projects.map((p) => ({ ...p, page: p.vault_path, progress: projectStep(p).state === '已完成' ? p.summary : p.next_step || p.summary, day: p.updated || p.date || '' }))
  return `${dayHead(data)}${S.home.demo ? '<p class="demo-hint">示例库，下面的内容都是虚构的。运行 <code>./brain open</code> 打开自己的资料库。</p>' : ''}
    <div class="cols"><section aria-label="要处理的"><div id="agenda">${agenda()}</div>${now ? talks(dialogs) : ''}</section>
    <aside>${now ? `<div class="sec"><h2>项目</h2><a href="#projects">全部</a></div><div class="proj">${list.slice(0, 5).map(projectLine).join('')}</div>` : ''}
      <div class="src"><div class="sec"><h2>${now ? '今天的来源' : '那天的来源'}</h2><a href="${h(route('inbox', { find: 1 }))}">搜历史汇总</a></div>${data.rows.map(sourceRow).join('')}</div></aside></div>`
}

const find = (id) =>
  ['items', 'carry', 'later', 'handled'].flatMap((k) => issue?.focus[k] || []).find((v) => v.id === id)
export function badge() {
  if (!personal) return
  api('personal/badge').then(
    (r) => host({ badge: r.open }),
    () => {}
  )
}
const told = { done: '已标记完成', later: '已延到明天', mute: '不再提醒这条', undo: '已撤销' }
let sending = false
async function mark(id, action, expect = 0) {
  if (sending || !issue || issue.day !== issue.today) return
  sending = true
  const on = issue
  const at = all('.todo-item', main).findIndex((li) => li.dataset.id === id)
  try {
    let refused = null
    on.focus = await post('mark', { day: on.day, id, action, expect }, false, 'personal').catch(async (error) => {
      // Someone else got there first. Show what is true now, then say why nothing was changed.
      refused = error
      return (await api('personal/edition').catch(() => on)).focus
    })
    badge()
    const box = $('#agenda')
    if (issue !== on || !box) return refused && problem(refused)
    const open = all('details.more', box).map((d) => [d.querySelector('summary').textContent.replace(/\d+/g, ''), d.open])
    box.innerHTML = agenda()
    for (const d of all('details.more', box)) {
      const was = open.find(([name]) => name === d.querySelector('summary').textContent.replace(/\d+/g, ''))
      if (was) d.open = was[1]
    }
    $('#day-sum').textContent = summary()
    const rows = all('.todo-item[tabindex]', box)
    rows[Math.min(Math.max(at, 0), rows.length - 1)]?.focus({ preventScroll: true })
    if (refused) return problem(refused)
    const now = find(id)?.action
    const undo = action !== 'undo' && now ? () => mark(id, 'undo', now) : null
    toast(told[action], '', undo ? '撤销' : '', undo)
  } finally {
    sending = false
  }
}
export function handle(btn) {
  const { act, id, mark: action, expect } = btn.dataset
  if (act === 'mark') return mark(id, action, Number(expect || 0))
  if (act === 'ask') {
    const note = S.desk.notes.find((n) => n.id === btn.dataset.note)
    if (note) return handOver(['这是我记下的一件待办，请帮我往前推一步：', '', noteText(note), note.quote ? '摘录：' + note.quote : '', '', '需要背景时用 second-brain 工具查。要发送、提交或会影响别人的动作，给我看过再做。'].join('\n'))
    const item = find(id)
    if (item) return handOver(askPrompt(item, issue.today))
  }
}
// One hand on the keyboard is enough to clear the list.
export function keydown(e) {
  if (S.route.view !== 'inbox' || S.route.params.source || S.route.params.find) return false
  if (e.metaKey || e.ctrlKey || e.altKey || panel.open || composer.open) return false
  const rows = all('.todo-item[tabindex]', main).filter((li) => li.offsetParent)
  if (!rows.length) return false
  const here = rows.indexOf(document.activeElement.closest?.('.todo-item'))
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key
  if (['j', 'ArrowDown', 'k', 'ArrowUp'].includes(key)) {
    if (key.startsWith('Arrow') && here < 0) return false
    const step = key === 'j' || key === 'ArrowDown' ? 1 : -1
    rows[here < 0 ? 0 : Math.min(Math.max(here + step, 0), rows.length - 1)].focus()
    return true
  }
  const action = { e: 'done', s: 'later', m: 'mute' }[key]
  if (here < 0 || (!action && key !== 'a')) return false
  if (rows[here].dataset.note && action) {
    if (action === 'done') $('.tick', rows[here]).click()
    return true
  }
  if (action) mark(rows[here].dataset.id, action).catch((err) => toast(err.message))
  else handle($('[data-act=ask]', rows[here]))
  return true
}
