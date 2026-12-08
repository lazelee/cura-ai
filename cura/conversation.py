"""What happens when a mother texts us.

The aim is a calm, short conversation:
- one question at a time, answered with a number or in her own words;
- if she writes in her own words instead of a number, we read it (rules and AI)
  and only then gently re-ask the question;
- danger signs or self-harm get the fixed emergency or 9-8-8 message within
  seconds, and we stop asking questions;
- every check-in ends with a clear next step: thanks (numbers only), "a nurse will
  read your message today" (anything in her own words: a green one opens an FYI item),
  or "your nurse will call you". Outside the nurses' hours the wording names when
  they will read it (hours.py); nothing is ever held back.

How one inbound message is handled (so that nothing is lost if we crash):
1. gateway.receive stores it as 'pending', with the active check-in and step, and commits.
2. We read the active check-in and step (no transaction) and parse the reply.
   With no check-in open, a lone number (or an accepted word) may be a late answer
   to her last question, if it was sent within 7 days and nothing has answered it since.
3. Free text goes to the classifier (run_models) outside any transaction.
4. One transaction: re-read the check-in (if it moved on, the reply is read as
   free text sent at any time), write the triage result, audit entry, escalation
   and any safety message, and mark the message 'done'. A green message outside
   a check-in opens a green FYI item, so a nurse does read it.
5. A second transaction runs the conversation step (next question, or closing).
STOP, invalid-number reprompts and "0" to the open question are marked 'skipped'.
The scheduler tick sweeps 'pending' messages older than 5 minutes (steps 3-4 only).
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import timedelta

from . import audit, clock, gateway, queue
from .db import transaction
from .schedule import STEPS, send_step, step_prompt
from .tiers import ACTIONS, GREEN, IMMEDIATE_ORDER, RED, YELLOW, highest, immediate_messages
from .triage import phq
from .triage.normalize import normalize, parse_numbers, parse_single_option
from .triage.pipeline import ModelVerdict, Structured, TriageOutcome, baby_age_days, run_models, triage_message
from .triage.rules import apply_rules

# Fixed messages sent at once, never waiting for a nurse (tiers.IMMEDIATE_ORDER).
# A rule-caught one goes before the model runs, in its neutral wording; one the model adds follows
# when it has read the reply.
IMMEDIATE = {a: a for a in ACTIONS if a in IMMEDIATE_ORDER}

ANY_TIME_QUESTION = "(message sent any time)"
AFTER_STOP_QUESTION = "(message after STOP)"
SWEEP_AFTER = timedelta(minutes=5)
LATE_ANSWER_WITHIN = timedelta(days=7)

# Whole-reply words, ignoring punctuation.
_DANGER_NONE_WORDS = {normalize(w) for w in (
    "no", "none", "nothing", "non", "aucun", "rien", "ninguno", "nada", "没有", "無", "无", "لا")}
_OPEN_NONE_WORDS = {normalize(w) for w in (
    "0", "٠", "۰", "੦", "０", "no", "none", "nothing", "non", "rien", "nada", "没有", "无")}
_PUNCT = " .,!?;:¡¿。，！？、"


def _whole(body: str) -> str:
    return normalize(body).strip(_PUNCT)


def _is_late_step(step: str | None) -> bool:
    return bool(step) and (step in ("danger_signs", "neutral_checkin") or step.startswith("mood_"))


def _active_checkin(conn: sqlite3.Connection, mother_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM checkins WHERE mother_id = ? AND status = 'active' AND kind != 'welcome'",
                        (mother_id,)).fetchone()


def _current_step(checkin: sqlite3.Row | None) -> str | None:
    return STEPS[checkin["kind"]][checkin["current_step"]] if checkin else None


def _question_text(mother, checkin, step) -> str:
    """The English question, for the classifier's context (never shown to her)."""
    if checkin is None or step is None:
        return ANY_TIME_QUESTION
    return step_prompt(checkin, step, "en", mother["first_name"])[1]


def _set_status(conn: sqlite3.Connection, message_id: int, status: str) -> None:
    conn.execute("UPDATE messages SET triage_status = ? WHERE id = ?", (status, message_id))


