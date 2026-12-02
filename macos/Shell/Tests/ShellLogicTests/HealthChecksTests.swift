// SPDX-License-Identifier: Apache-2.0

import Testing

@testable import ShellLogic

/// Each check's verdict in turn, from a fresh count: what the app does where the server is
/// taken to be gone, nil elsewhere.
private func verdicts(_ whose: HealthChecks.Whose, answered: [Bool]) -> [HealthChecks.Gone?] {
    var checks = HealthChecks(whose)
    return answered.map { checks.record(answered: $0) }
}

private func missing(_ count: Int) -> [Bool] { Array(repeating: false, count: count) }

@Suite struct HealthChecksTests {
    @Test func anAttachedServerThatMissesThreeChecksInARowIsReplacedByOneOfTheApps() {
        #expect(verdicts(.attached, answered: missing(3)) == [nil, nil, .startOwn])
    }

    @Test func aServerTheAppStartedThatStopsAnsweringIsRestarted() {
        let said = verdicts(.started, answered: missing(HealthChecks(.started).missesBeforeGone))
        #expect(said.dropLast().allSatisfy { $0 == nil })
        #expect(said.last == .restart)
    }

    @Test(arguments: [HealthChecks.Whose.started, .attached])
    func oneAnsweredCheckStartsTheCountAgain(whose: HealthChecks.Whose) {
        let limit = HealthChecks(whose).missesBeforeGone
        let said = verdicts(whose, answered: missing(limit - 1) + [true] + missing(limit))
        #expect(said.dropLast().allSatisfy { $0 == nil })
        #expect(said.last != nil)
    }

    @Test(arguments: [HealthChecks.Whose.started, .attached])
    func aServerThatAnswersIsNeverGone(whose: HealthChecks.Whose) {
        let answering = Array(repeating: true, count: 20)
        #expect(verdicts(whose, answered: answering).allSatisfy { $0 == nil })
    }
}
