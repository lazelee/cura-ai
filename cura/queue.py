"""The nurse queue: one open item per mother, ranked red, then yellow, then green FYI items, then by waiting time.

Green items are opened only by open_fyi, for a green message in her own words (sent outside a
check-in, or written during one), because she is told a nurse will read it.

Tiers only go up automatically. Only a nurse can lower one, with a reason,
and every view, override, outcome and closure is in the audit log.
"""

from __future__ import annotations

import json
import sqlite3

from . import audit, clock
from .config import get_settings
from .db import transaction
from .tiers import GREEN, RED, TIERS, action_rank, rank, strictest

OUTCOMES = (
    "reached_ok",            # spoke with her, no further action
    "reached_followup",      # spoke with her, follow-up booked
    "referred_emergency",    # advised emergency care
    "referred_crisis",       # connected with crisis support
    "referred_provider",     # referred to her doctor, midwife or mental health service
    "no_answer",             # couldn't reach her
    "left_message",
)


def open_item(conn: sqlite3.Connection, mother_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM queue_items WHERE mother_id = ? AND status = 'open'",
                        (mother_id,)).fetchone()


STOP_AFTER_RED = "Opted out (STOP) after a red reply"


def open_red_since(conn: sqlite3.Connection, mother_id: str, since) -> bool:
    """Does she have an open red item that became red at or after `since`?"""
    item = open_item(conn, mother_id)
    return bool(item and item["tier"] == RED and clock.parse(item["escalated_at"]) >= since)


def escalate(conn: sqlite3.Connection, mother_id: str, tier: str, reason: str) -> int | None:
    """Open or raise the mother's queue item. Never lowers a tier. Green opens nothing."""
    if tier == GREEN:
        return None
    now = clock.iso(clock.now(conn))
    with transaction(conn):
        item = open_item(conn, mother_id)
        if item is None:
            cur = conn.execute(
                "INSERT INTO queue_items (mother_id, tier, reason, opened_at, escalated_at) VALUES (?, ?, ?, ?, ?)",
                (mother_id, tier, reason, now, now))
            audit.record(conn, "system", "queue_opened", mother_id, "queue_items", cur.lastrowid, tier=tier)
            return int(cur.lastrowid)
        if rank(tier) > rank(item["tier"]):
            conn.execute("UPDATE queue_items SET tier = ?, reason = ?, escalated_at = ? WHERE id = ?",
                         (tier, reason, now, item["id"]))
            audit.record(conn, "system", "queue_escalated", mother_id, "queue_items", item["id"],
                         from_tier=item["tier"], to_tier=tier)
        elif rank(tier) == rank(item["tier"]):
            merged = merge_reasons(item["reason"], reason)
            if merged != item["reason"]:
                # Same tier, something new (e.g. PHQ-2 = 6 after GAD-2 = 4): the reason lists both.
                conn.execute("UPDATE queue_items SET reason = ? WHERE id = ?", (merged, item["id"]))
                audit.record(conn, "system", "queue_reason_updated", mother_id, "queue_items", item["id"], tier=tier)
        return int(item["id"])


# How serious each kind of reason part is, so the most serious is listed first.
# CLINICAL: possible postpartum psychosis ranks with self-harm.
_SEVERITY = (("Baby emergency", 6), ("Self-harm", 5), ("Possible postpartum psychosis", 5), ("Harm-to-baby", 5),
             ("Reported by someone else", 5), ("Crisis", 5), ("Danger sign", 4), ("Blood pressure reading", 4),
             ("Baby needs emergency care", 4), ("Baby needs a check today", 3), ("Safety at home", 3),
             ("safety at home", 3), ("Possible safety concern", 3), ("possible safety concern", 3), ("EPDS by phone", 3), ("Mood screen", 2))
_GENERIC = "Reply needs a nurse to read it"


def _severity(part: str) -> int:
    return next((n for prefix, n in _SEVERITY if part.startswith(prefix)), 1)


def _kind(part: str) -> str:
    """Parts of the same kind replace each other: newer mood-screen scores already include the older ones."""
    return "Mood screen" if part.startswith("Mood screen:") else part


