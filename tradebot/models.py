from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    MARKET = "market"
    LIMIT = "limit"


class AssetClass(str, Enum):
    EQUITY = "equity"
    OPTION = "option"


@dataclass(frozen=True)
class Account:
    cash: float
    equity: float
    buying_power: float
    currency: str = "USD"


@dataclass(frozen=True)
class Position:
    symbol: str
    qty: float
    market_value: float
    avg_entry_price: float | None = None


@dataclass(frozen=True)
class Quote:
    symbol: str
    bid: float
    ask: float
    last: float | None = None

    @property
    def mid(self) -> float:
        if self.bid > 0 and self.ask > 0:
            return (self.bid + self.ask) / 2
        if self.last and self.last > 0:
            return self.last
        return max(self.bid, self.ask)


@dataclass(frozen=True)
class OptionContract:
    symbol: str
    underlying_symbol: str
    option_type: str
    expiration_date: str
    strike_price: float
    close_price: float | None = None
    tradable: bool = True
    status: str = "active"
    bid: float | None = None
    ask: float | None = None
    last: float | None = None
    volume: float | None = None
    open_interest: float | None = None
    implied_volatility: float | None = None
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    snapshot_at: str | None = None


@dataclass(frozen=True)
class OrderIntent:
    symbol: str
    side: Side
    notional: float
    qty: float | None = None
    order_type: OrderType = OrderType.LIMIT
    limit_price: float | None = None
    reason: str = ""
    asset_class: AssetClass = AssetClass.EQUITY
    option_strategy: str | None = None
    underlying_symbol: str | None = None
    invalidation_trigger: str | None = None
    expected_horizon_days: float | None = None
    # Protective exit levels. When `stop_price` is set on an equity BUY, the
    # broker is asked to attach a server-side stop (and a take-profit when
    # `take_profit_price` is set too) so the position is protected between
    # cycles rather than relying on the next cycle to react.
    stop_price: float | None = None
    take_profit_price: float | None = None


@dataclass(frozen=True)
class OrderResult:
    accepted: bool
    symbol: str
    side: Side
    requested_notional: float
    broker_order_id: str | None = None
    status: str = "created"
    message: str = ""
    submitted_at: datetime = field(default_factory=lambda: datetime.now(UTC))


# Terminal broker statuses where no further fill activity is expected.
_TERMINAL_ORDER_STATUSES = {
    "filled",
    "canceled",
    "cancelled",
    "expired",
    "rejected",
    "done_for_day",
    "replaced",
}


@dataclass(frozen=True)
class OrderFill:
    """Reconciled, broker-confirmed state of a previously submitted order.

    `status` is the broker's own order status (e.g. Alpaca's
    new/partially_filled/filled/canceled). `filled_qty`/`filled_avg_price`
    are the actually-executed quantity and average price, which can differ
    from the requested order — that gap is exactly what reconciliation exists
    to surface.
    """

    broker_order_id: str
    symbol: str
    side: Side
    status: str
    filled_qty: float = 0.0
    filled_avg_price: float | None = None
    requested_qty: float | None = None
    submitted_at: str | None = None
    filled_at: str | None = None
    asset_class: AssetClass = AssetClass.EQUITY
    message: str = ""

    @property
    def is_terminal(self) -> bool:
        return self.status.lower() in _TERMINAL_ORDER_STATUSES

    @property
    def filled_notional(self) -> float | None:
        if self.filled_avg_price is None:
            return None
        multiplier = 100.0 if self.asset_class == AssetClass.OPTION else 1.0
        return round(self.filled_qty * self.filled_avg_price * multiplier, 2)


@dataclass(frozen=True)
class Rejection:
    intent: OrderIntent
    reason: str


@dataclass(frozen=True)
class CycleReport:
    broker: str
    mode: str
    generated_at: datetime
    account: Account
    orders: list[OrderResult]
    rejected: list[Rejection]
    proposed: list[OrderIntent]
    strategy: str = "rebalance"
    ai_thesis: str | None = None
    ai_confidence: float | None = None
    ai_raw_response: str | None = None
    ai_market_context: dict[str, Any] | None = None
    ai_evidence: list[dict[str, Any]] | None = None
    ai_risk_assessment: dict[str, Any] | None = None
    ai_data_quality: dict[str, Any] | None = None
    ai_decision_process: dict[str, Any] | None = None
    ai_critique: dict[str, Any] | None = None
    ai_prompt_hash: str | None = None
    ai_prompt_preview: str | None = None
    ai_telemetry: dict[str, Any] | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "broker": self.broker,
            "mode": self.mode,
            "generated_at": self.generated_at.isoformat(),
            "account": self.account.__dict__,
            "orders": [
                {
                    **order.__dict__,
                    "side": order.side.value,
                    "submitted_at": order.submitted_at.isoformat(),
                }
                for order in self.orders
            ],
            "rejected": [
                {
                    "intent": {
                    **rejection.intent.__dict__,
                    "side": rejection.intent.side.value,
                    "order_type": rejection.intent.order_type.value,
                    "asset_class": rejection.intent.asset_class.value,
                },
                    "reason": rejection.reason,
                }
                for rejection in self.rejected
            ],
            "proposed": [
                {
                    **intent.__dict__,
                    "side": intent.side.value,
                    "order_type": intent.order_type.value,
                    "asset_class": intent.asset_class.value,
                }
                for intent in self.proposed
            ],
            "notes": self.notes,
            "strategy": self.strategy,
            "ai_thesis": self.ai_thesis,
            "ai_confidence": self.ai_confidence,
            "ai_raw_response": self.ai_raw_response,
            "ai_market_context": self.ai_market_context,
            "ai_evidence": self.ai_evidence,
            "ai_risk_assessment": self.ai_risk_assessment,
            "ai_data_quality": self.ai_data_quality,
            "ai_decision_process": self.ai_decision_process,
            "ai_critique": self.ai_critique,
            "ai_prompt_hash": self.ai_prompt_hash,
            "ai_prompt_preview": self.ai_prompt_preview,
            "ai_telemetry": self.ai_telemetry,
        }
