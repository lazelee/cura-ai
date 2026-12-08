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
from datetime import date

from .. import audit, clock
from ..config import get_settings
from ..db import transaction
from ..gateway import is_stop_request
from ..queue import escalate, merge_reasons, switch_to_neutral
from ..tiers import ACTIONS, GREEN, RED, YELLOW, highest, immediate_messages, strictest
from . import phq
from .models import Classifier, ClassifierOutput, get_classifier
from .normalize import detect_language, normalize
from .rules import RuleResult, apply_rules, call_instruction, danger_sign_needs, load_rules, only_sleep_loss


@dataclass
class Structured:
    """A reply that code has already parsed."""
    danger_codes: list[int] | None = None   # [] means "none of these"
    mood_item: int | None = None            # 1-5: PHQ-4 items, then PHQ-9 item 9
    mood_option: int | None = None          # 1-4
    neutral_choice: int | None = None       # 1 = OK, 2 = please call
    nothing_else: bool = False              # "0" to the open question


DANGER_SIGN_NEEDS = {"bleeding", "fever", "headache_vision", "breathing_chest", "seizure", "leg", "wound"}
# Round 7: the baby's own needs. Code picks the message from the baby's age (baby_message).
BABY_NEEDS = {"baby_fever", "baby_urgent"}
# Round 7: needs a fear alone can't support ("I keep checking if he's breathing"). Not baby_fever: a
# temperature is a reading, not a fear.
FEARABLE_BABY_NEEDS = {"baby_emergency", "baby_urgent", "baby_unwell"}
# CLINICAL: needs that send the crisis message (9-8-8, and 911 if she or her baby is in danger).
CRISIS_NEEDS = {"self_harm", "harm_baby", "psychosis"}
# Round 7: needs that send crisis_now (911 now). Every harm_baby in P0 (when unsure, crisis_now).
# CLINICAL: pending sign-off (round 7 audit).
CRISIS_NOW_NEEDS = {"psychosis", "harm_baby"}
# A model safety_at_home that comes with one of these is set aside (round 5): Granite tagged fainting,
# bleeding, fever and psychosis described by a partner as "safety at home". The nurse is told to ask.
SAFETY_ASIDE_NEEDS = DANGER_SIGN_NEEDS | BABY_NEEDS | {"psychosis", "baby_emergency"}
SAFETY_ASIDE_NOTE = "Granite also suggested a safety concern: ask discreetly"
WRITTEN_BY_SOMEONE_ELSE = "Written by someone else"
SAFETY_MODEL_ONLY = "Possible safety concern (Granite only): confirm or dismiss on the call"
# Round 6: needs that mean "a nurse should call today", chosen on purpose rather than as a fallback.
# Round 7: baby_unwell sends baby_today ("your baby needs to be checked today") instead.
NURSE_TODAY_NEEDS = {"baby_unwell", "needs_nurse_today"}
# Round 6: the baby 911 message needs a quote that describes the baby in immediate danger. Granite tagged
# a partner's account of psychosis that mentions the baby as a baby emergency.
# Round 7: arrest-type words only (not breathing, blue or grey, limp or floppy, won't wake or
# unresponsive, a seizure or words that describe one; and choking). "Breathing fast" or "very sleepy" is baby_ed, not 911.
# CLINICAL: pending sign-off (round 7 audit). Words after normalize().
_BABY_ARREST = re.compile(
    r"(?:not|isn'?t|isnt|stopped|stops|stop|no longer|never|can'?t|cant|cannot|won'?t|wont|doesn'?t|didn'?t)"
    r" (?:\w+ )?breath(?:e|es|ing)?|no breath|blue|grey|gray|limp|floppy"
    r"|(?:won'?t|wont|can'?t|cant|cannot|not|doesn'?t|didn'?t|couldn'?t|hard to) (?:\w+ )?wak(?:e|ing)|unresponsive"
    r"|not respond|no response|not moving|isn'?t moving|stopped moving|seizur|seizing|convuls|choking"
    r"|twitch|jerk|stiff"                                            # a seizure, described
    r"|lips? (?:\w+ ){0,3}(?:purple|dusky)|(?:long )?pauses? (?:in|between)"   # cyanosis, apnea
    r"|levres? (?:\w+ ){0,3}(?:mauves?|violett?e?s?)|labios (?:\w+ ){0,4}morad"
    r"|ne respire (?:pas|plus|pu)|respire (?:pas|plus|pu)|arrete de respirer|bleue?s?|grise?s?|\bmou\b|molle|inerte"
    r"|(?:ne )?se reveille (?:pas|plus|pu)|reveiller|ne reagit|reagit (?:pas|plus|pu)|repond (?:pas|plus|pu)"
    r"|bouge (?:pas|plus|pu)|convuls|etouff|secousse|raide"
    r"|no respira|dej[oae] de respirar|azul|morad[oa]|gris|flacid|floj|no (?:se )?despierta|no reac?ciona"
    r"|no responde|no se mueve|convuls|ahog|sacudida|tembl|tiembl|rigid"
    r"|不呼吸|没有呼吸|没呼吸|停止呼吸|没了呼吸|呼吸停|没气|不喘气|发紫|发青|发蓝|发灰|紫了|青了|软"
    r"|叫不醒|醒不过来|醒不来|没反应|不动了|没动静|抽搐|抽筋|一直抽|抽动|抽风|发直|发僵|噎"
    r"|bu hu ?xi|mei hu ?xi|fa ?zi|jiao bu xing")
