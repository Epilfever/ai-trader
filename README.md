# Tradebot

Broker-agnostic trading automation that follows the standard quant workflow —
**research → simulate → paper → live** — with hard safety gates between each stage:

- `backtest`: historical replay of a strategy over real daily bars, look-ahead-safe,
  through the same risk engine that runs live. The research stage: prove a strategy
  before risking anything.
- `simulated`: local fills with a real tracked cost basis, useful for validation and development.
- `alpaca`: autonomous order placement through Alpaca paper or live trading APIs.
- `manual-ticket`: a low-friction order ticket for brokers that do not expose a safe personal trading API, such as Robinhood equities.

This project does not provide investment advice. It executes the allocation rules you configure and applies local risk limits before submitting anything.

## Backtesting (research stage)

Replay the configured target-allocation strategy over real historical bars before
committing to paper or live trading:

```bash
python -m tradebot.cli --config configs/example.toml backtest --data-range 2y
python -m tradebot.cli --config configs/example.toml backtest --data-range 5y --rebalance-every-days 21 --json
```

The backtester is **look-ahead-safe** (each simulated day only sees bars at or before
that day's close), reuses the exact `validate_orders` risk gates used live, models
realistic limit fills (a limit only fills if the day's high/low range crossed it), and
benchmarks the portfolio against SPY/QQQ buy-and-hold. It reports total return, CAGR,
annualized volatility, Sharpe, Sortino, max drawdown, win rate, and alpha vs the
benchmarks. In the macOS app, use the **Backtest** tab.

A strategy that cannot beat SPY/QQQ on a risk-adjusted basis in a backtest is unlikely
to do better with real money — that is the point of running it first.

## Quick Start

Run a safe simulated dry run:

```bash
python -m tradebot.cli --config configs/example.toml --broker simulated run-cycle
```

Execute against the simulator:

```bash
python -m tradebot.cli --config configs/example.toml --broker simulated run-cycle --execute
```

Generate a manual order ticket:

```bash
python -m tradebot.cli --config configs/example.toml --broker simulated manual-ticket
```

Run tests:

```bash
python -m unittest discover -s tests
swift test
```

## Swift Dashboard

The macOS dashboard is a SwiftPM SwiftUI app that controls the Python engine through JSON commands.

```bash
swift run TradingDashboard
```

For a bundled app launch with a foreground Dock app:

```bash
./script/build_and_run.sh --verify
```

The dashboard includes command controls, paper execution, AI paper execution, autonomous mode start/stop, a kill switch, order audit views, settings, SPY/QQQ benchmark performance charts, and a **Backtest** tab for historical strategy replay.

Every screen carries an always-visible **mode banner** that names the current execution
surface — `BACKTEST` (slate), `SIMULATED` (cyan), `PAPER TRADING` (green), or
`LIVE — REAL MONEY` (red) — so there is never any ambiguity about whether an action can
touch real money. The banner escalates in color toward red as the mode gets more dangerous.

## Alpaca Paper Trading

Create Alpaca paper keys, then export them:

```bash
export ALPACA_API_KEY="..."
export ALPACA_SECRET_KEY="..."
python -m tradebot.cli --broker alpaca --config configs/example.toml check
python -m tradebot.cli --broker alpaca --config configs/example.toml run-cycle
```

The first Alpaca `run-cycle` is dry-run by default. Add `--execute` only when the proposed orders look correct:

```bash
python -m tradebot.cli --broker alpaca --config configs/example.toml run-cycle --execute
```

You can also place those two values in a local `.env` file. `.env` is ignored by git.

## Strategy

The included strategy is a target-allocation rebalancer. You define target weights in `configs/example.toml`; the engine compares them to current holdings and produces limit orders when drift exceeds `rebalance_threshold_pct`.

The default config is currently a paper-only YOLO profile. It allows equities, ETFs, and single-leg options in Alpaca paper, including naked short calls/puts when the model proposes them. Live trading is locked behind separate config, environment, and CLI acknowledgements.

`[strategy.target_allocations]` controls only the rebalance strategy. AI trading uses the broader `[strategy].allowed_symbols` list, so the dashboard's allowed universe can include major liquid stocks without forcing the rebalancer to buy all of them.

The AI strategy is available with:

```bash
python -m tradebot.cli --broker simulated --config configs/example.toml run-cycle --strategy ai --json
```

AI trades are constrained to configured symbols and still pass through local risk controls. The default app profile remains paper-only; live AI requires the explicit live gates below.
The default OpenCode model is direct OpenAI `openai/gpt-5.5` with `variant = "medium"` reasoning effort, matching the local OpenCode model list and `opencode run --variant` support.
If that primary model hits a budget or timeout ceiling, the provider can retry configured cheaper/free fallback models with low reasoning effort. The example config keeps GPT-5.5 as primary and falls back to direct OpenAI `openai/gpt-5.4-mini`, then `opencode/deepseek-v4-flash-free`.
When the macOS dashboard is launched from Finder or `/Applications`, it builds a safe command PATH for Python and can also use `OPENCODE_BIN=/absolute/path/to/opencode` if the CLI lives outside standard shell paths.

Before the model is called, the AI harness now builds a market context packet from the broker and public data sources. Alpaca paper/live runs can include market clock, stock snapshots, intraday bars, tape prints, VWAP/deviation, and time-to-close execution context. All AI runs can include quote spread/liquidity summaries, option-chain summaries with IV/greeks/open-interest fields when available, Yahoo/Stooq price context, macro regime ratios such as VIX/VIX3M and HYG/LQD, source-scored news with freshness/sentiment/materiality, SEC EDGAR recent-filings hooks, and prior mark-to-market outcomes. These fetches are fail-soft: source errors are recorded in `ai_market_context.errors` and passed to the model instead of blocking a cycle.

The first model pass is followed by a critic pass when `[opencode].enable_critic = true`. The critic can stand down, remove, or reduce proposed trades before local risk validation. Every AI report stores `ai_prompt_hash`, a bounded prompt preview, and model telemetry so decisions can be replayed and model changes can be compared.

The harness also adds a prompt-quality loop:

```bash
python -m tradebot.cli --broker simulated --config configs/example.toml harness-eval --json
```

That command scores the latest AI cycle for context breadth, technical/macro indicators, portfolio and decision memory, structured decision fields, evidence linkage, risk/fillability, and data quality.

Tune that layer in `[market_context]`:

```toml
[market_context]
enabled = true
include_alpaca_context = true
include_public_news = true
include_public_market_data = true
include_technical_indicators = true
include_macro_indicators = true
include_intraday_microstructure = true
include_public_alt_data = true
include_decision_memory = true
request_timeout_seconds = 4
technical_range = "3mo"
macro_symbols = ["SPY", "QQQ", "IWM", "TLT", "GLD", "USO", "UUP", "^VIX", "^VIX3M", "^VVIX", "^TNX", "^IRX", "HYG", "LQD"]
max_news_items_per_symbol = 5
max_macro_items = 8
max_symbols = 12
max_macro_symbols = 14
max_alt_data_items_per_symbol = 3
max_prompt_news_items = 12
max_prompt_macro_items = 6
max_prompt_option_contracts = 40
max_prompt_memory_items = 5
```

## Machine-Readable Commands

```bash
python -m tradebot.cli --broker simulated --config configs/example.toml status --json
python -m tradebot.cli --broker simulated --config configs/example.toml run-cycle --json
python -m tradebot.cli --broker simulated --config configs/example.toml run-cycle --execute --strategy ai --json
python -m tradebot.cli --broker simulated --config configs/example.toml daemon --json-events
python -m tradebot.cli --broker simulated --config configs/example.toml snapshot --json
python -m tradebot.cli --broker simulated --config configs/example.toml history --json
python -m tradebot.cli --broker simulated --config configs/example.toml behavior --json
```

## Autonomous Mode

Autonomous mode runs repeated AI paper-execution cycles after you start it. In the app:

- click `Start Autonomous` in Command Center or AI Trader
- use Smart Auto by default, or switch to Fixed Interval in Settings
- tune Smart Auto's open delay, min/max cadence, midday throttle, close cutoff, trigger sensitivity, and cooldowns in the Advanced panel
- optionally enable auto-start when the app opens
- use the toolbar kill switch to stop execution immediately

The underlying CLI path is:

```bash
python -m tradebot.cli --broker alpaca --config configs/example.toml daemon --execute --strategy ai --json-events --auto-mode smart
```

Use `--auto-mode fixed --interval-seconds 300` for the old fixed cadence. Use `--dry-run-scheduler --json-events` to inspect the next Smart Auto decision without submitting orders.

Autonomous mode remains paper-only unless you explicitly unlock live autonomous execution in `[live_trading]`.

## AI Behavior Settings

The app settings window can edit the AI mandate used for the next dry run or paper execution:

- trading style
- goal and benchmark objective
- time horizon
- custom instructions
- detailed system prompt preset, from conservative capital preservation to paper gambling
- options, 0DTE, and contrarian preferences

Saved app changes are written to `data/ai_behavior.json` and layered over `[ai_behavior]` defaults in `configs/example.toml`. There is no hard max-trades cap in the AI behavior layer. Risk controls, permissions, and live-trading gates still run after the model responds.

## Safety Controls

Risk controls are local and checked before submission:

- `max_order_notional`
- `max_cycle_notional`
- `max_orders_per_cycle`
- `max_position_pct`
- `cash_reserve_pct`
- `min_trade_notional`
- `allow_buys`
- `allow_sells`
- permission checks for asset class, options, naked option sells, contract count, and premium limits
- limit-price slippage buffer

## Real-Money Unlocks

Live Alpaca execution now requires all of these gates:

1. `[alpaca].paper = false`
2. `[permissions].paper_only = false`
3. `[live_trading].enabled = true`
4. `TRADEBOT_LIVE_ACK=I_UNDERSTAND_REAL_MONEY_RISK`
5. the command flag `--i-understand-real-money-risk`

AI live execution additionally requires `[live_trading].allow_ai_strategy = true`; live autonomous mode requires `[live_trading].allow_autonomous = true`.

The extreme risk modes are still possible, including options and naked options, but they must be enabled explicitly in `[permissions]`, `[options]`, and `[live_trading]`. Start with a small `max_order_notional`, consider setting `max_account_equity`, and run a dry cycle immediately before every live execute.

## Robinhood-Like Manual Flow

For Robinhood stocks/ETFs/options, the safe low-friction flow is:

1. Run `manual-ticket`.
2. Review `reports/manual_orders.md`.
3. Enter the listed orders manually in Robinhood.

Robinhood crypto has an official API, but this project starts with Alpaca for stocks because it has a mature official paper-trading path.
