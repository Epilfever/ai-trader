from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from io import StringIO
from typing import Any

from tradebot.config import MarketContextConfig
from tradebot.models import OptionContract, Quote
from tradebot.options_analytics import build_option_chain_analytics

JsonRequester = Callable[[str, float], Any]
TextRequester = Callable[[str, float], str]


def collect_market_context(
    *,
    config: MarketContextConfig,
    broker: Any,
    symbols: list[str],
    quotes: dict[str, Quote],
    option_contracts: list[OptionContract],
    request_json: JsonRequester | None = None,
    request_text: TextRequester | None = None,
) -> dict[str, Any]:
    symbol_universe = [symbol.upper() for symbol in symbols[: config.max_symbols]]
    context: dict[str, Any] = {
        "enabled": config.enabled,
        "generated_at": datetime.now(UTC).isoformat(),
        "config": asdict(config),
        "sources": [],
        "errors": [],
        "market_regime": _quote_regime(quotes),
        "symbols": _symbol_snapshot(symbol_universe, quotes, option_contracts),
        "portfolio_context": {},
        "macro_indicators": {},
        "macro_regime_signals": {},
        "decision_memory": [],
        "alt_data": {},
        "news": [],
        "macro_news": [],
        "alpaca": {},
        "option_analytics": {},
    }
    if not config.enabled:
        return context

    json_get = request_json or _request_json
    text_get = request_text or _request_text

    if config.include_alpaca_context and hasattr(broker, "get_market_context"):
        try:
            alpaca_context = broker.get_market_context(symbol_universe)
            if alpaca_context:
                context["alpaca"] = alpaca_context
                context["sources"].append("alpaca_market_context")
        except Exception as exc:
            context["errors"].append(f"alpaca_market_context: {exc}")
    if config.include_intraday_microstructure:
        _merge_microstructure_from_broker_context(context)

    if config.include_public_market_data:
        for symbol in symbol_universe:
            try:
                enrichment = _collect_public_quote_context(
                    symbol,
                    timeout=config.request_timeout_seconds,
                    data_range=config.technical_range,
                    include_technical_indicators=config.include_technical_indicators,
                    request_json=json_get,
                    request_text=text_get,
                )
                context["symbols"][symbol].update(enrichment)
                context["sources"].extend(enrichment.get("sources", []))
            except Exception as exc:
                context["errors"].append(f"{symbol} public_market_data: {exc}")

    if config.include_macro_indicators and config.include_public_market_data:
        macro_symbols = [symbol.upper() for symbol in config.macro_symbols[: config.max_macro_symbols]]
        for symbol in macro_symbols:
            try:
                enrichment = _collect_public_chart_context(
                    symbol,
                    timeout=config.request_timeout_seconds,
                    data_range=config.technical_range,
                    include_technical_indicators=config.include_technical_indicators,
                    request_json=json_get,
                )
                if enrichment:
                    context["macro_indicators"][symbol] = enrichment
                    context["sources"].extend(enrichment.get("sources", []))
            except Exception as exc:
                context["errors"].append(f"{symbol} macro_indicator: {exc}")
        context["macro_regime_signals"] = _macro_regime_signals(context["macro_indicators"])

    if config.include_public_alt_data:
        for symbol in symbol_universe:
            try:
                context["alt_data"][symbol] = _collect_alt_data(
                    symbol,
                    timeout=config.request_timeout_seconds,
                    request_json=json_get,
                    limit=config.max_alt_data_items_per_symbol,
                )
                if context["alt_data"][symbol]:
                    context["sources"].append("sec_edgar")
            except Exception as exc:
                context["errors"].append(f"{symbol} alt_data: {exc}")

    if config.include_public_news:
        news_items: list[dict[str, Any]] = []
        for symbol in symbol_universe:
            try:
                news_items.extend(
                    _collect_symbol_news(
                        symbol,
                        timeout=config.request_timeout_seconds,
                        request_text=text_get,
                        limit=config.max_news_items_per_symbol,
                    )
                )
            except Exception as exc:
                context["errors"].append(f"{symbol} news: {exc}")
        macro_items = _collect_macro_news(
            timeout=config.request_timeout_seconds,
            request_text=text_get,
            limit=config.max_macro_items,
            errors=context["errors"],
        )
        context["news"] = _score_and_rank_news(
            _dedupe_items(news_items, key="semantic_hash")
        )
        context["macro_news"] = _score_and_rank_news(
            _dedupe_items(macro_items, key="semantic_hash")
        )[: config.max_macro_items]
        context["sources"].extend(item["source"] for item in context["news"])
        context["sources"].extend(item["source"] for item in context["macro_news"])

    _attach_option_analytics(context, option_contracts, quotes)
    context["sources"] = sorted(set(context["sources"]))
    return context


def _quote_regime(quotes: dict[str, Quote]) -> dict[str, Any]:
    mids = [quote.mid for quote in quotes.values() if quote.mid > 0]
    spreads = [_spread_pct(quote) for quote in quotes.values() if _spread_pct(quote) is not None]
    return {
        "quote_count": len(quotes),
        "median_mid": round(_median(mids), 4) if mids else None,
        "median_spread_pct": round(_median(spreads), 4) if spreads else None,
        "wide_spread_symbols": sorted(
            quote.symbol
            for quote in quotes.values()
            if (_spread_pct(quote) or 0) > 0.01
        ),
    }


