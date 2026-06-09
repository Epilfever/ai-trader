#!/usr/bin/env python3
"""Stress-test the trading engine against a real broker (Alpaca paper by default).

Exercises the full real-trade pipeline end to end and reports on it:

  1. Broker + OpenCode readiness.
  2. Account / positions / quotes round-trip.
  3. N AI decision cycles (dry-run unless --execute), timing each model call,
     recording decision quality, rejections, and proposed protective stops.
  4. Order reconciliation after each executed cycle, so we learn the REAL
     fill state (filled / partial / unfilled / rejected) rather than just
     "submitted".
  5. A harness-eval score of the latest AI cycle.

By default it does NOT place orders. Pass --execute to actually submit to the
broker (paper). Even paper execution mutates the account, so it is opt-in.

Examples:
  python3 script/stress_test.py                         # safe: dry-run, 3 cycles
  python3 script/stress_test.py --cycles 5
  python3 script/stress_test.py --broker simulated
  python3 script/stress_test.py --execute --cycles 2    # places PAPER orders
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Allow running as `python3 script/stress_test.py` from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tradebot.brokers.alpaca import AlpacaBroker
from tradebot.brokers.simulated import SimulatedBroker
from tradebot.ai_provider import OpenCodeProvider
from tradebot.config import load_config
from tradebot.engine import reconcile_orders, run_cycle
from tradebot.env import load_dotenv
from tradebot.harness_eval import score_cycle_harness
from tradebot.persistence import TradebotStore


def _hr(title: str) -> None:
    print(f"\n{'=' * 4} {title} {'=' * (72 - len(title))}")


def _build_broker(name: str, config):
    if name == "simulated":
        return SimulatedBroker(config.simulated, store=TradebotStore(config.database_path))
    return AlpacaBroker(config.alpaca, config.live_trading)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stress-test the trading engine.")
    parser.add_argument("--broker", choices=["alpaca", "simulated"], default="alpaca")
    parser.add_argument("--config", default="configs/example.toml")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--strategy", choices=["ai", "rebalance"], default="ai")
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually submit orders to the broker (paper). Off by default.",
    )
    parser.add_argument("--sleep", type=float, default=2.0, help="Seconds between cycles.")
    args = parser.parse_args(argv)

    load_dotenv(Path(args.env_file))
    config = load_config(Path(args.config))
    broker = _build_broker(args.broker, config)

    _hr("READINESS")
    broker_errors = broker.validate_ready()
    print(f"broker={broker.name} ready={not broker_errors}")
    for err in broker_errors:
        print(f"  [broker] {err}")
    if broker_errors:
        print("\nABORT: broker not ready.")
        return 1

    if args.strategy == "ai":
        provider = OpenCodeProvider(
            model=config.opencode.model,
            fallback_models=config.opencode.fallback_models,
            variant=config.opencode.variant,
            timeout_seconds=config.opencode.timeout_seconds,
            attach_url=config.opencode.attach_url,
        )
        oc_errors = provider.readiness_errors()
        print(f"opencode ready={not oc_errors} model={config.opencode.model}")
        for err in oc_errors:
            print(f"  [opencode] {err}")
        if oc_errors:
            print("\nABORT: AI strategy requested but OpenCode not ready.")
            return 1

    _hr("ACCOUNT")
    account = broker.get_account()
    positions = broker.list_positions()
    print(
        f"equity=${account.equity:,.2f} cash=${account.cash:,.2f} "
        f"buying_power=${account.buying_power:,.2f}"
    )
    gross = sum(abs(p.market_value) for p in positions)
    print(f"positions={len(positions)} gross_exposure=${gross:,.2f} "
          f"({(gross / account.equity * 100) if account.equity else 0:.0f}% of equity)")
    for p in sorted(positions, key=lambda x: -abs(x.market_value))[:8]:
        print(f"  {p.symbol}: qty={p.qty:g} mv=${p.market_value:,.2f}")
    if account.cash < 0:
        print("  NOTE: negative cash — account is margined. Consider resetting paper account.")

    mode = "EXECUTE (placing real paper orders)" if args.execute else "DRY-RUN (no orders submitted)"
    _hr(f"CYCLES x{args.cycles} — {mode}")

    stats = {"proposed": 0, "submitted": 0, "rejected": 0, "abstained": 0,
             "buys": 0, "sells": 0, "protected_buys": 0, "errors": 0, "latencies": []}

    for i in range(1, args.cycles + 1):
        print(f"\n--- cycle {i}/{args.cycles} ---")
        started = time.monotonic()
        try:
            report = run_cycle(
                broker, config,
                execute=args.execute,
                strategy_name=args.strategy,
            )
        except Exception as exc:
            stats["errors"] += 1
            print(f"  ERROR: {exc}")
            time.sleep(args.sleep)
            continue
        elapsed = round(time.monotonic() - started, 1)

        if report.ai_telemetry:
            lat = report.ai_telemetry.get("latency_seconds")
            if lat:
                stats["latencies"].append(lat)
            print(f"  model={report.ai_telemetry.get('model')} "
                  f"latency={lat}s fallback={report.ai_telemetry.get('fallback_used')}")
        if report.ai_thesis:
            print(f"  thesis: {report.ai_thesis[:140]}")
        if report.ai_confidence is not None:
            print(f"  confidence: {report.ai_confidence}")
        crit = report.ai_critique or {}
        if crit:
            print(f"  critic: approved={crit.get('approved')} "
                  f"stand_down={crit.get('stand_down')} — {(crit.get('summary') or '')[:120]}")

        if not report.proposed and not report.rejected:
            stats["abstained"] += 1
            print("  -> abstained / no orders")
        stats["proposed"] += len(report.proposed)
        stats["submitted"] += len(report.orders)
        stats["rejected"] += len(report.rejected)
        for o in report.proposed:
            if o.side.value == "buy":
                stats["buys"] += 1
                if o.stop_price:
                    stats["protected_buys"] += 1
            else:
                stats["sells"] += 1
            prot = ""
            if o.stop_price:
                prot = f" [stop=${o.stop_price:,.2f}"
                prot += f" target=${o.take_profit_price:,.2f}]" if o.take_profit_price else "]"
            print(f"    {o.side.value.upper()} {o.symbol} {o.asset_class.value} "
                  f"notional=${o.notional:,.2f} limit={o.limit_price}{prot}")
        for r in report.rejected[:6]:
            print(f"    REJECT {r.intent.symbol} {r.intent.side.value}: {r.reason}")
        for res in report.orders:
            print(f"    SUBMITTED {res.symbol}: {res.status} id={res.broker_order_id}")

        if args.execute:
            recon = reconcile_orders(broker, config)
            print(f"  reconcile: pending={recon['pending']} reconciled={recon['reconciled']}")
            for f in recon.get("fills", []):
                print(f"    FILL {f['side'].upper()} {f['symbol']} {f['status']}: "
                      f"{f['filled_qty']}/{f.get('requested_qty')} @ {f.get('filled_avg_price')}")

        if i < args.cycles:
            time.sleep(args.sleep)

    _hr("HARNESS EVAL (latest AI cycle)")
    if args.strategy == "ai":
        store = TradebotStore(config.database_path)
        store.import_cycles_jsonl(config.report_dir / "cycles.jsonl")
        latest = store.latest_cycle(broker=broker.name, strategy="ai")
        if latest:
            scored = score_cycle_harness(latest)
            print(f"score={scored['score']}/100 grade={scored['grade']}")
            for note in scored["notes"]:
                print(f"  {note}")

    _hr("SUMMARY")
    lat = stats["latencies"]
    avg_lat = round(sum(lat) / len(lat), 1) if lat else None
    print(f"cycles={args.cycles} errors={stats['errors']} abstained={stats['abstained']}")
    print(f"proposed={stats['proposed']} submitted={stats['submitted']} rejected={stats['rejected']}")
    print(f"buys={stats['buys']} (protected={stats['protected_buys']}) sells={stats['sells']}")
    if avg_lat is not None:
        print(f"avg model latency={avg_lat}s (n={len(lat)})")
    if not args.execute:
        print("\n(dry-run: no orders were placed. Re-run with --execute during market "
              "hours to test real fills + reconciliation.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
