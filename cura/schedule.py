"""Check-in plans and the scheduler tick.

Plan (CLINICAL: to be confirmed with the clinical advisor):
- Welcome text at enrolment
- Days 3 and 7 after discharge: WHO danger-sign questions, then an open question
- Weeks 2, 4 and 6 after discharge: danger signs, the 5-question mood screen
  (PHQ-4 + PHQ-9 item 9), then an open question
- Months 2 to 12 after birth: the mood screen, then an open question
- Neutral wording (when it isn't safe to send sensitive questions by text):
  a short "reply 1 if OK, 2 for a call" at the same times, and the nurse screens by phone.

The tick, run every few minutes (or on demand in the demo), first triages any
reply left pending by a crash, then starts due check-ins
outside quiet hours, sends one reminder, then asks a nurse to call if there is
still no reply. Safety replies never wait for quiet hours; scheduled check-ins do.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from . import audit, clock, gateway, queue, templates
from .config import get_settings
from .db import transaction
from .queue import PHONE_SCREEN_REASON, escalate
from .tiers import RED, YELLOW, rank
from .triage import phq

NEUTRAL_PHONE_SCREENS = ("Week 2", "Week 6")   # neutral-mode check-ins that open a phone-screen item
MOOD_STEPS = [f"mood_{i}" for i in range(1, phq.ITEM_COUNT + 1)]
STEPS: dict[str, list[str]] = {
    "welcome": ["welcome"],
    # Round 7: Day 3 and Day 7 also ask the self-harm question (PHQ-9 item 9, mood_5).
    # CLINICAL: pending sign-off (round 7 audit).
    "danger_signs": ["danger_signs", "mood_5", "open_question"],
    "danger_mood": ["danger_signs", *MOOD_STEPS, "open_question"],
    "mood_monthly": [*MOOD_STEPS, "open_question"],
    "neutral": ["neutral_checkin"],
}


@dataclass(frozen=True)
class PlanItem:
    kind: str
    label: str
    due_date: date


def _add_months(d: date, months: int) -> date:
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError("unreachable")


def plan_items(discharge: date, birth: date, neutral: bool) -> list[PlanItem]:
    items = [
        PlanItem("danger_signs", "Day 3", discharge + timedelta(days=3)),
        PlanItem("danger_signs", "Day 7", discharge + timedelta(days=7)),
        PlanItem("danger_mood", "Week 2", discharge + timedelta(weeks=2)),
        PlanItem("danger_mood", "Week 4", discharge + timedelta(weeks=4)),
        PlanItem("danger_mood", "Week 6", discharge + timedelta(weeks=6)),
    ]
    items += [PlanItem("mood_monthly", f"Month {m}", _add_months(birth, m)) for m in range(2, 13)]
    if neutral:
        items = [PlanItem("neutral", i.label, i.due_date) for i in items]
    return items


def _due_at(d: date) -> datetime:
    settings = get_settings()
    local = datetime.combine(d, time(hour=settings.send_hour), tzinfo=clock.local_tz())
    return local


def build_plan(conn: sqlite3.Connection, mother: sqlite3.Row) -> int:
    """Create the welcome plus every future check-in. Past dates are skipped."""
    now = clock.now(conn)
    today = clock.to_local(now).date()
    discharge = date.fromisoformat(mother["discharge_date"])
    birth = date.fromisoformat(mother["baby_birth_date"])
    neutral = mother["safe_to_text"] == "neutral"
    created = 0
    with transaction(conn):
        conn.execute(
            "INSERT OR IGNORE INTO checkins (mother_id, kind, label, due_at) VALUES (?, 'welcome', 'Welcome', ?)",
            (mother["id"], clock.iso(now)),
        )
        skipped = 0
        for item in plan_items(discharge, birth, neutral):
            if item.due_date < today:
                skipped += 1
                continue
            cur = conn.execute(
                "INSERT OR IGNORE INTO checkins (mother_id, kind, label, due_at) VALUES (?, ?, ?, ?)",
                (mother["id"], item.kind, item.label, clock.iso(_due_at(item.due_date))),
            )
            created += cur.rowcount
        audit.record(conn, "system", "plan_built", mother["id"], created=created, skipped_past=skipped,
                     neutral=neutral)
    return created


def rebuild_future_plan(conn: sqlite3.Connection, mother: sqlite3.Row) -> int:
    with transaction(conn):
        conn.execute(
            "DELETE FROM checkins WHERE mother_id = ? AND status = 'scheduled' AND kind != 'welcome'",
            (mother["id"],),
        )
        if mother["safe_to_text"] == "neutral":
            # Switched to neutral mode mid-check-in: stop asking health questions at once.
            conn.execute("UPDATE checkins SET status = 'cancelled' WHERE mother_id = ? AND status = 'active' "
                         "AND kind NOT IN ('neutral', 'welcome')", (mother["id"],))
    return build_plan(conn, mother)


def in_quiet_hours(conn: sqlite3.Connection, mother: sqlite3.Row, when: datetime | None = None) -> bool:
    settings = get_settings()
    start = mother["quiet_start_hour"] if mother["quiet_start_hour"] is not None else settings.quiet_start_hour
    end = mother["quiet_end_hour"] if mother["quiet_end_hour"] is not None else settings.quiet_end_hour
    hour = clock.to_local(when or clock.now(conn)).hour
    if start == end:
        return False
    return (start <= hour or hour < end) if start > end else (start <= hour < end)


def step_prompt(checkin: sqlite3.Row, step: str, language: str, first_name: str) -> tuple[str, str]:
    """Return (template_key, body) for a step's question."""
    if step.startswith("mood_"):
        return "mood_item", phq.load_wording().prompt(int(step.split("_")[1]), language)
    key = {"welcome": "welcome", "danger_signs": "danger_signs", "open_question": "open_question",
           "neutral_checkin": "neutral_checkin"}[step]
    return key, templates.render(key, language, name=first_name, label=checkin["label"])