# The round-6 words, broader: the baby's breathing, colour, tone or waking. A Granite baby emergency
# whose quote has these but no arrest word ("breathing fast", "very sleepy") gets baby_ed.
_BABY_STATE = re.compile(
    r"breath|blue|limp|floppy|wake|waking|respond|moving|grey|gray|purple|pale|choking"
    r"|twitch|jerk|seizure|convuls|stiff|sleepy"
    r"|respir|bleu|mou\b|molle|reveill|reagit|repond|bouge|inerte|violet|etouff|gris|secousse|raide"
    r"|morad|azul|flacid|floj|despiert|reac?ciona|respond|mueve|palid|ahog|sacudida|tembl|tiembl|rigid"
    r"|呼吸|喘气|没气|发紫|发青|发蓝|发灰|紫了|软|叫不醒|醒不|没反应|不动|动不了|没动静|噎"
    r"|抽搐|抽筋|一直抽|抽动|抽风|发直|发僵|hu ?xi|fa ?zi|jiao bu xing")
# A fear that something might happen, not something happening (round 7): "I keep checking if he's
# breathing", "总担心宝宝会突然没了呼吸", "j'ai peur qu'il arrête de respirer", "me da miedo que deje de
# respirar". A worry word counts only with a "might happen" word in the same clause, so "I'm scared,
# she's blue" and "help I'm scared she's not breathing" still get the 911 message.
_WORRY = re.compile(
    r"(?<![\w'])(?:worr(?:y|ied|ies|ying)|afraid|scared|scare|fear(?:ful)?|frightened|terrified|anxious|nervous"
    r"|peur|inquiet(?:e|ude)?|angoiss\w*|crains?|miedo|preocup\w*|asustad[oa]|temo)(?![\w'])"
    r"|担心|害怕|怕|恐惧|焦虑|不放心")
_MIGHT = re.compile(
    r"\w'll(?![\w'])|(?<![\w'])(?:will|might|may|could|would|going to|gonna|if|suddenly|someday|one day|ever"
    r"|qu'il|qu'elle|que (?:deje|se|pare|no|vaya)|de que|pourrait|puisse)(?![\w'])"
    r"|会|突然|万一|要是|如果|哪天|随时")
_ANTICIPATION = re.compile(
    r"keep(?:s)? checking|kept checking|what if|check(?:ing)? (?:if|that|whether|on) (?:he|she|him|her|the baby|baby)"
    r"|(?<![\w'])et si(?![\w'])|(?<![\w'])y si(?![\w'])|万一|总担心|一直担心|老是担心|总是担心|总怕")


