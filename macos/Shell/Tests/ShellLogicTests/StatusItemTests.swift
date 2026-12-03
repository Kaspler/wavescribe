// SPDX-License-Identifier: Apache-2.0

import Foundation
import Testing

@testable import ShellLogic

/// A hello as the server sends it, with these fields besides the two it always has.
private func hello(_ fields: String = "") -> Hello {
    let json =
        #"{"app": "wavescribe", "url": "http://127.0.0.1:8781/""#
        + (fields.isEmpty ? "" : ", " + fields) + "}"
    return try! JSONDecoder().decode(Hello.self, from: Data(json.utf8))
}

private let listening = hello(#""ready": true, "stations": 3, "listening": 2"#)

private func status(_ phase: ServerPhase, _ hello: Hello? = nil) -> StatusItem {
    var status = StatusItem(phase: phase, hello: hello)
    status.commandPath = "/Applications/Wavescribe.app/Contents/MacOS/wavescribe"
    return status
}

/// The menu as a person reads it: each title, "—" for a separator, "(dimmed)" after an item
/// that can't be chosen.
private func read(_ status: StatusItem) -> [String] {
    status.menu.map { entry in
        guard case .item(let item) = entry else { return "—" }
        return item.enabled ? item.title : item.title + " (dimmed)"
    }
}

private func items(_ status: StatusItem) -> [StatusItem.Item] {
    status.menu.compactMap { entry in
        guard case .item(let item) = entry else { return nil }
        return item
    }
}

private func item(_ title: String, in status: StatusItem) -> StatusItem.Item? {
    items(status).first { $0.title == title }
}

/// What every state ends with.
private let tail = [
    "—", "Show Data Folder", "Show Logs", "Copy Command-Line Tool Path", "Licences", "—",
    "Quit Wavescribe",
]
private let readAlong = "Let Devices on This Wi-Fi Read Along"

/// Every state the server can be in, as the menu sees it.
private let states: [StatusItem] = [
    status(.starting), status(.restarting(at: Date())), status(.stopped),
    status(.failed("port taken")), status(.running), status(.running, listening),
    status(.running, hello(#""paused": true, "stations": 3, "listening": 2"#)),
    status(.running, hello(#""state": "problem", "problem": "The disk is full""#)),
    status(.attached, listening),
]

@Suite struct StatusItemMenuTests {
    @Test func whileStartingItSaysSoAndOffersTheWindow() {
        let starting = status(.starting)
        #expect(read(starting) == ["Starting… (dimmed)", "—", "Open Wavescribe", readAlong] + tail)
        #expect(starting.mark == .init(variant: nil, dimmed: true))
    }

    @Test func whileListeningItCountsTheStationsAndOffersAPause() {
        let on = status(.running, listening)
        #expect(
            read(on) == [
                "Listening to 2 stations (dimmed)", "—", "Open Wavescribe", "Pause Listening",
                readAlong,
            ] + tail)
        #expect(item("Pause Listening", in: on)?.action == .pause)
        #expect(on.mark == .init(variant: nil, dimmed: false))
        #expect(on.summary == ["Wavescribe: Listening to 2 stations"])
    }

    @Test func whilePausedItOffersToResumeAndTheMarkShowsThePause() {
        let paused = status(.running, hello(#""paused": true, "stations": 3, "listening": 2"#))
        #expect(
            read(paused).prefix(4) == [
                "Paused (dimmed)", "—", "Open Wavescribe", "Resume Listening",
            ])
        #expect(item("Resume Listening", in: paused)?.action == .resume)
        #expect(paused.mark == .init(variant: "paused", dimmed: false))
    }

    @Test func whenStoppedItOffersToStart() {
        let stopped = status(.stopped)
        #expect(
            read(stopped) == [
                "Stopped (dimmed)", "—", "Open Wavescribe", "Start Wavescribe", readAlong,
            ]
                + tail)
        #expect(item("Start Wavescribe", in: stopped)?.action == .start)
        #expect(stopped.mark.dimmed)
    }

    @Test func whenItCouldNotStartItOffersToStartAndSaysWhy() {
        let failed = status(.failed("port taken"))
        #expect(
            read(failed) == [
                "Could not start (dimmed)", "—", "Open Wavescribe", "Start Wavescribe",
                "Why It Could Not Start…", readAlong,
            ] + tail)
        #expect(item("Why It Could Not Start…", in: failed)?.action == .showFailure)
        #expect(failed.mark.dimmed)
    }

    @Test func whileStartingAgainAfterAStopItOffersNeitherStartNorPause() {
        let again = status(.restarting(at: Date()))
        #expect(
            read(again) == [
                "Stopped unexpectedly; starting again… (dimmed)", "—", "Open Wavescribe", readAlong,
            ] + tail)
    }

    @Test func anotherWavescribeInUseIsSaidAndItsReadingAlongIsLeftToIt() {
        let attached = status(.attached, hello(#""ready": true, "stations": 1, "listening": 1"#))
        #expect(
            read(attached) == [
                "Listening to 1 station (dimmed)", "Started outside the app (dimmed)", "—",
                "Open Wavescribe", "Pause Listening", readAlong + " (dimmed)",
            ] + tail)
        #expect(item(readAlong, in: attached)?.toolTip?.contains("--lan") == true)
    }

    /// The menu offers nothing that does nothing: below the lines that say how things stand,
    /// every item acts, except reading along while another Wavescribe is used, which says why.
    @Test(arguments: states)
    func everyItemBelowTheStatusLinesActs(state: StatusItem) {
        let below = state.menu.drop { $0 != .separator }
        for case .item(let item) in below where !item.enabled {
            #expect(
                state.phase == .attached && item.title == readAlong, "\(item.title) does nothing")
        }
        #expect(item("Open Wavescribe", in: state)?.action == .openWindow)
        #expect(item("Open Wavescribe", in: state)?.key == "o")
        #expect(item("Quit Wavescribe", in: state)?.action == .quit)
        #expect(item("Quit Wavescribe", in: state)?.key == "q")
        #expect(item("Show Data Folder", in: state)?.action == .showDataFolder)
        #expect(item("Show Logs", in: state)?.action == .showLogs)
        #expect(item("Copy Command-Line Tool Path", in: state)?.action == .copyCommandPath)
        #expect(item("Licences", in: state)?.action == .showLicences)
    }

    @Test(arguments: [
        (#""ready": true, "stations": 1, "listening": 1"#, "Listening to 1 station"),
        (#""ready": true, "stations": 2, "listening": 0"#, "Nothing is listening"),
        (#""ready": true, "stations": 0"#, "No stations yet"),
        (#""ready": false, "stations": 2"#, "Loading models…"),
        (#""state": "loading""#, "Loading models…"),
        (#""state": "problem", "problem": "The disk is full""#, "Problem: The disk is full"),
        (#""state": "problem""#, "Problem: see the page"),
    ])
    func theFirstLineSaysHowItStands(fields: String, line: String) {
        #expect(status(.running, hello(fields)).statusLine == line)
    }

    @Test func aRunningServerThatHasNotSaidHelloYetIsStartingAndDimmed() {
        let quiet = status(.running)
        #expect(quiet.statusLine == "Starting…" && quiet.mark.dimmed)
    }

    @Test func aProblemDimsTheMark() {
        #expect(status(.running, hello(#""state": "problem""#)).mark.dimmed)
    }

    @Test func downloadsRunningAreSaidUnderTheStatusAndBesideTheMark() {
        let fetching = status(
            .running, hello(#""ready": false, "downloads": {"running": 1, "percent": 42.6}"#))
        #expect(
            read(fetching).prefix(3) == [
                "Loading models… (dimmed)", "Downloading models: 42% (dimmed)", "—",
            ])
        #expect(fetching.besideMark == " 42%")
        #expect(fetching.summary == ["Wavescribe: Loading models…", "Downloading models: 42%"])
        let unknown = status(.running, hello(#""ready": false, "downloads": {"running": 2}"#))
        #expect(unknown.downloadLine == "Downloading models…" && unknown.besideMark == "")
    }

    @Test func aStoppedDownloadPointsAtWhyAndAtThePageThatContinuesIt() {
        let failed = #"{"model": "whisper-large-v3-turbo", "error": "The disk is full."}"#
        let stopped = status(
            .running, hello(#""downloads": {"running": 0, "failed": ["# + failed + "]}"))
        let said = item("A model download stopped", in: stopped)
        #expect(said?.enabled == false)
        #expect(said?.toolTip == "A model download stopped: The disk is full.")
        let more = item("Open Wavescribe to Continue", in: stopped)
        #expect(more?.action == .openModels && more?.indent == 1)
        #expect(stopped.besideMark == "")
        let unsaid = status(
            .running, hello(#""downloads": {"failed": [{"model": "whisper-large-v3-turbo"}]}"#))
        #expect(unsaid.downloadLine == "A model download stopped: whisper-large-v3-turbo")
    }

    @Test func downloadsAreNotSaidWhileNoServerAnswers() {
        let gone = status(.stopped, hello(#""downloads": {"running": 1, "percent": 10}"#))
        #expect(gone.downloadLine == nil && gone.besideMark == "")
        #expect(ServerPhase.stopped.downloading(gone.hello) == 0)
    }

    @Test func theLastAlertOpensThePageAtItAndALongOneIsCut() {
        var alerted = status(.running, listening)
        alerted.lastAlert = Alert(
            id: 7, change: "new", station: "Station A",
            text: "Water will be cut tomorrow in the city centre because of pipe repairs.",
            link: nil)
        alerted.unseenAlert = true
        let title = "Last alert: Station A: Water will be cut tomorrow in the city centre be…"
        #expect(read(alerted).prefix(3) == ["Listening to 2 stations (dimmed)", title, "—"])
        #expect(item(title, in: alerted)?.action == .openLastAlert)
        #expect(alerted.mark == .init(variant: "alert", dimmed: false))
        alerted.lastAlert = Alert(id: 8, change: "new", station: "", text: "Short.", link: nil)
        alerted.unseenAlert = false
        #expect(item("Last alert: Short.", in: alerted) != nil)
        #expect(alerted.mark.variant == nil)
    }

    @Test func notificationsTurnedOffAreSaidWithTheWayToTurnThemOn() {
        var off = status(.running, listening)
        off.notificationsRefused = true
        let title = "Notifications are off: turn on in System Settings…"
        #expect(read(off).prefix(3) == ["Listening to 2 stations (dimmed)", title, "—"])
        #expect(item(title, in: off)?.action == .openNotificationSettings)
    }

    @Test func readingAlongShowsTheAddressToCopyAndACodeToScan() {
        var shared = status(.running, listening)
        shared.readAlong = true
        shared.readAlongAddress = "http://studio.local:8781"
        #expect(
            read(shared).suffix(3 + tail.count) == [
                readAlong, "http://studio.local:8781", "Code to Scan with a Phone",
            ] + tail)
        #expect(item(readAlong, in: shared)?.ticked == true)
        #expect(item("http://studio.local:8781", in: shared)?.action == .copyReadAlongAddress)
        let code = item("Code to Scan with a Phone", in: shared)
        #expect(
            code?.code == "http://studio.local:8781" && code?.indent == 1 && code?.enabled == true)
    }

    @Test func readingAlongShowsNoAddressWithoutOneOrWhileAnotherWavescribeIsUsed() {
        var nameless = status(.running, listening)
        nameless.readAlong = true
        #expect(read(nameless).suffix(1 + tail.count) == [readAlong] + tail)
        var other = status(.attached, listening)
        other.readAlong = true
        other.readAlongAddress = "http://studio.local:8781"
        #expect(read(other).suffix(1 + tail.count) == [readAlong + " (dimmed)"] + tail)
        #expect(item(readAlong, in: status(.running, listening))?.ticked == false)
    }

    @Test func theCommandsPathIsInItsTooltip() {
        let tip = item("Copy Command-Line Tool Path", in: status(.stopped))?.toolTip
        #expect(tip?.hasSuffix(": /Applications/Wavescribe.app/Contents/MacOS/wavescribe") == true)
    }
}

@Suite struct StatusItemCopiesTests {
    @Test func theReadAlongAddressIsTheMacsLocalNameAndThePort() {
        #expect(
            StatusItem.readAlongAddress(localName: "studio", port: 8781)
                == "http://studio.local:8781")
        #expect(StatusItem.readAlongAddress(localName: "", port: 8781) == nil)
        #expect(StatusItem.readAlongAddress(localName: nil, port: 8781) == nil)
        #expect(StatusItem.readAlongAddress(localName: "studio", port: nil) == nil)
    }

    @Test func theCommandIsQuotedForAShellOnlyWhenItsPathHasASpace() {
        let plain = "/Applications/Wavescribe.app/Contents/MacOS/wavescribe"
        #expect(StatusItem.forShell(plain) == plain)
        #expect(
            StatusItem.forShell("/Volumes/My Apps/wavescribe") == "'/Volumes/My Apps/wavescribe'")
        #expect(
            StatusItem.forShell("/Volumes/Al's Apps/wavescribe")
                == #"'/Volumes/Al'\''s Apps/wavescribe'"#)
    }
}

@Suite struct ServerReportsTests {
    @Test(arguments: [ServerPhase.running, .attached])
    func stationsAndDownloadsCountWhileAServerAnswers(phase: ServerPhase) {
        let busy = hello(#""listening": 2, "downloads": {"running": 1}"#)
        #expect(phase.listening(busy) && phase.downloading(busy) == 1)
        #expect(!phase.listening(hello(#""listening": 2, "paused": true"#)))
        #expect(!phase.listening(hello(#""listening": 0"#)))
    }

    @Test(arguments: [ServerPhase.starting, .stopped, .failed("port taken")])
    func nothingCountsWhileNoServerAnswers(phase: ServerPhase) {
        let busy = hello(#""listening": 2, "downloads": {"running": 1}"#)
        #expect(!phase.listening(busy) && phase.downloading(busy) == 0)
    }
}
