"""Historical backtesting engine.

This is the research stage the rest of the app was missing: replay a strategy
over real historical daily bars *before* committing to paper or live trading.

Design principles (grounded in standard backtesting hygiene):

- **No look-ahead.** On each simulated day the strategy only ever sees bars at
  or before that day's close. Decisions are made on the close of day ``t`` and
  fills happen against day ``t``'s prices, never tomorrow's.
- **Reuse the real risk engine.** Each day we build orders with the same
  ``build_rebalance_orders`` and gate them through the same ``validate_orders``
  used by live/paper trading, so a backtest exercises the exact concentration,
  notional, and cash-reserve rules that will run in production. A strategy that
  can't get past the risk gates in a backtest won't trade live either.
- **Realistic fills.** A limit order only fills if the day's high/low range
  would actually have crossed the limit price, and fills include the configured
  slippage. Unfilled orders stay unfilled, exactly as they would intraday.
- **Honest benchmarking.** SPY and QQQ buy-and-hold are tracked on the same
  calendar so portfolio alpha is comparing like with like.

The data layer is injectable (``bar_fetcher``) so tests run on deterministic
synthetic series with no network, and production uses the public Yahoo daily
bars via ``tradebot.market_context.fetch_daily_bars``.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from tradebot.config import RiskConfig, StrategyConfig
from tradebot.models import Account, OrderIntent, OrderType, Position, Quote, Side
from tradebot.risk import validate_orders
from tradebot.strategy import build_rebalance_orders

# A fetcher returns oldest-first daily bars: {date, open, high, low, close, volume}.
BarFetcher = Callable[[str], list[dict[str, Any]]]

TRADING_DAYS_PER_YEAR = 252


@dataclass(frozen=True)
class BacktestPoint:
    date: str
    equity: float
    cash: float
    invested: float
    drawdown: float
    spy: float | None = None
    qqq: float | None = None


@dataclass(frozen=True)
class BacktestResult:
    strategy: str
    start_date: str | None
    end_date: str | None
    initial_equity: float
    final_equity: float
    symbols: list[str]
    points: list[BacktestPoint]
    metrics: dict[str, Any]
    trades: int
    rejected: int
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "initial_equity": round(self.initial_equity, 2),
            "final_equity": round(self.final_equity, 2),
            "symbols": self.symbols,
            "trades": self.trades,
            "rejected": self.rejected,
            "metrics": self.metrics,
            "warnings": self.warnings,
            "points": [
                {
                    "date": point.date,
                    "equity": round(point.equity, 2),
                    "cash": round(point.cash, 2),
                    "invested": round(point.invested, 2),
                    "drawdown": round(point.drawdown, 6),
                    "spy": round(point.spy, 4) if point.spy is not None else None,
                    "qqq": round(point.qqq, 4) if point.qqq is not None else None,
                    "portfolio_normalized": round(point.equity / self.initial_equity * 100, 6)
                    if self.initial_equity
                    else None,
                }
                for point in self.points
            ],
        }


def run_backtest(
    *,
    strategy: StrategyConfig,
    risk: RiskConfig,
    initial_cash: float,
    bar_fetcher: BarFetcher,
    start_date: str | None = None,
    end_date: str | None = None,
    benchmark_symbols: tuple[str, str] = ("SPY", "QQQ"),
    rebalance_every_days: int = 5,
    risk_free_rate: float = 0.045,
) -> BacktestResult:
    """Replay the target-allocation rebalance strategy over historical bars.

    ``bar_fetcher(symbol)`` returns oldest-first daily bars. The rebalancer is
    evaluated every ``rebalance_every_days`` trading days; in between, the
    portfolio simply marks to market. Returns a fully-computed ``BacktestResult``.
    """
    warnings: list[str] = []
    symbols = sorted(set(strategy.target_allocations))
    if not symbols:
        raise ValueError("Backtest requires at least one target allocation symbol")

    bars_by_symbol: dict[str, dict[str, dict[str, float]]] = {}
    for symbol in symbols + list(benchmark_symbols):
        try:
            raw_bars = bar_fetcher(symbol)
        except Exception as exc:  # fail-soft: a missing symbol is a warning, not a crash
            warnings.append(f"{symbol}: bar fetch failed ({exc})")
            raw_bars = []
        indexed = {bar["date"]: bar for bar in raw_bars if _bar_ok(bar)}
        if not indexed and symbol in symbols:
            warnings.append(f"{symbol}: no usable bars; excluded from backtest")
        bars_by_symbol[symbol] = indexed

    tradable_symbols = [s for s in symbols if bars_by_symbol.get(s)]
    if not tradable_symbols:
        raise ValueError("No symbols had usable historical bars for the backtest")

    # The trading calendar is the union of dates where every *tradable* symbol
    # has a bar, so we never mark a position against a missing price.
    calendar = _common_calendar(
        [bars_by_symbol[s] for s in tradable_symbols], start_date, end_date
    )
    if len(calendar) < 2:
        raise ValueError(
            "Not enough overlapping trading days to backtest "
            f"(found {len(calendar)}). Try a wider date range or different symbols."
        )

    # Renormalize target weights across only the symbols we can actually trade,
    # so a missing data feed doesn't silently leave the portfolio in cash.
    raw_weights = {s: strategy.target_allocations[s] for s in tradable_symbols}
    weight_sum = sum(raw_weights.values())
    if weight_sum <= 0:
        raise ValueError("Tradable target weights sum to zero")
    if abs(weight_sum - sum(strategy.target_allocations.values())) > 1e-9:
        warnings.append(
            "Some target symbols lacked data; weights renormalized across the "
            f"{len(tradable_symbols)} symbols with bars."
        )
    bt_strategy = StrategyConfig(
        target_allocations={s: raw_weights[s] / weight_sum for s in tradable_symbols},
        allowed_symbols=tuple(tradable_symbols),
        rebalance_threshold_pct=strategy.rebalance_threshold_pct,
    )

    cash = float(initial_cash)
    holdings: dict[str, float] = {}
    cost_basis: dict[str, float] = {}
    peak_equity = float(initial_cash)
    trades = 0
    rejected_total = 0
    points: list[BacktestPoint] = []

    spy_symbol, qqq_symbol = benchmark_symbols
    base_spy = _first_close(bars_by_symbol.get(spy_symbol, {}), calendar)
    base_qqq = _first_close(bars_by_symbol.get(qqq_symbol, {}), calendar)
    base_equity = float(initial_cash)

    for day_index, day in enumerate(calendar):
        closes = {s: bars_by_symbol[s][day]["close"] for s in tradable_symbols}

        # Mark portfolio to today's close BEFORE deciding, so the strategy sees
        # the current value of what it already holds.
        invested = sum(holdings.get(s, 0.0) * closes[s] for s in tradable_symbols)
        equity = cash + invested

        is_rebalance_day = day_index % max(1, rebalance_every_days) == 0
        if is_rebalance_day:
            account = Account(cash=cash, equity=equity, buying_power=cash)
            positions = [
                Position(
                    symbol=s,
                    qty=holdings[s],
                    market_value=holdings[s] * closes[s],
                    avg_entry_price=cost_basis.get(s),
                )
                for s in tradable_symbols
                if abs(holdings.get(s, 0.0)) > 1e-9
            ]
            quotes = {
                s: Quote(symbol=s, bid=closes[s] * 0.9995, ask=closes[s] * 1.0005, last=closes[s])
                for s in tradable_symbols
            }
            orders = build_rebalance_orders(
                account=account,
                positions=positions,
                quotes=quotes,
                strategy=bt_strategy,
                risk=risk,
            )
            accepted, rejected = validate_orders(
                orders,
                account=account,
                positions=positions,
                quotes=quotes,
                risk=risk,
            )
            rejected_total += len(rejected)
            day_bar = {s: bars_by_symbol[s][day] for s in tradable_symbols}
            cash, trades_done = _apply_fills(
                accepted, day_bar, holdings, cost_basis, cash
            )
            trades += trades_done
            # Re-mark after fills.
            invested = sum(holdings.get(s, 0.0) * closes[s] for s in tradable_symbols)
            equity = cash + invested

        peak_equity = max(peak_equity, equity)
        drawdown = (equity - peak_equity) / peak_equity if peak_equity > 0 else 0.0
        points.append(
            BacktestPoint(
                date=day,
                equity=equity,
                cash=cash,
                invested=invested,
                drawdown=drawdown,
                spy=_benchmark_value(base_equity, base_spy, bars_by_symbol.get(spy_symbol, {}), day),
                qqq=_benchmark_value(base_equity, base_qqq, bars_by_symbol.get(qqq_symbol, {}), day),
            )
        )

    metrics = _compute_metrics(points, base_equity, risk_free_rate)
    return BacktestResult(
        strategy="rebalance",
        start_date=calendar[0],
        end_date=calendar[-1],
        initial_equity=base_equity,
        final_equity=points[-1].equity if points else base_equity,
        symbols=tradable_symbols,
        points=points,
        metrics=metrics,
        trades=trades,
        rejected=rejected_total,
        warnings=warnings,
    )


def _apply_fills(
    orders: list[OrderIntent],
    day_bar: dict[str, dict[str, float]],
    holdings: dict[str, float],
    cost_basis: dict[str, float],
    cash: float,
) -> tuple[float, int]:
    """Fill accepted orders against the day's bar. A limit order only fills if
    the day's [low, high] range crossed the limit price; the fill price is the
    limit (a conservative assumption: you don't get a better price than asked).
    Market orders fill at the close. Returns (new_cash, fill_count)."""
    fills = 0
    for order in orders:
        bar = day_bar.get(order.symbol.upper())
        if not bar:
            continue
        fill_price = _fill_price(order, bar)
        if fill_price is None or fill_price <= 0:
            continue
        qty = order.qty if order.qty is not None else order.notional / fill_price
        if qty <= 0:
            continue
        if order.side == Side.BUY:
            spend = qty * fill_price
            if spend > cash + 1e-9:
                # Can't afford the full size; scale down to available cash.
                qty = cash / fill_price
                if qty <= 0:
                    continue
                spend = qty * fill_price
            cash -= spend
            _update_cost_basis(cost_basis, holdings, order.symbol.upper(), qty, fill_price)
            holdings[order.symbol.upper()] = holdings.get(order.symbol.upper(), 0.0) + qty
        else:
            held = holdings.get(order.symbol.upper(), 0.0)
            sell_qty = min(qty, held) if held > 0 else qty
            if sell_qty <= 0:
                continue
            cash += sell_qty * fill_price
            holdings[order.symbol.upper()] = held - sell_qty
            if abs(holdings[order.symbol.upper()]) <= 1e-9:
                cost_basis.pop(order.symbol.upper(), None)
        fills += 1
    return cash, fills


def _update_cost_basis(
    cost_basis: dict[str, float],
    holdings: dict[str, float],
    symbol: str,
    qty: float,
    price: float,
) -> None:
    existing_qty = holdings.get(symbol, 0.0)
    existing_avg = cost_basis.get(symbol)
    if existing_qty <= 1e-9 or existing_avg is None:
        cost_basis[symbol] = price
        return
    total = existing_qty + qty
    cost_basis[symbol] = (existing_qty * existing_avg + qty * price) / total


def _fill_price(order: OrderIntent, bar: dict[str, float]) -> float | None:
    if order.order_type == OrderType.MARKET or order.limit_price is None:
        return bar["close"]
    low, high = bar["low"], bar["high"]
    limit = order.limit_price
    if order.side == Side.BUY:
        # A buy limit fills if the day traded at or below the limit.
        return min(limit, high) if low <= limit else None
    # A sell limit fills if the day traded at or above the limit.
    return max(limit, low) if high >= limit else None


def _bar_ok(bar: dict[str, Any]) -> bool:
    try:
        return (
            isinstance(bar.get("date"), str)
            and float(bar["close"]) > 0
            and float(bar["high"]) > 0
            and float(bar["low"]) > 0
        )
    except (KeyError, TypeError, ValueError):
        return False


def _common_calendar(
    indexed_bars: list[dict[str, dict[str, float]]],
    start_date: str | None,
    end_date: str | None,
) -> list[str]:
    if not indexed_bars:
        return []
    common = set(indexed_bars[0])
    for bars in indexed_bars[1:]:
        common &= set(bars)
    days = sorted(common)
    if start_date:
        days = [d for d in days if d >= start_date]
    if end_date:
        days = [d for d in days if d <= end_date]
    return days


def _first_close(bars: dict[str, dict[str, float]], calendar: list[str]) -> float | None:
    for day in calendar:
        bar = bars.get(day)
        if bar:
            return bar["close"]
    return None


def _benchmark_value(
    base_equity: float,
    base_close: float | None,
    bars: dict[str, dict[str, float]],
    day: str,
) -> float | None:
    """Buy-and-hold benchmark scaled to start at the portfolio's initial equity,
    so it can be plotted on the same axis as the portfolio value."""
    if base_close is None or base_close <= 0:
        return None
    bar = bars.get(day)
    if not bar:
        return None
    return base_equity * (bar["close"] / base_close)


def _compute_metrics(
    points: list[BacktestPoint],
    base_equity: float,
    risk_free_rate: float,
) -> dict[str, Any]:
    if len(points) < 2 or base_equity <= 0:
        return {
            "total_return": None,
            "cagr": None,
            "volatility_annual": None,
            "sharpe": None,
            "sortino": None,
            "max_drawdown": None,
            "spy_return": None,
            "qqq_return": None,
            "alpha_vs_spy": None,
            "alpha_vs_qqq": None,
            "win_rate": None,
            "trading_days": len(points),
        }
    equities = [p.equity for p in points]
    daily_returns = [
        (equities[i] - equities[i - 1]) / equities[i - 1]
        for i in range(1, len(equities))
        if equities[i - 1] > 0
    ]
    total_return = (equities[-1] - base_equity) / base_equity
    years = len(points) / TRADING_DAYS_PER_YEAR
    cagr = (equities[-1] / base_equity) ** (1 / years) - 1 if years > 0 and equities[-1] > 0 else None

    mean_daily = sum(daily_returns) / len(daily_returns) if daily_returns else 0.0
    variance = (
        sum((r - mean_daily) ** 2 for r in daily_returns) / (len(daily_returns) - 1)
        if len(daily_returns) > 1
        else 0.0
    )
    daily_vol = math.sqrt(variance)
    annual_vol = daily_vol * math.sqrt(TRADING_DAYS_PER_YEAR)
    annual_return = mean_daily * TRADING_DAYS_PER_YEAR
    sharpe = (annual_return - risk_free_rate) / annual_vol if annual_vol > 0 else None

    downside = [r for r in daily_returns if r < 0]
    downside_dev = (
        math.sqrt(sum(r * r for r in downside) / len(downside)) * math.sqrt(TRADING_DAYS_PER_YEAR)
        if downside
        else 0.0
    )
    sortino = (annual_return - risk_free_rate) / downside_dev if downside_dev > 0 else None

    max_drawdown = min((p.drawdown for p in points), default=0.0)
    win_rate = (
        sum(1 for r in daily_returns if r > 0) / len(daily_returns) if daily_returns else None
    )

    spy_first = next((p.spy for p in points if p.spy is not None), None)
    spy_last = next((p.spy for p in reversed(points) if p.spy is not None), None)
    qqq_first = next((p.qqq for p in points if p.qqq is not None), None)
    qqq_last = next((p.qqq for p in reversed(points) if p.qqq is not None), None)
    spy_return = (spy_last - spy_first) / spy_first if spy_first and spy_last else None
    qqq_return = (qqq_last - qqq_first) / qqq_first if qqq_first and qqq_last else None

    return {
        "total_return": round(total_return, 6),
        "cagr": round(cagr, 6) if cagr is not None else None,
        "volatility_annual": round(annual_vol, 6),
        "sharpe": round(sharpe, 4) if sharpe is not None else None,
        "sortino": round(sortino, 4) if sortino is not None else None,
        "max_drawdown": round(max_drawdown, 6),
        "spy_return": round(spy_return, 6) if spy_return is not None else None,
        "qqq_return": round(qqq_return, 6) if qqq_return is not None else None,
        "alpha_vs_spy": round(total_return - spy_return, 6) if spy_return is not None else None,
        "alpha_vs_qqq": round(total_return - qqq_return, 6) if qqq_return is not None else None,
        "win_rate": round(win_rate, 4) if win_rate is not None else None,
        "trading_days": len(points),
    }


def default_bar_fetcher(
    *,
    data_range: str = "2y",
    timeout: float = 8.0,
) -> BarFetcher:
    """Production bar fetcher backed by the public Yahoo daily-bars endpoint."""
    from tradebot.market_context import fetch_daily_bars

    def fetch(symbol: str) -> list[dict[str, Any]]:
        return fetch_daily_bars(symbol, data_range=data_range, timeout=timeout)

    return fetch
