"""CLI for the Robinhood agentic trading app.

Every command drives or inspects the Claude Code → Robinhood MCP agent:

    run      one research/trade cycle now
    daemon   loop cycles during market hours
    status   readiness, caps, budget, latest decision
    history  past decisions
    equity   account-value series across cycles
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from tradebot.agent_runner import agent_status, is_market_open, run_agent_cycle
from tradebot.config import AppConfig, load_config
from tradebot.env import load_dotenv
from tradebot.jsonio import print_json
from tradebot.persistence import TradebotStore


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        load_dotenv(Path(args.env_file))
        config = load_config(Path(args.config))
        if args.command == "run":
            payload = run_agent_cycle(
                config,
                mode=args.mode,
                print_prompt_only=args.print_prompt,
            )
            if args.print_prompt:
                print(payload["prompt"])
                return 0
            if args.json:
                print_json(payload)
            else:
                print_decision(payload)
            # Exit 0 whenever a payload was produced and persisted — its
            # `status` field carries ok/no_decision/error for callers.
            return 0
        if args.command == "daemon":
            return run_daemon(args, config)
        if args.command == "status":
            payload = agent_status(config)
            if args.json:
                print_json(payload)
            else:
                print(
                    f"agent mode={payload['mode']} model={payload['model']} "
                    f"claude_ready={payload['claude_ready']} "
                    f"account={payload['account_number_masked'] or 'NOT CONFIGURED'} "
                    f"market_open={payload['market_open']} "
                    f"spent_today=${payload['spent_today_usd']:.2f}"
                )
            return 0
        if args.command == "history":
            store = TradebotStore(config.database_path)
            decisions = store.recent_agent_decisions(limit=args.limit)
            if args.json:
                print_json({"decisions": decisions})
            else:
                for decision in decisions:
                    print_decision(decision)
            return 0
        if args.command == "equity":
            store = TradebotStore(config.database_path)
            points = store.agent_equity_series()
            if args.json:
                print_json({"points": points})
            else:
                for point in points:
                    print(
                        f"{point['generated_at']} ${point['account_value']:,.2f} "
                        f"(cash ${point['cash'] or 0:,.2f}, {point['executed_count']} executed)"
                    )
            return 0
    except Exception as exc:
        if getattr(args, "json", False):
            print_json({"error": str(exc)})
            return 1
        print(f"error: {exc}", file=sys.stderr)
        return 1
    parser.print_help()
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tradebot",
        description="Claude Code agent for Robinhood Agentic Trading",
    )
    parser.add_argument("--config", default="configs/example.toml")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run one agent cycle")
    run.add_argument("--json", action="store_true")
    run.add_argument("--mode", choices=["research", "trade"], default=None)
    run.add_argument("--print-prompt", action="store_true")
    daemon = sub.add_parser("daemon", help="loop agent cycles during market hours")
    daemon.add_argument("--json-events", action="store_true")
    daemon.add_argument("--mode", choices=["research", "trade"], default=None)
    daemon.add_argument("--interval-minutes", type=int, default=90)
    daemon.add_argument("--max-cycles", type=int, default=0)
    status = sub.add_parser("status", help="agent readiness and budget")
    status.add_argument("--json", action="store_true")
    history = sub.add_parser("history", help="past agent decisions")
    history.add_argument("--json", action="store_true")
    history.add_argument("--limit", type=int, default=20)
    equity = sub.add_parser("equity", help="account value across cycles")
    equity.add_argument("--json", action="store_true")
    return parser


def print_decision(payload: dict) -> None:
    actions = payload.get("actions") or []
    executed = sum(1 for action in actions if action.get("executed"))
    print(
        f"{payload.get('generated_at')} agent mode={payload.get('mode')} "
        f"status={payload.get('status', 'ok')} actions={len(actions)} executed={executed} "
        f"confidence={payload.get('confidence')}"
    )
    thesis = (payload.get("thesis") or "").strip()
    if thesis:
        print(f"  thesis: {thesis}")
    for action in actions:
        amount = (
            f" ${action.get('dollar_amount')}" if action.get("dollar_amount")
            else f" x{action.get('quantity')}" if action.get("quantity")
            else ""
        )
        suffix = f" [{action.get('order_status')}]" if action.get("executed") else ""
        print(f"  {str(action.get('action', '')).upper()} {action.get('symbol')}{amount}{suffix}")
    for warning in payload.get("warnings") or []:
        print(f"  warning: {warning}")
    if payload.get("error"):
        print(f"  error: {payload['error']}")


def run_daemon(args: argparse.Namespace, config: AppConfig) -> int:
    cycles = 0
    interval = max(1, args.interval_minutes) * 60
    while True:
        if config.agent.market_hours_only and not is_market_open():
            if args.json_events:
                print_json({"event": "agent_idle", "reason": "market closed"}, flush=True)
            time.sleep(min(interval, 900))
            continue
        cycles += 1
        try:
            payload = run_agent_cycle(config, mode=args.mode)
            if args.json_events:
                print_json({"event": "agent_cycle", "cycle": cycles, "decision": payload}, flush=True)
            else:
                print_decision(payload)
        except Exception as exc:
            if args.json_events:
                print_json({"event": "agent_error", "cycle": cycles, "error": str(exc)}, flush=True)
            else:
                print(f"agent error: {exc}", file=sys.stderr)
        if args.max_cycles and cycles >= args.max_cycles:
            return 0
        time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main())