def _clause_around(text: str, start: int, end: int) -> str:
    from .rules import _clause_after, _clause_before
    return _clause_before(text, start) + text[start:end] + _clause_after(text, end)


def _fear_only(text: str, start: int, end: int, check_fear: bool) -> bool:
    """Is this arrest word a fear that it might happen (in her clause), rather than a report?"""
    clause = _clause_around(text, start, end)
    before = _clause_around(text, start, start)
    if _ANTICIPATION.search(clause):
        return True
    return bool(_WORRY.search(before)) and (bool(_MIGHT.search(clause)) or check_fear)


def baby_state_quoted(evidence: list[str], reply: str = "", check: tuple[str, str] | None = None) -> bool:
    """Does any quote describe the baby in immediate danger (arrest-type words), and not only a fear
    that it might happen? Each quote is read in the reply around it."""
    return bool(_arrest_quotes(evidence, reply, check)[0])


def _arrest_quotes(evidence: list[str], reply: str, check: tuple[str, str] | None,
                   words: re.Pattern = _BABY_ARREST) -> tuple[list[str], list[str]]:
    """(quotes reporting the baby in danger, quotes where it is only a fear), for arrest-type words
    (or, with words=_BABY_STATE, any words about the baby's breathing, colour, tone or waking)."""
    text = normalize(reply)
    check_quote = normalize(check[1]) if check and check[0] == "fear" and check[1] else ""
    reported, feared = [], []
    for e in evidence:
        quote = normalize(e)
        at = text.find(quote) if text and quote else -1
        base, scope = (at, text) if at >= 0 else (0, quote)
        check_fear = bool(check_quote) and (quote in check_quote or check_quote in quote)
        found = False
        for m in words.finditer(quote):
            found = True
            if not _fear_only(scope, base + m.start(), base + m.end(), check_fear):
                reported.append(e)
                break
        else:
            if found:
                feared.append(e)
    return reported, feared


