// SPDX-License-Identifier: Apache-2.0

import Foundation
import Testing

@testable import ShellLogic

private let window = URL(string: "http://127.0.0.1:8781/")!

private func alert(_ json: String, base: URL? = window) -> Alert? {
    Alert(event: Data(json.utf8), base: base)
}

@Suite struct AlertEventTests {
    @Test(arguments: ["new", "escalated", "reminder", "ended"])
    func anAnnouncedAlertIsReadWithItsStationAndItsLinkAtTheWindowsAddress(change: String) {
        let said = alert(
            #"{"type": "alert", "change": "\#(change)", "id": 7, "text": "Water is cut", "#
                + #""station": {"id": "a", "name": "Station A"}, "#
                + #""page_url": "http://studio.local:8781/#/alerts/7"}"#)
        #expect(said?.id == 7 && said?.change == change)
        #expect(said?.station == "Station A" && said?.text == "Water is cut")
        #expect(said?.link?.absoluteString == "http://127.0.0.1:8781/#/alerts/7")
    }

    @Test(arguments: [
        #"{"type": "alert", "change": "update", "id": 7, "text": "Water is cut"}"#,
        #"{"type": "status", "state": "listening"}"#,
        #"{"type": "notify", "id": "0b5f6a5e-0000-4000-8000-000000000000"}"#,
        #"{"type": "alert", "change": "new", "id": 7}"#,
        "not json",
    ])
    func anythingElseIsNoAlert(json: String) {
        #expect(alert(json) == nil)
    }

    @Test func withoutAStationOrAWindowTheAlertKeepsWhatItSays() {
        let said = alert(
            #"{"type": "alert", "change": "new", "id": 8, "text": "Short.", "#
                + #""page_url": "http://studio.local:8781/#/alerts/8"}"#, base: nil)
        #expect(said?.station == "")
        #expect(said?.link?.absoluteString == "http://studio.local:8781/#/alerts/8")
    }
}
