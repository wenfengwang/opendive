// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "OpenDive",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "OpenDive", targets: ["OpenDive"]),
    ],
    targets: [
        .target(name: "OpenDiveCore"),
        .executableTarget(name: "OpenDive", dependencies: ["OpenDiveCore"]),
        .testTarget(name: "OpenDiveCoreTests", dependencies: ["OpenDiveCore"]),
    ]
)
