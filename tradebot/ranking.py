"""Cross-sectional ranking + sector classification helpers.

Used to build the AI prompt's candidate table so the model can pick a
diverse, factor-informed set of names instead of falling back to a couple
of index ETFs every cycle.
"""
from __future__ import annotations

import math
from typing import Any


# Lightweight GICS-style sector map. Not exhaustive; unknown symbols fall
# into "Other". Goal is to enable sector caps + sector exposure tiles,
# not full institutional classification.
SECTOR_MAP: dict[str, str] = {
    # Broad ETFs / cash equivalents
    "SPY": "Broad Index", "VOO": "Broad Index", "IVV": "Broad Index",
    "QQQ": "Broad Index", "DIA": "Broad Index", "IWM": "Broad Index",
    "SGOV": "Cash / Short Treasury", "BIL": "Cash / Short Treasury",
    "TLT": "Long Treasury", "GLD": "Gold", "USO": "Oil",
    "UUP": "USD", "HYG": "High Yield Bond", "LQD": "Investment Grade Bond",
    # Tech
    "AAPL": "Information Technology", "MSFT": "Information Technology",
    "NVDA": "Information Technology", "AVGO": "Information Technology",
    "AMD": "Information Technology", "ADBE": "Information Technology",
    "CRM": "Information Technology", "ORCL": "Information Technology",
    "CSCO": "Information Technology", "QCOM": "Information Technology",
    "TXN": "Information Technology", "INTU": "Information Technology",
    "AMAT": "Information Technology", "PANW": "Information Technology",
    "NOW": "Information Technology", "IBM": "Information Technology",
    "ACN": "Information Technology", "PLTR": "Information Technology",
    # Communication
    "GOOGL": "Communication Services", "GOOG": "Communication Services",
    "META": "Communication Services", "NFLX": "Communication Services",
    "DIS": "Communication Services",
    # Consumer discretionary
    "AMZN": "Consumer Discretionary", "TSLA": "Consumer Discretionary",
    "HD": "Consumer Discretionary", "MCD": "Consumer Discretionary",
    "LOW": "Consumer Discretionary", "BKNG": "Consumer Discretionary",
    "TJX": "Consumer Discretionary", "UBER": "Consumer Discretionary",
    # Consumer staples
    "WMT": "Consumer Staples", "COST": "Consumer Staples",
    "PG": "Consumer Staples", "KO": "Consumer Staples",
    "PEP": "Consumer Staples", "PM": "Consumer Staples",
    # Financials
    "JPM": "Financials", "BAC": "Financials", "WFC": "Financials",
    "GS": "Financials", "MS": "Financials", "BLK": "Financials",
    "V": "Financials", "MA": "Financials", "SPGI": "Financials",
    "ADP": "Financials",
    # Healthcare
    "UNH": "Health Care", "LLY": "Health Care", "JNJ": "Health Care",
    "ABBV": "Health Care", "MRK": "Health Care", "PFE": "Health Care",
    "TMO": "Health Care", "ABT": "Health Care", "AMGN": "Health Care",
    "ELV": "Health Care", "GILD": "Health Care", "ISRG": "Health Care",
    "SYK": "Health Care",
    # Industrials
    "GE": "Industrials", "CAT": "Industrials", "DE": "Industrials",
    "RTX": "Industrials", "LMT": "Industrials", "HON": "Industrials",
    # Energy
    "XOM": "Energy", "CVX": "Energy", "COP": "Energy",
    # Materials
    "LIN": "Materials",
    # Utilities
    "NEE": "Utilities",
}


def classify_sector(symbol: str) -> str:
    """Return a sector label for a symbol; falls back to 'Other'."""
    return SECTOR_MAP.get(symbol.upper(), "Other")


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(out) or math.isinf(out):
        return None
    return out


def _zscore_series(values: list[float]) -> dict[int, float]:
    """Return a {index: zscore} map for the values that are not None.

    Robust to small samples: returns 0 for everything when stdev=0.
    """
    if not values:
        return {}
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / max(1, len(values))
    stdev = math.sqrt(variance)
    if stdev <= 0:
        return {index: 0.0 for index in range(len(values))}
    return {
        index: (value - mean) / stdev
        for index, value in enumerate(values)
    }


