// SPDX-License-Identifier: Apache-2.0

import AppKit
import WebKit

/// The page's web view, whose context menu is the one `ContextMenu` leaves.
final class PageView: WKWebView {
    override func willOpenMenu(_ menu: NSMenu, with event: NSEvent) {
        #if DEBUG
            ContextMenu.trim(menu, inspector: true)
        #else
            ContextMenu.trim(menu)
        #endif
        super.willOpenMenu(menu, with: event)
    }
}

/// What a right-click in the window shows: what macOS gives for text, selected or in a field,
/// and nothing that treats the window as a browser.
///
/// WebKit names most of its items (`WKMenuItemIdentifier<name>`). A menu with Copy, Paste,
/// Look Up or the spelling menu is one for text: it keeps the named items for text (`kept`) and
/// the unnamed ones beside them (Cut, spelling guesses, Services); every other named item goes
/// (Reload, Back, Forward, opening or downloading a link, an image or media, Copy Link, Search
/// with…, Quick Note, media controls, Inspect Element outside a debug build). A menu without
/// text loses everything, so none opens. Where the page shows its own menu, WebKit opens none.
enum ContextMenu {
    static let prefix = "WKMenuItemIdentifier"
    /// The items that make it a menu for text.
    static let text: Set<String> = ["Copy", "Paste", "LookUp", "SpellingMenu"]
    /// The named items a menu for text keeps.
    static let kept: Set<String> = text.union([
        "Translate", "ShareMenu", "SpeechMenu", "ShowSpellingPanel", "CheckSpelling",
        "CheckSpellingWhileTyping", "CheckGrammarWithSpelling", "SubstitutionsMenu",
        "ShowSubstitutions", "SmartCopyPaste", "SmartDashes", "SmartLinks", "SmartQuotes",
        "TextReplacement", "WritingTools", "Proofread", "Rewrite", "Summarize",
    ])

    static func trim(_ menu: NSMenu, inspector: Bool = false) {
        let forText = menu.items.contains { name(of: $0).map(text.contains) ?? false }
        for item in menu.items.reversed() where !item.isSeparatorItem {
            let keep: Bool
            if let name = name(of: item) {
                keep = forText && (kept.contains(name) || (inspector && name == "InspectElement"))
            } else {
                keep = forText
            }
            if !keep { menu.removeItem(item) }
        }
        // No separator first, last or after another.
        var previousWasSeparator = true
        for item in menu.items {
            if item.isSeparatorItem && previousWasSeparator { menu.removeItem(item) }
            previousWasSeparator = item.isSeparatorItem
        }
        if let last = menu.items.last, last.isSeparatorItem { menu.removeItem(last) }
    }

    /// WebKit's name for an item, or nil for one it doesn't name.
    static func name(of item: NSMenuItem) -> String? {
        guard let raw = item.identifier?.rawValue, raw.hasPrefix(prefix) else { return nil }
        return String(raw.dropFirst(prefix.count))
    }
}
