// SPDX-License-Identifier: Apache-2.0

import Foundation
import Testing

@testable import ShellLogic

@Suite struct ServerPhaseTests {
    @Test(arguments: [ServerPhase.running, .attached])
    func aServerAnswersWhenItIsOursOrOneWeUse(phase: ServerPhase) {
        #expect(phase.answers)
    }

    @Test(arguments: [
        ServerPhase.starting, .restarting(at: Date()), .stopped, .failed("port taken"),
    ])
    func noServerAnswersWhileStartingStoppedOrFailed(phase: ServerPhase) {
        #expect(!phase.answers)
    }
}
