// SPDX-License-Identifier: Apache-2.0

import Testing

@testable import ShellLogic

@Suite struct PlacementTests {
    @Test(arguments: [
        "/Applications/Wavescribe.app", "/Users/someone/Applications/Wavescribe.app",
        "/Applications/Tools/Wavescribe.app",
    ])
    func anApplicationsFolderIsWhereItRuns(app: String) {
        #expect(Placement.inApplications(app, home: "/Users/someone"))
    }

    @Test(arguments: [
        "/Volumes/Wavescribe/Wavescribe.app", "/Users/someone/Downloads/Wavescribe.app",
        "/private/var/folders/xy/T/AppTranslocation/1234/d/Wavescribe.app",
        "/Users/other/Applications/Wavescribe.app", "/Applications Old/Wavescribe.app",
    ])
    func anywhereElseAsksToBeMoved(app: String) {
        #expect(!Placement.inApplications(app, home: "/Users/someone"))
    }
}
