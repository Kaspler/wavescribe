// SPDX-License-Identifier: Apache-2.0

import Foundation

/// The page's places, so the window reopens where it was left. What is kept is a place's name
/// in the app's own words ("read", "radio", "settings/health", "help"), never the page's
/// route: when the page's routes change, only these tables change, and a name they no longer
/// have opens Read.
/// Anything that isn't a place (an alert, a search, a question, chosen columns, a frequency) is
/// kept as the place it belongs to, which opens at its start: Read at now, Radio as it opens.
/// Which links open in the window, and at which address, is decided here too.
package enum Places {
    /// Each place's route in the page, by name.
    package static let routes: [String: String] = [
        "read": "/",
        "radio": "/radio",
        "radio-setup": "/radio/setup",
        "internet": "/internet",
        "settings": "/settings",
        "help": "/help",
    ]
    /// Names kept by earlier versions, and the place that took each over (where the page now
    /// sends its old address).
    package static let moved: [String: String] = [
        "listen": "radio",
        "find-air": "radio",
        "find-internet": "internet",
        "settings/stations": "read",
        "settings/receivers": "radio-setup",
    ]
    /// Settings' own pages (`/settings/<page>`).
    package static let settingsPages: Set<String> = [
        "alerts", "languages", "display", "storage", "connections", "health", "about",
    ]

    /// The place a route of the page (a URL's fragment, `/settings/health`) belongs to.
    package static func name(of route: String) -> String {
        let path = route.split(separator: "?", maxSplits: 1).first.map(String.init) ?? ""
        let parts = path.split(separator: "/").map(String.init)
        switch parts.first {
        case "settings":
            if parts.count > 1, settingsPages.contains(parts[1]) { return "settings/" + parts[1] }
            return "settings"
        case "radio":
            // Look around, Caught and a frequency are Radio's own; My setup is a place.
            return parts.count > 1 && parts[1] == "setup" ? "radio-setup" : "radio"
        case "internet":
            return "internet"  // Paste a link included
        case "help":
            return "help"  // any guide: Help opens again at its start
        default:
            return "read"
        }
    }

    /// The route to open for a kept name: its route, or Read's for none or one no longer known.
    package static func route(for kept: String?) -> String {
        guard let kept else { return "/" }
        let name = moved[kept] ?? kept
        if name.hasPrefix("settings/") {
            let page = String(name.dropFirst("settings/".count))
            return settingsPages.contains(page) ? "/settings/" + page : "/settings"
        }
        return routes[name] ?? "/"
    }

    /// Whether a link opens in the window: the local server's pages and what the page makes
    /// itself (blobs, data); anything else opens in the default browser.
    package static func opensInWindow(_ url: URL) -> Bool {
        if ["about", "blob", "data"].contains(url.scheme ?? "") { return true }
        return ["127.0.0.1", "localhost", "::1", "[::1]"].contains(url.host() ?? "")
    }

    /// The place to keep for an address the window shows, or nil for one that isn't the page's.
    package static func kept(for url: URL) -> String? {
        guard ["http", "https"].contains(url.scheme ?? ""), opensInWindow(url) else { return nil }
        return name(of: url.fragment ?? "/")
    }

    /// A route of the page at the window's own address (`base`, the local server). A link from
    /// the server (a notification's, an alert's) gives only its route, since its address may be
    /// the one other machines use.
    package static func address(of route: String, on base: URL) -> URL? {
        URL(string: "#" + route, relativeTo: base)?.absoluteURL
    }
}