# A temperature typed where we asked for numbers ("38.5", "101", "38°") is her own words, never the
# numbered answers 3 and 5. CLINICAL: the ranges are body temperatures in °C and °F.
_TEMP_DECIMAL = re.compile(r"\d{2,}[.,]\d")
_TEMP_DEGREE = re.compile(r"[\d一二三四五六七八九十点] ?(?:[°º˚℃℉度]|deg\b|degrees?\b|degres?\b|grados?\b|celsius\b|fahrenheit\b)"
                          r"|\d\d ?[cf](?![a-z])")
_INTEGER = re.compile(r"(?<![\d.,])\d+(?![\d]|[.,]\d)")


def _looks_like_temperature(body: str) -> bool:
    """A decimal with 2 or more digits before it, a degree marker, or a whole number of 35-42 or 95-108
    with a digit outside 1-6 ("38", "101"; not "36" or "14", which are numbered answers)."""
    text = normalize(body)
    if _TEMP_DECIMAL.search(text) or _TEMP_DEGREE.search(text):
        return True
    for m in _INTEGER.finditer(text):
        value = int(m.group(0))
        if (35 <= value <= 42 or 95 <= value <= 108) and set(m.group(0)) - set("123456"):
            return True
    return False


def _parse(step: str | None, body: str) -> tuple[Structured | None, bool]:
    """Returns (structured answer or None, looked_like_a_number)."""
    temperature = _looks_like_temperature(body)
    looks_numeric = not temperature and parse_numbers(body, range(0, 100)) is not None
    if step is None:
        return None, False
    if step == "danger_signs" and temperature:
        return None, False   # read by the rules and the model as her own words
    if step == "danger_signs":
        if _whole(body) in _DANGER_NONE_WORDS:
            return Structured(danger_codes=[]), True
        codes = parse_numbers(body, range(0, 7), lenient=True)
        if codes is not None:
            return Structured(danger_codes=[c for c in codes if c != 0]), True
    elif step.startswith("mood_"):
        item = int(step.split("_")[1])
        option = parse_single_option(body, range(1, 5))
        if option is None:
            option = phq.parse_word(item, body)   # "not at all", "several days", "a veces" at item 9
        if option is not None:
            return Structured(mood_item=item, mood_option=option), True
    elif step == "neutral_checkin":
        choice = parse_single_option(body, range(1, 3))
        if choice is not None:
            return Structured(neutral_choice=choice), True
    elif step == "open_question":
        if _whole(body) in _OPEN_NONE_WORDS:
            return Structured(nothing_else=True), True
        return None, False  # anything else here is her own words
    return None, looks_numeric


def _discreet(actions, needs) -> bool:
    """Safety at home: someone else may read her phone, so every reply is neutral."""
    return "nurse_call" in actions or "safety_at_home" in needs


def _closing_key(mother: sqlite3.Row, tier: str, actions: set[str], needs=frozenset()) -> str:
    if mother["safe_to_text"] == "neutral":
        return "neutral_ok" if tier == GREEN and "neutral_call" not in actions else "neutral_call"
    if _discreet(actions, needs):    # nothing alarming on her screen: "Thanks. Someone will call you."
        return "neutral_call"
    return {RED: "nurse_will_call", YELLOW: "ack_review", GREEN: "thanks"}[tier]


def _close_any_time(conn, mother, outcome: TriageOutcome, checkin_id: int | None) -> None:
    """The reply to a message outside a check-in (or a late answer), after any safety message."""
    actions = {outcome.safety_action} - {None}
    if outcome.safety_action not in IMMEDIATE:
        key = _closing_key(mother, outcome.final_tier, actions, outcome.needs)
        gateway.send_template(conn, mother, "ack_review" if key == "thanks" else key, checkin_id)
    elif _discreet(actions, outcome.needs):
        # The neutral safety message has no "your nurse will contact you": say it neutrally.
        gateway.send_template(conn, mother, "neutral_call", checkin_id)