def _attach_option_analytics(
    context: dict[str, Any],
    option_contracts: list[OptionContract],
    quotes: dict[str, Quote],
) -> None:
    if not option_contracts:
        return
    try:
        analytics = build_option_chain_analytics(
            contracts=option_contracts,
            quotes=quotes,
            symbol_context=context.get("symbols") or {},
        )
        context["option_analytics"] = analytics
        for symbol, payload in analytics.items():
            if symbol in context.get("symbols", {}):
                context["symbols"][symbol]["option_analytics"] = {
                    "calibration": payload.get("calibration"),
                    "surface": payload.get("surface"),
                    "stochastic_volatility": payload.get("stochastic_volatility"),
                    "top_contracts": (payload.get("contracts") or [])[:6],
                }
        context["sources"].append("option_analytics")
    except Exception as exc:
        context["errors"].append(f"option_analytics: {exc}")


def _symbol_snapshot(
    symbols: list[str],
    quotes: dict[str, Quote],
    option_contracts: list[OptionContract],
) -> dict[str, dict[str, Any]]:
    contracts_by_underlying: dict[str, list[OptionContract]] = {}
    for contract in option_contracts:
        contracts_by_underlying.setdefault(contract.underlying_symbol.upper(), []).append(contract)

    snapshots: dict[str, dict[str, Any]] = {}
    for symbol in symbols:
        quote = quotes.get(symbol)
        contracts = contracts_by_underlying.get(symbol, [])
        expirations = sorted({contract.expiration_date for contract in contracts})
        snapshots[symbol] = {
            "quote": {
                "bid": quote.bid if quote else None,
                "ask": quote.ask if quote else None,
                "mid": quote.mid if quote else None,
                "last": quote.last if quote else None,
                "spread_pct": _spread_pct(quote) if quote else None,
            },
            "option_chain_summary": _option_chain_summary(contracts, quote),
        }
    return snapshots


def _option_chain_summary(
    contracts: list[OptionContract],
    quote: Quote | None,
) -> dict[str, Any]:
    tradable = [contract for contract in contracts if contract.tradable]
    expirations = sorted({contract.expiration_date for contract in contracts})
    spreads = [
        _spread_pct_from_prices(contract.bid, contract.ask)
        for contract in tradable
        if _spread_pct_from_prices(contract.bid, contract.ask) is not None
    ]
    iv_values = [
        contract.implied_volatility
        for contract in tradable
        if contract.implied_volatility is not None
    ]
    deltas = [contract.delta for contract in tradable if contract.delta is not None]
    volume_values = [contract.volume for contract in tradable if contract.volume is not None]
    oi_values = [
        contract.open_interest
        for contract in tradable
        if contract.open_interest is not None
    ]
    underlying_mid = quote.mid if quote else None
    atm_contracts = []
    if underlying_mid:
        atm_contracts = sorted(
            tradable,
            key=lambda contract: abs(contract.strike_price - underlying_mid),
        )[:6]
    return {
        "contracts_available": len(contracts),
        "tradable_contracts": len(tradable),
        "expirations": expirations[:8],
        "has_close_prices": any(contract.close_price for contract in contracts),
        "has_quotes": any(contract.bid is not None or contract.ask is not None for contract in contracts),
        "has_greeks": any(contract.delta is not None for contract in contracts),
        "median_spread_pct": round(_median(spreads), 4) if spreads else None,
        "median_iv": round(_median(iv_values), 4) if iv_values else None,
        "iv_rank_proxy": _rank_proxy(iv_values),
        "median_abs_delta": round(_median([abs(delta) for delta in deltas]), 4) if deltas else None,
        "total_volume": round(sum(volume_values), 2) if volume_values else None,
        "total_open_interest": round(sum(oi_values), 2) if oi_values else None,
        "atm_contracts": [
            {
                "symbol": contract.symbol,
                "type": contract.option_type,
                "exp": contract.expiration_date,
                "strike": contract.strike_price,
                "bid": contract.bid,
                "ask": contract.ask,
                "mid": _mid_from_prices(contract.bid, contract.ask, contract.last or contract.close_price),
                "iv": contract.implied_volatility,
                "delta": contract.delta,
                "volume": contract.volume,
                "open_interest": contract.open_interest,
            }
            for contract in atm_contracts
        ],
    }


def _collect_public_quote_context(
    symbol: str,
    *,
    timeout: float,
    data_range: str,
    include_technical_indicators: bool,
    request_json: JsonRequester,
    request_text: TextRequester,
) -> dict[str, Any]:
    context = _collect_public_chart_context(
        symbol,
        timeout=timeout,
        data_range=data_range,
        include_technical_indicators=include_technical_indicators,
        request_json=request_json,
    )

    stooq_url = f"https://stooq.com/q/l/?s={urllib.parse.quote(symbol.lower())}.us&i=d"
    stooq = _parse_stooq_quote(request_text(stooq_url, timeout))
    if stooq:
        context["stooq_quote"] = stooq
        context["sources"].append("stooq_quote")
    return context


