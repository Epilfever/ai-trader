# Operations Runbook

## Modes

`run-cycle` performs one decision cycle. It reads account state, generates rebalance orders, applies risk controls, writes a JSONL audit record, and optionally submits orders.

`daemon` repeats cycles in either Smart Auto mode or fixed-interval mode. In the app this is exposed as Autonomous Mode. Use `--max-cycles` during testing.

`manual-ticket` writes `reports/manual_orders.md` for manual entry at a broker that does not expose a safe personal trading API.

The Swift dashboard can run the same modes from a native macOS app:

```bash
./script/build_and_run.sh --verify
```

## Recommended Progression

1. Simulated dry run:

```bash
python -m tradebot.cli --broker simulated --config configs/example.toml run-cycle
```

2. Simulated execution:

```bash
python -m tradebot.cli --broker simulated --config configs/example.toml run-cycle --execute
```

3. Simulated Smart Auto scheduler test:

```bash
python -m tradebot.cli --broker simulated --config configs/example.toml daemon --auto-mode smart --dry-run-scheduler --json-events
```

4. Alpaca paper readiness:

```bash
python -m tradebot.cli --broker alpaca --config configs/example.toml check
```

5. Alpaca paper dry run:

```bash
python -m tradebot.cli --broker alpaca --config configs/example.toml run-cycle
```

6. Alpaca paper execution:

```bash
python -m tradebot.cli --broker alpaca --config configs/example.toml run-cycle --execute
```

7. Alpaca paper autonomous mode:

```bash
python -m tradebot.cli --broker alpaca --config configs/example.toml daemon --execute --strategy ai --json-events --auto-mode smart
```

Smart Auto is the default autonomous mode. It waits through the opening delay, adapts cadence by market window, emits scheduler events, and cools down after errors or rejected orders. Use `--auto-mode fixed --interval-seconds 300` to force the old fixed loop.

In the macOS app, use `Start Autonomous` from Command Center or AI Trader. Settings controls Smart Auto mode, advanced scheduler thresholds, fixed interval fallback, and whether autonomous mode starts automatically when the app opens.

## Risk Checklist

Before any `--execute` run against a real broker:

- Confirm `target_allocations` match your actual intended allocation.
- Confirm `[strategy].allowed_symbols` is the AI trading universe you want; it can be broader than the rebalance targets.
- Confirm `max_order_notional` is lower than the largest single order you are comfortable with.
- Confirm `max_position_pct` prevents accidental concentration.
- Confirm `cash_reserve_pct` leaves enough cash for your account needs.
- Run without `--execute` first and inspect the proposed orders.

## Audit Trail

Every cycle appends to `reports/cycles.jsonl`. Manual tickets are written to `reports/manual_orders.md`.

SQLite history is stored at `data/tradebot.sqlite3`. The app uses that database for cycle history, order audit tables, account snapshots, and SPY/QQQ benchmark charts.

## OpenCode AI Mode

AI paper trading uses the OpenCode CLI first. Configure the model and reasoning variant in `configs/example.toml` under `[opencode]`. The current default is direct OpenAI `model = "openai/gpt-5.5"` and `variant = "medium"`.

The dashboard sets a GUI-safe PATH before it launches Python, including common Homebrew, local-bin, Bun, and NVM Node install locations. If OpenCode is installed somewhere unusual, set `OPENCODE_BIN=/absolute/path/to/opencode` before launching the app.

If OpenCode is missing, unauthenticated, blocked by network permissions, or returns invalid JSON, the bot fails closed and submits no orders.

OpenCode prompts include account state, positions, quotes, risk limits, and allowed symbols. The allowed symbols come from `[strategy].allowed_symbols` when set, plus any rebalance target symbols. Treat an AI cycle as a financial-data export to the configured model provider.

The current paper profile is intentionally aggressive: options are enabled, naked single-leg calls and puts are allowed in paper, 0DTE is allowed, and cash reserve is set to zero. Live trading remains locked by `alpaca.paper = true` plus the separate live gate below.

## Live Trading Gate

Live Alpaca order submission is intentionally annoying to enable. A live `--execute` command must pass every gate:

- `[alpaca].paper = false`
- `[permissions].paper_only = false`
- `[live_trading].enabled = true`
- `TRADEBOT_LIVE_ACK=I_UNDERSTAND_REAL_MONEY_RISK`
- `--i-understand-real-money-risk`

Live AI execution also requires `[live_trading].allow_ai_strategy = true`. Live autonomous execution also requires `[live_trading].allow_autonomous = true`.

Recommended first live-money posture:

```toml
[risk]
max_order_notional = 100
max_cycle_notional = 100
max_orders_per_cycle = 1
max_position_pct = 0.10
cash_reserve_pct = 0.50
allow_buys = true
allow_sells = true

[permissions]
asset_classes = ["equity", "etf"]
allow_options = false
allow_naked_options = false
paper_only = false

[live_trading]
enabled = true
allow_ai_strategy = false
allow_autonomous = false
max_account_equity = 1000
```

For an explicit high-risk live profile, raise those limits deliberately rather than removing the gates. Keep `max_order_notional` finite, keep `max_contracts_per_order` finite, and run a dry cycle immediately before the live command so the proposed orders are in the audit log before submission.

## AI Behavior Tuning

Open the macOS Settings window to edit the model's current mandate. The controls save to `data/ai_behavior.json`, which overrides the `[ai_behavior]` defaults in `configs/example.toml`.

Useful knobs:

- `prompt_preset`: the selected prebuilt system prompt profile.
- `system_prompt`: the detailed model behavior mandate sent into the next AI cycle.
- `goal`: the model's primary objective.
- `style`: balanced, aggressive, YOLO, contrarian, or defensive.
- `benchmark_goal`: how it should think about SPY/QQQ comparison.
- `custom_instructions`: extra plain-English behavior rules.
- `prefer_options`, `prefer_0dte`, `allow_contrarian`: prompt preferences for the next AI cycle.

The app intentionally does not impose a hard max-trades cap in this behavior layer. Submitted orders are still constrained by allowed symbols/contracts, permissions, live-trading gates, and the local risk rules.

## AI Harness Auditability

AI cycles now store a prompt hash, bounded prompt preview, provider telemetry, critic output, and mark-to-market outcomes for prior proposed trades when current quotes are available. The prompt asks for an explicit `recommended_action` of `trade` or `abstain`; abstention is expected when evidence is stale, conflicting, or unfillable.

Context collection can include intraday microstructure, VWAP deviation, time-to-close, option IV/greeks/open-interest fields when a broker/source provides them, VIX term structure, credit and yield proxies, source-scored news, SEC EDGAR recent filings, and realized outcomes from prior decisions. Use:

```bash
python -m tradebot.cli --broker simulated --config configs/example.toml harness-eval --json
```

to inspect whether the latest AI cycle has the richer context and audit trail populated.
