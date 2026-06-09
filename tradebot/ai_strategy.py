from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from tradebot.ai_provider import AITradeDecision, OpenCodeProvider
from tradebot.config import AIBehaviorConfig, OptionsConfig, PermissionsConfig, RiskConfig, StrategyConfig
from tradebot.models import Account, AssetClass, OptionContract, OrderIntent, OrderType, Position, Quote, Side
from tradebot.options_analytics import option_liquidity_score, option_mid, option_spread_pct


def build_ai_orders(
    *,
    account: Account,
    positions: list[Position],
    quotes: dict[str, Quote],
    strategy: StrategyConfig,
    risk: RiskConfig,
    permissions: PermissionsConfig,
    options: OptionsConfig,
    ai_behavior: AIBehaviorConfig,
    provider: OpenCodeProvider,
    option_contracts: list[OptionContract] | None = None,
    market_context: dict[str, Any] | None = None,
    critic_enabled: bool = True,
    prompt_preview_chars: int = 2000,
) -> tuple[list[OrderIntent], AITradeDecision]:
    prompt = _build_prompt(
        account,
        positions,
        quotes,
        strategy,
        risk,
        permissions,
        options,
        ai_behavior,
        option_contracts or [],
        market_context or {},
    )
    decision = provider.request_trade_decision(prompt)
    prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    decision.telemetry["prompt_hash"] = prompt_hash
    decision.telemetry["prompt_preview"] = prompt[:prompt_preview_chars]
    if critic_enabled and hasattr(provider, "request_trade_critique"):
        try:
            critique = provider.request_trade_critique(prompt, decision)
            decision.critique.update(
                {
                    "approved": critique.approved,
                    "stand_down": critique.stand_down,
                    "summary": critique.summary,
                    "risk_flags": critique.risk_flags,
                    "trade_adjustments": critique.trade_adjustments,
                }
            )
            decision.trades[:] = _apply_critique(decision.trades, decision.critique)
        except Exception as exc:
            decision.critique.update(
                {
                    "approved": True,
                    "stand_down": False,
                    "summary": f"Critic unavailable: {exc}",
                    "risk_flags": ["critic_unavailable"],
                    "trade_adjustments": [],
                }
            )
    candidate_atr = _candidate_atr_map(market_context or {})
    orders = _orders_from_decision(
        decision,
        set(strategy.tradable_symbols),
        quotes,
        option_contracts or [],
        risk=risk,
        candidate_atr=candidate_atr,
    )
    return orders, decision


def _candidate_atr_map(market_context: dict[str, Any]) -> dict[str, float]:
    rankings = market_context.get("candidate_rankings") or {}
    atr_by_symbol: dict[str, float] = {}
    for row in rankings.get("candidates") or []:
        symbol = str(row.get("symbol", "")).upper()
        atr_pct = row.get("atr_pct")
        if symbol and isinstance(atr_pct, (int, float)) and atr_pct > 0:
            atr_by_symbol[symbol] = float(atr_pct)
    return atr_by_symbol


