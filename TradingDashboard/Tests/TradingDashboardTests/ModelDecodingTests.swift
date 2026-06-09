import XCTest
@testable import TradingDashboard

final class ModelDecodingTests: XCTestCase {
    func testAnalyticsDeduplicatesNearDuplicateSnapshots() {
        let date = Date(timeIntervalSince1970: 1_700_000_000)
        let points = [
            EquityPoint(id: "a", date: date,                              equity: 100, cash: 50, buyingPower: 50, spy: 1, qqq: 1),
            EquityPoint(id: "b", date: date.addingTimeInterval(10),       equity: 101, cash: 50, buyingPower: 50, spy: 1, qqq: 1),
            EquityPoint(id: "c", date: date.addingTimeInterval(120),      equity: 102, cash: 50, buyingPower: 50, spy: 1, qqq: 1),
            EquityPoint(id: "d", date: date.addingTimeInterval(125),      equity: 103, cash: 50, buyingPower: 50, spy: 1, qqq: 1),
            EquityPoint(id: "e", date: date.addingTimeInterval(86_400),   equity: 110, cash: 50, buyingPower: 50, spy: 1, qqq: 1),
        ]
        let deduped = AnalyticsEngine.deduplicate(points, withinSeconds: 60)
        // a+b collapse → keeps b (newer in cluster).
        // c+d collapse → keeps d.
        // e is its own cluster.
        XCTAssertEqual(deduped.map(\.id), ["b", "d", "e"])
    }

    func testDashboardSectionsIncludeOptionsAnalyticsTab() {
        XCTAssertTrue(DashboardSection.allCases.contains(.optionsAnalytics))
        XCTAssertEqual(DashboardSection.optionsAnalytics.title, "Options Analytics")
        XCTAssertEqual(DashboardSection.optionsAnalytics.systemImage, "function")
    }

    func testPythonBridgeLikelyRootsIncludeProjectsAIRepoPath() {
        let roots = PythonBridge.likelyDevelopmentRoots().map(\.path)
        XCTAssertTrue(
            roots.contains(NSHomeDirectory() + "/Documents/Projects/AI/ai trader"),
            "Installed app root discovery should include the current Documents/Projects/AI checkout path."
        )
    }

    func testStatusDecodesWithoutSecrets() throws {
        let json = """
        {
          "broker": "alpaca",
          "paper_only": true,
          "broker_ready": true,
          "broker_errors": [],
          "opencode_ready": false,
          "opencode_errors": ["opencode CLI is not installed or not on PATH"],
          "opencode_model": "openai/gpt-5-codex",
          "opencode_model_available": false,
          "opencode_last_used_model": "openai/gpt-5.5",
          "opencode_variant": "medium",
          "account": {"cash": 100000, "equity": 100000, "buying_power": 200000, "currency": "USD"},
          "allowed_symbols": ["QQQ", "SGOV", "SPY"],
          "autonomous": {
            "mode": "smart",
            "open_delay_minutes": 10,
            "min_cycle_minutes": 5,
            "max_cycle_minutes": 45,
            "midday_min_cycle_minutes": 20,
            "closing_new_risk_cutoff": "15:45",
            "error_cooldown_minutes": 10,
            "rejection_cooldown_minutes": 15,
            "trigger_sensitivity": "balanced"
          },
          "ai_behavior": {
            "prompt_preset": "paper_gambling",
            "system_prompt": "Trade the paper account aggressively.",
            "goal": "Outperform benchmarks",
            "style": "yolo",
            "time_horizon": "intraday",
            "benchmark_goal": "Beat SPY and QQQ",
            "custom_instructions": "Prefer options",
            "prefer_options": true,
            "prefer_0dte": true,
            "allow_contrarian": false
          },
          "last_cycle": null,
          "latest_ai_cycle": null
        }
        """.data(using: .utf8)!

        let status = try JSONDecoder().decode(BotStatus.self, from: json)

        XCTAssertEqual(status.broker, "alpaca")
        XCTAssertTrue(status.paperOnly)
        XCTAssertEqual(status.account?.equity, 100000)
        XCTAssertFalse(status.opencodeReady)
        XCTAssertEqual(status.opencodeModelAvailable, false)
        XCTAssertEqual(status.opencodeLastUsedModel, "openai/gpt-5.5")
        XCTAssertEqual(status.opencodeVariant, "medium")
        XCTAssertEqual(status.allowedSymbols, ["QQQ", "SGOV", "SPY"])
        XCTAssertEqual(status.autonomous?.mode, "smart")
        XCTAssertEqual(status.aiBehavior?.style, "yolo")
        XCTAssertEqual(status.aiBehavior?.promptPreset, "paper_gambling")
        XCTAssertEqual(status.aiBehavior?.systemPrompt, "Trade the paper account aggressively.")
        XCTAssertNil(status.latestAICycle)
    }

