// SPDX-License-Identifier: Apache-2.0

/// What someone helping needs to know about this Wavescribe and this Mac (Help → Copy Details
/// for a Report), and nothing about the person: no names, paths or serial numbers.
package struct ReportDetails: Sendable {
    package var version: String
    package var build: String
    /// macOS's version, 27.0.1, and its build.
    package var macOS: String
    package var macOSBuild: String?
    /// The Mac's model identifier and chip, as sysctl gives them.
    package var model: String?
    package var chip: String?
    package var memoryGB: UInt64

    package init(
        version: String, build: String, macOS: String, macOSBuild: String?, model: String?,
        chip: String?, memoryGB: UInt64
    ) {
        self.version = version
        self.build = build
        self.macOS = macOS
        self.macOSBuild = macOSBuild
        self.model = model
        self.chip = chip
        self.memoryGB = memoryGB
    }

    /// The lines copied, each part "?" when unknown (the model, "Mac").
    package var text: String {
        """
        Wavescribe \(version) (build \(build))
        macOS \(macOS) (\(macOSBuild ?? "?"))
        \(model ?? "Mac"), \(chip ?? "?"), \(memoryGB) GB of memory

        """
    }
}