def _build_prompt(
    account: Account,
    positions: list[Position],
    quotes: dict[str, Quote],
    strategy: StrategyConfig,
    risk: RiskConfig,
    permissions: PermissionsConfig,
    options: OptionsConfig,
    ai_behavior: AIBehaviorConfig,
    option_contracts: list[OptionContract],
    market_context: dict[str, Any],
) -> str:
    now = datetime.now(UTC)
    max_prompt_option_contracts = int(
        market_context.get("config", {}).get("max_prompt_option_contracts", 40)
    )
    contract_payload = _contract_payload(
        option_contracts,
        quotes,
        market_context=market_context,
        as_of_date=now.date().isoformat(),
        limit=max_prompt_option_contracts,
    )
    state = {
        "as_of": now.isoformat(),
        "as_of_date": now.date().isoformat(),
        "account": account.__dict__,
        "positions": [position.__dict__ for position in positions],
        "quotes": {
            symbol: {"bid": quote.bid, "ask": quote.ask, "mid": quote.mid}
            for symbol, quote in quotes.items()
        },
        "allowed_symbols": list(strategy.tradable_symbols),
        "target_allocations": strategy.target_allocations,
        "risk": risk.__dict__,
        "permissions": permissions.__dict__,
        "options": options.__dict__,
        "ai_behavior": ai_behavior.__dict__,
        "option_contracts": contract_payload,
        "market_context": _compact_market_context(market_context),
    }
    return (
        "<role>You are a configurable paper-trading decision engine. Follow "
        "ai_behavior.system_prompt as your current mandate, then use ai_behavior goal, "
        "risk appetite, time horizon, benchmark objective, and custom instructions.</role>\n"
        "<decision_inputs>Use state.market_context as a first-class input. It can include "
        "Alpaca clock/snapshots, portfolio exposure, quote spreads, option-chain quality, "
        "option analytics (Greeks, implied volatility, theoretical value, theta/gamma risk, "
        "Monte Carlo payoff scenarios, realized-vs-implied calibration, and volatility-surface "
        "skew), Yahoo/Stooq price history, technical indicators, macro cross-asset indicators, "
        "source-labeled news, and recent decision memory. Prefer fresh symbol-specific and "
        "cross-source evidence over broad generic headlines. Treat state.market_context.errors "
        "as uncertainty that should reduce confidence or size.</decision_inputs>\n"
        "<priority_signals>Two new payloads are CRITICAL for diversified, well-sized decisions: "
        "(1) state.market_context.candidate_rankings — a cross-sectional ranking of the entire "
        "tradable universe by composite score (momentum 12-1, 20d momentum, mean-reversion z, "
        "realized vol, RSI extremes, distance from 60d high, sma_200 filter). Each candidate "
        "carries a `decile` (1=top), `composite_score`, sector, and a vol-targeted "
        "`suggested_notional` you should default to unless you have a strong reason to deviate. "
        "PREFER higher-decile names. Diversify across sectors using "
        "candidate_rankings.sector_distribution. Use top_trims as candidates to SELL or REDUCE. "
        "(2) state.market_context.portfolio_context.positions[*].exit_plan — per-position stop, "
        "target, trail_price, current_r_multiple, holding_days, and `recommendation`. ALWAYS "
        "review existing positions before adding new ones; surface trims/sells when "
        "recommendation is stop_hit/target_hit/down 1R/up 2R/time_stop. Selling is a first-class "
        "action — losers should be cut, winners trimmed, stale theses closed.</priority_signals>\n"
        "<process>Use only the JSON state in this prompt. Do not call tools, inspect files, "
        "or fetch more data; the harness has already collected the available observations. "
        "Before proposing trades, internally rank: data quality, market regime, "
        "cross-sectional decile, sector diversification, portfolio exposure, exit_plan "
        "recommendations on each holding, prior rejections, and invalidation. Do not reveal "
        "hidden chain-of-thought; return only the compact JSON object described in "
        "<schema>.</process>\n"
        "<schema>{\"thesis\":\"short regime-aware rationale\",\"confidence\":0.0,"
        "\"recommended_action\":\"trade|abstain\","
        "\"data_quality\":{\"usable\":true,\"missing_or_stale\":[\"item\"],\"source_count\":0},"
        "\"decision_process\":{\"regime\":\"risk_on|risk_off|mixed|unclear\","
        "\"primary_signal\":\"momentum|mean_reversion|defensive|event|none\","
        "\"invalidation\":\"what would make this trade wrong\"},"
        "\"risk_assessment\":{\"portfolio_fit\":\"why sizing fits account/risk\","
        "\"liquidity\":\"spread/volume/fillability note\","
        "\"options_analytics\":\"IV/Greeks/theta/gamma/MC scenario note when options are used\","
        "\"max_loss_note\":\"plain English risk\","
        "\"diversification\":\"sector cap + concentration check\"},"
        "\"counter_argument\":\"strongest opposing case (red-team yourself)\","
        "\"portfolio_review\":[{\"symbol\":\"AAPL\",\"action\":\"hold|trim|exit\",\"reason\":\"why\"}],"
        "\"evidence\":[{\"symbol\":\"SPY\",\"source\":\"market_context\",\"summary\":\"concise evidence\"}],"
        "\"trades\":[{\"asset_class\":\"equity\",\"symbol\":\"NVDA\",\"side\":\"buy\","
        "\"notional\":7500,\"order_type\":\"limit\",\"limit_price\":123.45,\"reason\":\"why\","
        "\"invalidation_trigger\":\"price below stop_price from exit_plan or signal flip\","
        "\"stop_price\":115.00,\"take_profit_price\":140.00,"
        "\"expected_horizon_days\":10},"
        "{\"asset_class\":\"equity\",\"symbol\":\"SOMETHING\",\"side\":\"sell\","
        "\"notional\":4200,\"order_type\":\"limit\",\"limit_price\":18.50,"
        "\"reason\":\"thesis stale per exit_plan time_stop\",\"invalidation_trigger\":\"none — exit\"}]}</schema>\n"
        "<examples><good>{\"thesis\":\"Rotate from QQQ overweight into AVGO + LLY for sector "
        "diversity; momentum decile 1 with sub-2% ATR.\",\"confidence\":0.62,"
        "\"recommended_action\":\"trade\","
        "\"data_quality\":{\"usable\":true,\"missing_or_stale\":[],\"source_count\":7},"
        "\"decision_process\":{\"regime\":\"risk_on\",\"primary_signal\":\"momentum\","
        "\"invalidation\":\"QQQ closes below its 50d SMA or VIX 1d > +15%\"},"
        "\"risk_assessment\":{\"portfolio_fit\":\"each new name sized to suggested_notional\","
        "\"liquidity\":\"both names tight spread + high ADV\","
        "\"max_loss_note\":\"2.5x ATR stop ~ -3% per name\","
        "\"diversification\":\"reduces single-sector concentration from 42% to 28%\"},"
        "\"counter_argument\":\"if rate-shock returns, high-beta tech sells off harder than QQQ\","
        "\"portfolio_review\":[{\"symbol\":\"QQQ\",\"action\":\"trim\",\"reason\":\"freeing budget for single-name alpha\"}],"
        "\"evidence\":[{\"symbol\":\"AVGO\",\"source\":\"candidate_rankings.top_buys[0]\","
        "\"summary\":\"decile 1 composite 1.8, mom_z 2.1\"}],"
        "\"trades\":[{\"asset_class\":\"equity\",\"symbol\":\"QQQ\",\"side\":\"sell\","
        "\"notional\":5000,\"order_type\":\"limit\",\"limit_price\":440.0,"
        "\"reason\":\"reduce sector concentration\",\"invalidation_trigger\":\"none — diversification trim\"},"
        "{\"asset_class\":\"equity\",\"symbol\":\"AVGO\",\"side\":\"buy\","
        "\"notional\":2500,\"order_type\":\"limit\",\"limit_price\":150.0,"
        "\"reason\":\"top decile momentum + breadth confirm\","
        "\"invalidation_trigger\":\"AVGO closes below 50d SMA OR semis ETF drops -3% in 1d\","
        "\"expected_horizon_days\":15}]}</good>"
        "<bad>{\"thesis\":\"Looks good\",\"confidence\":0.9,\"recommended_action\":\"trade\","
        "\"trades\":[{\"symbol\":\"UNKNOWN\",\"side\":\"buy\",\"notional\":999999,\"reason\":\"vibes\"}]}</bad></examples>\n"
        "<token_budget>Be terse. Spend detail on actionable evidence, liquidity, greeks/IV, "
        "freshness, and invalidation. Avoid repeating raw state.</token_budget>\n"
        "<hard_rules>Equity trades must use allowed_symbols. Option trades must use one exact "
        "symbol from option_contracts. This is PAPER ONLY. Naked short calls and puts are "
        "allowed when permissions.allow_naked_options is true. Return only single-leg option "
        "orders until multi-leg execution is available. Every proposed order must be executable "
        "by the broker this cycle. Option expiration_date must be strictly greater than "
        "state.as_of_date. Only use tradable contracts. Set option limit_price near last close "
        "and equity limit_price near quote mid. For option trades, prefer contracts with "
        "liquidity_score >= 0.45, non-extreme theta_pct_of_premium_per_day, and a clear "
        "reason the scenario.prob_profit, model_edge_pct, IV-vs-realized regime, delta "
        "exposure, and gamma/theta profile are better than buying the underlying. Avoid "
        "long premium when option_analytics.calibration says implied_rich unless convexity "
        "is explicitly worth the premium. For short premium, call out tail/gamma risk and "
        "reject trades with poor liquidity. Use volatility_surface.sabr_style_skew/curvature "
        "and stochastic_volatility.heston_style_vol_forecast as risk diagnostics, not magical "
        "prediction. Size notional within risk.min_trade_notional, "
        "risk.max_order_notional, and account.buying_power. **DEFAULT to candidate's "
        "suggested_notional** for buys unless explaining why deviating. **DIVERSIFY**: do not "
        "propose multiple buys in the same sector if sector exposure already exceeds "
        "risk.max_sector_pct * 0.7 — pick a different sector instead. **SELL when warranted**: "
        "every cycle, scan portfolio_context.positions for exit_plan.recommendation other than "
        "'hold' and emit corresponding trim/exit trades. Every BUY trade MUST include an "
        "`invalidation_trigger` field — a concrete price level, signal flip, or news event "
        "that would prove the trade wrong. Every trade reason must cite the strongest relevant "
        "evidence using precise source paths such as candidate_rankings.top_buys[N], "
        "symbols.SPY.microstructure.price_vs_vwap_pct, news.<headline_hash>, or "
        "macro_regime_signals.vix_term_structure. **HONOR risk_state**: if risk_state.pause_new_buys "
        "is true, do NOT propose any BUY orders — only sells/trims. **PROTECTIVE STOPS**: for equity "
        "BUYs you may set a numeric stop_price (and optional take_profit_price) and the broker will "
        "attach a server-side stop/bracket so the position is protected between cycles. If you omit "
        "stop_price on an equity buy, the engine derives an ATR-based stop automatically. Set "
        "stop_price strictly below limit_price. Abstain is a valid, rewarded "
        "action when evidence is weak, stale, conflicting, or unfillable.</hard_rules>\n"
        "<state>\n"
        + json.dumps(state, sort_keys=True)
        + "\n</state>"
    )


