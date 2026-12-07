"""Triage one inbound message: rules, the screen and Granite side by side. Escalate only.

1. Normalize and detect the language. Numbered answers are parsed by code upstream.
2. Rules: emergency and crisis phrases in every language.
3. The mood screen (PHQ-4 + PHQ-9 item 9), scored by code (triage/phq.py).
4. Free text only: the Granite classifier returns schema-checked JSON (run_models,
   called before the database transaction because a local model can be slow).
   Invalid output, low confidence or an unreachable model -> at least yellow.
5. Final tier = highest of rule, screen and model tiers. Nothing here can lower a tier.
6. Choose the fixed safety reply. Rules, the screen and Granite each propose one of
   the fixed messages; the strictest wins (tiers.ACTIONS). Granite can choose a
   stricter message than the rules, but it never writes text to the mother.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field

from .. import audit, clock
from ..config import get_settings
from ..db import transaction
from ..gateway import is_stop_request
from ..queue import escalate, switch_to_neutral
from ..tiers import ACTIONS, GREEN, RED, YELLOW, highest, immediate_messages, strictest
from . import phq
from .models import Classifier, ClassifierOutput, get_classifier
from .normalize import detect_language, normalize
from .rules import RuleResult, apply_rules, danger_sign_needs


@dataclass
class Structured:
    """A reply that code has already parsed."""
    danger_codes: list[int] | None = None   # [] means "none of these"
    mood_item: int | None = None            # 1-5: PHQ-4 items, then PHQ-9 item 9
    mood_option: int | None = None          # 1-4
    neutral_choice: int | None = None       # 1 = OK, 2 = please call
    nothing_else: bool = False              # "0" to the open question


DANGER_SIGN_NEEDS = {"bleeding", "fever", "headache_vision", "breathing_chest", "seizure", "leg", "wound"}
# CLINICAL: needs that send the crisis message (9-8-8, and 911 if she or her baby is in danger).
CRISIS_NEEDS = {"self_harm", "harm_baby", "psychosis"}
# A model safety_at_home that comes with one of these is set aside (round 5): Granite tagged fainting,
# bleeding, fever and psychosis described by a partner as "safety at home". The nurse is told to ask.
SAFETY_ASIDE_NEEDS = DANGER_SIGN_NEEDS | {"psychosis", "baby_emergency"}
SAFETY_ASIDE_NOTE = "Granite also suggested a safety concern: ask discreetly"
SAFETY_MODEL_ONLY = "Possible safety concern (Granite only): confirm or dismiss on the call"
# Round 6: needs that mean "a nurse should call today", chosen on purpose rather than as a fallback.
NURSE_TODAY_NEEDS = {"baby_unwell", "needs_nurse_today"}
# Round 6: the baby 911 message needs a quote that describes the baby's breathing, colour, tone or
# waking. Granite tagged a partner's account of psychosis that mentions the baby as a baby emergency.
# CLINICAL: words that describe a baby in immediate danger, after normalize().
_BABY_STATE = re.compile(
    r"breath|blue|limp|floppy|wake|waking|respond|moving|grey|gray|purple|pale|choking"
    r"|twitch|jerk|seizure|convuls|stiff"
    r"|respir|bleu|mou\b|molle|reveill|reagit|repond|bouge|inerte|violet|etouff|gris|secousse|raide"
    r"|morad|azul|flacid|floj|despiert|reac?ciona|respond|mueve|palid|ahog|sacudida|tembl|tiembl|rigid"
    r"|呼吸|喘气|没气|发紫|发青|发蓝|发灰|紫了|软|叫不醒|醒不|没反应|不动|动不了|没动静|噎"
    r"|抽搐|抽筋|一直抽|抽动|抽风|发直|发僵|hu ?xi|fa ?zi|jiao bu xing")


def baby_state_quoted(evidence: list[str]) -> bool:
    """Does any quote describe the baby's breathing, colour, tone or waking?"""
    return any(_BABY_STATE.search(normalize(e)) for e in evidence)


def safety_set_aside(out: ClassifierOutput) -> bool:
    """A model safety_at_home that comes with a danger-sign, psychosis or baby-emergency need."""
    needs = set(out.needs)
    return "safety_at_home" in needs and bool(needs & SAFETY_ASIDE_NEEDS)


def effective_needs(out: ClassifierOutput) -> list[str]:
    """The model's needs, without a safety_at_home that is set aside."""
    return [n for n in out.needs if not (n == "safety_at_home" and safety_set_aside(out))]


