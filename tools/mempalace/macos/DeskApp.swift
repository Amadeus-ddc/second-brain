import AppKit
import WebKit

// A thin macOS shell. The desktop and browser use exactly the same local service.
final class DeskApp: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate,
  WKScriptMessageHandler
{
  // Visible to tests/Drive.swift, which exercises the real window.
  var window: NSWindow!
  var web: WKWebView!
  var service: Process?
  private var address: URL?
  private var message = NSTextField(wrappingLabelWithString: "正在打开本机书桌…")
  private var spinner = NSProgressIndicator()
  private var retry = NSButton()
  private var loading = NSStackView()
  var ready = false
  private var closing = false
  private var awaitingQuit = false
  private var quitCheck = 0
  private var pending: String?
  var talk: Talk!
  private var poll: Timer?
  private let root = Bundle.main.bundleURL.deletingLastPathComponent()

  func applicationDidFinishLaunching(_ notification: Notification) {
    installMenus()
    let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1350, height: 900)
    let width = max(720, min(1340, screen.width - 70))
    let height = max(520, min(940, screen.height - 58))
    window = NSWindow(
      contentRect: NSRect(x: 0, y: 0, width: width, height: height),
      styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
      backing: .buffered, defer: false)
    window.title = "第二大脑"
    window.minSize = NSSize(width: 540, height: 480)
    window.isReleasedWhenClosed = false
    window.titlebarAppearsTransparent = true
    window.titleVisibility = .hidden
    window.delegate = self
    window.center()
    window.setFrameAutosaveName("ReadingDesk")
    updateAppearance(
      dark: NSApp.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua)
    let config = WKWebViewConfiguration()
    config.websiteDataStore = .nonPersistent()
    config.userContentController.add(self, name: "desk")
    web = WKWebView(frame: .zero, configuration: config)
    web.allowsBackForwardNavigationGestures = true
    web.navigationDelegate = self
    web.underPageBackgroundColor = window.backgroundColor
    if let host = window.contentView {
      host.addSubview(web)
      web.translatesAutoresizingMaskIntoConstraints = false
      NSLayoutConstraint.activate([
        web.leadingAnchor.constraint(equalTo: host.leadingAnchor),
        web.trailingAnchor.constraint(equalTo: host.trailingAnchor),
        web.topAnchor.constraint(equalTo: host.safeAreaLayoutGuide.topAnchor),
        web.bottomAnchor.constraint(equalTo: host.bottomAnchor),
      ])
      spinner.style = .spinning
      spinner.controlSize = .regular
      spinner.isDisplayedWhenStopped = false
      retry = NSButton(title: "重新打开", target: self, action: #selector(start))
      message.alignment = .center
      message.font = NSFont.systemFont(ofSize: 15)
      message.textColor = .secondaryLabelColor
      loading = NSStackView(views: [spinner, message, retry])
      loading.orientation = .vertical
      loading.spacing = 18
      loading.alignment = .centerX
      loading.translatesAutoresizingMaskIntoConstraints = false
      host.addSubview(loading)
      NSLayoutConstraint.activate([
        loading.centerXAnchor.constraint(equalTo: host.centerXAnchor),
        loading.centerYAnchor.constraint(equalTo: host.centerYAnchor),
        loading.widthAnchor.constraint(lessThanOrEqualToConstant: 410),
      ])
    }
    if let host = window.contentView {
      talk = Talk(
        host: host,
        failed: { [weak self] reason in self?.tell("desk-talk", reason) },
        shown: { [weak self] in self?.window.invalidateCursorRects(for: host) })
      let dark = NSApp.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
      talk.appearance(dark: dark, background: window.backgroundColor)
    }
    window.makeKeyAndOrderFront(nil)
    #if !DESK_TEST
      NSApp.activate(ignoringOtherApps: true)
    #endif
    start()
    // The page stops asking while the window is hidden. The Dock still needs the number.
    poll = Timer.scheduledTimer(withTimeInterval: 600, repeats: true) { [weak self] _ in
      self?.countOpen()
    }
    NSWorkspace.shared.notificationCenter.addObserver(
      self, selector: #selector(countOpen), name: NSWorkspace.didWakeNotification, object: nil)
  }

  private func badge(_ count: Int) {
    NSApp.dockTile.badgeLabel = count > 0 ? String(min(count, 99)) : nil
  }

  /// Same keys as the page. Only the number comes back, never the text.
  @objc private func countOpen() {
    guard ready, let base = address, let key = base.fragment?.dropFirst(5) else { return }
    let root = URL(string: "/", relativeTo: base)!
    URLSession.shared.dataTask(with: root) { [weak self] data, _, _ in
      let page = data.map { String(decoding: $0, as: UTF8.self) } ?? ""
      guard let mark = page.range(of: "name=\"library-key\" content=\"") else { return }
      let token = String(page[mark.upperBound...].prefix(while: { $0 != "\"" }))
      var request = URLRequest(url: URL(string: "/api/personal/badge", relativeTo: base)!)
      request.setValue(token, forHTTPHeaderField: "X-Library-Key")
      request.setValue(String(key), forHTTPHeaderField: "X-Inbox-Key")
      URLSession.shared.dataTask(with: request) { data, _, _ in
        guard let data = data,
          let info = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let count = info["open"] as? Int
        else { return }
        DispatchQueue.main.async { self?.badge(count) }
      }.resume()
    }.resume()
  }

  private func tell(_ event: String, _ text: String) {
    web.callAsyncJavaScript(
      "window.dispatchEvent(new CustomEvent(name,{detail: text}))",
      arguments: ["name": event, "text": text], in: nil, in: .page, completionHandler: nil)
  }

  @objc private func start() {
    stop()
    ready = false
    loading.isHidden = false
    message.stringValue = "正在核对本地索引…"
    web.isHidden = true
    retry.isHidden = true
    spinner.startAnimation(nil)
    let executable = root.appendingPathComponent("brain")
    guard FileManager.default.isExecutableFile(atPath: executable.path) else {
      failure("请将“第二大脑.app”放回与 brain、wiki、tools 同级的项目文件夹。")
      return
    }
    let process = Process()
    process.executableURL = executable
    process.currentDirectoryURL = root
    process.arguments = ["serve", "--desktop", "--inbox"]
    var env = ProcessInfo.processInfo.environment
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + (env["PATH"] ?? "/usr/bin:/bin")
    env["PYTHONUTF8"] = "1"
    process.environment = env
    process.standardError = FileHandle.nullDevice
    let pipe = Pipe()
    process.standardOutput = pipe
    process.terminationHandler = { [weak self] child in
      DispatchQueue.main.async {
        guard let self = self, child === self.service, !self.closing else { return }
        self.failure("无法启动。请确认项目目录可读，或用“打开第二大脑.command”查看启动信息。")
      }
    }
    self.service = process
    do {
      try process.run()
    } catch {
      failure("无法启动本机服务，请检查项目所在目录的访问权限。")
      return
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in
      guard let self = self, self.service === process, self.address == nil, process.isRunning else {
        return
      }
      self.message.stringValue = "正在打开本地笔记。第一次打开项目时，macOS 可能询问“文稿”文件夹访问权限。你可以自行决定是否允许，或关闭此窗口。"
    }
    // Only accept a loopback address printed by this child, never an arbitrary URL.
    DispatchQueue.global(qos: .userInitiated).async { [weak self] in
      var line = Data()
      let channel = pipe.fileHandleForReading
      while line.count < 512 && !line.contains(10) {
        let chunk = channel.availableData
        if chunk.isEmpty { break }
        line.append(chunk)
      }
      let value = String(decoding: line.prefix(while: { $0 != 10 }), as: UTF8.self)
      DispatchQueue.main.async { [weak self] in
        guard let self = self, self.service === process, !self.closing else { return }
        guard let url = URL(string: value), url.scheme == "http", url.host == "127.0.0.1",
          let port = url.port, port > 0, port < 65536, url.path == "/", url.user == nil,
          url.password == nil, url.query == nil,
          url.fragment?.range(of: "^desk=[a-zA-Z0-9_-]{43}$", options: .regularExpression) != nil
        else {
          self.failure("未能连接本机书桌。请重试，或在项目目录执行 ./brain check。")
          return
        }
        self.address = url
        self.web.load(
          URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 18))
      }
    }
  }

  private func stop() {
    let child = service
    service = nil
    address = nil
    if let child = child, child.isRunning { child.terminate() }
  }

  private func failure(_ reason: String) {
    ready = false
    // The conversation lies on top and would cover the message and the button.
    talk?.hide()
    spinner.stopAnimation(nil)
    loading.isHidden = false
    web.isHidden = true
    message.stringValue = reason
    retry.isHidden = false
  }

  private func local(_ url: URL) -> Bool {
    guard let origin = address else { return false }
    return origin.host == url.host && origin.scheme == url.scheme && origin.port == url.port
  }

  func webView(
    _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
  ) {
    guard let url = action.request.url else {
      decisionHandler(.cancel)
      return
    }
    if local(url) && url.path == "/" {
      if action.targetFrame == nil {
        decisionHandler(.cancel)
        web.load(URLRequest(url: url))
      } else {
        decisionHandler(.allow)
      }
      return
    }
    decisionHandler(.cancel)
    if action.navigationType == .linkActivated,
      url.scheme == "https" || url.scheme == "http"
        || (url.scheme == "obsidian" && url.host == "open")
    {
      NSWorkspace.shared.open(url)
    }
  }

  func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
    guard !closing else { return }
    loading.isHidden = true
    spinner.stopAnimation(nil)
    web.isHidden = false
    window.makeFirstResponder(web)
  }

  func webView(
    _ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
    withError error: Error
  ) {
    if !closing && (error as NSError).code != NSURLErrorCancelled {
      failure("本机连接中断，请重新打开。")
    }
  }

  func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
    if !closing { failure("阅读窗口已停止响应。已保存的手记和书签仍在本地。") }
  }

  private func updateAppearance(dark: Bool) {
    // Keep the system appearance intact for the automatic setting in the web view.
    window.backgroundColor =
      dark
      ? NSColor(srgbRed: 20 / 255, green: 29 / 255, blue: 27 / 255, alpha: 1)
      : NSColor(srgbRed: 250 / 255, green: 249 / 255, blue: 245 / 255, alpha: 1)
    web?.underPageBackgroundColor = window.backgroundColor
    talk?.appearance(dark: dark, background: window.backgroundColor)
  }

  func userContentController(
    _ controller: WKUserContentController, didReceive event: WKScriptMessage
  ) {
    guard event.frameInfo.isMainFrame, let url = event.frameInfo.request.url, local(url) else {
      return
    }
    if let info = event.body as? [String: Any] {
      if let count = info["badge"] as? Int { badge(count) }
      let height = CGFloat((info["top"] as? Double) ?? 61)
      switch info["talk"] as? String {
      case "show": talk.show(below: height)
      case "hide": if talk.visible { window.makeFirstResponder(web) }; talk.hide()
      case "open": if let path = info["path"] as? String { talk.open(draft: path) }
      case "retry": talk.retry()
      default: break
      }
      return
    }
    guard let text = event.body as? String else { return }
    switch text {
    case "ready":
      ready = true
      countOpen()
      if let shortcut = pending {
        pending = nil
        command(shortcut)
      }
    case "night", "paper": updateAppearance(dark: text == "night")
    case "unsaved":
      guard awaitingQuit else { return }
      let alert = NSAlert()
      alert.messageText = "还有手记没有保存"
      alert.informativeText = "退出会丢失本窗口中未保存的草稿。回到随手记可继续编辑并逐条保存。"
      alert.addButton(withTitle: "继续编辑")
      alert.addButton(withTitle: "放弃草稿并退出")
      alert.beginSheetModal(for: window) { [weak self] choice in
        guard let self = self else { return }
        if choice == .alertSecondButtonReturn {
          self.completeQuit(true)
        } else {
          self.completeQuit(false)
          self.command("resume")
        }
      }
    case "writing":
      if awaitingQuit { completeQuit(false) }
    case "flushed":
      if awaitingQuit { completeQuit(true) }
    default: break
    }
  }

  private func makeMenu(_ title: String, in bar: NSMenu) -> NSMenu {
    let item = bar.addItem(withTitle: title, action: nil, keyEquivalent: "")
    let menu = NSMenu(title: title)
    item.submenu = menu
    return menu
  }

  private func add(_ menu: NSMenu, _ title: String, _ cmd: String, _ key: String = "") {
    let item = menu.addItem(withTitle: title, action: #selector(menuAction(_:)), keyEquivalent: key)
    item.target = self
    item.representedObject = cmd
  }

  private func installMenus() {
    let bar = NSMenu()
    let app = makeMenu("第二大脑", in: bar)
    app.addItem(
      withTitle: "关于第二大脑", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
      keyEquivalent: "")
    app.addItem(.separator())
    add(app, "偏好设置…", "preferences", ",")
    app.addItem(.separator())
    app.addItem(withTitle: "隐藏第二大脑", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
    app.addItem(
      withTitle: "退出第二大脑", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    let file = makeMenu("前往", in: bar)
    add(file, "记一条…", "compose", "n")
    add(file, "搜索…", "search", "k")
    add(file, "重新读取", "refresh", "r")
    file.addItem(.separator())
    for (i, pair) in [
      ("今天", "home"), ("对话", "talk"), ("项目", "projects"), ("资料库", "library"),
      ("AI 日报", "review"), ("手记", "notes"), ("收藏", "saved"),
    ].enumerated() {
      add(file, pair.0, pair.1, String(i + 1))
    }
    file.addItem(.separator())
    file.addItem(
      withTitle: "收起窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
    let edit = makeMenu("编辑", in: bar)
    for (title, name, key) in [
      ("撤销", "undo:", "z"), ("重做", "redo:", "Z"), ("剪切", "cut:", "x"), ("复制", "copy:", "c"),
      ("粘贴", "paste:", "v"), ("全选", "selectAll:", "a"),
    ] {
      edit.addItem(withTitle: title, action: Selector(name), keyEquivalent: key)
    }
    let read = makeMenu("阅读", in: bar)
    add(read, "后退", "back", "[")
    add(read, "前进", "forward", "]")
    add(read, "在文中查找…", "find", "f")
    add(read, "专注阅读", "focus", "d")
    add(read, "增大字号", "larger", "=")
    add(read, "减小字号", "smaller", "-")
    let win = makeMenu("窗口", in: bar)
    win.addItem(
      withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
    win.addItem(withTitle: "缩放", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
    NSApp.windowsMenu = win
    NSApp.mainMenu = bar
  }

  func applicationDockMenu(_ sender: NSApplication) -> NSMenu? {
    let menu = NSMenu()
    add(menu, "今天", "home")
    add(menu, "对话", "talk")
    add(menu, "记一条…", "compose")
    add(menu, "搜索…", "search")
    return menu
  }

  @objc private func menuAction(_ item: NSMenuItem) {
    if let value = item.representedObject as? String {
      if window.isMiniaturized { window.deminiaturize(nil) }
      window.makeKeyAndOrderFront(nil)
      NSApp.activate(ignoringOtherApps: true)
      command(value)
    }
  }

  func command(_ name: String) {
    if !ready {
      pending = name
      return
    }
    if talk.visible && ["back", "forward", "refresh"].contains(name) {
      if name == "back" { talk.back() } else if name == "forward" { talk.forward() } else { talk.reload() }
      return
    }
    if name == "back" {
      if web.canGoBack { web.goBack() }
      return
    }
    if name == "forward" {
      if web.canGoForward { web.goForward() }
      return
    }
    guard let url = web.url, local(url) else { return }
    web.callAsyncJavaScript(
      "window.dispatchEvent(new CustomEvent('desk-command',{detail: command}))",
      arguments: ["command": name], in: nil, in: .page, completionHandler: nil)
  }

  // Closing only puts the window away. The service, a conversation in progress and the number
  // in the Dock all stay. ⌘Q still quits, and still asks about unsaved notes.
  func windowShouldClose(_ sender: NSWindow) -> Bool {
    if closing { return true }
    guard ready, service?.isRunning == true else {
      NSApp.terminate(nil)
      return false
    }
    sender.orderOut(nil)
    countOpen()
    return false
  }

  func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows visible: Bool) -> Bool {
    if !visible { window.makeKeyAndOrderFront(nil) }
    return true
  }

  private func completeQuit(_ yes: Bool) {
    guard awaitingQuit else { return }
    awaitingQuit = false
    closing = yes
    NSApp.reply(toApplicationShouldTerminate: yes)
  }

  func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
    if closing || !ready || service?.isRunning != true || web.isHidden { return .terminateNow }
    // The question about unsaved notes needs a window to appear in.
    if !window.isVisible { window.orderFront(nil) }
    if awaitingQuit { return .terminateLater }
    awaitingQuit = true
    quitCheck += 1
    let attempt = quitCheck
    command("quit")
    // A crashed web-content process must never trap the user in the app.
    DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in
      guard let self = self, self.awaitingQuit, self.quitCheck == attempt,
        self.window.attachedSheet == nil
      else { return }
      self.completeQuit(true)
    }
    return .terminateLater
  }

  func applicationWillTerminate(_ notification: Notification) {
    closing = true
    poll?.invalidate()
    NSApp.dockTile.badgeLabel = nil
    web.configuration.userContentController.removeScriptMessageHandler(forName: "desk")
    talk.close()
    stop()
  }
}
#if !DESK_TEST
@main
enum Launch {
  static let delegate = DeskApp()
  static func main() {
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    app.delegate = delegate
    app.run()
  }
}
#endif
