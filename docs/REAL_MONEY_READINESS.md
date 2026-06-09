# Real-Money Readiness

This app has three execution surfaces:

- Python engine: `tradebot/cli.py`, `tradebot/engine.py`, broker adapters, strategy, risk, persistence, and reports.
- Alpaca broker adapter: `tradebot/brokers/alpaca.py`, using paper or live Alpaca URLs from `[alpaca].paper`.
- macOS dashboard: `TradingDashboard/`, which shells into the Python CLI and intentionally does not pass live-trading acknowledgements.

## Current Posture

The checked-in example config is aggressive paper trading:

- high per-order notional
- no cash reserve
- 100% max position
- options enabled
- naked option sells enabled
- 0DTE allowed
- live trading locked

That is useful for paper stress testing. It is not the recommended first real-money config.

## Real-Money Gates

Live Alpaca order submission requires every gate below:

- `[alpaca].paper = false`
- `[permissions].paper_only = false`
- `[live_trading].enabled = true`
- `TRADEBOT_LIVE_ACK=I_UNDERSTAND_REAL_MONEY_RISK`
- `--i-understand-real-money-risk`

Additional gates:

- AI live trading requires `[live_trading].allow_ai_strategy = true`.
- Live autonomous mode requires `[live_trading].allow_autonomous = true`.
- `live_trading.max_account_equity` can block execution if the account is larger than the configured ceiling.

## Risk Controls Enforced Before Submission

The risk engine rejects invalid or disallowed orders before broker submission:

- non-positive or non-finite notional, quantity, or limit price
- per-order notional over `max_order_notional`
- total accepted cycle notional over `max_cycle_notional` when set
- accepted order count over `max_orders_per_cycle` when set
- buys or sells when disabled
- cash reserve violations for stock and long-option buys
- stock position concentration over `max_position_pct`
- stock sells without a tracked position
- disabled asset classes
- disabled options
- option underlyings outside `options.allowed_underlyings`
- option quantity over `max_contracts_per_order`
- option premium over `max_estimated_premium_per_order`
- naked option sells when disabled
- disabled long/short call/put directions when represented in `option_strategy`

## First Live-Money Progression

1. Use a separate live config file instead of editing `configs/example.toml`.
2. Start with equities only, one order per cycle, and a very small `max_order_notional`.
3. Run `check` against Alpaca live.
4. Run a dry `run-cycle` and inspect `reports/cycles.jsonl`.
5. Run one live `run-cycle --execute --i-understand-real-money-risk`.
6. Inspect Alpaca, the JSONL report, and the SQLite history before increasing limits.
7. Only enable live AI after several manual/rebalance live cycles.
8. Only enable live autonomous mode after live AI has behaved correctly at small size.

## Extreme High-Risk Mode

Extreme risk is still supported, but it should be explicit:

- keep the live gates enabled
- set finite `max_order_notional`, `max_cycle_notional`, and `max_orders_per_cycle`
- set finite `max_contracts_per_order` and `max_estimated_premium_per_order`
- enable options and naked options deliberately
- set `allow_ai_strategy` only when you want AI to place live orders
- set `allow_autonomous` only when you want repeated unattended live execution