@dataclass
class TriageOutcome:
    final_tier: str
    safety_action: str | None   # the strictest fixed message that applies (tiers.ACTIONS), or None
    needs: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    screen: dict | None = None              # mood screen scores so far: gad2, phq2, item9, answered
    triage_id: int | None = None
    model_name: str | None = None
    actions: list[str] = field(default_factory=list)   # every fixed message that applies, strictest first
    danger_floor_only: bool = False   # red only because the model reported a danger sign it did not call red

    @property
    def immediate(self) -> list[str]:
        """Safety templates to send at once: the 911 message first, then 9-8-8."""
        return immediate_messages(self.actions or [self.safety_action])


def red_only_from_the_danger_floor(out: ClassifierOutput) -> bool:
    """The model reported a danger sign but did not itself say red, and nothing else it found is red."""
    needs = set(effective_needs(out))
    return (bool(needs & DANGER_SIGN_NEEDS) and out.tier != RED
            and not needs & (CRISIS_NEEDS | {"baby_emergency", "safety_at_home"}))


def model_action(out: ClassifierOutput, min_confidence: float, *,
                 gate_baby_911: bool = True, danger_floor: bool = True, nurse_today: bool = True,
                 baby_quote_check: bool = True) -> tuple[str, list[str], list[str]]:
    """Turn validated model output into (model tier, fixed messages, evidence notes).

    The model chooses among fixed messages only. Each need is read on its own, so
    several can apply at once (a self-harm need and a danger sign send both messages):
    - self-harm, harm-to-baby or signs of postpartum psychosis: always crisis, red;
    - baby emergency: red. The 911 baby message only if the model said red, is confident and
      quotes her words; otherwise "your nurse will call you". If a danger sign for the mother
      is also reported, her emergency message is chosen instead of the baby's (a mother who
      fainted or has a fever is not told to put the phone next to the baby);
    - a danger sign (bleeding, fever, headache or vision, breathing or chest, seizure or fainting, leg,
      wound) is always red, whatever tier the model gave. "Go to emergency" still needs the model's
      own red, its confidence and a quote; otherwise "your nurse will call you";
    - safety at home: red, with the neutral nurse-call reply for this reply. Set aside (a note for the
      nurse only) when it comes with a danger-sign, psychosis or baby-emergency need;
    - baby unwell, or she needs a nurse today (round 6): red, "your nurse will call you";
    - any other red: "your nurse will call you".
    Round 6: the baby 911 message also needs a quote that describes the baby's breathing, colour,
    tone or waking (baby_quote_check); otherwise "your nurse will call you".

    gate_baby_911=False restores the round-3 behaviour (a quote alone sends the baby 911
    message), and danger_floor=False the round-3 danger-sign rule (red only if the model said
    red). They exist only so the catch-rate report can measure these changes; never in use.
    """
    needs = set(out.needs)
    has_quote = bool(out.evidence)
    confident = out.confidence >= min_confidence
    tier, actions, notes = out.tier, [], []
    if needs & CRISIS_NEEDS:
        tier = RED
        actions.append("crisis")
    if "baby_emergency" in needs:
        tier = RED
        if not gate_baby_911:
            if has_quote:
                actions.append("baby_emergency")
            else:
                actions.append("nurse_will_call")
                notes.append("Model reported a baby emergency without quoting her words; nurse to call")
        elif needs & DANGER_SIGN_NEEDS:
            notes.append("Model reported a baby emergency and a danger sign for the mother: "
                         "the mother's emergency message instead of the baby's")
        elif out.tier == RED and confident and has_quote and (not baby_quote_check or baby_state_quoted(out.evidence)):
            actions.append("baby_emergency")
        else:
            actions.append("nurse_will_call")
            why = (("tier " + out.tier) if out.tier != RED else "low confidence" if not confident
                   else "no quote" if not has_quote else "no quote describing the baby's breathing, colour or waking")
            notes.append(f"Model reported a baby emergency ({why}); nurse to call, no 911 message on a guess")
    danger = needs & DANGER_SIGN_NEEDS
    if danger and (danger_floor or out.tier == RED):
        tier = RED                                   # a danger sign is never less than red
        if out.tier == RED and confident and has_quote:
            actions.append("emergency")
        else:
            actions.append("nurse_will_call")
            why = ("tier " + out.tier) if out.tier != RED else ("low confidence" if not confident else "no quote from her reply")
            notes.append(f"Model reported a danger sign ({why}); nurse to call, no emergency message on a guess")
    elif danger and out.tier == GREEN:
        tier = highest(tier, YELLOW)
        notes.append("Model said green but reported a danger sign; nurse to read")
    if "safety_at_home" in needs and safety_set_aside(out):
        notes.append(SAFETY_ASIDE_NOTE)
    elif "safety_at_home" in needs:
        # Red: the check-in ends with the neutral call message instead of asking her more
        # questions on a phone someone else may read. (Neutral mode needs a rule hit or a nurse.)
        tier = RED
        actions.append("nurse_call")
    if nurse_today and needs & NURSE_TODAY_NEEDS:
        tier = RED
        actions.append("nurse_will_call")
    if tier == RED and not actions:
        actions.append("nurse_will_call")
    return tier, actions, list(dict.fromkeys(notes))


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
        result.tier, result.action, result.actions, result.needs = RED, "emergency", ["emergency"], needs
        result.evidence = [f"Danger-sign answer {', '.join(map(str, s.danger_codes))} ({', '.join(needs)})"]
    elif s.neutral_choice == 2:
        result.tier, result.action, result.actions, result.needs = YELLOW, "neutral_call", ["neutral_call"], ["wants_call"]
        result.evidence = ["Asked for a call (neutral check-in)"]
    return result


