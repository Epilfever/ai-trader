import unittest

from tradebot.harness_eval import score_cycle_harness


class HarnessEvalTests(unittest.TestCase):
    def test_scores_richer_structured_cycle_higher_than_sparse_cycle(self):
        sparse = {
            "ai_thesis": "Trade.",
            "ai_confidence": 0.5,
            "proposed": [],
            "rejected": [],
            "ai_market_context": {"sources": [], "symbols": {}, "errors": []},
        }
        rich = {
            "ai_thesis": "Risk-on bounce with clear invalidation.",
            "ai_confidence": 0.7,
            "ai_data_quality": {"usable": True, "source_count": 6},
            "ai_decision_process": {"regime": "mixed", "invalidation": "breakdown"},
            "ai_risk_assessment": {
                "portfolio_fit": "small notional",
                "liquidity": "tight spread",
                "max_loss_note": "premium paid",
            },
            "ai_evidence": [{"symbol": "SPY", "source": "yahoo_chart"}],
            "ai_critique": {"summary": "Approved with liquidity check.", "risk_flags": []},
            "ai_prompt_hash": "abc123",
            "ai_telemetry": {"latency_seconds": 1.2, "estimated_prompt_tokens": 1800},
            "proposed": [
                {
                    "symbol": "SPY",
                    "reason": "trend up, volume strong, macro news supportive, spread tight",
                }
            ],
            "rejected": [],
            "ai_market_context": {
                "sources": ["alpaca_market_context", "yahoo_chart", "yahoo_finance_news"],
                "news": [{"title": "SPY news"} for _ in range(5)],
                "macro_news": [{"title": "Macro"} for _ in range(3)],
                "market_regime": {"median_spread_pct": 0.002},
                "macro_regime_signals": {"vix_term_structure": 0.8, "hyg_lqd_ratio": 1.2},
                "portfolio_context": {"gross_exposure_pct": 0.2, "cash_pct": 0.8, "positions": {"SPY": {}}},
                "decision_memory": [{"ai_thesis": "old", "realized_outcomes": [{"return_pct": 0.01}]}],
                "recent_outcomes": [{"symbol": "SPY", "return_pct": 0.01}],
                "symbols": {
                    "SPY": {
                        "technical_indicators": {"trend": "uptrend"},
                        "microstructure": {"vwap": 520, "price_vs_vwap_pct": 0.002},
                        "option_chain_summary": {"has_greeks": True, "median_spread_pct": 0.04},
                    }
                },
                "macro_indicators": {"^VIX": {"technical_indicators": {"trend": "downtrend"}}},
                "alt_data": {"SPY": {"recent_filings": []}},
                "errors": [],
            },
        }

        sparse_score = score_cycle_harness(sparse)["score"]
        rich_score = score_cycle_harness(rich)["score"]

        self.assertGreater(rich_score, sparse_score + 25)
        self.assertIn(score_cycle_harness(rich)["grade"], {"good", "strong"})


if __name__ == "__main__":
    unittest.main()