def _contract_payload(
    option_contracts: list[OptionContract],
    quotes: dict[str, Quote],
    *,
    market_context: dict[str, Any],
    as_of_date: str,
    limit: int,
) -> list[dict[str, Any]]:
    analytics_by_symbol: dict[str, dict[str, Any]] = {}
    for chain in (market_context.get("option_analytics") or {}).values():
        for row in chain.get("contracts") or []:
            symbol = str(row.get("symbol") or "").upper()
            if symbol:
                analytics_by_symbol[symbol] = row

    def sort_key(contract: OptionContract) -> tuple[int, str, float, str]:
        quote = quotes.get(contract.underlying_symbol.upper())
        moneyness = abs(contract.strike_price - quote.mid) if quote else 0.0
        valid = contract.tradable and contract.expiration_date > as_of_date
        return (0 if valid else 1, contract.expiration_date, moneyness, contract.symbol)

    payload = []
    for contract in sorted(option_contracts, key=sort_key)[:limit]:
        analytics = analytics_by_symbol.get(contract.symbol.upper()) or {}
        payload.append(
            {
                "symbol": contract.symbol,
                "underlying": contract.underlying_symbol,
                "type": contract.option_type,
                "exp": contract.expiration_date,
                "strike": contract.strike_price,
                "close": contract.close_price,
                "bid": contract.bid,
                "ask": contract.ask,
                "last": contract.last,
                "mid": option_mid(contract),
                "spread_pct": option_spread_pct(contract),
                "volume": contract.volume,
                "open_interest": contract.open_interest,
                "iv": contract.implied_volatility,
                "delta": contract.delta,
                "gamma": contract.gamma,
                "theta": contract.theta,
                "vega": contract.vega,
                "tradable": contract.tradable,
                "liquidity_score": option_liquidity_score(contract),
                "analytics": {
                    "dte": analytics.get("dte"),
                    "moneyness": analytics.get("moneyness"),
                    "iv": analytics.get("iv"),
                    "iv_minus_realized": analytics.get("iv_minus_realized"),
                    "theoretical_price": analytics.get("theoretical_price"),
                    "model_edge_pct": analytics.get("model_edge_pct"),
                    "breakeven_price": analytics.get("breakeven_price"),
                    "expected_move_1sd": analytics.get("expected_move_1sd"),
                    "theta_pct_of_premium_per_day": analytics.get("theta_pct_of_premium_per_day"),
                    "gamma_risk_score": analytics.get("gamma_risk_score"),
                    "greeks": analytics.get("greeks"),
                    "scenario": analytics.get("scenario"),
                },
            }
        )
    return payload