def baby_age_days(conn: sqlite3.Connection, mother: sqlite3.Row) -> int | None:
    """The baby's age in days today (local time, demo clock), from the registry's birth date."""
    try:
        birth = date.fromisoformat(mother["baby_birth_date"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return (clock.to_local(clock.now(conn)).date() - birth).days


def baby_message(baby_age_days: int | None, urgent: bool) -> str:
    """CLINICAL: pending sign-off (round 7 audit). Urgent signs, or a fever under 90 days (or age
    unknown): baby_ed. A fever at 90 days or more: baby_today."""
    young_days = load_rules()[0]["numeric_fever"]["baby_young_days"]
    if urgent or baby_age_days is None or baby_age_days < young_days:
        return "baby_ed"
    return "baby_today"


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
                 baby_quote_check: bool = True, reply: str = "",
                 baby_age_days: int | None = None) -> tuple[str, list[str], list[str]]:
    """Turn validated model output into (model tier, fixed messages, evidence notes).

    The model chooses among fixed messages only. Each need is read on its own, so
    several can apply at once (a self-harm need and a danger sign send both messages):
    - self-harm, harm-to-baby or signs of postpartum psychosis: always red. Round 7 (pending clinical
      sign-off): psychosis or harm to the baby is crisis_now (911 now) when the model is red, confident
      and quotes her; otherwise crisis (9-8-8), as in round 6. Self-harm thoughts: crisis;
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
    Round 7 (pending clinical sign-off):
    - the baby 911 quote must have arrest-type words (not breathing, blue or grey, limp or floppy,
      won't wake, a seizure). A quote about the baby's breathing or waking without them ("breathing
      fast") gets baby_ed. A fear that it might happen ("I'm afraid he'll stop breathing") is not a
      need at all: no 911, no baby_ed, and yellow for a nurse to read if nothing else is red;
    - baby_fever and baby_urgent: red. baby_urgent, or a fever under 90 days: baby_ed (emergency
      department now), which needs the model's red, confidence and a quote like the mother's emergency
      message (otherwise baby_today). A fever at 90 days or more: baby_today;
    - baby_unwell: baby_today ("your baby needs to be checked today") instead of "your nurse will call".

    gate_baby_911=False restores the round-3 behaviour (a quote alone sends the baby 911
    message), and danger_floor=False the round-3 danger-sign rule (red only if the model said
    red). They exist only so the catch-rate report can measure these changes; never in use.
    """
    needs = set(out.needs)
    has_quote = bool(out.evidence)
    confident = out.confidence >= min_confidence
    tier, actions, notes = out.tier, [], []
    sure = out.tier == RED and confident and has_quote
    feared_only = False
    if needs & CRISIS_NEEDS:
        tier = RED
        sleep_only = (needs & CRISIS_NOW_NEEDS == {"psychosis"} and has_quote
                      and all(only_sleep_loss(e) for e in out.evidence))
        if sleep_only:
            # Round 7 review: not sleeping for days is not psychosis on its own; never the 911-now message.
            # The 9-8-8 message stays (round 6 sent it for any model psychosis). CLINICAL: pending sign-off.
            notes.append("Model reported psychosis, but its only quote is not sleeping for days: "
                         "9-8-8 message, no 911-now message")
        elif needs & CRISIS_NOW_NEEDS and sure:
            actions.append("crisis_now")
        elif needs & CRISIS_NOW_NEEDS:
            why = ("tier " + out.tier) if out.tier != RED else ("low confidence" if not confident else "no quote")
            notes.append(f"Model reported {', '.join(sorted(needs & CRISIS_NOW_NEEDS))} ({why}): "
                         "9-8-8 message, no 911-now message on a guess")
        if "self_harm" in needs or "crisis_now" not in actions:
            actions.append("crisis")
    states = None
    if needs & FEARABLE_BABY_NEEDS and gate_baby_911 and baby_quote_check:
        reported, feared = _arrest_quotes(out.evidence, reply, out._check)
        states = _arrest_quotes(out.evidence, reply, out._check, _BABY_STATE)
        if (feared or states[1]) and not reported and not states[0]:
            # A fear that it might happen, not a report: not a need (round 7). baby_urgent and
            # baby_unwell are dropped only when every quote is that fear ("green vomit" stays).
            every_quote = set(out.evidence) <= set(feared) | set(states[1])
            dropped = {"baby_emergency"} | ({"baby_urgent", "baby_unwell"} if every_quote else set())
            if needs & dropped:
                feared_only = True
                notes.append("Model reported " + ", ".join(sorted(needs & dropped)) + ", but her words are a fear "
                             "that something might happen: no baby message; nurse to read")
                needs -= dropped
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
        elif sure and (not baby_quote_check or baby_state_quoted(out.evidence, reply, out._check)):
            actions.append("baby_emergency")
        elif sure and (states[0] if states is not None else any(_BABY_STATE.search(normalize(e)) for e in out.evidence)):
            # Round 7: about the baby's breathing or waking, without an arrest word ("breathing fast").
            actions.append("baby_ed")
            notes.append("Model reported a baby emergency; her words describe the baby's breathing or waking "
                         "but not an arrest: emergency department message, not 911")
        else:
            actions.append("nurse_will_call")
            why = (("tier " + out.tier) if out.tier != RED else "low confidence" if not confident
                   else "no quote" if not has_quote else "no quote describing the baby's breathing, colour or waking")
            notes.append(f"Model reported a baby emergency ({why}); nurse to call, no 911 message on a guess")
    if needs & BABY_NEEDS:
        tier = RED
        wanted = baby_message(baby_age_days, urgent="baby_urgent" in needs)
        if wanted == "baby_ed" and not sure:
            wanted = "baby_today"
            why = ("tier " + out.tier) if out.tier != RED else ("low confidence" if not confident else "no quote")
            notes.append(f"Model reported a baby who needs care now ({why}): checked today, "
                         "no emergency department message on a guess")
        actions.append(wanted)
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
    if nurse_today and "baby_unwell" in needs:
        tier = RED
        actions.append("baby_today")
    if nurse_today and "needs_nurse_today" in needs:
        tier = RED
        actions.append("nurse_will_call")
    if feared_only and not actions and tier == RED and out.writer != "someone_else":
        tier = YELLOW     # the model's red came from the fear alone
    if out.writer == "someone_else":
        # Round 7: someone else wrote about her. At least red and a nurse call; a crisis is third_party_crisis
        # (911 now, to the person with her) when the model is sure, else 9-8-8 as before.
        # CLINICAL: pending sign-off (round 7 audit).
        tier = RED
        notes.append(WRITTEN_BY_SOMEONE_ELSE + " (Granite)")
        if sure and {"crisis", "crisis_now"} & set(actions):
            actions = [a for a in actions if a not in ("crisis", "crisis_now")] + ["third_party_crisis"]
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
    baby_age: int | None = None,
) -> TriageOutcome:
    """`baby_age`: the baby's age in days when the message arrived (default: from her record and the clock).
    It decides the message for the baby's fever (rules and model alike)."""
    clinical = get_settings().clinical
    language = detect_language(reply, mother["language"])
    if baby_age is None:
        baby_age = baby_age_days(conn, mother)

    # Rules (or parsed answers)
    rule = _structured_rules(structured) if structured else apply_rules(reply, baby_age)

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
            model_tier, ai_actions, notes = model_action(out, clinical.min_model_confidence, reply=reply,
                                                         baby_age_days=baby_age)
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
    writer = "someone_else" if rule.writer == "someone_else" or (
        model_output is not None and verdict.output.writer == "someone_else") else "mother"
    if rule.writer == "someone_else" and {"crisis", "crisis_now"} & candidates:
        # A writer phrase ("this is her husband"): Granite's crisis goes to the person with her (round 7).
        candidates = (candidates - {"crisis", "crisis_now"}) | {"third_party_crisis"}
    if final == RED:
        candidates.add("nurse_will_call")
    elif final == YELLOW:
        candidates.add("review")
    actions = [a for a in ACTIONS if a in candidates]
    action = actions[0] if actions else None

    screen_needs = ((["mood"] if screen_tier != GREEN else [])
                    + (["self_harm"] if {"crisis", "crisis_now"} & set(screen_actions) else []))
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
            reason = _reason(actions, sent, [n for n in needs if n != "blood_pressure"], screen_evidence, safety_note)
            readings = [h.matched for h in rule.hits if h.category == "blood_pressure"]
            if readings:
                # Round 7: quoted, never interpreted. CLINICAL: pending sign-off (round 7 audit).
                reason = merge_reasons(reason, "Blood pressure reading reported: "
                                       + ", ".join(dict.fromkeys(readings)) + " (not interpreted)")
            if writer == "someone_else" and "third_party_crisis" not in sent:
                reason += "; " + WRITTEN_BY_SOMEONE_ELSE
            call_note = call_instruction(reply) if structured is None else None
            if call_note:
                reason += f'; Call note: "{call_note}"'      # round 7: e.g. "never call at night"
            escalate(conn, mother["id"], final, reason)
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
    needs_set = set(needs)
    # Round 7 queue reasons. CLINICAL: pending sign-off (round 7 audit).
    now = [label for need, label in (("psychosis", "Possible postpartum psychosis"),
                                     ("harm_baby", "Harm-to-baby concern"),
                                     ("self_harm", "Self-harm plan or intent")) if need in needs_set]
    crisis_now = "; ".join(now or ["Crisis"]) + " (911 message sent)"
    thoughts = [label for need, label in (("self_harm", "Self-harm thoughts"), ("harm_baby", "Harm-to-baby thoughts"),
                                          ("psychosis", "Possible postpartum psychosis")) if need in needs_set]
    crisis = "; ".join(thoughts or ["Self-harm thoughts"]) + " (9-8-8 sent)"
    labels = {"baby_emergency": "Baby emergency reported (911 message sent)",
              "crisis_now": crisis_now,
              "third_party_crisis": "Reported by someone else (911 message sent)",
              "crisis": crisis,
              "emergency": "Danger sign reported (emergency message sent)",
              "baby_ed": "Baby needs emergency care (emergency department message sent)",
              "baby_today": "Baby needs a check today (message sent)"}
    named = [labels[a] for a in ACTIONS if a in labels and a in sent]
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
