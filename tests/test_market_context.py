import unittest

from tradebot.ai_provider import AITradeDecision
from tradebot.ai_strategy import build_ai_orders
from tradebot.brokers.simulated import SimulatedBroker
from tradebot.config import (
    AIBehaviorConfig,
    MarketContextConfig,
    OptionsConfig,
    PermissionsConfig,
    RiskConfig,
    SimulatedConfig,
    StrategyConfig,
)
from tradebot.market_context import collect_market_context
from tradebot.models import Account, OptionContract, Position, Quote


YAHOO_CHART = {
    "chart": {
        "result": [
            {
                "indicators": {
                    "quote": [
                        {
                            "close": [100, 102, 101, 105, 110],
                            "volume": [10, 20, 30, 40, 50],
                        }
                    ]
                }
            }
        ]
    }
}

RSS = """<?xml version="1.0"?>
<rss><channel>
  <item>
    <title>SPY rallies as breadth improves</title>
    <link>https://example.test/spy-rally</link>
    <pubDate>Sat, 16 May 2026 10:00:00 GMT</pubDate>
    <description>Risk appetite improves across major indexes.</description>
  </item>
</channel></rss>
"""

STOOQ = """Symbol,Date,Time,Open,High,Low,Close,Volume
SPY.US,2026-05-15,22:00:08,100,111,99,110,123456
"""


