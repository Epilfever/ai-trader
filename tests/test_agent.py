import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from tradebot.agent_guard import evaluate_order, evaluate_write, _spent_today
from tradebot.agent_runner import (
    DECISION_SCHEMA,
    _allowed_tools,
    _decision_from_text,
    build_agent_prompt,
    is_market_open,
    mask_account,
)
from tradebot.config import AgentConfig
from tradebot.persistence import TradebotStore

PLACE_TOOL = "mcp__claude_ai_robinhood__place_equity_order"
ACCOUNT = "737629741"


def _guard(**overrides):
    guard = {
        "mode": "trade",
        "account_number": ACCOUNT,
        "max_trade_usd": 25.0,
        "max_daily_usd": 50.0,
    }
    guard.update(overrides)
    return guard


class AgentGuardTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Path(tempfile.mkdtemp()) / "ledger.jsonl"

    def evaluate(self, tool_input, *, tool=PLACE_TOOL, guard=None):
        return evaluate_order(
            tool_name=tool,
            tool_input=tool_input,
            guard=guard or _guard(),
            ledger_path=self.ledger,
        )

    def test_allows_market_buy_within_cap(self):
        self.assertIsNone(
            self.evaluate(
                {"account_number": ACCOUNT, "side": "buy", "type": "market", "dollar_amount": "20"}
            )
        )

    def test_blocks_buy_over_per_trade_cap(self):
        reason = self.evaluate(
            {"account_number": ACCOUNT, "side": "buy", "type": "market", "dollar_amount": "30"}
        )
        self.assertIn("per-trade cap", reason)

    def test_blocks_market_buy_with_unverifiable_notional(self):
        reason = self.evaluate(
            {"account_number": ACCOUNT, "side": "buy", "type": "market", "quantity": "3"}
        )
        self.assertIn("cannot verify", reason)

    def test_allows_limit_buy_priced_within_cap(self):
        self.assertIsNone(
            self.evaluate(
                {
                    "account_number": ACCOUNT,
                    "side": "buy",
                    "type": "limit",
                    "quantity": "2",
                    "limit_price": "12",
                }
            )
        )

    def test_blocks_wrong_account(self):
        reason = self.evaluate(
            {"account_number": "484150909", "side": "buy", "type": "market", "dollar_amount": "5"}
        )
        self.assertIn("agentic account", reason)

    def test_allows_sells_without_cap(self):
        self.assertIsNone(
            self.evaluate({"account_number": ACCOUNT, "side": "sell", "quantity": "100"})
        )

    def test_daily_cap_accumulates_in_ledger(self):
        for _ in range(2):
            self.assertIsNone(
                self.evaluate(
                    {
                        "account_number": ACCOUNT,
                        "side": "buy",
                        "type": "market",
                        "dollar_amount": "25",
                    }
                )
            )
        reason = self.evaluate(
            {"account_number": ACCOUNT, "side": "buy", "type": "market", "dollar_amount": "5"}
        )
        self.assertIn("daily cap", reason)
        self.assertAlmostEqual(_spent_today(self.ledger), 50.0)

    def test_blocks_option_orders(self):
        reason = self.evaluate(
            {"account_number": ACCOUNT, "side": "buy"},
            tool="mcp__claude_ai_robinhood__place_option_order",
        )
        self.assertIn("option", reason)

    def test_blocks_everything_in_research_mode(self):
        reason = self.evaluate(
            {"account_number": ACCOUNT, "side": "buy", "type": "market", "dollar_amount": "1"},
            guard=_guard(mode="research"),
        )
        self.assertIn("research mode", reason)


class AgentWriteGuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.guard = {"allowed_write_dir": str(self.dir)}

    def test_allows_write_inside_agent_dir(self):
        self.assertIsNone(
            evaluate_write(
                tool_input={"file_path": str(self.dir / "decision.json")},
                guard=self.guard,
            )
        )

    def test_blocks_write_outside_agent_dir(self):
        reason = evaluate_write(
            tool_input={"file_path": "/etc/passwd"}, guard=self.guard
        )
        self.assertIn("only allowed under", reason)

    def test_blocks_traversal_escape(self):
        reason = evaluate_write(
            tool_input={"file_path": str(self.dir / ".." / "escape.txt")},
            guard=self.guard,
        )
        self.assertIn("only allowed under", reason)


