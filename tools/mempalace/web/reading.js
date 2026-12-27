// Notes are data. Escape raw HTML and allow only known link protocols.
export const safe = (value) =>
  String(value ?? '').replace(
    /[&<>"']/g,
    (x) =>
      ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        '"': '&quot;',
        "'": '&#39;',
      })[x]
  )
export const route = (view, params = {}) => '#' + view + '?' + new URLSearchParams(params)
export const pageLink = (name) => route('note', { p: name })

// Prefer fresh stories for different interests. Never repeat a headline already
// visible directly above the list on the desk.
export function pickStories(rows, latest, headlines, limit = 3) {
  const candidates = rows.filter(
    (item) => item.page !== latest || !headlines.some((story) => story.title === item.title)
  )
  const seen = new Set()
  const picks = new Set()
  for (const item of candidates) {
    if (item.terms.some((t) => !seen.has(t))) {
      picks.add(item)
      for (const term of item.terms) seen.add(term)
    }
    if (picks.size >= limit) break
  }
  for (const item of candidates) {
    if (picks.size >= limit) break
    picks.add(item)
  }
  return candidates.filter((item) => picks.has(item))
}
let vaultName = 'vault'
export function useVault(name) {
  vaultName = name || 'vault'
}
export const obsidian = (path) =>
  'obsidian://open?vault=' + encodeURIComponent(vaultName) + '&file=' + encodeURIComponent(path)
