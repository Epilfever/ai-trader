from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tradebot.autonomy import SchedulerState, SmartAutoScheduler
from tradebot.config import (
    AIBehaviorConfig,
    AlpacaConfig,
    AppConfig,
    AutonomousConfig,
    LiveTradingConfig,
    MarketContextConfig,
    OpenCodeConfig,
    OptionsConfig,
    PermissionsConfig,
    RiskConfig,
    SimulatedConfig,
    StrategyConfig,
)
from tradebot.models import Account, CycleReport
from tradebot.persistence import TradebotStore


class FakeBroker:
    name = "fake"

    def __init__(self, context):
        self.context = context

    def get_market_context(self, symbols):
        return self.context


class SmartAutoSchedulerTests(unittest.TestCase):
    def test_market_closed_skips(self):
        decision = self.decide("2026-05-18T20:15:00+00:00", clock_open=False)

        self.assertEqual(decision.decision, "skip")
        self.assertEqual(decision.window, "market_closed")

    def test_pre_open_skips(self):
        decision = self.decide("2026-05-18T13:00:00+00:00", clock_open=False)

        self.assertEqual(decision.decision, "skip")
        self.assertEqual(decision.window, "pre_open")

    def test_opening_delay_skips_first_ten_minutes(self):
        decision = self.decide("2026-05-18T13:35:00+00:00")

        self.assertEqual(decision.decision, "skip")
        self.assertEqual(decision.window, "opening_delay")

    def test_morning_first_cycle_runs(self):
        decision = self.decide("2026-05-18T13:45:00+00:00")

        self.assertEqual(decision.decision, "run")
        self.assertEqual(decision.window, "morning")
        self.assertGreaterEqual(decision.trigger_score, 100)

    def test_midday_throttles_after_recent_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "db.sqlite3")
            config = self.config(Path(tmp))
            self.record_cycle(store, datetime(2026, 5, 18, 16, 0, tzinfo=UTC))

            decision = SmartAutoScheduler(
                config=config,
                broker=FakeBroker(self.context("2026-05-18T16:10:00+00:00")),
                store=store,
                now=datetime(2026, 5, 18, 16, 10, tzinfo=UTC),
            ).decide()

        self.assertEqual(decision.decision, "sleep")
        self.assertEqual(decision.window, "midday")

    def test_closing_cutoff_skips_new_risk(self):
        decision = self.decide("2026-05-18T19:50:00+00:00")

        self.assertEqual(decision.decision, "skip")
        self.assertEqual(decision.window, "closing_cutoff")

    def test_error_cooldown_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = datetime(2026, 5, 18, 14, 30, tzinfo=UTC)
            decision = SmartAutoScheduler(
                config=self.config(Path(tmp)),
                broker=FakeBroker(self.context(now.isoformat())),
                store=TradebotStore(Path(tmp) / "db.sqlite3"),
                state=SchedulerState(last_error_at=now - timedelta(minutes=3)),
                now=now,
            ).decide()

        self.assertEqual(decision.decision, "skip")
        self.assertTrue(decision.cooldowns["error"])

    def test_max_cycle_spacing_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "db.sqlite3")
            config = self.config(Path(tmp))
            self.record_cycle(store, datetime(2026, 5, 18, 13, 45, tzinfo=UTC))

            decision = SmartAutoScheduler(
                config=config,
                broker=FakeBroker(self.context("2026-05-18T14:40:00+00:00")),
                store=store,
                now=datetime(2026, 5, 18, 14, 40, tzinfo=UTC),
            ).decide()

        self.assertEqual(decision.decision, "run")
        self.assertIn("maximum", decision.reason)

    def test_adaptive_trigger_runs_on_intraday_move(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TradebotStore(Path(tmp) / "db.sqlite3")
            config = self.config(Path(tmp))
            self.record_cycle(store, datetime(2026, 5, 18, 14, 0, tzinfo=UTC))
            context = self.context("2026-05-18T14:10:00+00:00")
            context["intraday"]["SPY"]["bars"] = [
                {"open": 500, "close": 500, "volume": 1000},
                {"open": 500, "close": 506, "volume": 1000},
            ]
            context["snapshots"]["SPY"]["day_change_pct"] = 0.02

            decision = SmartAutoScheduler(
                config=config,
                broker=FakeBroker(context),
                store=store,
                now=datetime(2026, 5, 18, 14, 10, tzinfo=UTC),
            ).decide()

        self.assertEqual(decision.decision, "run")
        self.assertGreaterEqual(decision.trigger_score, 50)

    def decide(self, now_iso: str, *, clock_open: bool = True):
        with tempfile.TemporaryDirectory() as tmp:
            now = datetime.fromisoformat(now_iso)
            return SmartAutoScheduler(
                config=self.config(Path(tmp)),
                broker=FakeBroker(self.context(now_iso, clock_open=clock_open)),
                store=TradebotStore(Path(tmp) / "db.sqlite3"),
                now=now,
            ).decide()

    def context(self, timestamp: str, *, clock_open: bool = True):
        return {
            "clock": {"timestamp": timestamp, "is_open": clock_open},
            "snapshots": {
                "SPY": {
                    "latest_trade_price": 500,
                    "latest_quote_bid": 499.5,
                    "latest_quote_ask": 500.5,
                    "day_change_pct": 0,
                }
            },
            "intraday": {
                "SPY": {
                    "bars": [
                        {"open": 500, "close": 500, "volume": 1000},
                    ]
                }
            },
            "trades": {},
        }

    def config(self, root: Path) -> AppConfig:
        return AppConfig(
            risk=RiskConfig(max_order_notional=50_000, cash_reserve_pct=0),
            permissions=PermissionsConfig(),
            live_trading=LiveTradingConfig(),
            options=OptionsConfig(),
            ai_behavior=AIBehaviorConfig(),
            strategy=StrategyConfig(target_allocations={"SPY": 0.5}),
            alpaca=AlpacaConfig(),
            opencode=OpenCodeConfig(),
            simulated=SimulatedConfig(prices={"SPY": 500}),
            report_dir=root / "reports",
            database_path=root / "db.sqlite3",
            ai_behavior_path=root / "behavior.json",
            market_context=MarketContextConfig(),
            autonomous=AutonomousConfig(),
        )

    def record_cycle(self, store: TradebotStore, generated_at: datetime, *, rejected=None):
        store.record_cycle(
            CycleReport(
                broker="fake",
                mode="execute",
                generated_at=generated_at,
                account=Account(cash=100000, equity=100000, buying_power=100000),
                orders=[],
                rejected=rejected or [],
                proposed=[],
            )
        )


if __name__ == "__main__":
    unittest.main()
