"""Triage one inbound message: rules, the screen and Granite side by side. Escalate only.

1. Normalize and detect the language. Numbered answers are parsed by code upstream.
2. Rules: emergency and crisis phrases in every language.
3. The screen, scored by code.
4. Free text only: the Granite classifier returns schema-checked JSON (run_models,
   called before the database transaction because a local model can be slow).
   Invalid output, low confidence or an unreachable model -> at least yellow.
5. Final tier = highest of rule, screen and model tiers. Nothing here can lower a tier.
6. Choose the fixed safety reply (code chooses it; the AI never writes it).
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
from .models import Classifier, ClassifierOutput, get_classifier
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
    model_name: str | None = None


@dataclass
class ModelVerdict:
    """What the classifier said about one free-text reply. Built before any transaction."""
    model_name: str
    output: ClassifierOutput | None
    error: str | None = None

    @property
    def unavailable(self) -> bool:
        return self.output is None and not (self.error or "").startswith("invalid output")


def run_models(reply: str, question: str, language: str, classifier: Classifier | None = None) -> ModelVerdict:
    """Run the classifier on free text. Never raises; call it outside any transaction."""
    name = getattr(classifier, "model_name", None) or "classifier"
    try:
        classifier = classifier or get_classifier()
        name = classifier.model_name
        res = classifier.classify(reply, question, language)
        return ModelVerdict(res.model_name, res.output, res.error)
    except Exception as exc:  # a broken classifier must never stop triage
        return ModelVerdict(name, None, f"unavailable: {type(exc).__name__}")


def _evidence_label(model_name: str) -> str:
    return "[offline-stand-in]" if model_name == "offline-stand-in" else "[model]"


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
    classifier: Classifier | None = None,
    verdict: ModelVerdict | None = None,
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
    model_tier, model_output, model_name, translation = None, None, None, None
    ai_evidence: list[str] = []
    ai_needs: list[str] = []
    unavailable = False
    if structured is None:
        if verdict is None:
            verdict = run_models(reply, question, mother["language"], classifier)
        model_name = verdict.model_name
        if verdict.output is None:
            model_tier = YELLOW
            unavailable = verdict.unavailable
            if unavailable:
                ai_evidence.append(f"Classifier unavailable ({verdict.error}); nurse to read")
            else:
                ai_evidence.append(f"Model output unusable ({verdict.error}); nurse to read")
        else:
            out = verdict.output
            model_output = out.model_dump_json()
            translation = out.translation_en
            model_tier = out.tier
            if out.confidence < clinical.min_model_confidence:
                model_tier = highest(model_tier, YELLOW)
                ai_evidence.append(f"Low model confidence ({out.confidence:.2f}); nurse to read")
            label = _evidence_label(model_name)
            ai_evidence += [f'"{e}" {label}' for e in out.evidence]
            ai_needs = list(out.needs)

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
            "epds_total, model_tier, model_output, model_name, final_tier, needs, evidence, "
            "translation_en, safety_action, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (message_id, mother["id"], language, rule.tier,
             json.dumps([h.__dict__ for h in rule.hits], ensure_ascii=False), epds_tier, epds_total,
             model_tier, model_output, model_name, final,
             json.dumps(needs), json.dumps(evidence, ensure_ascii=False), translation, action,
             clock.iso(clock.now(conn))))
        triage_id = int(cur.lastrowid)
        audit.record(conn, "system", "reply_triaged", mother["id"], "triage_results", triage_id,
                     final_tier=final, rule_tier=rule.tier, epds_tier=epds_tier, model_tier=model_tier,
                     safety_action=action, model=model_name)
        if unavailable:
            audit.record(conn, "system", "classifier_unavailable", mother["id"], "triage_results", triage_id,
                         model=model_name, error=verdict.error)
        if final != GREEN:
            escalate(conn, mother["id"], final, _reason(action, needs, epds_total))

    return TriageOutcome(final, action, needs, evidence, epds_total, triage_id, model_name)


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
