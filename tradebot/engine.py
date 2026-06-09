from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from tradebot.ai_provider import OpenCodeProvider
from tradebot.ai_strategy import build_ai_orders
from tradebot.brokers.base import Broker
from tradebot.config import AppConfig
from tradebot.live_guard import validate_live_execution
from tradebot.market_context import collect_market_context
from tradebot.models import CycleReport
from tradebot.options_analytics import build_option_chain_analytics, portfolio_option_exposure
from tradebot.persistence import TradebotStore
from tradebot.ranking import (
    build_candidate_rankings,
    classify_sector,
    per_position_exit_plan,
    suggested_notional_for,
)
from tradebot.reports import write_jsonl_report, write_manual_order_report
from tradebot.risk import validate_orders
from tradebot.strategy import build_rebalance_orders


def run_cycle(
    broker: Broker,
    config: AppConfig,
    *,
    execute: bool,
    manual_report: bool = False,
    strategy_name: str = "rebalance",
    ai_provider: OpenCodeProvider | None = None,
    live_ack: bool = False,
    autonomous: bool = False,
) -> CycleReport:
    readiness_errors = broker.validate_ready()
    if readiness_errors:
        raise RuntimeError("; ".join(readiness_errors))
    static_live_errors = validate_live_execution(
        config=config,
        broker_name=broker.name,
        execute=execute,
        strategy_name=strategy_name,
        cli_ack=live_ack,
        autonomous=autonomous,
    )
    if static_live_errors:
        raise RuntimeError("; ".join(static_live_errors))

    symbols = _symbols_for_strategy(config, strategy_name)
    account = broker.get_account()
    live_errors = validate_live_execution(
        config=config,
        broker_name=broker.name,
        execute=execute,
        strategy_name=strategy_name,
        account=account,
        cli_ack=live_ack,
        autonomous=autonomous,
    )
    if live_errors:
        raise RuntimeError("; ".join(live_errors))
    positions = broker.list_positions()
    quotes = broker.get_quotes(symbols)
    ai_decision = None
    ai_market_context = None
    store = TradebotStore(config.database_path)
    store.mark_to_market_cycles(
        broker=broker.name,
        quotes=quotes,
        evaluated_at=datetime.now(UTC),
    )
    if strategy_name == "ai":
        ai_provider = ai_provider or OpenCodeProvider(
            model=config.opencode.model,
            fallback_models=config.opencode.fallback_models,
            variant=config.opencode.variant,
            timeout_seconds=config.opencode.timeout_seconds,
            attach_url=config.opencode.attach_url,
        )
        ai_runtime_errors = ai_provider.runtime_errors()
        if ai_runtime_errors:
            raise RuntimeError("; ".join(ai_runtime_errors))
        option_contracts = _option_contracts(broker, config)
        ai_market_context = collect_market_context(
            config=config.market_context,
            broker=broker,
            symbols=symbols,
            quotes=quotes,
            option_contracts=option_contracts,
        )
        if option_contracts and not ai_market_context.get("option_analytics"):
            ai_market_context["option_analytics"] = build_option_chain_analytics(
                contracts=option_contracts,
                quotes=quotes,
                symbol_context=ai_market_context.get("symbols") or {},
            )
        if config.market_context.include_decision_memory:
            ai_market_context["decision_memory"] = _decision_memory(
                store.recent_cycles(broker=broker.name, limit=config.market_context.max_prompt_memory_items),
                store.recent_outcomes(broker=broker.name, limit=config.market_context.max_prompt_memory_items * 3),
            )
            ai_market_context["recent_outcomes"] = store.recent_outcomes(
                broker=broker.name,
                limit=config.market_context.max_prompt_memory_items * 3,
            )
        ai_market_context["portfolio_option_exposure"] = portfolio_option_exposure(
            positions=positions,
            contracts=option_contracts,
            quotes=quotes,
        )
        ai_market_context["portfolio_context"] = _portfolio_context(
            account=account,
            positions=positions,
            quotes=quotes,
            risk=config.risk,
            market_context=ai_market_context,
            store=store,
            broker_name=broker.name,
        )
        ai_market_context["candidate_rankings"] = build_candidate_rankings(
            symbol_context=ai_market_context.get("symbols") or {},
            macro_indicators=ai_market_context.get("macro_indicators") or {},
        )
        _decorate_with_suggested_notional(
            ai_market_context["candidate_rankings"],
            equity=account.equity,
            risk=config.risk,
        )
        ai_market_context["risk_state"] = _circuit_breaker_state(
            store=store,
            broker_name=broker.name,
            account=account,
            risk=config.risk,
        )
        raw_orders, ai_decision = build_ai_orders(
            account=account,
            positions=positions,
            quotes=quotes,
            strategy=config.strategy,
            risk=config.risk,
            permissions=config.permissions,
            options=config.options,
            ai_behavior=config.ai_behavior,
            provider=ai_provider,
            option_contracts=option_contracts,
            market_context=ai_market_context,
            critic_enabled=config.opencode.enable_critic,
            prompt_preview_chars=config.opencode.max_prompt_preview_chars,
        )
    else:
        raw_orders = build_rebalance_orders(
            account=account,
            positions=positions,
            quotes=quotes,
            strategy=config.strategy,
            risk=config.risk,
        )
    portfolio_state = ai_market_context if ai_market_context else None
    accepted, rejected = validate_orders(
        raw_orders,
        account=account,
        positions=positions,
        quotes=quotes,
        risk=config.risk,
        permissions=config.permissions,
        options=config.options,
        portfolio_state=portfolio_state,
    )

    results = []
    if execute:
        for order in accepted:
            results.append(broker.submit_order(order))

    report = CycleReport(
        broker=broker.name,
        mode="execute" if execute else "dry-run",
        generated_at=datetime.now(UTC),
        account=account,
        orders=results,
        rejected=rejected,
        proposed=accepted,
        strategy=strategy_name,
        ai_thesis=ai_decision.thesis if ai_decision else None,
        ai_confidence=ai_decision.confidence if ai_decision else None,
        ai_raw_response=ai_decision.raw_response if ai_decision else None,
        ai_market_context=ai_market_context,
        ai_evidence=ai_decision.evidence if ai_decision else None,
        ai_risk_assessment=ai_decision.risk_assessment if ai_decision else None,
        ai_data_quality=ai_decision.data_quality if ai_decision else None,
        ai_decision_process=ai_decision.decision_process if ai_decision else None,
        ai_critique=ai_decision.critique if ai_decision else None,
        ai_prompt_hash=(ai_decision.telemetry or {}).get("prompt_hash") if ai_decision else None,
        ai_prompt_preview=(ai_decision.telemetry or {}).get("prompt_preview") if ai_decision else None,
        ai_telemetry={
            key: value
            for key, value in (ai_decision.telemetry if ai_decision else {}).items()
            if key != "prompt_preview"
        } if ai_decision else None,
        notes=[] if execute else ["Dry run only. No orders submitted."],
    )
    write_jsonl_report(report, config.report_dir)
    store.record_cycle(report)
    _auto_snapshot(store, broker)
    if manual_report:
        write_manual_order_report(report, config.report_dir)
    return report


