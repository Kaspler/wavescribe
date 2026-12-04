// SPDX-License-Identifier: Apache-2.0

import Foundation
import ShellLogic

/// Where the app finds its parts and keeps its data.
enum Paths {
    static let environment = ProcessInfo.processInfo.environment

    /// The `wavescribe` command, for Terminal and for the app's own server: the app's Python with
    /// the app's home, caches and Helpers (`Shell/wavescribe`).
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
    static var readyFile: URL { home.appending(path: "data/serve.json") }
    static var logs: URL { home.appending(path: "data/logs", directoryHint: .isDirectory) }

    /// The app is where it should run from: an Applications folder, not a disk image, the
    /// Downloads folder or a randomised read-only copy (App Translocation).
    static var inApplications: Bool {
        Placement.inApplications(
            Bundle.main.bundleURL.standardizedFileURL.path,
            home: FileManager.default.homeDirectoryForCurrentUser.path)
    }
}