    func testCycleReportDecodesAIFields() throws {
        let json = """
        {
          "broker": "simulated",
          "mode": "execute",
          "generated_at": "2026-05-11T21:16:48+00:00",
          "account": {"cash": 100000, "equity": 100000, "buying_power": 100000, "currency": "USD"},
          "orders": [],
          "rejected": [],
          "proposed": [
            {"symbol": "SPY", "side": "buy", "notional": 1000, "qty": 1, "order_type": "limit", "limit_price": 500, "reason": "test"}
          ],
          "notes": [],
          "strategy": "ai",
          "ai_thesis": "Risk-balanced rebalance.",
          "ai_confidence": 0.7,
          "ai_telemetry": {"model": "openai/gpt-5.5", "fallback_used": false, "latency_seconds": 12.5},
          "ai_raw_response": "{}"
        }
        """.data(using: .utf8)!

        let report = try JSONDecoder().decode(CycleReport.self, from: json)

        XCTAssertEqual(report.strategy, "ai")
        XCTAssertEqual(report.aiConfidence, 0.7)
        XCTAssertEqual(report.aiTelemetry?.model, "openai/gpt-5.5")
        XCTAssertEqual(report.proposed.first?.symbol, "SPY")
    }

    func testStatusDecodesPositions() throws {
        let json = """
        {
          "broker": "simulated",
          "paper_only": true,
          "broker_ready": true,
          "broker_errors": [],
          "opencode_ready": true,
          "opencode_errors": [],
          "opencode_model": "openai/gpt-5.5",
          "account": {"cash": 11467.28, "equity": 110047.28, "buying_power": 11467.28, "currency": "USD"},
          "positions": [
            {"symbol": "SPY", "qty": 95.0, "market_value": 49400.0, "avg_entry_price": 520.0, "last_price": 520.0, "unrealized_pct": 0.0},
            {"symbol": "QQQ", "qty": 62.0, "market_value": 27280.0, "avg_entry_price": 440.0, "last_price": 440.0, "unrealized_pct": null}
          ],
          "allowed_symbols": ["SPY", "QQQ", "SGOV"]
        }
        """.data(using: .utf8)!

        let status = try JSONDecoder().decode(BotStatus.self, from: json)
        XCTAssertEqual(status.positions?.count, 2)
        XCTAssertEqual(status.positions?.first?.symbol, "SPY")
        XCTAssertEqual(status.positions?.first?.unrealizedPct, 0.0)
        XCTAssertNil(status.positions?.last?.unrealizedPct)
    }

    func testHistoryDecodesRecentOrders() throws {
        let json = """
        {
          "points": [],
          "summary": {"cycles": 1, "submitted_orders": 1, "rejected_orders": 0},
          "recent_orders": [
            {
              "order_id": 42,
              "cycle_id": "abc",
              "cycle_generated_at": "2026-05-19T23:33:42.868081+00:00",
              "broker": "simulated",
              "mode": "execute",
              "strategy": "rebalance",
              "kind": "submitted",
              "symbol": "SPY",
              "side": "buy",
              "qty": null,
              "limit_price": null,
              "notional": 39156.0,
              "status": "filled",
              "reason": null,
              "message": "Simulated fill"
            }
          ]
        }
        """.data(using: .utf8)!

        let history = try JSONDecoder().decode(HistoryResponse.self, from: json)
        XCTAssertEqual(history.recentOrders?.count, 1)
        XCTAssertEqual(history.recentOrders?.first?.symbol, "SPY")
        XCTAssertEqual(history.recentOrders?.first?.notional, 39156.0)
        XCTAssertEqual(history.summary.submittedOrders, 1)
    }

