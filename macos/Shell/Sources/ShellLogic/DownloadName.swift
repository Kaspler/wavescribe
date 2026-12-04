// SPDX-License-Identifier: Apache-2.0

import Foundation

/// The name a download from the page gets in the Downloads folder.
package enum DownloadName {
    /// The name the page suggests, a file name only (no folder), with " 2", " 3"… before its
    /// extension while `taken` says a file by that name is already there.
    package static func available(_ suggested: String, taken: (String) -> Bool) -> String {
        var name = (suggested as NSString).lastPathComponent
        if name.isEmpty || name == "." || name == ".." || name == "/" { name = "Download" }
        let base = (name as NSString).deletingPathExtension
        let ext = (name as NSString).pathExtension
        var candidate = name
        var n = 2
        while taken(candidate) {
            candidate = ext.isEmpty ? "\(base) \(n)" : "\(base) \(n).\(ext)"
            n += 1
        }
        return candidate
    }
}
