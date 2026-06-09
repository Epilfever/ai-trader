from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

from tradebot.ai_provider import OpenCodeProvider
from tradebot.autonomy import SchedulerState, SmartAutoScheduler, fixed_scheduler_event
from tradebot.backtest import default_bar_fetcher, run_backtest
from tradebot.brokers.alpaca import AlpacaBroker
from tradebot.brokers.base import Broker
from tradebot.brokers.simulated import SimulatedBroker
from tradebot.config import AppConfig, merge_ai_behavior, load_config, save_ai_behavior
from tradebot.engine import (
    _circuit_breaker_state,
    _option_contracts,
    reconcile_orders,
    record_snapshot,
    run_cycle,
)
from tradebot.ranking import classify_sector, per_position_exit_plan
from tradebot.env import load_dotenv
from tradebot.harness_eval import score_cycle_harness
from tradebot.jsonio import print_json
from tradebot.options_analytics import build_option_chain_analytics, portfolio_option_exposure
from tradebot.persistence import TradebotStore
from tradebot.reports import write_manual_order_report


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        load_dotenv(Path(args.env_file))
        config = load_config(Path(args.config))
        broker = build_broker(args.broker, config)
        if args.command == "check":
            return check(broker)
        if args.command == "status":
            return status(broker, config, args.json)
        if args.command == "run-cycle":
            report = run_cycle(
                broker,
                config,
                execute=args.execute,
                manual_report=args.manual_report,
                strategy_name=args.strategy,
                live_ack=args.i_understand_real_money_risk,
            )
            if args.json:
                print_json(report.to_dict())
            else:
                print_cycle_summary(report)
            return 0
        if args.command == "daemon":
            return run_daemon(args, broker, config)
        if args.command == "manual-ticket":
            report = run_cycle(broker, config, execute=False, manual_report=True)
            path = write_manual_order_report(report, config.report_dir)
            if args.json:
                print_json({"path": str(path), "report": report.to_dict()})
            else:
                print(f"Manual ticket written to {path}")
                print_cycle_summary(report)
            return 0
        if args.command == "reconcile":
            result = reconcile_orders(broker, config)
            if args.json:
                print_json(result)
            else:
                print_reconcile_summary(result)
            return 0
        if args.command == "snapshot":
            snapshot = record_snapshot(broker, config)
            if args.json:
                print_json(snapshot)
            else:
                print(f"Snapshot recorded: equity=${snapshot['equity']:,.2f}")
            return 0
        if args.command == "history":
            store = TradebotStore(config.database_path)
            imported = store.import_cycles_jsonl(config.report_dir / "cycles.jsonl")
            history = store.history(broker=broker.name)
            history["imported_cycles"] = imported
            print_json(history) if args.json else print_history_summary(history)
            return 0
        if args.command == "harness-eval":
            store = TradebotStore(config.database_path)
            store.import_cycles_jsonl(config.report_dir / "cycles.jsonl")
            cycle = store.latest_cycle(broker=broker.name, strategy="ai")
            payload = score_cycle_harness(cycle)
            if args.json:
                print_json(payload)
            else:
                print(f"harness score={payload['score']} grade={payload['grade']}")
                for note in payload["notes"]:
                    print(f"  {note}")
            return 0
        if args.command == "backtest":
            return backtest(config, args)
        if args.command == "behavior":
            return ai_behavior(config, args.json, args.set_json)
        if args.command == "reset-sim":
            store = TradebotStore(config.database_path)
            store.reset_broker_state("simulated")
            if args.json:
                print_json({"reset": True, "broker": "simulated"})
            else:
                print("Simulated broker state cleared.")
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
    parser = argparse.ArgumentParser(prog="tradebot")
    parser.add_argument("--config", default="configs/example.toml")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--broker", choices=["simulated", "alpaca"], default="simulated")
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    status_parser = sub.add_parser("status")
    status_parser.add_argument("--json", action="store_true")
    run_cycle_parser = sub.add_parser("run-cycle")
    run_cycle_parser.add_argument("--execute", action="store_true")
    run_cycle_parser.add_argument("--manual-report", action="store_true")
    run_cycle_parser.add_argument("--json", action="store_true")
    run_cycle_parser.add_argument("--strategy", choices=["rebalance", "ai"], default="rebalance")
    run_cycle_parser.add_argument("--i-understand-real-money-risk", action="store_true")
    daemon = sub.add_parser("daemon")
    daemon.add_argument("--execute", action="store_true")
    daemon.add_argument("--interval-seconds", type=int, default=1800)
    daemon.add_argument("--auto-mode", choices=["fixed", "smart"], default=None)
    daemon.add_argument("--dry-run-scheduler", action="store_true")
    daemon.add_argument("--open-delay-minutes", type=int)
    daemon.add_argument("--min-cycle-minutes", type=int)
    daemon.add_argument("--max-cycle-minutes", type=int)
    daemon.add_argument("--midday-min-cycle-minutes", type=int)
    daemon.add_argument("--closing-new-risk-cutoff")
    daemon.add_argument("--error-cooldown-minutes", type=int)
    daemon.add_argument("--rejection-cooldown-minutes", type=int)
    daemon.add_argument("--trigger-sensitivity", choices=["aggressive", "balanced", "conservative"])
    daemon.add_argument("--max-cycles", type=int, default=0)
    daemon.add_argument("--json-events", action="store_true")
    daemon.add_argument("--strategy", choices=["rebalance", "ai"], default="rebalance")
    daemon.add_argument("--i-understand-real-money-risk", action="store_true")
    manual = sub.add_parser("manual-ticket")
    manual.add_argument("--json", action="store_true")
    reconcile = sub.add_parser("reconcile")
    reconcile.add_argument("--json", action="store_true")
    snapshot = sub.add_parser("snapshot")
    snapshot.add_argument("--json", action="store_true")
    history = sub.add_parser("history")
    history.add_argument("--json", action="store_true")
    harness_eval = sub.add_parser("harness-eval")
    harness_eval.add_argument("--json", action="store_true")
    backtest_parser = sub.add_parser("backtest")
    backtest_parser.add_argument("--json", action="store_true")
    backtest_parser.add_argument("--data-range", default="2y", help="Yahoo range, e.g. 1y, 2y, 5y, max")
    backtest_parser.add_argument("--start-date", help="ISO date lower bound (YYYY-MM-DD)")
    backtest_parser.add_argument("--end-date", help="ISO date upper bound (YYYY-MM-DD)")
    backtest_parser.add_argument("--rebalance-every-days", type=int, default=5)
    backtest_parser.add_argument("--initial-cash", type=float)
    behavior = sub.add_parser("behavior")
    behavior.add_argument("--json", action="store_true")
    behavior.add_argument("--set-json")
    reset_sim = sub.add_parser("reset-sim")
    reset_sim.add_argument("--json", action="store_true")
    return parser