def _screen_answers(conn: sqlite3.Connection, checkin_id: int) -> dict[int, int]:
    rows = conn.execute("SELECT item, option FROM screen_answers WHERE checkin_id = ? AND instrument = ?",
                        (checkin_id, phq.INSTRUMENT)).fetchall()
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

    # The mood screen, scored by code
    screen_tier, screen, screen_evidence, screen_actions = GREEN, None, [], []
    if structured and structured.mood_item and checkin_id is not None:
        # A newer answer to the same item wins; an older one recovered later never overwrites it.
        conn.execute(
            "INSERT INTO screen_answers (mother_id, checkin_id, instrument, item, option, score, "
            "message_id, answered_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (checkin_id, instrument, item) DO UPDATE SET option = excluded.option, "
            "score = excluded.score, message_id = excluded.message_id, answered_at = excluded.answered_at "
            "WHERE excluded.message_id > screen_answers.message_id",
            (mother["id"], checkin_id, phq.INSTRUMENT, structured.mood_item, structured.mood_option,
             phq.score_option(structured.mood_option), message_id, clock.iso(clock.now(conn))))
        result = phq.evaluate(_screen_answers(conn, checkin_id))
        screen_tier, screen, screen_evidence = result.tier, result.summary, result.evidence
        screen_actions = [result.action] if result.action else []

    # AI on free text only
    model_tier, model_output, model_name, translation = None, None, None, None
    ai_evidence: list[str] = []
    ai_needs: list[str] = []
    ai_actions: list[str] = []
    unavailable = False
    safety_note = None              # how the queue reason names a safety concern found only by the model
    floor_only = False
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
            model_tier, ai_actions, notes = model_action(out, clinical.min_model_confidence)
            floor_only = model_tier == RED and red_only_from_the_danger_floor(out)
            if out.confidence < clinical.min_model_confidence:
                model_tier = highest(model_tier, YELLOW)
                ai_evidence.append(f"Low model confidence ({out.confidence:.2f}); nurse to read")
            label = _evidence_label(model_name)
            ai_evidence += [f'"{e}" {label}' for e in out.evidence]
            ai_evidence += notes
            ai_needs = effective_needs(out)
            if "safety_at_home" in out.needs and "safety_at_home" not in rule.needs:
                # Granite alone never switches her to neutral mode: a rule hit or a nurse does.
                if safety_set_aside(out):
                    safety_note = SAFETY_ASIDE_NOTE
                else:
                    safety_note = SAFETY_MODEL_ONLY
                    ai_evidence.append("Model reported safety at home: neutral wording for this reply only, "
                                       "not switched to neutral mode; nurse to confirm or dismiss on the call")
            if (rule.tier == GREEN and not rule.hits and screen_tier == GREEN and out.needs
                    and set(out.needs) <= {"safety_at_home", "other"} and is_stop_request(reply)):
                # "Please stop texting me": Granite read the request itself as a concern. She gets the
                # STOP instructions and a yellow item; a safety_at_home is a note for the nurse.
                model_tier, ai_actions = YELLOW, []
                ai_needs = [n for n in ai_needs if n != "safety_at_home"]
                safety_note = SAFETY_ASIDE_NOTE if "safety_at_home" in out.needs else None
                ai_evidence.append("Asked to stop texts; Granite found nothing more than "
                                   f"{', '.join(out.needs)}: yellow, STOP instructions sent")
            if ai_actions:
                chosen = strictest(*ai_actions)
                ai_evidence.append(f"Safety message chosen by {model_name}: {chosen} "
                                   f"(needs: {', '.join(out.needs) or 'none'}; confidence {out.confidence:.2f})")

    final = highest(rule.tier, screen_tier, model_tier)

    # Every signal proposes fixed messages; the strictest wins (invariant 3).
    candidates = set(rule.actions) | set(screen_actions) | set(ai_actions)
    if final == RED:
        candidates.add("nurse_will_call")
    elif final == YELLOW:
        candidates.add("review")
    actions = [a for a in ACTIONS if a in candidates]
    action = actions[0] if actions else None

    screen_needs = (["mood"] if screen_tier != GREEN else []) + (["self_harm"] if "crisis" in screen_actions else [])
    needs = list(dict.fromkeys(rule.needs + screen_needs + ai_needs))
    evidence = rule.evidence + screen_evidence + ai_evidence

    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO triage_results (message_id, mother_id, detected_language, rule_tier, rule_hits, screen_tier, "
            "screen_scores, model_tier, model_output, model_name, final_tier, needs, evidence, "
            "translation_en, safety_action, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (message_id, mother["id"], language, rule.tier,
             json.dumps([h.__dict__ for h in rule.hits], ensure_ascii=False), screen_tier,
             json.dumps(screen) if screen else None,
             model_tier, model_output, model_name, final,
             json.dumps(needs), json.dumps(evidence, ensure_ascii=False), translation, action,
             clock.iso(clock.now(conn))))
        triage_id = int(cur.lastrowid)
        audit.record(conn, "system", "reply_triaged", mother["id"], "triage_results", triage_id,
                     final_tier=final, rule_tier=rule.tier, screen_tier=screen_tier, model_tier=model_tier,
                     safety_action=action, model=model_name)
        if unavailable:
            audit.record(conn, "system", "classifier_unavailable", mother["id"], "triage_results", triage_id,
                         model=model_name, error=verdict.error)
        if final != GREEN:
            # Every message sent for this reply: the rules' (sent first) and the final ones.
            sent = set(immediate_messages(actions)) | set(immediate_messages(rule.actions))
            escalate(conn, mother["id"], final, _reason(actions, sent, needs, screen_evidence, safety_note))
        if "safety_at_home" in rule.needs:
            # Discretion carries over to later messages only on real evidence: a rule hit (or a
            # nurse, in the queue). A model finding stays red with neutral wording for this reply.
            switch_to_neutral(conn, mother["id"])

    floor_only = floor_only and rule.tier != RED and screen_tier != RED and action == "nurse_will_call"
    return TriageOutcome(final, action, needs, evidence, screen, triage_id, model_name, actions, floor_only)


