"""Keep one local snapshot for each distinct set of customer orders."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent import Order


DB_PATH = Path(__file__).with_name("order_history.sqlite3")


class HistoryError(ValueError):
    pass


def _connect(path: Path | None = None) -> sqlite3.Connection:
    database = path or Path(os.getenv("ORDER_HISTORY_DB", str(DB_PATH)))
    try:
        connection = sqlite3.connect(database, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("""
            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY,
                captured_at TEXT NOT NULL,
                content_hash TEXT NOT NULL UNIQUE,
                source TEXT NOT NULL,
                order_count INTEGER NOT NULL,
                total_value TEXT NOT NULL,
                average_value TEXT NOT NULL,
                orders_json TEXT NOT NULL
            )
        """)
        return connection
    except sqlite3.Error as exc:
        raise HistoryError(f"Could not open order history: {exc}") from exc


def _order_record(order: Order) -> dict:
    return {"order_id": order.order_id, "date": order.date, "buyer": order.buyer,
            "location": order.location, "total": str(order.total), "items": list(order.items)}


def record_snapshot(orders: list[Order], *, source: str = "customer API", path: Path | None = None) -> dict:
    if not orders:
        raise HistoryError("Cannot save an empty order set")
    records = sorted((_order_record(order) for order in orders), key=lambda row: row["order_id"])
    # Order order can change between API calls without the underlying data changing.
    content = json.dumps(records, sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256((source + "\n" + content).encode()).hexdigest()
    total = sum((order.total for order in orders), Decimal("0"))
    captured = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        with closing(_connect(path)) as connection:
            with connection:
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO snapshots (captured_at, content_hash, source, order_count, total_value, average_value, orders_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (captured, fingerprint, source, len(orders), str(total), str(total / len(orders)), content),
                )
                row = connection.execute("SELECT id, captured_at, source, order_count, total_value, average_value FROM snapshots WHERE content_hash = ?", (fingerprint,)).fetchone()
                return {**dict(row), "created": cursor.rowcount == 1}
    except sqlite3.Error as exc:
        raise HistoryError(f"Could not save order history: {exc}") from exc


def capture_current_snapshot(*, path: Path | None = None) -> dict:
    from agent import AgentError, API_URL, fetch_raw_orders, inspect_raw_orders

    orders, report = inspect_raw_orders(fetch_raw_orders())
    if report["status"] != "ready":
        raise AgentError("Cannot save a snapshot while customer data has malformed or duplicate orders")
    return record_snapshot(orders, source=API_URL, path=path)


def list_snapshots(*, path: Path | None = None, limit: int = 100) -> list[dict]:
    if not 1 <= limit <= 1000:
        raise HistoryError("History limit must be between 1 and 1,000")
    try:
        with closing(_connect(path)) as connection:
            rows = connection.execute(
                "SELECT id, captured_at, source, order_count, total_value, average_value FROM snapshots ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(row) for row in rows]
    except sqlite3.Error as exc:
        raise HistoryError(f"Could not read order history: {exc}") from exc


def get_snapshot(snapshot_id: int, *, path: Path | None = None) -> dict:
    try:
        with closing(_connect(path)) as connection:
            row = connection.execute("SELECT * FROM snapshots WHERE id = ?", (snapshot_id,)).fetchone()
    except sqlite3.Error as exc:
        raise HistoryError(f"Could not read order history: {exc}") from exc
    if row is None:
        raise HistoryError(f"Snapshot #{snapshot_id} was not found")
    result = dict(row)
    result["orders"] = json.loads(result.pop("orders_json"))
    result.pop("content_hash")
    return result
