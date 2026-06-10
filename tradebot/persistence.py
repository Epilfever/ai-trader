"""SQLite persistence for Robinhood agent decisions.

One table: every agent cycle (research or trade) lands here with its full
decision document, and the dashboard reads decisions and the account-value
series back out. The JSONL mirror in reports/agent/ is the greppable copy.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2


class TradebotStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=15)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=15000")
        return con

    def _init_db(self) -> None:
        with self._connect() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_decisions (
                    id TEXT PRIMARY KEY,
                    generated_at TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    market_open INTEGER,
                    thesis TEXT,
                    confidence REAL,
                    account_value REAL,
                    cash REAL,
                    actions_count INTEGER NOT NULL DEFAULT 0,
                    executed_count INTEGER NOT NULL DEFAULT 0,
                    session_id TEXT,
                    status TEXT NOT NULL DEFAULT 'ok',
                    error TEXT,
                    telemetry_json TEXT,
                    raw_json TEXT NOT NULL
                )
                """
            )
            # v1 → v2: this app is Robinhood-only now; drop the legacy
            # multi-broker tables from any database created before the pivot.
            for legacy_table in (
                "cycles",
                "orders",
                "cycle_outcomes",
                "order_fills",
                "snapshots",
                "broker_state",
            ):
                con.execute(f"DROP TABLE IF EXISTS {legacy_table}")
            con.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    def record_agent_decision(self, payload: dict[str, Any]) -> str:
        """Persist one agent cycle (decision document + runner telemetry)."""
        raw_json = json.dumps(payload, sort_keys=True)
        decision_id = _stable_id(raw_json)
        portfolio = payload.get("portfolio") or {}
        actions = payload.get("actions") or []
        with self._connect() as con:
            con.execute(
                """
                INSERT OR IGNORE INTO agent_decisions(
                    id, generated_at, mode, market_open, thesis, confidence,
                    account_value, cash, actions_count, executed_count,
                    session_id, status, error, telemetry_json, raw_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision_id,
                    payload.get("generated_at") or datetime.now(UTC).isoformat(),
                    payload.get("mode") or "research",
                    None if payload.get("market_open") is None else int(bool(payload.get("market_open"))),
                    payload.get("thesis"),
                    payload.get("confidence"),
                    _as_float(portfolio.get("total_value")),
                    _as_float(portfolio.get("cash")),
                    len(actions),
                    sum(1 for action in actions if action.get("executed")),
                    payload.get("session_id"),
                    payload.get("status") or "ok",
                    payload.get("error"),
                    json.dumps(payload.get("telemetry") or {}, sort_keys=True),
                    raw_json,
                ),
            )
        return decision_id

    def recent_agent_decisions(self, *, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT raw_json FROM agent_decisions ORDER BY generated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [json.loads(row["raw_json"]) for row in rows]

    def latest_agent_decision(self) -> dict[str, Any] | None:
        decisions = self.recent_agent_decisions(limit=1)
        return decisions[0] if decisions else None

    def agent_equity_series(self, *, limit: int = 500) -> list[dict[str, Any]]:
        """Account value over time, one point per cycle that reported a
        portfolio. This is the Robinhood agentic account's growth curve."""
        with self._connect() as con:
            rows = con.execute(
                """
                SELECT generated_at, mode, account_value, cash, executed_count
                FROM agent_decisions
                WHERE account_value IS NOT NULL
                ORDER BY generated_at ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]


def _stable_id(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def _as_float(value: Any) -> float | None:
    """Robinhood MCP payloads quote numbers as strings; accept both."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