def _checkin_summary(conn: sqlite3.Connection, checkin_id: int) -> tuple[str, set[str], set[str], bool]:
    """(highest tier, safety actions, needs, whether any reply was in her own words).

    Her own words are replies read by the classifier: free text at the open question, or words
    where a number was asked. Numbered answers and "0" are parsed by code (no model_name)."""
    rows = conn.execute(
        "SELECT t.final_tier, t.safety_action, t.needs, t.model_name FROM triage_results t "
        "JOIN messages m ON m.id = t.message_id WHERE m.checkin_id = ?", (checkin_id,)).fetchall()
    needs = {n for r in rows for n in json.loads(r["needs"] or "[]")}
    own_words = any(r["model_name"] is not None for r in rows)
    return (highest(*[r["final_tier"] for r in rows]), {r["safety_action"] for r in rows if r["safety_action"]},
            needs, own_words)


def _complete(conn, mother, checkin, ended_early: bool) -> None:
    conn.execute("UPDATE checkins SET status = 'completed', completed_at = ? WHERE id = ?",
                 (clock.iso(clock.now(conn)), checkin["id"]))
    audit.record(conn, "system", "checkin_completed", mother["id"], "checkins", checkin["id"], ended_early=ended_early)


def _finish(conn, mother, checkin, ended_early: bool) -> None:
    """Close the check-in. Round 7: if she wrote anything in her own words, a green check-in never
    ends with a bare "Thanks": she is told a nurse will read it, and a green FYI item makes that true."""
    _complete(conn, mother, checkin, ended_early)
    tier, actions, needs, own_words = _checkin_summary(conn, checkin["id"])
    key = _closing_key(mother, tier, actions, needs)
    if own_words and tier == GREEN:
        queue.open_fyi(conn, mother["id"], queue.FYI_CHECKIN_REASON)
        if key == "thanks":
            key = "ack_review"
    gateway.send_template(conn, mother, key, checkin["id"])


def _already_sent(conn, message_id: int | None, key: str) -> bool:
    """Was this safety message already sent for this reply (rules first, before the model ran)?"""
    if message_id is None:
        return False
    rows = conn.execute("SELECT details FROM audit_log WHERE action = 'safety_reply_sent' AND ref_table = 'messages' "
                        "AND ref_id = ?", (str(message_id),)).fetchall()
    return any(json.loads(r["details"]).get("kind") == key for r in rows)


def _send_safety(conn, mother, outcome: TriageOutcome, checkin_id: int | None, message_id: int | None = None,
                 keys: list[str] | None = None, neutral: bool | None = None) -> None:
    """The 911 message first, then 9-8-8 if crisis also applies to the same reply.

    Safety at home: the neutral variants, because someone else may read her phone. 9-8-8 is
    kept, because abuse and suicidal thoughts often occur together.
    A message already sent for this reply (rules first, before the model ran) is never sent twice.
    """
    if neutral is None:
        neutral = "safety_at_home" in outcome.needs
    for key in (outcome.immediate if keys is None else keys):
        if _already_sent(conn, message_id, key):
            continue
        template = f"{key}_neutral" if neutral else IMMEDIATE[key]
        gateway.send_template(conn, mother, template, checkin_id)
        audit.record(conn, "system", "safety_reply_sent", mother["id"], "messages" if message_id else None,
                     message_id, kind=key, template=template)


def _nurse_followup(conn, mother, outcome: TriageOutcome, checkin_id: int | None, message_id: int | None) -> None:
    """After a rule-caught neutral safety message, once the model has answered (or failed):
    "Thank you for telling us. Your nurse will contact you."

    The neutral text went out before the model ran, in case it found abuse, so it leaves out
    "nurse". Not sent if abuse was found (the reply closes with the neutral call message), if she
    is in neutral mode, or if the full crisis text, which already says it, went out for this reply.
    """
    if message_id is None:
        return
    sent = [json.loads(r["details"]) for r in conn.execute(
        "SELECT details FROM audit_log WHERE action = 'safety_reply_sent' AND ref_table = 'messages' AND ref_id = ?",
        (str(message_id),)).fetchall()]
    if not any(d.get("template", "").endswith("_neutral") for d in sent):
        return
    if any(d.get("template") in ("crisis", "third_party_crisis") for d in sent):
        return
    if conn.execute("SELECT 1 FROM audit_log WHERE action = 'nurse_followup_sent' AND ref_table = 'messages' "
                    "AND ref_id = ?", (str(message_id),)).fetchone():
        return   # already sent, before a crash
    current = conn.execute("SELECT * FROM mothers WHERE id = ?", (mother["id"],)).fetchone()
    if current["safe_to_text"] == "neutral" or _discreet(set(outcome.actions) | {outcome.safety_action}, outcome.needs):
        return
    gateway.send_template(conn, current, "nurse_followup", checkin_id)
    audit.record(conn, "system", "nurse_followup_sent", mother["id"], "messages", message_id)


