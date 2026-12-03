// SPDX-License-Identifier: Apache-2.0

/// The menu-bar item: its mark, what it says beside and under the mark, and its menu, from
/// where the server stands and what it last said. The app only draws it, so `swift test` checks
/// each item of the menu in each state: its title, its place, whether it acts and what it does.
package struct StatusItem: Sendable {
    package var phase: ServerPhase
    /// The server's last hello, while one answers.
    package var hello: Hello?
    package var lastAlert: Alert?
    /// An alert came that the menu hasn't been opened on since.
    package var unseenAlert = false
    /// The app's notifications are off in System Settings.
    package var notificationsRefused = false
    /// Phones and computers on this network may read the page along (`serve --lan`).
    package var readAlong = false
    /// The address they open (``readAlongAddress(localName:port:)``), when this Mac has a name.
    package var readAlongAddress: String?
    /// Where the bundle's `wavescribe` command is.
    package var commandPath = ""

    package init(phase: ServerPhase, hello: Hello? = nil) {
        self.phase = phase
        self.hello = hello
    }

    // MARK: The mark

    /// The mark's look: `MenuBarTemplate-<variant>` (nil for the plain one), and dimmed while
    /// Wavescribe isn't working (starting, stopped, failed, or a problem).
    package struct Mark: Equatable, Sendable {
        package var variant: String?
        package var dimmed: Bool
    }

    /// An alert not seen yet or a pause shows as its variant.
    package var mark: Mark {
        guard phase.answers else { return Mark(variant: nil, dimmed: true) }
        if unseenAlert { return Mark(variant: "alert", dimmed: false) }
        if hello == nil || hello?.state == "problem" { return Mark(variant: nil, dimmed: true) }
        return Mark(variant: hello?.paused == true ? "paused" : nil, dimmed: false)
    }

    /// Beside the mark while models download: how far along they are (" 42%").
    package var besideMark: String {
        guard phase.downloading(hello) > 0, let percent = hello?.downloads?.percent else {
            return ""
        }
        return " \(Int(percent))%"
    }

    /// The mark's tooltip, a line each (read out as sentences by VoiceOver).
    package var summary: [String] {
        ["Wavescribe: " + statusLine] + [downloadLine].compactMap { $0 }
    }

    /// How Wavescribe stands, in a few words: the menu's first line.
    package var statusLine: String {
        switch phase {
        case .starting: return "Starting…"
        case .restarting: return "Stopped unexpectedly; starting again…"
        case .stopped: return "Stopped"
        case .failed: return "Could not start"
        case .running, .attached:
            guard let hello else { return "Starting…" }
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

    /// What the model downloads are doing: how far along while one runs, else the first that
    /// stopped and why; nil when there is nothing to say.
    package var downloadLine: String? {
        guard phase.answers, let downloads = hello?.downloads else { return nil }
        if phase.downloading(hello) > 0 {
            return downloads.percent.map { "Downloading models: \(Int($0))%" }
                ?? "Downloading models…"
        }
        guard let failed = downloads.failed?.first else { return nil }
        return "A model download stopped: " + (failed.error ?? failed.model)
    }

    // MARK: The menu

    /// What choosing an item does.
    package enum Action: Equatable, Sendable {
        case openWindow
        /// The page's Languages and models, where a stopped download goes on.
        case openModels
        /// The page at the last alert.
        case openLastAlert
        /// The app's page in System Settings → Notifications.
        case openNotificationSettings
        case pause
        case resume
        case start
        /// Why the server could not start, with a way to its logs.
        case showFailure
        /// Lets devices on the network read along, or stops it (the server starts again).
        case toggleReadAlong
        case copyReadAlongAddress
        case showDataFolder
        case showLogs
        case copyCommandPath
        case showLicences
        case quit
    }

    package struct Item: Equatable, Sendable {
        package var title: String
        /// What it does; nil for a line that only says how things stand, shown dimmed.
        package var action: Action?
        /// Its key with ⌘.
        package var key = ""
        package var indent = 0
        package var ticked = false
        package var toolTip: String?
        /// Text its submenu shows as a code to scan with a phone.
        package var code: String?

        package init(
            _ title: String, _ action: Action? = nil, key: String = "", indent: Int = 0,
            ticked: Bool = false, toolTip: String? = nil, code: String? = nil
        ) {
            self.title = title
            self.action = action
            self.key = key
            self.indent = indent
            self.ticked = ticked
            self.toolTip = toolTip
            self.code = code
        }

        /// Whether it can be chosen: it acts, or opens its code.
        package var enabled: Bool { action != nil || code != nil }
    }

    package enum Entry: Equatable, Sendable {
        case item(Item)
        case separator
    }

    /// The menu, top to bottom: how things stand, then what can be done.
    package var menu: [Entry] {
        var menu = [Entry.item(Item(statusLine))]
        if phase == .attached {
            menu.append(.item(Item("Started outside the app")))
        }
        if let line = downloadLine {
            // A stopped download's reason is a sentence or two: the item points at it, and the
            // page continues it.
            if phase.downloading(hello) == 0 {
                menu.append(.item(Item("A model download stopped", toolTip: line)))
                menu.append(.item(Item("Open Wavescribe to Continue", .openModels, indent: 1)))
            } else {
                menu.append(.item(Item(line)))
            }
        }
        if let alert = lastAlert {
            let words = alert.station.isEmpty ? alert.text : alert.station + ": " + alert.text
            let title = words.count > 60 ? String(words.prefix(59)) + "…" : words
            menu.append(.item(Item("Last alert: " + title, .openLastAlert)))
        }
        if notificationsRefused {
            menu.append(
                .item(
                    Item(
                        "Notifications are off: turn on in System Settings…",
                        .openNotificationSettings,
                        toolTip:
                            "Alerts show only here and on the page while notifications are off.")))
        }
        menu.append(.separator)
        menu.append(.item(Item("Open Wavescribe", .openWindow, key: "o")))
        switch phase {
        case .running, .attached:
            let paused = hello?.paused == true
            menu.append(
                .item(
                    paused
                        ? Item("Resume Listening", .resume) : Item("Pause Listening", .pause)))
        case .stopped, .failed:
            menu.append(.item(Item("Start Wavescribe", .start)))
        case .starting, .restarting:
            break
        }
        if case .failed = phase {
            menu.append(.item(Item("Why It Could Not Start…", .showFailure)))
        }
        menu += readAlongItems
        menu.append(.separator)
        menu.append(.item(Item("Show Data Folder", .showDataFolder)))
        menu.append(.item(Item("Show Logs", .showLogs)))
        menu.append(
            .item(
                Item(
                    "Copy Command-Line Tool Path", .copyCommandPath,
                    toolTip: "The wavescribe command for Terminal or an assistant on this Mac: "
                        + commandPath)))
        menu.append(.item(Item("Licences", .showLicences)))
        menu.append(.separator)
        menu.append(.item(Item("Quit Wavescribe", .quit, key: "q")))
        return menu
    }

    /// The toggle that lets phones and computers on this network read the page, and, while it
    /// is on and the app's own server runs, the address to type and a code to scan.
    private var readAlongItems: [Entry] {
        let toggle =
            phase == .attached
            ? Item(
                "Let Devices on This Wi-Fi Read Along", ticked: readAlong,
                toolTip: "Wavescribe was started outside the app: start it with --lan instead.")
            : Item(
                "Let Devices on This Wi-Fi Read Along", .toggleReadAlong, ticked: readAlong,
                toolTip: """
                    Phones and computers on the same Wi-Fi can open the page and read along; they \
                    can't change anything. Wavescribe starts again to switch. With the macOS \
                    firewall on, macOS asks once whether to accept incoming connections.
                    """)
        guard readAlong, phase == .running, let address = readAlongAddress else {
            return [.item(toggle)]
        }
        return [
            .item(toggle),
            .item(
                Item(
                    address, .copyReadAlongAddress, indent: 1,
                    toolTip:
                        "Click to copy. On a phone on the same Wi-Fi, open this in the browser.")),
            .item(Item("Code to Scan with a Phone", indent: 1, code: address)),
        ]
    }

    // MARK: What the items copy

    /// `http://<this Mac's local name>.local:<port>`, the name macOS's Bonjour answers to; nil
    /// without a name or a port.
    package static func readAlongAddress(localName: String?, port: Int?) -> String? {
        guard let port, let localName, !localName.isEmpty else { return nil }
        return "http://\(localName).local:\(port)"
    }

    /// The command's path as a shell takes it: quoted when it has a space in it.
    package static func forShell(_ path: String) -> String {
        guard path.contains(" ") else { return path }
        return "'" + path.replacingOccurrences(of: "'", with: "'\\''") + "'"
    }
}
