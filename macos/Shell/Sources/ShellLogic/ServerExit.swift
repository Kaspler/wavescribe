// SPDX-License-Identifier: Apache-2.0

/// What the app does when the server it started exits, from how it ended (its exit code, or a
/// signal) and what the app had asked of it.
package enum ServerExit: Equatable, Sendable {
    /// Left stopped: the app asked for the stop, or the server stopped by itself or was told to
    /// by someone else (0; 130 after Ctrl-C; 143 after SIGTERM), unless the app stopped it in
    /// order to start it again.
    case stopped
    /// 2: the settings can't be used. Starting it again wouldn't change that.
    case badSettings
    /// 3: another Wavescribe already serves this home, and the app uses that one.
    case homeInUse
    /// 4: the fixed port it asked for is taken by another program.
    case portTaken
    /// 5: a newer Wavescribe wrote the data, which this one can't read.
    case newerData
    /// 126 or 127, from the app's command (a shell script): the Python it runs is missing or
    /// can't be run, so the app is damaged. Starting it again wouldn't change that.
    case damaged
    /// Anything else, a crash or a signal: started again after a delay.
    case restart

    /// What the app had asked of the server when it exited.
    package enum Asked: Sendable {
        case nothing
        case stop
        /// Stopped in order to start it again, since it wasn't ready in time or stopped
        /// answering: the stop that follows leads to a restart.
        case restart
    }

    package init(status: Int32, signalled: Bool, asked: Asked) {
        if asked == .stop {
            self = .stopped
            return
        }
        guard !signalled else {
            self = .restart
            return
        }
        switch status {
        case 0, 130, 143: self = asked == .restart ? .restart : .stopped
        case 2: self = .badSettings
        case 3: self = .homeInUse
        case 4: self = .portTaken
        case 5: self = .newerData
        case 126, 127: self = .damaged
        default: self = .restart
        }
    }
}
