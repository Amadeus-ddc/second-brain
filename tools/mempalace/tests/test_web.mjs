import assert from 'node:assert/strict'
import test from 'node:test'
import { arrange, dispatchHTML, leads, markdown, mixResults, pickStories, priorityGroups, projectBrief, quoteLocator } from '../web/reading.js'

const render = (s) => markdown(s, 'wiki/derived/sample.md', '示例')
// The page modules look up their fixed elements once on import.
const element = { content: '', open: false, dataset: {}, addEventListener() {} }
Object.assign(globalThis, {
  window: globalThis,
  document: { querySelector: () => element, querySelectorAll: () => [], addEventListener() {} },
  location: { hash: '', pathname: '/' },
  history: { replaceState() {} },
  sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
})
const { S } = await import('../web/ui.js')
const today = await import('../web/today.js')
const projects = await import('../web/projects.js')
const { continuePrompt } = projects

test('summaries keep web sources, never load markup or local vault commands', () => {
  const html = dispatchHTML(
    '## 公众号精读\n<https://mp.weixin.qq.com/s?a=1&idx=2>\n' +
    '[打开](javascript:alert) [文稿](file:///etc/hosts) [[wiki/log|日志]] <iframe src=x>\n' +
    '[原信](https://example.org/mail)'
  )
  assert.match(html, /href="https:\/\/mp.weixin.qq.com\/s\?a=1&amp;idx=2"[^>]*>微信原文/)
  assert.match(html, /href="https:\/\/example.org\/mail"/)
  assert.doesNotMatch(html, /<iframe|javascript:|file:|obsidian:|#note/)
  assert.match(html, /&lt;iframe/)
  // Reports also paste addresses as plain text, sometimes right against the next sentence.
  const pasted = dispatchHTML(
    '意义在此。https://mp.weixin.qq.com/s?__biz=A%3D&mid=2 后文\n\n见https://www.example.org/docs/。\n\n`curl https://example.org/raw`\n\n```\nhttps://example.org/block\n```'
  )
  assert.match(pasted, /意义在此。<a href="https:\/\/mp\.weixin\.qq\.com\/s\?__biz=A%3D&amp;mid=2"[^>]*>微信原文<\/a> 后文/)
  assert.match(pasted, /见<a href="https:\/\/www\.example\.org\/docs\/"[^>]*>example\.org\/docs<\/a>。/)
  assert.equal(pasted.match(/<a /g).length, 2)
  assert.equal(render('见 https://example.org/a 与 <https://example.org/b>'), '<p>见 https://example.org/a 与 &lt;https://example.org/b&gt;</p>')
})

test('daily previews distinguish headlines from actionable lines and URLs', () => {
  assert.deepEqual(leads({key:'mail', body:'## Outlook 邮件日报\n\n昨天没有收到邮件。'}),['昨天没有收到邮件。'])
  const body = '## 要我处理的事\n1. **核对图书归还时间**：周六。\n\n## 其他群\n- 这行不属于第一个栏目'
  assert.deepEqual(leads({key:'groups',body}),['核对图书归还时间'])
  assert.deepEqual(leads({key:'official',body:'## 公众号精读\n- 读书会\n<https://example.org/>'}),['读书会'])
})

test('legacy titles render once while headings inside the article remain', () => {
  assert.equal(render('## 示例\n\n正文\n\n## 示例'), '<p>正文</p><h2>示例</h2>')
  assert.equal(render('## 第一章\n\n正文'), '<h2>第一章</h2><p>正文</p>')
})

test('the desk avoids repeated headlines and gives less frequent interests a place', () => {
  const rows = ['头条', '甲', '乙', '丙', '丁'].map((title, i) => ({
    title,
    page: i === 0 ? 'latest' : 'older',
    terms: [i < 4 ? '常见' : '少见'],
  }))
  const result = pickStories(rows, 'latest', [{ title: '头条' }])
  assert.deepEqual(
    result.map((r) => r.title),
    ['甲', '乙', '丁']
  )
  assert.equal(pickStories(rows.slice(0, 1), 'latest', [{ title: '头条' }]).length, 0)
})

test('issue attribution can be styled without losing text or treating commentary as a byline', () => {
  const input =
    '1. **[第一条](https://aihot.news/items/abc)**\n出处 · 北京时间 12 月 18 日 08:00\n\n下一段谈北京时间和具体实验。'
  const out = markdown(input, 'wiki/derived/daily-brief-2024-05-19.md', '日报')
  assert.match(out, /<p class="issue-byline">出处 · 北京时间 12 月 18 日 08:00<\/p>/)
  assert.match(out, /<p>下一段谈北京时间和具体实验。<\/p>/)
  assert.doesNotMatch(render(input), /issue-byline/)
})

test('a saved excerpt can move and span paragraphs, but ambiguity never picks an arbitrary occurrence', () => {
  const blocks = [
    { anchor: 'b1', text: '🌱 窗外的树，树下有凉风。' },
    { anchor: 'b2', text: ' 窗外的树，又开了花。' },
  ]
  const body = blocks.map((b) => b.text).join('')
  const locate = quoteLocator(blocks)
  const extract = (match) => body.slice(match.start, match.end)
  assert.equal(extract(locate('凉风。\n窗外的树', 'old')), '凉风。 窗外的树')
  assert.equal(locate('窗外的树', 'b2').start, body.lastIndexOf('窗外'))
  assert.equal(locate('窗外的树', 'stale'), undefined)
  assert.equal(locate('树', 'b1'), undefined)
  assert.equal(locate('窗外的树。', 'b1'), undefined)
  assert.equal(locate('  ', 'b2'), undefined)
  assert.equal(extract(locate('🌱 窗外的树')), '🌱 窗外的树')
})

test('notes render as inert text, with only supported link destinations', () => {
  const out = render(
    '<!-- private -->\n\n# 示例\n\n<script>text</script>\n\n[不跳转](file:///tmp/x) [[javascript:alert|不能执行]]\n\n[查证](https://example.org/a?x=1&y=2)'
  )
  assert.match(out, /&lt;script&gt;text&lt;\/script&gt;/)
  assert.doesNotMatch(out, /private|<script|javascript:|file:|<h2>示例/)
  assert.match(out, /href="https:\/\/example\.org\/a\?x=1&amp;y=2" target="_blank" rel="noreferrer noopener"/)
  assert.doesNotMatch(render('[转写](../../raw/audio/day.md) [未知](//remote.test)'), /<a /)
})

test('table links and lists preserve labels, code and read-only task markers', () => {
  const out = render(
    '| 条目 | 说明 |\n| --- | --- |\n| [[wiki/topics/one.md|原页]] | **文本** |\n\n- [ ] 检查\n- [x] 核实\n\n3. 第三项\n\n[材料](../sources/paper.md)\n\n[规则](../../AGENTS.md)'
  )
  assert.match(out, /<td><a href="#note\?p=wiki%2Ftopics%2Fone\.md"\s*>原页<\/a><\/td>/)
  assert.match(out, /<td><strong>文本<\/strong><\/td>/)
  assert.match(out, /aria-label="未勾选"/)
  assert.match(out, /aria-label="已勾选"/)
  assert.match(out, /<ol start="3">/)
  assert.match(out, /wiki%2Fsources%2Fpaper.md/)
  assert.match(out, /obsidian:\/\/open\?vault=vault&file=AGENTS.md/)
  assert.doesNotMatch(out, /<input/)
})

test('search keeps title matches above attached tasks and shows direct notes above weak guesses', () => {
  const project = { title: '我的棋谱', matched_via: ['title'] }
  const guess = { title: '软件需求', matched_via: ['local-vector'], partial: true }
  const note = { title: '整理棋局', direct: true }
  assert.deepEqual(mixResults([project, guess], [note], '棋'), [project, note, guess])
  assert.deepEqual(mixResults([guess], [note], '棋'), [note, guess])
  assert.deepEqual(mixResults([guess], [{ ...note, direct: false }], '棋')[0], guess)
  assert.deepEqual(mixResults([], [note], '棋'), [note])
})

test('what is remembered leads the search and loose matches never bury it', () => {
  const loose = Array.from({ length: 9 }, (_, n) => ({ title: '沾边的 ' + n, partial: true }))
  const page = { title: '正好说到的一页' }
  const rows = [
    { title: '群里提到', group: '每日汇总' },
    { title: '周一开课', group: '记着的事' },
    { title: '材料准备', group: '跟 AI 的对话' },
  ]
  const names = arrange([...loose, page, ...rows]).map((v) => v.title)
  assert.deepEqual(names.slice(0, 4), ['周一开课', '正好说到的一页', '群里提到', '材料准备'])
  assert.deepEqual(names.slice(4), ['沾边的 0', '沾边的 1', '沾边的 2', '沾边的 3'])
  // A remembered line with only some of the words is a hint, not an answer.
  const hint = { title: '上海到杭州', group: '记着的事', partial: true }
  assert.deepEqual(arrange([page, hint, rows[2], ...loose.slice(0, 1)]).map((v) => v.title),
    ['正好说到的一页', '材料准备', '上海到杭州', '沾边的 0'])
  // Until something else has been found the pages stay as they were ranked.
  const alone = [{ title: '甲', partial: true }, { title: '乙' }]
  assert.deepEqual(arrange(alone).map((v) => v.title), ['甲', '乙'])
})

test('a handoff keeps observation and availability dates distinct, personal drafts are opt-in', () => {
  const project = {
    title: '雨天记录',
    summary: '相册',
    vault_path: 'wiki/concepts/rain.md',
    next_step: '检查底片',
    events: [{ kind: '讨论', summary: '是否需要补光', day: '2024-05-01', known: '2024-05-04', evidence: null }],
  }
  const note = { kind: '想法', text: '试试偏振镜', created: '2024-05-09T15:01:00' }
  const text = projectBrief(project, '2024-05-10')
  assert.match(text, /2024-05-01（2024-05-04 可查）/)
  assert.match(text, /见私人入口/)
  assert.doesNotMatch(text, /试试偏振镜|undefined|null/)
  assert.match(projectBrief(project, '2024-05-10', [note]), /试试偏振镜/)
})

test('deadlines move out of active priorities without marking work complete', () => {
  const event = { kind: 'do', until: '2024-05-21 11:30' }
  const invitation = { kind: 'optional', until: '' }
  const reading = { kind: 'watch', until: '' }
  const issue = { today: '2024-05-21', time: '09:15', focus: { items: [event, invitation, reading] } }
  assert.deepEqual(priorityGroups(issue), { action: [event, invitation], watch: [reading], elapsed: [] })
  const after = priorityGroups({ ...issue, today: '2024-05-22', time: '00:05' })
  assert.deepEqual(after, { action: [invitation], watch: [reading], elapsed: [event] })
  assert.equal('done' in event, false)
})

test('reports keep nested bullets together while wiki blocks stay flat for saved positions', () => {
  const report = '- **群一**：周六去海边\n  - 集合时间待定\n  - 自带水\n  — 管理员\n- **群二**：外拍\n\n1. 先借书\n\n   记得带证件\n2. 再还书\n\n收尾一句。'
  const html = dispatchHTML(report)
  assert.equal(
    html,
    '<ul><li><strong>群一</strong>：周六去海边<ul><li>集合时间待定</li><li>自带水</li></ul><p>— 管理员</p></li><li><strong>群二</strong>：外拍</li></ul>' +
    '<ol start="1"><li>先借书<p>记得带证件</p></li><li>再还书</li></ol><p>收尾一句。</p>'
  )
  assert.equal(render('- 甲\n  - 乙\n- 丙'), '<ul><li>甲</li><li>乙</li><li>丙</li></ul>')
  assert.doesNotMatch(dispatchHTML('- 甲\n  - <img src=x onerror=alert(1)>'), /<img/)
  // An indented first line, a jump in depth and a change of marker must not lose text.
  assert.equal(
    dispatchHTML('  - 甲\n      - 乙\n   1. 丙\n   2. 丁\n- 戊\n\n'),
    '<ul><li>甲<ul><li>乙</li></ul><ol start="1"><li>丙</li><li>丁</li></ol></li><li>戊</li></ul>'
  )
})

const item = (changes = {}) => ({
  id: 'a'.repeat(12), kind: 'do', title: '续借两本书', detail: '本周五前可在线续借', until: '2026-12-21 21:00',
  from: [{ day: '2026-12-20', key: 'mail' }, { day: '2026-12-21', key: 'mail' }, { day: '2026-12-21', key: 'groups' }],
  days: 1, state: 'open', by: 'you', reason: '', recheck: false, excerpt: false, ...changes,
})
const issueFor = (focus = {}, changes = {}) => ({
  today: '2026-12-21', day: '2026-12-21', time: '10:00', rows: [],
  focus: { status: 'ready', written: '2026-12-21 09:15', partial: false, items: [], carry: [], handled: [], later: [], ...focus },
  ...changes,
})
S.home = { today: '2026-12-21', projects: [] }
S.desk = { readOnly: false, notes: [], saved: [], history: [] }
const page = (issue) => {
  today.dayHead(issue)
  return today.agenda()
}

test('deadlines read as today or tomorrow, then as a date', () => {
  for (const [until, text] of [
    ['', ''], ['2026-12-21 11:30', '今天 11:30'], ['2026-12-21 23:59', '今晚 23:59'],
    ['2026-12-22 09:00', '明天 09:00'], ['2026-12-22 18:00', '明晚 18:00'], ['2027-01-03 12:00', '01.03 12:00'],
  ]) assert.equal(today.deadline(until, '2026-12-21'), text)
})

test('handing an item to AI gives context and a stop before anything is sent', () => {
  const text = today.askPrompt(item(), '2026-12-21')
  assert.match(text, /续借两本书\n本周五前可在线续借\n截止：今晚 21:00\n来源：12\.20 邮件、12\.21 邮件、12\.21 微信群/)
  assert.match(text, /给我看过再做。$/)
  assert.doesNotMatch(text, /undefined|null|aaaaaaaaaaaa/)
  const short = today.askPrompt(item({ detail: '', until: '' }), '2026-12-21')
  assert.match(short, /：\n\n续借两本书\n来源：/)
  const prompt = continuePrompt({ title: '示例', progress: '接口跑通', next: '' })
  assert.match(prompt, /^接着做「示例」。/)
  assert.doesNotMatch(prompt, /下一步：|undefined|null/)
})

test('the day says what is left in plain words and never renders markup from a report', () => {
  const bad = '<img src=x onerror=alert(1)>'
  const html = page(issueFor({
    items: [item({ title: bad, detail: bad, days: 4, recheck: true }), item({ id: 'b'.repeat(12), until: '2026-12-21 09:00', title: '已经过去' })],
    carry: [item({ id: 'c'.repeat(12), title: '前天的事' })],
    handled: [item({ id: 'd'.repeat(12), state: 'done', by: 'report', reason: bad })],
    later: [item({ id: 'e'.repeat(12), state: 'later' })],
  }))
  assert.doesNotMatch(html, /<img/)
  for (const text of ['09:15 整理', '今晚 21:00 截止', '连续 4 天', '来源有更新', '前几天没处理完的 1 件', '时间已过 1 件', '已处理 1 件', '报告里已有结果', '明天再看 1 件'])
    assert.ok(html.includes(text), text)
  assert.ok(page(issueFor({ status: 'clear' })).includes('今天没有要处理的事。'))
  assert.ok(page(issueFor({ status: 'done' })).includes('今天的都处理完了。'))
  const partial = page(issueFor({ status: 'clear', partial: true, gaps: ['mail', 'canvas'], waiting: ['week'] }))
  assert.ok(partial.includes('读到的里面没有要处理的事。邮件、课程没读全，周报还没到。之后又有新内容，还没整理。'))
  assert.doesNotMatch(partial + page(issueFor({ status: 'done', partial: true })), /今天没有要处理|今天的都处理完了/)
  assert.ok(page(issueFor({ status: 'pending', written: '' }, { rows: [{ state: 'waiting', due: '08:30' }] })).includes('预计 08:30 起'))
})

test('earlier days and yesterday shown early in the morning cannot be marked', () => {
  const past = page(issueFor({ items: [item()] }, { day: '2026-12-20' }))
  const recap = page(issueFor({ status: 'recap', items: [item()] }))
  for (const html of [past, recap]) assert.doesNotMatch(html, /data-act="mark"|data-act="ask"/)
  assert.ok(past.includes('那天要处理的') && recap.includes('先看昨天的'))
  assert.match(page(issueFor({ items: [item()] })), /data-mark="done"[\s\S]*data-act="ask"[\s\S]*data-mark="later"[\s\S]*data-mark="mute"/)
})

test('the projects page shows what is remembered, where it came from and what it replaced', async () => {
  const chat = { day: '2026-05-01', key: 'chat', id: 'a'.repeat(24), title: '陶艺班的安排' }
  const line = (id, text, more = {}) => ({ id, text, day: '2026-05-01', from: [chat], ...more })
  const page = {
    projects: [{ project: 'book', title: '图书', page: 'wiki/concepts/book.md', progress: '在整理', next: '贴标签', day: '2026-05-01', refs: [], live: {} }],
    notes: [
      { subject: '图书', notes: [line('1'.repeat(12), '书架要留一层给地图')] },
      { subject: '陶艺班', notes: [line('2'.repeat(12), '<b>周一</b>开课', { before: [{ text: '周日开课', day: '2026-04-28' }], from: [{ day: '2026-05-01', key: 'groups' }] })] },
    ],
  }
  S.home = { today: '2026-05-02', projects: [], decisions: [] }
  S.desk = { readOnly: false, notes: [] }
  const html = projects.render(page, true)
  // A project keeps its own lines. Only the rest is listed below.
  assert.ok(html.indexOf('书架要留一层给地图') < html.indexOf('另外记着的'))
  assert.equal(html.match(/<h3>/g).length, 1)
  assert.match(html, /&lt;b&gt;周一&lt;\/b&gt;开课/)
  assert.match(html, /之前记的是「周日开课」/)
  assert.match(html, /href="#chats\?id=a{24}"[^>]*>陶艺班的安排</)
  assert.match(html, /href="#inbox\?day=2026-05-01&amp;source=groups">微信群</)
  assert.equal(html.match(/data-act="wrong"/g).length, 2)
  assert.doesNotMatch(projects.render(page, false), /data-act="wrong"/)
  assert.doesNotMatch(projects.render({ ...page, notes: [] }, true), /另外记着的/)
  // A window opened before the update still talks to the old service, which sends no notes.
  assert.match(projects.render({ projects: page.projects }, true), /贴标签/)
})

test('an item from a conversation links back to it and tells the AI where to look', () => {
  const chat = { day: '2026-05-01', key: 'chat', id: 'a'.repeat(24), title: '陶艺班的安排' }
  assert.match(today.originLink(chat), /href="#chats\?id=a{24}"/)
  const prompt = today.askPrompt({ title: '带上材料', detail: '', until: '', from: [chat] }, '2026-05-02')
  assert.match(prompt, /来源：05\.01 对话「陶艺班的安排」/)
})
