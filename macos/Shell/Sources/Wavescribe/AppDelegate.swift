// SPDX-License-Identifier: Apache-2.0

import AppKit
import CoreImage.CIFilterBuiltins
import ShellLogic
import SystemConfiguration
import WebKit

/// The menu-bar item, the main menu and the app's life: it checks where it runs from, starts
/// the server, and stops it on Quit.
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let server = Server()
    private let main = MainWindow()
    private let notifications = Notifications()
    private var askedForNotifications = false
    private var statusItem: NSStatusItem!
    private let statusMenu = NSMenu()

    func applicationDidFinishLaunching(_ notification: Notification) {
        ShellLog.shared.open()
        ShellLog.shared.write("Wavescribe \(Self.version) opened from \(Bundle.main.bundlePath)")
        quitOnTerminateSignal()
        NSWindow.allowsAutomaticWindowTabbing = false  // one window: no tab items in View
        buildMainMenu()
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusMenu.delegate = self
        statusItem.menu = statusMenu
        server.onChange = { [weak self] in self?.refresh() }
        server.claimsNotifications = { [weak self] in self?.notifications.claiming ?? false }
        server.onNotify = { [weak self] event in
            await self?.notifications.show(event) ?? "the app is closing"
        }
        server.notificationsRefused = { [weak self] in self?.notifications.refused ?? false }
        notifications.onChange = { [weak self] in
            self?.server.refollowEvents()
            self?.refresh()
        }
        notifications.onOpen = { [weak self] page in self?.openPage(page) }
        notifications.check(ask: false)
        refresh()
        guard checkPlacement() else {
            NSApp.terminate(nil)
            return
        }
        main.show()
        server.start()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        main.show()
        return false
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard server.ownsProcess else { return .terminateNow }
        server.stop { NSApp.reply(toApplicationShouldTerminate: true) }
        return .terminateLater
    }

    /// SIGTERM (`kill`, a shutdown) quits like the menu does, so the server is stopped too.
    private var terminateSignal: DispatchSourceSignal?

    private func quitOnTerminateSignal() {
        signal(SIGTERM, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        source.setEventHandler {
            ShellLog.shared.write("SIGTERM: quitting")
            // Not from inside this main-queue block: terminate waits for the server in a nested
            // run loop, and the main queue (where the server's exit is handled) would stay busy.
            NSApp.perform(#selector(NSApplication.terminate(_:)), with: nil, afterDelay: 0)
        }
        source.resume()
        terminateSignal = source
    }

    // MARK: Where the app runs from

    /// Asks to be moved into Applications when opened from elsewhere (a disk image, Downloads):
    /// macOS runs such an app from a read-only random folder. `-SkipApplicationsCheck YES` on
    /// the command line skips the check, for development builds.
    private func checkPlacement() -> Bool {
        if Paths.inApplications || UserDefaults.standard.bool(forKey: "SkipApplicationsCheck") {
            return true
        }
        ShellLog.shared.write("not in an Applications folder; asking to be moved")
        let alert = NSAlert()
        alert.messageText = "Move Wavescribe to your Applications folder"
        alert.informativeText = """
            Wavescribe is running from outside the Applications folder. Quit, drag Wavescribe \
            into Applications in the Finder, and open it from there.
            """
        alert.addButton(withTitle: "Quit")
        alert.addButton(withTitle: "Open Anyway")
        NSApp.activate()
        return alert.runModal() == .alertSecondButtonReturn
    }

    // MARK: The menu-bar item

    private func refresh() {
        main.update(server)
        // macOS is asked about notifications once a server answers, the app's own or another it
        // uses (whose notifications the app shows too), so the page is on screen.
        if server.phase.answers, !askedForNotifications {
            askedForNotifications = true
            notifications.check(ask: true)
        }
        // The mark; an alert not seen yet or a pause shows as its variant, and the mark is dimmed
        // while Wavescribe isn't working (starting, stopped, failed, or a problem).
        var variant: String?
        var dimmed = false
        switch server.phase {
        case .running, .attached:
            if server.unseenAlert {
                variant = "alert"
            } else if server.hello == nil || server.hello?.state == "problem" {
                dimmed = true
            } else if server.hello?.paused == true {
                variant = "paused"
            }
        default:
            dimmed = true
        }
        guard let button = statusItem?.button else { return }
        button.image = menuBarImage(variant)
        button.appearsDisabled = dimmed
        // While models download, how far along they are, beside the mark.
        let percent = server.downloading > 0 ? server.hello?.downloads?.percent : nil
        button.imagePosition = .imageLeading
        button.font = .monospacedDigitSystemFont(ofSize: NSFont.systemFontSize, weight: .regular)
        button.title = percent.map { " \(Int($0))%" } ?? ""
        let lines = ["Wavescribe: " + statusLine] + [downloadLine].compactMap { $0 }
        button.toolTip = lines.joined(separator: "\n")
        button.setAccessibilityLabel(lines.joined(separator: ". "))
    }

    /// What the model downloads are doing, for the menu and the tooltip: how far along while
    /// one runs, else the first that stopped and why; nil when there is nothing to say.
    private var downloadLine: String? {
        guard server.phase.answers, let downloads = server.hello?.downloads
        else { return nil }
        if server.downloading > 0 {
            return downloads.percent.map { "Downloading models: \(Int($0))%" }
                ?? "Downloading models…"
        }
        guard let failed = downloads.failed?.first else { return nil }
        return "A model download stopped: " + (failed.error ?? failed.model)
    }

    private var menuBarImages: [String: NSImage] = [:]

    /// `MenuBarTemplate-<variant>.svg` from the app's resources, or the plain mark.
    private func menuBarImage(_ variant: String?) -> NSImage? {
        let name = variant.map { "MenuBarTemplate-\($0)" } ?? "MenuBarTemplate"
        if let image = menuBarImages[name] { return image }
        guard let url = Bundle.main.url(forResource: name, withExtension: "svg"),
            let image = NSImage(contentsOf: url)
        else { return variant == nil ? nil : menuBarImage(nil) }
        image.isTemplate = true
        image.size = NSSize(width: 24, height: 18)
        menuBarImages[name] = image
        return image
    }

    private var statusLine: String {
        switch server.phase {
        case .starting: return "Starting…"
        case .restarting: return "Stopped unexpectedly; starting again…"
        case .stopped: return "Stopped"
        case .failed: return "Could not start"
        case .running, .attached:
            guard let hello = server.hello else { return "Starting…" }
            if hello.state == "problem" { return "Problem: " + (hello.problem ?? "see the page") }
            if hello.ready == false || hello.state == "loading" { return "Loading models…" }
            if hello.stations == 0 { return "No stations yet" }
            if hello.paused == true { return "Paused" }
            switch hello.listening ?? 0 {
            case 0: return "Nothing is listening"
            case 1: return "Listening to 1 station"
            case let n: return "Listening to \(n) stations"
            }
        }
    }

    func menuWillOpen(_ menu: NSMenu) {
        server.unseenAlert = false
        notifications.check(ask: false)  // turned on or off in System Settings meanwhile
        refresh()
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        notifications.check(ask: false)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let status = NSMenuItem(title: statusLine, action: nil, keyEquivalent: "")
        status.isEnabled = false
        menu.addItem(status)
        if server.phase == .attached {
            let note = NSMenuItem(title: "Started outside the app", action: nil, keyEquivalent: "")
            note.isEnabled = false
            menu.addItem(note)
        }
        if let line = downloadLine {
            // A stopped download's reason is a sentence or two: the item points at it.
            let stopped = server.downloading == 0
            let title = stopped ? "A model download stopped" : line
            let downloads = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            downloads.isEnabled = false
            downloads.toolTip = stopped ? line : nil
            menu.addItem(downloads)
            if stopped {  // the page continues it
                let open = item("Open Wavescribe to Continue", #selector(openModels))
                open.indentationLevel = 1
                menu.addItem(open)
            }
        }
        if let alert = server.lastAlert {
            let words = alert.station.isEmpty ? alert.text : alert.station + ": " + alert.text
            let title = words.count > 60 ? String(words.prefix(59)) + "…" : words
            menu.addItem(item("Last alert: " + title, #selector(openLastAlert)))
        }
        if notifications.refused {
            let off = item(
                "Notifications are off: turn on in System Settings…",
                #selector(openNotificationSettings))
            off.toolTip = "Alerts show only here and on the page while notifications are off."
            menu.addItem(off)
        }
        menu.addItem(.separator())
        menu.addItem(item("Open Wavescribe", #selector(openWindow), "o"))
        switch server.phase {
        case .running, .attached:
            let paused = server.hello?.paused == true
            menu.addItem(item(paused ? "Resume Listening" : "Pause Listening", #selector(togglePause)))
        case .stopped, .failed:
            menu.addItem(item("Start Wavescribe", #selector(startServer)))
        default:
            break
        }
        if case .failed = server.phase {
            menu.addItem(item("Why It Could Not Start…", #selector(showFailure)))
        }
        addReadAlong(to: menu)
        menu.addItem(.separator())
        let login = NSMenuItem(title: "Open at Login", action: nil, keyEquivalent: "")
        login.isEnabled = false
        login.toolTip = "Not available in this version"
        menu.addItem(login)
        menu.addItem(item("Show Data Folder", #selector(showDataFolder)))
        menu.addItem(item("Show Logs", #selector(showLogs)))
        let command = item("Copy Command-Line Tool Path", #selector(copyCommandPath))
        command.toolTip = "The wavescribe command for Terminal or an assistant on this Mac: "
            + Paths.command.path
        menu.addItem(command)
        menu.addItem(item("Licences", #selector(showLicences)))
        menu.addItem(.separator())
        menu.addItem(item("Quit Wavescribe", #selector(NSApplication.terminate(_:)), "q"))
    }

    private func item(_ title: String, _ action: Selector, _ key: String = "") -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.target = action == #selector(NSApplication.terminate(_:)) ? NSApp : self
        return item
    }

    @objc private func openWindow() { main.show() }

    /// A route of the page (`/settings`, say) in the window; the window alone while the server
    /// isn't answering, since it then says what is happening.
    private func openRoute(_ route: String) {
        guard let base = server.url, let page = Places.address(of: route, on: base)
        else { return main.show() }
        main.open(page)
    }

    /// The page's Languages and models, where a stopped download is continued.
    @objc private func openModels() { openRoute("/settings/languages") }

    /// The page's Settings (Settings… in the app's menu).
    @objc private func openSettings() { openRoute("/settings") }

    /// The app's own guide in the page's Help (Wavescribe Help in the Help menu).
    @objc private func openHelp() { openRoute("/help/mac-app") }

    /// The View menu's places: title, place (its route is in `Places`) and key (⌘1, ⌘2, …).
    private static let places: [(title: String, place: String, key: String)] = [
        ("Read", "read", "1"),
        ("Radio", "radio", "2"),
        ("Internet", "internet", "3"),
    ]

    /// A View menu place: the one its tag numbers.
    @objc private func goToPlace(_ sender: NSMenuItem) {
        guard Self.places.indices.contains(sender.tag) else { return }
        openRoute(Places.route(for: Self.places[sender.tag].place))
    }

    /// A page link from the server (on localhost): its route, in the window's own address.
    private func openPage(_ page: URL?) {
        guard let page, let base = server.url, let route = page.fragment,
            let link = Places.address(of: route, on: base)
        else { return main.show() }
        main.open(link)
    }

    @objc private func openNotificationSettings() {
        let id = Bundle.main.bundleIdentifier ?? ""
        let pane = "x-apple.systempreferences:com.apple.Notifications-Settings.extension?id=" + id
        if let url = URL(string: pane) { NSWorkspace.shared.open(url) }
    }

    @objc private func openLastAlert() {
        if let link = server.lastAlert?.link { main.open(link) } else { main.show() }
    }

    @objc private func togglePause() { server.setPaused(server.hello?.paused != true) }

    @objc private func startServer() { server.start() }

    @objc private func showFailure() {
        guard case .failed(let why) = server.phase else { return }
        let alert = NSAlert()
        alert.messageText = "Wavescribe could not start"
        alert.informativeText = why
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Show Logs")
        NSApp.activate()
        if alert.runModal() == .alertSecondButtonReturn { showLogs() }
    }

    // MARK: Reading along on other devices

    /// The toggle that lets phones and computers on this network read the page (`serve --lan`),
    /// and, while it's on, the address to type and a code to scan.
    private func addReadAlong(to menu: NSMenu) {
        let toggle = item("Let Devices on This Wi-Fi Read Along", #selector(toggleReadAlong))
        toggle.state = server.readAlong ? .on : .off
        toggle.toolTip = """
            Phones and computers on the same Wi-Fi can open the page and read along; they \
            can't change anything. Wavescribe starts again to switch. With the macOS firewall \
            on, macOS asks once whether to accept incoming connections.
            """
        if server.phase == .attached {
            toggle.action = nil
            toggle.toolTip = "Wavescribe was started outside the app: start it with --lan instead."
        }
        menu.addItem(toggle)
        guard server.readAlong, server.phase == .running, let address = readAlongAddress else {
            return
        }
        let copy = item(address, #selector(copyReadAlongAddress))
        copy.indentationLevel = 1
        copy.toolTip = "Click to copy. On a phone on the same Wi-Fi, open this in the browser."
        menu.addItem(copy)
        let scan = NSMenuItem(title: "Code to Scan with a Phone", action: nil, keyEquivalent: "")
        scan.indentationLevel = 1
        let code = NSMenuItem(title: "", action: nil, keyEquivalent: "")
        code.image = qrCode(address)
        scan.submenu = NSMenu()
        scan.submenu?.addItem(code)
        menu.addItem(scan)
    }

    /// `http://<this Mac's local name>.local:<port>`, the name macOS's Bonjour answers to.
    private var readAlongAddress: String? {
        guard let port = server.url?.port,
            let name = SCDynamicStoreCopyLocalHostName(nil) as String?, !name.isEmpty
        else { return nil }
        return "http://\(name).local:\(port)"
    }

    @objc private func toggleReadAlong() {
        let on = !server.readAlong
        UserDefaults.standard.set(on, forKey: "ReadAlong")
        ShellLog.shared.write(on ? "devices on the network may read along" : "only this Mac")
        server.restart()
    }

    @objc private func copyReadAlongAddress() {
        guard let address = readAlongAddress else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(address, forType: .string)
    }

    private func qrCode(_ text: String) -> NSImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(text.utf8)
        filter.correctionLevel = "M"
        guard let code = filter.outputImage?.transformed(by: CGAffineTransform(scaleX: 6, y: 6))
        else { return nil }
        let rep = NSCIImageRep(ciImage: code)
        let image = NSImage(size: rep.size)
        image.addRepresentation(rep)
        return image
    }

    @objc private func showDataFolder() { NSWorkspace.shared.open(Paths.home) }

    @objc private func showLogs() { NSWorkspace.shared.open(Paths.logs) }

    @objc private func showLicences() { NSWorkspace.shared.open(Paths.notices) }

    /// The bundle's `wavescribe` command, quoted for a shell if its path has a space in it.
    @objc private func copyCommandPath() {
        let path = Paths.command.path
        let quoted = "'" + path.replacingOccurrences(of: "'", with: "'\\''") + "'"
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(path.contains(" ") ? quoted : path, forType: .string)
    }

    @objc private func showAbout() {
        NSApp.orderFrontStandardAboutPanel(options: [
            .applicationVersion: Self.version,
            .credits: NSAttributedString(
                string: "Licensed under Apache-2.0. The third-party parts and their licences "
                    + "are listed under Help → Licences."),
        ])
        NSApp.activate()
    }

    static var version: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
    }

    // MARK: The main menu (shown while the window is open)

    /// A menu item for a route of the page (its `representedObject`).
    @objc private func openRouteItem(_ sender: NSMenuItem) {
        guard let route = sender.representedObject as? String else { return }
        openRoute(route)
    }

    @objc private func zoomIn() { main.zoom(1) }
    @objc private func zoomOut() { main.zoom(-1) }
    @objc private func zoomActual() { main.zoom(0) }
    @objc private func reloadWindow() { main.web.reload() }

    /// Radio → Stop Sound: what the page's Now playing bar's Stop does (the page says what it
    /// stopped). A page without it does nothing.
    @objc private func stopSound() {
        Task {
            _ = try? await main.web.callAsyncJavaScript(
                "return await window.wavescribe?.stopSound?.() ?? null", contentWorld: .page)
        }
    }
    /// The Window menu's item for the window: shows it, closed or not.
    @objc private func showWindow() { main.show() }

    /// Help → Copy Details for a Report.
    @objc private func copyReportDetails() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(Self.reportDetails(), forType: .string)
    }

    /// What someone helping needs to know about this Wavescribe and this Mac, and nothing about
    /// the person: no names, paths or serial numbers.
    static func reportDetails() -> String {
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
        let os = ProcessInfo.processInfo.operatingSystemVersion
        let memory = ProcessInfo.processInfo.physicalMemory >> 30
        return """
            Wavescribe \(version) (build \(build))
            macOS \(os.majorVersion).\(os.minorVersion).\(os.patchVersion) \
            (\(sysctl("kern.osversion") ?? "?"))
            \(sysctl("hw.model") ?? "Mac"), \(sysctl("machdep.cpu.brand_string") ?? "?"), \
            \(memory) GB of memory

            """
    }

    private static func sysctl(_ name: String) -> String? {
        var size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0, size > 0 else { return nil }
        var bytes = [UInt8](repeating: 0, count: size)
        guard sysctlbyname(name, &bytes, &size, nil, 0) == 0 else { return nil }
        return String(decoding: bytes.prefix { $0 != 0 }, as: UTF8.self)
    }

    /// The menus of a Mac app. Each item is a shortcut to something the app or its page does
    /// elsewhere too; an item that can't act now is dimmed.
    private func buildMainMenu() {
        let bar = NSMenu()
        @discardableResult
        func submenu(_ title: String, _ items: [NSMenuItem]) -> NSMenu {
            let holder = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            let menu = NSMenu(title: title)
            items.forEach(menu.addItem)
            holder.submenu = menu
            bar.addItem(holder)
            return menu
        }
        func entry(_ title: String, _ action: Selector?, _ key: String,
            _ mods: NSEvent.ModifierFlags = .command, target: AnyObject? = nil) -> NSMenuItem
        {
            let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
            item.keyEquivalentModifierMask = mods
            item.target = target
            return item
        }
        func page(_ title: String, _ route: String, _ key: String = "",
            _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem
        {
            let item = entry(title, #selector(openRouteItem(_:)), key, mods, target: self)
            item.representedObject = route
            return item
        }
        let services = NSMenuItem(title: "Services", action: nil, keyEquivalent: "")
        services.submenu = NSMenu(title: "Services")
        NSApp.servicesMenu = services.submenu
        submenu("Wavescribe", [
            entry("About Wavescribe", #selector(showAbout), "", target: self),
            .separator(),
            entry("Settings…", #selector(openSettings), ",", target: self),
            .separator(),
            services,
            .separator(),
            entry("Hide Wavescribe", #selector(NSApplication.hide(_:)), "h"),
            entry("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h",
                [.command, .option]),
            entry("Show All", #selector(NSApplication.unhideAllApplications(_:)), ""),
            .separator(),
            entry("Quit Wavescribe", #selector(NSApplication.terminate(_:)), "q"),
        ])
        // The page's two ways to add a station (Add a station asks which).
        submenu("File", [
            page("Add a Station from the Internet…", "/internet", "n"),
            page("Add a Station from the Radio…", "/radio", "n", [.command, .shift]),
            .separator(),
            entry("Close Window", #selector(NSWindow.performClose(_:)), "w"),
        ])
        submenu("Edit", [
            entry("Undo", Selector(("undo:")), "z"),
            entry("Redo", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            entry("Cut", #selector(NSText.cut(_:)), "x"),
            entry("Copy", #selector(NSText.copy(_:)), "c"),
            entry("Paste", #selector(NSText.paste(_:)), "v"),
            entry("Paste and Match Style", #selector(NSTextView.pasteAsPlainText(_:)), "v",
                [.command, .option, .shift]),
            entry("Delete", #selector(NSText.delete(_:)), ""),
            entry("Select All", #selector(NSText.selectAll(_:)), "a"),
            .separator(),
            page("Find…", "/find", "f"),  // Read, with its search box focused
        ])
        // ⌘= as well as ⌘+, which needs Shift on most keyboards.
        let bigger = entry("Make Text Bigger", #selector(zoomIn), "=", target: self)
        bigger.isHidden = true
        bigger.allowsKeyEquivalentWhenHidden = true
        submenu(
            "View",
            Self.places.enumerated().map { index, place in
                let item = entry(place.title, #selector(goToPlace(_:)), place.key, target: self)
                item.tag = index
                return item
            } + [
                .separator(),
                entry("Make Text Bigger", #selector(zoomIn), "+", target: self), bigger,
                entry("Make Text Smaller", #selector(zoomOut), "-", target: self),
                entry("Actual Size", #selector(zoomActual), "0", target: self),
                .separator(),
                entry("Reload the Window", #selector(reloadWindow), "r", target: self),
                .separator(),
                entry("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f",
                    [.command, .control]),
            ])
        submenu("Radio", [
            page("My Setup", "/radio/setup"),
            page("Add a Receiver…", "/radio/setup/add"),  // My setup, with adding one open
            page("Look Around", "/radio/look"),
            page("Caught", "/radio/caught"),
            .separator(),
            entry("Stop Sound", #selector(stopSound), ".", target: self),
        ])
        NSApp.windowsMenu = submenu("Window", [
            entry("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            entry("Zoom", #selector(NSWindow.performZoom(_:)), ""),
            .separator(),
            entry("Wavescribe", #selector(showWindow), "", target: self),
            .separator(),
            entry("Bring All to Front", #selector(NSApplication.arrangeInFront(_:)), ""),
        ])
        NSApp.helpMenu = submenu("Help", [  // macOS adds its menu search to it
            entry("Wavescribe Help", #selector(openHelp), "?", target: self),
            .separator(),
            page("Getting Started", "/help/getting-started"),
            page("Hardware", "/help/hardware"),
            page("Radio", "/help/radio"),
            page("Troubleshooting", "/help/getting-started/troubleshooting"),
            .separator(),
            entry("Show Logs in Finder", #selector(showLogs), "", target: self),
            entry("Copy Details for a Report", #selector(copyReportDetails), "", target: self),
            entry("Licences", #selector(showLicences), "", target: self),
        ])
        NSApp.mainMenu = bar
    }
}

extension AppDelegate: NSMenuItemValidation {
    /// The page's items wait for the page; text size stops at its ends; the window's item is
    /// ticked while the window is the one in front.
    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        switch item.action {
        case #selector(openRouteItem(_:)), #selector(goToPlace(_:)), #selector(openSettings),
            #selector(openHelp), #selector(reloadWindow), #selector(stopSound):
            return server.url != nil
        case #selector(zoomIn): return main.canZoom(1)
        case #selector(zoomOut): return main.canZoom(-1)
        case #selector(zoomActual): return main.canZoom(0)
        case #selector(showWindow):
            item.state = main.window.isKeyWindow ? .on : .off
            return true
        default:
            return true
        }
    }
}
