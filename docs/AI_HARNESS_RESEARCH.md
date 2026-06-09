# AI Harness Research Notes

This project uses the research below as engineering guidance, not as a promise
that the model can predict markets.

## Applied Practices

- Separate instructions from data. The prompt now uses explicit role, input,
  process, schema, hard-rule, and state sections so market data cannot easily
  masquerade as instructions.
- Force a compact machine-readable decision object. The parser still accepts
  older `thesis/confidence/trades` responses, but the preferred schema now adds
  `data_quality`, `decision_process`, `risk_assessment`, and `evidence`.
- Keep reasoning private but require an auditable summary. The model is asked to
  rank data quality, regime, trend, liquidity, portfolio exposure, prior
  rejections, and invalidation internally, then expose only concise structured
  fields.
- Treat retrieval and tool errors as decision inputs. Source failures are stored
  in `ai_market_context.errors` and should reduce confidence or size.
- Add a local eval loop. `harness-eval` scores the latest cycle for context
  breadth, technical/macro data, portfolio/memory context, structured output,
  evidence linkage, risk/fillability, and data quality.

## Trading Context Added

- Portfolio exposure: cash, buying power, gross/net exposure, position weights,
  and estimated unrealized return.
- Prior-cycle memory: recent theses, proposed symbols, confidence, and rejection
  reasons.
- Technical context: 1/5/20-day returns, SMA 20/50, RSI 14, 20-day realized
  volatility, drawdown from 20-day high, and volume versus 20-day average.
- Macro cross-assets: SPY, QQQ, IWM, TLT, GLD, USO, UUP, and VIX by default.
- News context: symbol-specific feeds plus macro market feeds, with source
  labels and timestamps.

## Source Basis

- OpenAI structured-output and prompt guidance: reliable JSON/schema outputs,
  clear instructions, and eval-driven iteration.
- Anthropic prompt engineering guidance: use XML-style separators, examples,
  role/context/task separation, and explicit output formats.
- ReAct research: combine reasoning traces with action/observation loops; here,
  the harness performs retrieval/actions first and gives the model observations.
- Reflexion research: preserve prior outcomes as verbal memory; here, recent
  cycle theses/rejections are supplied as decision memory.
- Alpaca market-data docs: snapshots/bars/news are the right broker-side
  primitives for real-time trading context; the app uses snapshots now and keeps
  public fallbacks for local/simulated runs.

## Operational Notes

- This harness is still paper-first. Richer prompts can make the bot more
  coherent, but they do not remove market risk or validate live trading.
- The score is a harness-quality proxy, not a P&L metric. It tells us whether
  the model had enough organized, auditable information to make a better
  decision.
- Public data sources can fail, lag, or disagree. The model is instructed to
  surface that uncertainty instead of hiding it.
