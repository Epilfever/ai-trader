import tempfile
import unittest
from pathlib import Path

from tradebot.config import load_config

BASE_CONFIG = """
report_dir = "reports"
database_path = "data/test.sqlite3"

[strategy]
rebalance_threshold_pct = 0.01
[strategy.target_allocations]
SPY = 0.6
QQQ = 0.4

[risk]
{risk_lines}

[simulated]
initial_cash = 100000
"""


def _write_config(tmp: str, risk_lines: str) -> Path:
    path = Path(tmp) / "config.toml"
    path.write_text(BASE_CONFIG.format(risk_lines=risk_lines))
    return path


class ConfigValidationTests(unittest.TestCase):
    def _load_with_risk(self, risk_lines: str):
        with tempfile.TemporaryDirectory() as tmp:
            return load_config(_write_config(tmp, risk_lines))

    def test_valid_risk_config_loads(self):
        config = self._load_with_risk(
            "max_order_notional = 5000\n"
            "max_position_pct = 0.30\n"
            "cash_reserve_pct = 0.10\n"
        )
        self.assertEqual(config.risk.max_order_notional, 5000)

    def test_negative_cash_reserve_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            self._load_with_risk("max_order_notional = 5000\ncash_reserve_pct = -0.5\n")
        self.assertIn("cash_reserve_pct", str(ctx.exception))

    def test_position_pct_over_one_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            self._load_with_risk("max_order_notional = 5000\nmax_position_pct = 50\n")
        self.assertIn("max_position_pct", str(ctx.exception))

    def test_zero_max_order_notional_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            self._load_with_risk("max_order_notional = 0\n")
        self.assertIn("max_order_notional", str(ctx.exception))

    def test_negative_max_order_notional_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            self._load_with_risk("max_order_notional = -100\n")
        self.assertIn("max_order_notional", str(ctx.exception))

    def test_min_above_max_notional_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            self._load_with_risk("max_order_notional = 100\nmin_trade_notional = 500\n")
        self.assertIn("min_trade_notional", str(ctx.exception))

    def test_disabled_caps_are_allowed(self):
        # 0 is a valid "disabled" sentinel for the optional ceilings.
        config = self._load_with_risk(
            "max_order_notional = 5000\n"
            "max_cycle_notional = 0\n"
            "max_orders_per_cycle = 0\n"
            "max_portfolio_beta = 0\n"
            "min_positions_for_concentration = 0\n"
        )
        self.assertEqual(config.risk.max_cycle_notional, 0)


class AIBehaviorBoundsTests(unittest.TestCase):
    def test_oversized_behavior_text_is_capped(self):
        from tradebot.config import AIBehaviorConfig, merge_ai_behavior

        base = AIBehaviorConfig()
        huge = "x" * 50_000
        merged = merge_ai_behavior(base, {"system_prompt": huge, "goal": huge})
        self.assertLessEqual(len(merged.system_prompt), 8000)
        self.assertLessEqual(len(merged.goal), 8000)

    def test_unknown_behavior_keys_are_ignored(self):
        from tradebot.config import AIBehaviorConfig, merge_ai_behavior

        base = AIBehaviorConfig()
        merged = merge_ai_behavior(base, {"injected_field": "danger", "goal": "ok"})
        self.assertFalse(hasattr(merged, "injected_field"))
        self.assertEqual(merged.goal, "ok")


if __name__ == "__main__":
    unittest.main()
