"""Configuration for the Robinhood agentic trading app.

Everything revolves around one thing: a headless Claude Code session trading
the dedicated Robinhood agentic account through the official MCP server. The
config is the agent's mandate (objective, caps, cadence) plus storage paths.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class AgentConfig:
    """The Claude Code → Robinhood MCP agent mandate."""

    account_number: str = ""
    claude_bin: str = "claude"
    model: str = "sonnet"
    max_turns: int = 120
    timeout_seconds: int = 1500
    mode: str = "research"  # research | trade
    max_trade_usd: float = 25.0
    max_daily_usd: float = 50.0
    max_open_positions: int = 8
    market_hours_only: bool = True
    objective: str = (
        "Grow the account steadily with small, high-conviction swing trades in liquid "
        "US equities. Prefer doing nothing over forcing a trade."
    )
    custom_instructions: str = ""
    # Connector tool prefixes are case-sensitive and derive from the claude.ai
    # connector names ("claude.ai FMP" → mcp__claude_ai_FMP).
    research_mcp_servers: tuple[str, ...] = (
        "mcp__claude_ai_FMP",
        "mcp__claude_ai_MetricDuck",
    )


@dataclass(frozen=True)
class AppConfig:
    agent: AgentConfig = field(default_factory=AgentConfig)
    report_dir: Path = Path("reports")
    database_path: Path = Path("data/tradebot.sqlite3")


def load_config(path: Path) -> AppConfig:
    raw = tomllib.loads(path.read_text())

    agent_raw = raw.get("agent", {})
    agent = AgentConfig(
        account_number=str(
            agent_raw.get("account_number")
            or os.getenv("ROBINHOOD_AGENT_ACCOUNT", "")
        ),
        claude_bin=str(agent_raw.get("claude_bin") or os.getenv("CLAUDE_BIN") or "claude"),
        model=str(agent_raw.get("model", "sonnet")),
        max_turns=int(agent_raw.get("max_turns", 120)),
        timeout_seconds=int(agent_raw.get("timeout_seconds", 1500)),
        mode=str(agent_raw.get("mode", "research")),
        max_trade_usd=float(agent_raw.get("max_trade_usd", 25.0)),
        max_daily_usd=float(agent_raw.get("max_daily_usd", 50.0)),
        max_open_positions=int(agent_raw.get("max_open_positions", 8)),
        market_hours_only=bool(agent_raw.get("market_hours_only", True)),
        objective=str(agent_raw.get("objective", AgentConfig.objective)),
        custom_instructions=str(agent_raw.get("custom_instructions", "")),
        research_mcp_servers=tuple(
            str(server) for server in agent_raw.get(
                "research_mcp_servers",
                list(AgentConfig.research_mcp_servers),
            )
        ),
    )
    if agent.mode not in ("research", "trade"):
        raise ValueError("agent.mode must be 'research' or 'trade'")
    if agent.max_trade_usd <= 0 or agent.max_daily_usd <= 0:
        raise ValueError("agent.max_trade_usd and agent.max_daily_usd must be positive")
    if agent.max_daily_usd < agent.max_trade_usd:
        raise ValueError("agent.max_daily_usd must be >= agent.max_trade_usd")

    return AppConfig(
        agent=agent,
        report_dir=Path(raw.get("report_dir", "reports")),
        database_path=Path(raw.get("database_path", "data/tradebot.sqlite3")),
    )