def _compact_market_context(market_context: dict[str, Any]) -> dict[str, Any]:
    config = market_context.get("config", {}) if isinstance(market_context, dict) else {}
    max_news = int(config.get("max_prompt_news_items", 12))
    max_macro = int(config.get("max_prompt_macro_items", 6))
    symbols = market_context.get("symbols", {}) if isinstance(market_context, dict) else {}
    compact_symbols = {}
    for symbol, context in symbols.items():
        compact_symbols[symbol] = {
            "quote": context.get("quote"),
            "options": context.get("option_chain_summary"),
            "option_analytics": context.get("option_analytics"),
            "microstructure": context.get("microstructure"),
            "yahoo": context.get("yahoo_chart"),
            "technicals": context.get("technical_indicators"),
            "stooq": context.get("stooq_quote"),
        }
    alpaca = market_context.get("alpaca", {}) if isinstance(market_context, dict) else {}
    rankings = market_context.get("candidate_rankings") or {}
    compact_rankings = {
        "universe_size": rankings.get("universe_size"),
        "breadth": rankings.get("breadth"),
        "sector_distribution": rankings.get("sector_distribution"),
        "top_buys": [_compact_candidate(row) for row in (rankings.get("top_buys") or [])[:12]],
        "top_trims": [_compact_candidate(row) for row in (rankings.get("top_trims") or [])[:8]],
    }
    return {
        "generated_at": market_context.get("generated_at"),
        "sources": market_context.get("sources", [])[:20],
        "errors": market_context.get("errors", [])[:8],
        "market_regime": market_context.get("market_regime", {}),
        "macro_regime_signals": market_context.get("macro_regime_signals", {}),
        "portfolio_context": market_context.get("portfolio_context", {}),
        "risk_state": market_context.get("risk_state", {}),
        "portfolio_option_exposure": market_context.get("portfolio_option_exposure", {}),
        "option_analytics": _compact_option_analytics(market_context.get("option_analytics") or {}),
        "candidate_rankings": compact_rankings,
        "decision_memory": market_context.get("decision_memory", [])[
            : int(config.get("max_prompt_memory_items", 5))
        ],
        "alpaca": {
            "clock": alpaca.get("clock"),
            "snapshots": alpaca.get("snapshots"),
            "simulated": alpaca.get("simulated"),
            "errors": alpaca.get("errors", [])[:5],
        },
        "symbols": compact_symbols,
        "alt_data": market_context.get("alt_data", {}),
        "macro_indicators": {
            symbol: {
                "yahoo": context.get("yahoo_chart"),
                "technicals": context.get("technical_indicators"),
            }
            for symbol, context in market_context.get("macro_indicators", {}).items()
        },
        "news": [_compact_news_item(item) for item in market_context.get("news", [])[:max_news]],
        "macro_news": [
            _compact_news_item(item)
            for item in market_context.get("macro_news", [])[:max_macro]
        ],
    }