def merge_reasons(old: str, new: str) -> str:
    """Every distinct concern at this tier, most serious first; repeats and older mood scores dropped."""
    new_parts = [p for p in new.split("; ") if p]
    kinds = {_kind(p) for p in new_parts}
    parts = new_parts + [p for p in old.split("; ") if p and _kind(p) not in kinds]
    parts = list(dict.fromkeys(parts))
    if len(parts) > 1:
        parts = [p for p in parts if p != _GENERIC] or parts
    old_order = {p: i for i, p in enumerate(old.split("; "))}
    # Most serious first; at equal seriousness, keep the order they arrived in.
    parts.sort(key=lambda p: (-_severity(p), old_order.get(p, len(old_order))))
    return "; ".join(parts)


def switch_to_neutral(conn: sqlite3.Connection, mother_id: str) -> bool:
    """A safety-at-home finding: from now on, only neutral wording reaches her phone.

    Audited as switched_to_neutral (no message content). Future check-ins become neutral ones.
    The check-in she is answering now is left for the conversation to close (with the neutral
    call message); any health question it would still ask is cancelled when it comes due.
    Returns True if she was switched now.
    """
    from .schedule import build_plan   # schedule imports this module
    with transaction(conn):
        mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone()
        if mother is None or mother["safe_to_text"] == "neutral":
            return False
        conn.execute("UPDATE mothers SET safe_to_text = 'neutral', updated_at = ? WHERE id = ?",
                     (clock.iso(clock.now(conn)), mother_id))
        audit.record(conn, "system", "switched_to_neutral", mother_id, cause="safety_at_home")
        conn.execute("DELETE FROM checkins WHERE mother_id = ? AND status = 'scheduled' AND kind != 'welcome'",
                     (mother_id,))
        build_plan(conn, conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone())
        return True


def set_safe_to_text(conn: sqlite3.Connection, nurse_id: str, mother_id: str, value: str, reason: str) -> None:
    """A nurse sets neutral mode on or off, with a reason (kept in nurse_actions, not the audit log)."""
    from .schedule import rebuild_future_plan   # schedule imports this module
    if value not in ("yes", "neutral"):
        raise ValueError("safe_to_text must be 'yes' or 'neutral'")
    if not reason or not reason.strip():
        raise ValueError("a reason is required")
    with transaction(conn):
        mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone()
        if mother is None:
            raise ValueError(f"no mother {mother_id}")
        if mother["safe_to_text"] == value:
            return
        conn.execute("UPDATE mothers SET safe_to_text = ?, updated_at = ? WHERE id = ?",
                     (value, clock.iso(clock.now(conn)), mother_id))
        _action(conn, None, nurse_id, "safe_to_text", mother_id=mother_id, outcome=value, reason=reason.strip())
        audit.record(conn, nurse_id, "safe_to_text_changed", mother_id, value=value,
                     **{"from": mother["safe_to_text"]})
        rebuild_future_plan(conn, conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone())


def neutral_by_safety_finding(conn: sqlite3.Connection, mother_id: str) -> bool:
    """Is she in neutral mode because of a safety finding that no nurse has reviewed since?"""
    row = conn.execute("SELECT action FROM audit_log WHERE mother_id = ? AND action IN "
                       "('switched_to_neutral', 'safe_to_text_changed') ORDER BY id DESC LIMIT 1",
                       (mother_id,)).fetchone()
    return row is not None and row["action"] == "switched_to_neutral"


FYI_REASON = "FYI: message sent outside a check-in"
FYI_CHECKIN_REASON = "FYI: her own words in a check-in"
PHONE_SCREEN_REASON = "Phone screen due (neutral mode)"


def open_fyi(conn: sqlite3.Connection, mother_id: str, reason: str = FYI_REASON) -> int | None:
    """A green message in her own words: open a green FYI item so a nurse reads it.

    The only way a green item is ever opened. If she already has an open item, it shows there.
    """
    now = clock.iso(clock.now(conn))
    with transaction(conn):
        if open_item(conn, mother_id) is not None:
            return None
        cur = conn.execute(
            "INSERT INTO queue_items (mother_id, tier, reason, opened_at, escalated_at) VALUES (?, ?, ?, ?, ?)",
            (mother_id, GREEN, reason, now, now))
        audit.record(conn, "system", "queue_opened", mother_id, "queue_items", cur.lastrowid, tier=GREEN)
        return int(cur.lastrowid)


