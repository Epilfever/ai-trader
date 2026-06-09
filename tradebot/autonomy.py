from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from tradebot.brokers.base import Broker
from tradebot.config import AppConfig, AutonomousConfig
from tradebot.models import Quote
from tradebot.persistence import TradebotStore


ET = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class SchedulerDecision:
    decision: str
    reason: str
    next_check_at: datetime
    window: str
    trigger_score: float = 0
    cooldowns: dict[str, Any] = field(default_factory=dict)
    context: dict[str, Any] = field(default_factory=dict)

    def to_event(self, *, cycle: int | None = None) -> dict[str, Any]:
        payload = {
            "event": "scheduler",
            "decision": self.decision,
            "reason": self.reason,
            "next_check_at": self.next_check_at.isoformat(),
            "window": self.window,
            "trigger_score": round(self.trigger_score, 2),
            "cooldowns": self.cooldowns,
        }
        if cycle is not None:
            payload["cycle"] = cycle
        return payload


@dataclass
class SchedulerState:
    last_error_at: datetime | None = None
    last_rejection_at: datetime | None = None


class SmartAutoScheduler:
    def __init__(
        self,
        *,
        config: AppConfig,
        broker: Broker,
        store: TradebotStore,
        state: SchedulerState | None = None,
        now: datetime | None = None,
    ) -> None:
        self.config = config
        self.auto = config.autonomous
        self.broker = broker
        self.store = store
        self.state = state or SchedulerState()
        self.now = _aware_utc(now or datetime.now(UTC))

    def decide(self) -> SchedulerDecision:
        symbols = list(self.config.strategy.tradable_symbols)
        clock_context = self._broker_context(symbols)
        window, market_reason = self._market_window(clock_context)
        if market_reason:
            return self._decision(
                "skip",
                market_reason,
                minutes=1 if window in {"pre_open", "opening_delay"} else 15,
                window=window,
                context=clock_context,
            )

        cooldown_decision = self._cooldown_decision(window)
        if cooldown_decision:
            return cooldown_decision

        last_cycle = self.store.latest_cycle(broker=self.broker.name)
        elapsed_minutes = _elapsed_minutes(last_cycle, self.now)
        if last_cycle is None or not _same_et_day(last_cycle.get("generated_at"), self.now):
            return self._decision(
                "run",
                "first smart cycle for this trading day",
                minutes=self.auto.min_cycle_minutes,
                window=window,
                trigger_score=100,
                context=clock_context,
            )

        min_minutes = self._minimum_minutes(window)
        if elapsed_minutes is not None and elapsed_minutes < min_minutes:
            return self._decision(
                "sleep",
                f"minimum spacing active ({elapsed_minutes:.1f}m since last cycle)",
                minutes=max(1, min_minutes - elapsed_minutes),
                window=window,
                trigger_score=0,
                context=clock_context,
            )

        if self._recent_cycle_rejected(last_cycle, elapsed_minutes):
            return self._decision(
                "skip",
                "recent rejected orders are cooling down",
                minutes=self.auto.rejection_cooldown_minutes - (elapsed_minutes or 0),
                window=window,
                cooldowns={"rejection": True},
                context=clock_context,
            )

        if elapsed_minutes is not None and elapsed_minutes >= self.auto.max_cycle_minutes:
            return self._decision(
                "run",
                "maximum cycle spacing reached",
                minutes=self.auto.min_cycle_minutes,
                window=window,
                trigger_score=80,
                context=clock_context,
            )

        trigger_score, reason = self._trigger_score(clock_context)
        threshold = _sensitivity_threshold(self.auto.trigger_sensitivity)
        if trigger_score >= threshold:
            return self._decision(
                "run",
                reason,
                minutes=self.auto.min_cycle_minutes,
                window=window,
                trigger_score=trigger_score,
                context=clock_context,
            )

        next_minutes = self._next_spacing_minutes(elapsed_minutes, min_minutes)
        return self._decision(
            "sleep",
            f"no adaptive trigger crossed threshold ({trigger_score:.0f}/{threshold})",
            minutes=next_minutes,
            window=window,
            trigger_score=trigger_score,
            context=clock_context,
        )

    def _broker_context(self, symbols: list[str]) -> dict[str, Any]:
        try:
            context = self.broker.get_market_context(symbols)
            if isinstance(context, dict):
                return context
        except Exception as exc:
            return {"errors": [f"market_context: {exc}"]}
        return {}

    def _market_window(self, context: dict[str, Any]) -> tuple[str, str | None]:
        if context.get("simulated"):
            return "simulated_open", None
        clock = context.get("clock") or {}
        now_et = self.now.astimezone(ET)
        if clock.get("timestamp"):
            parsed = _parse_datetime(clock.get("timestamp"))
            if parsed:
                now_et = parsed.astimezone(ET)
        if clock.get("is_open") is False:
            if now_et.time() < time(9, 30):
                return "pre_open", "market is not open yet"
            return "market_closed", "market is closed"
        if now_et.time() < time(9, 30):
            return "pre_open", "market is not open yet"
        open_plus_delay = datetime.combine(now_et.date(), time(9, 30), tzinfo=ET) + timedelta(
            minutes=self.auto.open_delay_minutes
        )
        if now_et < open_plus_delay:
            return "opening_delay", f"waiting {self.auto.open_delay_minutes} minutes after market open"
        cutoff = _parse_hhmm(self.auto.closing_new_risk_cutoff)
        if now_et.time() >= cutoff:
            return "closing_cutoff", "new-risk cutoff reached"
        if now_et.time() < time(11, 0):
            return "morning", None
        if now_et.time() < time(14, 30):
            return "midday", None
        return "power_hour", None

    def _cooldown_decision(self, window: str) -> SchedulerDecision | None:
        if self.state.last_error_at:
            elapsed = (self.now - self.state.last_error_at).total_seconds() / 60
            if elapsed < self.auto.error_cooldown_minutes:
                return self._decision(
                    "skip",
                    "recent daemon error is cooling down",
                    minutes=self.auto.error_cooldown_minutes - elapsed,
                    window=window,
                    cooldowns={"error": True},
                )
        if self.state.last_rejection_at:
            elapsed = (self.now - self.state.last_rejection_at).total_seconds() / 60
            if elapsed < self.auto.rejection_cooldown_minutes:
                return self._decision(
                    "skip",
                    "recent rejected order is cooling down",
                    minutes=self.auto.rejection_cooldown_minutes - elapsed,
                    window=window,
                    cooldowns={"rejection": True},
                )
        return None

    def _minimum_minutes(self, window: str) -> int:
        if window == "midday":
            return max(self.auto.min_cycle_minutes, self.auto.midday_min_cycle_minutes)
        if window == "power_hour":
            return max(1, min(self.auto.min_cycle_minutes, 5))
        return self.auto.min_cycle_minutes

    def _recent_cycle_rejected(self, last_cycle: dict[str, Any], elapsed_minutes: float | None) -> bool:
        if elapsed_minutes is None:
            return False
        return bool(last_cycle.get("rejected")) and elapsed_minutes < self.auto.rejection_cooldown_minutes

    def _trigger_score(self, context: dict[str, Any]) -> tuple[float, str]:
        score = 0.0
        reasons: list[str] = []
        snapshots = context.get("snapshots") or {}
        intraday = context.get("intraday") or {}
        for symbol, snapshot in snapshots.items():
            spread = _spread_pct(snapshot)
            if spread is not None and spread > 0.01:
                score -= 10
                reasons.append(f"{symbol} spread is wide")
            day_change = abs(float(snapshot.get("day_change_pct") or 0))
            if day_change >= 0.0075:
                score += 22
                reasons.append(f"{symbol} moved {day_change:.2%} today")
        for symbol, data in intraday.items():
            bars = data.get("bars") or []
            move = abs(_bar_return(bars, 5) or 0)
            if move >= 0.004:
                score += 24
                reasons.append(f"{symbol} short-term momentum changed {move:.2%}")
            vwap_gap = abs(_price_vs_vwap(bars) or 0)
            if vwap_gap >= 0.004:
                score += 20
                reasons.append(f"{symbol} moved away from VWAP")
        if context.get("errors"):
            score -= 8
            reasons.append("context has source errors")
        if not reasons:
            return max(score, 0), "market context is calm"
        return max(score, 0), "; ".join(reasons[:3])

    def _next_spacing_minutes(self, elapsed_minutes: float | None, min_minutes: int) -> float:
        if elapsed_minutes is None:
            return self.auto.min_cycle_minutes
        max_remaining = max(1, self.auto.max_cycle_minutes - elapsed_minutes)
        min_remaining = max(1, min_minutes - elapsed_minutes)
        return min(max_remaining, max(min_remaining, self.auto.min_cycle_minutes))

    def _decision(
        self,
        decision: str,
        reason: str,
        *,
        minutes: float,
        window: str,
        trigger_score: float = 0,
        cooldowns: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
    ) -> SchedulerDecision:
        return SchedulerDecision(
            decision=decision,
            reason=reason,
            next_check_at=self.now + timedelta(minutes=max(minutes, 0.1)),
            window=window,
            trigger_score=trigger_score,
            cooldowns=cooldowns or {},
            context=context or {},
        )


