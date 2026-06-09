import tempfile
import unittest
from pathlib import Path

from tradebot.ai_provider import AITradeDecision
from tradebot.brokers.simulated import SimulatedBroker
from tradebot.config import load_config
from tradebot.engine import run_cycle
from tradebot.persistence import TradebotStore


class FakeOptionsAwareProvider:
    def __init__(self) -> None:
        self.prompt = ""

    def runtime_errors(self):
        return []

    def request_trade_decision(self, prompt):
        self.prompt = prompt
        return AITradeDecision(
            thesis="No trade: option analytics show poor long-call payoff.",
            confidence=0.61,
            recommended_action="abstain",
            data_quality={"usable": True, "missing_or_stale": [], "source_count": 3},
            decision_process={
                "regime": "mixed",
                "primary_signal": "none",
                "invalidation": "analytics improve",
            },
            risk_assessment={
                "portfolio_fit": "No new exposure.",
                "liquidity": "Contracts are visible but not compelling.",
                "options_analytics": "Monte Carlo and model edge do not justify premium.",
                "max_loss_note": "Avoided premium loss.",
                "diversification": "No change.",
            },
            evidence=[
                {
                    "symbol": "SPY",
                    "source": "option_contracts[0].analytics.scenario",
                    "summary": "Long premium payoff not compelling.",
                }
            ],
            trades=[],
            raw_response="{}",
        )


class EngineOptionsAnalyticsTests(unittest.TestCase):
    def test_ai_cycle_includes_option_analytics_without_external_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / "config.toml"
            config_path.write_text(
                f"""
report_dir = "{root / "reports"}"
database_path = "{root / "db.sqlite3"}"
ai_behavior_path = "{root / "ai_behavior.json"}"

[strategy]
allowed_symbols = ["SPY"]

[strategy.target_allocations]
SPY = 0.25

[risk]
max_order_notional = 50000
max_position_pct = 1.0
cash_reserve_pct = 0.0
min_trade_notional = 25

[permissions]
asset_classes = ["equity", "option"]
allow_options = true
allow_naked_options = true
paper_only = true

[options]
allowed_underlyings = ["SPY"]
contract_limit = 4
max_dte = 45

[market_context]
enabled = false

[simulated]
initial_cash = 100000

[simulated.prices]
SPY = 500
"""
            )
            config = load_config(config_path)
            broker = SimulatedBroker(config.simulated, store=TradebotStore(config.database_path))
            provider = FakeOptionsAwareProvider()

            report = run_cycle(
                broker,
                config,
                execute=False,
                strategy_name="ai",
                ai_provider=provider,  # type: ignore[arg-type]
            )

            context = report.ai_market_context or {}
            self.assertEqual(report.strategy, "ai")
            self.assertIn("option_analytics", context)
            self.assertIn("SPY", context["option_analytics"])
            self.assertIn("portfolio_option_exposure", context)
            self.assertIn("option_contracts", provider.prompt)
            self.assertIn("Monte Carlo", provider.prompt)
            self.assertIn("options_analytics", provider.prompt)


if __name__ == "__main__":
    unittest.main()
