// SPDX-License-Identifier: Apache-2.0

import Foundation

/// Where the app finds its parts and keeps its data.
enum Paths {
    static let environment = ProcessInfo.processInfo.environment

    /// The bundled Python, which runs the server.
    static var python: URL { Bundle.main.resourceURL!.appending(path: "python/bin/python3") }
    /// ffmpeg, ffprobe and the receiver tools (rtl_sdr, rtl_power, rtl_test), first on the
    /// server's `PATH`.
    static var helpers: URL { Bundle.main.bundleURL.appending(path: "Contents/Helpers") }
    /// The `wavescribe` command for Terminal: the app's Python with the app's home.
    static var command: URL {
        Bundle.main.bundleURL.appending(path: "Contents/Resources/bin/wavescribe")
    }
    static var notices: URL {
        Bundle.main.resourceURL!.appending(path: "Licenses/THIRD-PARTY-NOTICES.txt")
    }

    /// Settings, history and models: WAVESCRIBE_HOME when set, else Application Support.
    static let home: URL = {
        if let home = environment["WAVESCRIBE_HOME"], !home.isEmpty {
            return URL(filePath: home, directoryHint: .isDirectory)
        }
        return FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appending(path: "Wavescribe", directoryHint: .isDirectory)
    }()
    static let caches: URL = FileManager.default
        .urls(for: .cachesDirectory, in: .userDomainMask)[0]
        .appending(path: "Wavescribe", directoryHint: .isDirectory)
    static var readyFile: URL { home.appending(path: "data/serve.json") }
    static var logs: URL { home.appending(path: "data/logs", directoryHint: .isDirectory) }

    /// The app is where it should run from: an Applications folder, not a disk image, the
    /// Downloads folder or a randomised read-only copy (App Translocation).
    static var inApplications: Bool {
        let path = Bundle.main.bundleURL.standardizedFileURL.path
        let user = FileManager.default.homeDirectoryForCurrentUser.appending(path: "Applications")
        return !path.contains("/AppTranslocation/")
            && (path.hasPrefix("/Applications/") || path.hasPrefix(user.path + "/"))
    }
}
