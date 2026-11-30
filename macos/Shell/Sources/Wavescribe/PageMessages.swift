// SPDX-License-Identifier: Apache-2.0

import AppKit
import WebKit

/// What the page may ask of the app, through
/// `window.webkit.messageHandlers.wavescribe.postMessage({action: …})`. It is heard only from
/// the main frame of the app's own page (the local server the window shows); anything else,
/// and any other action, is ignored. A browser tab has no such handler, so the page offers
/// these only in the app.
///
/// - `quit`: the app quits, as ⌘Q does.
@MainActor
final class PageMessages: NSObject, WKScriptMessageHandler {
    static let name = "wavescribe"
    /// Whether a frame's origin is the app's own page (``MainWindow/isOwnPage(_:)``).
    var isOwnPage: (WKSecurityOrigin) -> Bool = { _ in false }
    var quit: () -> Void = { NSApp.terminate(nil) }

    func userContentController(
        _ controller: WKUserContentController, didReceive message: WKScriptMessage
    ) {
        guard message.frameInfo.isMainFrame,
            isOwnPage(message.frameInfo.securityOrigin),
            let body = message.body as? [String: Any], let action = body["action"] as? String
        else { return }
        switch action {
        case "quit": quit()
        default: break
        }
    }
}