def _auto_snapshot(store: TradebotStore, broker: Broker) -> None:
    try:
        account = broker.get_account()
        benchmark_quotes = broker.get_quotes(["SPY", "QQQ"])
    except Exception:
        return
    try:
        store.record_snapshot(
            broker=broker.name,
            account=account,
            benchmarks=benchmark_quotes,
        )
    except Exception:
        return


def reconcile_orders(broker: Broker, config: AppConfig, *, limit: int = 200) -> dict:
    """Poll the broker for the real state of previously submitted orders and
    persist actual fills. This is what closes the gap between 'submitted' and
    'actually filled at price X' — limit orders that never filled, partial
    fills, and broker-side rejections all surface here."""
    readiness_errors = broker.validate_ready()
    if readiness_errors:
        raise RuntimeError("; ".join(readiness_errors))
    store = TradebotStore(config.database_path)
    pending = store.pending_order_ids(broker.name, limit=limit)
    if not pending:
        return {
            "broker": broker.name,
            "pending": 0,
            "reconciled": 0,
            "newly_terminal": [],
            "fills": [],
        }
    fills = broker.get_order_fills(pending)
    summary = store.apply_order_fills(broker.name, fills)
    return {
        "broker": broker.name,
        "pending": len(pending),
        "reconciled": summary["reconciled"],
        "newly_terminal": summary["newly_terminal"],
        "unknown_to_broker": sorted(set(pending) - set(fills)),
        "fills": [
            {
                "broker_order_id": fill.broker_order_id,
                "symbol": fill.symbol,
                "side": fill.side.value,
                "status": fill.status,
                "filled_qty": fill.filled_qty,
                "requested_qty": fill.requested_qty,
                "filled_avg_price": fill.filled_avg_price,
                "filled_notional": fill.filled_notional,
            }
            for fill in fills.values()
        ],
    }


