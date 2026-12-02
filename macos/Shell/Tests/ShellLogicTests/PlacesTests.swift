// SPDX-License-Identifier: Apache-2.0

import Foundation
import Testing

@testable import ShellLogic

@Suite struct PlacesTests {
    @Test(arguments: [
        ("/", "read"),
        ("", "read"),
        ("/find?q=traffic", "read"),
        ("/alert/12", "read"),
        ("/radio", "radio"),
        ("/radio/caught", "radio"),
        ("/radio/at/123.45", "radio"),
        ("/radio/setup", "radio-setup"),
        ("/radio/setup/add", "radio-setup"),
        ("/internet/paste", "internet"),
        ("/help/mac-app", "help"),
        ("/settings", "settings"),
        ("/settings/health", "settings/health"),
        ("/settings/health?tab=disk", "settings/health"),
        ("/settings/about", "settings/about"),
        ("/settings/no-such-page", "settings"),
    ])
    func aRouteIsKeptAsThePlaceItBelongsTo(route: String, place: String) {
        #expect(Places.name(of: route) == place)
    }

    @Test func everyPlaceReopensAtItsOwnRoute() {
        for (name, route) in Places.routes {
            #expect(Places.route(for: name) == route)
            #expect(Places.name(of: route) == name)
        }
        for page in Places.settingsPages {
            #expect(Places.route(for: "settings/" + page) == "/settings/" + page)
        }
    }

    @Test func aNameAnEarlierVersionKeptOpensThePlaceThatTookItOver() {
        #expect(Places.route(for: "listen") == "/radio")
        #expect(Places.route(for: "find-internet") == "/internet")
        #expect(Places.route(for: "settings/stations") == "/")
        #expect(Places.route(for: "settings/receivers") == "/radio/setup")
    }

    @Test func noNameOrOneNoLongerKnownOpensRead() {
        #expect(Places.route(for: nil) == "/")
        #expect(Places.route(for: "a-place-never-made") == "/")
        #expect(Places.route(for: "settings/gone") == "/settings")
    }

    @Test(arguments: [
        "http://127.0.0.1:8765/#/radio",
        "http://localhost:8765/",
        "http://[::1]:8765/#/settings",
        "blob:http://127.0.0.1:8765/5f0c",
        "data:text/plain,hello",
        "about:blank",
    ])
    func theLocalPageAndWhatItMakesOpenInTheWindow(link: String) throws {
        #expect(Places.opensInWindow(try #require(URL(string: link))))
    }

    @Test(arguments: [
        "https://example.org/",
        "http://kitchen-mac.local:8765/#/radio",
        "http://192.0.2.7:8765/",
        "mailto:someone@example.org",
    ])
    func everyOtherLinkOpensInTheBrowser(link: String) throws {
        #expect(!Places.opensInWindow(try #require(URL(string: link))))
    }

    @Test func theWindowKeepsThePlaceOfThePageItShowsAndNothingElse() throws {
        let page = try #require(URL(string: "http://127.0.0.1:8765/#/settings/health"))
        #expect(Places.kept(for: page) == "settings/health")
        #expect(Places.kept(for: try #require(URL(string: "http://127.0.0.1:8765/"))) == "read")
        #expect(Places.kept(for: try #require(URL(string: "https://example.org/#/radio"))) == nil)
        #expect(Places.kept(for: try #require(URL(string: "about:blank"))) == nil)
    }

    @Test func aRouteOpensAtTheWindowsOwnAddress() throws {
        let base = try #require(URL(string: "http://127.0.0.1:8765/"))
        let alert = try #require(URL(string: "http://kitchen-mac.local:8765/#/alert/12"))
        #expect(
            Places.address(of: "/radio/setup", on: base)?.absoluteString
                == "http://127.0.0.1:8765/#/radio/setup")
        #expect(
            Places.address(of: try #require(alert.fragment), on: base)?.absoluteString
                == "http://127.0.0.1:8765/#/alert/12")
    }
}
