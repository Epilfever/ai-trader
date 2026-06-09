from __future__ import annotations

import math

from tradebot.config import OptionsConfig, PermissionsConfig, RiskConfig
from tradebot.models import Account, AssetClass, OrderIntent, OrderType, Position, Quote, Rejection, Side
from tradebot.ranking import classify_sector


# Sectors that represent broad-index ETFs / cash — these get the looser
# `max_position_pct` cap (it's normal to hold 25% SPY). Everything else
# is treated as a single name and gets `max_single_name_pct`.
_BROAD_INDEX_SECTORS = {
    "Broad Index",
    "Cash / Short Treasury",
    "Long Treasury",
    "USD",
    "Investment Grade Bond",
    "High Yield Bond",
    "Gold",
    "Oil",
}


def _is_single_name(symbol: str) -> bool:
    return classify_sector(symbol) not in _BROAD_INDEX_SECTORS


def _sector_market_value(
    position_values: dict[str, float],
    symbol: str,
    *,
    delta: float = 0.0,
) -> float:
    """Total market value of all positions in `symbol`'s sector,
    optionally adding `delta` (a buy amount) to the target symbol.

    Broad-index ETFs are not pooled by sector — they're outside the
    single-name diversification regime.
    """
    target_sector = classify_sector(symbol)
    if target_sector in _BROAD_INDEX_SECTORS:
        return position_values.get(symbol, 0.0) + delta
    total = 0.0
    for sym, value in position_values.items():
        if classify_sector(sym) == target_sector and not classify_sector(sym) in _BROAD_INDEX_SECTORS:
            total += value
    if symbol.upper() not in position_values:
        total += delta
    else:
        total += delta
    return total


def validate_orders(
    orders: list[OrderIntent],
    account: Account,
    positions: list[Position],
    quotes: dict[str, Quote],
    risk: RiskConfig,
    permissions: PermissionsConfig | None = None,
    options: OptionsConfig | None = None,
    portfolio_state: dict | None = None,
) -> tuple[list[OrderIntent], list[Rejection]]:
    accepted: list[OrderIntent] = []
    rejected: list[Rejection] = []
    position_values = {position.symbol.upper(): position.market_value for position in positions}
    remaining_cash = account.cash
    cycle_notional = 0.0

    portfolio_state = portfolio_state or {}
    risk_state = portfolio_state.get("risk_state") if isinstance(portfolio_state.get("risk_state"), dict) else portfolio_state
    pause_new_buys = bool(risk_state.get("pause_new_buys"))
    pause_reason = risk_state.get("pause_reason") or "circuit_breaker"

    for order in orders:
        reason = _reject_reason(
            order,
            account,
            position_values,
            remaining_cash,
            cycle_notional,
            len(accepted),
            quotes,
            risk,
            permissions,
            options,
            portfolio_state=portfolio_state,
            pause_new_buys=pause_new_buys,
            pause_reason=pause_reason,
        )
        if reason:
            rejected.append(Rejection(intent=order, reason=reason))
            continue

        price = _order_unit_price(order, quotes)
        qty = _sized_quantity(order, price)
        if qty <= 0:
            rejected.append(Rejection(intent=order, reason="Order too small for one share"))
            continue
        adjusted_notional = round(qty * price, 2)
        order = OrderIntent(
            symbol=order.symbol,
            side=order.side,
            notional=adjusted_notional,
            qty=qty,
            order_type=order.order_type,
            limit_price=order.limit_price,
            reason=order.reason,
            asset_class=order.asset_class,
            option_strategy=order.option_strategy,
            underlying_symbol=order.underlying_symbol,
            invalidation_trigger=order.invalidation_trigger,
            expected_horizon_days=order.expected_horizon_days,
            stop_price=order.stop_price,
            take_profit_price=order.take_profit_price,
        )
        accepted.append(order)
        cycle_notional += order.notional
        if order.side == Side.BUY:
            remaining_cash -= order.notional
            position_values[order.symbol] = position_values.get(order.symbol, 0) + order.notional
        else:
            position_values[order.symbol] = max(
                0,
                position_values.get(order.symbol, 0) - order.notional,
            )

    return accepted, rejected


def _sized_quantity(order: OrderIntent, price: float) -> float:
    if order.asset_class == AssetClass.OPTION:
        return float(max(1, math.floor(order.qty or 1)))
    raw_qty = order.notional / price
    if order.order_type == OrderType.LIMIT:
        return float(math.floor(raw_qty))
    return round(raw_qty, 6)


def _order_unit_price(order: OrderIntent, quotes: dict[str, Quote]) -> float:
    if order.asset_class == AssetClass.OPTION:
        return float(order.limit_price or 0) * 100
    return order.limit_price or quotes[order.symbol].mid


