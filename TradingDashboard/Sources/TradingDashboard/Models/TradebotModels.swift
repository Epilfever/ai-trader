import Foundation

struct BotStatus: Codable, Equatable {
    var broker: String
    var paperOnly: Bool
    var brokerReady: Bool
    var brokerErrors: [String]
    var opencodeReady: Bool
    var opencodeErrors: [String]
    var opencodeModel: String
    var opencodeModelAvailable: Bool?
    var opencodeVariant: String?
    var opencodeLastUsedModel: String?
    var account: Account?
    var positions: [PositionSnapshot]?
    var optionAnalytics: [String: OptionAnalyticsSummary]?
    var portfolioOptionExposure: PortfolioOptionExposure?
    var sectorExposurePct: [String: Double]?
    var riskState: RiskState?
    var riskCaps: RiskCaps?
    var allowedSymbols: [String]
    var autonomous: AutonomousSettings?
    var aiBehavior: AIBehaviorSettings?
    var lastCycle: CycleReport?
    var latestAICycle: CycleReport?

    enum CodingKeys: String, CodingKey {
        case broker
        case paperOnly = "paper_only"
        case brokerReady = "broker_ready"
        case brokerErrors = "broker_errors"
        case opencodeReady = "opencode_ready"
        case opencodeErrors = "opencode_errors"
        case opencodeModel = "opencode_model"
        case opencodeModelAvailable = "opencode_model_available"
        case opencodeVariant = "opencode_variant"
        case opencodeLastUsedModel = "opencode_last_used_model"
        case account
        case positions
        case optionAnalytics = "option_analytics"
        case portfolioOptionExposure = "portfolio_option_exposure"
        case sectorExposurePct = "sector_exposure_pct"
        case riskState = "risk_state"
        case riskCaps = "risk_caps"
        case allowedSymbols = "allowed_symbols"
        case autonomous
        case aiBehavior = "ai_behavior"
        case lastCycle = "last_cycle"
        case latestAICycle = "latest_ai_cycle"
    }
}

struct OptionAnalyticsSummary: Codable, Equatable {
    var contracts: [OptionContractAnalytics]?
    var surface: VolatilitySurface?
    var calibration: VolatilityCalibration?
    var stochasticVolatility: StochasticVolatilitySummary?

    enum CodingKeys: String, CodingKey {
        case contracts
        case surface
        case calibration
        case stochasticVolatility = "stochastic_volatility"
    }
}

struct OptionContractAnalytics: Codable, Equatable, Identifiable {
    var id: String { symbol ?? "unknown-option" }
    var symbol: String?
    var underlying: String?
    var type: String?
    var dte: Int?
    var moneyness: Double?
    var mid: Double?
    var spreadPct: Double?
    var iv: Double?
    var realizedVol: Double?
    var ivMinusRealized: Double?
    var theoreticalPrice: Double?
    var modelEdgePct: Double?
    var breakevenPrice: Double?
    var expectedMove1SD: Double?
    var greeks: OptionGreeks?
    var thetaPctOfPremiumPerDay: Double?
    var gammaRiskScore: Double?
    var liquidityScore: Double?
    var scenario: OptionScenario?

    enum CodingKeys: String, CodingKey {
        case symbol
        case underlying
        case type
        case dte
        case moneyness
        case mid
        case spreadPct = "spread_pct"
        case iv
        case realizedVol = "realized_vol"
        case ivMinusRealized = "iv_minus_realized"
        case theoreticalPrice = "theoretical_price"
        case modelEdgePct = "model_edge_pct"
        case breakevenPrice = "breakeven_price"
        case expectedMove1SD = "expected_move_1sd"
        case greeks
        case thetaPctOfPremiumPerDay = "theta_pct_of_premium_per_day"
        case gammaRiskScore = "gamma_risk_score"
        case liquidityScore = "liquidity_score"
        case scenario
    }
}

struct OptionGreeks: Codable, Equatable {
    var delta: Double?
    var gamma: Double?
    var theta: Double?
    var vega: Double?
    var rho: Double?
    var source: String?
}

