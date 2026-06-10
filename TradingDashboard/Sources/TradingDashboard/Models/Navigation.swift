import SwiftUI

enum DashboardSection: String, CaseIterable, Identifiable {
    case agent
    case portfolio
    case performance
    case settings

    var id: String { rawValue }

    var title: String {
        switch self {
        case .agent: "Agent"
        case .portfolio: "Portfolio"
        case .performance: "Performance"
        case .settings: "Settings"
        }
    }

    var systemImage: String {
        switch self {
        case .agent: "sparkles"
        case .portfolio: "briefcase"
        case .performance: "chart.xyaxis.line"
        case .settings: "gearshape"
        }
    }
}

/// What the agent is allowed to do this session. Drives the always-on safety
/// banner: research can never place orders; trade spends real money inside
/// the Robinhood agentic account.
enum TradingMode: String {
    case research
    case trade

    var title: String {
        switch self {
        case .research: "RESEARCH"
        case .trade: "TRADE — REAL ORDERS"
        }
    }

    var explanation: String {
        switch self {
        case .research:
            "Order tools are not exposed to the agent. It researches and recommends only."
        case .trade:
            "The agent may place real equity orders in the Robinhood agentic account, capped by the guard."
        }
    }

    var systemImage: String {
        switch self {
        case .research: "doc.text.magnifyingglass"
        case .trade: "exclamationmark.triangle.fill"
        }
    }

    var tint: Color {
        switch self {
        case .research: Color(red: 0.36, green: 0.78, blue: 0.98)  // cyan
        case .trade: Color(red: 0.95, green: 0.36, blue: 0.40)     // red
        }
    }
}