def _reason(actions: list[str], sent: set[str], needs: list[str], screen_evidence: list[str],
            safety_note: str | None = None) -> str:
    """The queue reason: every safety message sent for the reply, most serious first, then any
    safety-at-home note. Without a safety message: the mood screen and the needs."""
    at_home_label = safety_note if safety_note == SAFETY_MODEL_ONLY else "Safety at home: call with care"
    crisis = "Self-harm or harm-to-baby concern (9-8-8 sent)"
    if "psychosis" in needs:
        crisis = ("Possible postpartum psychosis (9-8-8 sent)" if not {"self_harm", "harm_baby"} & set(needs)
                  else "Self-harm or harm-to-baby concern; possible postpartum psychosis (9-8-8 sent)")
    labels = {"baby_emergency": "Baby emergency reported (911 message sent)",
              "crisis": crisis,
              "emergency": "Danger sign reported (emergency message sent)"}
    named = [labels[a] for a in ("baby_emergency", "crisis", "emergency") if a in sent]
    at_home = ""
    if "nurse_call" in actions and not named:
        named.append(at_home_label)
    elif "nurse_call" in actions or "safety_at_home" in needs:
        at_home = "; " + at_home_label[0].lower() + at_home_label[1:]
    elif safety_note == SAFETY_ASIDE_NOTE:
        at_home = "; " + SAFETY_ASIDE_NOTE
    if "neutral_call" in actions and not named:
        named.append("Asked for a call")
    if named:
        return "; ".join(named) + at_home
    parts = []
    if screen_evidence:
        parts.append("Mood screen: " + ", ".join(e.split(" (")[0] for e in screen_evidence))
    if needs:
        parts.append(", ".join(needs))
    return ("; ".join(parts) or "Reply needs a nurse to read it") + at_home
