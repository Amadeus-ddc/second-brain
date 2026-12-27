import { $, S, api, h, icon, art, action, go, route, pageLink, short, when, post, personal, panel, empty, heading, projectArt, projectStep, toast } from './ui.js'
import { decisions } from './views.js'
import { originLink } from './today.js'
import { handOver } from './talk.js'

let rows = []
const day = (stamp) => {
  const name = when(stamp.slice(0, 10))
  return stamp.length > 10 && name === '今天' ? '今天 ' + stamp.slice(11, 16) : name
}
// What the AIs are told before a conversation starts. The reader has the last word on it.
export function noteLine(n, edit) {
  const old = n.before?.[0]
  return `<li><div><p>${h(n.text)}</p>
    <small>${h(short(n.day))} · ${n.from.slice(0, 2).map(originLink).join('、')}${old ? `<span>，之前记的是「${h(old.text)}」</span>` : ''}</small></div>
    ${edit ? `<button type="button" class="text-btn" data-act="wrong" data-id="${h(n.id)}" aria-label="不对：${h(n.text)}">不对</button>` : ''}</li>`
}
const noteList = (group, edit) => `<ul class="kept">${group.notes.map((n) => noteLine(n, edit)).join('')}</ul>`
function remembered(kept, edit) {
  const named = new Set(rows.map((p) => p.title))
  const groups = kept.filter((g) => !named.has(g.subject))
  if (!groups.length) return ''
  return `<section class="others">${heading('另外记着的')}
    <p class="lead">AI 查你的事时先看这些。每天整理时更新，写错了就点「不对」。</p>
    ${groups.map((g) => `<div class="other"><h3>${h(g.subject)}</h3>${noteList(g, edit)}</div>`).join('')}</section>`
}
function card(p, kept, edit) {
  const refs = p.refs || []
  const write = edit && refs.length && !p.adopted
  const own = kept.find((g) => g.subject === p.title)
  return `<article class="project-card">
    ${art(projectArt(p.project), 96)}
    <div>
      <div class="card-head"><h2><a href="${h(pageLink(p.page))}">${h(p.title)}</a></h2>
        ${p.live?.running ? `<span class="live"><i class="run"></i>${p.live.running} 个对话正在跑</span>` : p.live?.time ? `<span>上次聊 ${h(day(p.live.time))}</span>` : ''}</div>
      <p>${h(p.progress)}</p>
      ${p.next ? `<p class="next"><b>下一步</b>${h(p.next)}</p>` : ''}
      ${own ? `<details class="more"><summary>还记着 ${own.notes.length} 条${icon('down', 15)}</summary>${noteList(own, edit)}</details>` : ''}
      <div class="refs">${refs.length ? `<span>${h(short(p.day))} 按对话核对</span>${refs.map((r) => `<a href="${h(route('chats', { id: r.id }))}">${h(r.title)}</a>`).join('')}` : p.day ? `<span>项目页写于 ${h(short(p.day))}</span>` : ''}</div>
      <div class="actions">
        ${personal ? `<button type="button" class="secondary" data-act="carry-on" data-project="${h(p.project)}">${icon('chats', 16)}让 AI 接着做</button>` : ''}
        ${go(pageLink(p.page), '项目页')}
        ${write ? `<button type="button" class="text-btn" data-act="adopt" data-project="${h(p.project)}" data-day="${h(p.day)}">${icon('capture', 15)}写进项目页</button>` : ''}
        ${p.adopted ? `<span class="quiet">${icon('check', 14)}已写进项目页</span>` : ''}
      </div>
    </div></article>`
}
export const projects = async () =>
  personal ? render(await api('personal/projects'), !S.desk.readOnly) : render({ projects: [], notes: [] }, false)
export function render({ projects: found, notes = [] }, edit) {
  const known = new Set(found.map((p) => p.project))
  const others = S.home.projects
    .filter((p) => !known.has(p.project))
    .map((p) => ({
      project: p.project,
      title: p.title,
      page: p.vault_path,
      progress: p.summary,
      next: projectStep(p).state === '已完成' ? '' : projectStep(p).text,
      day: p.updated || p.date || '',
    }))
  rows = [...found, ...others].sort((a, b) => (b.live?.time || b.day).localeCompare(a.live?.time || a.day))
  return `<div class="browse projects-page"><div class="page-heading"><h1>项目</h1>${go('#timeline', '时间线')}</div>
    ${rows.map((p) => card(p, notes, edit)).join('') || empty('还没有登记项目。')}
    ${remembered(notes, edit)}
    ${S.home.decisions.length ? decisions() : ''}</div>`
}
export function continuePrompt(p) {
  return [
    `接着做「${p.title}」。`,
    '',
    '现状：' + p.progress,
    p.next ? '下一步：' + p.next : '',
    '',
    '先用 second-brain 工具查 projects 和项目页，再看最近的对话结论，核对上面这两句现在还对不对。',
    '对得上就从下一步开始；对不上先告诉我哪里变了。',
  ].join('\n')
}
async function adopt(btn) {
  const { project, day: date } = btn.dataset
  const p = rows.find((v) => v.project === project)
  const shown = await post('adopt', { project, day: date, token: '' }, false, 'personal')
  panel.className = 'adopt'
  panel.setAttribute('aria-label', '写进项目页')
  panel.innerHTML = `<div class="dialog-head"><h2>写进项目页</h2>${action('dismiss', '关闭', 'close', '', 19)}</div>
    <p class="hint">下面这句会加到「${h(p.title)}」的近况里。项目页在普通资料库里，能被搜到，接进来的 AI 也能读到。</p>
    <blockquote>${h(shown.line.replace(/^- /, ''))}</blockquote>
    ${shown.before && shown.before !== shown.next ? `<p class="hint">「下一步」会从「${h(shown.before)}」换成「${h(shown.next)}」。</p>` : ''}
    <div class="compose-bottom"><span></span><button type="button" class="secondary" data-act="dismiss">先不写</button>
      <button type="button" class="primary" data-act="confirm-adopt" data-project="${h(project)}" data-day="${h(date)}" data-token="${h(shown.token)}">写进去</button></div>`
  panel.showModal()
}
// Undo carries the mark it takes back, so an old window cannot undo a later one.
async function correct(id, act, redraw, expect = '') {
  const { changed } = await post('note', { id, action: act, expect }, false, 'personal')
  await redraw()
  if (act === 'wrong') toast('已经去掉，AI 不会再看到这条', '', '撤销', () => correct(id, 'undo', redraw, changed))
  else toast('已撤销')
}
export async function handle(btn, redraw) {
  const { act, id, project, day: date, token } = btn.dataset
  if (act === 'wrong') return correct(id, act, redraw)
  if (act === 'carry-on') {
    const p = rows.find((v) => v.project === project)
    if (p) return handOver(continuePrompt(p))
  }
  if (act === 'adopt') return adopt(btn)
  if (act === 'confirm-adopt') {
    btn.disabled = true
    try {
      await post('adopt', { project, day: date, token }, false, 'personal')
      panel.close()
      await redraw()
      toast('已写进项目页')
    } finally {
      btn.disabled = false
    }
  }
}
