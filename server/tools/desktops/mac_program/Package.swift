// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "MacDesktop",
    platforms: [.macOS(.v14)],
    targets: [
        .systemLibrary(name: "CZlib"),
        .target(name: "DesktopCore", dependencies: ["CZlib"]),
        .executableTarget(name: "MacDesktop", dependencies: ["DesktopCore"]),
        .testTarget(name: "DesktopCoreTests", dependencies: ["DesktopCore"], resources: [.copy("plans.json")]),
    ],
    swiftLanguageModes: [.v5]
)
