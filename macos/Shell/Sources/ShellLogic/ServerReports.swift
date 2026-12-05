// SPDX-License-Identifier: Apache-2.0

import Foundation

/// The server's answer to `GET /api/hello`, and the ready file it writes once it listens.
package struct Hello: Decodable, Sendable {
    package let app: String
    package let url: String
    package let pid: Int32?
    package let home: String?
    package let version: String?
    package let paused: Bool?
    /// How many stations the home has; nil from servers before it was added.
    package let stations: Int?
    package let listening: Int?
    package let ready: Bool?
    package let state: String?
    package let problem: String?
    package let downloads: Downloads?
    /// Whether something waits on macOS's question about the microphone (a test of the
    /// sound, a station on an input starting); nil from servers before it was added.
    package let microphoneQuestion: Bool?

    enum CodingKeys: String, CodingKey {
        case app, url, pid, home, version, paused, stations, listening, ready, state, problem
        case downloads
        case microphoneQuestion = "microphone_question"
    }
}

/// The model downloads the page started (`downloads` in hello): how many run, how far along
/// they are together, and the ones that stopped with why.
package struct Downloads: Decodable, Sendable {
    package struct Failure: Decodable, Sendable {
        package let model: String
        package let error: String?
    }
    package let running: Int?
    package let percent: Double?
    package let failed: [Failure]?
}

/// An alert from the server's event stream (`/feed/v1/events`, docs/FEED.md).
package struct Alert: Sendable {
    package let id: Int
    package let change: String
    package let station: String
    package let text: String
    package let link: URL?

    package init(id: Int, change: String, station: String, text: String, link: URL?) {
        self.id = id
        self.change = change
        self.station = station
        self.text = text
        self.link = link
    }
}

extension Alert {
    /// An alert announced on the event stream (`new`, `escalated`, `reminder` or `ended`), from
    /// an event's JSON; nil for any other event, and for `update`, which only carries fresh
    /// numbers for one already seen. Its `page_url` carries the address other machines use
    /// (localhost, or the Mac's name on the network); the window keeps to its own, `base`, so
    /// only the alert's route is taken from it.
    package init?(event data: Data, base: URL?) {
        guard let event = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
            event["type"] as? String == "alert", event["change"] as? String != "update",
            let text = event["text"] as? String
        else { return nil }
        let station = (event["station"] as? [String: Any])?["name"] as? String ?? ""
        let link = (event["page_url"] as? String).flatMap(URL.init(string:)).map { page in
            guard let base, let route = page.fragment else { return page }
            return Places.address(of: route, on: base) ?? page
        }
        self.init(
            id: event["id"] as? Int ?? 0, change: event["change"] as? String ?? "",
            station: station, text: text, link: link)
    }
}

extension ServerPhase {
    /// Whether stations are being listened to (not paused), as `hello` says.
    package func listening(_ hello: Hello?) -> Bool {
        answers && hello?.paused != true && (hello?.listening ?? 0) > 0
    }

    /// The model downloads running in the server, as `hello` says; none from a server that
    /// doesn't answer or doesn't say.
    package func downloading(_ hello: Hello?) -> Int {
        answers ? hello?.downloads?.running ?? 0 : 0
    }
}
