import unittest

from tradebot.config import OptionsConfig, PermissionsConfig, RiskConfig, StrategyConfig
from tradebot.models import Account, AssetClass, OrderIntent, Position, Quote, Side
from tradebot.risk import validate_orders
from tradebot.strategy import build_rebalance_orders


class StrategyAndRiskTests(unittest.TestCase):
    def test_rebalance_generates_buy_for_underweight_symbol(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        positions = [Position(symbol="SPY", qty=10, market_value=5_000)]
        quotes = {"SPY": Quote(symbol="SPY", bid=499, ask=501, last=500)}
        strategy = StrategyConfig(target_allocations={"SPY": 0.5}, rebalance_threshold_pct=0.01)
        risk = RiskConfig(max_order_notional=100_000, max_position_pct=0.60, cash_reserve_pct=0.10)

        orders = build_rebalance_orders(account, positions, quotes, strategy, risk)

        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0].side, Side.BUY)
        self.assertAlmostEqual(orders[0].notional, 40_000)

    def test_strategy_allowed_symbols_can_be_broader_than_rebalance_targets(self):
        strategy = StrategyConfig(
            target_allocations={"SPY": 0.5},
            allowed_symbols=("AAPL", "MSFT", "SPY"),
            rebalance_threshold_pct=0.01,
        )

        self.assertEqual(strategy.tradable_symbols, ("AAPL", "MSFT", "SPY"))

    def test_risk_rejects_order_above_max_notional(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        positions = []
        quotes = {"SPY": Quote(symbol="SPY", bid=499, ask=501, last=500)}
        strategy = StrategyConfig(target_allocations={"SPY": 0.5}, rebalance_threshold_pct=0.01)
        risk = RiskConfig(max_order_notional=1_000, max_position_pct=0.60, cash_reserve_pct=0.10)

        orders = build_rebalance_orders(account, positions, quotes, strategy, risk)
        accepted, rejected = validate_orders(orders, account, positions, quotes, risk)

        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("max_order_notional", rejected[0].reason)

    def test_risk_sizes_quantity_after_acceptance(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        positions = []
        quotes = {"SPY": Quote(symbol="SPY", bid=499, ask=501, last=500)}
        strategy = StrategyConfig(target_allocations={"SPY": 0.1}, rebalance_threshold_pct=0.01)
        risk = RiskConfig(max_order_notional=20_000, max_position_pct=0.20, cash_reserve_pct=0.10)

        orders = build_rebalance_orders(account, positions, quotes, strategy, risk)
        accepted, rejected = validate_orders(orders, account, positions, quotes, risk)

        self.assertEqual(rejected, [])
        self.assertEqual(len(accepted), 1)
        self.assertIsNotNone(accepted[0].qty)
        self.assertGreater(accepted[0].qty, 0)

    def test_permissions_reject_disabled_options(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        order = OrderIntent(
            symbol="SPY260619C00550000",
            side=Side.BUY,
            notional=500,
            qty=1,
            limit_price=5,
            asset_class=AssetClass.OPTION,
            underlying_symbol="SPY",
        )

        accepted, rejected = validate_orders(
            [order],
            account,
            [],
            {},
            RiskConfig(max_order_notional=10_000),
            permissions=PermissionsConfig(allow_options=False),
            options=OptionsConfig(),
        )

        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("Options are disabled", rejected[0].reason)

    def test_option_buys_respect_cash_reserve(self):
        account = Account(cash=1_000, equity=10_000, buying_power=1_000)
        order = OrderIntent(
            symbol="SPY260619C00550000",
            side=Side.BUY,
            notional=500,
            qty=1,
            limit_price=5,
            asset_class=AssetClass.OPTION,
            underlying_symbol="SPY",
        )

        accepted, rejected = validate_orders(
            [order],
            account,
            [],
            {},
            RiskConfig(max_order_notional=10_000, cash_reserve_pct=0.10),
            permissions=PermissionsConfig(),
            options=OptionsConfig(),
        )

        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("cash reserve", rejected[0].reason)

    def test_option_analytics_rejects_bad_contracts_and_preserves_ai_metadata(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        order = OrderIntent(
            symbol="SPY260619C00550000",
            side=Side.BUY,
            notional=500,
            qty=1,
            limit_price=5,
            asset_class=AssetClass.OPTION,
            underlying_symbol="SPY",
            invalidation_trigger="SPY below 500",
            expected_horizon_days=10,
        )

        accepted, rejected = validate_orders(
            [order],
            account,
            [],
            {},
            RiskConfig(max_order_notional=10_000),
            permissions=PermissionsConfig(),
            options=OptionsConfig(),
            portfolio_state={
                "option_analytics": {
                    "SPY": {
                        "contracts": [
                            {
                                "symbol": "SPY260619C00550000",
                                "liquidity_score": 0.10,
                                "theta_pct_of_premium_per_day": -0.02,
                                "model_edge_pct": 0.1,
                                "scenario": {"prob_expire_worthless": 0.2},
                            }
                        ]
                    }
                }
            },
        )

        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("liquidity_score", rejected[0].reason)

        accepted, rejected = validate_orders(
            [order],
            account,
            [],
            {},
            RiskConfig(max_order_notional=10_000),
            permissions=PermissionsConfig(),
            options=OptionsConfig(),
            portfolio_state={
                "option_analytics": {
                    "SPY": {
                        "contracts": [
                            {
                                "symbol": "SPY260619C00550000",
                                "liquidity_score": 0.75,
                                "theta_pct_of_premium_per_day": -0.02,
                                "model_edge_pct": 0.1,
                                "scenario": {"prob_expire_worthless": 0.2},
                            }
                        ]
                    }
                }
            },
        )

        self.assertEqual(rejected, [])
        self.assertEqual(accepted[0].invalidation_trigger, "SPY below 500")
        self.assertEqual(accepted[0].expected_horizon_days, 10)

    def test_permissions_reject_naked_option_sells_when_disabled(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        order = OrderIntent(
            symbol="SPY260619C00550000",
            side=Side.SELL,
            notional=500,
            qty=1,
            limit_price=5,
            asset_class=AssetClass.OPTION,
            option_strategy="naked_short_call",
            underlying_symbol="SPY",
        )

        accepted, rejected = validate_orders(
            [order],
            account,
            [],
            {},
            RiskConfig(max_order_notional=10_000),
            permissions=PermissionsConfig(allow_naked_options=False),
            options=OptionsConfig(),
        )

        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("Naked option sells", rejected[0].reason)

    def test_risk_rejects_orders_after_cycle_cap(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        orders = [
            OrderIntent(symbol="SPY", side=Side.BUY, notional=1_000),
            OrderIntent(symbol="QQQ", side=Side.BUY, notional=1_000),
        ]
        quotes = {
            "SPY": Quote(symbol="SPY", bid=499, ask=501, last=500),
            "QQQ": Quote(symbol="QQQ", bid=399, ask=401, last=400),
        }

        accepted, rejected = validate_orders(
            orders,
            account,
            [],
            quotes,
            RiskConfig(max_order_notional=10_000, max_orders_per_cycle=1),
        )

        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 1)
        self.assertIn("max_orders_per_cycle", rejected[0].reason)

    def test_risk_rejects_orders_after_cycle_notional_cap(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        orders = [
            OrderIntent(symbol="SPY", side=Side.BUY, notional=1_000),
            OrderIntent(symbol="QQQ", side=Side.BUY, notional=1_000),
        ]
        quotes = {
            "SPY": Quote(symbol="SPY", bid=499, ask=501, last=500),
            "QQQ": Quote(symbol="QQQ", bid=399, ask=401, last=400),
        }

        accepted, rejected = validate_orders(
            orders,
            account,
            [],
            quotes,
            RiskConfig(max_order_notional=10_000, max_cycle_notional=1_500),
        )

        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 1)
        self.assertIn("max_cycle_notional", rejected[0].reason)

    def test_option_parsing_fallback_using_occ_symbol(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        # Sell SPY Call contract, but omit option_strategy metadata
        order = OrderIntent(
            symbol="SPY260619C00550000",
            side=Side.SELL,
            notional=500,
            qty=1,
            limit_price=5,
            asset_class=AssetClass.OPTION,
            underlying_symbol="SPY",
        )
        
        # Test short calls disabled
        accepted, rejected = validate_orders(
            [order],
            account,
            [Position(symbol="SPY260619C00550000", qty=1, avg_entry_price=5, market_value=500)],  # covered
            {},
            RiskConfig(max_order_notional=10_000),
            permissions=PermissionsConfig(),
            options=OptionsConfig(allow_short_calls=False),
        )
        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("Short calls are disabled", rejected[0].reason)

    def test_risk_rejects_order_exceeding_max_portfolio_beta(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        orders = [OrderIntent(symbol="TQQQ", side=Side.BUY, notional=90_000)]
        quotes = {"TQQQ": Quote(symbol="TQQQ", bid=99, ask=101, last=100)}
        
        accepted, rejected = validate_orders(
            orders,
            account,
            [],
            quotes,
            RiskConfig(max_order_notional=100_000, max_portfolio_beta=1.0, max_position_pct=1.0, cash_reserve_pct=0.0, max_single_name_pct=1.0, max_sector_pct=1.0),
        )
        # TQQQ has beta proxy 1.25. $90k buy in $100k equity = 0.9 weight * 1.25 = 1.125 beta.
        # This exceeds 1.0 limit.
        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("max_portfolio_beta", rejected[0].reason)

    def test_risk_rejects_order_exceeding_max_portfolio_var(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        orders = [OrderIntent(symbol="SPY", side=Side.BUY, notional=95_000)]
        quotes = {"SPY": Quote(symbol="SPY", bid=499, ask=501, last=500)}
        
        accepted, rejected = validate_orders(
            orders,
            account,
            [],
            quotes,
            # VaR limit is 2.5%. Proposed VaR is 0.95 gross * 0.02 * 1.65 = 3.135%.
            RiskConfig(max_order_notional=100_000, max_portfolio_var_pct=0.025, max_position_pct=1.0, cash_reserve_pct=0.0, max_single_name_pct=1.0, max_sector_pct=1.0),
        )
        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("max_portfolio_var_pct", rejected[0].reason)

    def test_risk_rejects_order_exceeding_max_stress_loss(self):
        account = Account(cash=100_000, equity=100_000, buying_power=100_000)
        orders = [OrderIntent(symbol="SPY", side=Side.BUY, notional=90_000)]
        quotes = {"SPY": Quote(symbol="SPY", bid=499, ask=501, last=500)}
        
        accepted, rejected = validate_orders(
            orders,
            account,
            [],
            quotes,
            # SPY beta proxy is 1.0. Proposed stress loss is 0.9 weight * 1.0 * 0.05 = 4.5%.
            # Stress limit is 4%.
            RiskConfig(max_order_notional=100_000, max_stress_loss_pct=0.04, max_position_pct=1.0, cash_reserve_pct=0.0, max_single_name_pct=1.0, max_sector_pct=1.0),
        )
        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("max_stress_loss_pct", rejected[0].reason)


if __name__ == "__main__":
    unittest.main()
