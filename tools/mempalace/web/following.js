import { $, all, S, h, heading, short, icon, stem, linkFor, pageLink, go } from './ui.js'
import { pickStories } from './reading.js'

export function storyTarget(story, page = story.page) {
  if (story.anchor) return `href="${h(linkFor(page, story.anchor))}"`
  return `href="${h(pageLink(page))}" data-seek="${h(story.title)}" data-snippet="${h(story.title)}"`
}

export function followButton() {
  if (S.desk.readOnly) return ''
  const text = S.desk.preferences.following?.length
    ? icon('tune', 15) + '管理关注'
    : icon('plus', 16) + '关注关键词'
  return `<button type="button" class="text-btn manage-follow" data-act="following">${text}</button>`
}

function row(item, attributes = '') {
  const compact = !attributes
  const words = item.terms.join(' ')
  const title = stem(item.title, words)
  const context = compact
    ? title.includes('<mark>')
      ? ''
      : `<span>正文提到 ${h(item.terms.join('、'))}</span>`
    : item.excerpt
      ? `<p>${stem(item.excerpt, words)}</p>`
      : ''
  return `<a class="story-row" ${storyTarget(item)} ${attributes}>
    <time>${short(item.date)}</time>
    <div><strong>${title}</strong>${context}</div>${compact ? '' : icon('arrow', 15)}</a>`
}

export function watchRail() {
  const rows = S.desk.digest || []
  if (!rows.length) return ''
  const picks = pickStories(rows, S.home.latest[0]?.vault_path, S.home.headlines)
  if (!picks.length) return ''
  return `<section class="watch-rail">
    ${heading('我的关注', go('#review?watch=0', '近 7 天 · ' + rows.length + ' 条'))}
    ${picks.map((item) => row(item)).join('')}
  </section>`
}

export function watchList(report) {
  const terms = S.desk.preferences.following || []
  if (!terms.length) return ''
  const items = report.digest || []
  const filters = ['全部', ...terms].map((name, n) => {
    const count = n ? items.filter((item) => item.terms.includes(name)).length : items.length
    return `<button data-act="filter-follow" data-index="${n}">${h(name)} ${count}</button>`
  })
  const render = (item, index) => {
    const keys = item.terms.map((t) => terms.indexOf(t) + 1).join(' ')
    return row(item, `data-order="${index}" data-keys="${keys}"`)
  }
  return `<section class="watch-list">
    ${heading('我的关注', followButton())}
    <nav aria-label="按关注词筛选">${filters.join('')}</nav>
    <div class="watch-top">${items.map(render).join('')}</div>
    <p class="hint" hidden>这段时间的报道里没有找到匹配内容。</p>
    <details hidden><summary><span></span>${icon('down', 15)}</summary><div></div></details>
    <div class="watch-other" hidden></div>
  </section>`
}

// Keep focus on the chosen filter and the page still. Reuse the rendered stories
// and store just the numeric choice in this history entry, never personal strings.
export function filterStories(button) {
  const section = $('.watch-list')
  if (!section) return
  const controls = all('nav button', section)
  const selected = button || controls[history.state?.watchIndex] || controls[0]
  const key = selected.dataset.index
  if (button) history.replaceState({ ...history.state, watchIndex: Number(key) }, '')
  for (const b of controls) b.setAttribute('aria-pressed', String(b === selected))
  const rows = all('.story-row', section).sort((a, b) => Number(a.dataset.order) - Number(b.dataset.order))
  const visible = [],
    other = []
  for (const r of rows) (key === '0' || r.dataset.keys.split(' ').includes(key) ? visible : other).push(r)
  $('.watch-top', section).replaceChildren(...visible.slice(0, 4))
  $('.watch-other', section).replaceChildren(...other)
  const more = $('details', section)
  more.open = false
  more.hidden = visible.length <= 4
  $('div', more).replaceChildren(...visible.slice(4))
  $('summary span', more).textContent = visible.length > 4 ? `还有 ${visible.length - 4} 条报道` : ''
  $('.hint', section).hidden = visible.length !== 0
}
