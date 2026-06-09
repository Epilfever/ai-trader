from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tradebot.models import Account, CycleReport, OrderFill, Quote


SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Snapshot:
    generated_at: str
    broker: str
    equity: float
    cash: float
    buying_power: float
    benchmarks: dict[str, float]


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
                CREATE TABLE IF NOT EXISTS cycles (
                    id TEXT PRIMARY KEY,
                    generated_at TEXT NOT NULL,
                    broker TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    strategy TEXT NOT NULL DEFAULT 'rebalance',
                    account_equity REAL NOT NULL,
                    account_cash REAL NOT NULL,
                    proposed_count INTEGER NOT NULL,
                    submitted_count INTEGER NOT NULL,
                    rejected_count INTEGER NOT NULL,
                    ai_thesis TEXT,
                    ai_confidence REAL,
                    ai_prompt_hash TEXT,
                    ai_telemetry_json TEXT,
                    raw_json TEXT NOT NULL
                )
                """
            )
            _ensure_column(con, "cycles", "ai_prompt_hash", "TEXT")
            _ensure_column(con, "cycles", "ai_telemetry_json", "TEXT")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    qty REAL,
                    limit_price REAL,
                    notional REAL NOT NULL,
                    status TEXT,
                    reason TEXT,
                    message TEXT,
                    FOREIGN KEY(cycle_id) REFERENCES cycles(id)
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS cycle_outcomes (
                    id TEXT PRIMARY KEY,
                    cycle_id TEXT NOT NULL,
                    evaluated_at TEXT NOT NULL,
                    horizon_minutes REAL NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    current_price REAL NOT NULL,
                    return_pct REAL NOT NULL,
                    confidence REAL,
                    thesis TEXT,
                    evidence_sources_json TEXT NOT NULL,
                    FOREIGN KEY(cycle_id) REFERENCES cycles(id)
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS order_fills (
                    broker_order_id TEXT PRIMARY KEY,
                    broker TEXT NOT NULL,
                    cycle_id TEXT,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    asset_class TEXT NOT NULL DEFAULT 'equity',
                    status TEXT NOT NULL,
                    requested_qty REAL,
                    requested_notional REAL,
                    filled_qty REAL NOT NULL DEFAULT 0,
                    filled_avg_price REAL,
                    filled_notional REAL,
                    submitted_at TEXT,
                    filled_at TEXT,
                    reconciled_at TEXT,
                    terminal INTEGER NOT NULL DEFAULT 0,
                    message TEXT
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS snapshots (
                    id TEXT PRIMARY KEY,
                    generated_at TEXT NOT NULL,
                    broker TEXT NOT NULL,
                    equity REAL NOT NULL,
                    cash REAL NOT NULL,
                    buying_power REAL NOT NULL,
                    spy REAL,
                    qqq REAL
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS broker_state (
                    broker TEXT PRIMARY KEY,
                    updated_at TEXT NOT NULL,
                    state_json TEXT NOT NULL
                )
                """
            )
            con.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

    def load_broker_state(self, broker: str) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT state_json FROM broker_state WHERE broker = ?",
                (broker,),
            ).fetchone()
        if not row:
            return None
        try:
            return json.loads(row["state_json"])
        except (TypeError, json.JSONDecodeError):
            return None

    def save_broker_state(self, broker: str, state: dict[str, Any]) -> None:
        payload = json.dumps(state, sort_keys=True)
        with self._connect() as con:
            con.execute(
                """
                INSERT INTO broker_state(broker, updated_at, state_json)
                VALUES(?, ?, ?)
                ON CONFLICT(broker) DO UPDATE SET
                    updated_at = excluded.updated_at,
                    state_json = excluded.state_json
                """,
                (broker, datetime.now(UTC).isoformat(), payload),
            )

    def reset_broker_state(self, broker: str) -> None:
        with self._connect() as con:
            con.execute("DELETE FROM broker_state WHERE broker = ?", (broker,))
            # Order-fill tracking is keyed to the broker's order ids; clearing
            # the simulated account must also drop its stale fill rows so reused
            # SIM-N ids don't collide with terminal records from a prior run.
            con.execute("DELETE FROM order_fills WHERE broker = ?", (broker,))

    def record_cycle(self, report: CycleReport) -> str:
        raw = report.to_dict()
        raw_json = json.dumps(raw, sort_keys=True)
        cycle_id = _stable_id(raw_json)
        with self._connect() as con:
            con.execute(
                """
                INSERT OR IGNORE INTO cycles(
                    id, generated_at, broker, mode, strategy, account_equity, account_cash,
                    proposed_count, submitted_count, rejected_count, ai_thesis,
                    ai_confidence, ai_prompt_hash, ai_telemetry_json, raw_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    report.generated_at.isoformat(),
                    report.broker,
                    report.mode,
                    report.strategy,
                    report.account.equity,
                    report.account.cash,
                    len(report.proposed),
                    len(report.orders),
                    len(report.rejected),
                    report.ai_thesis,
                    report.ai_confidence,
                    report.ai_prompt_hash,
                    json.dumps(report.ai_telemetry or {}, sort_keys=True),
                    raw_json,
                ),
            )
            self._record_orders(con, cycle_id, report)
        return cycle_id

    def pending_order_ids(self, broker: str, *, limit: int = 200) -> list[str]:
        """Broker order ids that submitted but have not reached a terminal
        state yet — the candidates for the next reconciliation pass."""
        with self._connect() as con:
            rows = con.execute(
                """
                SELECT broker_order_id FROM order_fills
                WHERE broker = ? AND terminal = 0
                ORDER BY submitted_at DESC
                LIMIT ?
                """,
                (broker, limit),
            ).fetchall()
        return [row["broker_order_id"] for row in rows]

    def apply_order_fills(self, broker: str, fills: dict[str, OrderFill]) -> dict[str, Any]:
        """Upsert reconciled broker fill state. Returns a summary of what
        changed so callers can report it."""
        reconciled_at = datetime.now(UTC).isoformat()
        updated = 0
        newly_terminal: list[str] = []
        with self._connect() as con:
            for order_id, fill in fills.items():
                existing = con.execute(
                    "SELECT terminal FROM order_fills WHERE broker_order_id = ?",
                    (order_id,),
                ).fetchone()
                was_terminal = bool(existing["terminal"]) if existing else False
                con.execute(
                    """
                    INSERT INTO order_fills(
                        broker_order_id, broker, symbol, side, asset_class, status,
                        requested_qty, filled_qty, filled_avg_price, filled_notional,
                        submitted_at, filled_at, reconciled_at, terminal, message
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(broker_order_id) DO UPDATE SET
                        status = excluded.status,
                        filled_qty = excluded.filled_qty,
                        filled_avg_price = excluded.filled_avg_price,
                        filled_notional = excluded.filled_notional,
                        filled_at = excluded.filled_at,
                        reconciled_at = excluded.reconciled_at,
                        terminal = excluded.terminal,
                        message = excluded.message
                    """,
                    (
                        fill.broker_order_id,
                        broker,
                        fill.symbol,
                        fill.side.value,
                        fill.asset_class.value,
                        fill.status,
                        fill.requested_qty,
                        fill.filled_qty,
                        fill.filled_avg_price,
                        fill.filled_notional,
                        fill.submitted_at,
                        fill.filled_at,
                        reconciled_at,
                        1 if fill.is_terminal else 0,
                        fill.message,
                    ),
                )
                updated += 1
                if fill.is_terminal and not was_terminal:
                    newly_terminal.append(order_id)
        return {
            "reconciled": updated,
            "newly_terminal": newly_terminal,
            "reconciled_at": reconciled_at,
        }

    def order_fills(self, broker: str, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                """
                SELECT * FROM order_fills WHERE broker = ?
                ORDER BY COALESCE(reconciled_at, submitted_at) DESC
                LIMIT ?
                """,
                (broker, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def _record_orders(
        self,
        con: sqlite3.Connection,
        cycle_id: str,
        report: CycleReport,
    ) -> None:
        for order in report.proposed:
            con.execute(
                """
                INSERT INTO orders(cycle_id, kind, symbol, side, qty, limit_price, notional, reason)
                VALUES (?, 'proposed', ?, ?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    order.symbol,
                    order.side.value,
                    order.qty,
                    order.limit_price,
                    order.notional,
                    order.reason,
                ),
            )
        proposed_by_key: dict[tuple[str, str], Any] = {}
        for intent in report.proposed:
            proposed_by_key.setdefault((intent.symbol.upper(), intent.side.value), intent)
        for order in report.orders:
            con.execute(
                """
                INSERT INTO orders(cycle_id, kind, symbol, side, notional, status, message)
                VALUES (?, 'submitted', ?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    order.symbol,
                    order.side.value,
                    order.requested_notional,
                    order.status,
                    order.message,
                ),
            )
            if not order.accepted or not order.broker_order_id:
                continue
            intent = proposed_by_key.get((order.symbol.upper(), order.side.value))
            asset_class = intent.asset_class.value if intent else "equity"
            requested_qty = intent.qty if intent else None
            con.execute(
                """
                INSERT INTO order_fills(
                    broker_order_id, broker, cycle_id, symbol, side, asset_class,
                    status, requested_qty, requested_notional, submitted_at, terminal, message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(broker_order_id) DO NOTHING
                """,
                (
                    order.broker_order_id,
                    report.broker,
                    cycle_id,
                    order.symbol.upper(),
                    order.side.value,
                    asset_class,
                    order.status,
                    requested_qty,
                    order.requested_notional,
                    order.submitted_at.isoformat(),
                    0,
                    order.message,
                ),
            )
        for rejection in report.rejected:
            con.execute(
                """
                INSERT INTO orders(cycle_id, kind, symbol, side, qty, limit_price, notional, reason)
                VALUES (?, 'rejected', ?, ?, ?, ?, ?, ?)
                """,
                (
                    cycle_id,
                    rejection.intent.symbol,
                    rejection.intent.side.value,
                    rejection.intent.qty,
                    rejection.intent.limit_price,
                    rejection.intent.notional,
                    rejection.reason,
                ),
            )

    def import_cycles_jsonl(self, path: Path) -> int:
        if not path.exists():
            return 0
        imported = 0
        with self._connect() as con:
            for line in path.read_text().splitlines():
                if not line.strip():
                    continue
                raw = json.loads(line)
                raw_json = json.dumps(raw, sort_keys=True)
                cycle_id = _stable_id(raw_json)
                before = con.total_changes
                con.execute(
                    """
                    INSERT OR IGNORE INTO cycles(
                        id, generated_at, broker, mode, strategy, account_equity, account_cash,
                        proposed_count, submitted_count, rejected_count, ai_thesis,
                        ai_confidence, ai_prompt_hash, ai_telemetry_json, raw_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cycle_id,
                        raw["generated_at"],
                        raw.get("broker", "unknown"),
                        raw.get("mode", "unknown"),
                        raw.get("strategy", "rebalance"),
                        float(raw["account"]["equity"]),
                        float(raw["account"]["cash"]),
                        len(raw.get("proposed", [])),
                        len(raw.get("orders", [])),
                        len(raw.get("rejected", [])),
                        raw.get("ai_thesis"),
                        raw.get("ai_confidence"),
                        raw.get("ai_prompt_hash"),
                        json.dumps(raw.get("ai_telemetry") or {}, sort_keys=True),
                        raw_json,
                    ),
                )
                if con.total_changes > before:
                    imported += 1
        return imported

    def latest_cycle(
        self,
        broker: str | None = None,
        *,
        strategy: str | None = None,
    ) -> dict[str, Any] | None:
        with self._connect() as con:
            clauses: list[str] = []
            params: list[str] = []
            if broker:
                clauses.append("broker = ?")
                params.append(broker)
            if strategy:
                clauses.append("strategy = ?")
                params.append(strategy)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            row = con.execute(
                f"SELECT id, raw_json FROM cycles {where} ORDER BY generated_at DESC LIMIT 1",
                tuple(params),
            ).fetchone()
        if not row:
            return None
        payload = json.loads(row["raw_json"])
        payload["_cycle_id"] = row["id"]
        return payload

    def recent_cycles(self, broker: str | None = None, limit: int = 5) -> list[dict[str, Any]]:
        with self._connect() as con:
            params: tuple[Any, ...] = (limit,)
            where = ""
            if broker:
                where = "WHERE broker = ?"
                params = (broker, limit)
            rows = con.execute(
                f"SELECT id, raw_json FROM cycles {where} ORDER BY generated_at DESC LIMIT ?",
                params,
            ).fetchall()
        cycles = []
        for row in rows:
            payload = json.loads(row["raw_json"])
            payload["_cycle_id"] = row["id"]
            cycles.append(payload)
        return cycles

    def mark_to_market_cycles(
        self,
        *,
        broker: str,
        quotes: dict[str, Quote],
        evaluated_at: datetime | None = None,
        limit: int = 50,
    ) -> int:
        evaluated_at = evaluated_at or datetime.now(UTC)
        cycles = self.recent_cycles(broker=broker, limit=limit)
        rows = []
        for cycle in cycles:
            cycle_id = cycle.get("_cycle_id")
            if not cycle_id:
                continue
            generated_at = _parse_iso(cycle.get("generated_at"))
            if not generated_at or generated_at >= evaluated_at:
                continue
            horizon_minutes = (evaluated_at - generated_at).total_seconds() / 60
            evidence_sources = [
                item.get("source")
                for item in cycle.get("ai_evidence") or []
                if isinstance(item, dict) and item.get("source")
            ]
            for order in cycle.get("proposed") or []:
                symbol = str(order.get("symbol", "")).upper()
                quote = quotes.get(symbol)
                if quote is None:
                    continue
                entry_price = _entry_price(cycle, order)
                if entry_price is None or entry_price <= 0:
                    continue
                current_price = quote.mid
                direction = 1 if order.get("side") == "buy" else -1
                return_pct = direction * ((current_price - entry_price) / entry_price)
                outcome_id = _stable_id(
                    json.dumps(
                        {
                            "cycle_id": cycle_id,
                            "evaluated_at": evaluated_at.isoformat(),
                            "symbol": symbol,
                            "side": order.get("side"),
                        },
                        sort_keys=True,
                    )
                )
                rows.append(
                    (
                        outcome_id,
                        cycle_id,
                        evaluated_at.isoformat(),
                        round(horizon_minutes, 2),
                        symbol,
                        str(order.get("side")),
                        entry_price,
                        current_price,
                        round(return_pct, 6),
                        cycle.get("ai_confidence"),
                        cycle.get("ai_thesis"),
                        json.dumps(evidence_sources, sort_keys=True),
                    )
                )
        with self._connect() as con:
            for row in rows:
                con.execute(
                    """
                    INSERT OR IGNORE INTO cycle_outcomes(
                        id, cycle_id, evaluated_at, horizon_minutes, symbol, side,
                        entry_price, current_price, return_pct, confidence, thesis,
                        evidence_sources_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )
        return len(rows)

    def recent_outcomes(
        self,
        *,
        broker: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        where = ""
        params: tuple[Any, ...] = (limit,)
        if broker:
            where = "WHERE cycles.broker = ?"
            params = (broker, limit)
        with self._connect() as con:
            rows = con.execute(
                f"""
                SELECT cycle_outcomes.*, cycles.generated_at AS cycle_generated_at
                FROM cycle_outcomes
                JOIN cycles ON cycles.id = cycle_outcomes.cycle_id
                {where}
                ORDER BY cycle_outcomes.evaluated_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [
            {
                "cycle_id": row["cycle_id"],
                "cycle_generated_at": row["cycle_generated_at"],
                "evaluated_at": row["evaluated_at"],
                "horizon_minutes": row["horizon_minutes"],
                "symbol": row["symbol"],
                "side": row["side"],
                "entry_price": row["entry_price"],
                "current_price": row["current_price"],
                "return_pct": row["return_pct"],
                "confidence": row["confidence"],
                "thesis": row["thesis"],
                "evidence_sources": json.loads(row["evidence_sources_json"]),
            }
            for row in rows
        ]

    def record_snapshot(
        self,
        broker: str,
        account: Account,
        benchmarks: dict[str, Quote],
        generated_at: datetime | None = None,
    ) -> Snapshot:
        generated_at = generated_at or datetime.now(UTC)
        prices = {symbol.upper(): quote.mid for symbol, quote in benchmarks.items()}
        snapshot = Snapshot(
            generated_at=generated_at.isoformat(),
            broker=broker,
            equity=account.equity,
            cash=account.cash,
            buying_power=account.buying_power,
            benchmarks=prices,
        )
        snapshot_id = _stable_id(json.dumps(snapshot.__dict__, sort_keys=True))
        with self._connect() as con:
            con.execute(
                """
                INSERT OR IGNORE INTO snapshots(
                    id, generated_at, broker, equity, cash, buying_power, spy, qqq
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    snapshot.generated_at,
                    broker,
                    account.equity,
                    account.cash,
                    account.buying_power,
                    prices.get("SPY"),
                    prices.get("QQQ"),
                ),
            )
        return snapshot

    def recent_orders(
        self,
        *,
        broker: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if broker:
            clauses.append("cycles.broker = ?")
            params.append(broker)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as con:
            rows = con.execute(
                f"""
                SELECT
                    orders.id            AS order_id,
                    orders.cycle_id      AS cycle_id,
                    orders.kind          AS kind,
                    orders.symbol        AS symbol,
                    orders.side          AS side,
                    orders.qty           AS qty,
                    orders.limit_price   AS limit_price,
                    orders.notional      AS notional,
                    orders.status        AS status,
                    orders.reason        AS reason,
                    orders.message       AS message,
                    cycles.generated_at  AS cycle_generated_at,
                    cycles.broker        AS broker,
                    cycles.mode          AS mode,
                    cycles.strategy      AS strategy
                FROM orders
                JOIN cycles ON cycles.id = orders.cycle_id
                {where}
                ORDER BY cycles.generated_at DESC, orders.id DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [dict(row) for row in rows]

    def history(
        self,
        broker: str | None = None,
        *,
        recent_orders_limit: int = 200,
    ) -> dict[str, Any]:
        with self._connect() as con:
            params: tuple[str, ...] = ()
            where = ""
            if broker:
                where = "WHERE broker = ?"
                params = (broker,)
            rows = con.execute(
                f"""
                SELECT generated_at, broker, equity, cash, buying_power, spy, qqq
                FROM snapshots
                {where}
                ORDER BY generated_at ASC
                """,
                params,
            ).fetchall()
            cycle_summary = con.execute(
                f"""
                SELECT COUNT(*) AS cycles,
                       COALESCE(SUM(submitted_count), 0) AS submitted,
                       COALESCE(SUM(rejected_count), 0) AS rejected
                FROM cycles
                {where}
                """,
                params,
            ).fetchone()
        points = [dict(row) for row in rows]
        recent_orders = self.recent_orders(broker=broker, limit=recent_orders_limit)
        return {
            "points": _normalize(points),
            "summary": {
                "cycles": int(cycle_summary["cycles"] or 0),
                "submitted_orders": int(cycle_summary["submitted"] or 0),
                "rejected_orders": int(cycle_summary["rejected"] or 0),
            },
            "recent_orders": recent_orders,
        }


def _normalize(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not points:
        return []
    start_equity = points[0]["equity"] or 1
    start_spy = points[0]["spy"] or None
    start_qqq = points[0]["qqq"] or None
    normalized = []
    for point in points:
        normalized.append(
            {
                **point,
                "portfolio_normalized": round((point["equity"] / start_equity) * 100, 8),
                "spy_normalized": round((point["spy"] / start_spy) * 100, 8)
                if point["spy"] and start_spy
                else None,
                "qqq_normalized": round((point["qqq"] / start_qqq) * 100, 8)
                if point["qqq"] and start_qqq
                else None,
            }
        )
    return normalized


def _stable_id(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def _ensure_column(con: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    columns = {row["name"] for row in con.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in columns:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _entry_price(cycle: dict[str, Any], order: dict[str, Any]) -> float | None:
    if order.get("limit_price"):
        return float(order["limit_price"])
    symbol = str(order.get("symbol", "")).upper()
    symbol_context = ((cycle.get("ai_market_context") or {}).get("symbols") or {}).get(symbol) or {}
    quote = symbol_context.get("quote") or {}
    mid = quote.get("mid")
    if mid:
        return float(mid)
    if order.get("notional") and order.get("qty"):
        qty = float(order["qty"])
        if qty:
            return float(order["notional"]) / qty
    return None
