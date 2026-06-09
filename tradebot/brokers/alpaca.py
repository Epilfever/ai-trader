from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from typing import Any

from tradebot.config import AlpacaConfig, LiveTradingConfig
from tradebot.models import (
    Account,
    AssetClass,
    OptionContract,
    OrderFill,
    OrderIntent,
    OrderResult,
    Position,
    Quote,
    Side,
)


class AlpacaBroker:
    name = "alpaca"

    def __init__(self, config: AlpacaConfig, live_trading: LiveTradingConfig | None = None) -> None:
        self.config = config
        self.live_trading = live_trading or LiveTradingConfig()
        self.base_url = config.base_url or (
            "https://paper-api.alpaca.markets" if config.paper else "https://api.alpaca.markets"
        )

    def validate_ready(self) -> list[str]:
        missing = []
        if not self.config.paper and not self.live_trading.enabled:
            missing.append("Live Alpaca trading is locked; set [live_trading].enabled = true")
        if not self.config.api_key:
            missing.append("ALPACA_API_KEY is missing")
        if not self.config.secret_key:
            missing.append("ALPACA_SECRET_KEY is missing")
        return missing

    def get_account(self) -> Account:
        data = self._request("GET", f"{self.base_url}/v2/account")
        return Account(
            cash=float(data["cash"]),
            equity=float(data["equity"]),
            buying_power=float(data["buying_power"]),
            currency=data.get("currency", "USD"),
        )

    def list_positions(self) -> list[Position]:
        data = self._request("GET", f"{self.base_url}/v2/positions")
        return [
            Position(
                symbol=item["symbol"].upper(),
                qty=float(item["qty"]),
                market_value=float(item["market_value"]),
                avg_entry_price=float(item["avg_entry_price"]),
            )
            for item in data
        ]

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        encoded = urllib.parse.urlencode({"symbols": ",".join(symbols)})
        data = self._request(
            "GET",
            f"{self.config.data_url}/v2/stocks/quotes/latest?{encoded}",
        )
        quotes: dict[str, Quote] = {}
        for symbol, item in data.get("quotes", {}).items():
            quotes[symbol.upper()] = Quote(
                symbol=symbol.upper(),
                bid=float(item.get("bp") or 0),
                ask=float(item.get("ap") or 0),
            )
        missing = sorted(set(symbols) - set(quotes))
        if missing:
            raise RuntimeError(f"Alpaca did not return quotes for: {', '.join(missing)}")
        return quotes

    def get_market_context(self, symbols: list[str]) -> dict:
        context: dict[str, Any] = {"errors": []}
        try:
            clock = self._request("GET", f"{self.base_url}/v2/clock")
            context["clock"] = {
                "timestamp": clock.get("timestamp"),
                "is_open": clock.get("is_open"),
                "next_open": clock.get("next_open"),
                "next_close": clock.get("next_close"),
            }
        except Exception as exc:
            context["errors"].append(f"clock: {exc}")

        try:
            encoded = urllib.parse.urlencode({"symbols": ",".join(symbols)})
            data = self._request("GET", f"{self.config.data_url}/v2/stocks/snapshots?{encoded}")
            snapshots = {}
            for symbol, item in data.get("snapshots", {}).items():
                daily_bar = item.get("dailyBar") or {}
                prev_daily_bar = item.get("prevDailyBar") or {}
                latest_trade = item.get("latestTrade") or {}
                latest_quote = item.get("latestQuote") or {}
                snapshots[symbol.upper()] = {
                    "latest_trade_price": _float_or_none(latest_trade.get("p")),
                    "latest_trade_timestamp": latest_trade.get("t"),
                    "latest_quote_bid": _float_or_none(latest_quote.get("bp")),
                    "latest_quote_ask": _float_or_none(latest_quote.get("ap")),
                    "daily_open": _float_or_none(daily_bar.get("o")),
                    "daily_high": _float_or_none(daily_bar.get("h")),
                    "daily_low": _float_or_none(daily_bar.get("l")),
                    "daily_close": _float_or_none(daily_bar.get("c")),
                    "daily_volume": _float_or_none(daily_bar.get("v")),
                    "previous_close": _float_or_none(prev_daily_bar.get("c")),
                    "day_change_pct": _pct_change(
                        _float_or_none(prev_daily_bar.get("c")),
                        _float_or_none(daily_bar.get("c")) or _float_or_none(latest_trade.get("p")),
                    ),
                }
            context["snapshots"] = snapshots
        except Exception as exc:
            context["errors"].append(f"snapshots: {exc}")

        try:
            context["intraday"] = self._intraday_bars(symbols)
        except Exception as exc:
            context["errors"].append(f"intraday_bars: {exc}")

        try:
            context["trades"] = self._recent_trades(symbols)
        except Exception as exc:
            context["errors"].append(f"recent_trades: {exc}")

        return context

    def list_option_contracts(
        self,
        underlying_symbols: list[str],
        *,
        expiration_date_gte: str | None = None,
        expiration_date_lte: str | None = None,
        limit: int = 100,
    ) -> list[OptionContract]:
        params: dict[str, Any] = {
            "underlying_symbols": ",".join(underlying_symbols),
            "status": "active",
            "limit": str(limit),
        }
        if expiration_date_gte:
            params["expiration_date_gte"] = expiration_date_gte
        if expiration_date_lte:
            params["expiration_date_lte"] = expiration_date_lte
        encoded = urllib.parse.urlencode(params)
        data = self._request("GET", f"{self.base_url}/v2/options/contracts?{encoded}")
        contracts = []
        for item in data.get("option_contracts", []):
            contracts.append(
                OptionContract(
                    symbol=item["symbol"].upper(),
                    underlying_symbol=item["underlying_symbol"].upper(),
                    option_type=item["type"],
                    expiration_date=item["expiration_date"],
                    strike_price=float(item["strike_price"]),
                    close_price=float(item["close_price"]) if item.get("close_price") else None,
                    tradable=bool(item.get("tradable", True)),
                    status=item.get("status", "active"),
                    bid=_float_or_none(item.get("bid_price")),
                    ask=_float_or_none(item.get("ask_price")),
                    last=_float_or_none(item.get("last_price")),
                    volume=_float_or_none(item.get("volume")),
                    open_interest=_float_or_none(item.get("open_interest")),
                    implied_volatility=_float_or_none(item.get("implied_volatility")),
                    delta=_float_or_none((item.get("greeks") or {}).get("delta") if isinstance(item.get("greeks"), dict) else item.get("delta")),
                    gamma=_float_or_none((item.get("greeks") or {}).get("gamma") if isinstance(item.get("greeks"), dict) else item.get("gamma")),
                    theta=_float_or_none((item.get("greeks") or {}).get("theta") if isinstance(item.get("greeks"), dict) else item.get("theta")),
                    vega=_float_or_none((item.get("greeks") or {}).get("vega") if isinstance(item.get("greeks"), dict) else item.get("vega")),
                )
            )
        return contracts

    def _intraday_bars(self, symbols: list[str]) -> dict[str, Any]:
        start = (datetime.now(UTC) - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
        encoded = urllib.parse.urlencode(
            {
                "symbols": ",".join(symbols),
                "timeframe": "1Min",
                "start": start,
                "limit": "120",
                "adjustment": "raw",
            }
        )
        data = self._request("GET", f"{self.config.data_url}/v2/stocks/bars?{encoded}")
        return {
            symbol.upper(): {
                "bars": [
                    {
                        "timestamp": item.get("t"),
                        "open": _float_or_none(item.get("o")),
                        "high": _float_or_none(item.get("h")),
                        "low": _float_or_none(item.get("l")),
                        "close": _float_or_none(item.get("c")),
                        "volume": _float_or_none(item.get("v")),
                    }
                    for item in bars
                ]
            }
            for symbol, bars in (data.get("bars") or {}).items()
        }

    def _recent_trades(self, symbols: list[str]) -> dict[str, Any]:
        start = (datetime.now(UTC) - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
        encoded = urllib.parse.urlencode(
            {
                "symbols": ",".join(symbols),
                "start": start,
                "limit": "50",
            }
        )
        data = self._request("GET", f"{self.config.data_url}/v2/stocks/trades?{encoded}")
        return {
            symbol.upper(): {
                "prints": [
                    {
                        "timestamp": item.get("t"),
                        "price": _float_or_none(item.get("p")),
                        "size": _float_or_none(item.get("s")),
                        "exchange": item.get("x"),
                        "conditions": item.get("c"),
                    }
                    for item in trades
                ]
            }
            for symbol, trades in (data.get("trades") or {}).items()
        }

    def submit_order(self, intent: OrderIntent) -> OrderResult:
        payload: dict[str, Any] = {
            "symbol": intent.symbol,
            "side": intent.side.value,
            "type": intent.order_type.value,
            "time_in_force": "day",
        }
        attach_protection = _should_attach_protection(intent)
        if intent.asset_class == AssetClass.OPTION:
            payload["qty"] = str(int(intent.qty or 1))
        else:
            if intent.qty is not None and not attach_protection:
                payload["qty"] = str(round(intent.qty, 6))
            elif attach_protection:
                # Bracket/OTO orders require a whole-share qty; Alpaca rejects
                # notional or fractional quantities for protected entries.
                payload["qty"] = str(int(intent.qty or 0))
            else:
                payload["notional"] = str(round(intent.notional, 2))
        if intent.limit_price is not None:
            payload["limit_price"] = str(round(intent.limit_price, 2))

        if attach_protection:
            # GTC so the protective leg survives across sessions, not just today.
            payload["time_in_force"] = "gtc"
            stop_leg = {"stop_price": str(round(intent.stop_price, 2))}
            if intent.take_profit_price and intent.take_profit_price > 0:
                payload["order_class"] = "bracket"
                payload["take_profit"] = {
                    "limit_price": str(round(intent.take_profit_price, 2))
                }
                payload["stop_loss"] = stop_leg
            else:
                payload["order_class"] = "oto"
                payload["stop_loss"] = stop_leg

        try:
            data = self._request("POST", f"{self.base_url}/v2/orders", payload)
        except RuntimeError as exc:
            return OrderResult(
                accepted=False,
                symbol=intent.symbol,
                side=intent.side,
                requested_notional=intent.notional,
                status="rejected",
                message=str(exc),
            )

        return OrderResult(
            accepted=True,
            symbol=intent.symbol,
            side=intent.side,
            requested_notional=intent.notional,
            broker_order_id=data.get("id"),
            status=data.get("status", "accepted"),
            message="Submitted to Alpaca",
        )

    def get_order_fills(self, broker_order_ids: list[str]) -> dict[str, OrderFill]:
        fills: dict[str, OrderFill] = {}
        for order_id in broker_order_ids:
            if not order_id:
                continue
            try:
                data = self._request("GET", f"{self.base_url}/v2/orders/{order_id}")
            except RuntimeError:
                # Order id unknown to the broker (e.g. aged out) — skip rather
                # than fail the whole reconciliation pass.
                continue
            fills[order_id] = _order_fill_from_payload(order_id, data)
        return fills

    def _request(
        self,
        method: str,
        url: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        errors = self.validate_ready()
        if errors:
            raise RuntimeError("; ".join(errors))

        body = None
        headers = {
            "APCA-API-KEY-ID": self.config.api_key or "",
            "APCA-API-SECRET-KEY": self.config.secret_key or "",
            "Accept": "application/json",
        }
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                response_body = response.read().decode("utf-8")
                return json.loads(response_body) if response_body else {}
        except urllib.error.HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Alpaca HTTP {exc.code}: {error_body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Alpaca network error: {exc.reason}") from exc


def _should_attach_protection(intent: OrderIntent) -> bool:
    """A protective bracket/OTO is attached only for equity BUYs that carry a
    sane whole-share quantity and a stop strictly below the entry price.
    Alpaca only supports these classes for equities and rejects fractional or
    notional bracket entries, so anything else falls back to a plain order."""
    if intent.asset_class != AssetClass.EQUITY or intent.side != Side.BUY:
        return False
    if not intent.stop_price or intent.stop_price <= 0:
        return False
    if intent.qty is None or intent.qty < 1 or intent.qty != int(intent.qty):
        return False
    if intent.limit_price and intent.stop_price >= intent.limit_price:
        return False
    return True


def _order_fill_from_payload(order_id: str, data: dict[str, Any]) -> OrderFill:
    asset_class = (
        AssetClass.OPTION
        if str(data.get("asset_class", "")).lower() in {"option", "us_option"}
        else AssetClass.EQUITY
    )
    side = Side.SELL if str(data.get("side", "")).lower() == "sell" else Side.BUY
    return OrderFill(
        broker_order_id=order_id,
        symbol=str(data.get("symbol", "")).upper(),
        side=side,
        status=str(data.get("status", "unknown")).lower(),
        filled_qty=_float_or_none(data.get("filled_qty")) or 0.0,
        filled_avg_price=_float_or_none(data.get("filled_avg_price")),
        requested_qty=_float_or_none(data.get("qty")),
        submitted_at=data.get("submitted_at") or data.get("created_at"),
        filled_at=data.get("filled_at"),
        asset_class=asset_class,
        message=f"Alpaca status {data.get('status', 'unknown')}",
    )


def _float_or_none(value: Any) -> float | None:
    if value in {None, ""}:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _pct_change(start: float | None, end: float | None) -> float | None:
    if start is None or end is None or start <= 0:
        return None
    return round((end - start) / start, 4)
