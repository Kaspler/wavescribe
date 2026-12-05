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
    private let microphone = Microphone()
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
        // macOS is asked about the microphone by the app, when the server waits on it.
        microphone.check(serverWaits: server.phase.waitsOnMicrophone(server.hello))
        let status = self.status
        guard let button = statusItem?.button else { return }
        button.image = menuBarImage(status.mark.variant)
        button.appearsDisabled = status.mark.dimmed
        button.imagePosition = .imageLeading
        button.font = .monospacedDigitSystemFont(ofSize: NSFont.systemFontSize, weight: .regular)
        button.title = status.besideMark
        button.toolTip = status.summary.joined(separator: "\n")
        button.setAccessibilityLabel(status.summary.joined(separator: ". "))
    }

    /// The menu-bar item as it stands: the mark and the menu (``StatusItem``) from the server.
    private var status: StatusItem {
        var status = StatusItem(phase: server.phase, hello: server.hello)
        status.lastAlert = server.lastAlert
        status.unseenAlert = server.unseenAlert
        status.notificationsRefused = notifications.refused
        status.readAlong = server.readAlong
        status.readAlongAddress = server.readAlong ? readAlongAddress : nil
        status.commandPath = Paths.command.path
        return status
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
        for entry in status.menu {
            guard case .item(let spec) = entry else {
                menu.addItem(.separator())
                continue
            }
            let item = NSMenuItem(
                title: spec.title, action: spec.action.map { _ in #selector(act(_:)) },
                keyEquivalent: spec.key)
            item.target = self
            item.representedObject = spec.action
            item.indentationLevel = spec.indent
            item.state = spec.ticked ? .on : .off
            item.toolTip = spec.toolTip
            if let code = spec.code {
                let image = NSMenuItem(title: "", action: nil, keyEquivalent: "")
                image.image = qrCode(code)
                item.submenu = NSMenu()
                item.submenu?.addItem(image)
            }
            menu.addItem(item)
        }
    }

    /// What a menu-bar item does (``StatusItem/Action``).
    @objc private func act(_ sender: NSMenuItem) {
        guard let action = sender.representedObject as? StatusItem.Action else { return }
        switch action {
        case .openWindow: main.show()
        case .openModels: openRoute("/settings/languages")
        case .openLastAlert: openLastAlert()
        case .openNotificationSettings: openNotificationSettings()
        case .pause: server.setPaused(true)
        case .resume: server.setPaused(false)
        case .start: server.start()
        case .showFailure: showFailure()
        case .toggleReadAlong: toggleReadAlong()
        case .copyReadAlongAddress: copyReadAlongAddress()
        case .showDataFolder: NSWorkspace.shared.open(Paths.home)
        case .showLogs: showLogs()
        case .copyCommandPath: copyCommandPath()
        case .showLicences: showLicences()
        case .quit: NSApp.terminate(nil)
        }
    }

    /// A route of the page (`/settings`, say) in the window; the window alone while the server
    /// isn't answering, since it then says what is happening.
    private func openRoute(_ route: String) {
        guard let base = server.url, let page = Places.address(of: route, on: base)
        else { return main.show() }
        main.open(page)
    }

    /// A page link from the server (on localhost): its route, in the window's own address.
    private func openPage(_ page: URL?) {
        guard let page, let base = server.url, let route = page.fragment,
            let link = Places.address(of: route, on: base)
        else { return main.show() }
        main.open(link)
    }

    private func openNotificationSettings() {
        let id = Bundle.main.bundleIdentifier ?? ""
        let pane = "x-apple.systempreferences:com.apple.Notifications-Settings.extension?id=" + id
        if let url = URL(string: pane) { NSWorkspace.shared.open(url) }
    }

    private func openLastAlert() {
        if let link = server.lastAlert?.link { main.open(link) } else { main.show() }
    }

    private func showFailure() {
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

    /// `http://<this Mac's local name>.local:<port>`, the name macOS's Bonjour answers to.
    private var readAlongAddress: String? {
        StatusItem.readAlongAddress(
            localName: SCDynamicStoreCopyLocalHostName(nil) as String?, port: server.url?.port)
    }

    private func toggleReadAlong() {
        let on = !server.readAlong
        UserDefaults.standard.set(on, forKey: "ReadAlong")
        ShellLog.shared.write(on ? "devices on the network may read along" : "only this Mac")
        server.restart()
    }

    private func copyReadAlongAddress() {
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

    private func showLogs() { NSWorkspace.shared.open(Paths.logs) }

    private func showLicences() { NSWorkspace.shared.open(Paths.notices) }

    /// The bundle's `wavescribe` command, as a shell takes it.
    private func copyCommandPath() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(StatusItem.forShell(Paths.command.path), forType: .string)
    }

    private func showAbout() {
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

    /// What a main menu item does (``MainMenu/Action``); macOS's own go to the window in front
    /// or the app instead.
    @objc private func choose(_ sender: NSMenuItem) {
        guard let action = sender.representedObject as? MainMenu.Action else { return }
        switch action {
        case .page(let route): openRoute(route)
        case .place(let place): openRoute(Places.route(for: place))
        case .about: showAbout()
        case .zoomIn: main.zoom(1)
        case .zoomOut: main.zoom(-1)
        case .actualSize: main.zoom(0)
        case .reload: main.web.reload()
        case .stopSound: stopSound()
        case .showWindow: main.show()
        case .showLogs: showLogs()
        case .copyReport: copyReportDetails()
        case .licences: showLicences()
        case .system: break
        }
    }

    /// Radio → Stop Sound: what the page's Now playing bar's Stop does (the page says what it
    /// stopped). A page without it does nothing.
    private func stopSound() {
        Task {
            _ = try? await main.web.callAsyncJavaScript(
                "return await window.wavescribe?.stopSound?.() ?? null", contentWorld: .page)
        }
    }

    /// Help → Copy Details for a Report.
    private func copyReportDetails() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(Self.reportDetails(), forType: .string)
    }

    /// Help → Copy Details for a Report's text (``ReportDetails``), from this Mac.
    static func reportDetails() -> String {
        let os = ProcessInfo.processInfo.operatingSystemVersion
        return ReportDetails(
            version: version,
            build: Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?",
            macOS: "\(os.majorVersion).\(os.minorVersion).\(os.patchVersion)",
            macOSBuild: sysctl("kern.osversion"), model: sysctl("hw.model"),
            chip: sysctl("machdep.cpu.brand_string"),
            memoryGB: ProcessInfo.processInfo.physicalMemory >> 30
        ).text
    }

    private static func sysctl(_ name: String) -> String? {
        var size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0, size > 0 else { return nil }
        var bytes = [UInt8](repeating: 0, count: size)
        guard sysctlbyname(name, &bytes, &size, nil, 0) == 0 else { return nil }
        return String(decoding: bytes.prefix { $0 != 0 }, as: UTF8.self)
    }

    /// The menus of a Mac app (``MainMenu``); an item that can't act now is dimmed.
    private func buildMainMenu() {
        let bar = NSMenu()
        for spec in MainMenu.menus {
            let holder = NSMenuItem(title: spec.title, action: nil, keyEquivalent: "")
            let menu = NSMenu(title: spec.title)
            for entry in spec.entries {
                switch entry {
                case .item(let item): menu.addItem(menuItem(item))
                case .separator: menu.addItem(.separator())
                case .services:
                    let services = NSMenuItem(title: "Services", action: nil, keyEquivalent: "")
                    services.submenu = NSMenu(title: "Services")
                    NSApp.servicesMenu = services.submenu
                    menu.addItem(services)
                }
            }
            holder.submenu = menu
            bar.addItem(holder)
            switch spec.role {
            case .windows: NSApp.windowsMenu = menu
            case .help: NSApp.helpMenu = menu
            case nil: break
            }
        }
        NSApp.mainMenu = bar
    }

    private func menuItem(_ spec: MainMenu.Item) -> NSMenuItem {
        let item: NSMenuItem
        if case .system(let name) = spec.action {
            // No target: macOS sends it to the window in front, or the app.
            item = NSMenuItem(
                title: spec.title, action: NSSelectorFromString(name), keyEquivalent: spec.key)
        } else {
            item = NSMenuItem(
                title: spec.title, action: #selector(choose(_:)), keyEquivalent: spec.key)
            item.target = self
            item.representedObject = spec.action
        }
        item.keyEquivalentModifierMask = NSEvent.ModifierFlags(
            spec.modifiers.map { modifier -> NSEvent.ModifierFlags in
                switch modifier {
                case .control: return .control
                case .option: return .option
                case .shift: return .shift
                case .command: return .command
                }
            })
        item.isHidden = spec.hidden
        item.allowsKeyEquivalentWhenHidden = spec.hidden
        return item
    }
}

extension AppDelegate: NSMenuItemValidation {
    /// The page's items wait for the page; text size stops at its ends; the window's item is
    /// ticked while the window is the one in front.
    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        guard item.action == #selector(choose(_:)),
            let action = item.representedObject as? MainMenu.Action
        else { return true }
        switch action {
        case .zoomIn: return main.canZoom(1)
        case .zoomOut: return main.canZoom(-1)
        case .actualSize: return main.canZoom(0)
        case .showWindow:
            item.state = main.window.isKeyWindow ? .on : .off
            return true
        default:
            return !action.needsPage || server.url != nil
        }
    }
}
