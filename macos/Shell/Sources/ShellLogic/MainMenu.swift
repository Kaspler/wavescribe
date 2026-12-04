// SPDX-License-Identifier: Apache-2.0

/// The menus at the top of the screen while the window is open: a Mac app's, each item a shortcut
/// to something the app or its page does elsewhere too. The app only draws them, so `swift test`
/// checks each menu, item, key and what it does; an item that opens the page waits for it.
package enum MainMenu {
    /// What choosing an item does.
    package enum Action: Equatable, Sendable {
        /// A route of the page (`/radio/setup`).
        case page(String)
        /// One of the page's places, by its name in ``Places``.
        case place(String)
        case about
        case zoomIn
        case zoomOut
        case actualSize
        case reload
        /// What the page's Now playing bar's Stop does (`window.wavescribe.stopSound()`).
        case stopSound
        /// The window, closed or not.
        case showWindow
        case showLogs
        /// What someone helping needs to know about this Wavescribe and this Mac.
        case copyReport
        case licences
        /// What macOS does itself, by its action's name (`cut:`), for the window in front or
        /// the app.
        case system(String)

        /// Whether it opens or acts on the page, and so waits while no server answers.
        package var needsPage: Bool {
            switch self {
            case .page, .place, .reload, .stopSound: return true
            default: return false
            }
        }
    }

    package enum Modifier: String, CaseIterable, Sendable {
        // In the order a Mac menu shows them.
        case control = "⌃"
        case option = "⌥"
        case shift = "⇧"
        case command = "⌘"
    }

    package struct Item: Equatable, Sendable {
        package var title: String
        package var action: Action
        package var key: String
        package var modifiers: Set<Modifier>
        /// Not shown, but its key works.
        package var hidden: Bool

        package init(
            _ title: String, _ action: Action, key: String = "",
            _ modifiers: Set<Modifier> = [.command], hidden: Bool = false
        ) {
            self.title = title
            self.action = action
            self.key = key
            self.modifiers = modifiers
            self.hidden = hidden
        }

        /// The key as the menu shows it, ⌥⌘H, or "" for none.
        package var shortcut: String {
            guard !key.isEmpty else { return "" }
            return Modifier.allCases.filter(modifiers.contains).map(\.rawValue).joined()
                + key.uppercased()
        }
    }

    package enum Entry: Equatable, Sendable {
        case item(Item)
        case separator
        /// macOS's Services menu.
        case services
    }

    /// A menu macOS adds to itself.
    package enum Role: Sendable {
        /// It lists the app's windows.
        case windows
        /// It gets macOS's menu search.
        case help
    }

    package struct Menu: Equatable, Sendable {
        package var title: String
        package var entries: [Entry]
        package var role: Role?

        package init(title: String, role: Role? = nil, entries: [Entry]) {
            self.title = title
            self.entries = entries
            self.role = role
        }

        package var items: [Item] {
            entries.compactMap { entry in
                guard case .item(let item) = entry else { return nil }
                return item
            }
        }
    }

    /// The View menu's places: title, place (its route is in ``Places``) and key.
    package static let places = [
        ("Read", "read", "1"),
        ("Radio", "radio", "2"),
        ("Internet", "internet", "3"),
    ]

    /// The menus, left to right.
    package static let menus: [Menu] = [
        Menu(
            title: "Wavescribe",
            entries: [
                .item(Item("About Wavescribe", .about)),
                .separator,
                .item(Item("Settings…", .page("/settings"), key: ",")),
                .separator,
                .services,
                .separator,
                .item(Item("Hide Wavescribe", .system("hide:"), key: "h")),
                .item(
                    Item(
                        "Hide Others", .system("hideOtherApplications:"), key: "h",
                        [.command, .option])),
                .item(Item("Show All", .system("unhideAllApplications:"))),
                .separator,
                .item(Item("Quit Wavescribe", .system("terminate:"), key: "q")),
            ]),
        // The page's two ways to add a station (Add a station asks which).
        Menu(
            title: "File",
            entries: [
                .item(Item("Add a Station from the Internet…", .page("/internet"), key: "n")),
                .item(
                    Item(
                        "Add a Station from the Radio…", .page("/radio"), key: "n",
                        [.command, .shift])),
                .separator,
                .item(Item("Close Window", .system("performClose:"), key: "w")),
            ]),
        Menu(
            title: "Edit",
            entries: [
                .item(Item("Undo", .system("undo:"), key: "z")),
                .item(Item("Redo", .system("redo:"), key: "z", [.command, .shift])),
                .separator,
                .item(Item("Cut", .system("cut:"), key: "x")),
                .item(Item("Copy", .system("copy:"), key: "c")),
                .item(Item("Paste", .system("paste:"), key: "v")),
                .item(
                    Item(
                        "Paste and Match Style", .system("pasteAsPlainText:"), key: "v",
                        [.command, .option, .shift])),
                .item(Item("Delete", .system("delete:"))),
                .item(Item("Select All", .system("selectAll:"), key: "a")),
                .separator,
                // Read, with its search box focused.
                .item(Item("Find…", .page("/find"), key: "f")),
            ]),
        Menu(
            title: "View",
            entries: places.map { .item(Item($0.0, .place($0.1), key: $0.2)) } + [
                .separator,
                .item(Item("Make Text Bigger", .zoomIn, key: "+")),
                // ⌘= as well as ⌘+, which needs Shift on most keyboards.
                .item(Item("Make Text Bigger", .zoomIn, key: "=", hidden: true)),
                .item(Item("Make Text Smaller", .zoomOut, key: "-")),
                .item(Item("Actual Size", .actualSize, key: "0")),
                .separator,
                .item(Item("Reload the Window", .reload, key: "r")),
                .separator,
                .item(
                    Item(
                        "Enter Full Screen", .system("toggleFullScreen:"), key: "f",
                        [.command, .control])),
            ]),
        Menu(
            title: "Radio",
            entries: [
                .item(Item("My Setup", .page("/radio/setup"))),
                // My setup, with adding one open.
                .item(Item("Add a Receiver…", .page("/radio/setup/add"))),
                .item(Item("Look Around", .page("/radio/look"))),
                .item(Item("Caught", .page("/radio/caught"))),
                .separator,
                .item(Item("Stop Sound", .stopSound, key: ".")),
            ]),
        Menu(
            title: "Window", role: .windows,
            entries: [
                .item(Item("Minimize", .system("performMiniaturize:"), key: "m")),
                .item(Item("Zoom", .system("performZoom:"))),
                .separator,
                .item(Item("Wavescribe", .showWindow)),
                .separator,
                .item(Item("Bring All to Front", .system("arrangeInFront:"))),
            ]),
        Menu(
            title: "Help", role: .help,
            entries: [
                // The app's own guide.
                .item(Item("Wavescribe Help", .page("/help/mac-app"), key: "?")),
                .separator,
                .item(Item("Getting Started", .page("/help/getting-started"))),
                .item(Item("Hardware", .page("/help/hardware"))),
                .item(Item("Radio", .page("/help/radio"))),
                .item(Item("Troubleshooting", .page("/help/getting-started/troubleshooting"))),
                .separator,
                .item(Item("Show Logs", .showLogs)),
                .item(Item("Copy Details for a Report", .copyReport)),
                .item(Item("Licences", .licences)),
            ]),
    ]
}
