// SPDX-License-Identifier: Apache-2.0

import AVFoundation
import AppKit
import ShellLogic

/// macOS's question about the microphone, asked by the app itself (``MicrophoneQuestion``):
/// when the server says something waits on it (a test of the sound, or a station on an input
/// starting), the app comes to the front and asks, so the question is the app's, with the
/// usage line in its Info.plist. Asking opens no input; the server records only once it is
/// answered yes, as it reads the answer itself.
///
/// In the app's defaults: `AskForMicrophone` NO never asks (for development).
@MainActor
final class Microphone {
    private var question = MicrophoneQuestion()

    /// Asks macOS once, when `serverWaits` and macOS hasn't asked the app yet.
    func check(serverWaits: Bool) {
        let status = AVCaptureDevice.authorizationStatus(for: .audio)
        let mayAsk =
            UserDefaults.standard.object(forKey: "AskForMicrophone") == nil
            || UserDefaults.standard.bool(forKey: "AskForMicrophone")
        let recording = Recording(authorizationRawValue: status.rawValue)
        guard question.shouldAsk(serverWaits: serverWaits, recording: recording, mayAsk: mayAsk)
        else { return }
        ShellLog.shared.write("asking macOS whether Wavescribe may use the microphone")
        NSApp.activate()
        Task {
            let granted = await AVCaptureDevice.requestAccess(for: .audio)
            ShellLog.shared.write("the microphone: \(granted ? "allowed" : "not allowed") by macOS")
        }
    }
}
