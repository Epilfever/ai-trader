import subprocess
import unittest

from tradebot.ai_provider import OpenCodeProvider
from tradebot.ai_strategy import _default_exit_levels, build_ai_orders
from tradebot.brokers.alpaca import AlpacaBroker, _should_attach_protection
from tradebot.config import (
    AIBehaviorConfig,
    AlpacaConfig,
    OptionsConfig,
    PermissionsConfig,
    RiskConfig,
    StrategyConfig,
)
from tradebot.models import Account, AssetClass, OrderIntent, OrderType, Position, Quote, Side


class ProtectionGateTests(unittest.TestCase):
    def _buy(self, **kw) -> OrderIntent:
        base = dict(
            symbol="NVDA",
            side=Side.BUY,
            notional=1230.0,
            qty=10,
            order_type=OrderType.LIMIT,
            limit_price=123.0,
            asset_class=AssetClass.EQUITY,
            stop_price=115.0,
        )
        base.update(kw)
        return OrderIntent(**base)

    def test_equity_buy_with_stop_below_entry_is_protected(self):
        self.assertTrue(_should_attach_protection(self._buy()))

    def test_no_stop_is_not_protected(self):
        self.assertFalse(_should_attach_protection(self._buy(stop_price=None)))

    def test_stop_at_or_above_entry_is_rejected(self):
        self.assertFalse(_should_attach_protection(self._buy(stop_price=130.0)))

    def test_fractional_qty_is_not_protected(self):
        self.assertFalse(_should_attach_protection(self._buy(qty=10.5)))

    def test_sell_is_not_protected(self):
        self.assertFalse(_should_attach_protection(self._buy(side=Side.SELL)))

    def test_option_is_not_protected(self):
        self.assertFalse(
            _should_attach_protection(
                self._buy(asset_class=AssetClass.OPTION, symbol="NVDA260619C00130000")
            )
        )


class AlpacaBracketPayloadTests(unittest.TestCase):
    def _broker_capturing_payload(self):
        captured = {}

        broker = AlpacaBroker(AlpacaConfig(paper=True, api_key="k", secret_key="s"))

        def fake_request(method, url, payload=None):
            captured["method"] = method
            captured["url"] = url
            captured["payload"] = payload
            return {"id": "ALP-1", "status": "accepted"}

        broker._request = fake_request  # type: ignore[method-assign]
        return broker, captured

    def test_bracket_payload_when_stop_and_target(self):
        broker, captured = self._broker_capturing_payload()
        broker.submit_order(
            OrderIntent(
                symbol="NVDA",
                side=Side.BUY,
                notional=1230.0,
                qty=10,
                order_type=OrderType.LIMIT,
                limit_price=123.0,
                stop_price=115.0,
                take_profit_price=140.0,
            )
        )
        payload = captured["payload"]
        self.assertEqual(payload["order_class"], "bracket")
        self.assertEqual(payload["qty"], "10")
        self.assertNotIn("notional", payload)
        self.assertEqual(payload["time_in_force"], "gtc")
        self.assertEqual(payload["stop_loss"], {"stop_price": "115.0"})
        self.assertEqual(payload["take_profit"], {"limit_price": "140.0"})

    def test_oto_payload_when_only_stop(self):
        broker, captured = self._broker_capturing_payload()
        broker.submit_order(
            OrderIntent(
                symbol="NVDA",
                side=Side.BUY,
                notional=1230.0,
                qty=10,
                order_type=OrderType.LIMIT,
                limit_price=123.0,
                stop_price=115.0,
            )
        )
        payload = captured["payload"]
        self.assertEqual(payload["order_class"], "oto")
        self.assertEqual(payload["stop_loss"], {"stop_price": "115.0"})
        self.assertNotIn("take_profit", payload)

    def test_plain_order_when_no_protection(self):
        broker, captured = self._broker_capturing_payload()
        broker.submit_order(
            OrderIntent(
                symbol="NVDA",
                side=Side.BUY,
                notional=1230.0,
                qty=10,
                order_type=OrderType.LIMIT,
                limit_price=123.0,
            )
        )
        payload = captured["payload"]
        self.assertNotIn("order_class", payload)
        self.assertEqual(payload["time_in_force"], "day")