def _collect_public_chart_context(
    symbol: str,
    *,
    timeout: float,
    data_range: str,
    include_technical_indicators: bool,
    request_json: JsonRequester,
) -> dict[str, Any]:
    context: dict[str, Any] = {"sources": []}
    chart_url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?"
        + urllib.parse.urlencode({"range": data_range, "interval": "1d"})
    )
    chart = request_json(chart_url, timeout)
    chart_result = (chart.get("chart", {}).get("result") or [{}])[0]
    quote_data = chart_result.get("indicators", {}).get("quote", [{}])[0]
    timestamps = chart_result.get("timestamp", [])
    raw_closes = quote_data.get("close", [])
    raw_highs = quote_data.get("high", [])
    raw_lows = quote_data.get("low", [])
    raw_volumes = quote_data.get("volume", [])
    closes: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    volumes: list[float] = []
    for index in range(len(raw_closes)):
        close_value = raw_closes[index]
        if close_value is None:
            continue
        try:
            close = float(close_value)
        except (TypeError, ValueError):
            continue
        if close <= 0:
            continue
        closes.append(close)
        high_value = raw_highs[index] if index < len(raw_highs) else None
        low_value = raw_lows[index] if index < len(raw_lows) else None
        volume_value = raw_volumes[index] if index < len(raw_volumes) else None
        try:
            highs.append(float(high_value) if high_value is not None else close)
        except (TypeError, ValueError):
            highs.append(close)
        try:
            lows.append(float(low_value) if low_value is not None else close)
        except (TypeError, ValueError):
            lows.append(close)
        try:
            volumes.append(float(volume_value) if volume_value is not None else 0.0)
        except (TypeError, ValueError):
            volumes.append(0.0)
    if not closes:
        return context
    context["yahoo_chart"] = {
        "points": len(closes),
        "last_close": closes[-1],
        "one_day_return_pct": _period_return(closes, 1),
        "five_day_return_pct": _period_return(closes, 5),
        "twenty_day_return_pct": _period_return(closes, 20),
        "avg_volume": round(sum(volumes) / len(volumes), 2) if volumes else None,
        "last_timestamp": timestamps[-1] if timestamps else None,
    }
    if include_technical_indicators:
        context["technical_indicators"] = _technical_indicators(closes, volumes, highs=highs, lows=lows)
    context["sources"].append("yahoo_chart")
    return context


def fetch_daily_bars(
    symbol: str,
    *,
    data_range: str = "2y",
    timeout: float = 8.0,
    request_json: JsonRequester | None = None,
) -> list[dict[str, Any]]:
    """Fetch dated daily OHLCV bars for one symbol from the public Yahoo chart
    endpoint, oldest-first.

    Returns a list of {date (YYYY-MM-DD), open, high, low, close, volume}.
    This is the look-ahead-safe primitive the backtester replays over: each
    bar is a single trading day, and the caller is responsible for only ever
    looking at bars at or before the day being simulated.

    Returns an empty list on any failure (the backtester reports the gap
    rather than crashing).
    """
    json_get = request_json or _request_json
    chart_url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?"
        + urllib.parse.urlencode({"range": data_range, "interval": "1d"})
    )
    chart = json_get(chart_url, timeout)
    chart_result = (chart.get("chart", {}).get("result") or [{}])[0]
    quote_data = chart_result.get("indicators", {}).get("quote", [{}])[0]
    timestamps = chart_result.get("timestamp", []) or []
    raw_opens = quote_data.get("open", []) or []
    raw_highs = quote_data.get("high", []) or []
    raw_lows = quote_data.get("low", []) or []
    raw_closes = quote_data.get("close", []) or []
    raw_volumes = quote_data.get("volume", []) or []
    bars: list[dict[str, Any]] = []
    for index in range(len(raw_closes)):
        close = _coerce_positive_float(raw_closes[index])
        if close is None:
            continue
        timestamp = timestamps[index] if index < len(timestamps) else None
        if timestamp is None:
            continue
        bar_date = datetime.fromtimestamp(int(timestamp), tz=UTC).date().isoformat()
        open_price = _coerce_positive_float(raw_opens[index] if index < len(raw_opens) else None) or close
        high = _coerce_positive_float(raw_highs[index] if index < len(raw_highs) else None) or close
        low = _coerce_positive_float(raw_lows[index] if index < len(raw_lows) else None) or close
        volume = _coerce_positive_float(raw_volumes[index] if index < len(raw_volumes) else None) or 0.0
        bars.append(
            {
                "date": bar_date,
                "open": open_price,
                "high": max(high, close, open_price),
                "low": min(low, close, open_price),
                "close": close,
                "volume": volume,
            }
        )
    return bars


def _coerce_positive_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 and math.isfinite(parsed) else None