def _send_rules_first(conn, mother, message_id: int, body: str, checkin_id: int | None) -> None:
    """Rule-caught emergencies and crises go out at once, before the (slow) model runs.

    Always the neutral variant: the model may yet find abuse in the same message, and the
    neutral text keeps every 911, 9-8-8 and 811 instruction while leaving out "nurse" and
    "baby". The same message is not sent again after the model answers. If the model finds
    abuse, the reply closes with the neutral call message; otherwise "Your nurse will contact
    you" follows (_nurse_followup). If the model adds a stricter or extra message, that one is
    sent afterwards.
    """
    rule = apply_rules(body, baby_age_days(conn, mother))
    keys = immediate_messages(rule.actions)
    if keys:
        with transaction(conn):
            _send_safety(conn, mother, TriageOutcome(RED, keys[0], needs=rule.needs), checkin_id, message_id,
                         keys=keys, neutral=True)


def _late_question(conn: sqlite3.Connection, mother_id: str, before_id: int) -> tuple[sqlite3.Row, str] | None:
    """Her last question, if a lone number now could still be answering it.

    It must be the most recent outbound message with a step, sent within 7 days,
    for a step that takes a numbered answer, with nothing handled against it since.
    """
    row = conn.execute("SELECT * FROM messages WHERE mother_id = ? AND direction = 'out' AND step_key IS NOT NULL "
                       "AND id < ? ORDER BY id DESC LIMIT 1", (mother_id, before_id)).fetchone()
    if row is None or row["checkin_id"] is None or not _is_late_step(row["step_key"]):
        return None
    if clock.now(conn) - clock.parse(row["created_at"]) > LATE_ANSWER_WITHIN:
        return None
    answered = conn.execute(
        "SELECT 1 FROM messages WHERE mother_id = ? AND direction = 'in' AND id > ? AND id < ? AND checkin_id = ? "
        "AND step_key = ? AND triage_status IN ('done', 'skipped')",
        (mother_id, row["id"], before_id, row["checkin_id"], row["step_key"])).fetchone()
    if answered:
        return None
    checkin = conn.execute("SELECT * FROM checkins WHERE id = ?", (row["checkin_id"],)).fetchone()
    return checkin, row["step_key"]


def _late_answer(conn, mother, message_id: int, body: str) -> tuple[sqlite3.Row, str, Structured] | None:
    late = _late_question(conn, mother["id"], message_id)
    if late is None:
        return None
    checkin, step = late
    structured, _ = _parse(step, body)
    if structured is None or structured.nothing_else:
        return None
    return checkin, step, structured


def _fyi_if_green(conn, mother, outcome: TriageOutcome) -> None:
    """Outside a check-in we tell her a nurse will read her message, so a green one opens an FYI item."""
    if outcome.final_tier == GREEN:
        queue.open_fyi(conn, mother["id"])


def _handle_late(conn, mother, message_id: int, body: str, checkin, step: str,
                 structured: Structured, audit_action: str = "late_answer") -> TriageOutcome:
    """A late numbered answer: triaged against her last question. The check-in stays closed."""
    with transaction(conn):
        conn.execute("UPDATE messages SET checkin_id = ?, step_key = ? WHERE id = ?", (checkin["id"], step, message_id))
        outcome = triage_message(conn, mother, message_id, body, question=_question_text(mother, checkin, step),
                                 checkin_id=checkin["id"], structured=structured)
        audit.record(conn, "system", audit_action, mother["id"], "checkins", checkin["id"], step=step)
        _fyi_if_green(conn, mother, outcome)
        if outcome.safety_action in IMMEDIATE:
            _send_safety(conn, mother, outcome, checkin["id"], message_id)
        _set_status(conn, message_id, "done")
    with transaction(conn):
        _close_any_time(conn, mother, outcome, checkin["id"])
    return outcome


