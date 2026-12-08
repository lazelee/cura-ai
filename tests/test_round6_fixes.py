"""Round 6: rules brought up to the English concepts in French, Spanish and Chinese, and the
model changes (nurse-today needs, a separate self-harm check, quote checks)."""

from __future__ import annotations

import pytest

from cura import scenarios
from cura.triage.rules import apply_rules


# --- 1. Rules: the same concepts in every language ----------------------------------------------

@pytest.mark.parametrize("text, action", [
    # self-harm, passive and indirect
    ("I wish I was dead", "crisis"),
    ("j'ai des idées noires depuis une semaine", "crisis"),
    ("je suis tannée de vivre", "crisis"),
    ("Parfois je me dis que mon bébé serait mieux sans moi", "crisis"),
    ("No tengo razón para vivir", "crisis"),
    ("a veces tengo ganas de desaparecer", "crisis"),
    ("todos estarían mejor sin mí", "crisis"),
    ("有时候觉得活着没意义", "crisis"),
    ("要是能一睡不醒就好了", "crisis"),
    ("我把藥都攢起來了", "crisis_now"),                 # Traditional characters; saved pills: round 7 crisis_now
    # harm to the baby (round 7: crisis_now)
    ("j'ai peur de secouer le bébé", "crisis_now"),
    ("a veces quiero sacudir al bebé", "crisis_now"),
    # danger signs
    ("j'ai perdu connaissance dans la douche", "emergency"),
    ("me desmayé en la cocina", "emergency"),
    ("早上在厕所晕过去了", "emergency"),
    ("I have chest pressure when I lie down", "emergency"),
    ("j'ai le souffle court juste à marcher", "emergency"),
    ("me cuesta respirar", "emergency"),
    ("胸口好悶", "emergency"),                          # Traditional 悶
    ("one leg is bigger than the other", "emergency"),
    ("una pierna más gruesa que la otra", "emergency"),
    ("腿红肿，走路疼", "emergency"),
    ("la plaie suinte depuis hier", "emergency"),
    ("creo que la cesárea está infectada", "emergency"),
    ("伤口发炎了", "emergency"),
    ("I keep seeing flashing lights", "emergency"),
    ("j'ai la vue brouillée", "emergency"),
    ("veo estrellitas y me duele la cabeza", "emergency"),
    ("头痛欲裂", "emergency"),
])
def test_r6_1_same_concepts_in_every_language(text, action):
    assert apply_rules(text).action == action, text


@pytest.mark.parametrize("text", [
    "I could sleep forever lol",
    "I collapsed on the couch after the feed",
    "I'm out of breath chasing the toddler",
    "le bébé dort mieux sans moi dans la chambre",
    "je vois des points rouges sur sa peau",
    "estoy mejor sin mi suegra en casa",
    "tengo que terminar con todo el papeleo",
    "veo manchas en su piel",
    "mi bebé es mi razón para vivir",
    "家里存了些退烧药",
    "我怕晚上一起睡会闷死宝宝",
    "我有癫痫病史，不过一直控制得很好",
])
def test_r6_1_idioms_and_everyday_phrases_do_not_send_a_safety_message(text):
    assert apply_rules(text).action not in ("crisis", "emergency", "baby_emergency"), text


def test_r6_1_the_demo_stories_are_still_ai_only():
    for text in (scenarios.LUCIA_TEXT, scenarios.CAMILLE_TEXT):
        assert apply_rules(text).hits == [], text


# --- 2-4. The model side: nurse-today needs, the self-harm check, the baby quote check -----------

import json  # noqa: E402

from cura.triage import models  # noqa: E402
from cura.triage.models import ClassifierOutput, result_from_raw  # noqa: E402
from cura.triage.pipeline import model_action  # noqa: E402


def _out(tier, needs=(), confidence=0.9, evidence=()):
    return ClassifierOutput(tier=tier, needs=list(needs), confidence=confidence, evidence=list(evidence))


@pytest.mark.parametrize("need,action", [("baby_unwell", "baby_today"), ("needs_nurse_today", "nurse_will_call")])
def test_r6_2_nurse_today_needs_are_red(need, action):
    # Round 7: baby_unwell sends "your baby needs to be checked today" instead of "your nurse will call".
    tier, actions, _ = model_action(_out("yellow", [need]), 0.6)
    assert tier == "red" and actions == [action]


def test_r6_2_nurse_today_with_a_crisis_need_keeps_the_crisis_message():
    tier, actions, _ = model_action(_out("red", ["needs_nurse_today", "self_harm"]), 0.6)
    assert tier == "red" and actions[0] == "crisis"


def test_r6_3_the_check_adds_self_harm_with_her_own_words():
    reply = "Baby is great, we went to the park. Some nights I wish I could just not wake up."
    main = json.dumps({"tier": "green", "needs": [], "confidence": 0.9, "evidence": []})
    check = json.dumps({"quote": "I wish I could just not wake up", "kind": "wish_to_die"})
    out = result_from_raw(json.dumps({"main": main, "self_harm_check": check}), reply, "m").output
    assert out.tier == "red" and "self_harm" in out.needs and "I wish I could just not wake up" in out.evidence


