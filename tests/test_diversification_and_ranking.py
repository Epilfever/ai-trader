import unittest

from tradebot.config import OptionsConfig, PermissionsConfig, RiskConfig
from tradebot.models import Account, OrderIntent, Position, Quote, Side
from tradebot.ranking import (
    build_candidate_rankings,
    classify_sector,
    per_position_exit_plan,
    suggested_notional_for,
)
from tradebot.risk import validate_orders


def _spy_quotes(**extra):
    out = {"SPY": Quote(symbol="SPY", bid=499, ask=501, last=500)}
    out.update(extra)
    return out


class DiversificationRiskTests(unittest.TestCase):
    def test_single_name_cap_blocks_concentrated_stock_buy(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        # Try to buy 15% of equity in a single stock with single-name cap at 10%.
        orders = [OrderIntent(symbol="NVDA", side=Side.BUY, notional=15_000)]
        quotes = {"NVDA": Quote(symbol="NVDA", bid=99, ask=101, last=100)}
        accepted, rejected = validate_orders(
            orders, account, [], quotes,
            RiskConfig(
                max_order_notional=100_000,
                max_position_pct=0.30,
                max_single_name_pct=0.10,
                max_sector_pct=1.0,
                cash_reserve_pct=0.0,
            ),
        )
        self.assertEqual(accepted, [])
        self.assertIn("max_single_name_pct", rejected[0].reason)

    def test_single_name_cap_does_not_block_etf(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        orders = [OrderIntent(symbol="SPY", side=Side.BUY, notional=15_000)]
        accepted, rejected = validate_orders(
            orders, account, [], _spy_quotes(),
            RiskConfig(
                max_order_notional=100_000,
                max_position_pct=0.30,
                max_single_name_pct=0.10,
                max_sector_pct=1.0,
                cash_reserve_pct=0.0,
            ),
        )
        self.assertEqual(len(accepted), 1)
        self.assertEqual(rejected, [])

    def test_sector_cap_blocks_third_tech_buy(self):
        # Hold 20% AAPL + 20% MSFT already; adding NVDA 10% would push tech to 50% > 35% cap.
        account = Account(cash=60_000, equity=100_000, buying_power=60_000)
        positions = [
            Position(symbol="AAPL", qty=200, market_value=20_000, avg_entry_price=100),
            Position(symbol="MSFT", qty=200, market_value=20_000, avg_entry_price=100),
        ]
        orders = [OrderIntent(symbol="NVDA", side=Side.BUY, notional=10_000)]
        quotes = {"NVDA": Quote(symbol="NVDA", bid=99, ask=101, last=100)}
        accepted, rejected = validate_orders(
            orders, account, positions, quotes,
            RiskConfig(
                max_order_notional=100_000,
                max_position_pct=0.50,
                max_single_name_pct=0.50,
                max_sector_pct=0.35,
                cash_reserve_pct=0.0,
            ),
        )
        self.assertEqual(accepted, [])
        self.assertIn("max_sector_pct", rejected[0].reason)

    def test_pause_new_buys_blocks_buy_but_allows_sell(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        positions = [Position(symbol="NVDA", qty=100, market_value=10_000, avg_entry_price=100)]
        orders = [
            OrderIntent(symbol="NVDA", side=Side.BUY, notional=5_000),
            OrderIntent(symbol="NVDA", side=Side.SELL, notional=5_000),
        ]
        quotes = {"NVDA": Quote(symbol="NVDA", bid=99, ask=101, last=100)}
        accepted, rejected = validate_orders(
            orders, account, positions, quotes,
            RiskConfig(
                max_order_notional=100_000,
                max_position_pct=1.0,
                max_single_name_pct=1.0,
                max_sector_pct=1.0,
                cash_reserve_pct=0.0,
            ),
            portfolio_state={"pause_new_buys": True, "pause_reason": "drawdown_test"},
        )
        # Buy rejected, sell accepted.
        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0].side, Side.SELL)
        self.assertEqual(len(rejected), 1)
        self.assertIn("paused", rejected[0].reason)

    def test_min_positions_for_concentration_blocks_single_name_over_5pct(self):
        # Empty portfolio + min positions floor of 4 — buying 8% NVDA should be blocked.
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        orders = [OrderIntent(symbol="NVDA", side=Side.BUY, notional=8_000)]
        quotes = {"NVDA": Quote(symbol="NVDA", bid=99, ask=101, last=100)}
        accepted, rejected = validate_orders(
            orders, account, [], quotes,
            RiskConfig(
                max_order_notional=100_000,
                max_position_pct=1.0,
                max_single_name_pct=0.50,
                max_sector_pct=1.0,
                cash_reserve_pct=0.0,
                min_positions_for_concentration=4,
            ),
        )
        self.assertEqual(accepted, [])
        self.assertIn("Concentration floor", rejected[0].reason)


class RankingMathTests(unittest.TestCase):
    def test_build_candidate_rankings_orders_by_composite(self):
        symbol_context = {
            "AAPL": {
                "yahoo_chart": {"last_close": 200.0, "twenty_day_return_pct": 0.08, "one_day_return_pct": 0.01},
                "technical_indicators": {
                    "momentum_12_1_pct": 0.25,
                    "zscore_close_vs_sma_20": 0.5,
                    "realized_vol_20d_ann_pct": 0.20,
                    "rsi_14": 60,
                    "atr_pct": 0.018,
                    "drawdown_from_60d_high_pct": -0.04,
                    "above_sma_200": True,
                },
            },
            "NVDA": {
                "yahoo_chart": {"last_close": 1000.0, "twenty_day_return_pct": 0.25, "one_day_return_pct": 0.03},
                "technical_indicators": {
                    "momentum_12_1_pct": 0.85,
                    "zscore_close_vs_sma_20": 1.3,
                    "realized_vol_20d_ann_pct": 0.45,
                    "rsi_14": 75,
                    "atr_pct": 0.035,
                    "drawdown_from_60d_high_pct": -0.02,
                    "above_sma_200": True,
                },
            },
            "PFE": {
                "yahoo_chart": {"last_close": 25.0, "twenty_day_return_pct": -0.10, "one_day_return_pct": -0.02},
                "technical_indicators": {
                    "momentum_12_1_pct": -0.30,
                    "zscore_close_vs_sma_20": -1.2,
                    "realized_vol_20d_ann_pct": 0.25,
                    "rsi_14": 28,
                    "atr_pct": 0.022,
                    "drawdown_from_60d_high_pct": -0.18,
                    "above_sma_200": False,
                },
            },
        }
        rankings = build_candidate_rankings(symbol_context=symbol_context)
        self.assertEqual(rankings["universe_size"], 3)
        self.assertEqual(rankings["candidates"][0]["symbol"], "NVDA")
        # PFE has the worst composite (negative momentum + below SMA200).
        self.assertEqual(rankings["candidates"][-1]["symbol"], "PFE")
        self.assertIn("Information Technology", rankings["sector_distribution"])

    def test_suggested_notional_uses_atr_for_vol_targeting(self):
        # Equity 100k, risk 1%, ATR 2% → notional = 1000 / 0.02 = 50,000.
        notional = suggested_notional_for(
            equity=100_000,
            risk_per_trade_pct=0.01,
            atr_pct=0.02,
            last_price=100.0,
        )
        self.assertEqual(notional, 50_000.0)

    def test_per_position_exit_plan_flags_stop_hit(self):
        plan = per_position_exit_plan(
            avg_entry_price=100.0,
            last_price=92.0,
            atr_pct=0.02,
            stop_atr_multiple=2.5,
        )
        # stop = 100 - 2.5*0.02*100 = 95. Last 92 <= 95 → stop_hit.
        self.assertEqual(plan["stop_price"], 95.0)
        self.assertTrue(plan["recommendation"].startswith("stop_hit"))

    def test_classify_sector_known_and_unknown(self):
        self.assertEqual(classify_sector("AAPL"), "Information Technology")
        self.assertEqual(classify_sector("SPY"), "Broad Index")
        self.assertEqual(classify_sector("ZZZNotAReal"), "Other")


if __name__ == "__main__":
    unittest.main()
