"""Claude Code → Robinhood MCP agent runner.

This is the post-pivot core of tradebot: instead of calling a model API and
executing its JSON through a broker adapter, we hand the whole
research→decide→trade loop to a headless Claude Code session (`claude -p`)
that talks to the official Robinhood Agentic Trading MCP
(https://agent.robinhood.com/mcp/trading) plus free research MCP connectors
(FMP, MetricDuck) and web search. No API key is consumed — the session runs on
the local Claude Code install and its subscription auth.

Safety model (three layers):
1. Robinhood's own structure: trades only work in the dedicated agentic
   account, which holds only the cash deliberately funded into it.
2. A PreToolUse hook (tradebot.agent_guard) that Claude Code runs before any
   place-order MCP call; it hard-blocks orders over the per-trade/daily caps,
   option orders, and orders for any other account.
3. Tool allowlisting: in research mode the order-placing tools are not even
   exposed to the session.

Every cycle produces a decision record (schema tradebot.agent/v1) written by
the agent itself, validated and persisted to SQLite + JSONL for the dashboard,
alongside the full session transcript for audit.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, time as dtime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from tradebot.config import AgentConfig, AppConfig
from tradebot.persistence import TradebotStore

DECISION_SCHEMA = "tradebot.agent/v1"
ROBINHOOD_PREFIX = "mcp__claude_ai_robinhood__"
EASTERN = ZoneInfo("America/New_York")

# Read-only Robinhood tools the agent may always use. Option-chain tools are
# deliberately omitted: option orders are blocked by the guard, so surfacing
# the chains just burns turns.
ROBINHOOD_READ_TOOLS = (
    "get_accounts",
    "get_portfolio",
    "get_equity_positions",
    "get_equity_orders",
    "get_equity_quotes",
    "get_equity_tradability",
    "get_index_quotes",
    "get_indexes",
    "get_popular_lists",
    "get_watchlists",
    "get_watchlist_items",
    "search",
    "review_equity_order",  # pure simulation; returns quote + pre-trade alerts
)
ROBINHOOD_TRADE_TOOLS = (
    "place_equity_order",
    "cancel_equity_order",
)
DISALLOWED_TOOLS = (
    "Bash",
    "Edit",
    "NotebookEdit",
    "Task",
    "Agent",
    "KillShell",
)


@dataclass(frozen=True)
class AgentPaths:
    agent_dir: Path
    sessions_dir: Path
    decision_path: Path
    decisions_jsonl: Path
    guard_config_path: Path
    settings_path: Path
    ledger_path: Path

    @classmethod
    def build(cls, report_dir: Path, stamp: str) -> "AgentPaths":
        agent_dir = report_dir / "agent"
        sessions_dir = agent_dir / "sessions"
        agent_dir.mkdir(parents=True, exist_ok=True)
        sessions_dir.mkdir(parents=True, exist_ok=True)
        return cls(
            agent_dir=agent_dir,
            sessions_dir=sessions_dir,
            decision_path=agent_dir / f"decision-{stamp}.json",
            decisions_jsonl=agent_dir / "decisions.jsonl",
            guard_config_path=agent_dir / "guard.json",
            settings_path=agent_dir / "claude_settings.json",
            ledger_path=agent_dir / "spend_ledger.jsonl",
        )


def is_market_open(now: datetime | None = None) -> bool:
    """US equity regular session, ignoring exchange holidays (the agent
    double-checks real market status with live data before trading)."""
    moment = (now or datetime.now(UTC)).astimezone(EASTERN)
    if moment.weekday() >= 5:
        return False
    return dtime(9, 30) <= moment.time() <= dtime(16, 0)


def run_agent_cycle(
    config: AppConfig,
    *,
    mode: str | None = None,
    print_prompt_only: bool = False,
) -> dict[str, Any]:
    agent = config.agent
    effective_mode = mode or agent.mode
    now = datetime.now(UTC)
    if effective_mode == "trade" and agent.market_hours_only and not is_market_open(now):
        effective_mode = "research"
        downgraded = True
    else:
        downgraded = False

    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    paths = AgentPaths.build(config.report_dir, stamp)
    store = TradebotStore(config.database_path)
    history = store.recent_agent_decisions(limit=3)

    prompt = build_agent_prompt(
        agent=agent,
        mode=effective_mode,
        decision_path=paths.decision_path.resolve(),
        history=history,
        now=now,
    )
    if print_prompt_only:
        return {"prompt": prompt, "mode": effective_mode}

    _write_guard_config(agent, paths, mode=effective_mode)
    _write_settings(paths, root=Path.cwd())

    session_log = paths.sessions_dir / f"session-{stamp}.jsonl"
    result = _invoke_claude(
        agent=agent,
        prompt=prompt,
        mode=effective_mode,
        paths=paths,
        session_log=session_log,
    )

    payload = _load_decision(paths.decision_path)
    if payload is None:
        payload = _decision_from_text(result.get("result_text"))
    status = "ok"
    error = result.get("error")
    if payload is None:
        status = "error" if error else "no_decision"
        payload = {
            "schema": DECISION_SCHEMA,
            "generated_at": now.isoformat(),
            "mode": effective_mode,
            "thesis": None,
            "confidence": None,
            "actions": [],
            "warnings": ["agent did not produce a decision file"],
        }
    payload.setdefault("schema", DECISION_SCHEMA)
    payload.setdefault("generated_at", now.isoformat())
    payload["mode"] = effective_mode
    if downgraded:
        payload.setdefault("warnings", []).append(
            "trade mode requested outside market hours; ran as research"
        )
    payload["status"] = status
    payload["error"] = error
    payload["session_id"] = result.get("session_id")
    payload["telemetry"] = {
        "model": agent.model,
        "num_turns": result.get("num_turns"),
        "duration_ms": result.get("duration_ms"),
        "cost_usd": result.get("total_cost_usd"),
        "session_log": str(session_log),
        "decision_path": str(paths.decision_path),
        "permission_denials": result.get("permission_denials"),
    }

    try:
        payload = json.loads(mask_account(json.dumps(payload), agent.account_number))
    except json.JSONDecodeError:
        pass  # account number appeared as a bare JSON number; keep unmasked rather than corrupt
    store.record_agent_decision(payload)
    with paths.decisions_jsonl.open("a") as handle:
        handle.write(json.dumps(payload, sort_keys=True) + "\n")
    return payload


def agent_status(config: AppConfig) -> dict[str, Any]:
    agent = config.agent
    store = TradebotStore(config.database_path)
    paths = AgentPaths.build(config.report_dir, "status")
    claude_path = shutil.which(agent.claude_bin)
    from tradebot.agent_guard import _spent_today

    return {
        "mode": agent.mode,
        "model": agent.model,
        "claude_bin": claude_path,
        "claude_ready": claude_path is not None,
        "account_number_configured": bool(agent.account_number),
        "account_number_masked": (
            f"••••{agent.account_number[-4:]}" if agent.account_number else None
        ),
        "max_trade_usd": agent.max_trade_usd,
        "max_daily_usd": agent.max_daily_usd,
        "max_open_positions": agent.max_open_positions,
        "market_hours_only": agent.market_hours_only,
        "market_open": is_market_open(),
        "spent_today_usd": _spent_today(paths.ledger_path),
        "objective": agent.objective,
        "latest_decision": store.latest_agent_decision(),
        "recent_decisions": store.recent_agent_decisions(limit=10),
    }


def build_agent_prompt(
    *,
    agent: AgentConfig,
    mode: str,
    decision_path: Path,
    history: list[dict[str, Any]],
    now: datetime,
) -> str:
    eastern_now = now.astimezone(EASTERN)
    account_tail = agent.account_number[-4:] if agent.account_number else "????"
    trade_rules = (
        f"""You ARE authorized to place equity orders this cycle, without asking anyone.
