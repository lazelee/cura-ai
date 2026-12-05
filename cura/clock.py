"""A clock that can be fast-forwarded for the demo.

Everything that needs "now" asks this module, so the scheduler, reminders and
queue all move together when the demo jumps ahead.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import get_settings


def utcnow_real() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def now(conn: sqlite3.Connection) -> datetime:
    row = conn.execute("SELECT now FROM sim_clock WHERE id = 1").fetchone()
    if row and row["now"]:
        return parse(row["now"])
    return utcnow_real()


def set_now(conn: sqlite3.Connection, when: datetime) -> None:
    conn.execute(
        "INSERT INTO sim_clock (id, now) VALUES (1, ?) "
        "ON CONFLICT(id) DO UPDATE SET now = excluded.now",
        (iso(when),),
    )


def advance(conn: sqlite3.Connection, **delta: float) -> datetime:
    new = now(conn) + timedelta(**delta)
    set_now(conn, new)
    return new


def use_real_time(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM sim_clock")


def iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def parse(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def local_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def to_local(dt: datetime) -> datetime:
    return dt.astimezone(local_tz())