    func testStatusDecodesRiskAnalyticsAndExitPlan() throws {
        let json = """
        {
          "broker": "simulated",
          "paper_only": true,
          "broker_ready": true,
          "broker_errors": [],
          "opencode_ready": true,
          "opencode_errors": [],
          "opencode_model": "openai/gpt-5.5",
          "account": {"cash": 11467.28, "equity": 110047.28, "buying_power": 11467.28, "currency": "USD"},
          "positions": [
            {
              "symbol": "NVDA",
              "sector": "Information Technology",
              "qty": 10.0,
              "market_value": 8000.0,
              "avg_entry_price": 800.0,
              "last_price": 760.0,
              "unrealized_pct": -0.05,
              "exit_plan": {
                "stop_price": 750.0,
                "target_price": 950.0,
                "current_r_multiple": -0.8,
                "holding_days": 5.0,
                "pct_change": -0.05,
                "recommendation": "down 7%+: re-validate thesis or cut"
              }
            }
          ],
          "sector_exposure_pct": {"Information Technology": 0.45, "Broad Index": 0.30},
          "risk_state": {
            "drawdown_from_peak_pct": -0.06,
            "loss_streak": 2,
            "pause_new_buys": true,
            "pause_reason": "drawdown -6% below pause threshold -5%",
            "daily_drawdown_pause_pct": 0.05,
            "drawdown_flat_pct": 0.10,
            "loss_streak_cooldown": 3
          },
          "risk_caps": {
            "max_position_pct": 0.30,
            "max_single_name_pct": 0.10,
            "max_sector_pct": 0.35,
            "min_positions_for_concentration": 4,
            "risk_per_trade_pct": 0.0075,
            "daily_drawdown_pause_pct": 0.05,
            "drawdown_flat_pct": 0.10,
            "loss_streak_cooldown": 3,
            "stop_atr_multiple": 2.5,
            "target_r_multiple": 3.0
          },
          "allowed_symbols": ["SPY", "QQQ", "NVDA"]
        }
        """.data(using: .utf8)!

        let status = try JSONDecoder().decode(BotStatus.self, from: json)
        XCTAssertEqual(status.positions?.first?.sector, "Information Technology")
        XCTAssertEqual(status.positions?.first?.exitPlan?.stopPrice, 750.0)
        XCTAssertTrue(status.positions?.first?.exitPlan?.recommendation?.contains("re-validate") == true)
        XCTAssertEqual(status.sectorExposurePct?["Information Technology"], 0.45)
        XCTAssertEqual(status.riskState?.pauseNewBuys, true)
        XCTAssertEqual(status.riskState?.drawdownFromPeakPct, -0.06)
        XCTAssertEqual(status.riskCaps?.maxSingleNamePct, 0.10)
        XCTAssertEqual(status.riskCaps?.maxSectorPct, 0.35)
    }

    func testStatusDecodesOptionsAnalytics() throws {
        let json = """
        {
          "broker": "simulated",
          "paper_only": true,
          "broker_ready": true,
          "broker_errors": [],
          "opencode_ready": true,
          "opencode_errors": [],
          "opencode_model": "openai/gpt-5.5",
          "account": {"cash": 90000, "equity": 100000, "buying_power": 90000, "currency": "USD"},
          "positions": [],
          "portfolio_option_exposure": {
            "positions": [
              {
                "symbol": "SPY260619C00105000",
                "underlying": "SPY",
                "qty": 2,
                "delta_dollars": 8000,
                "gamma_dollars_1pct": 25,
                "theta_per_day": -8,
                "vega_per_vol_point": 20
              }
            ],
            "total_delta_dollars": 8000,
            "total_gamma_dollars_1pct": 25,
            "total_theta_per_day": -8,
            "total_vega_per_vol_point": 20,
            "net_convexity": "long_gamma"
          },
          "option_analytics": {
            "SPY": {
              "calibration": {
                "median_iv": 0.32,
                "realized_vol": 0.21,
                "iv_realized_premium": 0.11,
                "regime": "implied_rich",
                "sample_size": 2
              },
              "stochastic_volatility": {
                "usable": true,
                "median_iv": 0.32,
                "vol_of_vol_proxy": 0.04,
                "heston_style_vol_forecast": 0.31,
                "mean_reversion_gap": 0.11,
                "interpretation": "options look volatility-rich"
              },
              "surface": {
                "surface_points": 2,
                "slices": [
                  {"dte": 30, "type": "call", "contracts": 2, "median_iv": 0.32, "atm_iv": 0.31, "sabr_style_skew": -0.2, "sabr_style_curvature": 0.01}
                ]
              },
              "contracts": [
                {
                  "symbol": "SPY260619C00105000",
                  "underlying": "SPY",
                  "type": "call",
                  "dte": 30,
                  "moneyness": 0.05,
                  "mid": 3,
                  "spread_pct": 0.1,
                  "iv": 0.32,
                  "model_edge_pct": 0.04,
                  "liquidity_score": 0.7,
                  "theta_pct_of_premium_per_day": -0.02,
                  "gamma_risk_score": 0.2,
                  "greeks": {"delta": 0.4, "gamma": 0.025, "theta": -0.04, "vega": 0.1, "source": "black_scholes"},
                  "scenario": {"paths": 600, "prob_profit": 0.34, "expected_return_pct": -0.08, "prob_lose_50pct": 0.4}
                }
              ]
            }
          },
          "allowed_symbols": ["SPY", "QQQ"]
        }
        """.data(using: .utf8)!

        let status = try JSONDecoder().decode(BotStatus.self, from: json)
        XCTAssertEqual(status.portfolioOptionExposure?.netConvexity, "long_gamma")
        XCTAssertEqual(status.portfolioOptionExposure?.totalThetaPerDay, -8)
        XCTAssertEqual(status.optionAnalytics?["SPY"]?.calibration?.regime, "implied_rich")
        XCTAssertEqual(status.optionAnalytics?["SPY"]?.contracts?.first?.scenario?.probProfit, 0.34)
        XCTAssertEqual(status.optionAnalytics?["SPY"]?.surface?.slices?.first?.sabrStyleSkew, -0.2)
    }

