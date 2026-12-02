// SPDX-License-Identifier: Apache-2.0

/// The health checks of a running server (`GET /api/hello`, every few seconds): how many it
/// missed in a row, and what the app does once it is taken to be gone.
package struct HealthChecks: Sendable {
    /// Whose server it is: one this app started, or another Wavescribe for the same home that
    /// the app uses.
    package enum Whose: Sendable {
        case started
        case attached
    }

    /// What the app does with a server taken to be gone.
    package enum Gone: Equatable, Sendable {
        /// Its own server stopped answering: stop it and start it again.
        case restart
        /// The other Wavescribe went away: start one of its own.
        case startOwn
    }

    package let whose: Whose
    package private(set) var missed = 0

    package init(_ whose: Whose) {
        self.whose = whose
    }

    /// Checks missed in a row before the server is taken to be gone. About a minute for the
    /// app's own server, since a restart loads its models again and a busy server may be slow
    /// to answer for a while; three for another Wavescribe, since starting one's own while that
    /// one still runs ends at once (it then uses that one again).
    package var missesBeforeGone: Int { whose == .started ? 10 : 3 }

    /// Counts one check: what to do once the server is taken to be gone, else nil.
    package mutating func record(answered: Bool) -> Gone? {
        if answered {
            missed = 0
            return nil
        }
        missed += 1
        guard missed >= missesBeforeGone else { return nil }
        return whose == .started ? .restart : .startOwn
    }
}
