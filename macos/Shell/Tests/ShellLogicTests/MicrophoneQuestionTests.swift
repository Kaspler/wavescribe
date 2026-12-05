// SPDX-License-Identifier: Apache-2.0

import Foundation
import Testing

@testable import ShellLogic

private func hello(_ fields: String = "") -> Hello {
    let json =
        #"{"app": "wavescribe", "url": "http://127.0.0.1:8781/""#
        + (fields.isEmpty ? "" : ", " + fields) + "}"
    return try! JSONDecoder().decode(Hello.self, from: Data(json.utf8))
}

private let waits = hello(#""microphone_question": true"#)

@Suite struct MicrophoneQuestionTests {
    @Test(arguments: [(0, Recording.ask), (1, .refused), (2, .refused), (3, .allowed)])
    func macOSAnswerIsReadAsTheServerReadsIt(raw: Int, recording: Recording) {
        #expect(Recording(authorizationRawValue: raw) == recording)
    }

    @Test func anAnswerMacOSDoesNotNameIsNeverAskedAbout() {
        #expect(Recording(authorizationRawValue: 9) == .allowed)
    }

    @Test func theServerSaysWhenSomethingWaitsOnTheQuestion() {
        #expect(ServerPhase.running.waitsOnMicrophone(waits))
        #expect(ServerPhase.attached.waitsOnMicrophone(waits))  // a service's server, too
        #expect(!ServerPhase.running.waitsOnMicrophone(hello(#""microphone_question": false"#)))
        #expect(!ServerPhase.running.waitsOnMicrophone(hello()))  // a server before this
        #expect(!ServerPhase.starting.waitsOnMicrophone(waits))
    }

    @Test func itAsksOnceWhenTheServerWaitsAndMacOSHasNotAsked() {
        var question = MicrophoneQuestion()
        let first = question.shouldAsk(serverWaits: true, recording: .ask)
        let again = question.shouldAsk(serverWaits: true, recording: .ask)
        #expect(first && !again)  // once a run
    }

    @Test(arguments: [
        (false, Recording.ask, true),  // nothing waits on it: no test, no station starting
        (true, .allowed, true),  // answered yes already
        (true, .refused, true),  // answered no: only System Settings changes it
        (true, .ask, false),  // AskForMicrophone NO
    ])
    func itDoesNotAskOtherwise(serverWaits: Bool, recording: Recording, mayAsk: Bool) {
        var question = MicrophoneQuestion()
        let now = question.shouldAsk(serverWaits: serverWaits, recording: recording, mayAsk: mayAsk)
        let later = question.shouldAsk(serverWaits: true, recording: .ask)
        #expect(!now && later)  // later, once something waits and it may, it asks
    }
}
