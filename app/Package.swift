// swift-tools-version:5.10
import PackageDescription

let package = Package(
    name: "Infinite",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(
            name: "Infinite",
            path: "Sources/Infinite",
            linkerSettings: [
                .linkedFramework("Carbon"), .linkedFramework("Speech"), .linkedFramework("AVFoundation"),
                .linkedFramework("ApplicationServices"),
            ]
        ),
        .testTarget(name: "InfiniteTests", dependencies: ["Infinite"]),
    ]
)