def _reject_reason(
    order: OrderIntent,
    account: Account,
    position_values: dict[str, float],
    remaining_cash: float,
    cycle_notional: float,
    accepted_count: int,
    quotes: dict[str, Quote],
    risk: RiskConfig,
    permissions: PermissionsConfig | None,
    options: OptionsConfig | None,
    *,
    portfolio_state: dict | None = None,
    pause_new_buys: bool = False,
    pause_reason: str = "circuit_breaker",
) -> str | None:
    if not math.isfinite(order.notional) or order.notional <= 0:
        return "Order notional must be a positive finite number"
    if order.limit_price is not None and (not math.isfinite(order.limit_price) or order.limit_price <= 0):
        return "Limit price must be a positive finite number"
    if order.qty is not None and (not math.isfinite(order.qty) or order.qty <= 0):
        return "Quantity must be a positive finite number"
    permission_reason = _permission_reject_reason(order, position_values, permissions, options)
    if permission_reason:
        return permission_reason
    if order.asset_class != AssetClass.OPTION and order.symbol not in quotes:
        return f"Missing quote for {order.symbol}"
    if order.asset_class == AssetClass.OPTION and not order.limit_price:
        return "Option orders require a limit price"
    if order.notional < risk.min_trade_notional:
        return f"Order below min_trade_notional ${risk.min_trade_notional:,.2f}"
    if order.notional > risk.max_order_notional:
        return f"Order exceeds max_order_notional ${risk.max_order_notional:,.2f}"
    if risk.max_orders_per_cycle > 0 and accepted_count >= risk.max_orders_per_cycle:
        return f"Cycle exceeds max_orders_per_cycle {risk.max_orders_per_cycle}"
    if risk.max_cycle_notional > 0 and cycle_notional + order.notional > risk.max_cycle_notional:
        return f"Cycle exceeds max_cycle_notional ${risk.max_cycle_notional:,.2f}"
    if order.side == Side.BUY and not risk.allow_buys:
        return "Buys are disabled"
    if order.side == Side.SELL and not risk.allow_sells:
        return "Sells are disabled"
    if order.side == Side.BUY and pause_new_buys:
        return f"New buys paused by {pause_reason} — sells still allowed"
    if order.asset_class == AssetClass.OPTION:
        if order.side == Side.BUY:
            reserve_cash = account.equity * risk.cash_reserve_pct
            if remaining_cash - order.notional < reserve_cash:
                return f"Option buy would violate cash reserve ${reserve_cash:,.2f}"
        analytics_reason = _option_analytics_reject_reason(order, portfolio_state or {})
        if analytics_reason:
            return analytics_reason
    else:
        if order.side == Side.BUY:
            reserve_cash = account.equity * risk.cash_reserve_pct
            if remaining_cash - order.notional < reserve_cash:
                return f"Buy would violate cash reserve ${reserve_cash:,.2f}"
            future_position = position_values.get(order.symbol, 0) + order.notional
            future_pct = future_position / account.equity if account.equity else 0
            if future_pct > risk.max_position_pct:
                return f"Position would exceed max_position_pct {risk.max_position_pct:.1%}"
            # Single-name cap (per-stock) — tighter than the looser ETF cap.
            if _is_single_name(order.symbol) and risk.max_single_name_pct > 0:
                if future_pct > risk.max_single_name_pct:
                    return (
                        f"Single-name position would exceed max_single_name_pct "
                        f"{risk.max_single_name_pct:.1%}"
                    )
            # Minimum-positions floor before allowing >5% in a single name.
            if (
                risk.min_positions_for_concentration > 0
                and future_pct > 0.05
                and _is_single_name(order.symbol)
            ):
                # Count distinct non-trivial positions (>1% of equity) excluding cash.
                distinct = sum(
                    1
                    for sym, value in position_values.items()
                    if value > 0.01 * account.equity and sym != order.symbol
                )
                # +1 for the position we're about to take/grow.
                distinct_after = distinct + 1
                if distinct_after < risk.min_positions_for_concentration:
                    return (
                        f"Concentration floor: need at least "
                        f"{risk.min_positions_for_concentration} distinct positions "
                        f"before any single name >5% (currently {distinct_after})"
                    )
            # Sector cap.
            if risk.max_sector_pct > 0:
                sector_after = _sector_market_value(
                    position_values,
                    order.symbol,
                    delta=order.notional,
                )
                sector_pct = sector_after / account.equity if account.equity else 0
                if sector_pct > risk.max_sector_pct:
                    sector_label = classify_sector(order.symbol)
                    return (
                        f"Order would push {sector_label} exposure to "
                        f"{sector_pct:.1%}, above max_sector_pct "
                        f"{risk.max_sector_pct:.1%}"
                    )
        if order.side == Side.SELL and position_values.get(order.symbol, 0) <= 0:
            return "Cannot sell a symbol with no tracked position"

    if account.equity > 0:
        curr_beta = 0.0
        curr_gross = 0.0
        for sym, val in position_values.items():
            curr_beta += (val / account.equity) * _symbol_beta_proxy(sym)
            curr_gross += abs(val)
        curr_var = (curr_gross / account.equity) * 0.02 * 1.65
        curr_stress = max(curr_beta, 0.0) * 0.05

        fut_position_values = dict(position_values)
        if order.side == Side.BUY:
            fut_position_values[order.symbol] = fut_position_values.get(order.symbol, 0.0) + order.notional
        else:
            fut_position_values[order.symbol] = max(
                0.0,
                fut_position_values.get(order.symbol, 0.0) - order.notional,
            )

        fut_beta = 0.0
        fut_gross = 0.0
        for sym, val in fut_position_values.items():
            fut_beta += (val / account.equity) * _symbol_beta_proxy(sym)
            fut_gross += abs(val)
        fut_var = (fut_gross / account.equity) * 0.02 * 1.65
        fut_stress = max(fut_beta, 0.0) * 0.05

        if risk.max_portfolio_beta > 0.0:
            if abs(fut_beta) > risk.max_portfolio_beta and abs(fut_beta) > abs(curr_beta):
                return f"Order would exceed max_portfolio_beta {risk.max_portfolio_beta} (current: {curr_beta:.4f}, proposed: {fut_beta:.4f})"
        
        if risk.max_portfolio_var_pct > 0.0:
            if fut_var > risk.max_portfolio_var_pct and fut_var > curr_var:
                return f"Order would exceed max_portfolio_var_pct {risk.max_portfolio_var_pct:.2%} (current: {curr_var:.2%}, proposed: {fut_var:.2%})"

        if risk.max_stress_loss_pct > 0.0:
            if fut_stress > risk.max_stress_loss_pct and fut_stress > curr_stress:
                return f"Order would exceed max_stress_loss_pct {risk.max_stress_loss_pct:.2%} (current: {curr_stress:.2%}, proposed: {fut_stress:.2%})"

    return None


