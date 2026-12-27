"""Persistent usage, audit and avoided-call ledger (SQLite)."""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY, timestamp TEXT, session TEXT, task TEXT, model TEXT,
    input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER,
    estimate REAL, actual REAL, status TEXT, latency_ms REAL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, timestamp TEXT, session TEXT,
    rule TEXT, action TEXT, input TEXT
);
CREATE TABLE IF NOT EXISTS avoided (
    session TEXT PRIMARY KEY, count INTEGER DEFAULT 0
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Ledger:
    """Thread-safe access to the ledger within one process."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection, commit on success, and always close it."""
        with self.lock:
            db = sqlite3.connect(self.path, timeout=10)
            try:
                with db:
                    yield db
            finally:
                db.close()

    def record_usage(
        self, *, session: str, task: str, model: str, input_tokens: int,
        output_tokens: int, cached_tokens: int = 0, estimate: float = 0.0,
        actual: float = 0.0, status: str = "ok", latency_ms: float = 0.0,
    ) -> None:
        """Store one model response or cost reservation."""
        row = (_now(), session, task, model, input_tokens, output_tokens,
               cached_tokens, estimate, actual, status, latency_ms)
        with self._connect() as db:
            db.execute(
                "INSERT INTO usage (timestamp, session, task, model, input_tokens,"
                " output_tokens, cached_tokens, estimate, actual, status, latency_ms)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                row,
            )

    def record_audit(self, *, session: str, rule: str, action: str, text: str) -> None:
        """Store one audit event. The caller must redact `text` first."""
        with self._connect() as db:
            db.execute(
                "INSERT INTO audit (timestamp, session, rule, action, input)"
                " VALUES (?, ?, ?, ?, ?)",
                (_now(), session, rule, action, text[:300]),
            )

    def record_avoided(self, session: str) -> None:
        """Count one successful answer that needed no model call."""
        with self._connect() as db:
            db.execute(
                "INSERT INTO avoided (session, count) VALUES (?, 1)"
                " ON CONFLICT(session) DO UPDATE SET count = count + 1",
                (session,),
            )

    def spent(self, session: str) -> float:
        """Total actual cost for one session."""
        with self._connect() as db:
            row = db.execute(
                "SELECT COALESCE(SUM(actual), 0) FROM usage WHERE session = ?",
                (session,),
            ).fetchone()
        return float(row[0])

    def avoided(self, session: str) -> int:
        """Number of avoided calls for one session."""
        with self._connect() as db:
            row = db.execute(
                "SELECT count FROM avoided WHERE session = ?", (session,)
            ).fetchone()
        return int(row[0]) if row else 0

    def recent_audit(self, session: str, limit: int = 200) -> list[tuple[str, str, str, str]]:
        """Newest audit events first: timestamp, rule, action, input."""
        with self._connect() as db:
            return db.execute(
                "SELECT timestamp, rule, action, input FROM audit"
                " WHERE session = ? ORDER BY id DESC LIMIT ?",
                (session, limit),
            ).fetchall()

    def spent_all(self) -> float:
        """Total actual cost across every session, for the global cap."""
        with self._connect() as db:
            row = db.execute("SELECT COALESCE(SUM(actual), 0) FROM usage").fetchone()
        return float(row[0])

    def usage_rows(self, session: str) -> list[dict]:
        """Every usage row of a session, oldest first."""
        with self._connect() as db:
            cursor = db.execute(
                "SELECT timestamp, task, model, input_tokens, output_tokens, estimate,"
                " actual, status, latency_ms FROM usage WHERE session = ? ORDER BY id",
                (session,),
            )
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row)) for row in cursor.fetchall()]

    def summary(self, session: str, budget: float, warn_pct: int, answers: int) -> dict:
        """Spend, budget use, per-model totals and estimate accuracy."""
        rows = self.usage_rows(session)
        spent = sum(row["actual"] for row in rows)
        models: dict[str, dict] = {}
        for row in rows:
            total = models.setdefault(row["model"], {"calls": 0, "tokens": 0, "cost": 0.0})
            total["calls"] += 1
            total["tokens"] += row["input_tokens"] + row["output_tokens"]
            total["cost"] += row["actual"]
        used = 100 * spent / budget
        return {
            "spent": spent,
            "used_pct": used,
            "warning": used >= warn_pct,
            "models": models,
            "avoided_calls": self.avoided(session),
            "mean_abs_estimate_error": (
                sum(abs(r["estimate"] - r["actual"]) for r in rows) / len(rows)
                if rows else 0.0
            ),
            "cost_per_answer": spent / answers if answers else None,
        }