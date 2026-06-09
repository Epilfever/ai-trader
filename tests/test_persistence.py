import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from tradebot.models import Account, CycleReport, Quote
from tradebot.persistence import TradebotStore


class PersistenceTests(unittest.TestCase):
    def test_records_snapshot_and_normalized_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "tradebot.sqlite3")

            store.record_snapshot(
                "simulated",
                Account(cash=100_000, equity=100_000, buying_power=100_000),
                {"SPY": Quote("SPY", 100, 100), "QQQ": Quote("QQQ", 200, 200)},
                generated_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
            store.record_snapshot(
                "simulated",
                Account(cash=90_000, equity=110_000, buying_power=90_000),
                {"SPY": Quote("SPY", 105, 105), "QQQ": Quote("QQQ", 220, 220)},
                generated_at=datetime(2026, 1, 2, tzinfo=UTC),
            )

            history = store.history()

            self.assertEqual(len(history["points"]), 2)
            self.assertEqual(history["points"][1]["portfolio_normalized"], 110)
            self.assertEqual(history["points"][1]["spy_normalized"], 105)
            self.assertEqual(history["points"][1]["qqq_normalized"], 110)

    def test_history_scopes_points_and_summary_to_broker(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "tradebot.sqlite3")

            store.record_snapshot(
                "simulated",
                Account(cash=100_000, equity=100_000, buying_power=100_000),
                {"SPY": Quote("SPY", 520, 520), "QQQ": Quote("QQQ", 440, 440)},
                generated_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
            store.record_snapshot(
                "alpaca",
                Account(cash=100_000, equity=100_000, buying_power=100_000),
                {"SPY": Quote("SPY", 730, 730), "QQQ": Quote("QQQ", 700, 700)},
                generated_at=datetime(2026, 1, 2, tzinfo=UTC),
            )
            alpaca_report = CycleReport(
                broker="alpaca",
                mode="execute",
                generated_at=datetime(2026, 1, 2, tzinfo=UTC),
                account=Account(cash=100_000, equity=100_000, buying_power=100_000),
                orders=[],
                rejected=[],
                proposed=[],
                strategy="ai",
            )
            simulated_report = CycleReport(
                broker="simulated",
                mode="dry-run",
                generated_at=datetime(2026, 1, 3, tzinfo=UTC),
                account=Account(cash=100_000, equity=100_000, buying_power=100_000),
                orders=[],
                rejected=[],
                proposed=[],
                strategy="rebalance",
            )

            store.record_cycle(alpaca_report)
            store.record_cycle(simulated_report)
            history = store.history(broker="alpaca")

            self.assertEqual(len(history["points"]), 1)
            self.assertEqual(history["points"][0]["broker"], "alpaca")
            self.assertEqual(history["points"][0]["spy_normalized"], 100)
            self.assertEqual(history["summary"]["cycles"], 1)
            self.assertEqual(store.latest_cycle(broker="alpaca")["strategy"], "ai")

    def test_records_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "tradebot.sqlite3")
            report = CycleReport(
                broker="simulated",
                mode="dry-run",
                generated_at=datetime(2026, 1, 1, tzinfo=UTC),
                account=Account(cash=100_000, equity=100_000, buying_power=100_000),
                orders=[],
                rejected=[],
                proposed=[],
                strategy="ai",
                ai_thesis="No trade.",
                ai_confidence=0.2,
            )

            store.record_cycle(report)
            latest = store.latest_cycle()

            self.assertEqual(latest["strategy"], "ai")
            self.assertEqual(latest["ai_thesis"], "No trade.")

    def test_latest_cycle_can_filter_by_strategy(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "tradebot.sqlite3")
            ai_report = CycleReport(
                broker="simulated",
                mode="dry-run",
                generated_at=datetime(2026, 1, 1, tzinfo=UTC),
                account=Account(cash=100_000, equity=100_000, buying_power=100_000),
                orders=[],
                rejected=[],
                proposed=[],
                strategy="ai",
                ai_thesis="AI context.",
            )
            rebalance_report = CycleReport(
                broker="simulated",
                mode="dry-run",
                generated_at=datetime(2026, 1, 2, tzinfo=UTC),
                account=Account(cash=100_000, equity=100_000, buying_power=100_000),
                orders=[],
                rejected=[],
                proposed=[],
                strategy="rebalance",
            )

            store.record_cycle(ai_report)
            store.record_cycle(rebalance_report)

            self.assertEqual(store.latest_cycle(broker="simulated")["strategy"], "rebalance")
            latest_ai = store.latest_cycle(broker="simulated", strategy="ai")
            self.assertIsNotNone(latest_ai)
            self.assertEqual(latest_ai["ai_thesis"], "AI context.")


if __name__ == "__main__":
    unittest.main()
