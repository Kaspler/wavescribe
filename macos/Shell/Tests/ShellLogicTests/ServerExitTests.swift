// SPDX-License-Identifier: Apache-2.0

import Testing

@testable import ShellLogic

@Suite struct ServerExitTests {
    @Test(arguments: [Int32(0), 130, 143])
    func aCleanStopLeavesTheServerStopped(status: Int32) {
        #expect(ServerExit(status: status, signalled: false, asked: .nothing) == .stopped)
    }

    @Test func whatStartingAgainWouldNotChangeIsShownNotRestarted() {
        #expect(ServerExit(status: 2, signalled: false, asked: .nothing) == .badSettings)
        #expect(ServerExit(status: 4, signalled: false, asked: .nothing) == .portTaken)
        #expect(ServerExit(status: 5, signalled: false, asked: .nothing) == .newerData)
    }

    @Test func anotherWavescribeServingTheHomeIsUsed() {
        #expect(ServerExit(status: 3, signalled: false, asked: .nothing) == .homeInUse)
    }

    @Test(arguments: [Int32(126), 127])
    func aCommandThatCannotRunItsPythonIsADamagedApp(status: Int32) {
        #expect(ServerExit(status: status, signalled: false, asked: .nothing) == .damaged)
        #expect(ServerExit(status: status, signalled: false, asked: .restart) == .damaged)
    }

    @Test(arguments: [Int32(1), 6, 137, 255])
    func anyOtherCodeRestartsTheServer(status: Int32) {
        #expect(ServerExit(status: status, signalled: false, asked: .nothing) == .restart)
    }

    @Test(arguments: [Int32(9), 11, 15])  // SIGKILL, SIGSEGV, SIGTERM
    func aServerEndedByASignalIsRestarted(signal: Int32) {
        #expect(ServerExit(status: signal, signalled: true, asked: .nothing) == .restart)
    }

    @Test(arguments: [(Int32(0), false), (1, false), (2, false), (143, false), (9, true)])
    func aStopTheAppAskedForLeavesItStoppedHoweverItEnded(status: Int32, signalled: Bool) {
        #expect(ServerExit(status: status, signalled: signalled, asked: .stop) == .stopped)
    }

    // A server that isn't ready in time is sent SIGTERM so it starts again: its 143 (or the
    // SIGKILL that follows a server that doesn't stop) must lead to a restart, not a clean stop.
    @Test(arguments: [(Int32(143), false), (0, false), (130, false), (9, true), (15, true)])
    func aServerStoppedInOrderToStartAgainIsRestarted(status: Int32, signalled: Bool) {
        #expect(ServerExit(status: status, signalled: signalled, asked: .restart) == .restart)
    }

    @Test func aServerStoppedToStartAgainThatSaysWhyItCantIsNotRestarted() {
        #expect(ServerExit(status: 2, signalled: false, asked: .restart) == .badSettings)
        #expect(ServerExit(status: 3, signalled: false, asked: .restart) == .homeInUse)
        #expect(ServerExit(status: 4, signalled: false, asked: .restart) == .portTaken)
        #expect(ServerExit(status: 5, signalled: false, asked: .restart) == .newerData)
    }
}