class _CheckinMoved(Exception):
    """The check-in moved on while a numbered answer was being read: re-read it as free text."""


def _triage_step(conn, mother, message_id: int, body: str, checkin, step, structured,
                 verdict: ModelVerdict | None) -> tuple[TriageOutcome, sqlite3.Row | None]:
    """Step 4: one transaction for the triage row, audit, escalation and safety message."""
    with transaction(conn):
        if checkin is not None:
            current = _active_checkin(conn, mother["id"])
            if current is None or current["id"] != checkin["id"] or current["current_step"] != checkin["current_step"]:
                if verdict is None:
                    raise _CheckinMoved()
                checkin, step, structured = None, None, None   # read as a message sent any time
        conn.execute("UPDATE messages SET checkin_id = ?, step_key = ? WHERE id = ?",
                     (checkin["id"] if checkin else None, step, message_id))
        outcome = triage_message(conn, mother, message_id, body,
                                 question=_question_text(mother, checkin, step),
                                 checkin_id=checkin["id"] if checkin else None,
                                 structured=structured, verdict=verdict)
        if checkin is None:
            _fyi_if_green(conn, mother, outcome)
        if outcome.safety_action in IMMEDIATE:
            _send_safety(conn, mother, outcome, checkin["id"] if checkin else None, message_id)
        _nurse_followup(conn, mother, outcome, checkin["id"] if checkin else None, message_id)
        _set_status(conn, message_id, "done")
    return outcome, checkin


def _only_review(outcome: TriageOutcome) -> bool:
    """Green, or yellow with "review" as the only action: no safety message of any kind."""
    actions = set(outcome.actions) | {outcome.safety_action}
    return outcome.final_tier in (GREEN, YELLOW) and actions <= {None, "review"}


def _conversation_step(conn, mother, checkin, step, structured, outcome: TriageOutcome, body: str = "",
                       message_id: int | None = None) -> None:
    """Step 5: what she hears next. A crash here never loses the triage or safety message."""
    with transaction(conn):
        if structured is None and _only_review(outcome) and gateway.is_stop_request(body):
            # "Please stop texting me": checked only after triage found no safety concern. Models read
            # such a request as yellow (a reply to read), so yellow with only "review" counts too.
            checkin_id = checkin["id"] if checkin else None
            if outcome.final_tier == YELLOW and set(outcome.needs) - {"other"}:
                # "Please stop texting me, I feel hopeless": a real worry is in the queue, so say so.
                gateway.send_template(conn, mother, "ack_review", checkin_id)
            gateway.send_template(conn, mother, "stop_confirm", checkin_id)
            audit.record(conn, "system", "stop_request_seen", mother["id"])
            if checkin is not None:
                # No reminder and no more questions for this check-in.
                conn.execute("UPDATE checkins SET status = 'cancelled' WHERE id = ? AND status = 'active'",
                             (checkin["id"],))
                audit.record(conn, "system", "checkin_cancelled_stop_request", mother["id"], "checkins",
                             checkin["id"])
            if message_id is not None:
                _set_status(conn, message_id, "skipped")
            return
        if checkin is None:
            _close_any_time(conn, mother, outcome, None)
            return
        current = conn.execute("SELECT * FROM checkins WHERE id = ?", (checkin["id"],)).fetchone()
        if current["status"] != "active" or current["current_step"] != checkin["current_step"]:
            return  # something else moved the check-in on; don't ask twice
        if outcome.safety_action in IMMEDIATE:
            _complete(conn, mother, current, ended_early=True)
            if _discreet({outcome.safety_action}, outcome.needs):
                gateway.send_template(conn, mother, "neutral_call", current["id"])
            return
        if structured is None and step != "open_question":
            # She wrote in her own words where we asked for a number.
            if outcome.final_tier == RED and step == "danger_signs" and outcome.danger_floor_only:
                # The model heard a danger sign but did not call it red: her nurse will call, and the
                # numbered list is asked again. A number then sends the full emergency message.
                gateway.send_template(conn, mother, "nurse_will_call", current["id"])
                send_step(conn, mother, current)
            elif outcome.final_tier == RED:
                _finish(conn, mother, current, ended_early=True)
            else:
                # Round 7: her words get the same reply as words sent any time ("A nurse will read your
                # message today", with 811 and 911), and a green FYI item makes it true; then the
                # question is asked again. Neutral mode has no such promise to keep.
                if mother["safe_to_text"] != "neutral":
                    if outcome.final_tier == GREEN:
                        queue.open_fyi(conn, mother["id"], queue.FYI_CHECKIN_REASON)
                    gateway.send_template(conn, mother, "ack_review", current["id"])
                send_step(conn, mother, current, prefix_key="reprompt_after_text")
            return
        # An answer to this question: move to the next one, or finish.
        next_step = current["current_step"] + 1
        if next_step >= len(STEPS[current["kind"]]):
            _finish(conn, mother, current, ended_early=False)
        else:
            conn.execute("UPDATE checkins SET current_step = ? WHERE id = ?", (next_step, current["id"]))
            send_step(conn, mother, conn.execute("SELECT * FROM checkins WHERE id = ?", (current["id"],)).fetchone())