def _merge_microstructure_from_broker_context(context: dict[str, Any]) -> None:
    alpaca = context.get("alpaca") or {}
    snapshots = alpaca.get("snapshots") or {}
    intraday = alpaca.get("intraday") or {}
    trades = alpaca.get("trades") or {}
    clock = alpaca.get("clock") or {}
    minutes_until_close = _minutes_until(clock.get("next_close"), context.get("generated_at"))
    for symbol, symbol_context in context.get("symbols", {}).items():
        snapshot = snapshots.get(symbol) or {}
        bars = intraday.get(symbol, {}).get("bars") or []
        trade_prints = trades.get(symbol, {}).get("prints") or []
        microstructure = _microstructure_features(
            snapshot=snapshot,
            bars=bars,
            trade_prints=trade_prints,
            minutes_until_close=minutes_until_close,
        )
        if microstructure:
            symbol_context["microstructure"] = microstructure


def _microstructure_features(
    *,
    snapshot: dict[str, Any],
    bars: list[dict[str, Any]],
    trade_prints: list[dict[str, Any]],
    minutes_until_close: float | None,
) -> dict[str, Any]:
    latest_bid = _float_or_none(snapshot.get("latest_quote_bid"))
    latest_ask = _float_or_none(snapshot.get("latest_quote_ask"))
    latest_trade = _float_or_none(snapshot.get("latest_trade_price"))
    latest_volume = _float_or_none(snapshot.get("daily_volume"))
    vwap = _vwap(bars)
    current = latest_trade or _float_or_none(snapshot.get("daily_close"))
    quote_mid = _mid_from_prices(latest_bid, latest_ask, latest_trade)
    trade_sizes = [_float_or_none(item.get("size") or item.get("s")) for item in trade_prints]
    trade_sizes = [value for value in trade_sizes if value is not None]
    return {
        "quote_mid": quote_mid,
        "spread_pct": _spread_pct_from_prices(latest_bid, latest_ask),
        "vwap": vwap,
        "price_vs_vwap_pct": _pct_change(vwap, current) if vwap and current else None,
        "bars_observed": len(bars),
        "last_5m_return_pct": _bar_return(bars, 5),
        "last_30m_return_pct": _bar_return(bars, 30),
        "intraday_volume": latest_volume,
        "trade_prints_observed": len(trade_prints),
        "avg_trade_size": round(_mean(trade_sizes), 2) if trade_sizes else None,
        "minutes_until_close": minutes_until_close,
        "time_of_day": _time_of_day_bucket(minutes_until_close),
    }


def _macro_regime_signals(macro: dict[str, dict[str, Any]]) -> dict[str, Any]:
    closes = {
        symbol: (context.get("yahoo_chart") or {}).get("last_close")
        for symbol, context in macro.items()
    }
    signals = {
        "vix_level": closes.get("^VIX"),
        "vix3m_level": closes.get("^VIX3M"),
        "vix_term_structure": _safe_ratio(closes.get("^VIX"), closes.get("^VIX3M")),
        "vvix_level": closes.get("^VVIX"),
        "hyg_lqd_ratio": _safe_ratio(closes.get("HYG"), closes.get("LQD")),
        "ten_year_yield_proxy": closes.get("^TNX"),
        "three_month_yield_proxy": closes.get("^IRX"),
        "yield_curve_10y_3m_proxy": _safe_subtract(closes.get("^TNX"), closes.get("^IRX")),
        "spy_qqq_ratio": _safe_ratio(closes.get("SPY"), closes.get("QQQ")),
        "risk_asset_momentum": _risk_asset_momentum(macro),
    }
    vix_ratio = signals["vix_term_structure"]
    credit_ratio = signals["hyg_lqd_ratio"]
    if vix_ratio and vix_ratio > 1:
        signals["vol_regime"] = "backwardation_risk_off"
    elif vix_ratio:
        signals["vol_regime"] = "contango_risk_on"
    else:
        signals["vol_regime"] = "unknown"
    signals["credit_regime"] = "improving" if credit_ratio and credit_ratio > 0 else "unknown"
    return signals


def _risk_asset_momentum(macro: dict[str, dict[str, Any]]) -> dict[str, Any]:
    output = {}
    for symbol in ["SPY", "QQQ", "IWM", "HYG", "TLT", "GLD"]:
        chart = (macro.get(symbol) or {}).get("yahoo_chart") or {}
        if chart:
            output[symbol] = {
                "one_day_return_pct": chart.get("one_day_return_pct"),
                "five_day_return_pct": chart.get("five_day_return_pct"),
                "twenty_day_return_pct": chart.get("twenty_day_return_pct"),
            }
    return output


