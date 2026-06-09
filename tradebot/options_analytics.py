from __future__ import annotations

import math
import random
from collections import defaultdict
from datetime import date, datetime
from statistics import median
from typing import Any

from tradebot.models import OptionContract, Position, Quote

DEFAULT_RISK_FREE_RATE = 0.045
TRADING_DAYS = 252
CALENDAR_DAYS = 365


def black_scholes_price(
    *,
    spot: float,
    strike: float,
    time_to_expiry: float,
    volatility: float,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    option_type: str,
) -> float:
    if spot <= 0 or strike <= 0 or time_to_expiry <= 0 or volatility <= 0:
        return max(_intrinsic_value(spot, strike, option_type), 0.0)
    d1, d2 = _d1_d2(spot, strike, time_to_expiry, volatility, risk_free_rate)
    if option_type.lower() == "put":
        return strike * math.exp(-risk_free_rate * time_to_expiry) * _norm_cdf(-d2) - spot * _norm_cdf(-d1)
    return spot * _norm_cdf(d1) - strike * math.exp(-risk_free_rate * time_to_expiry) * _norm_cdf(d2)


def black_scholes_greeks(
    *,
    spot: float,
    strike: float,
    time_to_expiry: float,
    volatility: float,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    option_type: str,
) -> dict[str, float]:
    if spot <= 0 or strike <= 0 or time_to_expiry <= 0 or volatility <= 0:
        return {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0, "rho": 0.0}
    d1, d2 = _d1_d2(spot, strike, time_to_expiry, volatility, risk_free_rate)
    pdf = _norm_pdf(d1)
    gamma = pdf / (spot * volatility * math.sqrt(time_to_expiry))
    vega = spot * pdf * math.sqrt(time_to_expiry) / 100
    if option_type.lower() == "put":
        delta = _norm_cdf(d1) - 1
        theta = (
            -(spot * pdf * volatility) / (2 * math.sqrt(time_to_expiry))
            + risk_free_rate * strike * math.exp(-risk_free_rate * time_to_expiry) * _norm_cdf(-d2)
        ) / CALENDAR_DAYS
        rho = -strike * time_to_expiry * math.exp(-risk_free_rate * time_to_expiry) * _norm_cdf(-d2) / 100
    else:
        delta = _norm_cdf(d1)
        theta = (
            -(spot * pdf * volatility) / (2 * math.sqrt(time_to_expiry))
            - risk_free_rate * strike * math.exp(-risk_free_rate * time_to_expiry) * _norm_cdf(d2)
        ) / CALENDAR_DAYS
        rho = strike * time_to_expiry * math.exp(-risk_free_rate * time_to_expiry) * _norm_cdf(d2) / 100
    return {
        "delta": round(delta, 6),
        "gamma": round(gamma, 6),
        "theta": round(theta, 6),
        "vega": round(vega, 6),
        "rho": round(rho, 6),
    }


def implied_volatility(
    *,
    option_price: float,
    spot: float,
    strike: float,
    time_to_expiry: float,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    option_type: str,
    max_iterations: int = 80,
) -> float | None:
    if option_price <= 0 or spot <= 0 or strike <= 0 or time_to_expiry <= 0:
        return None
    intrinsic = _intrinsic_value(spot, strike, option_type)
    if option_price < intrinsic:
        return None
    low, high = 0.0001, 5.0
    for _ in range(max_iterations):
        mid = (low + high) / 2
        value = black_scholes_price(
            spot=spot,
            strike=strike,
            time_to_expiry=time_to_expiry,
            volatility=mid,
            risk_free_rate=risk_free_rate,
            option_type=option_type,
        )
        if abs(value - option_price) < 0.0001:
            return round(mid, 6)
        if value > option_price:
            high = mid
        else:
            low = mid
    return round((low + high) / 2, 6)