def _compact_candidate(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "symbol": row.get("symbol"),
        "sector": row.get("sector"),
        "rank": row.get("rank"),
        "decile": row.get("decile"),
        "composite_score": row.get("composite_score"),
        "momentum_z": row.get("momentum_z"),
        "short_momentum_z": row.get("short_momentum_z"),
        "mean_reversion_z": row.get("mean_reversion_z"),
        "vol_z": row.get("vol_z"),
        "momentum_12_1_pct": row.get("momentum_12_1_pct"),
        "twenty_day_return_pct": row.get("twenty_day_return_pct"),
        "rsi_14": row.get("rsi_14"),
        "atr_pct": row.get("atr_pct"),
        "drawdown_from_60d_high_pct": row.get("drawdown_from_60d_high_pct"),
        "above_sma_200": row.get("above_sma_200"),
        "suggested_notional": row.get("suggested_notional"),
    }


def _compact_option_analytics(option_analytics: dict[str, Any]) -> dict[str, Any]:
    compact = {}
    for symbol, payload in option_analytics.items():
        compact[symbol] = {
            "calibration": payload.get("calibration"),
            "stochastic_volatility": payload.get("stochastic_volatility"),
            "surface": payload.get("surface"),
            "top_contracts": [
                {
                    "symbol": row.get("symbol"),
                    "type": row.get("type"),
                    "dte": row.get("dte"),
                    "moneyness": row.get("moneyness"),
                    "iv": row.get("iv"),
                    "model_edge_pct": row.get("model_edge_pct"),
                    "liquidity_score": row.get("liquidity_score"),
                    "theta_pct_of_premium_per_day": row.get("theta_pct_of_premium_per_day"),
                    "gamma_risk_score": row.get("gamma_risk_score"),
                    "scenario": row.get("scenario"),
                }
                for row in (payload.get("contracts") or [])[:8]
            ],
        }
    return compact


