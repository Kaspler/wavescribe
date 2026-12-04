// SPDX-License-Identifier: Apache-2.0

/// How long the app waits for a server it started to become ready: two minutes, and past them
/// for as long as the server keeps working. A first start after an upgrade can take longer while
/// it copies a large data folder and brings it up to date, before it listens. Working means a
/// twentieth of a processor core, or a megabyte written to disk, since the last look; a server
/// that does less is taken to be stuck. None is waited for longer than half an hour.
package struct StartPatience: Sendable {
    /// What a process has done since it started: processor time and bytes written to disk.
    package struct Work: Equatable, Sendable {
        package var cpuNanoseconds: UInt64
        package var bytesWritten: UInt64

        package init(cpuNanoseconds: UInt64, bytesWritten: UInt64) {
            self.cpuNanoseconds = cpuNanoseconds
            self.bytesWritten = bytesWritten
        }
    }

    package static let firstWaitSeconds = 120.0
    package static let longestWaitSeconds = 1800.0
    /// How often the server's work is looked at.
    package static let lookEverySeconds = 15.0

    private var last: (seconds: Double, work: Work)?

    package init() {}

    /// One look, `seconds` after the server was launched, with what it has done so far (nil
    /// when that can't be read, which leaves the two minutes alone): whether to stop waiting
    /// and restart it.
    package mutating func givesUp(after seconds: Double, work: Work?) -> Bool {
        let before = last
        last = work.map { (seconds, $0) }
        if seconds >= Self.longestWaitSeconds { return true }
        if seconds < Self.firstWaitSeconds { return false }
        guard let work, let before, seconds > before.seconds else { return true }
        let cpu =
            work.cpuNanoseconds > before.work.cpuNanoseconds
            ? Double(work.cpuNanoseconds - before.work.cpuNanoseconds) / 1e9 : 0
        let written =
            work.bytesWritten > before.work.bytesWritten
            ? work.bytesWritten - before.work.bytesWritten : 0
        return cpu < (seconds - before.seconds) / 20 && written < 1_000_000
    }
}
