import AppKit
import WebKit

// The conversation page. T3 Code already runs on this Mac and serves its own interface on
// loopback, but refuses to be framed by another page. So it gets a native view of its own,
// laid below the desk's navigation, with its own persistent sign-in.
final class Talk: NSObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
  private static let bundle = "com.t3tools.t3code"
  // Enough to chat, run agents and read files. Managing devices or remote access stays in T3 Code.
  private static let scopes = [
    "orchestration:read", "orchestration:operate", "settings:write", "preview:operate",
    "diagnostics:read", "terminal:read", "terminal:operate", "source-control:write",
    "filesystem:read", "filesystem:write", "relay:read", "access:read",
  ]
  private let home = FileManager.default.homeDirectoryForCurrentUser
  private let failed: (String) -> Void
  private let shown: () -> Void
  var view: WKWebView!
  private var top: NSLayoutConstraint!
  private var watch: NSKeyValueObservation?
  private var origin: URL?
  private var wanted = false
  private var paired = 0
  private var opening = false
  private var usable = false
  private var signing = false
  private var draft: String?
  private var login: Process?

  init(host: NSView, failed: @escaping (String) -> Void, shown: @escaping () -> Void) {
    self.failed = failed
    self.shown = shown
    super.init()
    let config = WKWebViewConfiguration()
    config.websiteDataStore = .default()
    config.userContentController.addUserScript(
      WKUserScript(source: Talk.theme, injectionTime: .atDocumentStart, forMainFrameOnly: true))
    view = WKWebView(frame: .zero, configuration: config)
    view.navigationDelegate = self
    view.uiDelegate = self
    view.allowsBackForwardNavigationGestures = true
    view.isHidden = true
    host.addSubview(view)
    view.translatesAutoresizingMaskIntoConstraints = false
    top = view.topAnchor.constraint(equalTo: host.safeAreaLayoutGuide.topAnchor, constant: 61)
    NSLayoutConstraint.activate([
      top, view.leadingAnchor.constraint(equalTo: host.leadingAnchor),
      view.trailingAnchor.constraint(equalTo: host.trailingAnchor),
      view.bottomAnchor.constraint(equalTo: host.bottomAnchor),
    ])
    watch = view.observe(\.url) { [weak self] _, _ in
      DispatchQueue.main.async { self?.moved() }
    }
  }

  var visible: Bool { !view.isHidden }

  func appearance(dark: Bool, background: NSColor) {
    view.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
    view.underPageBackgroundColor = background
  }

  func show(below height: CGFloat) {
    if height > 20 && height < 200 { top.constant = height }
    wanted = true
    if usable { reveal() }
    check {}
  }

  func hide() {
    wanted = false
    view.isHidden = true
  }

  /// A draft only. T3 Code never sends a prompt that arrives in a link.
  func open(draft path: String) {
    guard path.hasPrefix("/new?"), path.utf8.count < 60_000 else { return }
    draft = path
    check { [weak self] in self?.loadDraft() }
  }

  func retry() {
    paired = 0
    opening = false
    usable = false
    wanted = true
    open()
  }

  /// The one-time sign-in helper must not outlive the app.
  func close() {
    if let process = login, process.isRunning { process.terminate() }
    login = nil
  }

  func reload() { view.reload() }
  func back() { if view.canGoBack { view.goBack() } }
  func forward() { if view.canGoForward { view.goForward() } }

  private func reveal() {
    guard wanted else { return }
    view.isHidden = false
    view.window?.makeFirstResponder(view)
    shown()
  }

  private func loadDraft() {
    guard let path = draft, let base = origin, let url = URL(string: path, relativeTo: base) else {
      return
    }
    draft = nil
    view.load(URLRequest(url: url))
  }

  // MARK: Finding and starting the local service

  private func runtime() -> URL? {
    let file = home.appendingPathComponent(".t3/userdata/server-runtime.json")
    guard let data = try? Data(contentsOf: file), data.count < 65536,
      let info = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
      let text = info["origin"] as? String,
      text.range(of: "^http://127\\.0\\.0\\.1:[0-9]{4,5}$", options: .regularExpression) != nil
    else { return nil }
    return URL(string: text)
  }

  /// Any program can take over a port once T3 Code has quit. Only its own description counts.
  private func answers(_ url: URL, _ done: @escaping (Bool) -> Void) {
    fetch(url.appendingPathComponent(".well-known/t3/environment")) { [weak self] data in
      let info = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
      if info?["environmentId"] is String { return done(true) }
      // Another version may describe itself elsewhere. Its page still carries its own keys.
      self?.fetch(url) { page in
        done(page.map { String(decoding: $0, as: UTF8.self).contains("t3code:") } ?? false)
      }
    }
  }

  private func fetch(_ url: URL, _ done: @escaping (Data?) -> Void) {
    let request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 2)
    URLSession.shared.dataTask(with: request) { data, response, _ in
      let found = (response as? HTTPURLResponse)?.statusCode == 200 ? data : nil
      DispatchQueue.main.async { done(found) }
    }.resume()
  }

  /// T3 Code may have quit or moved to another port since this page was opened.
  private func check(_ then: @escaping () -> Void) {
    guard usable, let url = runtime(), url == origin else {
      usable = false
      return open()
    }
    answers(url) { [weak self] alive in
      guard let self = self else { return }
      if alive { return then() }
      self.usable = false
      self.open()
    }
  }

  private func open() {
    guard !opening else { return }
    opening = true
    guard let url = runtime() else { return launch() }
    answers(url) { [weak self] alive in
      guard let self = self else { return }
      if alive { self.connect(url) } else { self.launch() }
    }
  }

  private func connect(_ url: URL) {
    if origin != url { usable = false }
    origin = url
    view.load(URLRequest(url: url))
  }

  private func launch() {
    guard let app = NSWorkspace.shared.urlForApplication(withBundleIdentifier: Talk.bundle) else {
      return stop("这台 Mac 上没有找到 T3 Code，装好后再打开对话。")
    }
    let options = NSWorkspace.OpenConfiguration()
    options.activates = false
    options.hides = true
    NSWorkspace.shared.openApplication(at: app, configuration: options) { [weak self] _, error in
      DispatchQueue.main.async {
        guard let self = self else { return }
        if error != nil { return self.stop("没能在后台打开 T3 Code，请手动打开它再试。") }
        self.wait(30)
      }
    }
  }

  private func wait(_ left: Int) {
    guard left > 0 else { return stop("T3 Code 已打开，但还没准备好。过一会儿再试。") }
    DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
      guard let self = self else { return }
      guard let url = self.runtime() else { return self.wait(left - 1) }
      self.answers(url) { alive in if alive { self.connect(url) } else { self.wait(left - 1) } }
    }
  }

  private func stop(_ reason: String) {
    opening = false
    signing = false
    usable = false
    view.isHidden = true
    failed(reason)
  }

  // MARK: Signing in once

  private func moved() {
    guard let url = view.url, local(url) else { return }
    if url.path == "/pair" {
      usable = false
      view.isHidden = true
      // Leave a page that still holds its one-time code alone while it signs in.
      if url.fragment?.contains("token=") != true && !view.isLoading && !signing { pair() }
    } else if !view.isLoading {
      ready()
    }
  }

  private func ready() {
    opening = false
    signing = false
    usable = true
    if draft != nil { loadDraft() }
    reveal()
  }

  private static let refused = "没能登录到本机的 T3 Code，请先打开一次 T3 Code 再试。"

  private func pair() {
    guard paired < 2, let base = origin else { return stop(Talk.refused) }
    paired += 1
    signing = true
    let tool = home.appendingPathComponent(".t3/bin/t3")
    guard FileManager.default.isExecutableFile(atPath: tool.path) else {
      return stop("没有找到 T3 Code 的命令行工具，请更新 T3 Code 后再试。")
    }
    let process = Process()
    process.executableURL = tool
    process.arguments =
      [
        "auth", "pairing", "create", "--base-url", base.absoluteString, "--label", "第二大脑",
        "--ttl", "2m", "--json",
      ] + Talk.scopes.flatMap { ["--scope", $0] }
    var env = ProcessInfo.processInfo.environment
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + (env["PATH"] ?? "/usr/bin:/bin")
    process.environment = env
    process.standardError = FileHandle.nullDevice
    let pipe = Pipe()
    process.standardOutput = pipe
    login = process
    // A command that hangs would otherwise leave the page waiting for good.
    DispatchQueue.main.asyncAfter(deadline: .now() + 15) { if process.isRunning { process.terminate() } }
    DispatchQueue.global(qos: .userInitiated).async { [weak self] in
      // The one-time link stays in memory. It is never logged or shown.
      var data = Data()
      if (try? process.run()) != nil {
        data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
      }
      let info = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
      let link = (info?["pairUrl"] as? String).flatMap(URL.init(string:))
      DispatchQueue.main.async {
        guard let self = self else { return }
        self.login = nil
        guard let link = link, self.local(link), link.path == "/pair",
          var parts = URLComponents(url: link, resolvingAgainstBaseURL: false)
        else { return self.stop(Talk.refused) }
        // We are already on /pair. Without a new query this would only change the fragment,
        // and the page would never read the code.
        parts.queryItems = [URLQueryItem(name: "from", value: "desk\(self.paired)")]
        if let url = parts.url { self.view.load(URLRequest(url: url)) }
        let attempt = self.paired
        DispatchQueue.main.asyncAfter(deadline: .now() + 8) { [weak self] in
          guard let self = self, self.signing, self.paired == attempt else { return }
          self.signing = false
          // Still on the sign-in page. A code left in the address was not accepted.
          if self.view.url?.path == "/pair" { self.pair() } else { self.moved() }
        }
      }
    }
  }

  // MARK: Staying on this Mac

  private func local(_ url: URL) -> Bool {
    guard let base = origin else { return false }
    return url.scheme == base.scheme && url.host == base.host && url.port == base.port
  }

  private func outside(_ url: URL) {
    if ["http", "https", "mailto", "vscode", "cursor", "zed", "obsidian"].contains(url.scheme ?? "") {
      NSWorkspace.shared.open(url)
    }
  }

  func webView(
    _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
  ) {
    guard let url = action.request.url else { return decisionHandler(.cancel) }
    if action.shouldPerformDownload { return decisionHandler(.download) }
    let frame = action.targetFrame
    if frame?.isMainFrame == false || ["about", "blob", "data"].contains(url.scheme ?? "") {
      // Sandboxed previews inside a conversation keep working.
      return decisionHandler(frame == nil ? .cancel : .allow)
    }
    if local(url) && frame != nil { return decisionHandler(.allow) }
    decisionHandler(.cancel)
    if action.navigationType == .linkActivated || frame == nil { outside(url) }
  }

  func webView(
    _ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
    decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
  ) {
    decisionHandler(response.canShowMIMEType ? .allow : .download)
  }

  func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
    // The app decides its first screen after loading. Give it a moment before showing it.
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in self?.moved() }
  }

  func webView(
    _ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
    withError error: Error
  ) {
    if (error as NSError).code != NSURLErrorCancelled {
      stop("和 T3 Code 的连接断了，它可能刚退出或正在更新。")
    }
  }

  func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
    usable = false
    if wanted { retry() }
  }

  // MARK: What a browser window would normally provide

  func webView(
    _ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
    for action: WKNavigationAction, windowFeatures: WKWindowFeatures
  ) -> WKWebView? {
    if let url = action.request.url {
      if local(url) { view.load(URLRequest(url: url)) } else { outside(url) }
    }
    return nil
  }

  func webView(
    _ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
    initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void
  ) {
    let panel = NSOpenPanel()
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection
    panel.canChooseDirectories = parameters.allowsDirectories
    guard let window = view.window else { return completionHandler(nil) }
    panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
  }

  private func ask(_ text: String, cancel: Bool, field: NSTextField? = nil, _ done: @escaping (Bool) -> Void) {
    let alert = NSAlert()
    alert.messageText = text
    alert.accessoryView = field
    alert.addButton(withTitle: "好")
    if cancel { alert.addButton(withTitle: "取消") }
    guard let window = view.window else { return done(false) }
    alert.beginSheetModal(for: window) { done($0 == .alertFirstButtonReturn) }
  }

  func webView(
    _ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
    initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void
  ) { ask(message, cancel: false) { _ in completionHandler() } }

  func webView(
    _ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
    initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void
  ) { ask(message, cancel: true, completionHandler) }

  func webView(
    _ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
    defaultText: String?, initiatedByFrame frame: WKFrameInfo,
    completionHandler: @escaping (String?) -> Void
  ) {
    let field = NSTextField(string: defaultText ?? "")
    field.frame = NSRect(x: 0, y: 0, width: 280, height: 24)
    ask(prompt, cancel: true, field: field) { completionHandler($0 ? field.stringValue : nil) }
  }

  func webView(
    _ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
    initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
    decisionHandler: @escaping (WKPermissionDecision) -> Void
  ) { decisionHandler(type == .microphone && frame.isMainFrame ? .prompt : .deny) }

  func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload)
  { download.delegate = self }
  func webView(
    _ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload
  ) { download.delegate = self }

  func download(
    _ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
    completionHandler: @escaping (URL?) -> Void
  ) {
    let folder = home.appendingPathComponent("Downloads")
    let name = (suggestedFilename as NSString).lastPathComponent
    let stem = (name as NSString).deletingPathExtension
    let kind = (name as NSString).pathExtension
    var target = folder.appendingPathComponent(name.isEmpty ? "下载" : name)
    var n = 2
    while FileManager.default.fileExists(atPath: target.path) {
      target = folder.appendingPathComponent("\(stem) \(n)" + (kind.isEmpty ? "" : "." + kind))
      n += 1
    }
    completionHandler(target)
  }

  // The desk's paper, ink and green, for this window only. T3 Code elsewhere keeps its look,
  // and a theme chosen inside this window is left alone.
  private static let theme = """
    (() => {
      if (location.hostname !== '127.0.0.1') return
      const make = (c) => ({
        canvas: c.paper, chrome: c.paper, toolbar: c.paper, toolbarForeground: c.ink,
        toolbarBorder: c.line, toolbarControl: c.soft, toolbarControlForeground: c.ink,
        toolbarControlHover: c.tint, surface: c.sheet, surfaceRaised: c.sheet,
        surfaceOverlay: c.sheet, text: c.ink, textMuted: c.quiet, border: c.line, input: c.rule,
        focus: c.green2, accent: c.button, accentForeground: c.onButton, secondary: c.soft,
        secondaryForeground: c.ink, muted: c.soft, mutedForeground: c.quiet, placeholder: c.quiet,
        secondaryLabel: c.quiet, iconMuted: c.quiet, error: c.accent, errorForeground: c.accent,
        errorSurface: c.warm, warning: c.accent, warningForeground: c.accent, warningSurface: c.warm,
        update: c.green2, updateForeground: c.green2, updateSurface: c.tint, accentSurface: c.tint,
        accentSurfaceForeground: c.green, messageSurface: c.tint, messageForeground: c.ink,
        messageAction: c.soft, messageActionForeground: c.ink, messageActionHover: c.tint,
        codeBackground: c.soft, codeForeground: c.ink, searchMatchBackground: c.mark,
        searchMatchForeground: c.ink, searchMatchActiveBackground: c.sun,
        searchMatchActiveForeground: c.ink, sidebar: c.side, sidebarForeground: c.ink,
        sidebarMutedForeground: c.quiet, sidebarControlSurface: c.sheet, sidebarRowHover: c.soft,
        sidebarRowActive: c.tint, sidebarRowSelected: c.tint, sidebarBorder: c.line,
        terminalBackground: c.sheet, terminalForeground: c.ink, terminalCursor: c.green,
        terminalSelection: c.tint, terminalScrollbar: c.rule, terminalScrollbarHover: c.quiet,
      })
      const light = make({
        paper: '#faf9f5', side: '#f5f4ee', sheet: '#fffefa', soft: '#f0efe8', ink: '#202d28',
        quiet: '#65716b', line: '#e1e0d7', rule: '#cecec1', green: '#174d40', green2: '#266857',
        button: '#174d40', onButton: '#fffdf4', accent: '#ac4b2a', tint: '#e8efe8',
        warm: '#f9ebd9', mark: '#f7da91', sun: '#eda37f',
      })
      const dark = make({
        paper: '#141d1b', side: '#111917', sheet: '#1b2724', soft: '#23312d', ink: '#e6e2d5',
        quiet: '#a6b6af', line: '#303e38', rule: '#46554b', green: '#a4d8bd', green2: '#c7e5c4',
        button: '#acd8c0', onButton: '#142b25', accent: '#f1a16e', tint: '#273c35',
        warm: '#432d22', mark: '#735322', sun: '#a8683f',
      })
      try {
        const id = 'second-brain-desk'
        const key = 't3code:themes:v1'
        const saved = JSON.parse(localStorage.getItem(key) || '[]')
        const list = Array.isArray(saved) ? saved.filter((t) => t && t.id !== id) : []
        list.push({ id, label: '第二大脑', appearance: 'light', colors: light, variants: { light, dark } })
        localStorage.setItem(key, JSON.stringify(list))
        if (localStorage.getItem('t3code:theme') === null) {
          localStorage.setItem('t3code:theme', id)
          localStorage.setItem('t3code:theme-appearance-mode', 'system')
        }
      } catch {}
    })()
    """
}