def analyze_option_contract(
    contract: OptionContract,
    quote: Quote | None,
    *,
    as_of: date | None = None,
    realized_vol: float | None = None,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
) -> dict[str, Any]:
    spot = _spot_from_quote(quote)
    mid = option_mid(contract)
    dte = days_to_expiration(contract.expiration_date, as_of=as_of)
    time_to_expiry = max(dte / CALENDAR_DAYS, 0.0)
    input_iv = _positive(contract.implied_volatility)
    solved_iv = (
        implied_volatility(
            option_price=mid,
            spot=spot,
            strike=contract.strike_price,
            time_to_expiry=time_to_expiry,
            risk_free_rate=risk_free_rate,
            option_type=contract.option_type,
        )
        if mid and spot and time_to_expiry > 0
        else None
    )
    iv = input_iv or solved_iv or realized_vol or 0.35
    theoretical = (
        black_scholes_price(
            spot=spot,
            strike=contract.strike_price,
            time_to_expiry=time_to_expiry,
            volatility=iv,
            risk_free_rate=risk_free_rate,
            option_type=contract.option_type,
        )
        if spot and time_to_expiry > 0
        else None
    )
    model_greeks = (
        black_scholes_greeks(
            spot=spot,
            strike=contract.strike_price,
            time_to_expiry=time_to_expiry,
            volatility=iv,
            risk_free_rate=risk_free_rate,
            option_type=contract.option_type,
        )
        if spot and time_to_expiry > 0
        else {}
    )
    greeks = {
        "delta": _first_number(contract.delta, model_greeks.get("delta")),
        "gamma": _first_number(contract.gamma, model_greeks.get("gamma")),
        "theta": _first_number(contract.theta, model_greeks.get("theta")),
        "vega": _first_number(contract.vega, model_greeks.get("vega")),
        "rho": model_greeks.get("rho"),
        "source": "broker" if contract.delta is not None else "black_scholes",
    }
    edge_pct = _pct_edge(theoretical, mid)
    breakeven = _breakeven(contract, mid)
    return {
        "symbol": contract.symbol,
        "underlying": contract.underlying_symbol,
        "type": contract.option_type,
        "dte": dte,
        "moneyness": round(contract.strike_price / spot - 1, 6) if spot else None,
        "mid": round(mid, 4) if mid else None,
        "spread_pct": option_spread_pct(contract),
        "iv": round(iv, 6) if iv else None,
        "implied_volatility_input": input_iv,
        "implied_volatility_solved": solved_iv,
        "realized_vol": realized_vol,
        "iv_minus_realized": round(iv - realized_vol, 6) if iv and realized_vol else None,
        "theoretical_price": round(theoretical, 4) if theoretical is not None else None,
        "model_edge_pct": edge_pct,
        "breakeven_price": breakeven,
        "expected_move_1sd": round(spot * iv * math.sqrt(time_to_expiry), 4) if spot and iv and time_to_expiry > 0 else None,
        "greeks": greeks,
        "theta_pct_of_premium_per_day": _theta_decay_pct(greeks.get("theta"), mid),
        "gamma_risk_score": _gamma_risk_score(greeks.get("gamma"), spot, mid),
        "liquidity_score": option_liquidity_score(contract),
        "scenario": monte_carlo_option_scenario(
            contract,
            spot=spot,
            premium=mid,
            volatility=iv,
            dte=dte,
            risk_free_rate=risk_free_rate,
        ) if spot and mid and iv else {},
    }


def build_option_chain_analytics(
    *,
    contracts: list[OptionContract],
    quotes: dict[str, Quote],
    symbol_context: dict[str, dict[str, Any]] | None = None,
    as_of: date | None = None,
) -> dict[str, Any]:
    by_underlying: dict[str, list[OptionContract]] = defaultdict(list)
    for contract in contracts:
        by_underlying[contract.underlying_symbol.upper()].append(contract)

    output: dict[str, Any] = {}
    for underlying, chain in by_underlying.items():
        realized_vol = _realized_vol_from_context((symbol_context or {}).get(underlying) or {})
        contract_rows = [
            analyze_option_contract(
                contract,
                quotes.get(underlying),
                as_of=as_of,
                realized_vol=realized_vol,
            )
            for contract in chain
        ]
        output[underlying] = {
            "realized_vol": realized_vol,
            "contracts": sorted(
                contract_rows,
                key=lambda row: (
                    row.get("dte") if row.get("dte") is not None else 10_000,
                    abs(row.get("moneyness") or 0),
                    row.get("symbol") or "",
                ),
            ),
            "surface": volatility_surface_snapshot(contract_rows),
            "calibration": realized_implied_calibration(contract_rows, realized_vol),
            "stochastic_volatility": stochastic_volatility_summary(contract_rows, realized_vol),
        }
    return output


