// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "OpenDive",
    platforms: [.macOS(.v26)],
    products: [
        .library(name: "OpenDiveCore", targets: ["OpenDiveCore"]),
        .executable(name: "OpenDiveDemo", targets: ["OpenDiveDemo"])
    ],
    targets: [
        .target(name: "OpenDiveCore"),
        .executableTarget(name: "OpenDiveDemo", dependencies: ["OpenDiveCore"]),
        .testTarget(name: "OpenDiveCoreTests", dependencies: ["OpenDiveCore"]),
        .testTarget(name: "OpenDiveDemoTests", dependencies: ["OpenDiveDemo", "OpenDiveCore"])
    ]
)
