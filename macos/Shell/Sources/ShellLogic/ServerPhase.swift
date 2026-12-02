// SPDX-License-Identifier: Apache-2.0

import Foundation

/// Where the app's server stands, as the menu-bar item, the window and the notifications see it.
package enum ServerPhase: Equatable, Sendable {
    case starting
    case running  // our own server answers
    case attached  // another Wavescribe for the same home answers
    case restarting(at: Date)
    case stopped
    case failed(String)

    /// A Wavescribe answers for this home: the app's own, or another one it uses.
    package var answers: Bool { self == .running || self == .attached }
}
