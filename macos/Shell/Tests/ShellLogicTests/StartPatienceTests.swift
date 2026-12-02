// SPDX-License-Identifier: Apache-2.0

import Testing

@testable import ShellLogic

private typealias Work = StartPatience.Work

/// Looks every 15 s from launch, each with the work done so far; the verdicts in turn.
private func verdicts(_ works: [Work?]) -> [Bool] {
    var patience = StartPatience()
    return works.enumerated().map { look, work in
        patience.givesUp(after: Double(look) * StartPatience.lookEverySeconds, work: work)
    }
}

/// The work of a server that used `cpu` seconds of processor time per look and wrote `bytes`
/// per look, for `looks` looks.
private func steady(cpuSeconds cpu: Double, bytes: UInt64 = 0, looks: Int) -> [Work?] {
    (0..<looks).map { look in
        Work(cpuNanoseconds: UInt64(Double(look) * cpu * 1e9), bytesWritten: UInt64(look) * bytes)
    }
}

/// Looks up to and including the two minutes (0 s, 15 s … 120 s).
private let twoMinutes = Int(StartPatience.firstWaitSeconds / StartPatience.lookEverySeconds) + 1

@Suite struct StartPatienceTests {
    @Test func aServerIsGivenTwoMinutesWhateverItDoes() {
        let said = verdicts(steady(cpuSeconds: 0, looks: twoMinutes))
        #expect(said.dropLast().allSatisfy { !$0 })
        #expect(said.last == true)
    }

    @Test func aServerStillBusyAfterTwoMinutesIsWaitedFor() {
        // a store being copied and brought up to date: a core's worth of work, for five minutes
        let said = verdicts(steady(cpuSeconds: 15, looks: 21))
        #expect(said.allSatisfy { !$0 })
    }

    @Test func aServerThatOnlyWritesToDiskCountsAsWorking() {
        let said = verdicts(steady(cpuSeconds: 0, bytes: 50_000_000, looks: 21))
        #expect(said.allSatisfy { !$0 })
    }

    @Test func aServerThatStopsWorkingAfterTwoMinutesIsRestarted() {
        let busy = steady(cpuSeconds: 15, looks: twoMinutes + 2)
        let said = verdicts(busy + [busy.last!])  // then nothing more done by the next look
        #expect(said.dropLast().allSatisfy { !$0 })
        #expect(said.last == true)
    }

    @Test func backgroundTicksDontCountAsWorking() {
        // a hundredth of a core, a few bytes: what a stuck server's quiet threads do
        let said = verdicts(steady(cpuSeconds: 0.15, bytes: 512, looks: twoMinutes))
        #expect(said.last == true)
    }

    @Test func noServerIsWaitedForLongerThanHalfAnHour() {
        let looks = Int(StartPatience.longestWaitSeconds / StartPatience.lookEverySeconds) + 1
        let said = verdicts(steady(cpuSeconds: 15, looks: looks))
        #expect(said.dropLast().allSatisfy { !$0 })
        #expect(said.last == true)
    }

    @Test func whenItsWorkCantBeReadTheTwoMinutesStand() {
        let said = verdicts(Array(repeating: nil, count: twoMinutes))
        #expect(said.dropLast().allSatisfy { !$0 })
        #expect(said.last == true)
    }
}
