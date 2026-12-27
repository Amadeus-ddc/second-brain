import AppKit
import WebKit

// Drives the real shell through one ordinary session and writes what it saw. Never shipped.
// swiftc -D DESK_TEST DeskApp.swift Talk.swift tests/Drive.swift -o <vault>/.drive/desk
@main
enum Drive {
  static let desk = DeskApp()
  static let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "."
  static func say(_ text: String) {
    print(text)
    fflush(stdout)
  }
  static func pause(_ seconds: Double) async {
    try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
  }
  @MainActor static func until(_ seconds: Double, _ test: () -> Bool) async -> Bool {
    for _ in 0..<Int(seconds * 5) {
      if test() { return true }
      await pause(0.2)
    }
    return test()
  }
  @MainActor static func js(_ view: WKWebView, _ code: String) async -> String {
    let value = try? await view.callAsyncJavaScript(code, arguments: [:], in: nil, contentWorld: .page)
    return value.map { "\($0)" } ?? "（无返回）"
  }
  @MainActor static func shot(_ view: WKWebView, _ name: String) async {
    guard let image = try? await view.takeSnapshot(configuration: nil),
      let tiff = image.tiffRepresentation, let map = NSBitmapImageRep(data: tiff),
      let png = map.representation(using: .png, properties: [:])
    else { return say("  没拍到 \(name)") }
    try? png.write(to: URL(fileURLWithPath: out + "/" + name + ".png"))
  }
  @MainActor static func run() async {
    say("启动就绪 \(await until(20) { desk.ready && !desk.web.isHidden })")
    await pause(1.2)
    say("首页 " + (await js(desk.web, "return location.hash+' '+document.querySelector('#day-sum').innerText")))
    say("角标 \(NSApp.dockTile.badgeLabel ?? "无")")
    await shot(desk.web, "d-today")

    desk.command("talk")
    let start = Date()
    say("进对话 \(await until(25) { desk.talk.visible }) 用时 \(String(format: "%.1f", Date().timeIntervalSince(start))) 秒")
    await pause(2.5)
    say("对话页 " + (await js(desk.talk.view, "return location.pathname.slice(0,8)+' '+document.documentElement.dataset.themeId+' lang='+navigator.language+' 线程行 '+document.querySelectorAll('[data-thread-item]').length")))
    say("位置 \(desk.talk.view.frame) 焦点在对话 \(desk.window.firstResponder === desk.talk.view)")
    await shot(desk.talk.view, "d-talk")

    desk.command("search")
    say("搜索盖上来时对话让开 \(await until(3) { !desk.talk.visible })")
    _ = await js(desk.web, "document.querySelector('#panel').close()")
    say("关掉搜索后回来 \(await until(3) { desk.talk.visible })")

    desk.command("home")
    say("回到今天时对话收起 \(await until(3) { !desk.talk.visible })")
    await pause(1)
    say("交给 AI " + (await js(desk.web, "document.querySelector('.todo-item .ask').click(); return document.querySelector('.todo-item h3').innerText.length+' 字标题'")))
    say("  打开草稿 \(await until(10) { desk.talk.visible })")
    await pause(3)
    let text = await js(desk.talk.view, "return (document.querySelector('.composer-tiptap')||{}).innerText||''")
    say("  草稿字数 \(text.count)，含出处说明 \(text.contains("second-brain"))，已发送 " + (await js(desk.talk.view, "return document.querySelectorAll('[data-message-role=user]').length")))
    desk.window.makeFirstResponder(desk.talk.view)
    _ = (desk.talk.view as NSResponder).tryToPerform(#selector(NSResponder.insertText(_:)), with: "（中文输入测试）")
    await pause(0.6)
    say("  中文能输入 " + (await js(desk.talk.view, "return document.querySelector('.composer-tiptap').innerText.includes('中文输入测试')")))
    await shot(desk.talk.view, "d-draft")

    // Attaching a file goes through the system panel of this app, not the browser.
    _ = await js(desk.talk.view, "document.querySelector('input[type=file]')?.click(); return ''")
    say("  选文件的系统面板 \(await until(5) { desk.window.attachedSheet is NSOpenPanel })")
    if let panel = desk.window.attachedSheet as? NSOpenPanel { panel.cancel(nil) }
    _ = await until(3) { desk.window.attachedSheet == nil }
    let was = await js(desk.web, "return document.documentElement.dataset.theme")
    _ = await js(desk.web, "document.querySelector('[data-act=theme]').click()")
    await pause(1.2)
    say("  切换外观：书桌 \(was) → " + (await js(desk.web, "return document.documentElement.dataset.theme")) + "，对话 " + (await js(desk.talk.view, "return getComputedStyle(document.body).backgroundColor")))
    await shot(desk.talk.view, "d-night")
    _ = await js(desk.web, "document.querySelector('[data-act=theme]').click()")
    await pause(0.8)

    desk.window.performClose(nil)
    await pause(0.6)
    say("关窗后：窗口可见 \(desk.window.isVisible)，服务还在 \(desk.service?.isRunning == true)，角标 \(NSApp.dockTile.badgeLabel ?? "无")")
    _ = desk.applicationShouldHandleReopen(NSApp, hasVisibleWindows: false)
    await pause(0.5)
    say("点 Dock 图标：窗口可见 \(desk.window.isVisible)，对话还在 \(desk.talk.visible)")

    desk.service?.terminate()
    say("服务意外退出：对话让开 \(await until(5) { !desk.talk.visible && desk.web.isHidden })")
    _ = desk.perform(NSSelectorFromString("start"))
    say("  重新打开 \(await until(20) { desk.ready && !desk.web.isHidden })")

    let child = desk.service
    desk.command("home")
    await pause(0.8)
    say("退出")
    DispatchQueue.main.asyncAfter(deadline: .now() + 6) { say("  没有正常退出"); exit(2) }
    NotificationCenter.default.addObserver(forName: NSApplication.willTerminateNotification, object: nil, queue: nil) { _ in
      DispatchQueue.global().async {}
      say("  应用退出，服务进程 \(child?.processIdentifier ?? 0)")
    }
    NSApp.terminate(nil)
  }
  static func main() {
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    app.delegate = desk
    Task { @MainActor in await run() }
    app.run()
  }
}
