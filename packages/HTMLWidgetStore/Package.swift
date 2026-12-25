// swift-tools-version:5.9

import PackageDescription

let package = Package(
    name: "HTMLWidgetStore",
    platforms: [.macOS(.v10_13)],
    products: [.library(name: "HTMLWidgetStore", targets: ["HTMLWidgetStore"])],
    dependencies: [.package(name: "PlatformServices", path: "../PlatformServices")],
    targets: [
        .target(name: "HTMLWidgetStore", dependencies: [.product(name: "PlatformServices", package: "PlatformServices")]),
        .testTarget(name: "HTMLWidgetStoreTests", dependencies: ["HTMLWidgetStore"]),
    ]
)
