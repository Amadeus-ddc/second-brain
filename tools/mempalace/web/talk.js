import { $, S, api, host, icon, personal, panel, composer, toast } from './ui.js'

// T3 Code refuses to be framed by another page. The Mac app lays its own native view over
// this area. A browser window can only open it beside us.
const native = !!window.webkit?.messageHandlers?.desk
let waiting = ''

export function talk() {
  return `<div class="talk-stage" id="talk-stage">
    <div class="talk-wait">${icon('chats', 26)}
      <h1>对话</h1>
      <p>${native ? '正在打开对话…' : '对话由 T3 Code 提供，要先在电脑上装好并打开它。浏览器里会另开一页，用自己构建的 Mac 应用可以直接在这里聊。'}</p>
      <button type="button" class="primary" data-act="open-talk" ${native ? 'hidden' : ''}>${native ? '再试一次' : '打开对话 ' + icon('external', 16)}</button>
      <a class="text-btn quiet" href="#chats">以前的结论</a></div></div>`
}
const covered = () => panel.open || composer.open
export function sync() {
  if (!native || !personal) return
  const shown = S.route.view === 'talk' && !covered() && !S.locked
  host({ talk: shown ? 'show' : 'hide', top: $('#mast').offsetHeight })
}
export function mount(view) {
  if (view !== 'talk') return sync()
  sync()
  if (native && waiting) host({ talk: 'open', path: waiting })
  waiting = ''
}
async function beside(path) {
  const { origin } = await api('personal/talk')
  if (!origin) throw Error('没找到正在运行的 T3 Code，请先打开它。')
  window.open(origin + path, '_blank', 'noopener')
}
// Opens a draft for the reader to check. Nothing is ever sent from here.
export function handOver(prompt) {
  const path = '/new?' + new URLSearchParams({ prompt: prompt.slice(0, 7800) })
  if (!native) return beside(path).then(() => toast('已在 T3 Code 里打开草稿，看过再发'))
  waiting = path
  if (S.route.view === 'talk') mount('talk')
  else location.hash = 'talk'
}
export function handle(btn) {
  if (btn.dataset.act !== 'open-talk') return
  if (!native) return beside('/')
  btn.hidden = true
  $('.talk-wait p').textContent = '正在打开对话…'
  host({ talk: 'retry', top: $('#mast').offsetHeight })
}
export function setup() {
  if (!native || !personal) return
  window.addEventListener('desk-talk', (e) => {
    const p = $('.talk-wait p')
    if (!p) return
    p.textContent = e.detail
    $('.talk-wait .primary').hidden = false
  })
  new ResizeObserver(sync).observe($('#mast'))
  for (const dialog of [panel, composer])
    new MutationObserver(sync).observe(dialog, { attributes: true, attributeFilter: ['open'] })
}
