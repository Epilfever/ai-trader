from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Any

from tradebot.config import SimulatedConfig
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

if TYPE_CHECKING:
    from tradebot.persistence import TradebotStore


class SimulatedBroker:
    name = "simulated"

    def __init__(
        self,
        config: SimulatedConfig,
        store: "TradebotStore | None" = None,
    ) -> None:
        self.default_price = config.default_price
        self.prices = dict(config.prices)
        self._store = store
        loaded = store.load_broker_state(self.name) if store else None
        if loaded:
            self.cash = float(loaded.get("cash", config.initial_cash))
            raw_positions = loaded.get("positions") or {}
            self.positions = {
                str(symbol).upper(): float(qty)
                for symbol, qty in raw_positions.items()
            }
            raw_cost = loaded.get("avg_cost") or {}
            self.avg_cost = {
                str(symbol).upper(): float(price)
                for symbol, price in raw_cost.items()
            }
            self._next_id = int(loaded.get("next_order_id", 1))
            extra_prices = loaded.get("prices") or {}
            for symbol, price in extra_prices.items():
                key = str(symbol).upper()
                self.prices.setdefault(key, float(price))
            self._fills = dict(loaded.get("fills") or {})
        else:
            self.cash = config.initial_cash
            self.positions = {str(s).upper(): float(q) for s, q in config.positions.items()}
            # Seed cost basis for any pre-set positions at the configured price so
            # opening P&L is zero rather than undefined.
            self.avg_cost = {
                symbol: self._price(symbol)
                for symbol in self.positions
                if abs(self.positions[symbol]) > 1e-9
            }
            self._next_id = 1
            self._fills = {}
            if store:
                self._persist_state()
        # Backfill cost basis for any held position missing one (e.g. state
        # written before cost-basis tracking existed) so P&L never reads as
        # the current price.
        for symbol, qty in self.positions.items():
            if abs(qty) > 1e-9 and symbol not in self.avg_cost:
                self.avg_cost[symbol] = self._price(symbol)
        self._ids = itertools.count(self._next_id)

    def _persist_state(self) -> None:
        if self._store is None:
            return
        snapshot: dict[str, Any] = {
            "cash": self.cash,
            "positions": dict(self.positions),
            "avg_cost": dict(self.avg_cost),
            "next_order_id": self._next_id,
            "prices": dict(self.prices),
            "fills": dict(self._fills),
        }
        self._store.save_broker_state(self.name, snapshot)

    def _price(self, symbol: str) -> float:
        return self.prices.get(symbol.upper(), self.default_price)

    def _apply_fill_to_cost_basis(
        self,
        symbol: str,
        *,
        signed_qty: float,
        fill_price: float,
    ) -> None:
        """Maintain a volume-weighted average cost basis through a fill.

        `signed_qty` is positive for buys, negative for sells. The four cases:
          - opening or adding in the same direction → blend the average,
            weighted by absolute quantity;
          - reducing toward zero (same sign overall) → keep the existing
            average (the realized P&L is already reflected in cash);
          - closing exactly to flat → drop the cost basis;
          - flipping through zero → the new basis is this fill's price for the
            residual quantity on the other side.
        Works symmetrically for long and short positions.
        """
        if fill_price <= 0 or signed_qty == 0:
            return
        old_qty = self.positions.get(symbol, 0.0)
        new_qty = old_qty + signed_qty
        if abs(new_qty) <= 1e-9:
            # Position closed flat.
            self.avg_cost.pop(symbol, None)
            return
        old_avg = self.avg_cost.get(symbol)
        if abs(old_qty) <= 1e-9 or old_avg is None:
            # Fresh position (long or short).
            self.avg_cost[symbol] = fill_price
            return
        same_direction = (old_qty > 0) == (signed_qty > 0)
        if same_direction:
            # Adding to the position: weighted average by absolute size.
            total_abs = abs(old_qty) + abs(signed_qty)
            self.avg_cost[symbol] = (
                abs(old_qty) * old_avg + abs(signed_qty) * fill_price
            ) / total_abs
        elif (old_qty > 0) == (new_qty > 0):
            # Reducing but not flipping: keep the original entry basis.
            self.avg_cost[symbol] = old_avg
        else:
            # Flipped through zero: residual is opened at this fill price.
            self.avg_cost[symbol] = fill_price

    def validate_ready(self) -> list[str]:
        return []

    def get_account(self) -> Account:
        equity = self.cash + sum(
            qty * self._price(symbol) for symbol, qty in self.positions.items()
        )
        return Account(cash=self.cash, equity=equity, buying_power=self.cash)

    def list_positions(self) -> list[Position]:
        return [
            Position(
                symbol=symbol,
                qty=qty,
                market_value=qty * self._price(symbol),
                # Real tracked cost basis (volume-weighted average entry), not
                # the current mark — so unrealized P&L, exit plans, and stops
                # behave the same in simulation as against a live broker.
                avg_entry_price=self.avg_cost.get(symbol, self._price(symbol)),
            )
            for symbol, qty in sorted(self.positions.items())
            if abs(qty) > 1e-9
        ]

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        quotes: dict[str, Quote] = {}
        for symbol in symbols:
            price = self._price(symbol)
            quotes[symbol.upper()] = Quote(
                symbol=symbol.upper(),
                bid=round(price * 0.999, 2),
                ask=round(price * 1.001, 2),
                last=price,
            )
        return quotes

    def get_market_context(self, symbols: list[str]) -> dict:
        return {
            "simulated": True,
            "clock": {"is_open": True},
            "snapshots": {
                symbol.upper(): {
                    "latest_trade_price": self._price(symbol),
                    "latest_quote_bid": round(self._price(symbol) * 0.999, 2),
                    "latest_quote_ask": round(self._price(symbol) * 1.001, 2),
                    "day_change_pct": 0.0,
                    "daily_volume": 1_000_000,
                }
                for symbol in symbols
            },
            "intraday": {
                symbol.upper(): {
                    "bars": [
                        {
                            "timestamp": "simulated",
                            "open": round(self._price(symbol) * 0.998, 2),
                            "high": round(self._price(symbol) * 1.003, 2),
                            "low": round(self._price(symbol) * 0.997, 2),
                            "close": self._price(symbol),
                            "volume": 10_000,
                        }
                    ]
                }
                for symbol in symbols
            },
            "trades": {
                symbol.upper(): {
                    "prints": [
                        {
                            "timestamp": "simulated",
                            "price": self._price(symbol),
                            "size": 100,
                        }
                    ]
                }
                for symbol in symbols
            },
        }

    def list_option_contracts(
        self,
        underlying_symbols: list[str],
        *,
        expiration_date_gte: str | None = None,
        expiration_date_lte: str | None = None,
        limit: int = 100,
    ) -> list[OptionContract]:
        contracts: list[OptionContract] = []
        for symbol in underlying_symbols:
            price = self._price(symbol)
            strike = round(price * 1.05 / 5) * 5
            contracts.extend(
                [
                    OptionContract(
                        symbol=f"{symbol.upper()}260619C{int(strike * 1000):08d}",
                        underlying_symbol=symbol.upper(),
                        option_type="call",
                        expiration_date="2026-06-19",
                        strike_price=float(strike),
                        close_price=max(round(price * 0.04, 2), 0.5),
                        bid=max(round(price * 0.038, 2), 0.45),
                        ask=max(round(price * 0.042, 2), 0.55),
                        last=max(round(price * 0.04, 2), 0.5),
                        volume=100,
                        open_interest=1_000,
                        implied_volatility=0.35,
                        delta=0.4,
                        gamma=0.03,
                        theta=-0.08,
                        vega=0.12,
                    ),
                    OptionContract(
                        symbol=f"{symbol.upper()}260619P{int(strike * 1000):08d}",
                        underlying_symbol=symbol.upper(),
                        option_type="put",
                        expiration_date="2026-06-19",
                        strike_price=float(strike),
                        close_price=max(round(price * 0.03, 2), 0.5),
                        bid=max(round(price * 0.028, 2), 0.45),
                        ask=max(round(price * 0.032, 2), 0.55),
                        last=max(round(price * 0.03, 2), 0.5),
                        volume=80,
                        open_interest=900,
                        implied_volatility=0.38,
                        delta=-0.35,
                        gamma=0.025,
                        theta=-0.07,
                        vega=0.11,
                    ),
                ]
            )
        return contracts[:limit]

    def submit_order(self, intent: OrderIntent) -> OrderResult:
        if intent.asset_class == AssetClass.OPTION:
            qty = intent.qty or 1
            price = intent.limit_price or max(intent.notional / qty / 100, 0.01)
            notional = qty * price * 100
        else:
            price = intent.limit_price or self._price(intent.symbol)
            qty = intent.qty if intent.qty is not None else intent.notional / price
            notional = qty * price

        symbol_key = intent.symbol.upper()
        if intent.side == Side.BUY:
            if notional > self.cash + 1e-9:
                return OrderResult(
                    accepted=False,
                    symbol=intent.symbol,
                    side=intent.side,
                    requested_notional=notional,
                    status="rejected",
                    message="Insufficient simulated cash",
                )
            self.cash -= notional
            self._apply_fill_to_cost_basis(symbol_key, signed_qty=qty, fill_price=price)
            self.positions[intent.symbol] = self.positions.get(intent.symbol, 0) + qty
        else:
            self.cash += notional
            self._apply_fill_to_cost_basis(symbol_key, signed_qty=-qty, fill_price=price)
            self.positions[intent.symbol] = self.positions.get(intent.symbol, 0) - qty

        if intent.asset_class != AssetClass.OPTION:
            self.prices.setdefault(intent.symbol.upper(), price)

        order_id = next(self._ids)
        self._next_id = order_id + 1
        broker_order_id = f"SIM-{order_id}"
        self._fills[broker_order_id] = {
            "symbol": intent.symbol.upper(),
            "side": intent.side.value,
            "status": "filled",
            "filled_qty": abs(qty),
            "filled_avg_price": price,
            "requested_qty": abs(qty),
            "asset_class": intent.asset_class.value,
        }
        self._persist_state()
        return OrderResult(
            accepted=True,
            symbol=intent.symbol,
            side=intent.side,
            requested_notional=notional,
            broker_order_id=broker_order_id,
            status="filled",
            message="Simulated fill",
        )

    def get_order_fills(self, broker_order_ids: list[str]) -> dict[str, OrderFill]:
        fills: dict[str, OrderFill] = {}
        for order_id in broker_order_ids:
            record = self._fills.get(order_id)
            if not record:
                continue
            fills[order_id] = OrderFill(
                broker_order_id=order_id,
                symbol=str(record.get("symbol", "")).upper(),
                side=Side(str(record.get("side", "buy"))),
                status=str(record.get("status", "filled")),
                filled_qty=float(record.get("filled_qty") or 0.0),
                filled_avg_price=record.get("filled_avg_price"),
                requested_qty=record.get("requested_qty"),
                asset_class=AssetClass(str(record.get("asset_class", "equity"))),
                message="Simulated fill",
            )
        return fills
