// SPDX-License-Identifier: Apache-2.0

import Testing

@testable import ShellLogic

@Suite struct PageZoomTests {
    @Test(arguments: [(1.0, 1.1), (1.1, 1.25), (0.5, 0.67), (1.2, 1.25), (3.0, 3.0)])
    func biggerTakesTheNextStepAndStopsAtTheLast(now: Double, next: Double) {
        #expect(PageZoom.next(from: now, step: 1) == next)
    }

    @Test(arguments: [(1.0, 0.9), (0.67, 0.5), (1.2, 1.1), (0.5, 0.5)])
    func smallerTakesTheStepBelowAndStopsAtTheFirst(now: Double, next: Double) {
        #expect(PageZoom.next(from: now, step: -1) == next)
    }

    @Test func actualSizeIsOne() {
        #expect(PageZoom.next(from: 2.5, step: 0) == 1)
    }

    @Test func eachEndAndTheActualSizeDimTheirItem() {
        #expect(!PageZoom.can(from: 3, step: 1))
        #expect(!PageZoom.can(from: 0.5, step: -1))
        #expect(!PageZoom.can(from: 1, step: 0))
        #expect(PageZoom.can(from: 1, step: 1) && PageZoom.can(from: 1, step: -1))
        #expect(PageZoom.can(from: 1.25, step: 0))
    }

    @Test func aKeptSizeOpensOnlyWithinTheSteps() {
        #expect(PageZoom.restored(1.25) == 1.25)
        #expect(PageZoom.restored(0) == nil)  // none kept
        #expect(PageZoom.restored(4) == nil)
    }
}
