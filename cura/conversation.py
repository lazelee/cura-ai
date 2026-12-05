"""What happens when a mother texts us.

The aim is a calm, short conversation:
- one question at a time, answered with a number or in her own words;
- if she writes in her own words instead of a number, we read it (rules, then AI)
  and only then gently re-ask the question;
- danger signs or self-harm get the fixed emergency or 9-8-8 message within
  seconds, and we stop asking questions;
- every check-in ends with a clear next step: thanks, "your nurse will read
  this", or "your nurse will call you".
"""

from __future__ import annotations

import sqlite3

from . import audit, clock, gateway, templates
from .db import transaction
from .schedule import STEPS, send_step, step_prompt
from .tiers import GREEN, RED, YELLOW, highest
from .triage.normalize import parse_numbers, parse_single_option
from .triage.pipeline import Structured, TriageOutcome, triage_message

IMMEDIATE = {"crisis": "crisis", "emergency": "emergency"}


def _active_checkin(conn: sqlite3.Connection, mother_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM checkins WHERE mother_id = ? AND status = 'active' AND kind != 'welcome'",
                        (mother_id,)).fetchone()


def _question_text(conn, mother, checkin, step) -> str:
    """The English question, for the classifier's context (never shown to her)."""
    return step_prompt(checkin, step, "en", mother["first_name"])[1]


def _parse(step: str, body: str) -> tuple[Structured | None, bool]:
    """Returns (structured answer or None, looked_like_a_number)."""
    looks_numeric = parse_numbers(body, range(0, 100)) is not None
    if step == "danger_signs":
        codes = parse_numbers(body, range(0, 7))
        if codes is not None:
            return Structured(danger_codes=[c for c in codes if c != 0]), True
    elif step.startswith("epds_"):
        option = parse_single_option(body, range(1, 5))
        if option is not None:
            return Structured(epds_item=int(step.split("_")[1]), epds_option=option), True
    elif step == "neutral_checkin":
        choice = parse_single_option(body, range(1, 3))
        if choice is not None:
            return Structured(neutral_choice=choice), True
    elif step == "open_question":
        if body.strip().casefold() in {"0", "no", "none", "nothing", "٠", "۰", "੦", "０"}:
            return Structured(nothing_else=True), True
        return None, False  # anything else here is her own words
    return None, looks_numeric


def _closing_key(mother: sqlite3.Row, tier: str, actions: set[str]) -> str:
    if mother["safe_to_text"] == "neutral":
        return "neutral_ok" if tier == GREEN and "neutral_call" not in actions else "neutral_call"
    if "nurse_call" in actions:      # safety at home: nothing alarming on her screen
        return "ack_review"
    return {RED: "nurse_will_call", YELLOW: "ack_review", GREEN: "thanks"}[tier]


def _checkin_summary(conn: sqlite3.Connection, checkin_id: int) -> tuple[str, set[str]]:
    rows = conn.execute(
        "SELECT t.final_tier, t.safety_action FROM triage_results t JOIN messages m ON m.id = t.message_id "
        "WHERE m.checkin_id = ?", (checkin_id,)).fetchall()
    return highest(*[r["final_tier"] for r in rows]), {r["safety_action"] for r in rows if r["safety_action"]}


def _finish(conn, mother, checkin, ended_early: bool, reply_key: str | None = None) -> None:
    now = clock.iso(clock.now(conn))
    conn.execute("UPDATE checkins SET status = 'completed', completed_at = ? WHERE id = ?", (now, checkin["id"]))
    audit.record(conn, "system", "checkin_completed", mother["id"], "checkins", checkin["id"], ended_early=ended_early)
    if reply_key is None:
        tier, actions = _checkin_summary(conn, checkin["id"])
        reply_key = _closing_key(mother, tier, actions)
    gateway.send_template(conn, mother, reply_key, checkin["id"])


def _send_safety(conn, mother, outcome: TriageOutcome, checkin_id: int | None) -> None:
    gateway.send_template(conn, mother, IMMEDIATE[outcome.safety_action], checkin_id)
    audit.record(conn, "system", "safety_reply_sent", mother["id"], kind=outcome.safety_action)


def handle_inbound(conn: sqlite3.Connection, mother: sqlite3.Row, message_id: int, body: str) -> TriageOutcome | None:
    if gateway.is_stop(body):
        gateway.stop(conn, mother)
        return None
    if mother["status"] == "stopped":
        # She opted out but wrote anyway: read it so nothing urgent is missed, but only
        # reply if it is an emergency or crisis. Otherwise her nurse follows up.
        with transaction(conn):
            outcome = triage_message(conn, mother, message_id, body, question="(message after STOP)")
            if outcome.safety_action in IMMEDIATE:
                _send_safety(conn, mother, outcome, None)
        return outcome

    with transaction(conn):
        checkin = _active_checkin(conn, mother["id"])
        conn.execute("UPDATE messages SET checkin_id = ? WHERE id = ?",
                     (checkin["id"] if checkin else None, message_id))

        if checkin is None:
            outcome = triage_message(conn, mother, message_id, body, question="(message sent any time)")
            if outcome.safety_action in IMMEDIATE:
                _send_safety(conn, mother, outcome, None)
            else:
                key = _closing_key(mother, outcome.final_tier, {outcome.safety_action} - {None})
                gateway.send_template(conn, mother, "ack_review" if key == "thanks" else key)
            return outcome

        steps = STEPS[checkin["kind"]]
        step = steps[checkin["current_step"]]
        conn.execute("UPDATE messages SET step_key = ? WHERE id = ?", (step, message_id))
        structured, looked_numeric = _parse(step, body)

        if structured is None and looked_numeric:
            # A number that isn't one of the choices: just ask again, kindly.
            audit.record(conn, "system", "answer_not_understood", mother["id"], "checkins", checkin["id"], step=step)
            send_step(conn, mother, checkin, prefix=templates.render("reprompt", mother["language"]))
            return None

        if structured is not None and structured.nothing_else:
            outcome = TriageOutcome(GREEN, None)
        else:
            outcome = triage_message(conn, mother, message_id, body,
                                     question=_question_text(conn, mother, checkin, step),
                                     checkin_id=checkin["id"], structured=structured)

        if outcome.safety_action in IMMEDIATE:
            _send_safety(conn, mother, outcome, checkin["id"])
            conn.execute("UPDATE checkins SET status = 'completed', completed_at = ? WHERE id = ?",
                         (clock.iso(clock.now(conn)), checkin["id"]))
            audit.record(conn, "system", "checkin_completed", mother["id"], "checkins", checkin["id"],
                         ended_early=True)
            return outcome

        if structured is None and step != "open_question":
            # She wrote in her own words where we asked for a number.
            if outcome.final_tier == RED:
                _finish(conn, mother, checkin, ended_early=True)
            else:
                send_step(conn, mother, checkin,
                          prefix=templates.render("reprompt_after_text", mother["language"]))
            return outcome

        # An answer to this question: move to the next one, or finish.
        next_step = checkin["current_step"] + 1
        if next_step >= len(steps):
            _finish(conn, mother, checkin, ended_early=False)
        else:
            conn.execute("UPDATE checkins SET current_step = ? WHERE id = ?", (next_step, checkin["id"]))
            checkin = conn.execute("SELECT * FROM checkins WHERE id = ?", (checkin["id"],)).fetchone()
            send_step(conn, mother, checkin)
        return outcome
