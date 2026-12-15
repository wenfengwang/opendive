// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "OpenDive",
    platforms: [.macOS(.v26)],
    products: [
        .library(name: "OpenDiveCore", targets: ["OpenDiveCore"])
    ],
    targets: [
        .target(name: "OpenDiveCore"),
        .testTarget(name: "OpenDiveCoreTests", dependencies: ["OpenDiveCore"])
    ]
)
