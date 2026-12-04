// SPDX-License-Identifier: Apache-2.0

import AppKit
import UserNotifications

/// The server's notifications, shown by the app (`notify` events on the server's event stream,
/// docs/FEED.md) with the app's name and icon and Wavescribe's own sounds; a click opens the
/// alert in the window. The app takes them over only while macOS allows its notifications;
/// until macOS has been asked, the server shows them itself, and once they are refused nobody
/// does (the app tells the server so): alerts still show in the menu and on the page.
///
/// In the app's defaults: `AskForNotifications` NO never asks macOS (it is asked once, the first
/// time a server answers); `ClaimNotifications` YES takes them over without the permission, so
/// each one fails and the server shows it (for development).
@MainActor
final class Notifications: NSObject, UNUserNotificationCenterDelegate {
    /// Whether the app takes the notifications over.
    private(set) var claiming = UserDefaults.standard.bool(forKey: "ClaimNotifications")
    /// Whether the app's notifications were refused in macOS (and aren't claimed anyway).
    private(set) var refused = false
    /// Called when `claiming` or `refused` changes.
    var onChange: () -> Void = {}
    /// Called with a clicked notification's page link (nil for none).
    var onOpen: (URL?) -> Void = { _ in }

    private let center = UNUserNotificationCenter.current()

    override init() {
        super.init()
        center.delegate = self
    }

    /// Reads whether macOS allows the app's notifications and, with `ask`, asks once if it
    /// hasn't been asked yet.
    func check(ask: Bool) {
        Task {
            var status = await center.notificationSettings().authorizationStatus
            let mayAsk =
                UserDefaults.standard.object(forKey: "AskForNotifications") == nil
                || UserDefaults.standard.bool(forKey: "AskForNotifications")
            if status == .notDetermined, ask, mayAsk {
                ShellLog.shared.write("asking macOS whether Wavescribe may show notifications")
                let granted = (try? await center.requestAuthorization(options: [.alert, .sound]))
                status = granted == true ? .authorized : .denied
            }
            let allowed = status == .authorized || status == .provisional
            let now = allowed || UserDefaults.standard.bool(forKey: "ClaimNotifications")
            let macOS = allowed ? "allowed" : "not allowed"
            ShellLog.shared.write(
                "notifications: \(macOS) by macOS (\(status.rawValue)), shown by the "
                    + (now ? "app" : "server"))
            let off = status == .denied && !now
            if now != claiming || off != refused {
                claiming = now
                refused = off
                onChange()
            }
        }
    }

    /// Shows one `notify` event: nil once macOS has it, else why it couldn't.
    func show(_ event: [String: Any]) async -> String? {
        let content = UNMutableNotificationContent()
        content.title = event["title"] as? String ?? "Wavescribe"
        content.body = event["body"] as? String ?? ""
        content.sound = Self.sound(event["sound"] as? String)
        ShellLog.shared.write("notification sound: \(Self.describe(event["sound"] as? String))")
        if let alert = event["alert_id"] as? Int { content.threadIdentifier = "alert-\(alert)" }
        if let page = event["page_url"] as? String { content.userInfo = ["page_url": page] }
        let id = event["id"] as? String ?? UUID().uuidString
        let request = UNNotificationRequest(identifier: id, content: content, trigger: nil)
        do {
            try await center.add(request)
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    /// `sound`: nil is silent; a name the app carries (`<name>.caf` in its resources) plays
    /// that file; "system" or any other name plays the system's notification sound.
    static func sound(_ name: String?) -> UNNotificationSound? {
        guard let name else { return nil }
        guard let file = bundled(name) else { return .default }
        return UNNotificationSound(named: UNNotificationSoundName(file))
    }

    static func describe(_ name: String?) -> String {
        guard let name else { return "none" }
        return bundled(name) ?? "the system's"
    }

    private static func bundled(_ name: String) -> String? {
        Bundle.main.url(forResource: name, withExtension: "caf") != nil ? name + ".caf" : nil
    }

    // Shown while the app is in front too, as when it isn't.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        [.banner, .list, .sound]
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse
    ) async {
        let page = response.notification.request.content.userInfo["page_url"] as? String
        await MainActor.run { onOpen(page.flatMap(URL.init(string:))) }
    }
}