def build_broker(name: str, config: AppConfig) -> Broker:
    if name == "simulated":
        store = TradebotStore(config.database_path)
        return SimulatedBroker(config.simulated, store=store)
    if name == "alpaca":
        return AlpacaBroker(config.alpaca, config.live_trading)
    raise ValueError(f"Unsupported broker: {name}")


def check(broker: Broker) -> int:
    errors = broker.validate_ready()
    if errors:
        for error in errors:
            print(f"[fail] {error}")
        return 1
    account = broker.get_account()
    print(f"[ok] broker={broker.name} equity=${account.equity:,.2f} cash=${account.cash:,.2f}")
    return 0


def status(broker: Broker, config: AppConfig, as_json: bool) -> int:
    broker_errors = broker.validate_ready()
    opencode = OpenCodeProvider(
        model=config.opencode.model,
        fallback_models=config.opencode.fallback_models,
        variant=config.opencode.variant,
        timeout_seconds=config.opencode.timeout_seconds,
        attach_url=config.opencode.attach_url,
    )
    opencode_model_status = opencode.model_status()
    opencode_errors = opencode_model_status["errors"]
    account = None
    positions: list[dict] = []
    raw_positions = []
    position_quotes = {}
    option_contracts = []
    option_analytics = {}
    option_exposure = {}
    if not broker_errors:
        try:
            account = broker.get_account().__dict__
        except Exception as exc:
            broker_errors.append(str(exc))
        try:
            raw_positions = broker.list_positions()
            quote_symbols = sorted(
                {pos.symbol.upper() for pos in raw_positions}
                | {symbol.upper() for symbol in config.options.allowed_underlyings}
            )
            position_quotes = broker.get_quotes(quote_symbols) if quote_symbols else {}
            for pos in raw_positions:
                quote = position_quotes.get(pos.symbol.upper())
                last_price = quote.mid if quote else (pos.market_value / pos.qty if pos.qty else None)
                unrealized = None
                if (
                    pos.avg_entry_price
                    and pos.avg_entry_price > 0
                    and last_price is not None
                ):
                    unrealized = round(
                        (last_price - pos.avg_entry_price) / pos.avg_entry_price,
                        6,
                    )
                exit_plan = per_position_exit_plan(
                    avg_entry_price=pos.avg_entry_price,
                    last_price=last_price,
                    atr_pct=None,  # Status payload doesn't compute ATR; cycle payload has it.
                    stop_atr_multiple=config.risk.stop_atr_multiple,
                    target_r_multiple=config.risk.target_r_multiple,
                    time_stop_days=config.risk.time_stop_days,
                )
                positions.append(
                    {
                        "symbol": pos.symbol,
                        "sector": classify_sector(pos.symbol),
                        "qty": pos.qty,
                        "market_value": pos.market_value,
                        "avg_entry_price": pos.avg_entry_price,
                        "last_price": last_price,
                        "unrealized_pct": unrealized,
                        "exit_plan": exit_plan,
                    }
                )
        except Exception as exc:
            broker_errors.append(f"positions: {exc}")
        try:
            option_contracts = _option_contracts(broker, config)
            option_analytics = build_option_chain_analytics(
                contracts=option_contracts,
                quotes=position_quotes,
            )
            option_exposure = portfolio_option_exposure(
                positions=raw_positions,
                contracts=option_contracts,
                quotes=position_quotes,
            )
        except Exception as exc:
            broker_errors.append(f"option_analytics: {exc}")
    store = TradebotStore(config.database_path)
    store.import_cycles_jsonl(config.report_dir / "cycles.jsonl")
    latest_cycle = store.latest_cycle(broker=broker.name)
    latest_ai_cycle = store.latest_cycle(broker=broker.name, strategy="ai")

    sector_exposure: dict[str, float] = {}
    if account and positions:
        equity = float(account.get("equity") or 0) or 1.0
        for pos in positions:
            sector = pos.get("sector") or "Other"
            sector_exposure[sector] = sector_exposure.get(sector, 0.0) + float(pos.get("market_value") or 0)
        sector_exposure = {
            sector: round(value / equity, 4)
            for sector, value in sorted(sector_exposure.items(), key=lambda kv: -kv[1])
        }
    risk_state = None
    try:
        if account and "equity" in account:
            from types import SimpleNamespace
            account_obj = SimpleNamespace(**account)
            risk_state = _circuit_breaker_state(
                store=store,
                broker_name=broker.name,
                account=account_obj,
                risk=config.risk,
            )
    except Exception as exc:
        broker_errors.append(f"risk_state: {exc}")

    payload = {
        "broker": broker.name,
        "paper_only": broker.name != "alpaca" or config.alpaca.paper or config.permissions.paper_only,
        "broker_ready": not broker_errors,
        "broker_errors": broker_errors,
        "opencode_ready": not opencode_errors,
        "opencode_errors": opencode_errors,
        "opencode_model": config.opencode.model,
        "opencode_model_available": opencode_model_status["primary_available"],
        "opencode_fallback_models": config.opencode.fallback_models,
        "opencode_fallback_models_available": opencode_model_status["fallbacks_available"],
        "opencode_variant": config.opencode.variant,
        "opencode_last_used_model": _last_used_model(latest_ai_cycle),
        "autonomous": config.autonomous.__dict__,
        "account": account,
        "positions": positions,
        "option_analytics": option_analytics,
        "portfolio_option_exposure": option_exposure,
        "sector_exposure_pct": sector_exposure,
        "risk_state": risk_state,
        "risk_caps": {
            "max_position_pct": config.risk.max_position_pct,
            "max_single_name_pct": config.risk.max_single_name_pct,
            "max_sector_pct": config.risk.max_sector_pct,
            "min_positions_for_concentration": config.risk.min_positions_for_concentration,
            "risk_per_trade_pct": config.risk.risk_per_trade_pct,
            "daily_drawdown_pause_pct": config.risk.daily_drawdown_pause_pct,
            "drawdown_flat_pct": config.risk.drawdown_flat_pct,
            "loss_streak_cooldown": config.risk.loss_streak_cooldown,
            "stop_atr_multiple": config.risk.stop_atr_multiple,
            "target_r_multiple": config.risk.target_r_multiple,
        },
        "allowed_symbols": list(config.strategy.tradable_symbols),
        "permissions": config.permissions.__dict__,
        "live_trading": config.live_trading.__dict__,
        "options": config.options.__dict__,
        "market_context": config.market_context.__dict__,
        "ai_behavior": config.ai_behavior.__dict__,
        "last_cycle": _status_cycle(latest_cycle),
        "latest_ai_cycle": _status_cycle(latest_ai_cycle),
    }
    if as_json:
        print_json(payload)
    else:
        print(
            f"broker={broker.name} ready={payload['broker_ready']} "
            f"opencode={payload['opencode_ready']} symbols={','.join(payload['allowed_symbols'])}"
        )
    return 0 if payload["broker_ready"] else 1