    func testSchedulerEventDecodes() throws {
        let json = """
        {
          "event": "scheduler",
          "cycle": 1,
          "decision": "run",
          "reason": "first smart cycle for this trading day",
          "next_check_at": "2026-05-18T13:45:00+00:00",
          "window": "morning",
          "trigger_score": 100,
          "cooldowns": {}
        }
        """.data(using: .utf8)!

        let event = try JSONDecoder().decode(DaemonEvent.self, from: json)

        XCTAssertEqual(event.event, "scheduler")
        XCTAssertEqual(event.decision, "run")
        XCTAssertEqual(event.window, "morning")
        XCTAssertEqual(event.triggerScore, 100)
    }

    func testBacktestResultDecodes() throws {
        let json = """
        {
          "strategy": "rebalance",
          "start_date": "2025-05-30",
          "end_date": "2026-05-29",
          "initial_equity": 100000.0,
          "final_equity": 110492.0,
          "symbols": ["QQQ", "SGOV", "SPY"],
          "trades": 12,
          "rejected": 51,
          "metrics": {
            "total_return": 0.1049,
            "cagr": 0.1054,
            "volatility_annual": 0.0444,
            "sharpe": 1.2946,
            "sortino": 1.2413,
            "max_drawdown": -0.0348,
            "spy_return": 0.2835,
            "qqq_return": 0.4223,
            "alpha_vs_spy": -0.1786,
            "alpha_vs_qqq": -0.3173,
            "win_rate": 0.55,
            "trading_days": 251
          },
          "warnings": ["Some target symbols lacked data; weights renormalized across the 3 symbols with bars."],
          "points": [
            {"date": "2025-05-30", "equity": 100000.0, "cash": 100.0, "invested": 99900.0, "drawdown": 0.0, "spy": 100000.0, "qqq": 100000.0, "portfolio_normalized": 100.0},
            {"date": "2026-05-29", "equity": 110492.0, "cash": 50.0, "invested": 110442.0, "drawdown": -0.01, "spy": 128350.0, "qqq": 142230.0, "portfolio_normalized": 110.49}
          ]
        }
        """.data(using: .utf8)!

        let result = try JSONDecoder().decode(BacktestResult.self, from: json)
        XCTAssertEqual(result.strategy, "rebalance")
        XCTAssertEqual(result.symbols, ["QQQ", "SGOV", "SPY"])
        XCTAssertEqual(result.metrics.sharpe, 1.2946)
        XCTAssertEqual(result.metrics.maxDrawdown, -0.0348)
        XCTAssertEqual(result.metrics.alphaVsSpy, -0.1786)
        XCTAssertEqual(result.points.count, 2)
        XCTAssertEqual(result.points.last?.spy, 128350.0)
        XCTAssertEqual(result.points.last?.qqq, 142230.0)
        XCTAssertEqual(result.points.first?.portfolioNormalized, 100.0)
        XCTAssertEqual(result.trades, 12)
        XCTAssertEqual(result.warnings.count, 1)
    }

    func testTradingModeEscalatesFromBacktestToLive() {
        // Mode safety ordering: backtest (safest) → live (real money).
        XCTAssertEqual(TradingMode.backtest.title, "BACKTEST")
        XCTAssertEqual(TradingMode.live.title, "LIVE — REAL MONEY")
        XCTAssertTrue(TradingMode.live.explanation.lowercased().contains("real money"))
        // Simulated/backtest must explicitly reassure that no money is at risk.
        XCTAssertTrue(TradingMode.simulated.explanation.lowercased().contains("no real money"))
        XCTAssertTrue(TradingMode.backtest.explanation.lowercased().contains("no account"))
        // Live is visually distinct (red) from the calmer research modes.
        XCTAssertNotEqual(TradingMode.live.tint, TradingMode.backtest.tint)
    }

    func testBacktestSectionIsRegistered() {
        XCTAssertTrue(DashboardSection.allCases.contains(.backtest))
        XCTAssertEqual(DashboardSection.backtest.title, "Backtest")
    }
}