def _collect_alt_data(
    symbol: str,
    *,
    timeout: float,
    request_json: JsonRequester,
    limit: int,
) -> dict[str, Any]:
    company = _sec_company_for_symbol(symbol, timeout=timeout, request_json=request_json)
    if not company:
        return {}
    cik = str(company["cik"]).zfill(10)
    submissions = request_json(f"https://data.sec.gov/submissions/CIK{cik}.json", timeout)
    recent = submissions.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])[:50]
    dates = recent.get("filingDate", [])[:50]
    accession_numbers = recent.get("accessionNumber", [])[:50]
    primary_docs = recent.get("primaryDocument", [])[:50]
    material_forms = {"8-K", "4", "13D", "13G", "10-Q", "10-K", "S-1"}
    filings = []
    for form, filing_date, accession, doc in zip(forms, dates, accession_numbers, primary_docs, strict=False):
        if form not in material_forms:
            continue
        filings.append(
            {
                "source": "sec_edgar",
                "symbol": symbol,
                "cik": cik,
                "form": form,
                "filing_date": filing_date,
                "accession": accession,
                "document": doc,
                "materiality_score": _filing_materiality(form),
            }
        )
        if len(filings) >= limit:
            break
    return {"company": company.get("title"), "recent_filings": filings}


def _sec_company_for_symbol(
    symbol: str,
    *,
    timeout: float,
    request_json: JsonRequester,
) -> dict[str, Any] | None:
    companies = request_json("https://www.sec.gov/files/company_tickers.json", timeout)
    for item in companies.values() if isinstance(companies, dict) else []:
        if str(item.get("ticker", "")).upper() == symbol.upper():
            return {
                "ticker": symbol.upper(),
                "cik": item.get("cik_str"),
                "title": item.get("title"),
            }
    return None


def _collect_symbol_news(
    symbol: str,
    *,
    timeout: float,
    request_text: TextRequester,
    limit: int,
) -> list[dict[str, Any]]:
    sources = [
        (
            "yahoo_finance_news",
            f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={urllib.parse.quote(symbol)}&region=US&lang=en-US",
        ),
        (
            "google_news_symbol",
            "https://news.google.com/rss/search?"
            + urllib.parse.urlencode({"q": f"{symbol} stock OR earnings OR analyst when:5d", "hl": "en-US", "gl": "US", "ceid": "US:en"}),
        ),
    ]
    items: list[dict[str, Any]] = []
    for source, url in sources:
        feed = request_text(url, timeout)
        items.extend(_parse_rss(feed, source=source, symbol=symbol, limit=limit))
    return _dedupe_items(items, key="url")[:limit]


