// SPDX-License-Identifier: Apache-2.0

import AppKit
import Foundation
import ShellLogic

/// The server's answer to `GET /api/hello`, and the ready file it writes once it listens.
struct Hello: Decodable, Sendable {
    let app: String
    let url: String
    let pid: Int32?
    let home: String?
    let version: String?
    let paused: Bool?
    let stations: Int?  // how many stations the home has; nil from servers before it was added
    let listening: Int?
    let ready: Bool?
    let state: String?
    let problem: String?
    let downloads: Downloads?
}

/// The model downloads the page started (`downloads` in hello): how many run, how far along
/// they are together, and the ones that stopped with why.
struct Downloads: Decodable, Sendable {
    struct Failure: Decodable, Sendable {
        let model: String
        let error: String?
    }
    let running: Int?
    let percent: Double?
    let failed: [Failure]?
}

/// An alert from the server's event stream (`/feed/v1/events`, docs/FEED.md).
struct Alert: Sendable {
    let id: Int
    let change: String
    let station: String
    let text: String
    let link: URL?
}

/// Starts the Wavescribe server as a child process and keeps it running.
///
/// The server is `python3 -m wavescribe serve` from the bundle, with `--port auto` (from the last
/// port it had), a ready file and `--parent-pid`, so it exits if the app goes away. What its exit
/// means is ``ServerExit``; one to restart is restarted after a delay that doubles up to a minute.
@MainActor
final class Server {
    private(set) var phase: ServerPhase = .stopped
    private(set) var url: URL?
    private(set) var hello: Hello?
    private(set) var lastAlert: Alert?
    var unseenAlert = false
    var onChange: () -> Void = {}
    /// Whether to take the notifications over (`notify` on the event stream), and who shows
    /// each one: nil once it is shown, else why it couldn't be.
    var claimsNotifications: () -> Bool = { false }
    /// Whether the app's notifications were refused: the server then shows none either.
    var notificationsRefused: () -> Bool = { false }
    var onNotify: @MainActor ([String: Any]) async -> String? = { _ in "nothing shows them" }

    private var process: Process?
    /// A server this app started is running.
    var ownsProcess: Bool { process?.isRunning == true }
    private var asked = ServerExit.Asked.nothing
    private var whenStopped: [() -> Void] = []
    private var failures = 0
    private var launchedAt = Date()
    private var watchers: [Task<Void, Never>] = []
    private var eventsWatcher: Task<Void, Never>?
    private var keepAwake: NSObjectProtocol?
    private var keepAwakeReason: String?

