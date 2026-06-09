// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "TradebotDashboard",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "TradingDashboard", targets: ["TradingDashboard"])
    ],
    targets: [
        .executableTarget(
            name: "TradingDashboard",
            path: "TradingDashboard/Sources/TradingDashboard"
        ),
        .testTarget(
            name: "TradingDashboardTests",
            dependencies: ["TradingDashboard"],
            path: "TradingDashboard/Tests/TradingDashboardTests"
        ),
    ]
)

