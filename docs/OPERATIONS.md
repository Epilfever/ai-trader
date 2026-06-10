# Operations Runbook

## Daily operation

The agent is designed to run unattended during market hours:

```bash
python3 -m tradebot.cli daemon --mode trade --interval-minutes 90 --json-events
```

or from the app: **Agent tab → Start Autopilot**. Outside market hours the
daemon idles; trade cycles requested while the market is closed run as
research instead.

A single cycle takes 2–5 minutes (it is a real research session). Watch it
live by tailing the session transcript:

```bash
tail -f reports/agent/sessions/session-<ts>.jsonl
```

## Modes

- `research` — order tools are not exposed to the session. The agent records
  what it *would* do (`"executed": false`). Safe to run any time.
- `trade` — the agent may place real equity orders in the agentic account
  after `review_equity_order`, capped by the guard. Requires settled buying
  power; the agentic account is a cash account, so sale proceeds settle T+1.

## Guard behavior

`tradebot/agent_guard.py` runs as a Claude Code PreToolUse hook inside every
session. When it blocks an order, the reason is fed back to the agent (which
records it in the decision's warnings) and an entry never reaches Robinhood.
Approved buys are appended to `reports/agent/spend_ledger.jsonl`; the daily
cap sums today's entries, so it holds across sessions and restarts. Delete the
ledger only if you intend to reset today's budget.

## Failure modes

- `status: no_decision` — the session ended without writing a decision file
  and nothing could be salvaged from its final message. Check the session
  transcript for permission denials (most common cause: a connector was
  disconnected on claude.ai).
- `status: error` — the session itself failed (timeout, claude exited
  non-zero). The record's `error` field has the tail of stderr.
- `claude_ready: false` in `status` — the `claude` CLI is not on PATH for the
  app; set `CLAUDE_BIN` in the environment or `.env`.
- Buying power $0 with positive cash — T+1 settlement, not a bug. The agent
  is instructed to hold rather than trigger a good-faith violation.

## Changing the mandate

Edit `[agent]` in `configs/example.toml`: objective, custom_instructions,
caps, max positions, model, cadence. Caps are read by the guard at cycle
start, so changes apply to the next cycle. The account number lives in `.env`
as `ROBINHOOD_AGENT_ACCOUNT`.

## Kill switch

The app's kill switch stops Autopilot and blocks new cycles from the app. It
does not cancel orders already resting at Robinhood — cancel those in the
Robinhood app, or run a research cycle and ask the agent to report open
orders. The structural backstop is always the agentic account's balance:
the agent can never spend more than the account holds.