def _compact_news_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": item.get("source"),
        "symbol": item.get("symbol"),
        "headline_hash": item.get("headline_hash"),
        "title": item.get("title"),
        "published_at": item.get("published_at") or item.get("published"),
        "age_minutes": item.get("age_minutes"),
        "freshness_score": item.get("freshness_score"),
        "sentiment_score": item.get("sentiment_score"),
        "materiality_score": item.get("materiality_score"),
        "entity_linked": item.get("entity_linked"),
        "source_weight": item.get("source_weight"),
    }


def _orders_from_decision(
    decision: AITradeDecision,
    allowed_symbols: set[str],
    quotes: dict[str, Quote],
    option_contracts: list[OptionContract],
    risk: RiskConfig | None = None,
    candidate_atr: dict[str, float] | None = None,
) -> list[OrderIntent]:
    orders: list[OrderIntent] = []
    contracts = {contract.symbol.upper(): contract for contract in option_contracts}
    candidate_atr = candidate_atr or {}
    for raw in decision.trades:
        if not isinstance(raw, dict):
            raise ValueError("AI trade must be an object")
        symbol = str(raw.get("symbol", "")).upper()
        asset_class = AssetClass(str(raw.get("asset_class", "option" if symbol in contracts else "equity")).lower())
        if asset_class == AssetClass.EQUITY and symbol not in allowed_symbols:
            raise ValueError(f"AI trade symbol {symbol} is not in the allowed universe")
        if asset_class == AssetClass.OPTION and symbol not in contracts:
            raise ValueError(f"AI option symbol {symbol} is not in the option contract universe")
        side = Side(str(raw.get("side", "")).lower())
        order_type = OrderType(str(raw.get("order_type", "limit")).lower())
        qty = raw.get("qty")
        notional = float(raw.get("notional", 0) or 0)
        limit_price = raw.get("limit_price")
        if asset_class == AssetClass.OPTION:
            contract = contracts[symbol]
            qty = int(float(qty or 1))
            if limit_price is None:
                limit_price = contract.close_price
            if limit_price is None:
                raise ValueError(f"AI option trade {symbol} is missing limit_price")
            notional = float(limit_price) * qty * 100
        elif limit_price is None and order_type == OrderType.LIMIT:
            quote = quotes[symbol]
            limit_price = quote.ask if side == Side.BUY else quote.bid
        invalidation = raw.get("invalidation_trigger")
        horizon = raw.get("expected_horizon_days")
        try:
            horizon_value = float(horizon) if horizon is not None else None
        except (TypeError, ValueError):
            horizon_value = None
        stop_price = _price_or_none(raw.get("stop_price"))
        take_profit_price = _price_or_none(raw.get("take_profit_price"))
        # For protective-eligible equity buys, derive an ATR stop default
        # when the model didn't supply one so the position is never left
        # naked between cycles.
        if (
            asset_class == AssetClass.EQUITY
            and side == Side.BUY
            and stop_price is None
            and limit_price
            and risk is not None
        ):
            stop_price, take_profit_price = _default_exit_levels(
                entry_price=float(limit_price),
                atr_pct=candidate_atr.get(symbol),
                risk=risk,
                existing_take_profit=take_profit_price,
            )
        orders.append(
            OrderIntent(
                symbol=symbol,
                side=side,
                notional=notional,
                qty=float(qty) if qty is not None else None,
                order_type=order_type,
                limit_price=float(limit_price) if limit_price is not None else None,
                reason=str(raw.get("reason", decision.thesis)),
                asset_class=asset_class,
                option_strategy=raw.get("option_strategy"),
                underlying_symbol=contracts[symbol].underlying_symbol if asset_class == AssetClass.OPTION else None,
                invalidation_trigger=str(invalidation) if invalidation else None,
                expected_horizon_days=horizon_value,
                stop_price=stop_price,
                take_profit_price=take_profit_price,
            )
        )
    return orders