struct OptionScenario: Codable, Equatable {
    var paths: Int?
    var probProfit: Double?
    var expectedReturnPct: Double?
    var p05ReturnPct: Double?
    var p50ReturnPct: Double?
    var p95ReturnPct: Double?
    var probLose50Pct: Double?
    var probExpireWorthless: Double?

    enum CodingKeys: String, CodingKey {
        case paths
        case probProfit = "prob_profit"
        case expectedReturnPct = "expected_return_pct"
        case p05ReturnPct = "p05_return_pct"
        case p50ReturnPct = "p50_return_pct"
        case p95ReturnPct = "p95_return_pct"
        case probLose50Pct = "prob_lose_50pct"
        case probExpireWorthless = "prob_expire_worthless"
    }
}

struct VolatilitySurface: Codable, Equatable {
    var slices: [VolatilitySurfaceSlice]?
    var surfacePoints: Int?

    enum CodingKeys: String, CodingKey {
        case slices
        case surfacePoints = "surface_points"
    }
}

struct VolatilitySurfaceSlice: Codable, Equatable, Identifiable {
    var id: String { "\(dte ?? 0)-\(type ?? "")" }
    var dte: Int?
    var type: String?
    var contracts: Int?
    var medianIV: Double?
    var atmIV: Double?
    var sabrStyleSkew: Double?
    var sabrStyleCurvature: Double?

    enum CodingKeys: String, CodingKey {
        case dte
        case type
        case contracts
        case medianIV = "median_iv"
        case atmIV = "atm_iv"
        case sabrStyleSkew = "sabr_style_skew"
        case sabrStyleCurvature = "sabr_style_curvature"
    }
}

struct VolatilityCalibration: Codable, Equatable {
    var medianIV: Double?
    var realizedVol: Double?
    var ivRealizedPremium: Double?
    var regime: String?
    var sampleSize: Int?

    enum CodingKeys: String, CodingKey {
        case medianIV = "median_iv"
        case realizedVol = "realized_vol"
        case ivRealizedPremium = "iv_realized_premium"
        case regime
        case sampleSize = "sample_size"
    }
}

struct StochasticVolatilitySummary: Codable, Equatable {
    var usable: Bool?
    var reason: String?
    var medianIV: Double?
    var volOfVolProxy: Double?
    var hestonStyleVarianceForecast: Double?
    var hestonStyleVolForecast: Double?
    var meanReversionGap: Double?
    var interpretation: String?

    enum CodingKeys: String, CodingKey {
        case usable
        case reason
        case medianIV = "median_iv"
        case volOfVolProxy = "vol_of_vol_proxy"
        case hestonStyleVarianceForecast = "heston_style_variance_forecast"
        case hestonStyleVolForecast = "heston_style_vol_forecast"
        case meanReversionGap = "mean_reversion_gap"
        case interpretation
    }
}

struct PortfolioOptionExposure: Codable, Equatable {
    var positions: [OptionExposurePosition]?
    var totalDeltaDollars: Double?
    var totalGammaDollars1Pct: Double?
    var totalThetaPerDay: Double?
    var totalVegaPerVolPoint: Double?
    var netConvexity: String?

    enum CodingKeys: String, CodingKey {
        case positions
        case totalDeltaDollars = "total_delta_dollars"
        case totalGammaDollars1Pct = "total_gamma_dollars_1pct"
        case totalThetaPerDay = "total_theta_per_day"
        case totalVegaPerVolPoint = "total_vega_per_vol_point"
        case netConvexity = "net_convexity"
    }
}

struct OptionExposurePosition: Codable, Equatable, Identifiable {
    var id: String { symbol }
    var symbol: String
    var underlying: String?
    var qty: Double?
    var deltaDollars: Double?
    var gammaDollars1Pct: Double?
    var thetaPerDay: Double?
    var vegaPerVolPoint: Double?
    var analytics: OptionContractAnalytics?

    enum CodingKeys: String, CodingKey {
        case symbol
        case underlying
        case qty
        case deltaDollars = "delta_dollars"
        case gammaDollars1Pct = "gamma_dollars_1pct"
        case thetaPerDay = "theta_per_day"
        case vegaPerVolPoint = "vega_per_vol_point"
        case analytics
    }
}

