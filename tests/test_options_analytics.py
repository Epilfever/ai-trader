import unittest
from datetime import date

from tradebot.models import OptionContract, Position, Quote
from tradebot.options_analytics import (
    analyze_option_contract,
    black_scholes_greeks,
    black_scholes_price,
    build_option_chain_analytics,
    implied_volatility,
    portfolio_option_exposure,
)


class OptionsAnalyticsTests(unittest.TestCase):
    def test_black_scholes_price_greeks_and_iv_round_trip(self):
        price = black_scholes_price(
            spot=100,
            strike=100,
            time_to_expiry=30 / 365,
            volatility=0.30,
            risk_free_rate=0.04,
            option_type="call",
        )
        self.assertGreater(price, 3.0)
        self.assertLess(price, 4.5)

        greeks = black_scholes_greeks(
            spot=100,
            strike=100,
            time_to_expiry=30 / 365,
            volatility=0.30,
            risk_free_rate=0.04,
            option_type="call",
        )
        self.assertGreater(greeks["delta"], 0.50)
        self.assertGreater(greeks["gamma"], 0)
        self.assertLess(greeks["theta"], 0)

        solved = implied_volatility(
            option_price=price,
            spot=100,
            strike=100,
            time_to_expiry=30 / 365,
            risk_free_rate=0.04,
            option_type="call",
        )
        self.assertAlmostEqual(solved or 0, 0.30, places=3)

    def test_contract_analysis_adds_trading_risk_fields(self):
        contract = OptionContract(
            symbol="SPY260619C00105000",
            underlying_symbol="SPY",
            option_type="call",
            expiration_date="2026-06-19",
            strike_price=105,
            bid=2.8,
            ask=3.2,
            volume=500,
            open_interest=2500,
        )
        row = analyze_option_contract(
            contract,
            Quote(symbol="SPY", bid=99.9, ask=100.1, last=100),
            as_of=date(2026, 5, 20),
            realized_vol=0.22,
        )

        self.assertEqual(row["dte"], 30)
        self.assertIn("greeks", row)
        self.assertIn("scenario", row)
        self.assertGreater(row["liquidity_score"], 0.5)
        self.assertIsNotNone(row["theoretical_price"])
        self.assertIsNotNone(row["theta_pct_of_premium_per_day"])
        self.assertIn("prob_profit", row["scenario"])

    def test_chain_analytics_surface_and_stochastic_vol_summary(self):
        contracts = [
            OptionContract(
                symbol="SPY260619C00095000",
                underlying_symbol="SPY",
                option_type="call",
                expiration_date="2026-06-19",
                strike_price=95,
                bid=7.5,
                ask=8.0,
                implied_volatility=0.28,
            ),
            OptionContract(
                symbol="SPY260619C00105000",
                underlying_symbol="SPY",
                option_type="call",
                expiration_date="2026-06-19",
                strike_price=105,
                bid=2.8,
                ask=3.2,
                implied_volatility=0.34,
            ),
            OptionContract(
                symbol="SPY260619P00095000",
                underlying_symbol="SPY",
                option_type="put",
                expiration_date="2026-06-19",
                strike_price=95,
                bid=2.0,
                ask=2.4,
                implied_volatility=0.37,
            ),
        ]
        analytics = build_option_chain_analytics(
            contracts=contracts,
            quotes={"SPY": Quote(symbol="SPY", bid=99.9, ask=100.1, last=100)},
            symbol_context={
                "SPY": {
                    "technical_indicators": {
                        "realized_vol_60d_ann_pct": 0.20,
                    }
                }
            },
            as_of=date(2026, 5, 20),
        )

        self.assertEqual(analytics["SPY"]["calibration"]["regime"], "implied_rich")
        self.assertTrue(analytics["SPY"]["stochastic_volatility"]["usable"])
        self.assertGreaterEqual(len(analytics["SPY"]["surface"]["slices"]), 2)
        self.assertEqual(len(analytics["SPY"]["contracts"]), 3)

    def test_portfolio_option_exposure_aggregates_greeks(self):
        contract = OptionContract(
            symbol="SPY260619C00105000",
            underlying_symbol="SPY",
            option_type="call",
            expiration_date="2026-06-19",
            strike_price=105,
            bid=2.8,
            ask=3.2,
            implied_volatility=0.30,
            delta=0.40,
            gamma=0.025,
            theta=-0.04,
            vega=0.10,
        )
        exposure = portfolio_option_exposure(
            positions=[Position(symbol=contract.symbol, qty=2, market_value=600, avg_entry_price=3)],
            contracts=[contract],
            quotes={"SPY": Quote(symbol="SPY", bid=99.9, ask=100.1, last=100)},
        )

        self.assertEqual(exposure["net_convexity"], "long_gamma")
        self.assertAlmostEqual(exposure["total_delta_dollars"], 8000, delta=1)
        self.assertLess(exposure["total_theta_per_day"], 0)


if __name__ == "__main__":
    unittest.main()