def send_step(conn: sqlite3.Connection, mother: sqlite3.Row, checkin: sqlite3.Row,
              prefix_key: str | None = None) -> int | None:
    """Ask the check-in's current question. Neutral wording is applied by gateway.send_text.

    If she was switched to neutral mode during a health check-in, the check-in is cancelled
    instead: no health question is ever sent to a neutral-mode phone.
    """
    if mother["safe_to_text"] == "neutral" and checkin["kind"] not in ("neutral", "welcome"):
        conn.execute("UPDATE checkins SET status = 'cancelled' WHERE id = ?", (checkin["id"],))
        audit.record(conn, "system", "checkin_cancelled_neutral_mode", mother["id"], "checkins", checkin["id"])
        return None
    steps = STEPS[checkin["kind"]]
    step = steps[checkin["current_step"]]
    first_mood = next((s for s in steps if s.startswith("mood_")), None)
    if step == first_mood and prefix_key is None:   # first time only, not on a re-ask
        # One question (Day 3 and Day 7: item 9 alone) or the full five.
        intro = "mood_intro" if step == "mood_1" else "mood_intro_one"
        gateway.send_template(conn, mother, intro, checkin["id"])
    key, body = step_prompt(checkin, step, mother["language"], mother["first_name"])
    message_id = gateway.send_text(conn, mother, body, key, checkin["id"], step, prefix_key=prefix_key)
    conn.execute("UPDATE checkins SET last_prompt_at = ? WHERE id = ?",
                 (clock.iso(clock.now(conn)), checkin["id"]))
    return message_id


def _start(conn: sqlite3.Connection, mother: sqlite3.Row, checkin: sqlite3.Row) -> None:
    now = clock.iso(clock.now(conn))
    conn.execute("UPDATE checkins SET status = 'active', started_at = ?, current_step = 0 WHERE id = ?",
                 (now, checkin["id"]))
    checkin = conn.execute("SELECT * FROM checkins WHERE id = ?", (checkin["id"],)).fetchone()
    audit.record(conn, "system", "checkin_started", mother["id"], "checkins", checkin["id"], label=checkin["label"])
    send_step(conn, mother, checkin)
    if checkin["kind"] == "neutral" and checkin["label"] in NEUTRAL_PHONE_SCREENS:
        # Neutral mode gets no mood screen by text, so a nurse gives it by phone.
        escalate(conn, mother["id"], YELLOW, PHONE_SCREEN_REASON)
    if checkin["kind"] == "welcome":  # nothing to answer
        conn.execute("UPDATE checkins SET status = 'completed', completed_at = ? WHERE id = ?", (now, checkin["id"]))


def _last_reply_concerning(conn: sqlite3.Connection, mother_id: str, since: datetime) -> bool:
    row = conn.execute(
        "SELECT final_tier FROM triage_results WHERE mother_id = ? AND created_at >= ? "
        "ORDER BY id DESC LIMIT 1", (mother_id, clock.iso(since))).fetchone()
    return bool(row) and rank(row["final_tier"]) >= rank(YELLOW)


