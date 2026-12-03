// SPDX-License-Identifier: Apache-2.0

/// How long the app waits before it starts its server again: 2 s after the first restart in a
/// row, then 4, 8 and so on, a minute at most. A server that ran five minutes before it ended
/// starts the count again.
package struct RestartDelay: Sendable {
    /// Restarts in a row so far.
    package private(set) var restarts = 0

    /// A server that ran this long before it ended starts the count again.
    package static let steadyAfterSeconds = 300.0

    package init() {}

    /// The server ended after running `seconds`.
    package mutating func ended(after seconds: Double) {
        if seconds > Self.steadyAfterSeconds { restarts = 0 }
    }

    /// Counts one restart and gives how many seconds to wait before it.
    package mutating func next() -> Double {
        restarts += 1
        return min(60, Double(1 << min(restarts, 6)))
    }
}
