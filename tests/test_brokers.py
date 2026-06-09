import unittest
import subprocess
from tradebot.brokers.simulated import SimulatedBroker
from tradebot.config import SimulatedConfig
from tradebot.models import OrderIntent, AssetClass, Side, OrderType
from tradebot.ai_provider import OpenCodeProvider


class SimulatedBrokerTests(unittest.TestCase):
    def test_option_sell_credits_notional_and_creates_negative_position(self):
        config = SimulatedConfig(initial_cash=10000.0)
        broker = SimulatedBroker(config)
        
        # Propose selling 2 contracts of SPY Option at $3.50 (notional = $700)
        intent = OrderIntent(
            symbol="SPY260619C00550000",
            side=Side.SELL,
            qty=2,
            limit_price=3.5,
            asset_class=AssetClass.OPTION,
            order_type=OrderType.LIMIT,
            notional=700,
        )
        
        result = broker.submit_order(intent)
        self.assertTrue(result.accepted)
        self.assertEqual(result.status, "filled")
        
        # Cash should increase by $700 (2 * 3.5 * 100)
        self.assertEqual(broker.cash, 10700.0)
        
        # Position should go negative (-2)
        positions = broker.list_positions()
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0].symbol, "SPY260619C00550000")
        self.assertEqual(positions[0].qty, -2.0)

    def _buy(self, broker, symbol, qty, price):
        broker.submit_order(
            OrderIntent(
                symbol=symbol, side=Side.BUY, notional=qty * price, qty=qty,
                order_type=OrderType.LIMIT, limit_price=price, asset_class=AssetClass.EQUITY,
            )
        )

    def _sell(self, broker, symbol, qty, price):
        broker.submit_order(
            OrderIntent(
                symbol=symbol, side=Side.SELL, notional=qty * price, qty=qty,
                order_type=OrderType.LIMIT, limit_price=price, asset_class=AssetClass.EQUITY,
            )
        )

    def _position(self, broker, symbol):
        return next((p for p in broker.list_positions() if p.symbol == symbol), None)

    def test_cost_basis_is_volume_weighted_not_current_price(self):
        broker = SimulatedBroker(SimulatedConfig(initial_cash=100_000))
        self._buy(broker, "AAPL", 10, 150.0)
        self._buy(broker, "AAPL", 10, 170.0)
        broker.prices["AAPL"] = 165.0  # mark moves away from entries
        position = self._position(broker, "AAPL")
        self.assertEqual(position.qty, 20)
        # Volume-weighted average of 150 and 170 is 160 — NOT the 165 mark.
        self.assertAlmostEqual(position.avg_entry_price, 160.0)

    def test_cost_basis_preserved_on_partial_sell(self):
        broker = SimulatedBroker(SimulatedConfig(initial_cash=100_000))
        self._buy(broker, "AAPL", 20, 160.0)
        self._sell(broker, "AAPL", 5, 165.0)  # realize some gain
        position = self._position(broker, "AAPL")
        self.assertEqual(position.qty, 15)
        self.assertAlmostEqual(position.avg_entry_price, 160.0)

    def test_cost_basis_resets_on_flip_through_zero(self):
        broker = SimulatedBroker(SimulatedConfig(initial_cash=100_000))
        self._buy(broker, "AAPL", 10, 160.0)
        self._sell(broker, "AAPL", 15, 165.0)  # flip to net short 5
        position = self._position(broker, "AAPL")
        self.assertEqual(position.qty, -5)
        self.assertAlmostEqual(position.avg_entry_price, 165.0)

    def test_cost_basis_cleared_when_flat(self):
        broker = SimulatedBroker(SimulatedConfig(initial_cash=100_000))
        self._buy(broker, "AAPL", 10, 160.0)
        self._sell(broker, "AAPL", 10, 170.0)
        self.assertIsNone(self._position(broker, "AAPL"))
        self.assertNotIn("AAPL", broker.avg_cost)

    def test_cost_basis_persists_across_reload(self):
        import tempfile
        from pathlib import Path
        from tradebot.persistence import TradebotStore

        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "tradebot.sqlite3")
            broker = SimulatedBroker(SimulatedConfig(initial_cash=100_000), store=store)
            self._buy(broker, "AAPL", 10, 150.0)
            # Reload from persisted state.
            reloaded = SimulatedBroker(SimulatedConfig(initial_cash=100_000), store=store)
            reloaded.prices["AAPL"] = 165.0
            position = self._position(reloaded, "AAPL")
            self.assertAlmostEqual(position.avg_entry_price, 150.0)


class AIProviderFallbackTests(unittest.TestCase):
    def test_fallback_triggers_on_generic_auth_failure(self):
        seen = []
        
        def runner(cmd, stdin, timeout):
            seen.append(cmd)
            # Primary model fails with a non-budget error
            if "primary/model" in cmd[cmd.index("--model") + 1]:
                return subprocess.CompletedProcess(cmd, 1, "", "Authentication failed or token invalid")
            # Fallback model succeeds
            return subprocess.CompletedProcess(cmd, 0, '{"thesis":"Fallback successful","confidence":0.8,"trades":[]}', "")
            
        provider = OpenCodeProvider(
            model="primary/model",
            fallback_models=["fallback/model"],
            variant="medium",
            command_runner=runner,
        )
        provider.readiness_errors = lambda: []
        
        decision = provider.request_trade_decision("test prompt")
        self.assertEqual(decision.thesis, "Fallback successful")
        self.assertEqual(len(seen), 3)
        self.assertIn("primary/model", seen[0])
        self.assertIn("fallback/model", seen[2])


if __name__ == "__main__":
    unittest.main()