def _status_cycle(cycle: dict | None) -> dict | None:
    if cycle is None:
        return None
    payload = dict(cycle)
    for key in [
        "ai_market_context",
        "ai_prompt_preview",
        "ai_raw_response",
        "ai_evidence",
        "ai_risk_assessment",
        "ai_data_quality",
        "ai_decision_process",
    ]:
        payload.pop(key, None)
    telemetry = payload.get("ai_telemetry")
    if isinstance(telemetry, dict):
        payload["ai_telemetry"] = {
            key: telemetry.get(key)
            for key in ["model", "variant", "fallback_used", "latency_seconds"]
            if key in telemetry
        }
    return payload


def backtest(config: AppConfig, args: argparse.Namespace) -> int:
    initial_cash = args.initial_cash if args.initial_cash is not None else config.simulated.initial_cash
    result = run_backtest(
        strategy=config.strategy,
        risk=config.risk,
        initial_cash=initial_cash,
        bar_fetcher=default_bar_fetcher(data_range=args.data_range),
        start_date=args.start_date,
        end_date=args.end_date,
        rebalance_every_days=max(1, args.rebalance_every_days),
    )
    payload = result.to_dict()
    if args.json:
        print_json(payload)
    else:
        print_backtest_summary(payload)
    return 0


def print_backtest_summary(payload: dict) -> None:
    metrics = payload.get("metrics") or {}
    print(
        f"backtest strategy={payload['strategy']} "
        f"{payload.get('start_date')}→{payload.get('end_date')} "
        f"symbols={','.join(payload.get('symbols') or [])}"
    )
    print(
        f"  equity ${payload['initial_equity']:,.0f} → ${payload['final_equity']:,.0f} "
        f"({_pct(metrics.get('total_return'))} total, {_pct(metrics.get('cagr'))} CAGR)"
    )
    print(
        f"  Sharpe={metrics.get('sharpe')} Sortino={metrics.get('sortino')} "
        f"maxDD={_pct(metrics.get('max_drawdown'))} vol={_pct(metrics.get('volatility_annual'))}"
    )
    print(
        f"  vs SPY {_pct(metrics.get('spy_return'))} (alpha {_pct(metrics.get('alpha_vs_spy'))}) · "
        f"vs QQQ {_pct(metrics.get('qqq_return'))} (alpha {_pct(metrics.get('alpha_vs_qqq'))})"
    )
    print(f"  trades={payload.get('trades')} rejected={payload.get('rejected')} days={metrics.get('trading_days')}")
    for warning in payload.get("warnings") or []:
        print(f"  warning: {warning}")