struct PositionSnapshot: Codable, Equatable, Identifiable {
    var id: String { symbol }
    var symbol: String
    var sector: String?
    var qty: Double
    var marketValue: Double
    var avgEntryPrice: Double?
    var lastPrice: Double?
    var unrealizedPct: Double?
    var exitPlan: ExitPlan?

    enum CodingKeys: String, CodingKey {
        case symbol
        case sector
        case qty
        case marketValue = "market_value"
        case avgEntryPrice = "avg_entry_price"
        case lastPrice = "last_price"
        case unrealizedPct = "unrealized_pct"
        case exitPlan = "exit_plan"
    }
}

struct ExitPlan: Codable, Equatable {
    var recommendation: String?
    var stopPrice: Double?
    var targetPrice: Double?
    var trailPrice: Double?
    var currentRMultiple: Double?
    var holdingDays: Double?
    var pctChange: Double?

    enum CodingKeys: String, CodingKey {
        case recommendation
        case stopPrice = "stop_price"
        case targetPrice = "target_price"
        case trailPrice = "trail_price"
        case currentRMultiple = "current_r_multiple"
        case holdingDays = "holding_days"
        case pctChange = "pct_change"
    }
}

struct RiskState: Codable, Equatable {
    var drawdownFromPeakPct: Double?
    var lossStreak: Int?
    var pauseNewBuys: Bool?
    var pauseReason: String?
    var dailyDrawdownPausePct: Double?
    var drawdownFlatPct: Double?
    var lossStreakCooldown: Int?

    enum CodingKeys: String, CodingKey {
        case drawdownFromPeakPct = "drawdown_from_peak_pct"
        case lossStreak = "loss_streak"
        case pauseNewBuys = "pause_new_buys"
        case pauseReason = "pause_reason"
        case dailyDrawdownPausePct = "daily_drawdown_pause_pct"
        case drawdownFlatPct = "drawdown_flat_pct"
        case lossStreakCooldown = "loss_streak_cooldown"
    }
}

struct RiskCaps: Codable, Equatable {
    var maxPositionPct: Double?
    var maxSingleNamePct: Double?
    var maxSectorPct: Double?
    var minPositionsForConcentration: Int?
    var riskPerTradePct: Double?
    var dailyDrawdownPausePct: Double?
    var drawdownFlatPct: Double?
    var lossStreakCooldown: Int?
    var stopAtrMultiple: Double?
    var targetRMultiple: Double?

    enum CodingKeys: String, CodingKey {
        case maxPositionPct = "max_position_pct"
        case maxSingleNamePct = "max_single_name_pct"
        case maxSectorPct = "max_sector_pct"
        case minPositionsForConcentration = "min_positions_for_concentration"
        case riskPerTradePct = "risk_per_trade_pct"
        case dailyDrawdownPausePct = "daily_drawdown_pause_pct"
        case drawdownFlatPct = "drawdown_flat_pct"
        case lossStreakCooldown = "loss_streak_cooldown"
        case stopAtrMultiple = "stop_atr_multiple"
        case targetRMultiple = "target_r_multiple"
    }
}

struct AutonomousSettings: Codable, Equatable {
    var mode: String
    var openDelayMinutes: Int
    var minCycleMinutes: Int
    var maxCycleMinutes: Int
    var middayMinCycleMinutes: Int
    var closingNewRiskCutoff: String
    var errorCooldownMinutes: Int
    var rejectionCooldownMinutes: Int
    var triggerSensitivity: String

    enum CodingKeys: String, CodingKey {
        case mode
        case openDelayMinutes = "open_delay_minutes"
        case minCycleMinutes = "min_cycle_minutes"
        case maxCycleMinutes = "max_cycle_minutes"
        case middayMinCycleMinutes = "midday_min_cycle_minutes"
        case closingNewRiskCutoff = "closing_new_risk_cutoff"
        case errorCooldownMinutes = "error_cooldown_minutes"
        case rejectionCooldownMinutes = "rejection_cooldown_minutes"
        case triggerSensitivity = "trigger_sensitivity"
    }
}

