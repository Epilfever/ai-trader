from __future__ import annotations

from tradebot.config import RiskConfig, StrategyConfig
from tradebot.models import Account, OrderIntent, OrderType, Position, Quote, Side


def build_rebalance_orders(
    account: Account,
    positions: list[Position],
    quotes: dict[str, Quote],
    strategy: StrategyConfig,
    risk: RiskConfig,
) -> list[OrderIntent]:
    by_symbol = {position.symbol.upper(): position for position in positions}
    orders: list[OrderIntent] = []
    investable_equity = account.equity * (1 - risk.cash_reserve_pct)

    for symbol, target_weight in sorted(strategy.target_allocations.items()):
        quote = quotes[symbol]
        current_value = by_symbol.get(symbol, Position(symbol, 0, 0)).market_value
        target_value = investable_equity * target_weight
        drift = target_value - current_value
        drift_pct = abs(drift) / account.equity if account.equity else 0
        if abs(drift) < risk.min_trade_notional:
            continue
        if drift_pct < strategy.rebalance_threshold_pct:
            continue

        side = Side.BUY if drift > 0 else Side.SELL
        reference_price = quote.ask if side == Side.BUY else quote.bid
        limit_price = _limit_price(reference_price, side, risk.price_slippage_pct)
        orders.append(
            OrderIntent(
                symbol=symbol,
                side=side,
                notional=round(abs(drift), 2),
                order_type=OrderType.LIMIT,
                limit_price=limit_price,
                reason=(
                    f"Rebalance {symbol} toward {target_weight:.1%} target; "
                    f"current ${current_value:,.2f}, target ${target_value:,.2f}"
                ),
            )
        )
    return orders


def _limit_price(reference_price: float, side: Side, slippage_pct: float) -> float:
    multiplier = 1 + slippage_pct if side == Side.BUY else 1 - slippage_pct
    return round(reference_price * multiplier, 2)