def _option_analytics_reject_reason(order: OrderIntent, portfolio_state: dict) -> str | None:
    analytics = _option_analysis_for_order(order, portfolio_state)
    if not analytics:
        return None
    liquidity = analytics.get("liquidity_score")
    try:
        if liquidity is not None and float(liquidity) < 0.25:
            return "Option analytics reject: liquidity_score below 0.25"
    except (TypeError, ValueError):
        pass
    theta_pct = analytics.get("theta_pct_of_premium_per_day")
    try:
        if theta_pct is not None and float(theta_pct) < -0.35 and order.side == Side.BUY:
            return "Option analytics reject: extreme theta decay versus premium"
    except (TypeError, ValueError):
        pass
    scenario = analytics.get("scenario") or {}
    try:
        worthless = scenario.get("prob_expire_worthless")
        edge = analytics.get("model_edge_pct")
        if (
            order.side == Side.BUY
            and worthless is not None
            and float(worthless) > 0.90
            and edge is not None
            and float(edge) < -0.25
        ):
            return "Option analytics reject: high worthless probability with negative model edge"
    except (TypeError, ValueError):
        pass
    return None


def _option_analysis_for_order(order: OrderIntent, portfolio_state: dict) -> dict | None:
    by_contract = portfolio_state.get("option_analytics_by_contract")
    if isinstance(by_contract, dict):
        row = by_contract.get(order.symbol.upper())
        if isinstance(row, dict):
            return row
    for chain in (portfolio_state.get("option_analytics") or {}).values():
        for row in chain.get("contracts") or []:
            if str(row.get("symbol", "")).upper() == order.symbol.upper():
                return row
    return None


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


def _permission_reject_reason(
    order: OrderIntent,
    position_values: dict[str, float],
    permissions: PermissionsConfig | None,
    options: OptionsConfig | None,
) -> str | None:
    if permissions is None:
        return None
    allowed_classes = {asset_class.lower() for asset_class in permissions.asset_classes}
    if order.asset_class.value not in allowed_classes:
        return f"Asset class {order.asset_class.value} is not permitted"
    if order.asset_class != AssetClass.OPTION:
        return None
    if not permissions.allow_options:
        return "Options are disabled"
    if options is None:
        return None
    underlying = (order.underlying_symbol or "").upper()
    if underlying and underlying not in {symbol.upper() for symbol in options.allowed_underlyings}:
        return f"Option underlying {underlying} is not permitted"
    if order.qty and order.qty > options.max_contracts_per_order:
        return f"Option order exceeds max_contracts_per_order {options.max_contracts_per_order}"
    if order.notional > options.max_estimated_premium_per_order:
        return f"Option order exceeds max_estimated_premium_per_order ${options.max_estimated_premium_per_order:,.2f}"
    
    strategy = (order.option_strategy or "").lower()
    is_call = "call" in strategy
    is_put = "put" in strategy
    if not is_call and not is_put:
        sym = order.symbol.upper()
        if len(sym) >= 15:
            type_char = sym[-9]
            if type_char == "C":
                is_call = True
            elif type_char == "P":
                is_put = True

    if order.side == Side.SELL and not permissions.allow_naked_options and position_values.get(order.symbol, 0) <= 0:
        return "Naked option sells are disabled"
    if order.side == Side.SELL and is_call and not options.allow_short_calls:
        return "Short calls are disabled"
    if order.side == Side.SELL and is_put and not options.allow_short_puts:
        return "Short puts are disabled"
    if order.side == Side.BUY and is_call and not options.allow_long_calls:
        return "Long calls are disabled"
    if order.side == Side.BUY and is_put and not options.allow_long_puts:
        return "Long puts are disabled"
    return None
