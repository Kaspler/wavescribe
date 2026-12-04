// SPDX-License-Identifier: Apache-2.0

/// Where the app runs from.
package enum Placement {
    /// Whether `app` (the bundle's path, standardised) is where it should run from: the Mac's
    /// or the person's (`home`) Applications folder, not a disk image, the Downloads folder or
    /// a randomised read-only copy (App Translocation).
    package static func inApplications(_ app: String, home: String) -> Bool {
        !app.contains("/AppTranslocation/")
            && (app.hasPrefix("/Applications/") || app.hasPrefix(home + "/Applications/"))
    }
}