struct AIBehaviorSettings: Codable, Equatable {
    var promptPreset: String
    var systemPrompt: String
    var goal: String
    var style: String
    var timeHorizon: String
    var benchmarkGoal: String
    var customInstructions: String
    var preferOptions: Bool
    var prefer0DTE: Bool
    var allowContrarian: Bool

    enum CodingKeys: String, CodingKey {
        case promptPreset = "prompt_preset"
        case systemPrompt = "system_prompt"
        case goal
        case style
        case timeHorizon = "time_horizon"
        case benchmarkGoal = "benchmark_goal"
        case customInstructions = "custom_instructions"
        case preferOptions = "prefer_options"
        case prefer0DTE = "prefer_0dte"
        case allowContrarian = "allow_contrarian"
    }

    static let yoloDefault = AIBehaviorSettings(
        promptPreset: "yolo_speculator",
        systemPrompt: "Run an aggressive paper-trading mandate focused on asymmetric upside. Prefer concentrated, high-conviction setups, use options when they improve convexity, and clearly state why each trade is worth the drawdown and assignment risk.",
        goal: "Maximize paper-trading returns against SPY and QQQ with aggressive, explainable risk taking.",
        style: "yolo",
        timeHorizon: "intraday_to_swing",
        benchmarkGoal: "Outperform SPY and QQQ on normalized return while tracking drawdown.",
        customInstructions: "Prefer concentrated, high-conviction paper trades. Use options when they improve the payoff profile.",
        preferOptions: true,
        prefer0DTE: true,
        allowContrarian: true
    )
}

struct AIBehaviorPreset: Identifiable, Equatable {
    var id: String
    var name: String
    var settings: AIBehaviorSettings