def record_snapshot(broker: Broker, config: AppConfig) -> dict:
    readiness_errors = broker.validate_ready()
    if readiness_errors:
        raise RuntimeError("; ".join(readiness_errors))
    account = broker.get_account()
    benchmark_symbols = ["SPY", "QQQ"]
    quotes = broker.get_quotes(benchmark_symbols)
    snapshot = TradebotStore(config.database_path).record_snapshot(
        broker=broker.name,
        account=account,
        benchmarks=quotes,
    )
    return snapshot.__dict__


def _option_contracts(broker: Broker, config: AppConfig):
    if not config.permissions.allow_options:
        return []
    today = date.today()
    expiration_gte = today + timedelta(days=config.options.min_dte)
    expiration_lte = today + timedelta(days=config.options.max_dte)
    return broker.list_option_contracts(
        config.options.allowed_underlyings,
        expiration_date_gte=expiration_gte.isoformat(),
        expiration_date_lte=expiration_lte.isoformat(),
        limit=config.options.contract_limit,
    )


def _symbols_for_strategy(config: AppConfig, strategy_name: str) -> list[str]:
    if strategy_name != "ai":
        return sorted(config.strategy.target_allocations)
    return sorted(
        set(config.strategy.tradable_symbols)
        | set(config.strategy.target_allocations)
        | set(config.options.allowed_underlyings)
    )


def _portfolio_context(
    *,
    account,
    positions,
    quotes,
    risk=None,
    market_context: dict | None = None,
    store: TradebotStore | None = None,
    broker_name: str | None = None,
) -> dict:
    gross_exposure = sum(abs(position.market_value) for position in positions)
    net_exposure = sum(position.market_value for position in positions)
    symbol_context = (market_context or {}).get("symbols") or {}
    entry_history = _entry_history(store, broker_name) if store and broker_name else {}
    by_symbol: dict[str, dict] = {}
    sector_totals: dict[str, float] = {}
    for position in positions:
        symbol = position.symbol.upper()
        sector = classify_sector(symbol)
        sector_totals[sector] = sector_totals.get(sector, 0.0) + position.market_value
        sym_ctx = symbol_context.get(symbol) or {}
        atr_pct = ((sym_ctx.get("technical_indicators") or {}).get("atr_pct"))
        quote = quotes.get(symbol)
        last_price = quote.mid if quote else None
        avg_entry = position.avg_entry_price or entry_history.get(symbol, {}).get("avg_entry_price")
        holding_days = entry_history.get(symbol, {}).get("holding_days")
        exit_plan = per_position_exit_plan(
            avg_entry_price=avg_entry,
            last_price=last_price,
            atr_pct=atr_pct,
            holding_days=holding_days,
            stop_atr_multiple=getattr(risk, "stop_atr_multiple", 2.5) if risk else 2.5,
            target_r_multiple=getattr(risk, "target_r_multiple", 3.0) if risk else 3.0,
            time_stop_days=getattr(risk, "time_stop_days", 20) if risk else 20,
        )
        by_symbol[symbol] = {
            "market_value": position.market_value,
            "portfolio_pct": round(position.market_value / account.equity, 4) if account.equity else None,
            "sector": sector,
            "is_single_name": sector not in {
                "Broad Index", "Cash / Short Treasury", "Long Treasury",
                "USD", "Investment Grade Bond", "High Yield Bond", "Gold", "Oil",
            },
            "avg_entry_price": avg_entry,
            "last_price": last_price,
            "unrealized_pct_estimate": _unrealized_pct(position, quotes),
            "exit_plan": exit_plan,
        }

    sector_pct = {
        sector: round(value / account.equity, 4) if account.equity else None
        for sector, value in sorted(sector_totals.items(), key=lambda kv: -kv[1])
    }
    concentration = sorted(by_symbol.items(), key=lambda kv: -(kv[1]["portfolio_pct"] or 0))[:5]
    top_concentration = [
        {"symbol": sym, "portfolio_pct": data["portfolio_pct"]}
        for sym, data in concentration
    ]

    return {
        "cash_pct": round(account.cash / account.equity, 4) if account.equity else None,
        "buying_power_pct": round(account.buying_power / account.equity, 4) if account.equity else None,
        "gross_exposure_pct": round(gross_exposure / account.equity, 4) if account.equity else None,
        "net_exposure_pct": round(net_exposure / account.equity, 4) if account.equity else None,
        "estimated_beta_to_spy": _estimated_portfolio_beta(account, positions),
        "daily_var_95_pct_proxy": _daily_var_proxy(account, positions),
        "stress_loss_5pct_spy_proxy": _stress_loss_proxy(account, positions),
        "distinct_single_names": sum(
            1 for sym, data in by_symbol.items()
            if data["is_single_name"] and (data["portfolio_pct"] or 0) > 0.01
        ),
        "sector_exposure_pct": sector_pct,
        "top_concentration": top_concentration,
        "positions": by_symbol,
    }


