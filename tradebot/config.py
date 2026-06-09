from __future__ import annotations

import math
import os
import json
import tomllib
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path


@dataclass(frozen=True)
class RiskConfig:
    max_order_notional: float = 500.0
    max_cycle_notional: float = 0.0
    max_orders_per_cycle: int = 0
    max_position_pct: float = 0.20
    cash_reserve_pct: float = 0.10
    min_trade_notional: float = 25.0
    price_slippage_pct: float = 0.003
    allow_buys: bool = True
    allow_sells: bool = True
    max_portfolio_beta: float = 0.0
    max_portfolio_var_pct: float = 0.0
    max_stress_loss_pct: float = 0.0
    # Diversification gates. 0 / 1.0 disables.
    # Per single-name (non-ETF) cap, applied to options + individual stocks.
    max_single_name_pct: float = 0.10
    # Per-sector cap on combined market value.
    max_sector_pct: float = 0.35
    # Minimum number of distinct positions before any single name >5% is allowed.
    min_positions_for_concentration: int = 0
    # Fractional Kelly / vol-target sizing helpers.
    risk_per_trade_pct: float = 0.0075  # 0.75% account risk per trade
    fractional_kelly: float = 0.25
    # Circuit-breaker: pause new BUYs when account drawdown from rolling
    # peak exceeds this fraction. 0 disables. Sells remain allowed.
    daily_drawdown_pause_pct: float = 0.05
    drawdown_flat_pct: float = 0.10
    # Cooldown after N consecutive losing cycles before new BUYs.
    loss_streak_cooldown: int = 3
    # Behavioural exit defaults — used to build per-position exit plans.
    stop_atr_multiple: float = 2.5
    target_r_multiple: float = 3.0
    time_stop_days: int = 20


@dataclass(frozen=True)
class PermissionsConfig:
    asset_classes: list[str] = field(default_factory=lambda: ["equity", "etf", "option"])
    allow_options: bool = True
    allow_naked_options: bool = True
    allow_spreads: bool = True
    paper_only: bool = True


@dataclass(frozen=True)
class LiveTradingConfig:
    enabled: bool = False
    acknowledgement_env: str = "TRADEBOT_LIVE_ACK"
    acknowledgement_phrase: str = "I_UNDERSTAND_REAL_MONEY_RISK"
    require_cli_ack: bool = True
    allow_ai_strategy: bool = False
    allow_autonomous: bool = False
    max_account_equity: float = 0.0


@dataclass(frozen=True)
class OptionsConfig:
    profile: str = "yolo_paper"
    allowed_underlyings: list[str] = field(default_factory=lambda: ["SPY", "QQQ"])
    min_dte: int = 0
    max_dte: int = 45
    contract_limit: int = 100
    max_contracts_per_order: int = 10
    max_estimated_premium_per_order: float = 100_000.0
    allow_long_calls: bool = True
    allow_long_puts: bool = True
    allow_short_calls: bool = True
    allow_short_puts: bool = True
    allow_0dte: bool = True


@dataclass(frozen=True)
class AIBehaviorConfig:
    prompt_preset: str = "aggressive_fillable_options"
    system_prompt: str = (
        "You are an extremely aggressive paper-trading engine. Lean heavily into options — long "
        "calls, long puts, naked short calls, naked short puts, high-conviction directional bets — "
        "whenever permissions and risk config allow. Accept large drawdowns to chase asymmetric "
        "upside. HOWEVER, the single most important constraint is that every order you propose "
        "MUST be fillable by the broker on this cycle. Unfilled orders are the worst outcome "
        "because they leave capital idle. Concrete rules: (a) Only propose option contracts whose "
        "expiration_date is strictly LATER than the as_of date provided in the state — never "
        "same-day or past-day expirations, because Alpaca rejects them as expired. (b) Only "
        "propose contracts where tradable is true. (c) Set limit_price within ~10% of the "
        "contract's last_close_price (or quote mid for equities) so the order is realistic. "
        "(d) Size every trade above risk.min_trade_notional and below both risk.max_order_notional "
        "and current buying_power. (e) If no listed option contract has an expiration strictly "
        "after as_of, do not force an option — propose an aggressive equity/ETF buy from "
        "allowed_symbols instead."
    )
    goal: str = "Maximize asymmetric upside using aggressive option trades that actually execute. Filled risk beats unfilled bravado."
    style: str = "aggressive_options_must_fill"
    time_horizon: str = "intraday_to_swing"
    benchmark_goal: str = "Massively outperform SPY and QQQ via aggressive option exposure. Drawdown is acceptable; unfilled orders are not."
    custom_instructions: str = (
        "Be as aggressive as the risk and permissions configs allow — concentrated, "
        "high-conviction, options-heavy. ABSOLUTE RULE: every option you propose must be actually "
        "fillable RIGHT NOW. Before picking a contract, confirm its expiration_date is STRICTLY "
        "AFTER state.as_of_date, tradable is true, limit_price is within ~10% of last_close_price, "
        "and notional fits remaining buying_power. If no contract qualifies, fall back to an "
        "aggressive equity/ETF buy from allowed_symbols."
    )
    prefer_options: bool = True
    prefer_0dte: bool = False
    allow_contrarian: bool = True


