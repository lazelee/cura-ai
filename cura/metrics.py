"""Read-only metric functions for the Home dashboard.

All queries use the demo clock (clock.now) so figures match the demo state.
Nothing here writes to the database.
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta, timezone

from . import clock
from .config import LANGUAGE_NAMES


def _today_utc_start(conn: sqlite3.Connection) -> str:
    """UTC ISO string for midnight (local time) of the current demo-clock day."""
    now_local = clock.to_local(clock.now(conn))
    midnight_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    midnight_utc = midnight_local.astimezone(timezone.utc)
    return midnight_utc.strftime("%Y-%m-%dT%H:%M:%S+00:00")


# ---------------------------------------------------------------------------
# Calls-to-make counts (open queue items by tier)
# ---------------------------------------------------------------------------

def tier_counts(conn: sqlite3.Connection) -> dict:
    """Red / yellow / green counts for open queue items."""
    rows = conn.execute(
        "SELECT tier, COUNT(*) AS n FROM queue_items WHERE status = 'open' GROUP BY tier"
    ).fetchall()
    counts = {"red": 0, "yellow": 0, "green": 0}
    for r in rows:
        counts[r["tier"]] = r["n"]
    return counts


def oldest_red_minutes(conn: sqlite3.Connection) -> int | None:
    """Minutes since the longest-waiting red item was escalated, or None if no red items."""
    row = conn.execute(
        "SELECT escalated_at FROM queue_items WHERE status = 'open' AND tier = 'red' "
        "ORDER BY escalated_at ASC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    now = clock.now(conn)
    dt = clock.parse(row["escalated_at"])
    return max(0, int((now - dt).total_seconds() // 60))


# ---------------------------------------------------------------------------
# Not-responding mothers (nurse-flagged check-ins)
# ---------------------------------------------------------------------------

def not_responding(conn: sqlite3.Connection) -> list[dict]:
    """Mothers whose nurse_flagged_at is set, with how long ago (minutes)."""
    rows = conn.execute(
        "SELECT c.mother_id, m.first_name, c.label, c.nurse_flagged_at "
        "FROM checkins c JOIN mothers m ON m.id = c.mother_id "
        "WHERE c.nurse_flagged_at IS NOT NULL AND c.status NOT IN ('completed', 'cancelled') "
        "ORDER BY c.nurse_flagged_at ASC"
    ).fetchall()
    now = clock.now(conn)
    result = []
    for r in rows:
        dt = clock.parse(r["nurse_flagged_at"])
        mins = max(0, int((now - dt).total_seconds() // 60))
        result.append({
            "mother_id": r["mother_id"],
            "first_name": r["first_name"],
            "checkin_label": r["label"],
            "flagged_minutes": mins,
        })
    return result


# ---------------------------------------------------------------------------
# Completed today
# ---------------------------------------------------------------------------

def completed_today(conn: sqlite3.Connection, nurse_id: str | None = None) -> dict:
    """Count of items closed today and breakdown by outcome."""
    today = _today_utc_start(conn)
    rows = conn.execute(
        "SELECT na.outcome, q.closed_by "
        "FROM queue_items q "
        "LEFT JOIN nurse_actions na ON na.queue_item_id = q.id AND na.action = 'outcome' "
        "WHERE q.status = 'closed' AND q.closed_at >= ?",
        (today,),
    ).fetchall()
    total = len(rows)
    mine = sum(1 for r in rows if nurse_id and r["closed_by"] == nurse_id)
    by_outcome: dict[str, int] = {}
    for r in rows:
        key = r["outcome"] or "unknown"
        by_outcome[key] = by_outcome.get(key, 0) + 1
    return {"total": total, "mine": mine, "team": total - mine, "by_outcome": by_outcome}


# ---------------------------------------------------------------------------
# Active caseload
# ---------------------------------------------------------------------------

def active_count(conn: sqlite3.Connection) -> int:
    """Number of mothers with status = 'active'."""
    row = conn.execute("SELECT COUNT(*) AS n FROM mothers WHERE status = 'active'").fetchone()
    return row["n"] if row else 0


def caseload_by_language(conn: sqlite3.Connection) -> list[dict]:
    """Active mothers grouped by language."""
    rows = conn.execute(
        "SELECT language, COUNT(*) AS n FROM mothers WHERE status = 'active' GROUP BY language ORDER BY n DESC"
    ).fetchall()
    return [
        {"language": r["language"], "name": LANGUAGE_NAMES.get(r["language"], r["language"]), "n": r["n"]}
        for r in rows
    ]
