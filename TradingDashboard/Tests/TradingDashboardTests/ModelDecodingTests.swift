import XCTest
@testable import TradingDashboard

final class ModelDecodingTests: XCTestCase {
    func testAgentDecisionDecodesFromRunnerPayload() throws {
        let json = """
        {
          "schema": "tradebot.agent/v1",
          "generated_at": "2026-06-09T22:23:42Z",
          "mode": "research",
          "market_open": false,
          "portfolio": {
            "total_value": 81.48, "cash": 81.48, "buying_power": 0.0,
            "positions": [{"symbol": "LLY", "qty": 0.035, "market_value": 40.0}]
          },
          "thesis": "Hold cash; elevated risk.",
          "confidence": 0.72,
          "research_notes": ["note one"],
          "actions": [
            {"action": "watch", "symbol": "LLY", "order_type": "market",
             "quantity": null, "dollar_amount": 40.0, "limit_price": null,
             "rationale": "Medicare GLP-1 catalyst", "executed": false,
             "order_id": null, "order_status": null}
          ],
          "warnings": ["buying_power $0 pending settlement"],
          "next_check_suggestion": "Wednesday after open",
          "status": "ok",
          "error": null,
          "session_id": "ae79dd28",
          "telemetry": {"model": "sonnet", "num_turns": 28, "duration_ms": 186183.0,
                        "cost_usd": 0.71, "session_log": "reports/agent/sessions/x.jsonl",
                        "decision_path": "reports/agent/decision-x.json"}
        }
        """
        let decision = try JSONDecoder().decode(AgentDecision.self, from: Data(json.utf8))
        XCTAssertEqual(decision.mode, "research")
        XCTAssertEqual(decision.portfolio?.totalValue ?? 0, 81.48, accuracy: 0.001)
        XCTAssertEqual(decision.actions?.first?.symbol, "LLY")
        XCTAssertEqual(decision.actions?.first?.executed, false)
        XCTAssertEqual(decision.telemetry?.numTurns, 28)
        XCTAssertEqual(decision.warnings?.count, 1)
    }

    func testUnsettledFundsDetection() {
        let settling = AgentPortfolio(totalValue: 81.48, cash: 81.48, buyingPower: 0, positions: [])
        XCTAssertTrue(settling.hasUnsettledFunds)
        let settled = AgentPortfolio(totalValue: 81.48, cash: 81.48, buyingPower: 81.48, positions: [])
        XCTAssertFalse(settled.hasUnsettledFunds)
        let unknown = AgentPortfolio(totalValue: nil, cash: nil, buyingPower: nil, positions: nil)
        XCTAssertFalse(unknown.hasUnsettledFunds)
    }

    func testAgentEquityPointDecodes() throws {
        let json = """
        {"points": [{"generated_at": "2026-06-09T22:49:00Z", "mode": "research",
                     "account_value": 81.48, "cash": 81.48, "executed_count": 0}]}
        """
        let response = try JSONDecoder().decode(AgentEquityResponse.self, from: Data(json.utf8))
        XCTAssertEqual(response.points.count, 1)
        XCTAssertEqual(response.points[0].accountValue ?? 0, 81.48, accuracy: 0.001)
        XCTAssertNotNil(response.points[0].date)
    }

    func testDashboardSectionsAreRobinhoodOnly() {
        XCTAssertEqual(
            DashboardSection.allCases.map(\.rawValue),
            ["agent", "portfolio", "performance", "settings"]
        )
        XCTAssertEqual(DashboardSection.agent.title, "Agent")
    }

    func testTradingModesAreResearchAndTrade() {
        XCTAssertEqual(TradingMode.research.rawValue, "research")
        XCTAssertEqual(TradingMode.trade.rawValue, "trade")
        XCTAssertTrue(TradingMode.trade.title.contains("REAL ORDERS"))
    }

    func testPythonBridgeLikelyRootsPointAtThisRepo() {
        let roots = PythonBridge.likelyDevelopmentRoots().map(\.path)
        XCTAssertTrue(
            roots.contains(NSHomeDirectory() + "/Documents/Projects/AI/ai-trader-claude"),
            "expected ai-trader-claude in \(roots)"
        )
    }
}