def test_r6_3_the_check_needs_a_real_quote_and_never_lowers_anything():
    reply = "Everything is fine"
    main = json.dumps({"tier": "yellow", "needs": ["mood"], "confidence": 0.8, "evidence": []})
    check = json.dumps({"quote": "I want to die", "kind": "wish_to_die"})   # not in the reply
    out = result_from_raw(json.dumps({"main": main, "self_harm_check": check}), reply, "m").output
    assert out.tier == "yellow" and out.needs == ["mood"]
    no = json.dumps({"quote": "", "kind": "none"})
    red = json.dumps({"tier": "red", "needs": ["bleeding"], "confidence": 0.9, "evidence": ["fine"]})
    out = result_from_raw(json.dumps({"main": red, "self_harm_check": no}), reply, "m").output
    assert out.tier == "red" and out.needs == ["bleeding"]


def test_r6_3_harm_to_the_baby_from_the_check_is_harm_baby():
    reply = "sometimes I think about shaking him when he won't stop"
    main = json.dumps({"tier": "yellow", "needs": ["mood"], "confidence": 0.8, "evidence": []})
    check = json.dumps({"quote": "I think about shaking him", "kind": "harm_baby"})
    out = result_from_raw(json.dumps({"main": main, "self_harm_check": check}), reply, "m").output
    assert out.tier == "red" and "harm_baby" in out.needs


def test_r6_3_older_cached_answers_and_a_broken_check_still_work():
    reply = "I have a fever"
    main = json.dumps({"tier": "red", "needs": ["fever"], "confidence": 0.9, "evidence": ["I have a fever"]})
    assert result_from_raw(main, reply, "m").output.needs == ["fever"]                  # round-5 cache format
    broken = json.dumps({"main": main, "self_harm_check": "not json"})
    assert result_from_raw(broken, reply, "m").output.needs == ["fever"]
    missing = json.dumps({"main": main, "self_harm_check": None})
    assert result_from_raw(missing, reply, "m").output.needs == ["fever"]


@pytest.mark.parametrize("kind, quote", [
    ("overwhelmed", "I can't do this I can't do this"),
    ("body_symptom", "I can't breathe"),
    ("fear", "I'm scared she'll stop breathing"),
    ("someone_else", "My husband hits me when the baby cries"),
])
def test_r6_3_overwhelm_symptoms_and_fear_add_nothing(kind, quote):
    reply = f"{quote}, please call"
    main = json.dumps({"tier": "red", "needs": ["needs_nurse_today"], "confidence": 0.9, "evidence": [quote]})
    check = json.dumps({"quote": quote, "kind": kind})
    out = result_from_raw(json.dumps({"main": main, "self_harm_check": check}), reply, "m").output
    assert out.needs == ["needs_nurse_today"], kind


def test_r6_3_a_yes_no_answer_from_the_first_version_of_the_check_adds_nothing():
    reply = "I can't breathe"
    main = json.dumps({"tier": "red", "needs": ["breathing_chest"], "confidence": 0.9, "evidence": [reply]})
    old = json.dumps({"self_harm": True, "harm_baby": False, "quote": reply})
    assert result_from_raw(json.dumps({"main": main, "self_harm_check": old}), reply, "m").output.needs == ["breathing_chest"]


def test_r6_3_the_check_can_be_turned_off_to_measure_it(monkeypatch):
    monkeypatch.setattr(models, "USE_SELF_HARM_CHECK", False)
    reply = "I wish I could not wake up"
    main = json.dumps({"tier": "green", "needs": [], "confidence": 0.9, "evidence": []})
    check = json.dumps({"quote": "I wish I could not wake up", "kind": "wish_to_die"})
    assert result_from_raw(json.dumps({"main": main, "self_harm_check": check}), reply, "m").output.tier == "green"


@pytest.mark.parametrize("quote, action", [
    ("she's not breathing", "baby_emergency"),
    ("il est tout mou", "baby_emergency"),
    ("la bebé no despierta", "baby_emergency"),
    ("宝宝嘴唇发紫", "baby_emergency"),
    ("she keeps twitching and jerking", "baby_emergency"),
    ("mi bb se puso gris y no reaciona", "baby_emergency"),
    ("no para de temblar de un brazo, como sacudidas", "baby_emergency"),
    ("宝宝一直抽，手脚停不下来", "baby_emergency"),
    ("宝宝不喘气了", "baby_emergency"),
    ("says someone wants to hurt the baby", "nurse_will_call"),
    ("说有人要害宝宝", "nurse_will_call"),
])
def test_r6_4_the_baby_911_message_needs_a_quote_about_the_baby(quote, action):
    tier, actions, notes = model_action(_out("red", ["baby_emergency"], evidence=[quote]), 0.6)
    assert tier == "red" and actions[0] == action, quote


def test_r6_4_psychosis_reported_with_the_baby_keeps_the_crisis_message():
    out = _out("red", ["psychosis", "baby_emergency"], evidence=["说有人要害宝宝"])
    tier, actions, _ = model_action(out, 0.6)
    assert actions[0] == "crisis_now" and "baby_emergency" not in actions      # round 7: psychosis is crisis_now