class DefaultExitLevelTests(unittest.TestCase):
    def test_atr_stop_and_r_target(self):
        risk = RiskConfig(stop_atr_multiple=2.0, target_r_multiple=3.0)
        stop, target = _default_exit_levels(
            entry_price=100.0, atr_pct=0.02, risk=risk, existing_take_profit=None
        )
        # stop = 100 - 2.0 * 0.02 * 100 = 96
        self.assertEqual(stop, 96.0)
        # risk/share = 4 -> target = 100 + 3*4 = 112
        self.assertEqual(target, 112.0)

    def test_missing_atr_yields_no_stop(self):
        risk = RiskConfig()
        stop, target = _default_exit_levels(
            entry_price=100.0, atr_pct=None, risk=risk, existing_take_profit=None
        )
        self.assertIsNone(stop)


class AIStopIntegrationTests(unittest.TestCase):
    def _provider(self, trades):
        import json

        decision = {
            "thesis": "buy NVDA",
            "confidence": 0.6,
            "recommended_action": "trade",
            "trades": trades,
        }

        def runner(cmd, stdin, timeout):
            return subprocess.CompletedProcess(cmd, 0, json.dumps(decision), "")

        provider = OpenCodeProvider(model="m", command_runner=runner)
        provider.readiness_errors = lambda: []
        return provider

    def _build(self, trades, market_context=None):
        return build_ai_orders(
            account=Account(cash=100_000, equity=100_000, buying_power=100_000),
            positions=[],
            quotes={"NVDA": Quote("NVDA", 122.9, 123.1)},
            strategy=StrategyConfig(target_allocations={"SPY": 1.0}, allowed_symbols=("NVDA", "SPY")),
            risk=RiskConfig(stop_atr_multiple=2.5, target_r_multiple=3.0),
            permissions=PermissionsConfig(),
            options=OptionsConfig(),
            ai_behavior=AIBehaviorConfig(),
            provider=self._provider(trades),
            option_contracts=[],
            market_context=market_context or {},
            critic_enabled=False,
        )

    def test_model_supplied_stop_is_used(self):
        orders, _ = self._build(
            [
                {
                    "asset_class": "equity",
                    "symbol": "NVDA",
                    "side": "buy",
                    "notional": 5000,
                    "limit_price": 123.0,
                    "stop_price": 110.0,
                    "take_profit_price": 150.0,
                }
            ]
        )
        self.assertEqual(orders[0].stop_price, 110.0)
        self.assertEqual(orders[0].take_profit_price, 150.0)

    def test_atr_default_stop_when_model_omits(self):
        orders, _ = self._build(
            [
                {
                    "asset_class": "equity",
                    "symbol": "NVDA",
                    "side": "buy",
                    "notional": 5000,
                    "limit_price": 100.0,
                }
            ],
            market_context={
                "candidate_rankings": {
                    "candidates": [{"symbol": "NVDA", "atr_pct": 0.02}]
                }
            },
        )
        # 100 - 2.5 * 0.02 * 100 = 95
        self.assertEqual(orders[0].stop_price, 95.0)
        self.assertIsNotNone(orders[0].take_profit_price)

    def test_no_stop_without_atr_or_model_value(self):
        orders, _ = self._build(
            [
                {
                    "asset_class": "equity",
                    "symbol": "NVDA",
                    "side": "buy",
                    "notional": 5000,
                    "limit_price": 100.0,
                }
            ]
        )
        self.assertIsNone(orders[0].stop_price)


if __name__ == "__main__":
    unittest.main()