class AgentRunnerTests(unittest.TestCase):
    def make_agent(self, **overrides):
        return AgentConfig(
            **{
                "account_number": ACCOUNT,
                "mode": "research",
                **overrides,
            }
        )

    def test_prompt_research_mode_forbids_orders(self):
        prompt = build_agent_prompt(
            agent=self.make_agent(),
            mode="research",
            decision_path=Path("/tmp/decision.json"),
            history=[],
            now=datetime(2026, 6, 9, 15, 0, tzinfo=UTC),
        )
        self.assertIn("RESEARCH mode", prompt)
        self.assertIn("do NOT place", prompt)
        self.assertIn(ACCOUNT, prompt)
        self.assertIn(DECISION_SCHEMA, prompt)
        self.assertIn("/tmp/decision.json", prompt)

    def test_prompt_trade_mode_includes_caps_and_workflow(self):
        prompt = build_agent_prompt(
            agent=self.make_agent(mode="trade", max_trade_usd=25.0, max_daily_usd=50.0),
            mode="trade",
            decision_path=Path("/tmp/decision.json"),
            history=[{"generated_at": "2026-06-08", "mode": "trade", "thesis": "t", "actions": []}],
            now=datetime(2026, 6, 9, 15, 0, tzinfo=UTC),
        )
        self.assertIn("review_equity_order first", prompt)
        self.assertIn("$25.00 per order", prompt)
        self.assertIn("$50.00 total per day", prompt)
        self.assertIn("2026-06-08", prompt)

    def test_allowed_tools_research_excludes_order_placement(self):
        tools = _allowed_tools(self.make_agent(), "research")
        self.assertNotIn("mcp__claude_ai_robinhood__place_equity_order", tools)
        self.assertIn("mcp__claude_ai_robinhood__get_portfolio", tools)
        self.assertIn("mcp__claude_ai_FMP", tools)

    def test_allowed_tools_trade_includes_order_placement(self):
        tools = _allowed_tools(self.make_agent(), "trade")
        self.assertIn("mcp__claude_ai_robinhood__place_equity_order", tools)
        # Write must be the bare tool name: --allowedTools does not honor
        # path-scoped Write(...) rules, so scoping happens in the guard hook.
        self.assertIn("Write", tools)

    def test_decision_salvage_from_final_message(self):
        decision = {"schema": DECISION_SCHEMA, "thesis": "hold"}
        text = f"Here is my decision:\n{json.dumps(decision)}"
        self.assertEqual(_decision_from_text(text), decision)
        self.assertIsNone(_decision_from_text("no json here"))
        self.assertIsNone(_decision_from_text(json.dumps({"schema": "other"})))

    def test_mask_account_exact_match_only(self):
        masked = mask_account(f"order in account {ACCOUNT} for $73.76", ACCOUNT)
        self.assertEqual(masked, "order in account ••••9741 for $73.76")
        # Other digit runs are untouched, and empty config is a no-op.
        self.assertEqual(mask_account("qty 123456789", ACCOUNT), "qty 123456789")
        self.assertEqual(mask_account(f"acct {ACCOUNT}", ""), f"acct {ACCOUNT}")

    def test_market_open_boundaries(self):
        # 2026-06-09 is a Tuesday. 14:30 UTC == 10:30 EDT (open).
        self.assertTrue(is_market_open(datetime(2026, 6, 9, 14, 30, tzinfo=UTC)))
        # 22:00 UTC == 18:00 EDT (closed). Saturday closed.
        self.assertFalse(is_market_open(datetime(2026, 6, 9, 22, 0, tzinfo=UTC)))
        self.assertFalse(is_market_open(datetime(2026, 6, 13, 15, 0, tzinfo=UTC)))


class AgentPersistenceTests(unittest.TestCase):
    def test_record_and_fetch_agent_decision(self):
        store = TradebotStore(Path(tempfile.mkdtemp()) / "test.sqlite3")
        payload = {
            "schema": DECISION_SCHEMA,
            "generated_at": "2026-06-09T15:00:00+00:00",
            "mode": "trade",
            "market_open": True,
            "portfolio": {"total_value": "81.48", "cash": 81.48, "positions": []},
            "thesis": "hold cash",
            "confidence": 0.7,
            "actions": [
                {"action": "buy", "symbol": "LLY", "dollar_amount": 20, "executed": True},
                {"action": "watch", "symbol": "V", "executed": False},
            ],
            "status": "ok",
            "telemetry": {"num_turns": 30},
        }
        decision_id = store.record_agent_decision(payload)
        self.assertTrue(decision_id)
        latest = store.latest_agent_decision()
        self.assertEqual(latest["thesis"], "hold cash")
        self.assertEqual(len(store.recent_agent_decisions(limit=5)), 1)
        # Idempotent on identical payloads.
        store.record_agent_decision(payload)
        self.assertEqual(len(store.recent_agent_decisions(limit=5)), 1)


if __name__ == "__main__":
    unittest.main()
