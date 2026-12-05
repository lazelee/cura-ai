"""Triage one inbound message: rules, then EPDS, then Guardian, then Granite. Escalate only.

1. Normalize and detect the language. Numbered answers are parsed by code upstream.
2. Rules first: emergency and crisis phrases in every pilot language.
3. EPDS scored by code. Question 10 other than "never" is always red.
4. Free text only: Granite Guardian screens it. Flagged -> yellow, model output hidden.
5. Free text only: the Granite classifier returns schema-checked JSON.
   Invalid output or low confidence -> at least yellow.
6. Final tier = highest of rule, EPDS and model tiers. Nothing here can lower a tier.
7. Choose the fixed safety reply (code chooses it; the AI never writes it).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from .. import audit, clock
from ..config import get_settings
from ..db import transaction
from ..queue import escalate
from ..tiers import GREEN, RED, YELLOW, highest
from . import epds as epds_mod
from .models import Classifier, Guardian, get_models
from .normalize import detect_language
from .rules import RuleResult, apply_rules, danger_sign_needs


@dataclass
class Structured:
    """A reply that code has already parsed."""
    danger_codes: list[int] | None = None   # [] means "none of these"
    epds_item: int | None = None
    epds_option: int | None = None
    neutral_choice: int | None = None       # 1 = OK, 2 = please call
    nothing_else: bool = False              # "0" to the open question


@dataclass
class TriageOutcome:
    final_tier: str
    safety_action: str | None   # crisis, emergency, nurse_call, review, neutral_call or None
    needs: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    epds_total: int | None = None
    triage_id: int | None = None


def _structured_rules(s: Structured) -> RuleResult:
    result = RuleResult()
    if s.danger_codes:
        needs = danger_sign_needs(s.danger_codes)
        result.tier, result.action, result.needs = RED, "emergency", needs
        result.evidence = [f"Danger-sign answer {', '.join(map(str, s.danger_codes))} ({', '.join(needs)})"]
    elif s.neutral_choice == 2:
        result.tier, result.action, result.needs = YELLOW, "neutral_call", ["wants_call"]
        result.evidence = ["Asked for a call (neutral check-in)"]
    return result


def _epds_answers(conn: sqlite3.Connection, checkin_id: int) -> dict[int, int]:
    rows = conn.execute("SELECT item, option FROM epds_answers WHERE checkin_id = ?", (checkin_id,)).fetchall()
    return {r["item"]: r["option"] for r in rows}


def triage_message(
    conn: sqlite3.Connection,
    mother: sqlite3.Row,
    message_id: int,
    reply: str,
    question: str,
    checkin_id: int | None = None,
    structured: Structured | None = None,
    models: tuple[Guardian, Classifier] | None = None,
) -> TriageOutcome:
    clinical = get_settings().clinical
    language = detect_language(reply, mother["language"])

    # Rules (or parsed answers)
    rule = _structured_rules(structured) if structured else apply_rules(reply)

    # EPDS by code
    epds_tier, epds_total, epds_evidence, self_harm = GREEN, None, [], False
    if structured and structured.epds_item and checkin_id is not None:
        score = epds_mod.score_item(structured.epds_item, structured.epds_option)
        conn.execute(
            "INSERT OR REPLACE INTO epds_answers (mother_id, checkin_id, item, option, score, message_id, answered_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (mother["id"], checkin_id, structured.epds_item, structured.epds_option, score, message_id,
             clock.iso(clock.now(conn))))
        result = epds_mod.evaluate(_epds_answers(conn, checkin_id))
        epds_tier, epds_total, epds_evidence, self_harm = (
            result.tier, result.total, result.evidence, result.self_harm_positive)

    # AI on free text only
    guardian_flagged, model_tier, model_output, model_name, translation = False, None, None, None, None
    ai_evidence: list[str] = []
    ai_needs: list[str] = []
    if structured is None:
        guardian, classifier = models or get_models()
        screen = guardian.screen(reply)
        guardian_flagged = screen.flagged
        if guardian_flagged:
            model_tier, model_name = YELLOW, screen.model_name
            ai_evidence.append("Guardian flagged this reply; model output hidden, nurse to read")
        else:
            res = classifier.classify(reply, question, mother["language"])
            model_name = res.model_name
            if res.output is None:
                model_tier = YELLOW
                ai_evidence.append(f"Model output unusable ({res.error}); nurse to read")
            else:
                out = res.output
                model_output = out.model_dump_json()
                translation = out.translation_en
                model_tier = out.tier
                if out.confidence < clinical.min_model_confidence:
                    model_tier = highest(model_tier, YELLOW)
                    ai_evidence.append(f"Low model confidence ({out.confidence:.2f}); nurse to read")
                ai_evidence += [f'"{e}" [model]' for e in out.evidence]
                ai_needs = out.needs

    final = highest(rule.tier, epds_tier, model_tier)

    # The fixed reply is chosen by code, from the strongest signal.
    if self_harm or rule.action == "crisis":
        action = "crisis"
    elif rule.action == "emergency":
        action = "emergency"
    elif rule.action == "nurse_call":
        action = "nurse_call"   # e.g. safety at home: neutral wording only
    elif rule.action == "neutral_call":
        action = "neutral_call"
    elif final == RED:
        action = "nurse_will_call"
    elif final == YELLOW:
        action = "review"
    else:
        action = None

    needs = list(dict.fromkeys(rule.needs + (["mood"] if epds_tier != GREEN else []) + ai_needs))
    evidence = rule.evidence + epds_evidence + ai_evidence

    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO triage_results (message_id, mother_id, detected_language, rule_tier, rule_hits, epds_tier, "
            "epds_total, guardian_flagged, model_tier, model_output, model_name, final_tier, needs, evidence, "
            "translation_en, safety_action, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (message_id, mother["id"], language, rule.tier,
             json.dumps([h.__dict__ for h in rule.hits], ensure_ascii=False), epds_tier, epds_total,
             int(guardian_flagged), model_tier, model_output, model_name, final,
             json.dumps(needs), json.dumps(evidence, ensure_ascii=False), translation, action,
             clock.iso(clock.now(conn))))
        triage_id = int(cur.lastrowid)
        audit.record(conn, "system", "reply_triaged", mother["id"], "triage_results", triage_id,
                     final_tier=final, rule_tier=rule.tier, epds_tier=epds_tier, model_tier=model_tier,
                     guardian_flagged=guardian_flagged, safety_action=action, model=model_name)
        if final != GREEN:
            escalate(conn, mother["id"], final, _reason(action, needs, epds_total))

    return TriageOutcome(final, action, needs, evidence, epds_total, triage_id)


def _reason(action: str | None, needs: list[str], epds_total: int | None) -> str:
    labels = {"crisis": "Self-harm or harm-to-baby concern (9-8-8 sent)",
              "emergency": "Danger sign reported (emergency message sent)",
              "nurse_call": "Safety concern: call with care",
              "neutral_call": "Asked for a call"}
    if action in labels:
        return labels[action]
    parts = []
    if epds_total is not None:
        parts.append(f"EPDS {epds_total}")
    if needs:
        parts.append(", ".join(needs))
    return "; ".join(parts) or "Reply needs a nurse to read it"