    static let presets: [AIBehaviorPreset] = [
        AIBehaviorPreset(
            id: "capital_preservation",
            name: "1. Capital Preservation",
            settings: AIBehaviorSettings(
                promptPreset: "capital_preservation",
                systemPrompt: """
                Operate as a capital-preservation paper trader. Your first job is to avoid unnecessary drawdowns, overtrading, and low-quality optionality. Prefer cash, SGOV, or broad ETF exposure unless the setup is unusually favorable. Use options only for defined-risk hedges or very small premium-defined tactical trades. Avoid naked short options, avoid 0DTE unless it materially reduces risk, and explain what would invalidate each trade.
                """,
                goal: "Preserve capital while taking only high-quality, liquid paper trades.",
                style: "defensive",
                timeHorizon: "multi_day_to_swing",
                benchmarkGoal: "Reduce drawdown versus SPY and QQQ while accepting lower upside.",
                customInstructions: "Prioritize liquidity, cash preservation, and simple ETF exposure. Be willing to make no trade.",
                preferOptions: false,
                prefer0DTE: false,
                allowContrarian: false
            )
        ),
        AIBehaviorPreset(
            id: "benchmark_disciplined",
            name: "2. Benchmark Disciplined",
            settings: AIBehaviorSettings(
                promptPreset: "benchmark_disciplined",
                systemPrompt: """
                Operate as a disciplined benchmark-aware paper trader. Seek to outperform SPY and QQQ without taking reckless concentration risk. Start with the target allocation, then tilt toward the strongest risk-adjusted setup. Prefer ETFs and liquid shares; use options sparingly for defined-risk upside or hedging. Every trade should have a clear thesis, sizing logic, and benchmark reason.
                """,
                goal: "Outperform SPY and QQQ with controlled, explainable active risk.",
                style: "balanced",
                timeHorizon: "swing",
                benchmarkGoal: "Beat SPY and QQQ over time while keeping drawdown controlled.",
                customInstructions: "Favor liquid ETF exposure, moderate position changes, and clear benchmark-relative logic.",
                preferOptions: false,
                prefer0DTE: false,
                allowContrarian: true
            )
        ),
        AIBehaviorPreset(
            id: "active_growth",
            name: "3. Active Growth",
            settings: AIBehaviorSettings(
                promptPreset: "active_growth",
                systemPrompt: """
                Operate as an active growth paper trader. Seek upside by rotating into stronger momentum or better reward-to-risk symbols inside the allowed universe. Use options when the premium, delta exposure, and expiry create a better payoff than stock alone. Avoid trades that are merely busywork; prefer decisive entries when the expected move justifies the spread, theta, and slippage.
                """,
                goal: "Grow paper equity through active, momentum-aware stock and option trades.",
                style: "aggressive",
                timeHorizon: "intraday_to_swing",
                benchmarkGoal: "Outperform QQQ during risk-on periods without ignoring downside.",
                customInstructions: "Lean into momentum and convexity, but keep the thesis specific and avoid random lottery tickets.",
                preferOptions: true,
                prefer0DTE: false,
                allowContrarian: true
            )
        ),
        AIBehaviorPreset(
            id: "options_momentum",
            name: "4. Quant Options Growth",
            settings: AIBehaviorSettings(
                promptPreset: "quant_options_growth",
                systemPrompt: """
                Operate as a diversified quant-options paper trader. Build a 6-12 name growth portfolio and use options only when contract analytics show the payoff is better than stock. For every option, evaluate Greeks, IV versus realized volatility, theoretical value, liquidity, theta burn, gamma risk, Monte Carlo payoff, volatility-surface skew/curvature, and stochastic-volatility diagnostics before proposing the trade.
                """,
                goal: "Outperform SPY and QQQ on risk-adjusted return using diversified equity selection and analytically justified option convexity.",
                style: "quant_options_growth",
                timeHorizon: "swing",
                benchmarkGoal: "Beat SPY and QQQ while reducing theta bleed, poor liquidity, and unfilled option orders.",
                customInstructions: "Use options only when liquidity_score, IV regime, model_edge_pct, Monte Carlo scenario, and Greeks justify the premium or short-vol risk. Cash is valid when edge is weak.",
                preferOptions: true,
                prefer0DTE: false,
                allowContrarian: true
            )
        ),
        AIBehaviorPreset(
            id: "options_momentum",
            name: "5. Options Momentum",
            settings: AIBehaviorSettings(
                promptPreset: "options_momentum",
                systemPrompt: """
                Operate as an options-forward momentum paper trader. Look for high-conviction directional setups and express them with liquid calls, puts, or single-leg shorts when the contract universe supports it. Consider 0DTE only when the quote and strike make the payoff unusually attractive. Discuss assignment, theta, spread quality, and why the selected contract is superior to stock exposure.
                """,
                goal: "Use options to amplify paper returns when the payoff is clearly superior to stock.",
                style: "aggressive_options",
                timeHorizon: "intraday",
                benchmarkGoal: "Beat QQQ through tactical convexity while tracking rejected and losing trades honestly.",
                customInstructions: "Prefer contracts with clear directional payoff. Naked shorts are allowed in paper, but justify assignment and tail risk.",
                preferOptions: true,
                prefer0DTE: true,
                allowContrarian: true
            )
        ),
        AIBehaviorPreset(
            id: "yolo_speculator",
            name: "6. YOLO Speculator",
            settings: .yoloDefault
        ),
        AIBehaviorPreset(
            id: "paper_gambling",
            name: "7. Paper Gambling",
            settings: AIBehaviorSettings(
                promptPreset: "paper_gambling",
                systemPrompt: """
                Operate as a maximum-risk paper-only speculation engine. The objective is to stress-test extreme autonomous behavior, not preserve capital. Prefer concentrated asymmetric bets, 0DTE contracts, naked single-leg option exposure, and high-volatility directional trades when available. You may choose no trade only if the available universe is genuinely unattractive. Still obey the exact JSON schema, allowed symbols, paper-only execution, and local broker/risk constraints.
                """,
                goal: "Maximize upside in a paper account using the most aggressive allowed trades.",
                style: "paper_gambling",
                timeHorizon: "same_day",
                benchmarkGoal: "Attempt to massively outperform SPY and QQQ, accepting severe drawdown and frequent losses.",
                customInstructions: "Think like a paper-only volatility gambler. Prefer asymmetric upside, 0DTE, and naked option exposure when available.",
                preferOptions: true,
                prefer0DTE: true,
                allowContrarian: true
            )
        ),
    ]
}

struct AIBehaviorResponse: Codable, Equatable {
    var path: String
    var behavior: AIBehaviorSettings
}

