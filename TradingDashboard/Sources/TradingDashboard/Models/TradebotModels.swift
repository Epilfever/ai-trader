import Foundation

// Models mirror the Python CLI's JSON output (tradebot.agent/v1 schema).

struct AgentStatus: Codable, Equatable {
    var mode: String
    var model: String
    var claudeBin: String?
    var claudeReady: Bool
    var accountNumberConfigured: Bool
    var accountNumberMasked: String?
    var maxTradeUsd: Double
    var maxDailyUsd: Double
    var maxOpenPositions: Int
    var marketHoursOnly: Bool
    var marketOpen: Bool
    var spentTodayUsd: Double
    var objective: String
    var latestDecision: AgentDecision?
    var recentDecisions: [AgentDecision]

    enum CodingKeys: String, CodingKey {
        case mode
        case model
        case claudeBin = "claude_bin"
        case claudeReady = "claude_ready"
        case accountNumberConfigured = "account_number_configured"
        case accountNumberMasked = "account_number_masked"
        case maxTradeUsd = "max_trade_usd"
        case maxDailyUsd = "max_daily_usd"
        case maxOpenPositions = "max_open_positions"
        case marketHoursOnly = "market_hours_only"
        case marketOpen = "market_open"
        case spentTodayUsd = "spent_today_usd"
        case objective
        case latestDecision = "latest_decision"
        case recentDecisions = "recent_decisions"
    }
}

struct AgentDecision: Codable, Equatable, Identifiable {
    var generatedAt: String
    var mode: String
    var marketOpen: Bool?
    var portfolio: AgentPortfolio?
    var thesis: String?
    var confidence: Double?
    var researchNotes: [String]?
    var actions: [AgentAction]?
    var warnings: [String]?
    var nextCheckSuggestion: String?
    var status: String?
    var error: String?
    var sessionId: String?
    var telemetry: AgentTelemetry?

    var id: String { sessionId ?? generatedAt }

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case mode
        case marketOpen = "market_open"
        case portfolio
        case thesis
        case confidence
        case researchNotes = "research_notes"
        case actions
        case warnings
        case nextCheckSuggestion = "next_check_suggestion"
        case status
        case error
        case sessionId = "session_id"
        case telemetry
    }
}

struct AgentPortfolio: Codable, Equatable {
    var totalValue: Double?
    var cash: Double?
    var buyingPower: Double?
    var positions: [AgentPosition]?

    /// Robinhood agentic accounts are cash accounts: sale proceeds settle T+1,
    /// so cash can be positive while buying power reads zero. Surfacing this
    /// avoids "why won't it buy anything" confusion.
    var hasUnsettledFunds: Bool {
        guard let cash, let buyingPower else { return false }
        return cash > 1 && buyingPower < 0.01
    }

    enum CodingKeys: String, CodingKey {
        case totalValue = "total_value"
        case cash
        case buyingPower = "buying_power"
        case positions
    }
}

struct AgentPosition: Codable, Equatable, Identifiable {
    var symbol: String
    var qty: Double?
    var marketValue: Double?

    var id: String { symbol }

    enum CodingKeys: String, CodingKey {
        case symbol
        case qty
        case marketValue = "market_value"
    }
}

struct AgentAction: Codable, Equatable, Identifiable {
    var action: String
    var symbol: String?
    var orderType: String?
    var quantity: Double?
    var dollarAmount: Double?
    var limitPrice: Double?
    var rationale: String?
    var executed: Bool?
    var orderId: String?
    var orderStatus: String?

    var id: String { "\(action)-\(symbol ?? "?")-\(orderId ?? rationale ?? "")" }

    enum CodingKeys: String, CodingKey {
        case action
        case symbol
        case orderType = "order_type"
        case quantity
        case dollarAmount = "dollar_amount"
        case limitPrice = "limit_price"
        case rationale
        case executed
        case orderId = "order_id"
        case orderStatus = "order_status"
    }
}

struct AgentTelemetry: Codable, Equatable {
    var model: String?
    var numTurns: Int?
    var durationMs: Double?
    var costUsd: Double?
    var sessionLog: String?
    var decisionPath: String?

    enum CodingKeys: String, CodingKey {
        case model
        case numTurns = "num_turns"
        case durationMs = "duration_ms"
        case costUsd = "cost_usd"
        case sessionLog = "session_log"
        case decisionPath = "decision_path"
    }
}

struct AgentHistoryResponse: Codable {
    var decisions: [AgentDecision]
}

struct AgentDaemonEvent: Codable {
    var event: String
    var cycle: Int?
    var decision: AgentDecision?
    var error: String?
    var reason: String?
}

struct AgentEquityResponse: Codable {
    var points: [AgentEquityPoint]
}

struct AgentEquityPoint: Codable, Equatable, Identifiable {
    var generatedAt: String
    var mode: String?
    var accountValue: Double?
    var cash: Double?
    var executedCount: Int?

    var id: String { generatedAt }

    var date: Date? {
        Formatters.parseISO(generatedAt)
    }

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case mode
        case accountValue = "account_value"
        case cash
        case executedCount = "executed_count"
    }
}
