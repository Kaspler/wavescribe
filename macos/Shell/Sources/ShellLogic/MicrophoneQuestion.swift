// SPDX-License-Identifier: Apache-2.0

/// What macOS says about the app recording sound: still to ask the person, allowed, or
/// refused (only System Settings changes a no). The server reads the same answer (its
/// `microphone_permission`), so the two never differ in how they name it.
package enum Recording: Equatable, Sendable {
    case ask, allowed, refused

    /// From AVFoundation's authorization status, by its raw value: not determined (0) is still
    /// to ask, restricted (1) and denied (2) a no, authorized (3) a yes. One macOS doesn't name
    /// is taken as allowed, as the server takes it, so nothing is asked on it.
    package init(authorizationRawValue raw: Int) {
        switch raw {
        case 0: self = .ask
        case 1, 2: self = .refused
        default: self = .allowed
        }
    }
}

/// When the app asks macOS's question about the microphone: when the server says something
/// waits on it (hello's `microphone_question`: a test of the sound, or a station on an input
/// starting), while macOS hasn't asked the app yet, once a run. Asking opens no input: it only
/// shows the question, from the app, with the usage line in its Info.plist.
package struct MicrophoneQuestion: Sendable {
    package private(set) var asked = false

    package init() {}

    /// Whether to ask now; once it says yes, never again in this run. `mayAsk`: the app's
    /// `AskForMicrophone` default (NO never asks, for development).
    package mutating func shouldAsk(
        serverWaits: Bool, recording: Recording, mayAsk: Bool = true
    ) -> Bool {
        guard serverWaits, recording == .ask, mayAsk, !asked else { return false }
        asked = true
        return true
    }
}

extension ServerPhase {
    /// Whether the server waits on macOS's question about the microphone, as `hello` says;
    /// never from a server that doesn't answer or doesn't say.
    package func waitsOnMicrophone(_ hello: Hello?) -> Bool {
        answers && hello?.microphoneQuestion == true
    }
}
