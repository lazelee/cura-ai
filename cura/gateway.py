"""Simulated text-message gateway.

In the prototype, messages are written to the database and shown in the demo
inbox. In the pilot this module is replaced by a Canadian SMS provider (with a
second provider on standby); nothing else in the pipeline changes.

Rules this module enforces:
- outbound messages are always approved templates (never AI-written);
- a mother in neutral mode (her phone isn't safe for health texts) only ever gets
  neutral templates, including neutral versions of every safety message;
- STOP, in any pilot language, ends check-ins at once;
- logs and the audit trail record references, never message content.
"""

from __future__ import annotations

import re
import sqlite3

from . import audit, clock, templates
from .db import transaction
from .triage.normalize import normalize

STOP_WORDS = {normalize(w) for w in (
    "stop", "unsubscribe", "ਬੰਦ", "ਬੰਦ ਕਰੋ", "停止", "退订", "توقف", "إيقاف", "الغاء",
    "arrêt", "arrêter", "alto", "parar", "baja")}


def is_stop(body: str) -> bool:
    return normalize(body).strip(" .!") in STOP_WORDS


# An explicit request to stop, inside a sentence. Matched on normalized text (accents folded,
# Traditional Chinese mapped to Simplified). A bare "stop", "arrête", "para" or "停止" never matches:
# "I can't stop bleeding" and "宝宝停止呼吸了" are emergencies, not opt-outs.
_STOP_REQUESTS = re.compile("|".join([
    r"\bstop texting me\b", r"\bstop texting\b", r"\bstop messaging me\b",
    r"\bstop sending (?:me )?(?:texts|messages)\b", r"\bdon'?t text me\b", r"\bunsubscribe me\b",
    r"\barretez (?:de m'envoyer (?:des )?|les )(?:messages|textos)\b", r"\bne m'ecrivez plus\b",
    r"\bdejen de (?:enviarme|mandarme) (?:mensajes|textos)\b", r"\bno me (?:escriban|manden) mas\b",
    r"不要再发(?:短信|信息)", r"别再发(?:短信|信息)了", r"取消短信",
]))


def is_stop_request(body: str) -> bool:
    return bool(_STOP_REQUESTS.search(normalize(body)))


def _store(conn: sqlite3.Connection, mother_id: str, direction: str, body: str, language: str,
           status: str, checkin_id: int | None = None, template_key: str | None = None,
           step_key: str | None = None, triage_status: str | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO messages (mother_id, checkin_id, direction, template_key, step_key, body, language, status, "
        "triage_status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (mother_id, checkin_id, direction, template_key, step_key, body, language, status, triage_status,
         clock.iso(clock.now(conn))),
    )
    return int(cur.lastrowid)


# Neutral mode. These are the only templates a neutral mother can receive.
NEUTRAL_ALLOWED = frozenset({
    "welcome_neutral", "neutral_checkin", "neutral_ok", "neutral_call", "reminder", "reprompt", "stop_confirm",
    "stopped_neutral", "emergency_neutral", "crisis_neutral", "baby_emergency_neutral",
})
NEUTRAL_MAP = {
    "welcome": "welcome_neutral", "stopped": "stopped_neutral",
    "emergency": "emergency_neutral", "crisis": "crisis_neutral", "baby_emergency": "baby_emergency_neutral",
    "nurse_will_call": "neutral_call", "ack_review": "neutral_ok", "thanks": "neutral_ok",
    "reprompt_after_text": "reprompt",
}


class NeutralModeError(ValueError):
    """A non-neutral template was about to reach a mother in neutral mode."""


def _neutral_key(key: str) -> str:
    mapped = NEUTRAL_MAP.get(key, key)
    if mapped not in NEUTRAL_ALLOWED:
        raise NeutralModeError(f"template {key!r} must never be sent in neutral mode")
    return mapped


def send_text(conn: sqlite3.Connection, mother: sqlite3.Row, body: str, template_key: str,
              checkin_id: int | None = None, step_key: str | None = None, prefix_key: str | None = None) -> int:
    """Send approved text. Every outbound message goes through here.

    `body` is pre-rendered (questions, or screen items whose wording comes from the
    official file). `prefix_key` is a template shown before it ("Sorry, we didn't
    understand"). For a neutral mother, keys are mapped to neutral versions and
    anything else is refused.
    """
    language = mother["language"]
    if mother["safe_to_text"] == "neutral":
        neutral = _neutral_key(template_key)
        if neutral != template_key:
            body, template_key = templates.render(neutral, language, name=mother["first_name"]), neutral
        if prefix_key:
            prefix_key = _neutral_key(prefix_key)
    if prefix_key:
        body = templates.render(prefix_key, language) + "\n\n" + body
    with transaction(conn):
        message_id = _store(conn, mother["id"], "out", body, mother["language"], "sent",
                            checkin_id, template_key, step_key)
        audit.record(conn, "system", "message_sent", mother["id"], "messages", message_id,
                     template=template_key, step=step_key)
    return message_id


def send_template(conn: sqlite3.Connection, mother: sqlite3.Row, key: str, checkin_id: int | None = None,
                  step_key: str | None = None, **fields: str) -> int:
    body = templates.render(key, mother["language"], name=mother["first_name"], **fields)
    return send_text(conn, mother, body, key, checkin_id, step_key)


def find_mother_by_phone(conn: sqlite3.Connection, phone: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM mothers WHERE phone = ?", (phone,)).fetchone()


def receive(conn: sqlite3.Connection, phone: str, body: str, classifier=None) -> int | None:
    """Store an inbound text, commit, then hand it to the conversation handler. Returns the message id.

    The message is committed as 'pending' first, with the check-in and step it
    answers, so a crash later never loses it: the scheduler tick sweeps it up.
    """
    from .conversation import handle_inbound  # avoid an import cycle
    from .schedule import STEPS

    mother = find_mother_by_phone(conn, phone)
    if mother is None:
        audit.record(conn, "system", "unknown_sender")  # no number, no content
        return None
    with transaction(conn):
        checkin = conn.execute("SELECT * FROM checkins WHERE mother_id = ? AND status = 'active' "
                               "AND kind != 'welcome'", (mother["id"],)).fetchone()
        step = STEPS[checkin["kind"]][checkin["current_step"]] if checkin else None
        message_id = _store(conn, mother["id"], "in", body, mother["language"], "received",
                            checkin["id"] if checkin else None, step_key=step, triage_status="pending")
        audit.record(conn, "system", "message_received", mother["id"], "messages", message_id)
    handle_inbound(conn, mother, message_id, body, classifier=classifier)
    return message_id


def stop(conn: sqlite3.Connection, mother: sqlite3.Row, actor: str = "mother") -> None:
    with transaction(conn):
        now = clock.iso(clock.now(conn))
        conn.execute("UPDATE mothers SET status = 'stopped', updated_at = ? WHERE id = ?", (now, mother["id"]))
        conn.execute(
            "UPDATE checkins SET status = 'cancelled' WHERE mother_id = ? AND status IN ('scheduled', 'active')",
            (mother["id"],),
        )
        audit.record(conn, actor, "opted_out", mother["id"])
        send_template(conn, mother, "stopped")