def _pct(value) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:+.2f}%"


def ai_behavior(config: AppConfig, as_json: bool, set_json: str | None) -> int:
    behavior = config.ai_behavior
    if set_json:
        raw = json.loads(set_json)
        if not isinstance(raw, dict):
            raise ValueError("--set-json must be a JSON object")
        behavior = merge_ai_behavior(behavior, raw)
        save_ai_behavior(config.ai_behavior_path, behavior)
    payload = {
        "path": str(config.ai_behavior_path),
        "behavior": behavior.__dict__,
    }
    if as_json:
        print_json(payload)
    else:
        print(f"ai_behavior path={payload['path']} preset={behavior.prompt_preset} style={behavior.style}")
    return 0


def run_daemon(args: argparse.Namespace, broker: Broker, config: AppConfig) -> int:
    cycles = 0
    config = replace(config, autonomous=_autonomous_from_args(config.autonomous, args))
    mode = args.auto_mode or config.autonomous.mode
    state = SchedulerState()
    while True:
        if mode == "smart":
            store = TradebotStore(config.database_path)
            scheduler = SmartAutoScheduler(config=config, broker=broker, store=store, state=state)
            decision = scheduler.decide()
            if args.json_events:
                print_json(decision.to_event(cycle=cycles + 1))
            if args.dry_run_scheduler:
                return 0
            if decision.decision != "run":
                time.sleep(_seconds_until(decision.next_check_at))
                continue
        elif args.dry_run_scheduler:
            if args.json_events:
                print_json(fixed_scheduler_event(args.interval_seconds, cycle=cycles + 1))
            else:
                print("scheduler decision=run reason=fixed interval mode")
            return 0
        cycles += 1
        try:
            report = run_cycle(
                broker,
                config,
                execute=args.execute,
                strategy_name=args.strategy,
                live_ack=args.i_understand_real_money_risk,
                autonomous=True,
            )
            if args.json_events:
                print_json({"event": "cycle", "cycle": cycles, "report": report.to_dict()})
            else:
                print_cycle_summary(report)
            if report.rejected:
                state.last_rejection_at = report.generated_at
        except Exception as exc:
            from datetime import UTC, datetime

            state.last_error_at = datetime.now(UTC)
            if args.json_events:
                print_json({"event": "error", "cycle": cycles, "error": str(exc)})
            else:
                raise
        if args.max_cycles and cycles >= args.max_cycles:
            return 0
        time.sleep(args.interval_seconds if mode == "fixed" else max(1, config.autonomous.min_cycle_minutes * 60))