Order workflow (follow exactly):
1. Call review_equity_order first for any order you intend to place.
2. If the review passes, call place_equity_order with a fresh UUID ref_id.
3. Confirm the outcome with get_equity_orders and record the order id + state.
Order constraints (a guard hook hard-blocks violations, so stay inside them):
- account_number must be {agent.account_number} — never any other account.
- BUY orders: at most ${agent.max_trade_usd:.2f} per order and ${agent.max_daily_usd:.2f} total per day.
- For market buys use dollar_amount. For limit buys use quantity + limit_price. A market buy with bare quantity will be blocked because its cost cannot be verified.
- Equities only. No options, no margin. This is a cash account: only spend settled buying power (check get_portfolio buying_power, not cash).
- SELL orders are allowed for existing positions to take profit, cut losses, or free cash."""
        if mode == "trade"
        else """You are in RESEARCH mode: do NOT place, modify, or cancel any orders this cycle.
You may use review_equity_order to validate what you WOULD do. Record your
recommended orders in the decision file with "executed": false."""
    )

    history_block = _history_digest(history) or "(none yet — this is the first cycle)"
    custom = f"\nOwner's extra instructions: {agent.custom_instructions}" if agent.custom_instructions else ""

    return f"""You are the autonomous trading agent for my personal Robinhood Agentic account
(account number {agent.account_number}, "the agentic account", ending {account_tail}).
You run unattended on a schedule; nobody is watching this session, so never ask
questions — make the best decision you can and document it.

Current time: {eastern_now.strftime('%A %Y-%m-%d %H:%M %Z')}. Cycle mode: {mode.upper()}.
Objective: {agent.objective}{custom}

