from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DB_PATH = Path(os.getenv("SOUQSMART_FEEDBACK_DB", str(PROJECT_ROOT / "data" / "feedback.sqlite3")))


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _db_connection():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def initialize_feedback_db() -> None:
    with _db_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                feedback_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                agent_type TEXT NOT NULL CHECK(agent_type IN ('search','comparison','supervisor')),
                rating TEXT NOT NULL CHECK(rating IN ('good','partial','bad')),
                reason TEXT NOT NULL CHECK(reason IN ('relevance','price_accuracy','comparison_quality','other')),
                product_ids TEXT NOT NULL DEFAULT '[]',
                comment TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(session_id, request_id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_created ON feedback(created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_agent ON feedback(agent_type)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_reason ON feedback(reason)")


def save_feedback(*, session_id: str, request_id: str, agent_type: str,
                  rating: str, reason: str, product_ids: list[str] | None = None,
                  comment: str | None = None) -> dict[str, Any]:
    initialize_feedback_db()
    feedback_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    with _db_connection() as conn:
        conn.execute("""
            INSERT INTO feedback
            (feedback_id, session_id, request_id, agent_type, rating, reason, product_ids, comment, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (feedback_id, session_id, request_id, agent_type, rating, reason,
              json.dumps(product_ids or []), comment, created_at))
    return {"feedback_id": feedback_id, "created_at": created_at}


def get_feedback_analytics() -> dict[str, Any]:
    initialize_feedback_db()
    with _db_connection() as conn:
        total = conn.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
        ratings = {r["rating"]: r["n"] for r in conn.execute(
            "SELECT rating, COUNT(*) n FROM feedback GROUP BY rating").fetchall()}
        reasons = {r["reason"]: r["n"] for r in conn.execute(
            "SELECT reason, COUNT(*) n FROM feedback GROUP BY reason").fetchall()}
        agents = {r["agent_type"]: r["n"] for r in conn.execute(
            "SELECT agent_type, COUNT(*) n FROM feedback GROUP BY agent_type").fetchall()}
        trend = [dict(r) for r in conn.execute(
            "SELECT substr(created_at,1,10) day, COUNT(*) total, "
            "SUM(CASE WHEN rating='good' THEN 1 ELSE 0 END) good "
            "FROM feedback GROUP BY substr(created_at,1,10) ORDER BY day").fetchall()]
    good = ratings.get("good", 0)
    relevance_good = 0
    with _db_connection() as conn:
        relevance_good = conn.execute(
            "SELECT COUNT(*) FROM feedback WHERE rating='good' AND reason='relevance'").fetchone()[0]
    return {
        "total_feedback": total,
        "ratings": ratings,
        "reasons": reasons,
        "by_agent": agents,
        "positive_feedback_rate": round(good / total * 100, 2) if total else 0.0,
        "good_relevance_rate": round(relevance_good / total * 100, 2) if total else 0.0,
        "daily_trend": trend,
    }