def handle_inbound(conn: sqlite3.Connection, mother: sqlite3.Row, message_id: int, body: str,
                   classifier=None) -> TriageOutcome | None:
    mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (mother["id"],)).fetchone()
    if gateway.is_stop(body):
        with transaction(conn):
            if mother["status"] != "stopped":   # one confirmation, however many times she sends STOP
                gateway.stop(conn, mother)
            _set_status(conn, message_id, "skipped")
        return None
    language = mother["language"]

    if mother["status"] == "stopped":
        # She opted out but wrote anyway: read it so nothing urgent is missed, but only
        # reply if it is an emergency or crisis. Otherwise her nurse follows up.
        _send_rules_first(conn, mother, message_id, body, None)
        verdict = run_models(body, AFTER_STOP_QUESTION, language, classifier)
        with transaction(conn):
            outcome = triage_message(conn, mother, message_id, body, question=AFTER_STOP_QUESTION, verdict=verdict)
            _fyi_if_green(conn, mother, outcome)
            if outcome.safety_action in IMMEDIATE:
                _send_safety(conn, mother, outcome, None, message_id)
            _nurse_followup(conn, mother, outcome, None, message_id)
            _set_status(conn, message_id, "done")
        return outcome

    # Step 2: read the check-in and step, then parse. No transaction yet.
    checkin = _active_checkin(conn, mother["id"])
    step = _current_step(checkin)
    structured, looked_numeric = _parse(step, body)

    if checkin is None:
        late = _late_answer(conn, mother, message_id, body)
        if late is not None:
            return _handle_late(conn, mother, message_id, body, *late)

    if checkin is not None and structured is None and looked_numeric:
        # A number that isn't one of the choices: just ask again, kindly.
        with transaction(conn):
            audit.record(conn, "system", "answer_not_understood", mother["id"], "checkins", checkin["id"], step=step)
            send_step(conn, mother, checkin, prefix_key="reprompt")
            _set_status(conn, message_id, "skipped")
        return None

    if structured is not None and structured.nothing_else:
        with transaction(conn):
            _set_status(conn, message_id, "skipped")
        outcome = TriageOutcome(GREEN, None)
        _conversation_step(conn, mother, checkin, step, structured, outcome)
        return outcome

    # Step 3: the classifier, outside any transaction (a local model can take seconds).
    verdict = None
    if structured is None:
        _send_rules_first(conn, mother, message_id, body, checkin["id"] if checkin else None)
        verdict = run_models(body, _question_text(mother, checkin, step), language, classifier)

    # Step 4.
    try:
        outcome, checkin = _triage_step(conn, mother, message_id, body, checkin, step, structured, verdict)
    except _CheckinMoved:
        # A numbered answer, but the check-in moved on before we stored it: read it against the
        # question it answered (stored with the message), as the sweep does. A "1" stays a danger sign.
        return _handle_late(conn, mother, message_id, body, checkin, step, structured,
                            audit_action="answer_after_checkin_moved")
    if checkin is None:
        step, structured = None, None

    # Step 5.
    _conversation_step(conn, mother, checkin, step, structured, outcome, body, message_id)
    return outcome


