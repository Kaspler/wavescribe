// swift-tools-version: 6.0
// SPDX-License-Identifier: Apache-2.0
// The Mac app's shell: a menu-bar item and a window on the local Wavescribe server, which it
// starts and supervises. Built by macos/scripts/build-app.sh.

import PackageDescription

let package = Package(
    name: "Wavescribe",
    platforms: [.macOS("15.2")],
    targets: [
        .executableTarget(name: "Wavescribe", path: "Sources/Wavescribe")
    ]
)