class MarketContextTests(unittest.TestCase):
    def test_collects_public_and_broker_context_without_blocking_prompt(self):
        def request_json(url, timeout):
            if "company_tickers" in url:
                return {"0": {"ticker": "SPY", "cik_str": 12345, "title": "SPDR S&P 500 ETF TRUST"}}
            if "submissions" in url:
                return {
                    "filings": {
                        "recent": {
                            "form": ["8-K"],
                            "filingDate": ["2026-05-15"],
                            "accessionNumber": ["000123-26-000001"],
                            "primaryDocument": ["spy.htm"],
                        }
                    }
                }
            self.assertIn("finance.yahoo.com", url)
            return YAHOO_CHART

        def request_text(url, timeout):
            if "stooq.com" in url:
                return STOOQ
            return RSS

        broker = SimulatedBroker(SimulatedConfig(prices={"SPY": 110}))
        quotes = {"SPY": Quote(symbol="SPY", bid=109, ask=111, last=110)}
        context = collect_market_context(
            config=MarketContextConfig(max_news_items_per_symbol=2, max_macro_items=2),
            broker=broker,
            symbols=["SPY"],
            quotes=quotes,
            option_contracts=[
                OptionContract(
                    symbol="SPY260619C00115000",
                    underlying_symbol="SPY",
                    option_type="call",
                    expiration_date="2026-06-19",
                    strike_price=115,
                    close_price=4,
                )
            ],
            request_json=request_json,
            request_text=request_text,
        )

        self.assertEqual(context["symbols"]["SPY"]["yahoo_chart"]["five_day_return_pct"], 0.1)
        self.assertEqual(context["symbols"]["SPY"]["technical_indicators"]["trend"], "unknown")
        self.assertEqual(context["symbols"]["SPY"]["stooq_quote"]["close"], 110)
        self.assertEqual(context["symbols"]["SPY"]["option_chain_summary"]["contracts_available"], 1)
        self.assertIn("option_analytics", context)
        self.assertIn("SPY", context["option_analytics"])
        self.assertIn("stochastic_volatility", context["option_analytics"]["SPY"])
        self.assertIn("microstructure", context["symbols"]["SPY"])
        self.assertIsNotNone(context["news"][0]["sentiment_score"])
        self.assertEqual(context["alt_data"]["SPY"]["recent_filings"][0]["form"], "8-K")
        self.assertTrue(context["macro_indicators"])
        self.assertIn("vix_term_structure", context["macro_regime_signals"])
        self.assertTrue(context["news"])
        self.assertIn("alpaca_market_context", context["sources"])

    def test_source_failures_are_recorded_and_partial_context_survives(self):
        def request_json(url, timeout):
            raise RuntimeError("offline")

        def request_text(url, timeout):
            raise RuntimeError("offline")

        context = collect_market_context(
            config=MarketContextConfig(max_macro_items=1),
            broker=SimulatedBroker(SimulatedConfig(prices={"SPY": 100})),
            symbols=["SPY"],
            quotes={"SPY": Quote(symbol="SPY", bid=99, ask=101, last=100)},
            option_contracts=[],
            request_json=request_json,
            request_text=request_text,
        )

        self.assertEqual(context["symbols"]["SPY"]["quote"]["mid"], 100)
        self.assertGreaterEqual(len(context["errors"]), 1)

    def test_ai_prompt_includes_market_context_evidence(self):
        class CapturingProvider:
            prompt = ""

            def request_trade_decision(self, prompt):
                self.prompt = prompt
                return AITradeDecision(
                    thesis="Risk-on context supports SPY.",
                    confidence=0.8,
                    trades=[
                        {
                            "asset_class": "equity",
                            "symbol": "SPY",
                            "side": "buy",
                            "notional": 1000,
                            "order_type": "limit",
                            "limit_price": 111,
                            "reason": "SPY breadth headline and chart momentum.",
                        }
                    ],
                    raw_response="{}",
                )

        provider = CapturingProvider()
        orders, _ = build_ai_orders(
            account=Account(cash=10_000, equity=10_000, buying_power=10_000),
            positions=[],
            quotes={"SPY": Quote(symbol="SPY", bid=109, ask=111, last=110)},
            strategy=StrategyConfig(target_allocations={"SPY": 1.0}),
            risk=RiskConfig(max_order_notional=2_000),
            permissions=PermissionsConfig(),
            options=OptionsConfig(),
            ai_behavior=AIBehaviorConfig(),
            provider=provider,  # type: ignore[arg-type]
            option_contracts=[],
            market_context={
                "news": [{"source": "test", "title": "SPY rallies as breadth improves"}],
                "market_regime": {"median_spread_pct": 0.001},
            },
        )

        self.assertEqual(orders[0].symbol, "SPY")
        self.assertIn("market_context", provider.prompt)
        self.assertIn("SPY rallies as breadth improves", provider.prompt)
        self.assertIn("<schema>", provider.prompt)
        self.assertIn("data_quality", provider.prompt)
        self.assertIn("option analytics", provider.prompt)

    def test_ai_can_trade_symbol_from_allowed_universe_outside_rebalance_targets(self):
        class CapturingProvider:
            def request_trade_decision(self, prompt):
                return AITradeDecision(
                    thesis="AAPL momentum beats index rebalance target.",
                    confidence=0.7,
                    trades=[
                        {
                            "asset_class": "equity",
                            "symbol": "AAPL",
                            "side": "buy",
                            "notional": 1000,
                            "order_type": "limit",
                            "limit_price": 201,
                            "reason": "symbols.AAPL.microstructure.price_vs_vwap_pct supports a test trade.",
                        }
                    ],
                    raw_response="{}",
                )

        orders, _ = build_ai_orders(
            account=Account(cash=10_000, equity=10_000, buying_power=10_000),
            positions=[],
            quotes={"AAPL": Quote(symbol="AAPL", bid=199, ask=201, last=200)},
            strategy=StrategyConfig(target_allocations={"SPY": 1.0}, allowed_symbols=("AAPL", "SPY")),
            risk=RiskConfig(max_order_notional=2_000),
            permissions=PermissionsConfig(),
            options=OptionsConfig(),
            ai_behavior=AIBehaviorConfig(),
            provider=CapturingProvider(),  # type: ignore[arg-type]
            option_contracts=[],
            market_context={},
        )

        self.assertEqual(orders[0].symbol, "AAPL")


if __name__ == "__main__":
    unittest.main()