def ranked(conn: sqlite3.Connection, unit_id: str | None = None) -> list[dict]:
    """Open items, most urgent first, then longest waiting. Includes the evidence a nurse needs."""
    rows = conn.execute(
        "SELECT q.*, m.first_name, m.language, m.unit_id, m.nurse_id, m.baby_birth_date "
        "FROM queue_items q JOIN mothers m ON m.id = q.mother_id "
        "WHERE q.status = 'open' AND (? IS NULL OR m.unit_id = ?)",
        (unit_id, unit_id)).fetchall()
    items = []
    for row in rows:
        results = conn.execute(
            "SELECT t.*, msg.body, msg.step_key FROM triage_results t JOIN messages msg ON msg.id = t.message_id "
            "WHERE t.mother_id = ? AND (t.final_tier != 'green' OR ? = 'green') AND t.created_at >= ? "
            "ORDER BY t.id DESC",
            (row["mother_id"], row["tier"], row["opened_at"])).fetchall()
        latest = results[0] if results else None
        evidence: list[str] = []
        for r in results:
            for e in json.loads(r["evidence"]):
                if e not in evidence:
                    evidence.append(e)
        actions = [r["safety_action"] for r in results if r["safety_action"]]
        # Green messages in her own words since the item opened: she may have been told a nurse
        # will read them, so they are shown here too (a green item already shows them).
        also = [] if row["tier"] == GREEN else [r["body"] for r in conn.execute(
            "SELECT msg.body FROM triage_results t JOIN messages msg ON msg.id = t.message_id "
            "WHERE t.mother_id = ? AND t.final_tier = 'green' AND t.model_name IS NOT NULL AND t.created_at >= ? "
            "ORDER BY t.id", (row["mother_id"], row["opened_at"])).fetchall()]
        items.append({
            "item_id": row["id"],
            "mother_id": row["mother_id"],
            "first_name": row["first_name"],
            "language": row["language"],
            "tier": row["tier"],
            "reason": row["reason"],
            "waiting_since": row["escalated_at"],
            "latest_reply": _display_reply(latest) if latest else None,
            "translation_en": latest["translation_en"] if latest else None,
            "model_name": latest["model_name"] if latest else None,
            "evidence": evidence,
            "safety_action": strictest(*actions),
            "also_wrote": also,
        })
    # Most urgent tier first; within a tier, the strictest fixed message (tiers.ACTIONS); then longest waiting.
    items.sort(key=lambda i: (-rank(i["tier"]), -action_rank(i["safety_action"]), i["waiting_since"]))
    return items


def _display_reply(row: sqlite3.Row) -> str:
    """Show a numbered answer with its question, so '2' on its own isn't confusing."""
    from .triage import phq
    from .triage.normalize import parse_single_option

    step = row["step_key"] or ""
    if step.startswith("mood_"):
        item = int(step.split("_")[1])
        number = parse_single_option(row["body"], range(1, 5))
        option = number or phq.parse_word(item, row["body"])
        if option is not None:
            label = phq.load_wording().options(item, "en")[option - 1]
            if number is None:   # answered in words: show her words and how they were read
                more = " or more" if item == phq.ITEM9 and option == 2 else ""
                return f'Mood question {item} ({phq.SUBSCALE[item]}): "{row["body"].strip()}" (read as {label}{more})'
            return f"Mood question {item} ({phq.SUBSCALE[item]}): {label}"
    if step == "danger_signs" and row["body"].strip()[:1].isdigit():
        return f"Danger-sign question: answered {row['body'].strip()}"
    return row["body"]


def _item(conn: sqlite3.Connection, item_id: int) -> sqlite3.Row:
    item = conn.execute("SELECT * FROM queue_items WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        raise LookupError(f"no queue item {item_id}")
    return item


def _action(conn, item, nurse_id, action, **fields) -> None:
    conn.execute(
        "INSERT INTO nurse_actions (queue_item_id, mother_id, nurse_id, action, from_tier, to_tier, outcome, reason, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (item["id"] if item else None, fields.get("mother_id") or item["mother_id"], nurse_id, action,
         fields.get("from_tier"), fields.get("to_tier"), fields.get("outcome"), fields.get("reason"),
         clock.iso(clock.now(conn))))


