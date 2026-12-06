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
from .triage.models import translation_label


def precall_facts(conn: sqlite3.Connection, mother_id: str) -> dict:
    mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone()
    if mother is None:
        raise LookupError(mother_id)
    today = clock.to_local(clock.now(conn)).date()
    weeks = (today - date.fromisoformat(mother["baby_birth_date"])).days // 7
    screens = conn.execute(
        "SELECT c.label, MAX(a.answered_at) AS answered_at, COUNT(*) AS items, "
        "SUM(CASE WHEN a.item IN (1, 2) THEN a.score ELSE 0 END) AS gad2, "
        "SUM(CASE WHEN a.item IN (3, 4) THEN a.score ELSE 0 END) AS phq2, "
        "MAX(CASE WHEN a.item = 5 THEN a.score END) AS item9 "
        "FROM screen_answers a JOIN checkins c ON c.id = a.checkin_id WHERE a.mother_id = ? "
        "GROUP BY a.checkin_id ORDER BY answered_at", (mother_id,)).fetchall()
    phone_epds = conn.execute("SELECT total, q10_positive, entered_at FROM epds_phone_results WHERE mother_id = ? "
                              "ORDER BY id", (mother_id,)).fetchall()
    replies = conn.execute(
        "SELECT m.created_at, m.body, t.final_tier, t.translation_en, t.model_name, t.evidence, t.safety_action "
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
        "mood_screens": [{"checkin": r["label"], "date": f"{clock.to_local(clock.parse(r['answered_at'])):%b %d}",
                          "items_answered": r["items"], "gad2": r["gad2"], "phq2": r["phq2"],
                          "item9": r["item9"]} for r in screens],
        "epds_by_phone": [{"date": f"{clock.to_local(clock.parse(r['entered_at'])):%b %d}", "total": r["total"],
                           "q10_positive": bool(r["q10_positive"])} for r in phone_epds],
        "recent_replies": [{"date": f"{clock.to_local(clock.parse(r['created_at'])):%b %d %H:%M}", "tier": r["final_tier"], "text": r["body"],
                            "translation_en": r["translation_en"],
                            "translated_by": r["model_name"] if r["translation_en"] else None,
                            "evidence": json.loads(r["evidence"]) if r["evidence"] else []} for r in replies],
        "recent_outcomes": [{"outcome": r["outcome"], "date": r["created_at"][:10]} for r in outcomes],
    }


def offline_summary(f: dict) -> str:
    lines = [f"{f['first_name']}, {f['weeks_postpartum']} weeks postpartum, prefers {f['language']}."]
    if f["safe_to_text"] == "neutral":
        lines.append("Texting is not fully safe for her: use neutral wording and screen by phone.")
    if f["open_tier"]:
        lines.append(f"Why she is in the queue ({f['open_tier']}): {f['open_reason']}.")
    if f["mood_screens"]:
        last = f["mood_screens"][-1]
        item9 = "not answered" if last["item9"] is None else str(last["item9"])
        lines.append(f"Latest mood screen ({last['checkin']}, {last['date']}, {last['items_answered']} of 5 answered): "
                     f"GAD-2 {last['gad2']}, PHQ-2 {last['phq2']}, item 9 {item9}"
                     + ("; item 9 positive, 9-8-8 message sent." if last["item9"] else "."))
        if len(f["mood_screens"]) > 1:
            trend = ", ".join(f"{m['checkin']} {m['phq2']}" for m in f["mood_screens"])
            lines.append(f"PHQ-2 over time: {trend}.")
        if any(m["gad2"] >= 3 or m["phq2"] >= 3 for m in f["mood_screens"][-1:]):
            lines.append("The text screen is red: give the EPDS by phone and record the total.")
    for e in f["epds_by_phone"]:
        lines.append(f"EPDS by phone ({e['date']}): total {e['total']}"
                     + ("; question 10 positive." if e["q10_positive"] else "."))
    concerning = [r for r in f["recent_replies"] if r["tier"] in ("yellow", "red")]
    if concerning:
        r = concerning[0]
        lines.append(f"Her words ({r['date']}): \"{r['text']}\"" +
                     (f" ({translation_label(r.get('translated_by'))}: \"{r['translation_en']}\")"
                      if r["translation_en"] else ""))
    lines.append(f"Check-ins answered: {f['checkins_completed']} of {f['checkins_sent']}.")
    lines.append("Ask about: how she is feeling now, sleep and eating, support at home, and any danger signs.")
    return "\n".join(lines)


SUMMARY_PROMPT = """Write a short pre-call note (at most 6 sentences) for a public health nurse about to call a mother.
Use ONLY the facts in the JSON. Do not add numbers, diagnoses or advice that are not in the facts.
Cover: what changed, open concerns (quote her words), and 2-3 questions the nurse might ask."""


def precall_summary(conn: sqlite3.Connection, mother_id: str, actor: str = "system", use_model: bool = True) -> dict:
    """The pre-call note. use_model=False always gives the template note (the demo run uses it)."""
    facts = precall_facts(conn, mother_id)
    settings = get_settings()
    text, source = offline_summary(facts), "template"
    if use_model and settings.ai_mode == "ollama":
        try:
            from . import ollama
            text = ollama.chat(settings.ollama_model, SUMMARY_PROMPT, json.dumps(facts, ensure_ascii=False),
                               settings=settings).strip()
            source = settings.model_name
        except Exception:
            pass  # fall back to the template note; the facts are the same
    audit.record(conn, actor, "summary_generated", mother_id, source=source)
    return {"facts": facts, "note": text, "source": source}