def _handle_silence(conn: sqlite3.Connection, mother: sqlite3.Row, checkin: sqlite3.Row) -> None:
    clinical = get_settings().clinical
    now = clock.now(conn)
    last = clock.parse(checkin["last_prompt_at"] or checkin["started_at"])
    waited = now - last
    # Round 7: no reminder while she has an open red item from the last 24 hours, or one that turned red
    # during this check-in (a nurse is calling).
    red_open = queue.open_red_since(conn, mother["id"], min(now - timedelta(hours=24), last))
    if checkin["reminder_sent_at"] is None and red_open:
        if waited >= timedelta(hours=clinical.nurse_call_after_hours):
            conn.execute("UPDATE checkins SET status = 'expired', nurse_flagged_at = ? WHERE id = ?",
                         (clock.iso(now), checkin["id"]))
            escalate(conn, mother["id"], RED, f"No reply to {checkin['label']} check-in after a concerning reply")
            audit.record(conn, "system", "no_reply_flagged", mother["id"], "checkins", checkin["id"], tier=RED)
        return
    if checkin["reminder_sent_at"] is None and waited >= timedelta(hours=clinical.reminder_after_hours):
        if in_quiet_hours(conn, mother):
            return
        gateway.send_template(conn, mother, "reminder", checkin["id"])
        conn.execute("UPDATE checkins SET reminder_sent_at = ? WHERE id = ?", (clock.iso(now), checkin["id"]))
        audit.record(conn, "system", "reminder_sent", mother["id"], "checkins", checkin["id"])
    elif checkin["reminder_sent_at"] and waited >= timedelta(hours=clinical.nurse_call_after_hours):
        # Silence alone is yellow. It is red only if her last reply was already concerning.
        concerning = _last_reply_concerning(conn, mother["id"], now - timedelta(days=clinical.concerning_lookback_days))
        tier = RED if concerning else YELLOW
        reason = f"No reply to {checkin['label']} check-in" + (" after a concerning reply" if concerning else "")
        conn.execute("UPDATE checkins SET status = 'expired', nurse_flagged_at = ? WHERE id = ?",
                     (clock.iso(now), checkin["id"]))
        escalate(conn, mother["id"], tier, reason)
        audit.record(conn, "system", "no_reply_flagged", mother["id"], "checkins", checkin["id"], tier=tier)


def tick(conn: sqlite3.Connection, classifier=None) -> dict[str, int]:
    """Recover stuck replies, start due check-ins, send reminders, flag silence. Safe to run as often as you like."""
    from .conversation import sweep_pending  # avoid an import cycle

    stats = {"recovered": sweep_pending(conn, classifier),
             "started": 0, "held_quiet_hours": 0, "missed": 0, "silence_checked": 0}
    now = clock.now(conn)
    mothers = conn.execute("SELECT * FROM mothers WHERE status = 'active'").fetchall()
    for mother in mothers:
        with transaction(conn):
            active = conn.execute("SELECT * FROM checkins WHERE mother_id = ? AND status = 'active'",
                                  (mother["id"],)).fetchone()
            if active:
                stats["silence_checked"] += 1
                _handle_silence(conn, mother, active)
                continue
            due = conn.execute(
                "SELECT * FROM checkins WHERE mother_id = ? AND status = 'scheduled' AND due_at <= ? "
                "ORDER BY due_at", (mother["id"], clock.iso(now))).fetchall()
            welcome = [c for c in due if c["kind"] == "welcome"]
            if welcome:  # the welcome always goes first, at enrolment, even in quiet hours
                _start(conn, mother, welcome[0])
                stats["started"] += 1
                continue  # the next check-in starts on a later tick, so texts don't arrive in a burst
            for stale in due[:-1]:  # if several are overdue (e.g. after a pause), only the latest runs
                conn.execute("UPDATE checkins SET status = 'cancelled' WHERE id = ?", (stale["id"],))
                stats["missed"] += 1
            if not due:
                continue
            nxt = due[-1]
            if nxt["kind"] != "welcome" and in_quiet_hours(conn, mother):
                stats["held_quiet_hours"] += 1
                continue
            _start(conn, mother, nxt)
            stats["started"] += 1
    return stats


def advance_and_tick(conn: sqlite3.Connection, hours: float) -> list[dict[str, int]]:
    """Fast-forward the demo clock hour by hour, ticking as we go."""
    results = []
    steps = max(1, int(hours))
    for _ in range(steps):
        clock.advance(conn, hours=hours / steps)
        results.append(tick(conn))
    return results
