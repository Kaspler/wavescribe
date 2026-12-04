// SPDX-License-Identifier: Apache-2.0

import Foundation

/// The app's two logs in `data/logs` of the home:
///
/// - `shell.log`: what the app did (started, stopped, restarted the server, and why);
/// - `server-output.log`: the server's own output (stdout and stderr), which it writes straight
///   to the file, so it never depends on the app reading a pipe (or on the app being alive).
///
/// Each stays under about 5 MB, checked at the start and then every minute, with one older file
/// kept as `.1`. The server keeps its file open, so that one is copied to `.1` and emptied in
/// place; it appends, so it carries on at the new end.
final class ShellLog: @unchecked Sendable {
    static let shared = ShellLog()

    static var shellURL: URL { Paths.logs.appending(path: "shell.log") }
    static var serverURL: URL { Paths.logs.appending(path: "server-output.log") }

    static let limit = 5_000_000

    private let lock = NSLock()
    private var file: FileHandle?
    private let formatter = ISO8601DateFormatter()
    private var timer: DispatchSourceTimer?

    func open() {
        try? FileManager.default.createDirectory(at: Paths.logs, withIntermediateDirectories: true)
        Self.rotate(Self.serverURL)
        lock.withLock { file = Self.appending(Self.shellURL) }
        let timer = DispatchSource.makeTimerSource(queue: .global(qos: .utility))
        timer.schedule(deadline: .now() + 60, repeating: 60, leeway: .seconds(10))
        timer.setEventHandler { [weak self] in self?.trim() }
        timer.resume()
        self.timer = timer
    }

    /// Keeps both logs under the limit while the app runs.
    func trim() {
        lock.withLock {
            if Self.size(Self.shellURL) > Self.limit {
                try? file?.close()
                file = Self.appending(Self.shellURL)  // moves the full one to .1 first
            }
        }
        let server = Self.serverURL
        if Self.size(server) > Self.limit {
            let old = server.appendingPathExtension("1")
            try? FileManager.default.removeItem(at: old)
            try? FileManager.default.copyItem(at: server, to: old)
            truncate(server.path, 0)
        }
    }

    private static func size(_ url: URL) -> Int {
        (try? FileManager.default.attributesOfItem(atPath: url.path)[.size] as? Int) ?? 0
    }

    func write(_ message: String) {
        let line = formatter.string(from: Date()) + " " + message + "\n"
        lock.withLock { file?.write(Data(line.utf8)) }
    }

    /// A handle that appends to the server's output file, for the server process.
    static func serverOutput() -> FileHandle? {
        appending(serverURL)
    }

    /// The last lines the server wrote, for an error message.
    static func lastServerLines(_ count: Int) -> [String] {
        guard let handle = try? FileHandle(forReadingFrom: serverURL),
            let end = try? handle.seekToEnd()
        else { return [] }
        try? handle.seek(toOffset: end > 8192 ? end - 8192 : 0)
        let text = String(decoding: handle.readDataToEndOfFile(), as: UTF8.self)
        let lines = text.split(separator: "\n", omittingEmptySubsequences: true)
        // Only this run's lines: the app writes a marker before each start.
        let run =
            lines.lastIndex { $0.hasPrefix(runMarker) }.map { lines[($0 + 1)...] } ?? lines[...]
        return run.suffix(count).map(String.init)
    }

    static let runMarker = "----- Wavescribe app: starting the server"

    private static func rotate(_ url: URL) {
        guard size(url) > limit else { return }
        let old = url.appendingPathExtension("1")
        try? FileManager.default.removeItem(at: old)
        try? FileManager.default.moveItem(at: url, to: old)
    }

    private static func appending(_ url: URL) -> FileHandle? {
        rotate(url)
        let fd = Darwin.open(url.path, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0o600)
        return fd < 0 ? nil : FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    }
}
