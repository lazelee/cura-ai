"""Pre-call summary for the nurse.

Facts (scores, dates, counts) always come from the database. The model may only
write the narrative around them, and is told to add nothing that isn't in the
facts. Offline, a plain template writes the same note.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date

from . import audit, clock
from .config import LANGUAGE_NAMES, get_settings


def precall_facts(conn: sqlite3.Connection, mother_id: str) -> dict:
    mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone()
    if mother is None:
        raise LookupError(mother_id)
    today = clock.to_local(clock.now(conn)).date()
    weeks = (today - date.fromisoformat(mother["baby_birth_date"])).days // 7
    epds = conn.execute(
        "SELECT c.label, MAX(a.answered_at) AS answered_at, COUNT(*) AS items, SUM(a.score) AS total, "
        "MAX(CASE WHEN a.item = 10 THEN a.score END) AS q10 "
        "FROM epds_answers a JOIN checkins c ON c.id = a.checkin_id WHERE a.mother_id = ? "
        "GROUP BY a.checkin_id ORDER BY answered_at", (mother_id,)).fetchall()
    replies = conn.execute(
        "SELECT m.created_at, m.body, t.final_tier, t.translation_en, t.evidence, t.safety_action "
        "FROM messages m LEFT JOIN triage_results t ON t.message_id = m.id "
        "WHERE m.mother_id = ? AND m.direction = 'in' ORDER BY m.id DESC LIMIT 5", (mother_id,)).fetchall()
    item = conn.execute("SELECT * FROM queue_items WHERE mother_id = ? AND status = 'open'", (mother_id,)).fetchone()
    sent = conn.execute("SELECT COUNT(*) FROM checkins WHERE mother_id = ? AND kind != 'welcome' "
                        "AND status IN ('active', 'completed', 'expired')", (mother_id,)).fetchone()[0]
    answered = conn.execute("SELECT COUNT(*) FROM checkins WHERE mother_id = ? AND kind != 'welcome' "
                            "AND status = 'completed'", (mother_id,)).fetchone()[0]
    outcomes = conn.execute("SELECT outcome, created_at FROM nurse_actions WHERE mother_id = ? AND action = 'outcome' "
                            "ORDER BY id DESC LIMIT 3", (mother_id,)).fetchall()
    return {
        "first_name": mother["first_name"],
        "language": LANGUAGE_NAMES.get(mother["language"], mother["language"]),
        "weeks_postpartum": weeks,
        "safe_to_text": mother["safe_to_text"],
        "checkins_sent": sent,
        "checkins_completed": answered,
        "open_tier": item["tier"] if item else None,
        "open_reason": item["reason"] if item else None,
        "epds": [{"checkin": r["label"], "date": f"{clock.to_local(clock.parse(r['answered_at'])):%b %d}", "items_answered": r["items"],
                  "total": r["total"] if r["items"] == 10 else None,
                  "q10_positive": bool(r["q10"])} for r in epds],
        "recent_replies": [{"date": f"{clock.to_local(clock.parse(r['created_at'])):%b %d %H:%M}", "tier": r["final_tier"], "text": r["body"],
                            "translation_en": r["translation_en"],
                            "evidence": json.loads(r["evidence"]) if r["evidence"] else []} for r in replies],
        "recent_outcomes": [{"outcome": r["outcome"], "date": r["created_at"][:10]} for r in outcomes],
    }


def offline_summary(f: dict) -> str:
    lines = [f"{f['first_name']}, {f['weeks_postpartum']} weeks postpartum, prefers {f['language']}."]
    if f["safe_to_text"] == "neutral":
        lines.append("Texting is not fully safe for her: use neutral wording and screen by phone.")
    if f["open_tier"]:
        lines.append(f"Why she is in the queue ({f['open_tier']}): {f['open_reason']}.")
    if f["epds"]:
        last = f["epds"][-1]
        score = f"total {last['total']}" if last["total"] is not None else f"{last['items_answered']} of 10 answered"
        lines.append(f"Latest EPDS ({last['checkin']}, {last['date']}): {score}"
                     + ("; question 10 positive, 9-8-8 message sent." if last["q10_positive"] else "."))
        if len(f["epds"]) > 1:
            trend = ", ".join(str(e["total"]) for e in f["epds"] if e["total"] is not None)
            if trend:
                lines.append(f"EPDS totals over time: {trend}.")
    concerning = [r for r in f["recent_replies"] if r["tier"] in ("yellow", "red")]
    if concerning:
        r = concerning[0]
        lines.append(f"Her words ({r['date']}): \"{r['text']}\"" +
                     (f" (English: \"{r['translation_en']}\")" if r["translation_en"] else ""))
    lines.append(f"Check-ins answered: {f['checkins_completed']} of {f['checkins_sent']}.")
    lines.append("Ask about: how she is feeling now, sleep and eating, support at home, and any danger signs.")
    return "\n".join(lines)


SUMMARY_PROMPT = """Write a short pre-call note (at most 6 sentences) for a public health nurse about to call a mother.
Use ONLY the facts in the JSON. Do not add numbers, diagnoses or advice that are not in the facts.
Cover: what changed, open concerns (quote her words), and 2-3 questions the nurse might ask."""


def precall_summary(conn: sqlite3.Connection, mother_id: str, actor: str = "system") -> dict:
    facts = precall_facts(conn, mother_id)
    settings = get_settings()
    text, source = offline_summary(facts), "template"
    if settings.ai_mode == "watsonx":
        try:
            from .watsonx import WatsonxClient
            text = WatsonxClient(settings).chat(settings.watsonx_classifier_model, SUMMARY_PROMPT,
                                                json.dumps(facts, ensure_ascii=False), max_tokens=350)
            source = settings.watsonx_classifier_model
        except Exception:
            pass  # fall back to the template note; the facts are the same
    audit.record(conn, actor, "summary_generated", mother_id, source=source)
    return {"facts": facts, "note": text, "source": source}