struct Account: Codable, Equatable {
    var cash: Double
    var equity: Double
    var buyingPower: Double
    var currency: String

    enum CodingKeys: String, CodingKey {
        case cash
        case equity
        case buyingPower = "buying_power"
        case currency
    }
}

struct CycleReport: Codable, Identifiable, Equatable {
    var id: String { generatedAt + broker + mode + strategy }
    var broker: String
    var mode: String
    var generatedAt: String
    var account: Account
    var orders: [OrderResult]
    var rejected: [Rejection]
    var proposed: [OrderIntent]
    var notes: [String]
    var strategy: String
    var aiThesis: String?
    var aiConfidence: Double?
    var aiTelemetry: AITelemetry?
    var aiCritique: AICritique?

    enum CodingKeys: String, CodingKey {
        case broker
        case mode
        case generatedAt = "generated_at"
        case account
        case orders
        case rejected
        case proposed
        case notes
        case strategy
        case aiThesis = "ai_thesis"
        case aiConfidence = "ai_confidence"
        case aiTelemetry = "ai_telemetry"
        case aiCritique = "ai_critique"
    }
}

struct AICritique: Codable, Equatable {
    var approved: Bool?
    var standDown: Bool?
    var summary: String?
    var riskFlags: [String]?
    var tradeAdjustments: [TradeAdjustment]?

    enum CodingKeys: String, CodingKey {
        case approved
        case standDown = "stand_down"
        case summary
        case riskFlags = "risk_flags"
        case tradeAdjustments = "trade_adjustments"
    }
}

struct TradeAdjustment: Codable, Equatable, Identifiable {
    var id: String { "\(symbol ?? "?")-\(action ?? "?")" }
    var symbol: String?
    var action: String?
    var reason: String?
}

struct AITelemetry: Codable, Equatable {
    var model: String?
    var variant: String?
    var fallbackUsed: Bool?
    var latencySeconds: Double?

    enum CodingKeys: String, CodingKey {
        case model
        case variant
        case fallbackUsed = "fallback_used"
        case latencySeconds = "latency_seconds"
    }
}

struct OrderIntent: Codable, Identifiable, Equatable {
    var id: String { "\(symbol)-\(side)-\(notional)-\(reason)" }
    var symbol: String
    var side: String
    var notional: Double
    var qty: Double?
    var orderType: String
    var limitPrice: Double?
    var reason: String
    var assetClass: String?
    var optionStrategy: String?
    var underlyingSymbol: String?

    enum CodingKeys: String, CodingKey {
        case symbol
        case side
        case notional
        case qty
        case orderType = "order_type"
        case limitPrice = "limit_price"
        case reason
        case assetClass = "asset_class"
        case optionStrategy = "option_strategy"
        case underlyingSymbol = "underlying_symbol"
    }
}

struct OrderResult: Codable, Identifiable, Equatable {
    var id: String { brokerOrderID ?? "\(symbol)-\(submittedAt)" }
    var accepted: Bool
    var symbol: String
    var side: String
    var requestedNotional: Double
    var brokerOrderID: String?
    var status: String
    var message: String
    var submittedAt: String

    enum CodingKeys: String, CodingKey {
        case accepted
        case symbol
        case side
        case requestedNotional = "requested_notional"
        case brokerOrderID = "broker_order_id"
        case status
        case message
        case submittedAt = "submitted_at"
    }
}

struct Rejection: Codable, Identifiable, Equatable {
    var id: String { intent.id + reason }
    var intent: OrderIntent
    var reason: String
}

struct ManualTicketResponse: Codable {
    var path: String
    var report: CycleReport
}

struct HistoryResponse: Codable, Equatable {
    var points: [PerformancePoint]
    var summary: HistorySummary
    var importedCycles: Int?
    var recentOrders: [HistoricalOrder]?

    enum CodingKeys: String, CodingKey {
        case points
        case summary
        case importedCycles = "imported_cycles"
        case recentOrders = "recent_orders"
    }
}

