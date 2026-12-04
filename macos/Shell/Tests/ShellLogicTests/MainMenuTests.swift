// SPDX-License-Identifier: Apache-2.0

import AppKit
import Testing

@testable import ShellLogic

private func menu(_ title: String) -> MainMenu.Menu? {
    MainMenu.menus.first { $0.title == title }
}

/// A menu as a person reads it: each title with its key, "—" for a separator; a hidden item
/// isn't read.
private func read(_ menu: MainMenu.Menu?) -> [String] {
    (menu?.entries ?? []).compactMap { entry in
        switch entry {
        case .separator: return "—"
        case .services: return "Services"
        case .item(let item) where item.hidden: return nil
        case .item(let item):
            return item.key.isEmpty ? item.title : item.title + " " + item.shortcut
        }
    }
}

private let allItems = MainMenu.menus.flatMap(\.items)

@Suite("Main menu")
struct MainMenuTests {
    @Test("the menus are a Mac app's, in its order")
    func titles() {
        #expect(
            MainMenu.menus.map(\.title) == [
                "Wavescribe", "File", "Edit", "View", "Radio", "Window", "Help",
            ])
    }

    @Test(
        "each menu's items and keys",
        arguments: [
            (
                "Wavescribe",
                [
                    "About Wavescribe", "—", "Settings… ⌘,", "—", "Services", "—",
                    "Hide Wavescribe ⌘H", "Hide Others ⌥⌘H", "Show All", "—", "Quit Wavescribe ⌘Q",
                ]
            ),
            (
                "File",
                [
                    "Add a Station from the Internet… ⌘N", "Add a Station from the Radio… ⇧⌘N", "—",
                    "Close Window ⌘W",
                ]
            ),
            (
                "Edit",
                [
                    "Undo ⌘Z", "Redo ⇧⌘Z", "—", "Cut ⌘X", "Copy ⌘C", "Paste ⌘V",
                    "Paste and Match Style ⌥⇧⌘V", "Delete", "Select All ⌘A", "—", "Find… ⌘F",
                ]
            ),
            (
                "View",
                [
                    "Read ⌘1", "Radio ⌘2", "Internet ⌘3", "—", "Make Text Bigger ⌘+",
                    "Make Text Smaller ⌘-", "Actual Size ⌘0", "—", "Reload the Window ⌘R", "—",
                    "Enter Full Screen ⌃⌘F",
                ]
            ),
            (
                "Radio",
                ["My Setup", "Add a Receiver…", "Look Around", "Caught", "—", "Stop Sound ⌘."]
            ),
            (
                "Window",
                ["Minimize ⌘M", "Zoom", "—", "Wavescribe", "—", "Bring All to Front"]
            ),
            (
                "Help",
                [
                    "Wavescribe Help ⌘?", "—", "Getting Started", "Hardware", "Radio",
                    "Troubleshooting", "—", "Show Logs", "Copy Details for a Report", "Licences",
                ]
            ),
        ])
    func items(title: String, expected: [String]) {
        #expect(read(menu(title)) == expected)
    }

    @Test("⌘= makes the text bigger too, unseen")
    func hiddenBigger() {
        let bigger = menu("View")?.items.filter { $0.action == .zoomIn } ?? []
        #expect(bigger.map(\.shortcut) == ["⌘+", "⌘="])
        #expect(bigger.map(\.hidden) == [false, true])
    }

    @Test("no two items share a key")
    func keysUnique() {
        let keys = allItems.filter { !$0.key.isEmpty }.map(\.shortcut)
        #expect(keys.count == Set(keys).count)
    }

    @Test("an item that opens the page waits for it; the others don't")
    func waitsForPage() {
        let waiting = allItems.filter(\.action.needsPage).map(\.title)
        #expect(
            waiting == [
                "Settings…", "Add a Station from the Internet…", "Add a Station from the Radio…",
                "Find…", "Read", "Radio", "Internet", "Reload the Window", "My Setup",
                "Add a Receiver…", "Look Around", "Caught", "Stop Sound", "Wavescribe Help",
                "Getting Started", "Hardware", "Radio", "Troubleshooting",
            ])
    }

    @Test(
        "the page's routes",
        arguments: [
            ("Settings…", "/settings"), ("Find…", "/find"), ("Add a Receiver…", "/radio/setup/add"),
            ("Wavescribe Help", "/help/mac-app"),
            ("Troubleshooting", "/help/getting-started/troubleshooting"),
        ])
    func routes(title: String, route: String) {
        #expect(allItems.first { $0.title == title }?.action == .page(route))
    }

    @Test("View's places are the page's, each at its own route")
    func places() {
        let places = (menu("View")?.items ?? []).compactMap { item -> String? in
            guard case .place(let place) = item.action else { return nil }
            return place
        }
        #expect(places == ["read", "radio", "internet"])
        #expect(places.map { Places.routes[$0] } == ["/", "/radio", "/internet"])
        #expect(places.map { Places.route(for: $0) } == ["/", "/radio", "/internet"])
    }

    @Test("macOS's own items name an action that takes the sender")
    func systemActions() {
        let names = allItems.compactMap { item -> String? in
            guard case .system(let name) = item.action else { return nil }
            return name
        }
        #expect(names.count == 17)
        #expect(names.allSatisfy { $0.hasSuffix(":") && !$0.dropLast().contains(":") })
    }

    // A misspelt name would only dim its item: the app, the window or a text view must have it.
    @Test(
        "AppKit answers each of macOS's own items",
        arguments: allItems.compactMap { item -> String? in
            guard case .system(let name) = item.action else { return nil }
            return name
        })
    func systemActionsExist(name: String) {
        let action = NSSelectorFromString(name)
        #expect(
            [NSApplication.self, NSWindow.self, NSTextView.self].contains {
                $0.instancesRespond(to: action)
            })
    }

    @Test("macOS lists the windows in Window and searches menus from Help")
    func roles() {
        #expect(MainMenu.menus.map(\.role) == [nil, nil, nil, nil, nil, .windows, .help])
    }

    @Test("a key shows its modifiers in a Mac menu's order")
    func shortcut() {
        let item = MainMenu.Item("x", .about, key: "v", [.command, .shift, .option, .control])
        #expect(item.shortcut == "⌃⌥⇧⌘V")
        #expect(MainMenu.Item("x", .about).shortcut == "")
    }
}
