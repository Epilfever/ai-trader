"""PreToolUse guard hook for the Claude Code → Robinhood trading agent.

Claude Code invokes this script (configured via the runner's --settings hooks)
before every Robinhood order-placing MCP call. It is the *structural* safety
layer: the prompt asks the agent to stay within limits, but this hook enforces
them — exit code 2 blocks the tool call and feeds the reason back to the model.

Reads the hook event JSON from stdin, validates against the guard config
written by tradebot.agent_runner, and keeps a daily spend ledger so the
per-day cap survives across sessions.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ALLOW = 0
BLOCK = 2

ORDER_TOOLS = ("place_equity_order", "place_option_order")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tradebot.agent_guard")
    parser.add_argument("--config", required=True, help="Path to guard config JSON")
    args = parser.parse_args(argv)

    try:
        guard = json.loads(Path(args.config).read_text())
    except Exception as exc:  # No config → fail closed.
        print(f"agent_guard: cannot read guard config: {exc}", file=sys.stderr)
        return BLOCK

    try:
        event = json.load(sys.stdin)
    except Exception as exc:
        print(f"agent_guard: invalid hook event JSON: {exc}", file=sys.stderr)
        return BLOCK

    tool_name = str(event.get("tool_name") or "")
    tool_input = event.get("tool_input") or {}

    if tool_name == "Write":
        reason = evaluate_write(tool_input=tool_input, guard=guard)
        if reason:
            print(f"WRITE BLOCKED by tradebot guard: {reason}", file=sys.stderr)
            return BLOCK
        return ALLOW

    if not tool_name.endswith(ORDER_TOOLS):
        return ALLOW  # Not an order tool; nothing to enforce.
    ledger_path = Path(guard.get("ledger_path", "reports/agent/spend_ledger.jsonl"))
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive lock across the read-sum-then-append: each hook invocation is
    # its own process, so concurrent sessions could otherwise both pass the
    # daily-cap check before either records its spend.
    with ledger_path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        reason = evaluate_order(
            tool_name=tool_name,
            tool_input=tool_input,
            guard=guard,
            ledger_path=ledger_path,
        )
    if reason:
        print(f"ORDER BLOCKED by tradebot guard: {reason}", file=sys.stderr)
        return BLOCK
    return ALLOW


def evaluate_write(*, tool_input: dict, guard: dict) -> str | None:
    """The session needs the Write tool only for its decision record, and
    --allowedTools cannot path-scope Write, so the fence lives here."""
    allowed_dir = guard.get("allowed_write_dir")
    if not allowed_dir:
        return "no allowed_write_dir configured"
    file_path = str(tool_input.get("file_path") or "")
    if not file_path:
        return "missing file_path"
    resolved = Path(file_path)
    if not resolved.is_absolute():
        resolved = Path.cwd() / resolved
    try:
        resolved.resolve().relative_to(Path(allowed_dir).resolve())
    except ValueError:
        return f"writes are only allowed under {allowed_dir}"
    return None


def evaluate_order(
    *,
    tool_name: str,
    tool_input: dict,
    guard: dict,
    ledger_path: Path,
    now: datetime | None = None,
) -> str | None:
    """Return a human-readable block reason, or None to allow the order."""
    if guard.get("mode") != "trade":
        return "agent is in research mode; placing orders is not permitted this cycle"

    if tool_name.endswith("place_option_order"):
        return "option orders are disabled; equities only"

    account = str(tool_input.get("account_number") or "")
    expected = str(guard.get("account_number") or "")
    if not expected:
        return "no agentic account_number configured in [agent] config"
    if account != expected:
        return f"orders are only allowed in the agentic account ending {expected[-4:]}"

    side = str(tool_input.get("side") or "").lower()
    if side == "sell":
        return None  # Sells reduce exposure; only buys are capped.
    if side != "buy":
        return f"unrecognized order side {side!r}"

    notional = _order_notional(tool_input)
    if notional is None:
        return (
            "cannot verify buy notional: use dollar_amount for market orders, or "
            "quantity with limit_price for limit orders"
        )

    max_trade = float(guard.get("max_trade_usd", 0))
    if notional > max_trade + 0.005:
        return f"buy of ${notional:,.2f} exceeds the per-trade cap of ${max_trade:,.2f}"

    max_daily = float(guard.get("max_daily_usd", 0))
    spent = _spent_today(ledger_path, now=now)
    if spent + notional > max_daily + 0.005:
        return (
            f"buy of ${notional:,.2f} would push today's total to "
            f"${spent + notional:,.2f}, over the daily cap of ${max_daily:,.2f} "
            f"(${spent:,.2f} already committed)"
        )

    _append_ledger(
        ledger_path,
        {
            "ts": (now or datetime.now(UTC)).isoformat(),
            "symbol": tool_input.get("symbol"),
            "side": side,
            "notional": round(notional, 2),
            "tool": tool_name,
        },
    )
    return None


def _order_notional(tool_input: dict) -> float | None:
    dollar_amount = _to_float(tool_input.get("dollar_amount"))
    if dollar_amount is not None:
        return dollar_amount
    quantity = _to_float(tool_input.get("quantity"))
    if quantity is None or quantity <= 0:
        return None
    # Worst-case fill price: the limit for limit orders, the stop trigger for
    # stop orders. A market buy with bare quantity has no verifiable bound.
    price = _to_float(tool_input.get("limit_price"))
    if price is None:
        price = _to_float(tool_input.get("stop_price"))
    if price is None or price <= 0:
        return None
    return quantity * price


def _spent_today(ledger_path: Path, *, now: datetime | None = None) -> float:
    today = ((now or datetime.now(UTC)).date()).isoformat()
    total = 0.0
    try:
        lines = ledger_path.read_text().splitlines()
    except FileNotFoundError:
        return 0.0
    for line in lines:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(entry.get("ts", "")).startswith(today) and entry.get("side") == "buy":
            total += float(entry.get("notional") or 0)
    return total


def _append_ledger(ledger_path: Path, entry: dict) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


def _to_float(value) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result


if __name__ == "__main__":
    raise SystemExit(main())
