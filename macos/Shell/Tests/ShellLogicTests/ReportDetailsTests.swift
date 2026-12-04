// SPDX-License-Identifier: Apache-2.0

import Testing

@testable import ShellLogic

@Suite struct ReportDetailsTests {
    @Test func theVersionsTheMacAndItsMemory() {
        let details = ReportDetails(
            version: "0.1.0a3", build: "1200", macOS: "27.0.1", macOSBuild: "27A100",
            model: "Mac14,2", chip: "Apple M2", memoryGB: 16)
        #expect(
            details.text == """
                Wavescribe 0.1.0a3 (build 1200)
                macOS 27.0.1 (27A100)
                Mac14,2, Apple M2, 16 GB of memory

                """)
    }

    @Test func whatSysctlDoesNotSayIsAQuestionMark() {
        let details = ReportDetails(
            version: "0.1.0a3", build: "?", macOS: "27.0.1", macOSBuild: nil, model: nil,
            chip: nil, memoryGB: 8)
        #expect(details.text.contains("macOS 27.0.1 (?)\nMac, ?, 8 GB of memory"))
    }
}
