"""Read-only metric functions for the Home dashboard.

All queries use the demo clock (clock.now) so figures match the demo state.
Nothing here writes to the database.
"""

from __future__ import annotations

import sqlite3
from datetime import date as _date, timedelta, timezone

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


# ---------------------------------------------------------------------------
# Mothers list overview
# ---------------------------------------------------------------------------

def mothers_overview(
    conn: sqlite3.Connection,
    q: str | None = None,
    language: str | None = None,
    nurse_id: str | None = None,
    status: str | None = None,
    has_open: bool | None = None,
) -> list[dict]:
    """One row per mother for the /mothers list.

    Default order: open red first, then yellow, then green, then no open item, all by name.
    Never returns phone numbers.
    """
    rows = conn.execute(
        "SELECT m.id, m.first_name, m.language, m.baby_birth_date, m.nurse_id, "
        "       m.status, n.display_name AS nurse_name, "
        "       qi.id AS item_id, qi.tier AS item_tier "
        "FROM mothers m "
        "LEFT JOIN nurses n ON n.id = m.nurse_id "
        "LEFT JOIN queue_items qi ON qi.mother_id = m.id AND qi.status = 'open' "
        "ORDER BY m.first_name"
    ).fetchall()

    now = clock.now(conn)
    today = clock.to_local(now).date()

    # Build a lookup for next check-in and last reply per mother
    checkin_rows = conn.execute(
        "SELECT mother_id, label, due_at "
        "FROM checkins WHERE status = 'scheduled' "
        "ORDER BY due_at"
    ).fetchall()
    next_checkin: dict[str, dict] = {}
    for c in checkin_rows:
        if c["mother_id"] not in next_checkin:
            next_checkin[c["mother_id"]] = {"label": c["label"], "due_at": c["due_at"]}

    reply_rows = conn.execute(
        "SELECT t.mother_id, m.created_at, t.final_tier "
        "FROM triage_results t "
        "JOIN messages m ON m.id = t.message_id "
        "WHERE m.direction = 'in' "
        "ORDER BY m.id DESC"
    ).fetchall()
    last_reply: dict[str, dict] = {}
    for r in reply_rows:
        if r["mother_id"] not in last_reply:
            last_reply[r["mother_id"]] = {"at": r["created_at"], "tier": r["final_tier"]}

    _TIER_ORDER = {"red": 0, "yellow": 1, "green": 2, None: 3}

    result = []
    for r in rows:
        # Apply filters
        if q:
            q_low = q.lower()
            if q_low not in r["first_name"].lower() and q_low not in r["id"].lower():
                continue
        if language and r["language"] != language:
            continue
        if nurse_id and r["nurse_id"] != nurse_id:
            continue
        if status and r["status"] != status:
            continue
        if has_open is True and r["item_id"] is None:
            continue
        if has_open is False and r["item_id"] is not None:
            continue

        # Baby age
        try:
            birth = _date.fromisoformat(r["baby_birth_date"])
            days = (today - birth).days
            if days < 0:
                baby_age_str = ""
            elif days < 14:
                baby_age_str = f"{days} day{'s' if days != 1 else ''}"
            elif days < 60:
                w = days // 7
                baby_age_str = f"{w} week{'s' if w != 1 else ''}"
            else:
                mo = days // 30
                baby_age_str = f"{mo} month{'s' if mo != 1 else ''}"
        except (ValueError, TypeError):
            baby_age_str = ""

        result.append({
            "id": r["id"],
            "first_name": r["first_name"],
            "language": r["language"],
            "baby_age": baby_age_str,
            "nurse_id": r["nurse_id"],
            "nurse_name": r["nurse_name"] or r["nurse_id"],
            "status": r["status"],
            "item_id": r["item_id"],
            "item_tier": r["item_tier"],
            "next_checkin": next_checkin.get(r["id"]),
            "last_reply": last_reply.get(r["id"]),
        })

    # Sort: open red first, yellow, green, then no open item — all sub-sorted by name
    result.sort(key=lambda x: (_TIER_ORDER.get(x["item_tier"], 3), x["first_name"].lower()))
    return result


def mothers_status_counts(conn: sqlite3.Connection) -> dict:
    """Count of mothers by status for the status bar."""
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM mothers GROUP BY status"
    ).fetchall()
    counts = {"active": 0, "paused": 0, "stopped": 0, "completed": 0}
    for r in rows:
        counts[r["status"]] = r["n"]
    return counts