== TOOLS ==
Your MCP connector tools are deferred: start by calling ToolSearch (e.g. query
"robinhood" and "fmp") to load them. Available to you:
- Robinhood trading MCP (mcp__claude_ai_robinhood__*): portfolio, positions,
  orders, quotes, search{', order review/placement/cancel' if mode == 'trade' else ', order review (simulation only)'}.
- FMP MCP (mcp__claude_ai_FMP__*): quotes, news, market performance, market hours.
- MetricDuck MCP (mcp__claude_ai_MetricDuck__*): SEC filings and fundamentals.
- WebSearch / WebFetch for anything else (catalysts, breaking news).
Do not waste turns loading tools you will not use.

== WORKFLOW ==
1. PORTFOLIO: get_portfolio + get_equity_positions for account {agent.account_number}.
   Also get_equity_orders (created_at_gte = 7 days ago) to see open/recent orders —
   never duplicate an existing open order.
2. MARKET: confirm whether the market is open (FMP market hours or index quotes).
3. CONTEXT: review your previous decisions below; check how past theses played out.
4. RESEARCH: check quotes and fresh news for current holdings first, then screen
   for at most 2-3 new candidate ideas (large-cap liquid US equities preferred at
   this account size). Look for a concrete catalyst or mispricing, not vibes.
5. DECIDE: choose hold / buy / sell actions. Doing nothing is a perfectly good
   decision and should be the default when conviction is low. Keep at most
   {agent.max_open_positions} open positions. Position sizes are tiny — favor
   fractional dollar-based orders in liquid names.
{trade_rules}

== DECISION RECORD (mandatory) ==
Whatever you decide — including "do nothing" — your LAST action must be writing
ONE valid JSON file (no markdown fences) to exactly this path with the Write tool:
{decision_path}
Schema:
{{
  "schema": "{DECISION_SCHEMA}",
  "generated_at": "<UTC ISO8601>",
  "mode": "{mode}",
  "market_open": <bool>,
  "portfolio": {{
    "total_value": <number>, "cash": <number>, "buying_power": <number>,
    "positions": [{{"symbol": "...", "qty": <number>, "market_value": <number>}}]
  }},
  "thesis": "<2-4 sentences: your overall read and why you acted or held>",
  "confidence": <0.0-1.0>,
  "research_notes": ["<key finding with source>", "..."],
  "actions": [
    {{
      "action": "buy|sell|hold|watch",
      "symbol": "...",
      "order_type": "market|limit",
      "quantity": <number or null>,
      "dollar_amount": <number or null>,
      "limit_price": <number or null>,
      "rationale": "<1-2 sentences>",
      "executed": <bool>,
      "order_id": "<robinhood order id or null>",
      "order_status": "<state from get_equity_orders or null>"
    }}
  ],
  "warnings": ["<anything that went wrong or surprised you>"],
  "next_check_suggestion": "<when it makes sense to run the next cycle and what to watch>"
}}
Numbers must be JSON numbers (not strings). If you placed no orders, "actions"
may contain hold/watch entries or be empty. If the Write tool fails for any
reason, output the complete decision JSON (and nothing else) as your final
message instead.