def record_view(conn: sqlite3.Connection, nurse_id: str, item_id: int) -> None:
    item = _item(conn, item_id)
    audit.record(conn, nurse_id, "case_viewed", item["mother_id"], "queue_items", item_id)


def override(conn: sqlite3.Connection, nurse_id: str, item_id: int, to_tier: str, reason: str) -> None:
    """A nurse changes the tier. Lowering requires a reason; every override is logged."""
    if to_tier not in TIERS:
        raise ValueError(f"unknown tier {to_tier!r}")
    if not reason or not reason.strip():
        raise ValueError("an override needs a reason")
    with transaction(conn):
        item = _item(conn, item_id)
        if item["status"] != "open":
            raise ValueError("item is closed")
        conn.execute("UPDATE queue_items SET tier = ?, reason = ? WHERE id = ?",
                     (to_tier, f"Nurse override: {reason.strip()}", item_id))
        _action(conn, item, nurse_id, "override", from_tier=item["tier"], to_tier=to_tier, reason=reason.strip())
        audit.record(conn, nurse_id, "tier_overridden", item["mother_id"], "queue_items", item_id,
                     from_tier=item["tier"], to_tier=to_tier)


def record_outcome(conn: sqlite3.Connection, nurse_id: str, item_id: int, outcome: str, note: str = "") -> None:
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {OUTCOMES}")
    with transaction(conn):
        item = _item(conn, item_id)
        _action(conn, item, nurse_id, "outcome", outcome=outcome, reason=note.strip() or None)
        audit.record(conn, nurse_id, "outcome_recorded", item["mother_id"], "queue_items", item_id, outcome=outcome)


def close(conn: sqlite3.Connection, nurse_id: str, item_id: int) -> None:
    """Only a nurse closes a case, and only after recording what happened."""
    with transaction(conn):
        item = _item(conn, item_id)
        has_outcome = conn.execute(
            "SELECT 1 FROM nurse_actions WHERE queue_item_id = ? AND action = 'outcome'", (item_id,)).fetchone()
        if not has_outcome:
            raise ValueError("record an outcome before closing the case")
        now = clock.iso(clock.now(conn))
        conn.execute("UPDATE queue_items SET status = 'closed', closed_at = ?, closed_by = ? WHERE id = ?",
                     (now, nurse_id, item_id))
        _action(conn, item, nurse_id, "close")
        audit.record(conn, nurse_id, "case_closed", item["mother_id"], "queue_items", item_id)


def set_plan_paused(conn: sqlite3.Connection, nurse_id: str, mother_id: str, paused: bool, reason: str) -> None:
    if not reason.strip():
        raise ValueError("pausing or resuming needs a reason")
    with transaction(conn):
        status = "paused" if paused else "active"
        conn.execute("UPDATE mothers SET status = ?, updated_at = ? WHERE id = ? AND status IN ('active', 'paused')",
                     (status, clock.iso(clock.now(conn)), mother_id))
        if paused:
            conn.execute("UPDATE checkins SET status = 'cancelled' WHERE mother_id = ? AND status = 'active'",
                         (mother_id,))
        _action(conn, None, nurse_id, "pause" if paused else "resume", mother_id=mother_id, reason=reason.strip())
        audit.record(conn, nurse_id, "plan_paused" if paused else "plan_resumed", mother_id)


def reenrol(conn: sqlite3.Connection, nurse_id: str, mother_id: str, reason: str) -> int:
    """Restart check-ins for a mother who stopped them (she asked her nurse). Returns check-ins planned.

    This is what makes "your nurse can restart them" true. A reason is required and logged.
    """
    from .schedule import build_plan  # avoid an import cycle

    if not reason or not reason.strip():
        raise ValueError("re-enrolment needs a reason")
    with transaction(conn):
        mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone()
        if mother is None:
            raise LookupError(f"no mother {mother_id}")
        now = clock.iso(clock.now(conn))
        conn.execute("UPDATE mothers SET status = 'active', updated_at = ? WHERE id = ?", (now, mother_id))
        # Future check-ins that STOP cancelled before they started are planned again.
        conn.execute("DELETE FROM checkins WHERE mother_id = ? AND kind != 'welcome' AND started_at IS NULL "
                     "AND status IN ('scheduled', 'cancelled') AND due_at >= ?", (mother_id, now))
        _action(conn, None, nurse_id, "reenrol", mother_id=mother_id, reason=reason.strip())
        audit.record(conn, nurse_id, "mother_reenrolled", mother_id)
        return build_plan(conn, conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone())