def _price_or_none(value: Any) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    return price if price > 0 else None


def _default_exit_levels(
    *,
    entry_price: float,
    atr_pct: float | None,
    risk: RiskConfig,
    existing_take_profit: float | None,
) -> tuple[float | None, float | None]:
    """ATR-based stop + R-multiple target for an equity buy, mirroring
    per_position_exit_plan so broker brackets match the advisory plan."""
    if not atr_pct or atr_pct <= 0 or entry_price <= 0:
        return None, existing_take_profit
    stop_price = round(entry_price - risk.stop_atr_multiple * atr_pct * entry_price, 2)
    if stop_price <= 0 or stop_price >= entry_price:
        return None, existing_take_profit
    take_profit = existing_take_profit
    if take_profit is None:
        risk_per_share = entry_price - stop_price
        take_profit = round(entry_price + risk.target_r_multiple * risk_per_share, 2)
    return stop_price, take_profit


def _apply_critique(
    trades: list[dict[str, Any]],
    critique: dict[str, Any],
) -> list[dict[str, Any]]:
    if critique.get("stand_down"):
        return []
    adjustments = critique.get("trade_adjustments") or []
    remove_symbols = {
        str(item.get("symbol", "")).upper()
        for item in adjustments
        if str(item.get("action", "")).lower() == "remove"
    }
    reduce_symbols = {
        str(item.get("symbol", "")).upper()
        for item in adjustments
        if str(item.get("action", "")).lower() == "reduce"
    }
    output = []
    for trade in trades:
        symbol = str(trade.get("symbol", "")).upper()
        if symbol in remove_symbols:
            continue
        adjusted = dict(trade)
        if symbol in reduce_symbols:
            if adjusted.get("notional"):
                adjusted["notional"] = max(float(adjusted["notional"]) * 0.5, 0)
            if adjusted.get("qty"):
                adjusted["qty"] = max(int(float(adjusted["qty"]) * 0.5), 1)
            adjusted["reason"] = f"{adjusted.get('reason', '')} Critic requested reduced size.".strip()
        output.append(adjusted)
    return output

