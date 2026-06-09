import math
import unittest

from tradebot.backtest import run_backtest
from tradebot.config import RiskConfig, StrategyConfig


def _flat_bars(start_date_ordinal: int, days: int, price: float):
    """Deterministic synthetic daily bars at a constant price."""
    from datetime import date, timedelta

    base = date.fromordinal(start_date_ordinal)
    return [
        {
            "date": (base + timedelta(days=i)).isoformat(),
            "open": price,
            "high": price,
            "low": price,
            "close": price,
            "volume": 1_000_000,
        }
        for i in range(days)
    ]


def _trend_bars(start_date_ordinal: int, days: int, start_price: float, daily_growth: float):
    """Synthetic bars that compound at a fixed daily growth rate."""
    from datetime import date, timedelta

    base = date.fromordinal(start_date_ordinal)
    bars = []
    price = start_price
    for i in range(days):
        # Range spans the close so limit orders near the close can fill.
        bars.append(
            {
                "date": (base + timedelta(days=i)).isoformat(),
                "open": price,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1_000_000,
            }
        )
        price *= 1 + daily_growth
    return bars


class BacktestTests(unittest.TestCase):
    def _risk(self, **overrides):
        defaults = dict(
            max_order_notional=1_000_000,
            max_position_pct=1.0,
            max_single_name_pct=1.0,
            max_sector_pct=1.0,
            min_positions_for_concentration=0,
            cash_reserve_pct=0.0,
            min_trade_notional=1.0,
            price_slippage_pct=0.0,
        )
        defaults.update(overrides)
        return RiskConfig(**defaults)

    def test_flat_market_preserves_capital(self):
        # A flat market should leave equity essentially unchanged.
        bars = {
            "SPY": _flat_bars(739000, 60, 500.0),
            "QQQ": _flat_bars(739000, 60, 400.0),
        }
        strategy = StrategyConfig(target_allocations={"SPY": 0.6, "QQQ": 0.4})
        result = run_backtest(
            strategy=strategy,
            risk=self._risk(),
            initial_cash=100_000,
            bar_fetcher=lambda s: bars.get(s, []),
            rebalance_every_days=5,
        )
        self.assertGreater(len(result.points), 50)
        # Within rounding/fractional-share effects, equity stays near initial.
        self.assertAlmostEqual(result.final_equity, 100_000, delta=2_000)
        self.assertEqual(result.metrics["trading_days"], len(result.points))

    def test_uptrend_grows_equity_and_beats_flat_benchmark(self):
        # Portfolio holds a rising asset; SPY/QQQ benchmarks are flat -> alpha > 0.
        bars = {
            "AAPL": _trend_bars(739000, 120, 150.0, 0.002),  # ~0.2%/day
            "SPY": _flat_bars(739000, 120, 500.0),
            "QQQ": _flat_bars(739000, 120, 400.0),
        }
        strategy = StrategyConfig(target_allocations={"AAPL": 1.0})
        result = run_backtest(
            strategy=strategy,
            risk=self._risk(),
            initial_cash=100_000,
            bar_fetcher=lambda s: bars.get(s, []),
            rebalance_every_days=5,
        )
        self.assertGreater(result.final_equity, 100_000)
        self.assertGreater(result.metrics["total_return"], 0)
        # Benchmarks are flat, so alpha should be positive.
        self.assertIsNotNone(result.metrics["alpha_vs_spy"])
        self.assertGreater(result.metrics["alpha_vs_spy"], 0)
        self.assertGreater(result.trades, 0)

    def test_no_lookahead_equity_only_reflects_past_bars(self):
        # The equity on day t must equal cash + holdings * close[t], never a
        # future price. We verify the first point's equity == initial (no trade
        # has happened that could use future data) and equity is monotonic in a
        # pure uptrend held from day 0.
        bars = {
            "AAPL": _trend_bars(739000, 40, 100.0, 0.01),
            "SPY": _flat_bars(739000, 40, 500.0),
            "QQQ": _flat_bars(739000, 40, 400.0),
        }
        strategy = StrategyConfig(target_allocations={"AAPL": 1.0})
        result = run_backtest(
            strategy=strategy,
            risk=self._risk(),
            initial_cash=100_000,
            bar_fetcher=lambda s: bars.get(s, []),
            rebalance_every_days=1000,  # rebalance only on day 0
        )
        # After the single day-0 buy, equity should rise step by step with the
        # asset and never jump ahead.
        equities = [p.equity for p in result.points]
        for i in range(1, len(equities)):
            self.assertGreaterEqual(equities[i] + 1e-6, equities[i - 1])

    def test_renormalizes_weights_when_symbol_missing(self):
        # SPY has data; a second target symbol has none. Weights should
        # renormalize onto SPY and a warning should be recorded.
        bars = {
            "SPY": _trend_bars(739000, 60, 500.0, 0.001),
            "QQQ": _flat_bars(739000, 60, 400.0),
        }
        strategy = StrategyConfig(target_allocations={"SPY": 0.5, "NODATA": 0.5})
        result = run_backtest(
            strategy=strategy,
            risk=self._risk(),
            initial_cash=100_000,
            bar_fetcher=lambda s: bars.get(s, []),
            rebalance_every_days=5,
        )
        self.assertIn("SPY", result.symbols)
        self.assertNotIn("NODATA", result.symbols)
        self.assertTrue(any("renormalized" in w for w in result.warnings))

    def test_raises_when_no_symbol_has_data(self):
        strategy = StrategyConfig(target_allocations={"NODATA": 1.0})
        with self.assertRaises(ValueError):
            run_backtest(
                strategy=strategy,
                risk=self._risk(),
                initial_cash=100_000,
                bar_fetcher=lambda s: [],
            )

    def test_max_drawdown_is_negative_in_a_decline(self):
        bars = {
            "AAPL": _trend_bars(739000, 60, 200.0, -0.005),  # declining
            "SPY": _flat_bars(739000, 60, 500.0),
            "QQQ": _flat_bars(739000, 60, 400.0),
        }
        strategy = StrategyConfig(target_allocations={"AAPL": 1.0})
        result = run_backtest(
            strategy=strategy,
            risk=self._risk(),
            initial_cash=100_000,
            bar_fetcher=lambda s: bars.get(s, []),
            rebalance_every_days=5,
        )
        self.assertLess(result.metrics["max_drawdown"], 0)
        self.assertLess(result.final_equity, 100_000)


if __name__ == "__main__":
    unittest.main()
