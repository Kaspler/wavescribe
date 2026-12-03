// SPDX-License-Identifier: Apache-2.0

import Testing

@testable import ShellLogic

@Suite struct RestartDelayTests {
    @Test func restartsInARowWaitTwiceAsLongEachTimeUpToAMinute() {
        var delays = RestartDelay()
        let waits = (1...8).map { _ in delays.next() }
        #expect(waits == [2, 4, 8, 16, 32, 60, 60, 60])
    }

    @Test func aServerThatRanFiveMinutesStartsTheCountAgain() {
        var delays = RestartDelay()
        _ = (1...4).map { _ in delays.next() }
        delays.ended(after: 299)
        #expect(delays.next() == 32)
        delays.ended(after: 301)
        #expect(delays.next() == 2)
    }
}