def volatility_surface_snapshot(contract_rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_expiry_type: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for row in contract_rows:
        iv = _positive(row.get("iv"))
        dte = row.get("dte")
        if iv is None or dte is None:
            continue
        by_expiry_type[(int(dte), str(row.get("type") or ""))].append(row)

    slices = []
    for (dte, option_type), rows in sorted(by_expiry_type.items()):
        ivs = [_positive(row.get("iv")) for row in rows]
        ivs = [iv for iv in ivs if iv is not None]
        moneyness = [(row.get("moneyness"), row.get("iv")) for row in rows if row.get("moneyness") is not None and row.get("iv") is not None]
        slope = _linear_slope(moneyness)
        curvature = _smile_curvature(moneyness)
        atm = min(rows, key=lambda row: abs(row.get("moneyness") or 0)) if rows else None
        slices.append(
            {
                "dte": dte,
                "type": option_type,
                "contracts": len(rows),
                "median_iv": round(median(ivs), 6) if ivs else None,
                "atm_iv": atm.get("iv") if atm else None,
                "sabr_style_skew": slope,
                "sabr_style_curvature": curvature,
            }
        )
    return {"slices": slices[:12], "surface_points": len(contract_rows)}


def realized_implied_calibration(contract_rows: list[dict[str, Any]], realized_vol: float | None) -> dict[str, Any]:
    ivs = [_positive(row.get("iv")) for row in contract_rows]
    ivs = [iv for iv in ivs if iv is not None]
    median_iv = median(ivs) if ivs else None
    premium = median_iv - realized_vol if median_iv and realized_vol else None
    return {
        "median_iv": round(median_iv, 6) if median_iv else None,
        "realized_vol": realized_vol,
        "iv_realized_premium": round(premium, 6) if premium is not None else None,
        "regime": _iv_regime(premium),
        "sample_size": len(ivs),
    }


def stochastic_volatility_summary(contract_rows: list[dict[str, Any]], realized_vol: float | None) -> dict[str, Any]:
    ivs = [_positive(row.get("iv")) for row in contract_rows]
    ivs = [iv for iv in ivs if iv is not None]
    if not ivs:
        return {"usable": False, "reason": "no implied volatility observations"}
    median_iv = median(ivs)
    vol_of_vol_proxy = _stddev(ivs)
    heston_variance_forecast = _heston_style_variance_forecast(
        current_var=median_iv * median_iv,
        long_run_var=(realized_vol or median_iv) ** 2,
        vol_of_vol=vol_of_vol_proxy,
    )
    return {
        "usable": True,
        "median_iv": round(median_iv, 6),
        "vol_of_vol_proxy": round(vol_of_vol_proxy, 6),
        "heston_style_variance_forecast": round(heston_variance_forecast, 6),
        "heston_style_vol_forecast": round(math.sqrt(max(heston_variance_forecast, 0)), 6),
        "mean_reversion_gap": round(median_iv - (realized_vol or median_iv), 6),
        "interpretation": _stochastic_vol_interpretation(median_iv, realized_vol, vol_of_vol_proxy),
    }


def portfolio_option_exposure(
    *,
    positions: list[Position],
    contracts: list[OptionContract],
    quotes: dict[str, Quote],
) -> dict[str, Any]:
    contract_map = {contract.symbol.upper(): contract for contract in contracts}
    rows = []
    totals = {"delta_dollars": 0.0, "gamma_dollars_1pct": 0.0, "theta_per_day": 0.0, "vega_per_vol_point": 0.0}
    for position in positions:
        contract = contract_map.get(position.symbol.upper())
        if not contract:
            continue
        quote = quotes.get(contract.underlying_symbol.upper())
        analytics = analyze_option_contract(contract, quote)
        greeks = analytics.get("greeks") or {}
        spot = _spot_from_quote(quote)
        qty_multiplier = position.qty * 100
        delta_dollars = (greeks.get("delta") or 0.0) * spot * qty_multiplier if spot else 0.0
        gamma_dollars = 0.5 * (greeks.get("gamma") or 0.0) * (spot * 0.01) ** 2 * qty_multiplier * 100 if spot else 0.0
        theta = (greeks.get("theta") or 0.0) * qty_multiplier
        vega = (greeks.get("vega") or 0.0) * qty_multiplier
        totals["delta_dollars"] += delta_dollars
        totals["gamma_dollars_1pct"] += gamma_dollars
        totals["theta_per_day"] += theta
        totals["vega_per_vol_point"] += vega
        rows.append(
            {
                "symbol": position.symbol,
                "underlying": contract.underlying_symbol,
                "qty": position.qty,
                "delta_dollars": round(delta_dollars, 2),
                "gamma_dollars_1pct": round(gamma_dollars, 2),
                "theta_per_day": round(theta, 2),
                "vega_per_vol_point": round(vega, 2),
                "analytics": analytics,
            }
        )
    return {
        "positions": rows,
        "total_delta_dollars": round(totals["delta_dollars"], 2),
        "total_gamma_dollars_1pct": round(totals["gamma_dollars_1pct"], 2),
        "total_theta_per_day": round(totals["theta_per_day"], 2),
        "total_vega_per_vol_point": round(totals["vega_per_vol_point"], 2),
        "net_convexity": "long_gamma" if totals["gamma_dollars_1pct"] > 0 else ("short_gamma" if totals["gamma_dollars_1pct"] < 0 else "flat"),
    }


def monte_carlo_option_scenario(
    contract: OptionContract,
    *,
    spot: float,
    premium: float,
    volatility: float,
    dte: int,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    paths: int = 600,
    seed: int = 42,
) -> dict[str, Any]:
    if spot <= 0 or premium <= 0 or volatility <= 0 or dte <= 0:
        return {}
    stable_symbol_seed = sum((index + 1) * ord(char) for index, char in enumerate(contract.symbol))
    rng = random.Random(seed + stable_symbol_seed % 10_000)
    horizon = dte / CALENDAR_DAYS
    drift = (risk_free_rate - 0.5 * volatility * volatility) * horizon
    diffusion = volatility * math.sqrt(horizon)
    returns = []
    for _ in range(paths):
        terminal = spot * math.exp(drift + diffusion * rng.gauss(0, 1))
        payoff = _intrinsic_value(terminal, contract.strike_price, contract.option_type)
        returns.append((payoff - premium) / premium)
    returns.sort()
    return {
        "paths": paths,
        "prob_profit": round(sum(1 for value in returns if value > 0) / paths, 4),
        "expected_return_pct": round(sum(returns) / paths, 6),
        "p05_return_pct": round(_quantile(returns, 0.05), 6),
        "p50_return_pct": round(_quantile(returns, 0.50), 6),
        "p95_return_pct": round(_quantile(returns, 0.95), 6),
        "prob_lose_50pct": round(sum(1 for value in returns if value <= -0.5) / paths, 4),
        "prob_expire_worthless": round(sum(1 for value in returns if value <= -0.999) / paths, 4),
    }


def days_to_expiration(expiration_date: str, *, as_of: date | None = None) -> int:
    as_of = as_of or date.today()
    try:
        expiry = date.fromisoformat(expiration_date[:10])
    except ValueError:
        return 0
    return max((expiry - as_of).days, 0)


def option_mid(contract: OptionContract) -> float | None:
    if contract.bid is not None and contract.ask is not None and contract.bid > 0 and contract.ask > 0:
        return (contract.bid + contract.ask) / 2
    for value in [contract.last, contract.close_price]:
        if value is not None and value > 0:
            return value
    return None


def option_spread_pct(contract: OptionContract) -> float | None:
    if contract.bid is None or contract.ask is None or contract.bid <= 0 or contract.ask <= 0:
        return None
    mid = (contract.bid + contract.ask) / 2
    if mid <= 0:
        return None
    return round((contract.ask - contract.bid) / mid, 6)


def option_liquidity_score(contract: OptionContract) -> float:
    score = 0.0
    spread = option_spread_pct(contract)
    if spread is not None:
        score += max(0.0, 0.45 - min(spread, 0.45))
    if contract.volume is not None:
        score += min(max(contract.volume, 0) / 1000, 0.25)
    if contract.open_interest is not None:
        score += min(max(contract.open_interest, 0) / 5000, 0.2)
    if contract.delta is not None or contract.implied_volatility is not None:
        score += 0.1
    return round(min(score, 1.0), 4)


def _d1_d2(spot: float, strike: float, time_to_expiry: float, volatility: float, risk_free_rate: float) -> tuple[float, float]:
    d1 = (math.log(spot / strike) + (risk_free_rate + 0.5 * volatility * volatility) * time_to_expiry) / (volatility * math.sqrt(time_to_expiry))
    return d1, d1 - volatility * math.sqrt(time_to_expiry)


def _norm_cdf(value: float) -> float:
    return 0.5 * (1 + math.erf(value / math.sqrt(2)))


def _norm_pdf(value: float) -> float:
    return math.exp(-0.5 * value * value) / math.sqrt(2 * math.pi)


def _intrinsic_value(spot: float, strike: float, option_type: str) -> float:
    if option_type.lower() == "put":
        return max(strike - spot, 0.0)
    return max(spot - strike, 0.0)


def _spot_from_quote(quote: Quote | None) -> float:
    if quote is None:
        return 0.0
    return quote.mid


def _positive(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 and math.isfinite(parsed) else None


def _first_number(*values: Any) -> float | None:
    for value in values:
        parsed = _positive(value)
        if parsed is not None:
            return parsed
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(parsed):
            return parsed
    return None


def _pct_edge(theoretical: float | None, observed: float | None) -> float | None:
    if theoretical is None or observed is None or observed <= 0:
        return None
    return round((theoretical - observed) / observed, 6)


def _breakeven(contract: OptionContract, premium: float | None) -> float | None:
    if premium is None:
        return None
    if contract.option_type.lower() == "put":
        return round(contract.strike_price - premium, 4)
    return round(contract.strike_price + premium, 4)


def _theta_decay_pct(theta: float | None, premium: float | None) -> float | None:
    if theta is None or premium is None or premium <= 0:
        return None
    return round(theta / premium, 6)


def _gamma_risk_score(gamma: float | None, spot: float, premium: float | None) -> float | None:
    if gamma is None or spot <= 0 or premium is None or premium <= 0:
        return None
    return round(min(abs(gamma) * spot * spot * 0.01 / premium, 1.0), 6)


def _realized_vol_from_context(context: dict[str, Any]) -> float | None:
    technicals = context.get("technical_indicators") or {}
    realized = _positive(technicals.get("realized_vol_60d_ann_pct"))
    if realized:
        return realized
    atr_pct = _positive(technicals.get("atr_pct"))
    if atr_pct:
        return round(atr_pct * math.sqrt(TRADING_DAYS), 6)
    return None


def _linear_slope(points: list[tuple[Any, Any]]) -> float | None:
    xy = [(float(x), float(y)) for x, y in points if x is not None and y is not None]
    if len(xy) < 2:
        return None
    x_mean = sum(x for x, _ in xy) / len(xy)
    y_mean = sum(y for _, y in xy) / len(xy)
    denom = sum((x - x_mean) ** 2 for x, _ in xy)
    if denom == 0:
        return None
    return round(sum((x - x_mean) * (y - y_mean) for x, y in xy) / denom, 6)


def _smile_curvature(points: list[tuple[Any, Any]]) -> float | None:
    xy = sorted((float(x), float(y)) for x, y in points if x is not None and y is not None)
    if len(xy) < 3:
        return None
    left = xy[0][1]
    center = min(xy, key=lambda item: abs(item[0]))[1]
    right = xy[-1][1]
    return round(((left + right) / 2) - center, 6)


def _iv_regime(premium: float | None) -> str:
    if premium is None:
        return "unknown"
    if premium > 0.08:
        return "implied_rich"
    if premium < -0.04:
        return "implied_cheap"
    return "balanced"


def _stddev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    avg = sum(values) / len(values)
    return math.sqrt(sum((value - avg) ** 2 for value in values) / (len(values) - 1))


def _heston_style_variance_forecast(*, current_var: float, long_run_var: float, vol_of_vol: float) -> float:
    mean_reversion_speed = 1.5
    horizon = 30 / CALENDAR_DAYS
    mean_reverted = long_run_var + (current_var - long_run_var) * math.exp(-mean_reversion_speed * horizon)
    convexity_buffer = 0.25 * vol_of_vol * vol_of_vol * horizon
    return max(mean_reverted + convexity_buffer, 0.0)


def _stochastic_vol_interpretation(median_iv: float, realized_vol: float | None, vol_of_vol: float) -> str:
    if realized_vol and median_iv > realized_vol * 1.25:
        return "options look volatility-rich; long premium needs strong directional convexity"
    if realized_vol and median_iv < realized_vol * 0.9:
        return "options look volatility-cheap; long premium may be attractive if liquidity is acceptable"
    if vol_of_vol > 0.12:
        return "surface is unstable; size down and prefer defined-risk structures"
    return "volatility surface is usable for directional option selection"


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    index = min(max(int(round((len(values) - 1) * q)), 0), len(values) - 1)
    return values[index]