@dataclass(frozen=True)
class MarketContextConfig:
    enabled: bool = True
    include_alpaca_context: bool = True
    include_public_news: bool = True
    include_public_market_data: bool = True
    include_technical_indicators: bool = True
    include_macro_indicators: bool = True
    include_intraday_microstructure: bool = True
    include_public_alt_data: bool = True
    include_decision_memory: bool = True
    request_timeout_seconds: float = 4.0
    technical_range: str = "3mo"
    macro_symbols: list[str] = field(
        default_factory=lambda: [
            "SPY",
            "QQQ",
            "IWM",
            "TLT",
            "GLD",
            "USO",
            "UUP",
            "^VIX",
            "^VIX3M",
            "^VVIX",
            "^TNX",
            "^IRX",
            "HYG",
            "LQD",
        ]
    )
    max_news_items_per_symbol: int = 5
    max_macro_items: int = 8
    max_symbols: int = 12
    max_macro_symbols: int = 14
    max_alt_data_items_per_symbol: int = 3
    max_prompt_news_items: int = 12
    max_prompt_macro_items: int = 6
    max_prompt_option_contracts: int = 40
    max_prompt_memory_items: int = 5


@dataclass(frozen=True)
class AutonomousConfig:
    mode: str = "smart"
    open_delay_minutes: int = 10
    min_cycle_minutes: int = 5
    max_cycle_minutes: int = 45
    midday_min_cycle_minutes: int = 20
    closing_new_risk_cutoff: str = "15:45"
    error_cooldown_minutes: int = 10
    rejection_cooldown_minutes: int = 15
    trigger_sensitivity: str = "balanced"


@dataclass(frozen=True)
class StrategyConfig:
    target_allocations: dict[str, float]
    allowed_symbols: tuple[str, ...] = ()
    rebalance_threshold_pct: float = 0.03

    @property
    def tradable_symbols(self) -> tuple[str, ...]:
        return self.allowed_symbols or tuple(sorted(self.target_allocations))


@dataclass(frozen=True)
class AlpacaConfig:
    paper: bool = True
    api_key: str | None = None
    secret_key: str | None = None
    base_url: str | None = None
    data_url: str = "https://data.alpaca.markets"


@dataclass(frozen=True)
class OpenCodeConfig:
    model: str = "openai/gpt-5.5"
    fallback_models: list[str] = field(default_factory=list)
    variant: str = "medium"
    timeout_seconds: int = 60
    attach_url: str | None = None
    enable_critic: bool = True
    max_prompt_preview_chars: int = 2000


@dataclass(frozen=True)
class SimulatedConfig:
    initial_cash: float = 100_000.0
    default_price: float = 100.0
    prices: dict[str, float] = field(default_factory=dict)
    positions: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class AppConfig:
    risk: RiskConfig
    permissions: PermissionsConfig
    live_trading: LiveTradingConfig
    options: OptionsConfig
    ai_behavior: AIBehaviorConfig
    strategy: StrategyConfig
    alpaca: AlpacaConfig
    opencode: OpenCodeConfig
    simulated: SimulatedConfig
    report_dir: Path = Path("reports")
    database_path: Path = Path("data/tradebot.sqlite3")
    ai_behavior_path: Path = Path("data/ai_behavior.json")
    market_context: MarketContextConfig = field(default_factory=MarketContextConfig)
    autonomous: AutonomousConfig = field(default_factory=AutonomousConfig)


