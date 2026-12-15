// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "OpenDive",
    platforms: [.macOS(.v26)],
    products: [
        .executable(name: "OpenDiveApp", targets: ["OpenDiveApp"]),
        .library(name: "OpenDiveCore", targets: ["OpenDiveCore"]),
        .library(name: "OpenDiveResponses", targets: ["OpenDiveResponses"]),
        .executable(name: "OpenDiveTrial", targets: ["OpenDiveTrial"]),
        .library(name: "OpenDiveWorkspace", targets: ["OpenDiveWorkspace"]),
        .executable(name: "OpenDiveDemo", targets: ["OpenDiveDemo"])
    ],
    targets: [
        .executableTarget(
            name: "OpenDiveApp",
            dependencies: ["OpenDiveContext", "OpenDiveCore", "OpenDiveDelivery", "OpenDiveSpeech", "OpenDiveWorkspace"]
        ),
        .testTarget(
            name: "OpenDiveAppTests",
            dependencies: ["OpenDiveApp", "OpenDiveContext", "OpenDiveCore", "OpenDiveDelivery", "OpenDiveSpeech", "OpenDiveWorkspace"]
        ),
        .target(name: "OpenDiveContext"),
        .target(name: "OpenDiveCore"),
        .target(name: "OpenDiveDelivery"),
        .target(name: "OpenDiveResponses", dependencies: ["OpenDiveCore"]),
        .target(name: "OpenDiveSpeech"),
        .target(name: "OpenDiveWorkspace", dependencies: ["OpenDiveCore", "OpenDiveResponses"]),
        .executableTarget(name: "OpenDiveDemo", dependencies: ["OpenDiveCore"]),
        .executableTarget(name: "OpenDiveTrial", dependencies: ["OpenDiveCore", "OpenDiveResponses"]),
        .testTarget(name: "OpenDiveTrialTests", dependencies: ["OpenDiveTrial"]),
        .testTarget(name: "OpenDiveContextTests", dependencies: ["OpenDiveContext"]),
        .testTarget(name: "OpenDiveCoreTests", dependencies: ["OpenDiveCore"]),
        .testTarget(name: "OpenDiveDeliveryTests", dependencies: ["OpenDiveDelivery"]),
        .testTarget(name: "OpenDiveResponsesTests", dependencies: ["OpenDiveResponses", "OpenDiveCore"]),
        .testTarget(name: "OpenDiveSpeechTests", dependencies: ["OpenDiveSpeech"]),
        .testTarget(name: "OpenDiveWorkspaceTests", dependencies: ["OpenDiveWorkspace", "OpenDiveCore"]),
        .testTarget(name: "OpenDiveDemoTests", dependencies: ["OpenDiveDemo", "OpenDiveCore"])
    ]
)