def _collect_macro_news(
    *,
    timeout: float,
    request_text: TextRequester,
    limit: int,
    errors: list[str],
) -> list[dict[str, Any]]:
    feeds = [
        ("yahoo_finance_markets", "https://finance.yahoo.com/news/rssindex"),
        ("cnbc_finance", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
        ("marketwatch_top_stories", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
        ("nasdaq_market_news", "https://www.nasdaq.com/feed/rssoutbound?category=Markets"),
    ]
    items: list[dict[str, Any]] = []
    for source, url in feeds:
        try:
            items.extend(_parse_rss(request_text(url, timeout), source=source, symbol=None, limit=limit))
        except Exception as exc:
            errors.append(f"{source}: {exc}")
    return _dedupe_items(items, key="url")[:limit]


def _parse_rss(raw: str, *, source: str, symbol: str | None, limit: int) -> list[dict[str, Any]]:
    root = ET.fromstring(raw)
    items: list[dict[str, Any]] = []
    for item in root.findall(".//item")[:limit]:
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        published = (item.findtext("pubDate") or item.findtext("published") or "").strip()
        summary = (item.findtext("description") or "").strip()
        if title:
            published_at = _parse_datetime(published)
            age_minutes = _age_minutes(published_at)
            semantic_hash = _semantic_hash(title)
            items.append(
                {
                    "source": source,
                    "symbol": symbol,
                    "source_weight": _source_weight(source),
                    "headline_hash": semantic_hash,
                    "semantic_hash": semantic_hash,
                    "title": title[:240],
                    "url": url,
                    "published": published,
                    "published_at": published_at.isoformat() if published_at else None,
                    "age_minutes": age_minutes,
                    "freshness_score": _freshness_score(age_minutes),
                    "summary": _compact_text(summary, 280),
                }
            )
    return items


def _score_and_rank_news(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scored = []
    for item in items:
        title = str(item.get("title") or "")
        summary = str(item.get("summary") or "")
        sentiment = _headline_sentiment(f"{title} {summary}")
        materiality = _headline_materiality(f"{title} {summary}", item.get("symbol"))
        source_weight = float(item.get("source_weight") or 0.5)
        freshness = float(item.get("freshness_score") or 0.0)
        item = {
            **item,
            "sentiment_score": sentiment,
            "materiality_score": materiality,
            "entity_linked": _headline_mentions_symbol(f"{title} {summary}", item.get("symbol")),
            "rank_score": round(materiality * 0.45 + freshness * 0.25 + source_weight * 0.2 + abs(sentiment) * 0.1, 4),
        }
        scored.append(item)
    return sorted(scored, key=lambda item: item.get("rank_score") or 0, reverse=True)


def _headline_sentiment(text: str) -> float:
    lower = text.lower()
    positive = [
        "beat",
        "beats",
        "raises",
        "upgrade",
        "upgraded",
        "rallies",
        "rally",
        "surges",
        "record",
        "growth",
        "profit",
        "approval",
        "buyback",
    ]
    negative = [
        "miss",
        "misses",
        "cuts",
        "downgrade",
        "downgraded",
        "falls",
        "plunges",
        "probe",
        "lawsuit",
        "loss",
        "warning",
        "bankruptcy",
        "inflation",
    ]
    score = sum(1 for word in positive if word in lower) - sum(1 for word in negative if word in lower)
    return max(-1.0, min(1.0, round(score / 3, 3)))


def _headline_materiality(text: str, symbol: str | None) -> float:
    lower = text.lower()
    high_value_terms = [
        "earnings",
        "guidance",
        "revenue",
        "profit",
        "merger",
        "acquisition",
        "sec",
        "fomc",
        "cpi",
        "jobs",
        "nfp",
        "fed",
        "rates",
        "analyst",
        "upgrade",
        "downgrade",
        "lawsuit",
        "approval",
    ]
    score = 0.25 + min(sum(1 for term in high_value_terms if term in lower) * 0.15, 0.6)
    if _headline_mentions_symbol(text, symbol):
        score += 0.15
    return round(min(score, 1.0), 3)


def _headline_mentions_symbol(text: str, symbol: str | None) -> bool:
    if not symbol:
        return False
    return bool(re.search(rf"(?<![A-Z])\$?{re.escape(symbol.upper())}(?![A-Z])", text.upper()))


def _source_weight(source: str) -> float:
    weights = {
        "cnbc_finance": 0.85,
        "marketwatch_top_stories": 0.8,
        "nasdaq_market_news": 0.78,
        "yahoo_finance_news": 0.7,
        "yahoo_finance_markets": 0.7,
        "google_news_symbol": 0.55,
    }
    return weights.get(source, 0.5)


def _filing_materiality(form: str) -> float:
    return {"8-K": 0.9, "4": 0.75, "13D": 0.85, "13G": 0.7, "10-Q": 0.65, "10-K": 0.65, "S-1": 0.8}.get(form, 0.4)


def _parse_stooq_quote(raw: str) -> dict[str, Any]:
    rows = list(csv.DictReader(StringIO(raw)))
    if not rows:
        return {}
    row = rows[0]
    if row.get("Close") in {None, "N/D"}:
        return {}
    return {
        "date": row.get("Date"),
        "time": row.get("Time"),
        "open": _float_or_none(row.get("Open")),
        "high": _float_or_none(row.get("High")),
        "low": _float_or_none(row.get("Low")),
        "close": _float_or_none(row.get("Close")),
        "volume": _float_or_none(row.get("Volume")),
    }


def _dedupe_items(items: list[dict[str, Any]], *, key: str) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for item in items:
        marker = str(item.get(key) or item.get("title") or "").lower()
        if not marker or marker in seen:
            continue
        seen.add(marker)
        unique.append(item)
    return unique


def _request_json(url: str, timeout: float) -> Any:
    return json.loads(_request_text(url, timeout))


def _request_text(url: str, timeout: float) -> str:
    import time
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json, application/xml, text/xml, text/csv, */*",
            "User-Agent": "tradebot-market-context/0.1",
        },
    )
    retries = 3
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8", errors="replace")
        except Exception as exc:
            if attempt == retries - 1:
                if isinstance(exc, urllib.error.HTTPError):
                    body = exc.read().decode("utf-8", errors="replace")
                    raise RuntimeError(f"HTTP {exc.code}: {_compact_text(body, 160)}") from exc
                elif isinstance(exc, urllib.error.URLError):
                    raise RuntimeError(f"network error: {exc.reason}") from exc
                raise RuntimeError(f"request failure: {exc}") from exc
            time.sleep(2 ** attempt * 0.5)


def _spread_pct(quote: Quote | None) -> float | None:
    if quote is None or quote.bid <= 0 or quote.ask <= 0:
        return None
    mid = quote.mid
    if mid <= 0:
        return None
    return (quote.ask - quote.bid) / mid


def _spread_pct_from_prices(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None or bid <= 0 or ask <= 0:
        return None
    mid = (bid + ask) / 2
    if mid <= 0:
        return None
    return round((ask - bid) / mid, 4)


def _mid_from_prices(
    bid: float | None,
    ask: float | None,
    last: float | None = None,
) -> float | None:
    if bid is not None and ask is not None and bid > 0 and ask > 0:
        return round((bid + ask) / 2, 4)
    if last is not None and last > 0:
        return round(last, 4)
    if bid is not None and bid > 0:
        return round(bid, 4)
    if ask is not None and ask > 0:
        return round(ask, 4)
    return None


def _pct_change(start: float, end: float) -> float | None:
    if start <= 0:
        return None
    return round((end - start) / start, 4)


def _safe_ratio(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _safe_subtract(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    return round(left - right, 4)


def _period_return(closes: list[float], periods: int) -> float | None:
    if len(closes) < 2:
        return None
    start_index = max(0, len(closes) - periods - 1)
    return _pct_change(closes[start_index], closes[-1])


def _technical_indicators(
    closes: list[float],
    volumes: list[float],
    *,
    highs: list[float] | None = None,
    lows: list[float] | None = None,
) -> dict[str, Any]:
    returns = [
        (closes[index] - closes[index - 1]) / closes[index - 1]
        for index in range(1, len(closes))
        if closes[index - 1] > 0
    ]
    sma_20 = _mean(closes[-20:]) if len(closes) >= 20 else None
    sma_50 = _mean(closes[-50:]) if len(closes) >= 50 else None
    sma_200 = _mean(closes[-200:]) if len(closes) >= 200 else None
    realized_vol_20 = _annualized_vol(returns[-20:]) if len(returns) >= 5 else None
    realized_vol_60 = _annualized_vol(returns[-60:]) if len(returns) >= 20 else None
    last_close = closes[-1]
    recent_high_20 = max(closes[-20:]) if closes else None
    recent_high_60 = max(closes[-60:]) if len(closes) >= 60 else None
    avg_volume_20 = _mean(volumes[-20:]) if len(volumes) >= 1 else None
    last_volume = volumes[-1] if volumes else None

    atr_14 = _atr(highs, lows, closes, 14) if highs and lows else None
    atr_pct = round(atr_14 / last_close, 6) if atr_14 and last_close else None
    bbpct = _bollinger_percent_b(closes, 20) if len(closes) >= 20 else None
    macd = _macd(closes) if len(closes) >= 35 else None
    momentum_12_1 = _momentum_12_1(closes)
    zscore_20 = _zscore_to_sma(closes, 20)
    chandelier_long = (
        round(recent_high_60 - 3 * atr_14, 4)
        if recent_high_60 and atr_14
        else None
    )

    return {
        "trend": _trend_label(last_close, sma_20, sma_50),
        "sma_20": round(sma_20, 4) if sma_20 else None,
        "sma_50": round(sma_50, 4) if sma_50 else None,
        "sma_200": round(sma_200, 4) if sma_200 else None,
        "above_sma_200": (last_close > sma_200) if sma_200 else None,
        "distance_to_sma_20_pct": _pct_change(sma_20, last_close) if sma_20 else None,
        "distance_to_sma_50_pct": _pct_change(sma_50, last_close) if sma_50 else None,
        "distance_to_sma_200_pct": _pct_change(sma_200, last_close) if sma_200 else None,
        "realized_vol_20d_ann_pct": round(realized_vol_20, 4) if realized_vol_20 is not None else None,
        "realized_vol_60d_ann_pct": round(realized_vol_60, 4) if realized_vol_60 is not None else None,
        "rsi_14": _rsi(closes, 14),
        "drawdown_from_20d_high_pct": _pct_change(recent_high_20, last_close) if recent_high_20 else None,
        "drawdown_from_60d_high_pct": _pct_change(recent_high_60, last_close) if recent_high_60 else None,
        "volume_vs_20d_avg": round(last_volume / avg_volume_20, 4) if last_volume and avg_volume_20 else None,
        "atr_14": round(atr_14, 4) if atr_14 else None,
        "atr_pct": atr_pct,
        "bollinger_percent_b_20": bbpct,
        "macd": macd,
        "momentum_12_1_pct": momentum_12_1,
        "zscore_close_vs_sma_20": zscore_20,
        "chandelier_long_stop": chandelier_long,
    }


def _atr(
    highs: list[float] | None,
    lows: list[float] | None,
    closes: list[float],
    period: int,
) -> float | None:
    if not highs or not lows or len(closes) < period + 1:
        return None
    trs: list[float] = []
    for index in range(1, len(closes)):
        if index >= len(highs) or index >= len(lows):
            break
        high = highs[index]
        low = lows[index]
        prev_close = closes[index - 1]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
    if len(trs) < period:
        return None
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def _bollinger_percent_b(closes: list[float], period: int) -> float | None:
    window = closes[-period:]
    if len(window) < period:
        return None
    mean = sum(window) / period
    variance = sum((value - mean) ** 2 for value in window) / period
    stdev = math.sqrt(variance)
    if stdev <= 0:
        return None
    upper = mean + 2 * stdev
    lower = mean - 2 * stdev
    band_width = upper - lower
    if band_width <= 0:
        return None
    return round((closes[-1] - lower) / band_width, 4)


def _macd(closes: list[float]) -> dict[str, float | None] | None:
    if len(closes) < 35:
        return None
    ema_fast = _ema(closes, 12)
    ema_slow = _ema(closes, 26)
    if ema_fast is None or ema_slow is None:
        return None
    macd_line_series: list[float] = []
    fast_values = _ema_series(closes, 12)
    slow_values = _ema_series(closes, 26)
    length = min(len(fast_values), len(slow_values))
    for index in range(length):
        macd_line_series.append(fast_values[index] - slow_values[index])
    signal_value = _ema(macd_line_series, 9) if len(macd_line_series) >= 9 else None
    macd_line = macd_line_series[-1] if macd_line_series else None
    histogram = None
    if macd_line is not None and signal_value is not None:
        histogram = macd_line - signal_value
    return {
        "macd": round(macd_line, 4) if macd_line is not None else None,
        "signal": round(signal_value, 4) if signal_value is not None else None,
        "histogram": round(histogram, 4) if histogram is not None else None,
    }


def _ema(values: list[float], period: int) -> float | None:
    series = _ema_series(values, period)
    return series[-1] if series else None


def _ema_series(values: list[float], period: int) -> list[float]:
    if len(values) < period:
        return []
    multiplier = 2 / (period + 1)
    ema = sum(values[:period]) / period
    out = [ema]
    for value in values[period:]:
        ema = (value - ema) * multiplier + ema
        out.append(ema)
    return out


def _momentum_12_1(closes: list[float]) -> float | None:
    # 12-month momentum excluding the last month (skip-month). Use trading days: 252 / 21.
    if len(closes) < 252:
        return None
    start = closes[-252]
    end = closes[-21]
    if start <= 0:
        return None
    return round((end - start) / start, 6)


def _zscore_to_sma(closes: list[float], period: int) -> float | None:
    window = closes[-period:]
    if len(window) < period:
        return None
    mean = sum(window) / period
    variance = sum((value - mean) ** 2 for value in window) / period
    stdev = math.sqrt(variance)
    if stdev <= 0:
        return None
    return round((closes[-1] - mean) / stdev, 4)


def _vwap(bars: list[dict[str, Any]]) -> float | None:
    total_notional = 0.0
    total_volume = 0.0
    for bar in bars:
        volume = _float_or_none(bar.get("volume") or bar.get("v"))
        high = _float_or_none(bar.get("high") or bar.get("h"))
        low = _float_or_none(bar.get("low") or bar.get("l"))
        close = _float_or_none(bar.get("close") or bar.get("c"))
        if volume is None or volume <= 0 or high is None or low is None or close is None:
            continue
        typical = (high + low + close) / 3
        total_notional += typical * volume
        total_volume += volume
    if total_volume <= 0:
        return None
    return round(total_notional / total_volume, 4)


def _bar_return(bars: list[dict[str, Any]], lookback: int) -> float | None:
    if len(bars) < 2:
        return None
    window = bars[-lookback:] if len(bars) >= lookback else bars
    first = _float_or_none(window[0].get("close") or window[0].get("c"))
    last = _float_or_none(window[-1].get("close") or window[-1].get("c"))
    if first is None or last is None:
        return None
    return _pct_change(first, last)


def _minutes_until(target_iso: str | None, now_iso: str | None) -> float | None:
    target = _parse_datetime(target_iso)
    now = _parse_datetime(now_iso)
    if target is None or now is None:
        return None
    return round((target - now).total_seconds() / 60, 1)


def _time_of_day_bucket(minutes_until_close: float | None) -> str:
    if minutes_until_close is None:
        return "unknown"
    if minutes_until_close > 330:
        return "open_auction"
    if minutes_until_close > 240:
        return "morning"
    if minutes_until_close > 90:
        return "midday"
    if minutes_until_close > 15:
        return "closing_window"
    if minutes_until_close >= 0:
        return "close_auction"
    return "market_closed"


def _trend_label(last_close: float, sma_20: float | None, sma_50: float | None) -> str:
    if sma_20 is None:
        return "unknown"
    if last_close >= sma_20 and (sma_50 is None or sma_20 >= sma_50):
        return "uptrend"
    if last_close < sma_20 and (sma_50 is None or sma_20 < sma_50):
        return "downtrend"
    return "mixed"


def _annualized_vol(returns: list[float]) -> float | None:
    if len(returns) < 2:
        return None
    avg = sum(returns) / len(returns)
    variance = sum((value - avg) ** 2 for value in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(252)


def _rsi(closes: list[float], period: int) -> float | None:
    if len(closes) <= period:
        return None
    gains = []
    losses = []
    for index in range(len(closes) - period, len(closes)):
        change = closes[index] - closes[index - 1]
        gains.append(max(change, 0))
        losses.append(abs(min(change, 0)))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _median(values: list[float]) -> float:
    clean = sorted(value for value in values if not math.isnan(value))
    if not clean:
        return 0.0
    midpoint = len(clean) // 2
    if len(clean) % 2:
        return clean[midpoint]
    return (clean[midpoint - 1] + clean[midpoint]) / 2


def _rank_proxy(values: list[float | None]) -> float | None:
    clean = sorted(value for value in values if value is not None)
    if len(clean) < 3:
        return None
    current = clean[-1]
    low = clean[0]
    high = clean[-1]
    if high <= low:
        return None
    return round((current - low) / (high - low), 4)


def _float_or_none(value: Any) -> float | None:
    if value in {None, "", "N/D"}:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _age_minutes(published_at: datetime | None) -> float | None:
    if published_at is None:
        return None
    return round((datetime.now(UTC) - published_at).total_seconds() / 60, 1)


def _freshness_score(age_minutes: float | None) -> float:
    if age_minutes is None:
        return 0.25
    if age_minutes <= 0:
        return 1.0
    half_life_minutes = 12 * 60
    return round(max(0.0, min(1.0, math.exp(-age_minutes / half_life_minutes))), 4)


def _semantic_hash(title: str) -> str:
    normalized = re.sub(r"[^a-z0-9 ]+", "", title.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:12]


def _compact_text(value: str, limit: int) -> str:
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."