def recover_pending(conn: sqlite3.Connection, message: sqlite3.Row, classifier=None) -> TriageOutcome | None:
    """Triage a message that was stored but never triaged (steps 3-4 only, never step 5)."""
    mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (message["mother_id"],)).fetchone()
    body, step = message["body"], message["step_key"]
    if gateway.is_stop(body):
        with transaction(conn):
            if mother["status"] != "stopped":
                gateway.stop(conn, mother)
            _set_status(conn, message["id"], "skipped")
        return None
    checkin_id = message["checkin_id"]
    outside = checkin_id is None
    if step is None and mother["status"] != "stopped":
        late = _late_answer(conn, mother, message["id"], body)
        if late is not None:   # a late numbered answer, read against her last question
            checkin_id, step = late[0]["id"], late[1]
            with transaction(conn):
                conn.execute("UPDATE messages SET checkin_id = ?, step_key = ? WHERE id = ?",
                             (checkin_id, step, message["id"]))
    structured, looked_numeric = _parse(step, body)
    if (structured is not None and structured.nothing_else) or (structured is None and looked_numeric):
        with transaction(conn):
            _set_status(conn, message["id"], "skipped")
        return None
    checkin = (conn.execute("SELECT * FROM checkins WHERE id = ?", (checkin_id,)).fetchone()
               if checkin_id else None)
    question = _question_text(mother, checkin, step) if mother["status"] != "stopped" else AFTER_STOP_QUESTION
    verdict = None
    if structured is None:
        _send_rules_first(conn, mother, message["id"], body, checkin_id)   # not twice if sent before the crash
        verdict = run_models(body, question, mother["language"], classifier)
    with transaction(conn):
        outcome = triage_message(conn, mother, message["id"], body, question=question,
                                 checkin_id=checkin_id, structured=structured, verdict=verdict)
        if outside:
            _fyi_if_green(conn, mother, outcome)
        if outcome.safety_action in IMMEDIATE:
            _send_safety(conn, mother, outcome, checkin_id, message["id"])
        _nurse_followup(conn, mother, outcome, checkin_id, message["id"])
        _set_status(conn, message["id"], "done")
        audit.record(conn, "system", "triage_recovered", mother["id"], "messages", message["id"],
                     final_tier=outcome.final_tier, safety_action=outcome.safety_action)
    return outcome


def sweep_pending(conn: sqlite3.Connection, classifier=None) -> int:
    """Recover inbound messages left 'pending' for more than 5 minutes. Run by the scheduler tick."""
    cutoff = clock.iso(clock.now(conn) - SWEEP_AFTER)
    rows = conn.execute("SELECT * FROM messages WHERE direction = 'in' AND triage_status = 'pending' "
                        "AND created_at <= ? ORDER BY id", (cutoff,)).fetchall()
    for row in rows:
        try:
            recover_pending(conn, row, classifier)
        except Exception as exc:   # one bad message must never stop the scheduler for everyone
            _recovery_failed(conn, row, exc)
    return len(rows)


FAILED_REASON = "A message could not be read automatically: please read it"


def _recovery_failed(conn: sqlite3.Connection, message: sqlite3.Row, exc: Exception) -> None:
    """Mark it failed (so it isn't retried on every tick) and put it in front of a nurse."""
    if conn.in_transaction:
        conn.execute("ROLLBACK")
    with transaction(conn):
        _set_status(conn, message["id"], "failed")
        audit.record(conn, "system", "triage_failed", message["mother_id"], "messages", message["id"],
                     error=type(exc).__name__)
        queue.escalate(conn, message["mother_id"], YELLOW, FAILED_REASON)
