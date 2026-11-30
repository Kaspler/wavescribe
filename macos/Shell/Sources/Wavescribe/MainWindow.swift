// SPDX-License-Identifier: Apache-2.0

import AppKit
import WebKit

/// The app's one window: the Wavescribe page from the local server in a web view, or a line
/// saying what the server is doing while there is no page to show.
///
/// Links to other sites open in the default browser; downloads go to the Downloads folder.
/// The page may ask the app a few things (``PageMessages``).
/// While the window is open the app has a Dock icon and a menu bar; closing it leaves the app
/// in the menu bar, and says so once.
@MainActor
final class MainWindow: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate,
    WKDownloadDelegate
{
    let window: ShellWindow
    let web: WKWebView
    private let message = NSTextField(wrappingLabelWithString: "")
    private let spinner = NSProgressIndicator()
    private let placeholder = NSStackView()
    private var shownServer: URL?
    private var themeWatch: NSKeyValueObservation?
    private var systemWatch: NSKeyValueObservation?
    private var placeWatch: NSKeyValueObservation?
    private let messages: PageMessages

    /// The page's body colour, light and dark: the title bar's until the page says its own.
    static let pageBody = NSColor(name: "PageBody") { appearance in
        appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
            ? NSColor(srgbRed: 0x14 / 255, green: 0x1a / 255, blue: 0x20 / 255, alpha: 1)
            : NSColor(srgbRed: 0xec / 255, green: 0xf0 / 255, blue: 0xf2 / 255, alpha: 1)
    }

    override init() {
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []  // live audio starts without a click
        messages = PageMessages()
        config.userContentController.add(messages, name: PageMessages.name)
        web = PageView(frame: .zero, configuration: config)
        window = ShellWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1240, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: true)
        super.init()
        messages.isOwnPage = { [weak self] in self?.isOwnPage($0) ?? false }
        window.closeNote = { [weak self] in self?.closeNote() }
        window.title = "Wavescribe"
        window.minSize = NSSize(width: 420, height: 480)
        window.isReleasedWhenClosed = false
        window.tabbingMode = .disallowed
        window.collectionBehavior.insert(.fullScreenPrimary)
        window.isExcludedFromWindowsMenu = true  // the Window menu's own item also reopens it
        window.delegate = self
        window.center()
        window.setFrameAutosaveName("Main")
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        let zoom = UserDefaults.standard.double(forKey: Self.zoomKey)
        if (Self.zoomSteps.first!...Self.zoomSteps.last!).contains(zoom) { web.pageZoom = zoom }
        followPageTheme()
        keepPlace()

        spinner.style = .spinning
        message.alignment = .center
        message.font = .systemFont(ofSize: NSFont.systemFontSize + 1)
        message.textColor = .secondaryLabelColor
        placeholder.orientation = .vertical
        placeholder.spacing = 14
        placeholder.addArrangedSubview(spinner)
        placeholder.addArrangedSubview(message)
        let content = NSView()
        for view in [web, placeholder] as [NSView] {
            view.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(view)
        }
        NSLayoutConstraint.activate([
            web.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            web.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            web.topAnchor.constraint(equalTo: content.topAnchor),
            web.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            placeholder.centerXAnchor.constraint(equalTo: content.centerXAnchor),
            placeholder.centerYAnchor.constraint(equalTo: content.centerYAnchor),
            placeholder.widthAnchor.constraint(lessThanOrEqualTo: content.widthAnchor, constant: -80),
        ])
        window.contentView = content
        showMessage("Starting Wavescribe…", busy: true)
    }

    /// The title bar takes the page's colour: its theme-color, which follows a theme the reader
    /// picked on the page, or the page's body colour before the page has loaded. The title's text
    /// is dark or light to match. The page itself keeps seeing the system's light or dark, so
    /// a theme left to the system follows the system.
    private func followPageTheme() {
        window.titlebarAppearsTransparent = true
        window.backgroundColor = Self.pageBody
        web.underPageBackgroundColor = Self.pageBody
        themeWatch = web.observe(\.themeColor, options: [.initial, .new]) { [weak self] web, _ in
            MainActor.assumeIsolated { self?.titleBar(web.themeColor) }
        }
        systemWatch = NSApp.observe(\.effectiveAppearance, options: [.initial, .new]) {
            [weak self] app, _ in
            MainActor.assumeIsolated { self?.web.appearance = app.effectiveAppearance }
        }
    }

    /// Keeps the place the page shows (`Places`) in the app's defaults whenever it changes, so
    /// the window reopens there next time.
    private func keepPlace() {
        placeWatch = web.observe(\.url, options: [.new]) { [weak self] web, _ in
            MainActor.assumeIsolated {
                guard let self, let url = web.url, ["http", "https"].contains(url.scheme ?? ""),
                    self.isLocal(url)
                else { return }
                UserDefaults.standard.set(
                    Places.name(of: url.fragment ?? "/"), forKey: Self.lastPlace)
            }
        }
    }

    private static let lastPlace = "LastPlace"

    /// The server's address at the place the window was left, or at Read.
    private func reopening(_ base: URL) -> URL {
        let route = Places.route(for: UserDefaults.standard.string(forKey: Self.lastPlace))
        return URL(string: "#" + route, relativeTo: base)?.absoluteURL ?? base
    }

    private func titleBar(_ theme: NSColor?) {
        guard let rgb = theme?.usingColorSpace(.sRGB) else {
            window.backgroundColor = Self.pageBody
            window.appearance = nil
            return
        }
        window.backgroundColor = rgb
        let luminance = 0.2126 * rgb.redComponent + 0.7152 * rgb.greenComponent
            + 0.0722 * rgb.blueComponent
        window.appearance = NSAppearance(named: luminance < 0.5 ? .darkAqua : .aqua)
    }

    func show() {
        NSApp.setActivationPolicy(.regular)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    // MARK: Text size (View → Make Text Bigger, Make Text Smaller, Actual Size)

    /// The page's zoom steps, and where the one chosen is kept for the next launch.
    static let zoomSteps: [CGFloat] = [
        0.5, 0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3,
    ]
    static let zoomKey = "PageZoom"

    /// One step bigger (1), smaller (-1), or the actual size (0).
    func zoom(_ step: Int) {
        let now = web.pageZoom
        let next =
            step > 0
            ? Self.zoomSteps.first { $0 > now + 0.001 } ?? now
            : step < 0 ? Self.zoomSteps.last { $0 < now - 0.001 } ?? now : 1
        web.pageZoom = next
        UserDefaults.standard.set(Double(next), forKey: Self.zoomKey)
    }

    func canZoom(_ step: Int) -> Bool {
        let now = web.pageZoom
        if step > 0 { return now < Self.zoomSteps.last! - 0.001 }
        if step < 0 { return now > Self.zoomSteps.first! + 0.001 }
        return abs(now - 1) > 0.001
    }

    /// Opens a page of the server (an alert's moment, say) in the window.
    func open(_ url: URL) {
        web.load(URLRequest(url: url))
        show()
    }

    /// The first time the window is closed while a station listens or a model downloads, a sheet
    /// says that Wavescribe goes on in the menu bar; then the window closes. Never again after that.
    private func closeNote() -> NSAlert? {
        let defaults = UserDefaults.standard
        guard working, !defaults.bool(forKey: Self.explainedClose) else { return nil }
        defaults.set(true, forKey: Self.explainedClose)
        let alert = NSAlert()
        alert.messageText = "Wavescribe keeps running in the menu bar"
        alert.informativeText = "Quit from its menu stops it."
        alert.addButton(withTitle: "OK")
        return alert
    }

    func windowWillClose(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
    }

    private static let explainedClose = "ExplainedClose"
    /// Whether a station listens or a model downloads, as the server last said.
    private var working = false

    /// Shows the page while the server answers, and what is happening while it doesn't.
    func update(_ server: Server) {
        working = false
        switch server.phase {
        case .running, .attached:
            working = server.listening || server.downloading > 0
            guard let url = server.url else { break }
            if shownServer != url {
                shownServer = url
                web.load(URLRequest(url: reopening(url)))
            }
            placeholder.isHidden = true
            web.isHidden = false
            return
        case .starting:
            showMessage("Starting Wavescribe…", busy: true)
        case .restarting(let at):
            let seconds = max(1, Int(at.timeIntervalSinceNow.rounded()))
            showMessage("Wavescribe stopped unexpectedly. Starting it again in \(seconds) s…",
                busy: true)
        case .stopped:
            showMessage("Wavescribe is stopped. Start it from the menu bar.", busy: false)
        case .failed(let why):
            showMessage(why, busy: false)
        }
        shownServer = nil
    }

    private func showMessage(_ text: String, busy: Bool) {
        message.stringValue = text
        busy ? spinner.startAnimation(nil) : spinner.stopAnimation(nil)
        spinner.isHidden = !busy
        placeholder.isHidden = false
        web.isHidden = true
    }

    // MARK: Navigation

    /// Whether a frame's origin is the app's own page: the local server the window shows.
    func isOwnPage(_ origin: WKSecurityOrigin) -> Bool {
        guard let server = shownServer else { return false }
        return origin.protocol == server.scheme && origin.host == server.host()
            && origin.port == server.port
    }

    private func isLocal(_ url: URL) -> Bool {
        if ["about", "blob", "data"].contains(url.scheme ?? "") { return true }
        return ["127.0.0.1", "localhost", "::1", "[::1]"].contains(url.host() ?? "")
    }

    func webView(
        _ webView: WKWebView, decidePolicyFor action: WKNavigationAction
    ) async -> WKNavigationActionPolicy {
        guard let url = action.request.url else { return .cancel }
        if action.shouldPerformDownload { return .download }
        if isLocal(url) { return .allow }
        NSWorkspace.shared.open(url)  // other sites open in the browser
        return .cancel
    }

    func webView(
        _ webView: WKWebView, decidePolicyFor response: WKNavigationResponse
    ) async -> WKNavigationResponsePolicy {
        response.canShowMIMEType ? .allow : .download
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction,
        didBecome download: WKDownload)
    {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse,
        didBecome download: WKDownload)
    {
        download.delegate = self
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        webView.reload()
    }

    /// `target="_blank"` and `window.open`: the page's own links in this window, others in the
    /// browser.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
        for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView?
    {
        if let url = action.request.url {
            if isLocal(url) {
                webView.load(action.request)
            } else {
                NSWorkspace.shared.open(url)
            }
        }
        return nil
    }

    // MARK: Downloads

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
        suggestedFilename: String) async -> URL?
    {
        let folder = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
        let name = suggestedFilename as NSString
        var url = folder.appending(path: suggestedFilename)
        var n = 2
        while FileManager.default.fileExists(atPath: url.path) {
            let numbered = "\(name.deletingPathExtension) \(n)"
            url = folder.appending(
                path: name.pathExtension.isEmpty ? numbered : numbered + "." + name.pathExtension)
            n += 1
        }
        return url
    }

    func downloadDidFinish(_ download: WKDownload) {
        if let url = download.progress.fileURL {
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    }

    // MARK: The page's dialogs

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo) async
    {
        let alert = NSAlert()
        alert.messageText = message
        alert.runModal()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo) async -> Bool
    {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        return alert.runModal() == .alertFirstButtonReturn
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
        defaultText: String?, initiatedByFrame frame: WKFrameInfo) async -> String?
    {
        let alert = NSAlert()
        alert.messageText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
        field.stringValue = defaultText ?? ""
        alert.accessoryView = field
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        return alert.runModal() == .alertFirstButtonReturn ? field.stringValue : nil
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo) async -> [URL]?
    {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        return panel.runModal() == .OK ? panel.urls : nil
    }
}

/// The main window. Its close (the close button, Command-W) can show a sheet first and close
/// when it is dismissed, so a close is never refused, which would sound the alert.
final class ShellWindow: NSWindow {
    /// The sheet to show before closing, or nil to close at once.
    var closeNote: (() -> NSAlert?)?

    override func performClose(_ sender: Any?) {
        guard attachedSheet == nil else { return }
        guard let alert = closeNote?() else { return super.performClose(sender) }
        alert.beginSheetModal(for: self) { [weak self] _ in self?.close() }
    }
}
