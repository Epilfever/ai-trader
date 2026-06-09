import os
import unittest

from tradebot.config import (
    AIBehaviorConfig,
    AlpacaConfig,
    AppConfig,
    LiveTradingConfig,
    OpenCodeConfig,
    OptionsConfig,
    PermissionsConfig,
    RiskConfig,
    SimulatedConfig,
    StrategyConfig,
)
from tradebot.live_guard import validate_live_execution
from tradebot.models import Account


class LiveGuardTests(unittest.TestCase):
    def setUp(self):
        os.environ.pop("TRADEBOT_LIVE_ACK", None)

    def tearDown(self):
        os.environ.pop("TRADEBOT_LIVE_ACK", None)

    def test_live_execute_requires_all_explicit_gates(self):
        config = self._config(
            alpaca=AlpacaConfig(paper=False, api_key="key", secret_key="secret"),
            live_trading=LiveTradingConfig(enabled=True),
            permissions=PermissionsConfig(paper_only=True),
        )

        errors = validate_live_execution(
            config=config,
            broker_name="alpaca",
            execute=True,
            strategy_name="rebalance",
            account=Account(cash=1_000, equity=1_000, buying_power=1_000),
            cli_ack=False,
        )

        self.assertIn("permissions.paper_only = true blocks live order submission", errors)
        self.assertIn("Pass --i-understand-real-money-risk for live order submission", errors)
        self.assertTrue(any("TRADEBOT_LIVE_ACK" in error for error in errors))

    def test_live_execute_allows_high_risk_when_acknowledged(self):
        os.environ["TRADEBOT_LIVE_ACK"] = "I_UNDERSTAND_REAL_MONEY_RISK"
        config = self._config(
            alpaca=AlpacaConfig(paper=False, api_key="key", secret_key="secret"),
            live_trading=LiveTradingConfig(enabled=True, allow_ai_strategy=True),
            permissions=PermissionsConfig(paper_only=False, allow_options=True, allow_naked_options=True),
            options=OptionsConfig(profile="live_extreme", allow_0dte=True),
        )

        errors = validate_live_execution(
            config=config,
            broker_name="alpaca",
            execute=True,
            strategy_name="ai",
            account=Account(cash=1_000, equity=1_000, buying_power=1_000),
            cli_ack=True,
        )

        self.assertEqual(errors, [])

    def _config(self, **overrides) -> AppConfig:
        values = {
            "risk": RiskConfig(),
            "permissions": PermissionsConfig(),
            "live_trading": LiveTradingConfig(),
            "options": OptionsConfig(),
            "ai_behavior": AIBehaviorConfig(),
            "strategy": StrategyConfig(target_allocations={"SPY": 0.5}),
            "alpaca": AlpacaConfig(),
            "opencode": OpenCodeConfig(),
            "simulated": SimulatedConfig(),
        }
        values.update(overrides)
        return AppConfig(**values)


if __name__ == "__main__":
    unittest.main()