def print_cycle_summary(report) -> None:
    print(
        f"{report.generated_at.isoformat()} broker={report.broker} mode={report.mode} "
        f"proposed={len(report.proposed)} submitted={len(report.orders)} rejected={len(report.rejected)}"
    )
    for order in report.proposed:
        protection = ""
        if order.stop_price:
            protection = f" stop=${order.stop_price:,.2f}"
            if order.take_profit_price:
                protection += f" target=${order.take_profit_price:,.2f}"
        print(
            f"  {order.side.value.upper()} {order.symbol} qty={order.qty:.6f} "
            f"limit=${order.limit_price:,.2f} notional=${order.notional:,.2f}{protection}"
        )
    for result in report.orders:
        print(f"  order {result.status}: {result.symbol} {result.broker_order_id or ''} {result.message}")
    for rejection in report.rejected:
        print(f"  rejected {rejection.intent.symbol}: {rejection.reason}")


def print_reconcile_summary(result: dict) -> None:
    print(
        f"reconcile broker={result['broker']} pending={result['pending']} "
        f"reconciled={result['reconciled']} newly_terminal={len(result.get('newly_terminal') or [])}"
    )
    for fill in result.get("fills", []):
        filled = fill.get("filled_qty") or 0
        requested = fill.get("requested_qty")
        req_suffix = f"/{requested:g}" if requested else ""
        price = fill.get("filled_avg_price")
        price_str = f"@ ${price:,.2f}" if price else "(no fill price)"
        print(
            f"  {fill['side'].upper()} {fill['symbol']} {fill['status']}: "
            f"filled {filled:g}{req_suffix} {price_str} [{fill['broker_order_id']}]"
        )
    unknown = result.get("unknown_to_broker") or []
    if unknown:
        print(f"  {len(unknown)} order(s) no longer known to broker (aged out)")


def print_history_summary(history: dict) -> None:
    points = history.get("points", [])
    summary = history.get("summary", {})
    print(
        f"history points={len(points)} cycles={summary.get('cycles', 0)} "
        f"submitted={summary.get('submitted_orders', 0)} rejected={summary.get('rejected_orders', 0)}"
    )
    if points:
        last = points[-1]
        print(
            f"latest equity=${last['equity']:,.2f} "
            f"portfolio={last['portfolio_normalized']:.2f}"
        )


def _seconds_until(value) -> float:
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    target = value.astimezone(UTC) if getattr(value, "tzinfo", None) else value.replace(tzinfo=UTC)
    return max(1, min((target - now).total_seconds(), 3600))


def _last_used_model(cycle: dict | None) -> str | None:
    if not cycle:
        return None
    telemetry = cycle.get("ai_telemetry") or {}
    if isinstance(telemetry, dict):
        return telemetry.get("model")
    return None


def _autonomous_from_args(autonomous, args: argparse.Namespace):
    updates = {}
    mappings = {
        "open_delay_minutes": "open_delay_minutes",
        "min_cycle_minutes": "min_cycle_minutes",
        "max_cycle_minutes": "max_cycle_minutes",
        "midday_min_cycle_minutes": "midday_min_cycle_minutes",
        "closing_new_risk_cutoff": "closing_new_risk_cutoff",
        "error_cooldown_minutes": "error_cooldown_minutes",
        "rejection_cooldown_minutes": "rejection_cooldown_minutes",
        "trigger_sensitivity": "trigger_sensitivity",
    }
    if args.auto_mode:
        updates["mode"] = args.auto_mode
    for arg_name, field_name in mappings.items():
        value = getattr(args, arg_name, None)
        if value is not None:
            updates[field_name] = value
    return replace(autonomous, **updates)


if __name__ == "__main__":
    raise SystemExit(main())
