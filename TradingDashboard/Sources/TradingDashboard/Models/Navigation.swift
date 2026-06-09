import SwiftUI

enum DashboardSection: String, CaseIterable, Identifiable {
    case command
    case backtest
    case aiTrader
    case performance
    case holdings
    case optionsAnalytics
    case audit

    var id: String { rawValue }

    var title: String {
        switch self {
        case .command: "Command Center"
        case .backtest: "Backtest"
        case .aiTrader: "AI Trader"
        case .performance: "Performance"
        case .holdings: "Holdings"
        case .optionsAnalytics: "Options Analytics"
        case .audit: "Orders & Audit"
        }
    }

    var systemImage: String {
        switch self {
        case .command: "command"
        case .backtest: "clock.arrow.circlepath"
        case .aiTrader: "brain.head.profile"
        case .performance: "chart.xyaxis.line"
        case .holdings: "briefcase"
        case .optionsAnalytics: "function"
        case .audit: "list.bullet.rectangle"
        }
    }
}

/// The execution surface the app is operating against. Drives the always-on
/// safety banner. Ordered from safest (research) to most dangerous (live).
enum TradingMode: String {
    case backtest
    case simulated
    case paper
    case live

    var title: String {
        switch self {
        case .backtest: "BACKTEST"
        case .simulated: "SIMULATED"
        case .paper: "PAPER TRADING"
        case .live: "LIVE — REAL MONEY"
        }
    }

    var explanation: String {
        switch self {
        case .backtest: "Historical replay. No account is touched."
        case .simulated: "Local simulated account. No real orders, no real money."
        case .paper: "Alpaca paper account. Orders are simulated by the broker; no real money."
        case .live: "Real brokerage account. Orders use real money."
        }
    }

    var systemImage: String {
        switch self {
        case .backtest: "clock.arrow.circlepath"
        case .simulated: "cpu"
        case .paper: "doc.text"
        case .live: "exclamationmark.triangle.fill"
        }
    }

    /// Distinct, escalating color so the mode is recognizable at a glance.
    var tint: Color {
        switch self {
        case .backtest: Color(red: 0.55, green: 0.55, blue: 0.62)   // slate
        case .simulated: Color(red: 0.36, green: 0.78, blue: 0.98)  // cyan
        case .paper: Color(red: 0.32, green: 0.82, blue: 0.55)      // green
        case .live: Color(red: 0.95, green: 0.36, blue: 0.40)       // red
        }
    }
}