def record_epds_result(conn: sqlite3.Connection, nurse_id: str, item_id: int, total: int, q10_positive: bool) -> int:
    """The nurse gave the EPDS by phone. Store the numbers only. A positive question 10, or a total at
    epds_red_at or more (a CLINICAL placeholder), raises the item to red.

    Nothing is sent to the mother.
    """
    if not isinstance(total, int) or not 0 <= total <= 30:
        raise ValueError("EPDS total must be a whole number from 0 to 30")
    with transaction(conn):
        item = _item(conn, item_id)
        cur = conn.execute(
            "INSERT INTO epds_phone_results (mother_id, queue_item_id, nurse_id, total, q10_positive, entered_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (item["mother_id"], item_id, nurse_id, total, int(bool(q10_positive)), clock.iso(clock.now(conn))))
        audit.record(conn, nurse_id, "epds_phone_recorded", item["mother_id"], "epds_phone_results", cur.lastrowid,
                     q10_positive=bool(q10_positive))
        red_at = get_settings().clinical.epds_red_at
        red = bool(q10_positive) or total >= red_at
        found = (["question 10 positive"] if q10_positive else []) + (
            [f"total {total} (red at {red_at})"] if total >= red_at else [f"total {total}"])
        reason = "EPDS by phone: " + ", ".join(found)
        if item["status"] != "open":
            if red:
                escalate(conn, item["mother_id"], "red", reason)
        else:
            # The total always joins the reason; earlier reasons ("Phone screen due") stay.
            merged = merge_reasons(item["reason"], reason)
            if red and item["tier"] != "red":
                conn.execute("UPDATE queue_items SET tier = 'red', reason = ?, escalated_at = ? WHERE id = ?",
                             (merged, clock.iso(clock.now(conn)), item_id))
                audit.record(conn, nurse_id, "queue_escalated", item["mother_id"], "queue_items", item_id,
                             from_tier=item["tier"], to_tier="red")
            elif merged != item["reason"]:
                conn.execute("UPDATE queue_items SET reason = ? WHERE id = ?", (merged, item_id))
                audit.record(conn, nurse_id, "queue_reason_updated", item["mother_id"], "queue_items", item_id,
                             tier=item["tier"])
        return int(cur.lastrowid)


def completed(
    conn: sqlite3.Connection,
    since: str | None = None,
    nurse_id: str | None = None,
    outcome: str | None = None,
    q: str | None = None,
) -> list[dict]:
    """Closed queue items, newest first. Optionally filtered by closed_at, nurse, outcome, or name/ID search."""
    sql = (
        "SELECT q.*, m.first_name, m.language, m.unit_id, "
        "       na.outcome AS last_outcome, na.reason AS last_note, "
        "       n.display_name AS nurse_name "
        "FROM queue_items q "
        "JOIN mothers m ON m.id = q.mother_id "
        "LEFT JOIN nurse_actions na ON na.queue_item_id = q.id AND na.action = 'outcome' "
        "LEFT JOIN nurses n ON n.id = q.closed_by "
        "WHERE q.status = 'closed'"
    )
    params: list = []
    if since:
        sql += " AND q.closed_at >= ?"
        params.append(since)
    if nurse_id:
        sql += " AND q.closed_by = ?"
        params.append(nurse_id)
    if outcome:
        sql += " AND na.outcome = ?"
        params.append(outcome)
    if q:
        sql += " AND (m.first_name LIKE ? OR m.id LIKE ?)"
        like = f"%{q}%"
        params.extend([like, like])
    sql += " ORDER BY q.closed_at DESC"
    rows = conn.execute(sql, params).fetchall()
    result = []
    for row in rows:
        result.append({
            "item_id": row["id"],
            "mother_id": row["mother_id"],
            "first_name": row["first_name"],
            "language": row["language"],
            "tier": row["tier"],
            "reason": row["reason"],
            "outcome": row["last_outcome"],
            "note": row["last_note"],
            "closed_at": row["closed_at"],
            "closed_by": row["closed_by"],
            "nurse_name": row["nurse_name"],
        })
    return result
