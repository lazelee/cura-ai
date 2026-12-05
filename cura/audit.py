"""Append-only audit trail.

Records who did what and when, with references only. Message bodies, phone
numbers and answers never go in here: the audit log is read more widely than
the encrypted registry.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import clock

_FORBIDDEN_KEYS = {"body", "text", "phone", "reply", "message", "answer"}


def record(
    conn: sqlite3.Connection,
    actor: str,
    action: str,
    mother_id: str | None = None,
    ref_table: str | None = None,
    ref_id: Any = None,
    **details: Any,
) -> None:
    leaked = _FORBIDDEN_KEYS & set(details)
    if leaked:
        raise ValueError(f"audit details must not contain content fields: {sorted(leaked)}")
    conn.execute(
        "INSERT INTO audit_log (ts, actor, action, mother_id, ref_table, ref_id, details) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            clock.iso(clock.now(conn)),
            actor,
            action,
            mother_id,
            ref_table,
            None if ref_id is None else str(ref_id),
            json.dumps(details, ensure_ascii=False, sort_keys=True),
        ),
    )


def entries(conn: sqlite3.Connection, mother_id: str | None = None) -> list[sqlite3.Row]:
    if mother_id:
        return conn.execute(
            "SELECT * FROM audit_log WHERE mother_id = ? ORDER BY id", (mother_id,)
        ).fetchall()
    return conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
