import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from tradebot.brokers.simulated import SimulatedBroker
from tradebot.config import SimulatedConfig
from tradebot.engine import reconcile_orders
from tradebot.models import (
    Account,
    AssetClass,
    CycleReport,
    OrderFill,
    OrderIntent,
    OrderResult,
    OrderType,
    Side,
)
from tradebot.persistence import TradebotStore


def _config_with_db(tmp: str) -> object:
    """Minimal stand-in carrying just the attrs reconcile_orders reads."""

    class _Cfg:
        database_path = Path(tmp) / "tradebot.sqlite3"

    return _Cfg()


class OrderFillModelTests(unittest.TestCase):
    def test_filled_notional_equity_and_option_multiplier(self):
        equity = OrderFill(
            broker_order_id="x",
            symbol="SPY",
            side=Side.BUY,
            status="filled",
            filled_qty=10,
            filled_avg_price=500.0,
        )
        self.assertEqual(equity.filled_notional, 5000.0)
        self.assertTrue(equity.is_terminal)

        option = OrderFill(
            broker_order_id="y",
            symbol="SPY260619C00550000",
            side=Side.BUY,
            status="partially_filled",
            filled_qty=2,
            filled_avg_price=3.5,
            asset_class=AssetClass.OPTION,
        )
        self.assertEqual(option.filled_notional, 700.0)  # 2 * 3.5 * 100
        self.assertFalse(option.is_terminal)

    def test_missing_fill_price_yields_no_notional(self):
        fill = OrderFill(
            broker_order_id="z", symbol="SPY", side=Side.BUY, status="new"
        )
        self.assertIsNone(fill.filled_notional)


class PersistenceReconcileTests(unittest.TestCase):
    def _submitted_report(self) -> CycleReport:
        intent = OrderIntent(
            symbol="QQQ",
            side=Side.BUY,
            notional=4400.0,
            qty=10,
            order_type=OrderType.LIMIT,
            limit_price=440.0,
        )
        result = OrderResult(
            accepted=True,
            symbol="QQQ",
            side=Side.BUY,
            requested_notional=4400.0,
            broker_order_id="ALP-123",
            status="accepted",
            message="Submitted to Alpaca",
        )
        return CycleReport(
            broker="alpaca",
            mode="execute",
            generated_at=datetime(2026, 1, 2, tzinfo=UTC),
            account=Account(cash=10_000, equity=100_000, buying_power=10_000),
            orders=[result],
            rejected=[],
            proposed=[intent],
            strategy="ai",
        )

    def test_submitted_order_becomes_pending_then_reconciles(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "tradebot.sqlite3")
            store.record_cycle(self._submitted_report())

            pending = store.pending_order_ids("alpaca")
            self.assertEqual(pending, ["ALP-123"])

            summary = store.apply_order_fills(
                "alpaca",
                {
                    "ALP-123": OrderFill(
                        broker_order_id="ALP-123",
                        symbol="QQQ",
                        side=Side.BUY,
                        status="filled",
                        filled_qty=10,
                        filled_avg_price=439.55,
                        requested_qty=10,
                    )
                },
            )
            self.assertEqual(summary["reconciled"], 1)
            self.assertEqual(summary["newly_terminal"], ["ALP-123"])

            # Terminal orders drop out of the pending set.
            self.assertEqual(store.pending_order_ids("alpaca"), [])

            fills = store.order_fills("alpaca")
            self.assertEqual(len(fills), 1)
            self.assertEqual(fills[0]["status"], "filled")
            self.assertEqual(fills[0]["filled_avg_price"], 439.55)
            self.assertEqual(fills[0]["filled_notional"], 4395.5)
            self.assertEqual(fills[0]["terminal"], 1)

    def test_partial_fill_stays_pending_until_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "tradebot.sqlite3")
            store.record_cycle(self._submitted_report())

            store.apply_order_fills(
                "alpaca",
                {
                    "ALP-123": OrderFill(
                        broker_order_id="ALP-123",
                        symbol="QQQ",
                        side=Side.BUY,
                        status="partially_filled",
                        filled_qty=4,
                        filled_avg_price=439.0,
                        requested_qty=10,
                    )
                },
            )
            # Not terminal yet -> still a reconcile candidate next pass.
            self.assertEqual(store.pending_order_ids("alpaca"), ["ALP-123"])

            summary = store.apply_order_fills(
                "alpaca",
                {
                    "ALP-123": OrderFill(
                        broker_order_id="ALP-123",
                        symbol="QQQ",
                        side=Side.BUY,
                        status="filled",
                        filled_qty=10,
                        filled_avg_price=439.2,
                        requested_qty=10,
                    )
                },
            )
            self.assertEqual(summary["newly_terminal"], ["ALP-123"])
            self.assertEqual(store.pending_order_ids("alpaca"), [])


class SimulatedBrokerReconcileTests(unittest.TestCase):
    def test_get_order_fills_returns_recorded_fill(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "tradebot.sqlite3")
            broker = SimulatedBroker(SimulatedConfig(initial_cash=100_000), store=store)
            result = broker.submit_order(
                OrderIntent(
                    symbol="SPY",
                    side=Side.BUY,
                    notional=5200.0,
                    qty=10,
                    order_type=OrderType.LIMIT,
                    limit_price=520.0,
                )
            )
            fills = broker.get_order_fills([result.broker_order_id])
            self.assertIn(result.broker_order_id, fills)
            fill = fills[result.broker_order_id]
            self.assertEqual(fill.status, "filled")
            self.assertEqual(fill.filled_qty, 10)
            self.assertEqual(fill.filled_avg_price, 520.0)
            self.assertTrue(fill.is_terminal)

    def test_unknown_order_id_is_omitted(self):
        broker = SimulatedBroker(SimulatedConfig())
        self.assertEqual(broker.get_order_fills(["SIM-999"]), {})


class EngineReconcileTests(unittest.TestCase):
    def test_reconcile_orders_end_to_end_simulated(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = _config_with_db(tmp)
            store = TradebotStore(config.database_path)
            broker = SimulatedBroker(SimulatedConfig(initial_cash=100_000), store=store)
            result = broker.submit_order(
                OrderIntent(
                    symbol="QQQ",
                    side=Side.BUY,
                    notional=4400.0,
                    qty=10,
                    order_type=OrderType.LIMIT,
                    limit_price=440.0,
                )
            )
            # Seed the pending row the way record_cycle would.
            report = CycleReport(
                broker="simulated",
                mode="execute",
                generated_at=datetime(2026, 1, 2, tzinfo=UTC),
                account=broker.get_account(),
                orders=[result],
                rejected=[],
                proposed=[
                    OrderIntent(
                        symbol="QQQ",
                        side=Side.BUY,
                        notional=4400.0,
                        qty=10,
                        order_type=OrderType.LIMIT,
                        limit_price=440.0,
                    )
                ],
                strategy="rebalance",
            )
            store.record_cycle(report)

            out = reconcile_orders(broker, config)
            self.assertEqual(out["pending"], 1)
            self.assertEqual(out["reconciled"], 1)
            self.assertEqual(len(out["fills"]), 1)
            self.assertEqual(out["fills"][0]["status"], "filled")

            # Idempotent: terminal fill not re-polled.
            again = reconcile_orders(broker, config)
            self.assertEqual(again["pending"], 0)


if __name__ == "__main__":
    unittest.main()