def _entry_history(store: TradebotStore, broker_name: str) -> dict[str, dict]:
    """Best-effort lookup of original entry data per symbol from cycle history.

    Walks recent cycles in chronological order and records the earliest
    cycle in which we still hold the symbol — the most recent buy that
    persisted into now.
    """
    try:
        history = store.recent_cycles(broker=broker_name, limit=200)
    except Exception:
        return {}
    if not history:
        return {}
    history.sort(key=lambda cycle: cycle.get("generated_at") or "")
    result: dict[str, dict] = {}
    now = datetime.now(UTC)
    for cycle in history:
        generated_at = cycle.get("generated_at")
        for order in cycle.get("orders") or []:
            if not isinstance(order, dict):
                continue
            symbol = str(order.get("symbol", "")).upper()
            if not symbol:
                continue
            if str(order.get("side", "")).lower() != "buy":
                continue
            if str(order.get("status", "")).lower() not in {"filled", "accepted"}:
                continue
            if symbol in result:
                continue
            avg_price = None
            try:
                if order.get("requested_notional") and order.get("qty"):
                    avg_price = float(order["requested_notional"]) / float(order["qty"])
            except (TypeError, ValueError, ZeroDivisionError):
                avg_price = None
            holding_days = None
            try:
                ts = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=UTC)
                holding_days = round((now - ts).total_seconds() / 86400, 2)
            except (TypeError, ValueError):
                holding_days = None
            result[symbol] = {
                "avg_entry_price": avg_price,
                "first_entry_at": generated_at,
                "holding_days": holding_days,
            }
    return result


def _decorate_with_suggested_notional(
    rankings: dict,
    *,
    equity: float,
    risk,
) -> None:
    candidates = rankings.get("candidates") or []
    risk_per_trade = getattr(risk, "risk_per_trade_pct", 0.0075) if risk else 0.0075
    min_notional = getattr(risk, "min_trade_notional", 0.0) if risk else 0.0
    max_notional = getattr(risk, "max_order_notional", 0.0) if risk else 0.0
    for row in candidates:
        atr_pct = row.get("atr_pct")
        last_price = row.get("last_close")
        suggested = suggested_notional_for(
            equity=equity,
            risk_per_trade_pct=risk_per_trade,
            atr_pct=atr_pct,
            last_price=last_price,
            min_notional=min_notional,
            max_notional=max_notional,
        )
        row["suggested_notional"] = suggested


