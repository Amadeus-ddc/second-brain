import assert from 'node:assert/strict'
import test from 'node:test'
import { dispatchHTML, leads, markdown, mixResults, pickStories, priorityGroups, projectBrief, quoteLocator } from '../web/reading.js'

const render = (s) => markdown(s, 'wiki/derived/sample.md', '示例')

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