== PREVIOUS DECISIONS ==
{history_block}
"""


def _history_digest(history: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for decision in history:
        actions = decision.get("actions") or []
        acted = (
            "; ".join(
                f"{a.get('action')} {a.get('symbol')}"
                + (f" ${a.get('dollar_amount')}" if a.get("dollar_amount") else "")
                + (" [executed]" if a.get("executed") else " [not executed]")
                for a in actions
            )
            or "no actions"
        )
        thesis = (decision.get("thesis") or "").strip().replace("\n", " ")
        if len(thesis) > 240:
            thesis = thesis[:240] + "…"
        lines.append(
            f"- {decision.get('generated_at')} [{decision.get('mode')}] {acted}. Thesis: {thesis}"
        )
    return "\n".join(lines)


def _allowed_tools(agent: AgentConfig, mode: str) -> list[str]:
    # Write is allowed unscoped because --allowedTools does not honor
    # path-scoped Write(...) rules; the PreToolUse guard hook enforces that
    # writes stay inside the agent report directory instead.
    tools = [
        "ToolSearch",
        "WebSearch",
        "WebFetch",
        "Read",
        "Write",
    ]
    tools.extend(f"{ROBINHOOD_PREFIX}{name}" for name in ROBINHOOD_READ_TOOLS)
    if mode == "trade":
        tools.extend(f"{ROBINHOOD_PREFIX}{name}" for name in ROBINHOOD_TRADE_TOOLS)
    tools.extend(agent.research_mcp_servers)
    return tools


def _write_guard_config(agent: AgentConfig, paths: AgentPaths, *, mode: str) -> None:
    paths.guard_config_path.write_text(
        json.dumps(
            {
                "mode": mode,
                "account_number": agent.account_number,
                "max_trade_usd": agent.max_trade_usd,
                "max_daily_usd": agent.max_daily_usd,
                "ledger_path": str(paths.ledger_path.resolve()),
                "allowed_write_dir": str(paths.agent_dir.resolve()),
            },
            indent=2,
        )
    )


def _write_settings(paths: AgentPaths, *, root: Path) -> None:
    """Settings file passed to `claude --settings`: wires the PreToolUse guard
    hook in front of every order-placing Robinhood tool call."""
    guard_command = (
        f"PYTHONPATH={_shquote(str(root))} {_shquote(sys.executable)} "
        f"-m tradebot.agent_guard --config {_shquote(str(paths.guard_config_path.resolve()))}"
    )
    paths.settings_path.write_text(
        json.dumps(
            {
                "hooks": {
                    "PreToolUse": [
                        {
                            "matcher": "Write|mcp__.*__place_(equity|option)_order",
                            "hooks": [
                                {"type": "command", "command": guard_command, "timeout": 30}
                            ],
                        }
                    ]
                }
            },
            indent=2,
        )
    )


def _invoke_claude(
    *,
    agent: AgentConfig,
    prompt: str,
    mode: str,
    paths: AgentPaths,
    session_log: Path,
) -> dict[str, Any]:
    claude_bin = shutil.which(agent.claude_bin)
    if claude_bin is None:
        return {"error": f"claude binary not found ({agent.claude_bin!r})"}
    cmd = [
        claude_bin,
        "-p",
        prompt,
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        agent.model,
        "--max-turns",
        str(agent.max_turns),
        "--settings",
        str(paths.settings_path.resolve()),
        "--allowedTools",
        ",".join(_allowed_tools(agent, mode)),
        "--disallowedTools",
        ",".join(DISALLOWED_TOOLS),
    ]
    env = dict(os.environ)
    env.pop("CLAUDECODE", None)  # allow launching from inside another session
    try:
        with session_log.open("w") as log:
            completed = subprocess.run(
                cmd,
                stdout=log,
                stderr=subprocess.PIPE,
                text=True,
                timeout=agent.timeout_seconds,
                env=env,
            )
    except subprocess.TimeoutExpired:
        return {"error": f"claude session timed out after {agent.timeout_seconds}s"}
    except OSError as exc:
        return {"error": f"failed to launch claude: {exc}"}

    result = _parse_session_result(session_log)
    if completed.returncode != 0 and "error" not in result:
        stderr_tail = (completed.stderr or "").strip()[-400:]
        result["error"] = f"claude exited {completed.returncode}: {stderr_tail}"
    try:
        session_log.write_text(mask_account(session_log.read_text(), agent.account_number))
    except OSError:
        pass  # masking the transcript is best-effort; never fail the cycle on it
    return result


def _parse_session_result(session_log: Path) -> dict[str, Any]:
    """The stream-json transcript ends with a {"type":"result"} line carrying
    session id, turn count, and cost."""
    result: dict[str, Any] = {}
    try:
        lines = session_log.read_text().splitlines()
    except FileNotFoundError:
        return {"error": "no session transcript produced"}
    for line in reversed(lines):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "result":
            # Keep only tool names: full denial events embed the entire
            # tool_input (run 2 stored two whole decision documents this way);
            # the complete detail is already in the session transcript.
            denials = [
                str(item.get("tool_name"))
                for item in (event.get("permission_denials") or [])
                if isinstance(item, dict)
            ]
            result = {
                "session_id": event.get("session_id"),
                "num_turns": event.get("num_turns"),
                "duration_ms": event.get("duration_ms"),
                "total_cost_usd": event.get("total_cost_usd"),
                "permission_denials": denials,
                "result_text": event.get("result"),
            }
            if event.get("is_error"):
                errors = event.get("errors") or [event.get("subtype") or "unknown error"]
                result["error"] = "; ".join(str(item) for item in errors)
            return result
    return {"error": "session transcript has no result event"}


def _decision_from_text(text: Any) -> dict[str, Any] | None:
    """Salvage a decision record embedded in the agent's final message (the
    fallback when the Write tool was unavailable or failed)."""
    if not isinstance(text, str):
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if isinstance(payload, dict) and payload.get("schema") == DECISION_SCHEMA:
        return payload
    return None


def mask_account(text: str, account_number: str) -> str:
    """Replace the exact account number with a masked form in persisted
    artifacts. Exact-match only — no pattern guessing that could mangle
    order ids or quantities. The guard config keeps the real number because
    the hook needs it for comparison."""
    if not account_number or account_number not in text:
        return text
    return text.replace(account_number, "••••" + account_number[-4:])


def _load_decision(decision_path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(decision_path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _shquote(value: str) -> str:
    import shlex

    return shlex.quote(value)