function noteURL(target, path, wiki) {
  if (/^https?:\/\/[^/\s]+/i.test(target)) return safe(target)
  if (path === null) return ''
  const dest = target.split('#')[0].trim()
  if (!dest || /[\\:\x00-\x1f]/.test(dest) || dest.startsWith('/')) return ''
  let key = dest
  if (!wiki || dest.startsWith('.')) {
    try {
      const url = new URL(dest, 'http://vault.local/' + path)
      if (url.host !== 'vault.local') return ''
      key = decodeURIComponent(url.pathname.slice(1))
      if (key.includes('..') || /[\\:\x00-\x1f]/.test(key)) return ''
    } catch {
      return ''
    }
  }
  if (key === 'AGENTS.md' || /^(inbox|raw|attachments|docs|tools)\//.test(key)) {
    if (/^(?:raw\/audio|raw\/markdown\/daily-diary|tools\/daily-diary)/.test(key)) return ''
    return obsidian(key)
  }
  return safe(pageLink(key))
}
const external = 'target="_blank" rel="noreferrer noopener"'
function address(url, marked) {
  const plain = url.replace(/^https?:\/\/(?:www\.)?/i, '').replace(/\/$/, '')
  const label = /^mp\.weixin\.qq\.com\//i.test(plain)
    ? '微信原文'
    : marked
      ? '查看原文'
      : plain.length > 46
        ? plain.slice(0, 45) + '…'
        : plain
  return `<a href="${safe(url)}" ${external}>${safe(label)}</a>`
}
function inline(text, path) {
  let last = 0,
    html = ''
  const parts =
    /\[\[([^\]\n|]+)(?:\|([^\]\n]+))?\]\]|\[([^\]\n]+)\]\(([^)\n]+)\)|\*\*([^*\n]+)\*\*|\x60([^\x60\n]+)\x60|<(https?:\/\/[^\s<>]+)>|(https?:\/\/[\w\-.~:/?#@!$&+,;=%]+(?<![.,;:!?]))/gi
  for (const m of text.matchAll(parts)) {
    const [, wikiref, alias, label, url, bold, code, marked, bare] = m
    // Wiki pages keep an address as written. Saved quotes and positions refer to that text.
    if ((marked || bare) && path !== null) continue
    html += safe(text.slice(last, m.index))
    if (bold) html += '<strong>' + inline(bold, path) + '</strong>'
    else if (code) html += '<code>' + safe(code) + '</code>'
    else if (marked || bare) html += address(marked || bare, !!marked)
    else {
      const href = noteURL(wikiref || url, path, !!wikiref)
      const title = safe((alias || label || wikiref?.split('/').pop() || '').replace(/^\x60(.+)\x60$/, '$1'))
      html += href
        ? `<a href="${href}" ${href.startsWith('http') ? external : ''}>${title}</a>`
        : title
    }
    last = m.index + m[0].length
  }
  return html + safe(text.slice(last))
}
// Reports nest their bullets and indent the text that belongs to one. Wiki pages keep the
// flat form below, because saved reading positions are derived from its blocks.
const bullet = /^(\s*)(?:([-*])|(\d+)[.、])\s+(.*)$/
function nested(lines, start, content) {
  const open = (indent, number) => ({ indent, ordered: !!number, start: number, items: [] })
  const stack = []
  let i = start
  for (; i < lines.length; i++) {
    const raw = lines[i].replace(/\t/g, '    ')
    const found = raw.match(bullet)
    const indent = raw.length - raw.trimStart().length
    if (!stack.length) stack.push(open(indent, found[3]))
    const top = stack[0]
    if (found) {
      while (stack.length > 1 && stack.at(-1).indent > indent) stack.pop()
      let list = stack.at(-1)
      if (indent <= list.indent && list.ordered !== !!found[3]) {
        if (list === top) break
        stack.pop()
        list = stack.at(-1)
      }
      if (indent > list.indent) {
        const child = open(indent, found[3])
        list.items.at(-1).push({ list: child })
        stack.push(child)
        list = child
      }
      // A first line may be indented further than the rest of its own list.
      list.indent = Math.min(list.indent, indent)
      list.items.push([{ text: found[4] }])
    } else if (raw.trim() && indent > top.indent && !/^\s*(?:#|\||>|\x60{3})/.test(raw)) {
      // It belongs to the nearest bullet it is indented under, even after that bullet's own list.
      while (stack.at(-1).indent >= indent) stack.pop()
      stack.at(-1).items.at(-1).push({ text: raw.trim() })
    } else if (raw.trim()) break
    else {
      const next = lines[i + 1] || ''
      if (!/^\s+\S/.test(next) && !(bullet.test(next) && !!next.match(bullet)[3] === top.ordered)) break
    }
  }
  const draw = (list) => {
    const tag = list.ordered ? 'ol' : 'ul'
    const items = list.items.map(([first, ...rest]) => {
      const more = rest.map((part) => (part.list ? draw(part.list) : '<p>' + content(part.text) + '</p>'))
      return '<li>' + content(first.text) + more.join('') + '</li>'
    })
    return `<${tag}${list.ordered ? ` start="${Number(list.start)}"` : ''}>${items.join('')}</${tag}>`
  }
  return { html: draw(stack[0]), next: i - 1 }
}
export function markdown(text, path, title) {
  const lines = text
    .replace(/\r/g, '')
    .replace(/<!--[\s\S]*?-->/g, '')
    .split('\n')
  const html = []
  const content = (value) => inline(value, path)
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim()
    if (!line || line === '---') continue
    if (/^\x60{3}/.test(line)) {
      const chunk = []
      while (++i < lines.length && !/^\x60{3}/.test(lines[i])) chunk.push(lines[i])
      html.push('<pre><code>' + safe(chunk.join('\n')) + '</code></pre>')
    } else if (/^#{1,6} /.test(line)) {
      const t = line.replace(/^#+ /, '').replaceAll('**', '')
      // Some older concept pages start with the same title at level two.
      if (!html.length && line.startsWith('## ') && t === title && !/daily-brief-\d/.test(path)) continue
      if (!html.length && /^# /.test(line)) {
        if (t !== title && !/daily-brief-\d/.test(path)) html.push(`<p class="alt-title">${content(t)}</p>`)
        continue
      }
      const tag = line.startsWith('###') ? 'h3' : 'h2'
      html.push(`<${tag}>${content(t)}</${tag}>`)
    } else if (line.startsWith('|') && /^\s*\|[\s:-]+\|/.test(lines[i + 1] || '')) {
      const rows = [line]
      i++
      while (i + 1 < lines.length && lines[i + 1].trim().startsWith('|')) rows.push(lines[++i].trim())
      html.push(
        '<div class="table-scroll"><table>' +
          rows
            .map((row, n) => {
              const tag = n ? 'td' : 'th'
              const split = row
                .replace(/^\||\|$/g, '')
                .replace(/\[\[([^\]]+)\]\]/g, (m) => m.replaceAll('|', '\u0001'))
                .split('|')
              return (
                '<tr>' +
                split
                  .map((cell) => `<${tag}>${content(cell.replaceAll('\u0001', '|').trim())}</${tag}>`)
                  .join('') +
                '</tr>'
              )
            })
            .join('') +
          '</table></div>'
      )
    } else if (path === null && bullet.test(lines[i])) {
      const list = nested(lines, i, content)
      html.push(list.html)
      i = list.next
    } else if (/^\d+\. /.test(line)) {
      const rows = [line]
      while (i + 1 < lines.length && /^\s*\d+\. /.test(lines[i + 1])) rows.push(lines[++i].trim())
      html.push(
        '<ol start="' +
          Number.parseInt(line, 10) +
          '">' +
          rows.map((r) => '<li>' + content(r.replace(/^\d+\. /, '')) + '</li>').join('') +
          '</ol>'
      )
    } else if (/^[-*] /.test(line)) {
      const rows = [line]
      while (i + 1 < lines.length && /^\s*[-*] /.test(lines[i + 1])) rows.push(lines[++i].trim())
      html.push(
        '<ul>' +
          rows
            .map((r) => {
              const value = r.slice(2),
                task = value.match(/^\[([ xX])\]\s+(.*)/)
              if (!task) return '<li>' + content(value) + '</li>'
              const complete = task[1] !== ' '
              return `<li class="source-check ${complete ? 'complete' : ''}"><span role="img" aria-label="${complete ? '已勾选' : '未勾选'}"></span>${content(task[2])}</li>`
            })
            .join('') +
          '</ul>'
      )
    } else if (line.startsWith('>')) {
      const items = [line]
      while (i + 1 < lines.length && lines[i + 1].trim().startsWith('>')) items.push(lines[++i].trim())
      const value = items
        .map((r) => r.replace(/^>\s*(?:\[!\w+\])?/, ''))
        .join(' ')
        .trim()
      if (value && !value.startsWith('导航')) html.push('<blockquote>' + content(value) + '</blockquote>')
    } else {
      const byline =
        /daily-brief-\d/.test(path) &&
        line.length < 105 &&
        /北京时间/.test(line) &&
        !/[。！？]\S/.test(line) &&
        html.at(-1)?.includes('aihot.news/items/')
      html.push((byline ? '<p class="issue-byline">' : '<p>') + content(line) + '</p>')
    }
  }
  return html.join('')
}

// Plain text for the user to review before copying. No model call or external hand-off.
export function projectBrief(project, day, notes = []) {
  const lines = ['# ' + project.title + ' · ' + day, '', project.summary, '', '项目页　' + project.vault_path]
  const events = project.events.slice(0, 5)
  if (events.length) {
    lines.push('', '## 最近记录')
    for (const e of events) {
      const known = e.known !== e.day ? '（' + e.known + ' 可查）' : ''
      const ref = e.evidence || '见私人入口，需另行核对'
      lines.push('', '- ' + e.day + known + ' · ' + e.kind + '　' + e.summary, '  依据　' + ref)
    }
  }
  if (project.next_step) lines.push('', '## 项目页建议的下一步', '', project.next_step)
  if (notes.length) {
    lines.push('', '## 相关手记（还没并入项目页）', '')
    for (const n of notes.slice(0, 5)) {
      const status = n.kind === '待办' ? (n.done ? '已完成' : '待办') : n.kind
      lines.push(
        '- ' + n.created.slice(0, 10) + ' · ' + status + '　' + (n.text || n.quote).replace(/\n/g, '\n  ')
      )
      if (n.source) lines.push('  来自　' + n.source)
    }
  }
  if (project.questions?.length)
    lines.push('', '## 待核对的问题', '', ...project.questions.map((q) => '- ' + q))
  lines.push('', '请先核对现有证据和当前进度，区分已确认的结果、讨论与计划，再给出下一件能验证的事。')
  return lines.join('\n')
}

// A label on a personal note is a weaker clue than the title or alias of the source.
export function mixResults(pages, notes, term) {
  if (!notes.length) return pages
  const first = pages[0]
  const strong =
    first &&
    !first.partial &&
    (first.title.toLowerCase().includes(term.toLowerCase()) ||
      first.matched_via.some((m) => ['exact', 'title', 'alias', 'phrase'].includes(m)) ||
      first.snippet?.toLowerCase().includes(term.toLowerCase()))
  const keep = strong || !notes[0].direct ? 1 : 0
  return [...pages.slice(0, keep), ...notes.slice(0, 3), ...pages.slice(keep)].slice(0, 40)
}

// What is remembered comes first. Once anything outside the notes was found, pages that merely
// resemble the question go last under their own heading, and only a few of them.
const LOOSE = '部分相关的笔记'
const order = { 记着的事: 0, 每日汇总: 2, '跟 AI 的对话': 3, [LOOSE]: 4 }
export function arrange(items) {
  if (!items.some((item) => item.group)) return items
  for (const item of items) if (!item.group && item.partial) item.group = LOOSE
  const loose = items.filter((item) => item.group === LOOSE).slice(4)
  const place = (item) => (item.partial && item.group !== LOOSE ? 3.5 : order[item.group] ?? 1)
  return items.filter((item) => !loose.includes(item)).sort((a, b) => place(a) - place(b))
}

// Match rendered text, including phrases split across links or emphasis. Only
// whitespace may differ. DOM Range offsets, like JS string indices, use UTF-16.
export function quoteLocator(blocks) {
  let joined = ''
  const starts = new Map()
  for (const { anchor, text } of blocks) {
    const start = joined.length
    joined += text
    starts.set(anchor, [start, joined.length])
  }
  const text = joined.replace(/\s/g, '')
  const positions = []
  for (let i = 0; i < joined.length; i++) if (!/\s/.test(joined[i])) positions.push(i)
  return (quote, anchor) => {
    const needle = quote.replace(/\s/g, '')
    if (!needle) return
    const rangeAt = (i) => ({ start: positions[i], end: positions[i + needle.length - 1] + 1 })
    const first = text.indexOf(needle)
    if (first < 0) return
    if (text.indexOf(needle, first + 1) < 0) return rangeAt(first)
    const span = starts.get(anchor)
    if (!span) return
    let found
    for (let i = first; i !== -1 && positions[i] < span[1]; i = text.indexOf(needle, i + 1)) {
      if (positions[i] < span[0]) continue
      if (found) return
      found = rangeAt(i)
    }
    return found
  }
}

// External reports have no vault-relative links. Preserve their visible labels,
// but never reinterpret a link from a message as an Obsidian command or wiki path.
export const dispatchHTML = (text) => markdown(text, null, '')

// Use the report's own lead or list titles. Do not reclassify or invent urgency.
export function leads(item) {
  if (!item.body) return []
  if (item.headlines?.length) return item.headlines.slice(0, 3)
  const lines = item.body
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean)
  const plain = (s) =>
    s
      .replace(/^(?:[-*]|\d+[.、])\s*/, '')
      .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
      .replace(/<?https?:\/\/\S+/g, '')
      .replaceAll('**', '')
      .replaceAll('`', '')
      .trim()
  if (['official', 'groups'].includes(item.key)) {
    const items = []
    for (const s of lines) {
      if (/^##\s/.test(s) && items.length) break
      if (!/^(?:[-*]|\d+[.、])\s+/.test(s)) continue
      const label = s.match(/^(?:[-*]|\d+[.、])\s+\*\*(.+?)\*\*/)?.[1]
      const value = plain(label && label.length > 6 ? label : s)
      if (value) items.push(value)
      if (items.length === 3) break
    }
    if (items.length) return items
  }
  const prose = lines.filter((s) => !s.startsWith('#') && s !== '---' && !s.startsWith('<http'))
  if (
    item.key === 'mail' &&
    prose.length > 1 &&
    /(?:日报|Outlook 摘要)/.test(prose[0]) &&
    !/[。！？]/.test(prose[0])
  )
    prose.shift()
  return prose.map(plain).filter(Boolean).slice(0, 1)
}

// All dates come from the same Beijing clock. Passing a deadline does not
// constitute evidence of submission or attendance.
export function priorityGroups(issue) {
  const now = issue.today + ' ' + issue.time
  const groups = { action: [], watch: [], elapsed: [] }
  for (const item of issue.focus?.items || []) {
    if (item.until && item.until < now) groups.elapsed.push(item)
    else if (item.kind === 'watch') groups.watch.push(item)
    else groups.action.push(item)
  }
  return groups
}