# ---------------------------------------------------------------------------
# Check-ins overview
# ---------------------------------------------------------------------------

def checkins_overview(
    conn: sqlite3.Connection,
    period: str = "today",
    status_filter: str | None = None,
    language: str | None = None,
    nurse_id: str | None = None,
) -> list[dict]:
    """Check-ins for the /checkins page, using the demo clock.

    Status mapping (real → display):
      scheduled   → Due later  (not yet started, due within the period)
      active      → Sent       (started, reminder not yet sent, or waiting for first reply)
      active + reminder_sent_at set → Waiting for reply
      completed   → Answered
      expired / nurse_flagged_at set → No reply
      cancelled   → (excluded)

    Ordering: No reply, Waiting, Sent, Answered, Due later.
    """
    now = clock.now(conn)
    today = clock.to_local(now)
    if period == "today":
        start_dt = today.replace(hour=0, minute=0, second=0, microsecond=0)
        end_dt = today.replace(hour=23, minute=59, second=59, microsecond=999999)
    else:  # week
        start_dt = today.replace(hour=0, minute=0, second=0, microsecond=0)
        end_dt = start_dt + timedelta(days=6)

    start_ts = clock.iso(start_dt.astimezone(timezone.utc))
    end_ts = clock.iso(end_dt.astimezone(timezone.utc))

    rows = conn.execute(
        "SELECT c.id, c.mother_id, c.kind, c.label, c.status, c.due_at, "
        "       c.started_at, c.reminder_sent_at, c.nurse_flagged_at, c.completed_at, "
        "       m.first_name, m.language, m.nurse_id, n.display_name AS nurse_name "
        "FROM checkins c "
        "JOIN mothers m ON m.id = c.mother_id "
        "LEFT JOIN nurses n ON n.id = m.nurse_id "
        "WHERE c.status != 'cancelled' "
        "  AND c.kind != 'welcome' "
        "  AND c.due_at BETWEEN ? AND ? "
        "ORDER BY c.due_at",
        (start_ts, end_ts),
    ).fetchall()

    # Last reply per mother
    reply_rows = conn.execute(
        "SELECT t.mother_id, m.created_at, t.final_tier "
        "FROM triage_results t JOIN messages m ON m.id = t.message_id "
        "WHERE m.direction = 'in' ORDER BY m.id DESC"
    ).fetchall()
    last_reply: dict[str, dict] = {}
    for r in reply_rows:
        if r["mother_id"] not in last_reply:
            last_reply[r["mother_id"]] = {"at": r["created_at"], "tier": r["final_tier"]}

    _STATUS_ORDER = {"no_reply": 0, "waiting": 1, "sent": 2, "answered": 3, "due_later": 4}

    result = []
    for r in rows:
        # Map real status → display status
        real = r["status"]
        if real == "expired" or r["nurse_flagged_at"]:
            display_status = "no_reply"
        elif real == "completed":
            display_status = "answered"
        elif real == "active":
            display_status = "waiting" if r["reminder_sent_at"] else "sent"
        else:  # scheduled
            display_status = "due_later"

        # Apply filters
        if status_filter and display_status != status_filter:
            continue
        if language and r["language"] != language:
            continue
        if nurse_id and r["nurse_id"] != nurse_id:
            continue

        result.append({
            "id": r["id"],
            "mother_id": r["mother_id"],
            "first_name": r["first_name"],
            "language": r["language"],
            "nurse_id": r["nurse_id"],
            "nurse_name": r["nurse_name"] or r["nurse_id"],
            "label": r["label"],
            "due_at": r["due_at"],
            "started_at": r["started_at"],
            "reminder_sent_at": r["reminder_sent_at"],
            "nurse_flagged_at": r["nurse_flagged_at"],
            "completed_at": r["completed_at"],
            "display_status": display_status,
            "last_reply": last_reply.get(r["mother_id"]),
        })

    result.sort(key=lambda x: (_STATUS_ORDER.get(x["display_status"], 9), x["due_at"] or ""))
    return result


def checkins_status_counts(conn: sqlite3.Connection, period: str = "today") -> dict:
    """Count of check-ins by display status for the status bar."""
    rows = checkins_overview(conn, period=period)
    counts = {"sent": 0, "waiting": 0, "answered": 0, "no_reply": 0, "due_later": 0}
    for r in rows:
        s = r["display_status"]
        counts[s] = counts.get(s, 0) + 1
    return counts
