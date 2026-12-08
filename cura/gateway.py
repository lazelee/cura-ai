"""Simulated text-message gateway.

In the prototype, messages are written to the database and shown in the demo
inbox. In the pilot this module is replaced by a Canadian SMS provider (with a
second provider on standby); nothing else in the pipeline changes.

Rules this module enforces:
- outbound messages are always approved templates (never AI-written);
- a mother in neutral mode (her phone isn't safe for health texts) only ever gets
  neutral templates, including neutral versions of every safety message;
- STOP, in any pilot language, ends check-ins at once;
- texts from numbers not in the registry are read by rules only and kept in
  unmatched_messages: emergencies and crises get the neutral safety message,
  anything else one short reply a day that names no program;
- logs and the audit trail record references, never message content.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from datetime import date, timedelta

from . import audit, clock, hours, templates
from .db import transaction
from .triage.normalize import normalize

STOP_WORDS = {normalize(w) for w in (
    "stop", "end", "cancel", "quit", "unsubscribe", "ਬੰਦ", "ਬੰਦ ਕਰੋ", "停止", "退订", "退订短信",
    "توقف", "إيقاف", "الغاء", "arrêt", "arrêter", "arrêtez", "alto", "parar", "baja")}


def _without_marks(text: str) -> str:
    """Punctuation, symbols and emoji removed ("STOP 🙏", "Stop?"), spaces collapsed.

    Letters and their combining marks are kept, so Punjabi and Arabic words survive."""
    kept = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat[0] in "PS" or cat == "Cf" or "\ufe00" <= ch <= "\ufe0f":   # Cf: zero-width joiners
            kept.append(" ")
        else:
            kept.append(ch)
    return " ".join("".join(kept).split())


# Courtesy words around a stop word: "STOP please", "ARRET merci", "退订，谢谢", "please stop".
_COURTESY = sorted({_without_marks(normalize(w)) for w in (
    "please", "pls", "plz", "thanks", "thank you", "thanks so much", "thank you so much", "thx", "ty",
    "merci", "merci beaucoup", "svp", "s'il vous plaît", "s'il vous plait",
    "por favor", "gracias", "muchas gracias", "谢谢", "謝謝", "多谢", "请")}, key=len, reverse=True)


def _is_cjk_word(word: str) -> bool:
    return all("\u3400" <= ch <= "\u9fff" for ch in word)


def _without_courtesy(text: str) -> str:
    """Courtesy words removed from both ends, as many as there are. Nothing else is removed:
    "stop please I'm scared" keeps its last words and is not a plain stop."""
    changed = True
    while changed and text:
        changed = False
        for w in _COURTESY:
            joined = "" if _is_cjk_word(w) else " "
            if text.endswith(joined + w) and len(text) > len(w):
                text, changed = text[:-len(w)].rstrip(), True
            elif text.startswith(w + joined) and len(text) > len(w):
                text, changed = text[len(w):].lstrip(), True
    return text


def is_stop(body: str) -> bool:
    """The whole message is a stop word, once punctuation, emoji and courtesy words are set aside."""
    text = _without_marks(normalize(body))
    return text in STOP_WORDS or _without_courtesy(text) in STOP_WORDS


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
    "baby_ed_neutral", "baby_today_neutral", "crisis_now_neutral", "third_party_crisis_neutral",
})
NEUTRAL_MAP = {
    "welcome": "welcome_neutral", "stopped": "stopped_neutral",
    "emergency": "emergency_neutral", "crisis": "crisis_neutral", "baby_emergency": "baby_emergency_neutral",
    "baby_ed": "baby_ed_neutral", "baby_today": "baby_today_neutral",
    "crisis_now": "crisis_now_neutral", "third_party_crisis": "third_party_crisis_neutral",
    "nurse_will_call": "neutral_call", "ack_review": "neutral_ok", "thanks": "neutral_ok",
    "reprompt_after_text": "reprompt",
}


class NeutralModeError(ValueError):
    """A non-neutral template was about to reach a mother in neutral mode."""


def _neutral_key(key: str) -> str:
    key = key.removesuffix(templates.AFTER_HOURS)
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


def template_fields(conn: sqlite3.Connection, mother: sqlite3.Row) -> dict[str, str]:
    """The fields every template may use, filled here at send time from the demo clock and her record:
    {read_by} ("today", or the next opening after hours), {next_open}, {hours} and {birth_date}."""
    now, language = clock.now(conn), mother["language"]
    return {"name": mother["first_name"],
            "read_by": hours.read_by_text(now, language),
            "next_open": hours.next_open_text(now, language),
            "hours": hours.hours_text(language),
            "birth_date": hours.format_date(date.fromisoformat(mother["baby_birth_date"]), language)}


def send_template(conn: sqlite3.Connection, mother: sqlite3.Row, key: str, checkin_id: int | None = None,
                  step_key: str | None = None, **fields: str) -> int:
    """Render and send a template. Outside the nurses' hours, its after-hours version is chosen
    (templates.variant): the message still goes at once, only the wording says when nurses will read."""
    if mother["safe_to_text"] == "neutral":
        key = _neutral_key(key)
    key = templates.variant(key, hours.is_open(clock.now(conn)))
    body = templates.render(key, mother["language"], **{**template_fields(conn, mother), **fields})
    return send_text(conn, mother, body, key, checkin_id, step_key)


def find_mother_by_phone(conn: sqlite3.Connection, phone: str) -> sqlite3.Row | None:
    """Match in E.164, so '4165550101' or '(416) 555-0101' still finds her."""
    from .registry import normalize_phone   # avoid an import cycle
    return conn.execute("SELECT * FROM mothers WHERE phone = ?", (normalize_phone(phone) or phone,)).fetchone()


class InboundError(RuntimeError):
    """Handling an inbound message failed. Carries the message id and error type only, never her words."""


def receive(conn: sqlite3.Connection, phone: str, body: str, classifier=None) -> int | None:
    """Store an inbound text, commit, then hand it to the conversation handler. Returns the message id.

    The message is committed as 'pending' first, with the check-in and step it
    answers, so a crash later never loses it: the scheduler tick sweeps it up.
    """
    from .conversation import handle_inbound  # avoid an import cycle
    from .schedule import STEPS

    mother = find_mother_by_phone(conn, phone)
    if mother is None:
        receive_unknown(conn, phone, body)
        return None
    with transaction(conn):
        checkin = conn.execute("SELECT * FROM checkins WHERE mother_id = ? AND status = 'active' "
                               "AND kind != 'welcome'", (mother["id"],)).fetchone()
        step = STEPS[checkin["kind"]][checkin["current_step"]] if checkin else None
        message_id = _store(conn, mother["id"], "in", body, mother["language"], "received",
                            checkin["id"] if checkin else None, step_key=step, triage_status="pending")
        audit.record(conn, "system", "message_received", mother["id"], "messages", message_id)
    try:
        handle_inbound(conn, mother, message_id, body, classifier=classifier)
    except Exception as exc:
        # The message is already stored; the scheduler's sweep picks it up if it is still pending.
        # The error names the message id and type only: exception text can quote her reply.
        raise InboundError(f"inbound message {message_id} not handled ({type(exc).__name__})") from None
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
        # Round 7: STOP never closes or lowers an open item; after a red reply the nurse is told she opted out.
        from . import queue
        item = queue.open_item(conn, mother["id"])
        if item is not None and item["tier"] == "red":
            queue.escalate(conn, mother["id"], "red", queue.STOP_AFTER_RED)
        send_template(conn, mother, "stopped")


# Texts from numbers that are not in the registry.
UNKNOWN_SAFETY_EVERY = timedelta(hours=1)     # each neutral safety message, per number
UNKNOWN_REPLY_EVERY = timedelta(hours=24)     # the "automated number" reply, per number
_CHINESE = re.compile(r"[\u3400-\u9fff]")


def _sent_to_unknown(conn: sqlite3.Connection, phone: str, key: str, since) -> bool:
    rows = conn.execute("SELECT replies FROM unmatched_messages WHERE phone = ? AND replied_at >= ?",
                        (phone, clock.iso(since))).fetchall()
    return any(key in json.loads(r["replies"]) for r in rows if r["replies"])


def receive_unknown(conn: sqlite3.Connection, phone: str, body: str) -> int:
    """A text from a number that is not enrolled. Rules only, no model, and no queue item.

    A rule for baby_emergency, emergency, baby_ed, baby_today or crisis always gets the neutral safety message
    (the baby's age is unknown here, so a baby's temperature gets the young-baby message, baby_ed)
    (at most once per message per number per hour). Anything else gets one short reply
    that names no program, at most once per number per day. STOP gets no reply.
    Returns the unmatched_messages row id.
    """
    from .registry import normalize_phone
    from .tiers import immediate_messages, strictest
    from .triage.rules import apply_rules

    phone = normalize_phone(phone) or phone
    rule = apply_rules(body)
    safety = immediate_messages(rule.actions)
    now = clock.now(conn)
    replies: list[str] = []
    if safety:
        replies = [f"{a}_neutral" for a in safety
                   if not _sent_to_unknown(conn, phone, f"{a}_neutral", now - UNKNOWN_SAFETY_EVERY)]
    elif not is_stop(body) and not _sent_to_unknown(conn, phone, "unknown_sender", now - UNKNOWN_REPLY_EVERY):
        replies = ["unknown_sender"]
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO unmatched_messages (phone, body, received_at, rule_tier, safety_action, replies, replied_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (phone, body, clock.iso(now), rule.tier, strictest(*safety) if safety else None,
             json.dumps(replies) if replies else None, clock.iso(now) if replies else None))
        row_id = int(cur.lastrowid)
        audit.record(conn, "system", "unknown_sender", None, "unmatched_messages", row_id)
    # A real deployment hands templates.render(key, unknown_reply_language(body)) to the SMS provider here.
    return row_id


def unknown_reply_language(body: str) -> str:
    """Replies to unknown numbers are in English, or in Chinese if the text is in Chinese script."""
    return "zh" if _CHINESE.search(body) else "en"
