// SPDX-License-Identifier: Apache-2.0

import Testing

@testable import ShellLogic

@Suite struct DownloadNameTests {
    @Test func aFreeNameIsKept() {
        #expect(DownloadName.available("export.csv") { _ in false } == "export.csv")
    }

    @Test func aTakenNameIsNumberedBeforeItsExtension() {
        let there: Set = ["export.csv", "export 2.csv", "notes"]
        #expect(DownloadName.available("export.csv", taken: there.contains) == "export 3.csv")
        #expect(DownloadName.available("notes", taken: there.contains) == "notes 2")
    }

    @Test(arguments: [
        ("../../Library/x.txt", "x.txt"), ("/etc/hosts", "hosts"), ("", "Download"),
        ("..", "Download"),
    ])
    func onlyTheFileNameIsUsedNeverAFolder(suggested: String, name: String) {
        #expect(DownloadName.available(suggested) { _ in false } == name)
    }
}