    private let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 60
        config.connectionProxyDictionary = [:]  // the server is on this machine
        return URLSession(configuration: config)
    }()

    // MARK: Start and stop

    func start() {
        guard process == nil, phase != .running, phase != .attached else { return }
        for dir in [Paths.home, Paths.logs, Paths.caches.appending(path: "numba")] {
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        }
        phase = .starting
        onChange()
        Task {
            // A Wavescribe already serving this home (started in a Terminal, or left running).
            if let ready = readReadyFile(), kill(ready.pid ?? 0, 0) == 0,
                let url = URL(string: ready.url), let hello = await fetchHello(url),
                hello.pid == ready.pid
            {
                attach(url, hello)
                return
            }
            try? FileManager.default.removeItem(at: Paths.readyFile)
            launch()
        }
    }

    /// Whether devices on this network may read the page (`serve --lan`, read-only): the
    /// person's choice from the menu, kept in the app's defaults (`ReadAlong`).
    var readAlong: Bool { UserDefaults.standard.bool(forKey: "ReadAlong") }

    /// Starts our server again so a change of `readAlong` applies, on the same port.
    func restart() {
        guard ownsProcess else { return }
        stop { [weak self] in self?.start() }
    }

    /// Stops our server: asked over HTTP (`POST /api/v1/stop`), as `wavescribe stop` asks it,
    /// with SIGTERM when it doesn't answer that, then SIGKILL if it still runs 15 s later. A
    /// server the app didn't start is left running.
    func stop(then done: @escaping () -> Void = {}) {
        guard let process, process.isRunning else {
            stopWatching()
            phase = .stopped
            url = nil
            onChange()
            done()
            return
        }
        asked = .stop
        whenStopped.append(done)
        ShellLog.shared.write("stopping the server (pid \(process.processIdentifier))")
        askToStop(process)
    }

    /// `POST /api/v1/stop` with the page's header, which this machine's requests have the
    /// page's rights with: the server answers, then stops as Ctrl-C stops it, exit code 0.
    /// SIGTERM when there is no page to ask yet or it doesn't answer.
    private func askToStop(_ process: Process) {
        guard let url else {
            terminate(process)
            return
        }
        var request = URLRequest(url: url.appending(path: "api/v1/stop"))
        request.httpMethod = "POST"
        request.timeoutInterval = 5
        request.setValue("1", forHTTPHeaderField: "X-Wavescribe")
        let pid = process.processIdentifier
        Task {
            let response = try? await session.data(for: request).1
            guard self.process?.processIdentifier == pid, process.isRunning else { return }
            if (response as? HTTPURLResponse)?.statusCode == 200 {
                self.killLater(pid)
            } else {
                ShellLog.shared.write("the server did not answer the stop; sending SIGTERM")
                self.terminate(process)
            }
        }
    }

    /// Stops our server so that it starts again: a clean stop then leads to a restart too
    /// (``ServerExit/Asked/restart``). A stop asked for meanwhile wins.
    private func stopToRestart(why: String) {
        guard asked == .nothing, let process, process.isRunning else { return }
        ShellLog.shared.write("\(why); restarting it")
        asked = .restart
        stopWatching()
        terminate(process)
    }

    /// SIGTERM, then SIGKILL if the server hasn't stopped in 15 s.
    private func terminate(_ process: Process) {
        process.terminate()
        killLater(process.processIdentifier)
    }

    /// SIGKILL if our server, `pid`, still runs 15 s from now.
    private func killLater(_ pid: Int32) {
        Task {
            try? await Task.sleep(for: .seconds(15))
            if self.process?.processIdentifier == pid, self.process?.isRunning == true {
                ShellLog.shared.write("the server did not stop in 15 s; killing it")
                kill(pid, SIGKILL)
            }
        }
    }

    private func launch() {
        let process = Process()
        let args = [
            "serve", "--port", "auto:\(lastPort)", "--ready-file", Paths.readyFile.path,
            "--parent-pid", String(getpid()),
        ] + (readAlong ? ["--lan"] : [])
        if let server = Paths.environment["WAVESCRIBE_APP_SERVER"], !server.isEmpty {
            process.executableURL = URL(filePath: server)  // a clone's server, for development
            process.arguments = args
        } else {
            process.executableURL = Paths.python
            process.arguments = ["-I", "-B", "-m", "wavescribe"] + args
        }
        process.environment = childEnvironment()
        process.currentDirectoryURL = Paths.home
        process.standardInput = FileHandle.nullDevice
        // Straight to a file: a pipe would break under the server if the app went away.
        let output = ShellLog.serverOutput()
        output?.write(Data("\(ShellLog.runMarker) at \(Date())\n".utf8))
        process.standardOutput = output ?? FileHandle.nullDevice
        process.standardError = output ?? FileHandle.nullDevice
        process.terminationHandler = { [weak self] ended in
            let status = ended.terminationStatus
            let signalled = ended.terminationReason == .uncaughtSignal
            Task { @MainActor in self?.exited(status: status, signalled: signalled) }
        }
        do {
            try process.run()
            try? output?.close()  // the server has its own copy
        } catch {
            try? output?.close()
            fail("Could not run the bundled Python: \(error.localizedDescription)")
            return
        }
        ShellLog.shared.write("started the server (pid \(process.processIdentifier))")
        self.process = process
        launchedAt = Date()
        phase = .starting
        onChange()
        watchers.append(Task { await self.waitUntilReady(pid: process.processIdentifier) })
    }

    /// Waits for the server to write its ready file and answer, for as long as ``StartPatience``
    /// allows; then starts it again. Time asleep doesn't count.
    private func waitUntilReady(pid: Int32) async {
        let clock = SuspendingClock()
        let launched = clock.now
        var patience = StartPatience()
        var nextLook = Duration.zero
        while true {
            if Task.isCancelled || process?.processIdentifier != pid { return }
            if let ready = readReadyFile(), ready.pid == pid, let url = URL(string: ready.url),
                let hello = await fetchHello(url)
            {
                self.url = url
                self.hello = hello
                phase = .running
                if let port = url.port { UserDefaults.standard.set(port, forKey: "LastPort") }
                ShellLog.shared.write("the server is ready at \(url.absoluteString)")
                watch(url)
                onChange()
                return
            }
            try? await Task.sleep(for: .milliseconds(250))
            let waited = launched.duration(to: clock.now)
            guard waited >= nextLook else { continue }
            nextLook = waited + .seconds(StartPatience.lookEverySeconds)
            let seconds = Double(waited.components.seconds)
            if patience.givesUp(after: seconds, work: Self.work(of: pid)) {
                stopToRestart(why: "the server wasn't ready after \(Int(seconds)) s")
                return
            }
        }
    }

    /// What the process `pid` has done since it started, or nil when macOS doesn't say.
    private static func work(of pid: Int32) -> StartPatience.Work? {
        var info = rusage_info_v4()
        let read = withUnsafeMutablePointer(to: &info) { info in
            info.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) {
                proc_pid_rusage(pid, RUSAGE_INFO_V4, $0)
            }
        }
        guard read == 0 else { return nil }
        // The times are in the Mac's time units, which aren't nanoseconds on Apple silicon.
        var base = mach_timebase_info_data_t()
        guard mach_timebase_info(&base) == KERN_SUCCESS, base.denom > 0 else { return nil }
        let ticks = info.ri_user_time + info.ri_system_time
        return StartPatience.Work(
            cpuNanoseconds: ticks * UInt64(base.numer) / UInt64(base.denom),
            bytesWritten: info.ri_diskio_byteswritten)
    }

    private func exited(status: Int32, signalled: Bool) {
        let ranFor = Date().timeIntervalSince(launchedAt)
        process = nil
        stopWatching()
        url = nil
        let how = signalled ? "signal \(status)" : "code \(status)"
        ShellLog.shared.write("the server exited with \(how) after \(Int(ranFor)) s")
        if let ready = readReadyFile(), kill(ready.pid ?? 0, 0) != 0 {
            try? FileManager.default.removeItem(at: Paths.readyFile)
        }
        let outcome = ServerExit(status: status, signalled: signalled, asked: asked)
        asked = .nothing
        switch outcome {
        case .stopped:
            phase = .stopped
            onChange()
            whenStopped.forEach { $0() }
            whenStopped.removeAll()
        case .badSettings:
            fail("Wavescribe could not start with its settings.")
        case .homeInUse:
            phase = .starting
            onChange()
            Task {
                if let ready = readReadyFile(), let url = URL(string: ready.url),
                    let hello = await fetchHello(url)
                {
                    attach(url, hello)
                } else {
                    restartLater()
                }
            }
        case .portTaken:
            fail("The port Wavescribe asked for is taken by another program.")
        case .newerData:
            // The server's own sentence names the version that wrote the data: shown alone.
            if let said = Self.lastSaid() {
                fail(said, withLines: false)
            } else {
                fail("Wavescribe can't read its data: a newer version wrote it. Nothing in it was "
                    + "changed. Install the newer version to carry on with it.")
            }
        case .restart:
            if ranFor > 300 { failures = 0 }
            restartLater()
        }
    }

    private func restartLater() {
        failures += 1
        let delay = min(60.0, pow(2.0, Double(failures)))
        phase = .restarting(at: Date().addingTimeInterval(delay))
        ShellLog.shared.write("restarting the server in \(Int(delay)) s")
        onChange()
        watchers.append(
            Task {
                try? await Task.sleep(for: .seconds(delay))
                if !Task.isCancelled, case .restarting = self.phase { self.launch() }
            })
    }

    private func fail(_ message: String, withLines: Bool = true) {
        let lines = withLines ? ShellLog.lastServerLines(12).joined(separator: "\n") : ""
        phase = .failed(lines.isEmpty ? message : message + "\n\n" + lines)
        ShellLog.shared.write(message)
        onChange()
    }

    /// The sentence the server stopped with, its last `wavescribe: ` line in this run's output,
    /// without that start.
    private static func lastSaid() -> String? {
        let prefix = "wavescribe: "
        guard let line = ShellLog.lastServerLines(12).last(where: { $0.hasPrefix(prefix) })
        else { return nil }
        let said = line.dropFirst(prefix.count).trimmingCharacters(in: .whitespaces)
        return said.isEmpty ? nil : said
    }

    private func attach(_ url: URL, _ hello: Hello) {
        self.url = url
        self.hello = hello
        phase = .attached
        ShellLog.shared.write("using the Wavescribe already running at \(url.absoluteString)")
        watch(url)
        onChange()
    }

    // MARK: While it runs

    /// Polls hello for the status, and follows the event stream for alerts. A server that
    /// stops answering is restarted when it is ours, and replaced by ours when it isn't
    /// (``HealthChecks``).
    private func watch(_ url: URL) {
        let whose: HealthChecks.Whose = phase == .attached ? .attached : .started
        watchers.append(
            Task {
                var checks = HealthChecks(whose)
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(3))
                    let hello = await fetchHello(url)
                    if let hello {
                        self.hello = hello
                        updateKeepAwake()
                        onChange()
                    }
                    switch checks.record(answered: hello != nil) {
                    case nil:
                        break
                    case .restart:
                        stopToRestart(why: "the server stopped answering")
                        return
                    case .startOwn:
                        stopWatching()
                        phase = .stopped
                        self.url = nil
                        start()
                        return
                    }
                }
            })
        eventsWatcher = Task { await followEvents(url) }
        updateKeepAwake()
    }

    /// Follows the event stream again, so a change of `claimsNotifications` applies.
    func refollowEvents() {
        guard let url, eventsWatcher != nil else { return }
        eventsWatcher?.cancel()
        eventsWatcher = Task { await followEvents(url) }
    }

    private func followEvents(_ base: URL) async {
        let claim = claimsNotifications()
        var request = URLRequest(url: base.appending(path: "feed/v1/events").appending(queryItems: [
            URLQueryItem(name: "events", value: claim ? "alert,status,notify" : "alert,status")
        ]))
        request.setValue("1", forHTTPHeaderField: "X-Wavescribe")
        if !claim, notificationsRefused() {
            request.setValue("refused", forHTTPHeaderField: "X-Wavescribe-Notify")
            ShellLog.shared.write("notifications are off in macOS: the server shows none")
        }
        while !Task.isCancelled {
            do {
                let (bytes, response) = try await session.bytes(for: request)
                if claim, (response as? HTTPURLResponse)?.statusCode == 200 {
                    ShellLog.shared.write("taking the notifications over")
                }
                for try await line in bytes.lines {
                    guard line.hasPrefix("data:") else { continue }
                    let json = Data(line.dropFirst(5).utf8)
                    if let event = try? JSONSerialization.jsonObject(with: json) as? [String: Any],
                        event["type"] as? String == "notify", let id = event["id"] as? String
                    {
                        Task { await notify(id, event, base) }
                    } else if let alert = parseAlert(json) {
                        ShellLog.shared.write("alert \(alert.id) (\(alert.change))")
                        lastAlert = alert
                        unseenAlert = true
                        onChange()
                    }
                }
            } catch {}
            try? await Task.sleep(for: .seconds(5))
        }
    }

    /// Has one `notify` event shown, then tells the server what became of it.
    private func notify(_ id: String, _ event: [String: Any], _ base: URL) async {
        let sound = event["sound"] as? String ?? "none"
        let why = await onNotify(event)
        let answer = why == nil ? "shown" : "failed"
        var request = URLRequest(url: base.appending(path: "api/notify/\(id)/\(answer)"))
        request.httpMethod = "POST"
        request.setValue("1", forHTTPHeaderField: "X-Wavescribe")
        if let why {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: ["why": why])
        }
        let code = ((try? await session.data(for: request))?.1 as? HTTPURLResponse)?.statusCode
        ShellLog.shared.write(
            "notification \(id) (\(event["kind"] as? String ?? "?"), sound \(sound)): "
                + (why.map { "not shown, \($0)" } ?? "shown") + "; the server said \(code ?? 0)")
    }

    /// An alert announced (`new`, `escalated`, `reminder` or `ended`); `update` events only
    /// carry fresh numbers for one already seen.
    private func parseAlert(_ data: Data) -> Alert? {
        guard let event = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
            event["type"] as? String == "alert", event["change"] as? String != "update",
            let text = event["text"] as? String
        else { return nil }
        let station = (event["station"] as? [String: Any])?["name"] as? String ?? ""
        // page_url carries the address other machines use (localhost, or the Mac's name on the
        // network); the window keeps to its own, so only the alert's route is taken from it.
        let link = (event["page_url"] as? String).flatMap(URL.init(string:)).map { page in
            guard let base = url, let route = page.fragment else { return page }
            return Places.address(of: route, on: base) ?? page
        }
        return Alert(
            id: event["id"] as? Int ?? 0, change: event["change"] as? String ?? "",
            station: station, text: text, link: link)
    }

    private func stopWatching() {
        watchers.forEach { $0.cancel() }
        watchers.removeAll()
        eventsWatcher?.cancel()
        eventsWatcher = nil
        hello = nil
        updateKeepAwake()
    }

    /// Whether stations are being listened to (not paused), as the server last said.
    var listening: Bool {
        phase.answers && hello?.paused != true
            && (hello?.listening ?? 0) > 0
    }

    /// The model downloads running in the server; none from a server that doesn't say.
    var downloading: Int {
        phase.answers ? hello?.downloads?.running ?? 0 : 0
    }

    /// Keeps the Mac from idle sleep while stations are being listened to or models download
    /// (as `caffeinate -i`). Closing the lid still puts it to sleep.
    private func updateKeepAwake() {
        let reason =
            listening
            ? "Wavescribe is listening to stations"
            : downloading > 0 ? "Wavescribe is downloading models" : nil
        guard reason != keepAwakeReason else { return }
        if let activity = keepAwake {
            ProcessInfo.processInfo.endActivity(activity)
            keepAwake = nil
        }
        keepAwakeReason = reason
        if let reason {
            keepAwake = ProcessInfo.processInfo.beginActivity(
                options: [.idleSystemSleepDisabled, .suddenTerminationDisabled], reason: reason)
        }
    }

    // MARK: Pause and resume

    func setPaused(_ paused: Bool) {
        guard let url else { return }
        ShellLog.shared.write(paused ? "pausing listening" : "resuming listening")
        var request = URLRequest(url: url.appending(path: paused ? "api/pause" : "api/resume"))
        request.httpMethod = "POST"
        request.setValue("1", forHTTPHeaderField: "X-Wavescribe")
        Task {
            _ = try? await session.data(for: request)
            if let hello = await fetchHello(url) {
                self.hello = hello
                updateKeepAwake()
                onChange()
            }
        }
    }

    // MARK: Helpers

    private var lastPort: Int {
        let port = UserDefaults.standard.integer(forKey: "LastPort")
        return port > 0 ? port : 8765
    }

    private func readReadyFile() -> Hello? {
        guard let data = try? Data(contentsOf: Paths.readyFile) else { return nil }
        return try? JSONDecoder().decode(Hello.self, from: data)
    }

    private func fetchHello(_ url: URL) async -> Hello? {
        var request = URLRequest(url: url.appending(path: "api/hello"))
        request.timeoutInterval = 3
        guard let (data, response) = try? await session.data(for: request),
            (response as? HTTPURLResponse)?.statusCode == 200,
            let hello = try? JSONDecoder().decode(Hello.self, from: data), hello.app == "wavescribe"
        else { return nil }
        if let home = hello.home,
            URL(filePath: home).standardizedFileURL.path != Paths.home.standardizedFileURL.path
        {
            return nil  // a Wavescribe for another home
        }
        return hello
    }

    private func childEnvironment() -> [String: String] {
        var env = Paths.environment.filter {
            !$0.key.hasPrefix("PYTHON") && !$0.key.hasPrefix("DYLD_") && $0.key != "VIRTUAL_ENV"
        }
        env["WAVESCRIBE_HOME"] = Paths.home.path
        env["WAVESCRIBE_APP"] = "1"  // the app started this server
        if env["HF_HUB_CACHE"] == nil {
            env["HF_HUB_CACHE"] = Paths.home.appending(path: "models/hf").path
        }
        // What a download through Xet keeps besides the models (its chunk cache and logs): in
        // the app's caches, not in the Hugging Face folder other programs share.
        if env["HF_XET_CACHE"] == nil {
            env["HF_XET_CACHE"] = Paths.caches.appending(path: "xet").path
        }
        env["NUMBA_CACHE_DIR"] = Paths.caches.appending(path: "numba").path
        env["ORT_DISABLE_TELEMETRY"] = "1"
        env["HF_HUB_DISABLE_TELEMETRY"] = "1"
        env["PATH"] = ([Paths.helpers.path] + [
            "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin",
        ]).joined(separator: ":")
        return env
    }
}
