// SPDX-License-Identifier: Apache-2.0

/// The page's text size (View → Make Text Bigger, Make Text Smaller, Actual Size), in steps;
/// the one chosen is kept for the next launch (`PageZoom` in the app's defaults).
package enum PageZoom {
    package static let steps: [Double] = [
        0.5, 0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3,
    ]
    package static let key = "PageZoom"

    /// The size one step bigger (1), smaller (-1), or the actual size (0), from `now`; at either
    /// end, `now`.
    package static func next(from now: Double, step: Int) -> Double {
        if step > 0 { return steps.first { $0 > now + 0.001 } ?? now }
        if step < 0 { return steps.last { $0 < now - 0.001 } ?? now }
        return 1
    }

    /// Whether that step changes the size.
    package static func can(from now: Double, step: Int) -> Bool {
        abs(next(from: now, step: step) - now) > 0.001
    }

    /// The size to open at, from the one kept: nil for none (0) or one outside the steps.
    package static func restored(_ kept: Double) -> Double? {
        (steps[0]...steps[steps.count - 1]).contains(kept) ? kept : nil
    }
}