def _circuit_breaker_state(
    *,
    store: TradebotStore,
    broker_name: str,
    account,
    risk,
) -> dict:
    """Compute portfolio-level circuit breaker + cooldown state."""
    snapshots: list[dict] = []
    try:
        snapshots = store.history(broker=broker_name).get("points") or []
    except Exception:
        snapshots = []
    equities = [point.get("equity") for point in snapshots if point.get("equity") is not None]
    if equities:
        peak = max(equities + [account.equity])
        current = account.equity
        drawdown_pct = round((current - peak) / peak, 6) if peak > 0 else 0.0
    else:
        drawdown_pct = 0.0

    # Loss-streak: count consecutive most-recent cycles where the cycle's
    # account_equity finished below the previous cycle.
    loss_streak = 0
    try:
        recent = store.recent_cycles(broker=broker_name, limit=20)
        recent.sort(key=lambda cycle: cycle.get("generated_at") or "")
        prev_equity = None
        for cycle in recent:
            equity = (cycle.get("account") or {}).get("equity")
            if equity is None:
                continue
            if prev_equity is not None:
                if equity < prev_equity:
                    loss_streak += 1
                else:
                    loss_streak = 0
            prev_equity = equity
    except Exception:
        loss_streak = 0

    pause_reasons: list[str] = []
    if (
        risk.daily_drawdown_pause_pct > 0
        and drawdown_pct <= -abs(risk.daily_drawdown_pause_pct)
    ):
        pause_reasons.append(
            f"drawdown {drawdown_pct:.2%} below pause threshold "
            f"-{risk.daily_drawdown_pause_pct:.2%}"
        )
    if (
        risk.drawdown_flat_pct > 0
        and drawdown_pct <= -abs(risk.drawdown_flat_pct)
    ):
        pause_reasons.append(
            f"drawdown {drawdown_pct:.2%} below flat threshold "
            f"-{risk.drawdown_flat_pct:.2%}"
        )
    if risk.loss_streak_cooldown > 0 and loss_streak >= risk.loss_streak_cooldown:
        pause_reasons.append(
            f"loss streak {loss_streak} >= cooldown {risk.loss_streak_cooldown}"
        )

    pause_new_buys = bool(pause_reasons)
    return {
        "drawdown_from_peak_pct": drawdown_pct,
        "loss_streak": loss_streak,
        "pause_new_buys": pause_new_buys,
        "pause_reason": "; ".join(pause_reasons) if pause_reasons else None,
        "daily_drawdown_pause_pct": risk.daily_drawdown_pause_pct,
        "drawdown_flat_pct": risk.drawdown_flat_pct,
        "loss_streak_cooldown": risk.loss_streak_cooldown,
    }


def _unrealized_pct(position, quotes) -> float | None:
    if not position.avg_entry_price or position.avg_entry_price <= 0:
        return None
    quote = quotes.get(position.symbol)
    if quote is None:
        return None
    return round((quote.mid - position.avg_entry_price) / position.avg_entry_price, 4)


def _decision_memory(cycles: list[dict], outcomes: list[dict]) -> list[dict]:
    outcomes_by_cycle: dict[str, list[dict]] = {}
    for outcome in outcomes:
        outcomes_by_cycle.setdefault(outcome.get("cycle_id", ""), []).append(outcome)
    memory = []
    for cycle in cycles:
        proposed = cycle.get("proposed", [])
        rejected = cycle.get("rejected", [])
        memory.append(
            {
                "generated_at": cycle.get("generated_at"),
                "mode": cycle.get("mode"),
                "strategy": cycle.get("strategy"),
                "ai_thesis": cycle.get("ai_thesis"),
                "ai_confidence": cycle.get("ai_confidence"),
                "proposed_symbols": [order.get("symbol") for order in proposed[:6]],
                "rejected_reasons": [
                    rejection.get("reason")
                    for rejection in rejected[:4]
                    if rejection.get("reason")
                ],
                "realized_outcomes": [
                    {
                        "symbol": outcome.get("symbol"),
                        "horizon_minutes": outcome.get("horizon_minutes"),
                        "return_pct": outcome.get("return_pct"),
                        "confidence": outcome.get("confidence"),
                    }
                    for outcome in outcomes_by_cycle.get(cycle.get("_cycle_id", ""), [])[:4]
                ],
            }
        )
    return memory


def _estimated_portfolio_beta(account, positions) -> float | None:
    if not account.equity:
        return None
    beta = 0.0
    for position in positions:
        weight = position.market_value / account.equity
        beta += weight * _symbol_beta_proxy(position.symbol)
    return round(beta, 4)


def _daily_var_proxy(account, positions) -> float | None:
    if not account.equity:
        return None
    gross = sum(abs(position.market_value) for position in positions)
    return round((gross / account.equity) * 0.02 * 1.65, 4)


def _stress_loss_proxy(account, positions) -> float | None:
    if not account.equity:
        return None
    beta = _estimated_portfolio_beta(account, positions)
    if beta is None:
        return None
    return round(max(beta, 0) * 0.05, 4)


def _symbol_beta_proxy(symbol: str) -> float:
    upper = symbol.upper()
    if upper in {"SPY", "VOO", "IVV"}:
        return 1.0
    if upper in {"QQQ", "TQQQ", "AAPL", "MSFT", "NVDA", "TSLA", "META", "AMZN", "GOOGL"}:
        return 1.25
    if upper in {"IWM", "ARKK"}:
        return 1.35
    if upper in {"TLT", "GLD", "SGOV", "BIL"}:
        return -0.15 if upper == "TLT" else 0.0
    return 1.0
