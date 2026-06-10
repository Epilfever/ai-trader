# Robinhood Agentic Trader

A personal trading agent for **Robinhood Agentic Trading**: a headless
**Claude Code** session researches the market, decides, and places real equity
orders in the dedicated Robinhood agentic account through Robinhood's official
MCP server (`agent.robinhood.com/mcp/trading`) — wrapped in hard local
guardrails and a native macOS dashboard.

No model API keys, no per-token cost: the agent runs on the local `claude` CLI
and its subscription auth, with free research connectors (FMP, MetricDuck) and
web search for market context.

## How a cycle works

1. The Python runner builds a mission prompt (objective, caps, decision-record
   contract, a digest of the agent's own recent decisions) and launches
   `claude -p` with only the tools the cycle needs.
2. The agent pulls the agentic account's portfolio, positions, and open orders
   from the Robinhood MCP, checks market status, and researches holdings and
   candidates (FMP, MetricDuck, web search).
3. In **trade** mode it may then review and place equity orders —
   `review_equity_order` first, then `place_equity_order` with an idempotency
   `ref_id`, then verification via `get_equity_orders`. In **research** mode
   the order tools are not exposed at all.
4. The agent writes a structured decision record (schema `tradebot.agent/v1`)
   with thesis, sourced research notes, actions, and warnings. The runner
   persists it to SQLite + JSONL and keeps the full session transcript.

## Safety model (three layers)

1. **Robinhood structure** — agents can only trade inside the dedicated
   agentic account (`agentic_allowed=true`), which holds only the cash you
   deliberately fund into it.
2. **Guard hook** — every order-placing MCP call passes through a Claude Code
   `PreToolUse` hook (`tradebot/agent_guard.py`) that hard-blocks: orders in
   any other account, buys over `max_trade_usd`, buys past the `max_daily_usd`
   daily ledger (lock-protected against concurrent sessions), option orders,
   any order whose cost cannot be verified, and file writes outside the agent
   report directory.
3. **Tool allowlisting** — research mode never exposes order tools; Bash and
   file editing are disallowed in every mode.

Trade mode outside market hours automatically downgrades to research.

## Quick start

```bash
# Readiness: Claude Code found, account linked, market state, today's budget
python3 -m tradebot.cli status

# One research-only cycle (never places orders)
python3 -m tradebot.cli run --mode research

# One live cycle that MAY place real orders in the agentic account
python3 -m tradebot.cli run --mode trade

# Loop during market hours
python3 -m tradebot.cli daemon --mode trade --interval-minutes 90 --json-events

# Past decisions and the account-value curve
python3 -m tradebot.cli history
python3 -m tradebot.cli equity
```

## macOS dashboard

```bash
make app        # build + install "AI Trading Dashboard.app" to /Applications
make app-dev    # quick dev build + launch
make test       # swift tests
```

Four tabs:

- **Agent** — run a cycle, toggle Research/Trade, start Autopilot, and read
  every decision: thesis, per-action rationale, research notes, warnings, and
  session telemetry.
- **Portfolio** — the agentic account as the agent last saw it: value, cash,
  settled buying power (with a T+1 settlement notice when proceeds are
  pending), positions, and today's guard-enforced buy budget.
- **Performance** — account value across cycles.
- **Settings** — the agent's mandate read back from the engine (so what you
  see is what the guard enforces), connection status, and the kill switch.

## Setup

1. **Robinhood**: create and fund the dedicated Agentic account in the
   Robinhood app (Agentic Trading; desktop required for MCP onboarding), and
   connect the `robinhood` MCP to your claude.ai account.
2. **Connectors**: enable FMP and MetricDuck on claude.ai (Settings →
   Connectors) for research data.
3. **Claude Code**: `claude` CLI installed and logged in.
4. **Account number**: put it in `.env` (gitignored):
   `ROBINHOOD_AGENT_ACCOUNT=<your agentic account number>`
5. **Caps and mandate**: edit `[agent]` in `configs/example.toml`.

## Audit trail

Every cycle leaves, under `reports/agent/` (gitignored — contains account
data):

- `decision-<ts>.json` — the agent's own decision record
- `sessions/session-<ts>.jsonl` — the complete tool-call transcript
- `spend_ledger.jsonl` — every guard-approved buy, the source of the daily cap
- `decisions.jsonl` + SQLite (`data/tradebot.sqlite3`) — the dashboard's store

Account numbers are masked (`••••1234`) in all persisted artifacts.

## Tests

```bash
python3 -m unittest discover -s tests   # guard, prompt, persistence, runner
swift test                              # dashboard models and navigation
```

This project is personal software and not investment advice. The agent makes
real trades with real money when you put it in trade mode — size the agentic
account accordingly.