def fixed_scheduler_event(interval_seconds: int, *, cycle: int | None = None) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "event": "scheduler",
        "decision": "run",
        "reason": "fixed interval mode",
        "next_check_at": (now + timedelta(seconds=interval_seconds)).isoformat(),
        "window": "fixed",
        "trigger_score": 0,
        "cooldowns": {},
        "cycle": cycle,
    }


def _aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _aware_utc(parsed)


def _parse_hhmm(value: str) -> time:
    hour, minute = value.split(":", 1)
    return time(int(hour), int(minute))


def _elapsed_minutes(cycle: dict[str, Any] | None, now: datetime) -> float | None:
    if not cycle:
        return None
    generated = _parse_datetime(cycle.get("generated_at"))
    if not generated:
        return None
    return max(0, (now - generated).total_seconds() / 60)


def _same_et_day(value: str | None, now: datetime) -> bool:
    parsed = _parse_datetime(value)
    if not parsed:
        return False
    return parsed.astimezone(ET).date() == now.astimezone(ET).date()


def _spread_pct(snapshot: dict[str, Any]) -> float | None:
    bid = _float_or_none(snapshot.get("latest_quote_bid"))
    ask = _float_or_none(snapshot.get("latest_quote_ask"))
    if bid is None or ask is None or bid <= 0 or ask <= 0:
        return None
    return (ask - bid) / ((ask + bid) / 2)


def _bar_return(bars: list[dict[str, Any]], lookback: int) -> float | None:
    if not bars:
        return None
    selected = bars[-lookback:]
    first = _float_or_none(selected[0].get("open") or selected[0].get("close"))
    last = _float_or_none(selected[-1].get("close"))
    if first is None or last is None or first <= 0:
        return None
    return (last - first) / first


def _price_vs_vwap(bars: list[dict[str, Any]]) -> float | None:
    weighted = 0.0
    volume_sum = 0.0
    for bar in bars:
        close = _float_or_none(bar.get("close"))
        volume = _float_or_none(bar.get("volume"))
        if close is None or volume is None:
            continue
        weighted += close * volume
        volume_sum += volume
    if not volume_sum or not bars:
        return None
    current = _float_or_none(bars[-1].get("close"))
    if current is None:
        return None
    vwap = weighted / volume_sum
    return (current - vwap) / vwap if vwap else None


def _float_or_none(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _sensitivity_threshold(value: str) -> float:
    return {
        "aggressive": 35,
        "balanced": 50,
        "conservative": 65,
    }.get(value, 50)