def build_candidate_rankings(
    *,
    symbol_context: dict[str, dict[str, Any]],
    macro_indicators: dict[str, dict[str, Any]] | None = None,
    limit: int = 12,
) -> dict[str, Any]:
    """Produce a cross-sectional ranking payload for the AI prompt.

    For each symbol in `symbol_context` we extract:
        - momentum_12_1 (skip-month 12m return)
        - twenty_day_return_pct
        - one_day_return_pct
        - zscore_close_vs_sma_20 (mean-reversion proxy)
        - realized_vol_20d_ann_pct
        - rsi_14
        - atr_pct
        - drawdown_from_60d_high
        - sector

    Then z-score each factor across the universe and produce a composite
    score that favors strong momentum, mild oversold mean-reversion, and
    low vol. The composite leans long-only (per goal: better holdings),
    while still surfacing trim/short candidates at the bottom.
    """
    rows: list[dict[str, Any]] = []
    for symbol, ctx in symbol_context.items():
        if not isinstance(ctx, dict):
            continue
        yahoo = ctx.get("yahoo_chart") or {}
        tech = ctx.get("technical_indicators") or {}
        quote = ctx.get("quote") or {}
        micro = ctx.get("microstructure") or {}
        row = {
            "symbol": symbol.upper(),
            "sector": classify_sector(symbol),
            "last_close": _safe_float(yahoo.get("last_close")) or _safe_float(quote.get("mid")),
            "momentum_12_1_pct": _safe_float(tech.get("momentum_12_1_pct")),
            "twenty_day_return_pct": _safe_float(yahoo.get("twenty_day_return_pct")),
            "five_day_return_pct": _safe_float(yahoo.get("five_day_return_pct")),
            "one_day_return_pct": _safe_float(yahoo.get("one_day_return_pct")),
            "zscore_close_vs_sma_20": _safe_float(tech.get("zscore_close_vs_sma_20")),
            "rsi_14": _safe_float(tech.get("rsi_14")),
            "realized_vol_20d_ann_pct": _safe_float(tech.get("realized_vol_20d_ann_pct")),
            "atr_pct": _safe_float(tech.get("atr_pct")),
            "drawdown_from_60d_high_pct": _safe_float(tech.get("drawdown_from_60d_high_pct")),
            "above_sma_200": tech.get("above_sma_200"),
            "trend": tech.get("trend"),
            "spread_pct": _safe_float(quote.get("spread_pct") or micro.get("spread_pct")),
        }
        rows.append(row)

    if not rows:
        return {"candidates": [], "top_buys": [], "top_trims": [], "universe_size": 0}

    # Factor z-scores across the universe.
    def factor_values(key: str) -> list[float]:
        return [row[key] for row in rows if row.get(key) is not None]

    def factor_zmap(key: str) -> dict[int, float]:
        # Map index in rows → zscore. We want the index-based map so we can
        # write zscores back to the rows; rebuild over rows[].
        clean_indices: list[int] = []
        clean_values: list[float] = []
        for index, row in enumerate(rows):
            value = row.get(key)
            if value is None:
                continue
            clean_indices.append(index)
            clean_values.append(value)
        if not clean_values:
            return {}
        zmap = _zscore_series(clean_values)
        return {clean_indices[pos]: z for pos, z in zmap.items()}

    z_mom_12_1 = factor_zmap("momentum_12_1_pct")
    z_mom_20 = factor_zmap("twenty_day_return_pct")
    z_rev_20 = factor_zmap("zscore_close_vs_sma_20")
    z_vol = factor_zmap("realized_vol_20d_ann_pct")
    z_rsi = factor_zmap("rsi_14")
    z_dd = factor_zmap("drawdown_from_60d_high_pct")

    for index, row in enumerate(rows):
        # Composite: long-side score.
        # - momentum (12-1) and 20d momentum reward trend.
        # - mild oversold (negative z vs SMA20) gives a small dip bonus.
        # - high realized vol is penalized (risk-adjusted preference).
        # - RSI extremes (<20 or >80) penalized to avoid chasing.
        # - drawdown from 60d high penalized only if extreme (<-15%).
        mom_12 = z_mom_12_1.get(index, 0.0)
        mom_20 = z_mom_20.get(index, 0.0)
        rev_20 = z_rev_20.get(index, 0.0)
        vol_z = z_vol.get(index, 0.0)
        rsi_value = row.get("rsi_14")
        rsi_penalty = 0.0
        if rsi_value is not None:
            if rsi_value > 80:
                rsi_penalty = -0.5 * (rsi_value - 80) / 20
            elif rsi_value < 20:
                rsi_penalty = -0.25 * (20 - rsi_value) / 20
        dd_value = row.get("drawdown_from_60d_high_pct")
        dd_penalty = 0.0
        if dd_value is not None and dd_value < -0.15:
            dd_penalty = max(-1.0, dd_value + 0.15)  # extra penalty beyond -15%

        composite = (
            0.45 * mom_12
            + 0.30 * mom_20
            - 0.10 * rev_20  # negative rev_20 (price < mean) is a buy hint
            - 0.20 * vol_z
            + rsi_penalty
            + dd_penalty
        )
        # Soft trend gate: bonus when above 200d SMA, penalty when below.
        if row.get("above_sma_200") is True:
            composite += 0.10
        elif row.get("above_sma_200") is False:
            composite -= 0.10
        row["composite_score"] = round(composite, 4)
        row["momentum_z"] = round(mom_12, 4)
        row["short_momentum_z"] = round(mom_20, 4)
        row["mean_reversion_z"] = round(rev_20, 4)
        row["vol_z"] = round(vol_z, 4)

    # Rank (highest composite first = strongest buy candidate).
    ranked = sorted(rows, key=lambda row: row["composite_score"], reverse=True)
    for rank, row in enumerate(ranked, start=1):
        row["rank"] = rank
        # Decile from the top: 1 = top decile, 10 = bottom decile.
        if len(ranked) > 0:
            row["decile"] = max(1, min(10, math.ceil(rank / len(ranked) * 10)))
        else:
            row["decile"] = None

    top_buys = ranked[:limit]
    top_trims = list(reversed(ranked[-limit:])) if len(ranked) > limit else []

    breadth = _compute_breadth(rows, macro_indicators or {})

    return {
        "candidates": ranked,
        "top_buys": top_buys,
        "top_trims": top_trims,
        "universe_size": len(ranked),
        "breadth": breadth,
        "sector_distribution": _sector_distribution(ranked),
    }