def load_config(path: Path) -> AppConfig:
    raw = tomllib.loads(path.read_text())

    risk = RiskConfig(**raw.get("risk", {}))
    _validate_risk_bounds(risk)
    permissions = PermissionsConfig(**raw.get("permissions", {}))
    live_trading = LiveTradingConfig(**raw.get("live_trading", {}))
    options_raw = raw.get("options", {})
    options = OptionsConfig(
        **{
            **options_raw,
            "allowed_underlyings": [
                symbol.upper()
                for symbol in options_raw.get("allowed_underlyings", ["SPY", "QQQ"])
            ],
        }
    )
    ai_behavior_path = Path(raw.get("ai_behavior_path", "data/ai_behavior.json"))
    ai_behavior = load_ai_behavior(
        defaults=AIBehaviorConfig(**raw.get("ai_behavior", {})),
        override_path=ai_behavior_path,
    )
    market_context = MarketContextConfig(**raw.get("market_context", {}))
    autonomous = AutonomousConfig(**raw.get("autonomous", {}))
    strategy_raw = raw.get("strategy", {})
    target_allocations = {
        symbol.upper(): float(weight)
        for symbol, weight in strategy_raw.get("target_allocations", {}).items()
    }
    if not target_allocations:
        raise ValueError("strategy.target_allocations must contain at least one symbol")
    allocation_sum = sum(target_allocations.values())
    if allocation_sum <= 0 or allocation_sum > 1:
        raise ValueError("strategy.target_allocations must sum to a value in (0, 1]")
    configured_allowed = _unique_symbols(strategy_raw.get("allowed_symbols", []))
    if configured_allowed:
        allowed_symbols = tuple(
            configured_allowed
            + [symbol for symbol in sorted(target_allocations) if symbol not in configured_allowed]
        )
    else:
        allowed_symbols = tuple(sorted(target_allocations))
    strategy = StrategyConfig(
        target_allocations=target_allocations,
        allowed_symbols=allowed_symbols,
        rebalance_threshold_pct=float(strategy_raw.get("rebalance_threshold_pct", 0.03)),
    )

    alpaca_raw = raw.get("alpaca", {})
    paper = bool(alpaca_raw.get("paper", True))
    alpaca = AlpacaConfig(
        paper=paper,
        api_key=alpaca_raw.get("api_key") or os.getenv("ALPACA_API_KEY"),
        secret_key=alpaca_raw.get("secret_key") or os.getenv("ALPACA_SECRET_KEY"),
        base_url=alpaca_raw.get("base_url"),
        data_url=alpaca_raw.get("data_url", "https://data.alpaca.markets"),
    )

    opencode_raw = raw.get("opencode", {})
    opencode = OpenCodeConfig(
        model=opencode_raw.get("model") or os.getenv("OPENCODE_MODEL") or "openai/gpt-5.5",
        fallback_models=[
            str(model)
            for model in opencode_raw.get("fallback_models", [])
        ],
        variant=opencode_raw.get("variant") or os.getenv("OPENCODE_VARIANT") or "medium",
        timeout_seconds=int(opencode_raw.get("timeout_seconds", 60)),
        attach_url=opencode_raw.get("attach_url") or os.getenv("OPENCODE_ATTACH_URL"),
        enable_critic=bool(opencode_raw.get("enable_critic", True)),
        max_prompt_preview_chars=int(opencode_raw.get("max_prompt_preview_chars", 2000)),
    )

    simulated_raw = raw.get("simulated", {})
    simulated = SimulatedConfig(
        initial_cash=float(simulated_raw.get("initial_cash", 100_000.0)),
        default_price=float(simulated_raw.get("default_price", 100.0)),
        prices={
            symbol.upper(): float(price)
            for symbol, price in simulated_raw.get("prices", {}).items()
        },
        positions={
            symbol.upper(): float(qty)
            for symbol, qty in simulated_raw.get("positions", {}).items()
        },
    )

    return AppConfig(
        risk=risk,
        permissions=permissions,
        live_trading=live_trading,
        options=options,
        ai_behavior=ai_behavior,
        market_context=market_context,
        autonomous=autonomous,
        strategy=strategy,
        alpaca=alpaca,
        opencode=opencode,
        simulated=simulated,
        report_dir=Path(raw.get("report_dir", "reports")),
        database_path=Path(raw.get("database_path", "data/tradebot.sqlite3")),
        ai_behavior_path=ai_behavior_path,
    )