struct HistoricalOrder: Codable, Equatable, Identifiable {
    var id: Int { orderId }
    var orderId: Int
    var cycleId: String
    var cycleGeneratedAt: String
    var broker: String
    var mode: String
    var strategy: String
    var kind: String
    var symbol: String
    var side: String
    var qty: Double?
    var limitPrice: Double?
    var notional: Double
    var status: String?
    var reason: String?
    var message: String?

    enum CodingKeys: String, CodingKey {
        case orderId = "order_id"
        case cycleId = "cycle_id"
        case cycleGeneratedAt = "cycle_generated_at"
        case broker
        case mode
        case strategy
        case kind
        case symbol
        case side
        case qty
        case limitPrice = "limit_price"
        case notional
        case status
        case reason
        case message
    }
}

struct HistorySummary: Codable, Equatable {
    var cycles: Int
    var submittedOrders: Int
    var rejectedOrders: Int

    enum CodingKeys: String, CodingKey {
        case cycles
        case submittedOrders = "submitted_orders"
        case rejectedOrders = "rejected_orders"
    }
}

struct PerformancePoint: Codable, Identifiable, Equatable {
    var id: String { generatedAt }
    var generatedAt: String
    var broker: String
    var equity: Double
    var cash: Double
    var buyingPower: Double
    var spy: Double?
    var qqq: Double?
    var portfolioNormalized: Double
    var spyNormalized: Double?
    var qqqNormalized: Double?

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case broker
        case equity
        case cash
        case buyingPower = "buying_power"
        case spy
        case qqq
        case portfolioNormalized = "portfolio_normalized"
        case spyNormalized = "spy_normalized"
        case qqqNormalized = "qqq_normalized"
    }
}

// MARK: - Backtest

struct BacktestResult: Codable, Equatable {
    var strategy: String
    var startDate: String?
    var endDate: String?
    var initialEquity: Double
    var finalEquity: Double
    var symbols: [String]
    var trades: Int
    var rejected: Int
    var metrics: BacktestMetrics
    var warnings: [String]
    var points: [BacktestPoint]

    enum CodingKeys: String, CodingKey {
        case strategy
        case startDate = "start_date"
        case endDate = "end_date"
        case initialEquity = "initial_equity"
        case finalEquity = "final_equity"
        case symbols
        case trades
        case rejected
        case metrics
        case warnings
        case points
    }
}

struct BacktestMetrics: Codable, Equatable {
    var totalReturn: Double?
    var cagr: Double?
    var volatilityAnnual: Double?
    var sharpe: Double?
    var sortino: Double?
    var maxDrawdown: Double?
    var spyReturn: Double?
    var qqqReturn: Double?
    var alphaVsSpy: Double?
    var alphaVsQqq: Double?
    var winRate: Double?
    var tradingDays: Int?

    enum CodingKeys: String, CodingKey {
        case totalReturn = "total_return"
        case cagr
        case volatilityAnnual = "volatility_annual"
        case sharpe
        case sortino
        case maxDrawdown = "max_drawdown"
        case spyReturn = "spy_return"
        case qqqReturn = "qqq_return"
        case alphaVsSpy = "alpha_vs_spy"
        case alphaVsQqq = "alpha_vs_qqq"
        case winRate = "win_rate"
        case tradingDays = "trading_days"
    }
}

struct BacktestPoint: Codable, Equatable, Identifiable {
    var id: String { date }
    var date: String
    var equity: Double
    var cash: Double
    var invested: Double
    var drawdown: Double
    var spy: Double?
    var qqq: Double?
    var portfolioNormalized: Double?

    enum CodingKeys: String, CodingKey {
        case date
        case equity
        case cash
        case invested
        case drawdown
        case spy
        case qqq
        case portfolioNormalized = "portfolio_normalized"
    }
}

struct DaemonEvent: Codable {
    var event: String
    var cycle: Int?
    var report: CycleReport?
    var error: String?
    var decision: String?
    var reason: String?
    var nextCheckAt: String?
    var window: String?
    var triggerScore: Double?

    enum CodingKeys: String, CodingKey {
        case event
        case cycle
        case report
        case error
        case decision
        case reason
        case nextCheckAt = "next_check_at"
        case window
        case triggerScore = "trigger_score"
    }
}
