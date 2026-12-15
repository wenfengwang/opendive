// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "OpenDive",
    platforms: [.macOS(.v26)],
    products: [
        .library(name: "OpenDiveCore", targets: ["OpenDiveCore"]),
        .library(name: "OpenDiveResponses", targets: ["OpenDiveResponses"]),
        .executable(name: "OpenDiveTrial", targets: ["OpenDiveTrial"]),
        .executable(name: "OpenDiveDemo", targets: ["OpenDiveDemo"])
    ],
    targets: [
        .target(name: "OpenDiveCore"),
        .target(name: "OpenDiveResponses", dependencies: ["OpenDiveCore"]),
        .executableTarget(name: "OpenDiveDemo", dependencies: ["OpenDiveCore"]),
        .executableTarget(name: "OpenDiveTrial", dependencies: ["OpenDiveCore", "OpenDiveResponses"]),
        .testTarget(name: "OpenDiveTrialTests", dependencies: ["OpenDiveTrial"]),
        .testTarget(name: "OpenDiveCoreTests", dependencies: ["OpenDiveCore"]),
        .testTarget(name: "OpenDiveResponsesTests", dependencies: ["OpenDiveResponses", "OpenDiveCore"]),
        .testTarget(name: "OpenDiveDemoTests", dependencies: ["OpenDiveDemo", "OpenDiveCore"])
    ]
)
