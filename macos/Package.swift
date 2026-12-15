// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "OpenDive",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "OpenDive", targets: ["OpenDive"]),
    ],
    dependencies: [
        .package(url: "https://github.com/stasel/WebRTC.git", exact: "159.0.0"),
    ],
    targets: [
        .target(name: "OpenDiveCore"),
        .target(
            name: "OpenDiveAudioBridge",
            dependencies: [.product(name: "WebRTC", package: "WebRTC")],
            path: "Sources/OpenDiveAudioBridge",
            publicHeadersPath: "include"
        ),
        .target(
            name: "OpenDiveLive",
            dependencies: [
                "OpenDiveCore",
                "OpenDiveAudioBridge",
                .product(name: "WebRTC", package: "WebRTC"),
            ]
        ),
        .executableTarget(
            name: "OpenDive",
            dependencies: ["OpenDiveCore", "OpenDiveLive"],
            linkerSettings: [
                .unsafeFlags([
                    "-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks",
                    "-Xlinker", "-rpath", "-Xlinker", "@executable_path",
                ]),
            ]
        ),
        .testTarget(name: "OpenDiveCoreTests", dependencies: ["OpenDiveCore"]),
    ]
)