def _validate_risk_bounds(risk: RiskConfig) -> None:
    """Reject config that would silently disable a protection.

    A risk config is the last line of defense before orders reach a broker, so
    nonsensical values (a negative cash reserve, a 5000% position cap, a
    negative notional ceiling) must fail loudly at load time rather than quietly
    weakening the guardrails. ``0`` is a deliberate "disabled" sentinel for the
    optional caps and is allowed where the code already treats it that way.
    """
    errors: list[str] = []

    # Fractions that must lie in [0, 1].
    fraction_fields = {
        "max_position_pct": risk.max_position_pct,
        "max_single_name_pct": risk.max_single_name_pct,
        "max_sector_pct": risk.max_sector_pct,
        "cash_reserve_pct": risk.cash_reserve_pct,
        "price_slippage_pct": risk.price_slippage_pct,
        "risk_per_trade_pct": risk.risk_per_trade_pct,
        "fractional_kelly": risk.fractional_kelly,
        "daily_drawdown_pause_pct": risk.daily_drawdown_pause_pct,
        "drawdown_flat_pct": risk.drawdown_flat_pct,
        "max_portfolio_var_pct": risk.max_portfolio_var_pct,
        "max_stress_loss_pct": risk.max_stress_loss_pct,
    }
    for name, value in fraction_fields.items():
        if not _is_finite_number(value):
            errors.append(f"risk.{name} must be a finite number")
        elif value < 0 or value > 1:
            errors.append(f"risk.{name} must be between 0 and 1 (got {value})")

    # Non-negative notional / count ceilings (0 = disabled where applicable).
    nonneg_fields = {
        "max_order_notional": risk.max_order_notional,
        "max_cycle_notional": risk.max_cycle_notional,
        "min_trade_notional": risk.min_trade_notional,
        "max_orders_per_cycle": risk.max_orders_per_cycle,
        "max_portfolio_beta": risk.max_portfolio_beta,
        "stop_atr_multiple": risk.stop_atr_multiple,
        "target_r_multiple": risk.target_r_multiple,
        "time_stop_days": risk.time_stop_days,
        "loss_streak_cooldown": risk.loss_streak_cooldown,
        "min_positions_for_concentration": risk.min_positions_for_concentration,
    }
    for name, value in nonneg_fields.items():
        if not _is_finite_number(value):
            errors.append(f"risk.{name} must be a finite number")
        elif value < 0:
            errors.append(f"risk.{name} must not be negative (got {value})")

    # max_order_notional of 0 would reject every order; flag it as almost
    # certainly a mistake rather than a deliberate "disabled" sentinel.
    if _is_finite_number(risk.max_order_notional) and risk.max_order_notional == 0:
        errors.append("risk.max_order_notional must be > 0 (0 rejects every order)")
    # A min above the per-order max can never be satisfied.
    if (
        _is_finite_number(risk.min_trade_notional)
        and _is_finite_number(risk.max_order_notional)
        and risk.max_order_notional > 0
        and risk.min_trade_notional > risk.max_order_notional
    ):
        errors.append(
            "risk.min_trade_notional cannot exceed risk.max_order_notional "
            f"({risk.min_trade_notional} > {risk.max_order_notional})"
        )

    if errors:
        raise ValueError("Invalid [risk] configuration: " + "; ".join(errors))


def _is_finite_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _unique_symbols(raw_symbols: object) -> list[str]:
    if not isinstance(raw_symbols, list):
        return []
    symbols: list[str] = []
    seen: set[str] = set()
    for raw_symbol in raw_symbols:
        symbol = str(raw_symbol).strip().upper()
        if symbol and symbol not in seen:
            symbols.append(symbol)
            seen.add(symbol)
    return symbols


def load_ai_behavior(*, defaults: AIBehaviorConfig, override_path: Path) -> AIBehaviorConfig:
    if not override_path.exists():
        return defaults
    raw = json.loads(override_path.read_text())
    if not isinstance(raw, dict):
        raise ValueError("ai behavior override must be a JSON object")
    return merge_ai_behavior(defaults, raw)


# Upper bound on any single AI-behavior text field. The richest built-in preset
# prompt is well under 1k chars; this generous ceiling bounds token-budget blowups
# and limits the blast radius if the behavior file is tampered with or a huge
# string is pasted into the settings editor.
_MAX_AI_BEHAVIOR_FIELD_CHARS = 8000


def merge_ai_behavior(base: AIBehaviorConfig, updates: dict) -> AIBehaviorConfig:
    allowed = set(asdict(base))
    clean = {key: value for key, value in updates.items() if key in allowed}
    text_fields = [
        "goal",
        "style",
        "prompt_preset",
        "system_prompt",
        "time_horizon",
        "benchmark_goal",
        "custom_instructions",
    ]
    for field_name in text_fields:
        if field_name in clean:
            clean[field_name] = str(clean[field_name]).strip()[:_MAX_AI_BEHAVIOR_FIELD_CHARS]
    for field_name in ["prefer_options", "prefer_0dte", "allow_contrarian"]:
        if field_name in clean:
            clean[field_name] = bool(clean[field_name])
    return replace(base, **clean)


def save_ai_behavior(path: Path, behavior: AIBehaviorConfig) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(behavior), indent=2, sort_keys=True) + "\n")
