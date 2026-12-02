// swift-tools-version: 6.0
// SPDX-License-Identifier: Apache-2.0
// The Mac app's shell: a menu-bar item and a window on the local Wavescribe server, which it
// starts and supervises. Built by macos/scripts/build-app.sh.
//
// ShellLogic holds the shell's decisions that need neither AppKit nor a running server, so
// `swift test` checks them on their own.

import PackageDescription

let package = Package(
    name: "Wavescribe",
    platforms: [.macOS("15.2")],
    targets: [
        .target(name: "ShellLogic", path: "Sources/ShellLogic"),
        .executableTarget(
            name: "Wavescribe", dependencies: ["ShellLogic"], path: "Sources/Wavescribe"),
        .testTarget(
            name: "ShellLogicTests", dependencies: ["ShellLogic"], path: "Tests/ShellLogicTests"),
    ]
)