def _compute_breadth(
    rows: list[dict[str, Any]],
    macro_indicators: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    above_200 = [row for row in rows if row.get("above_sma_200") is True]
    below_200 = [row for row in rows if row.get("above_sma_200") is False]
    measurable = above_200 + below_200
    pct_above_200 = (
        round(len(above_200) / len(measurable), 4)
        if measurable
        else None
    )
    advancers = [row for row in rows if (row.get("one_day_return_pct") or 0) > 0]
    decliners = [row for row in rows if (row.get("one_day_return_pct") or 0) < 0]
    spy = (macro_indicators.get("SPY") or {}).get("technical_indicators") or {}
    vix_last = (macro_indicators.get("^VIX") or {}).get("yahoo_chart") or {}
    return {
        "universe_pct_above_sma_200": pct_above_200,
        "advancers": len(advancers),
        "decliners": len(decliners),
        "spy_above_sma_200": spy.get("above_sma_200"),
        "spy_distance_to_sma_200_pct": spy.get("distance_to_sma_200_pct"),
        "vix_last": vix_last.get("last_close"),
        "vix_5d_return_pct": vix_last.get("five_day_return_pct"),
    }


def _sector_distribution(rows: list[dict[str, Any]]) -> dict[str, int]:
    distribution: dict[str, int] = {}
    for row in rows:
        sector = row.get("sector") or "Other"
        distribution[sector] = distribution.get(sector, 0) + 1
    return dict(sorted(distribution.items(), key=lambda item: -item[1]))


def suggested_notional_for(
    *,
    equity: float,
    risk_per_trade_pct: float,
    atr_pct: float | None,
    last_price: float | None,
    fallback_pct: float = 0.05,
    min_notional: float = 0.0,
    max_notional: float = 0.0,
) -> float | None:
    """Volatility-targeted (ATR-anchored) suggested notional.

    Formula: notional = (equity * risk_per_trade_pct) / atr_pct.
    Reads: "we are willing to risk `risk_per_trade_pct` of equity, and
    one ATR-day of adverse move is `atr_pct`; size so an ATR-day move
    costs us that risk".

    Falls back to `equity * fallback_pct` when ATR is missing.
    """
    if equity <= 0:
        return None
    if atr_pct and atr_pct > 0:
        notional = (equity * risk_per_trade_pct) / atr_pct
    else:
        notional = equity * fallback_pct
    if min_notional > 0:
        notional = max(notional, min_notional)
    if max_notional > 0:
        notional = min(notional, max_notional)
    return round(notional, 2)


def per_position_exit_plan(
    *,
    avg_entry_price: float | None,
    last_price: float | None,
    atr_pct: float | None,
    holding_days: float | None = None,
    stop_atr_multiple: float = 2.5,
    target_r_multiple: float = 3.0,
    time_stop_days: int = 20,
) -> dict[str, Any]:
    """Suggested exit plan for an existing position.

    Returns a dict with: stop_price, target_price, current_r_multiple,
    trail_price (Chandelier-style if applicable), and a `recommendation`
    string the AI prompt can use as guidance.
    """
    if (
        avg_entry_price is None
        or last_price is None
        or avg_entry_price <= 0
        or last_price <= 0
    ):
        return {"recommendation": "no entry data"}
    pct_change = (last_price - avg_entry_price) / avg_entry_price
    atr_dollar = (atr_pct or 0) * last_price
    stop_price = (
        round(avg_entry_price - stop_atr_multiple * (atr_pct or 0) * avg_entry_price, 4)
        if atr_pct
        else None
    )
    risk_per_share = (
        abs(avg_entry_price - stop_price)
        if stop_price
        else None
    )
    target_price = (
        round(avg_entry_price + target_r_multiple * (risk_per_share or 0), 4)
        if risk_per_share
        else None
    )
    current_r = (
        round((last_price - avg_entry_price) / risk_per_share, 4)
        if risk_per_share and risk_per_share > 0
        else None
    )
    trail_price = (
        round(last_price - stop_atr_multiple * atr_dollar, 4)
        if atr_pct and atr_dollar > 0
        else None
    )

    recommendation = "hold"
    if stop_price is not None and last_price <= stop_price:
        recommendation = "stop_hit: consider closing or reducing"
    elif target_price is not None and last_price >= target_price:
        recommendation = "target_hit: consider trimming or trailing"
    elif current_r is not None and current_r <= -1.0:
        recommendation = "down 1R: tighten stop or trim"
    elif current_r is not None and current_r >= 2.0:
        recommendation = "up 2R: consider partial profit + trail"
    elif holding_days is not None and holding_days >= time_stop_days:
        recommendation = "time_stop: thesis stale, reassess"
    elif pct_change <= -0.07:
        recommendation = "down 7%+: re-validate thesis or cut"
    elif pct_change >= 0.20:
        recommendation = "up 20%+: lock in some gains"

    return {
        "avg_entry_price": round(avg_entry_price, 4),
        "last_price": round(last_price, 4),
        "pct_change": round(pct_change, 6),
        "atr_pct": atr_pct,
        "stop_price": stop_price,
        "target_price": target_price,
        "trail_price": trail_price,
        "current_r_multiple": current_r,
        "time_stop_days": time_stop_days,
        "holding_days": holding_days,
        "recommendation": recommendation,
    }
