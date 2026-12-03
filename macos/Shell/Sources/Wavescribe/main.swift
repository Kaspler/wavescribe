// SPDX-License-Identifier: Apache-2.0

import AppKit

// What the app makes in the home (data/ and its logs) and what the server it starts makes are
// readable by their owner only: folders 0700, files 0600, as the server's own umask.
umask(0o077)

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
