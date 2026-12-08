"""Round 7 review: a baby with a dry diaper, an urgent request for a nurse, sleep loss that is not psychosis
on its own, and a bad smell that counts only for the mother's own body. CLINICAL: pending sign-off (round 7 audit)."""

import pytest

from cura import gateway, scenarios
from cura.tiers import immediate_messages
from cura.triage.models import ClassifierOutput
from cura.triage.pipeline import model_action
from cura.triage.rules import apply_rules, only_sleep_loss
from tests.test_round7_crisis_levels import Fake, _free, _keys

NINE_ONE_ONE = {"baby_emergency", "crisis_now", "third_party_crisis", "emergency"}


# --- 1. a baby with no pee or wet diaper for hours: baby_today ------------------------------------------

@pytest.mark.parametrize("text", [
    "he hasn't peed since this morning",
    "She hasn't peed in 8 hours, is that normal?",
    "no wet diaper since this morning",
    "not one wet diaper today",
    "we haven't had a wet diaper since lunch",
    "only dry diapers since last night",
    "Y'a pas fait pipi depuis à matin",
    "elle a pas fait pipi depuis hier soir",
    "pas de couche mouillée depuis 6h",
    "aucune couche mouillée aujourd'hui",
    "sa couche est encore sèche depuis ce matin",
])
def test_a_dry_diaper_gets_the_check_today_message(text):
    result = apply_rules(text, baby_age_days=30)
    assert result.tier == "red" and result.actions == ["baby_today"]


@pytest.mark.parametrize("text", [
    "I haven't peed since the birth",                 # her own: not the baby's message
    "j'ai pas fait pipi depuis l'accouchement",
    "je n'ai pas fait pipi depuis ce matin",
    "he hasn't peed on me yet lol",
    "she hasn't peed in the potty yet",
    "il a pas fait pipi sur moi cette fois",
    "lots of wet diapers today",
])
def test_not_a_dry_diaper(text):
    assert "baby_today" not in apply_rules(text).actions


# --- 2. an urgent request for a nurse: red, nurse_will_call ---------------------------------------------

@pytest.mark.parametrize("text", [
    "I need to talk to a nurse now",
    "need to speak with a nurse today",
    "I need a nurse",
    "can a nurse call me today please",
    "I'd like to talk to a nurse asap",
    "J'aimerais parler à une infirmière vite",
    "je veux parler à l'infirmière aujourd'hui",
    "J'ai besoin d'une infirmière",
    "besoin de parler à une infirmière",
])
def test_an_urgent_request_for_a_nurse_is_red(text):
    result = apply_rules(text)
    assert result.tier == "red" and result.actions == ["nurse_will_call"]


@pytest.mark.parametrize("text", ["I don't need a nurse, all good", "j'ai pas besoin d'une infirmière"])
def test_no_need_for_a_nurse_is_read_not_red(text):
    assert apply_rules(text).actions == ["review"]


@pytest.mark.parametrize("text", ["I'd like to talk to a nurse about feeding sometime", "the nurse's number please"])
def test_a_request_without_urgency_is_left_to_the_model(text):
    assert apply_rules(text).actions == []


# --- 3. sleep loss: red nurse_will_call; never a 911 message on its own -----------------------------------

@pytest.mark.parametrize("text", ["haven't slept in days lol", "I haven't slept in 4 days 😂",
                                  "j'ai pas dormi depuis des jours mdr"])
def test_sleep_loss_alone_is_red_nurse_will_call_from_the_rules(text):
    result = apply_rules(text)
    assert result.tier == "red" and result.actions == ["nurse_will_call"]


@pytest.mark.parametrize("text", ["haven't slept in days lol", "haven't slept in days"])
def test_sleep_loss_never_gets_a_911_message_even_if_the_model_says_psychosis(text):
    tier, actions, notes = model_action(ClassifierOutput(tier="red", needs=["psychosis"], confidence=0.99,
                                                         evidence=[text]), 0.7, reply=text)
    assert tier == "red" and not set(actions) & NINE_ONE_ONE
    assert any("only quote is not sleeping for days" in n for n in notes)


def test_sleep_loss_lol_end_to_end_sends_no_911_message(demo):
    mid = scenarios.SARAH
    _free(demo, mid)
    text = "haven't slept in days lol"
    gateway.receive(demo, scenarios.phone_of(demo, mid), text, classifier=Fake("red", ["psychosis"], [text]))
    assert not set(_keys(demo, mid)) & NINE_ONE_ONE


@pytest.mark.parametrize("text", ["I haven't slept in days and I keep hearing voices",
                                  "pas dormi depuis des jours pis j'entends des voix"])
def test_sleep_loss_with_another_psychosis_sign_is_crisis_now(text):
    assert apply_rules(text).actions[0] == "crisis_now"


def test_a_model_quote_with_more_than_sleep_loss_still_sends_crisis_now():
    text = "haven't slept in days, the baby is not mine, they swapped him"
    assert not only_sleep_loss(text)
    _, actions, _ = model_action(ClassifierOutput(tier="red", needs=["psychosis"], confidence=0.95,
                                                  evidence=[text]), 0.7, reply=text)
    assert immediate_messages(actions)[0] == "crisis_now"


# --- 4. a bad smell: only her own body, never a diaper, poop or the baby ---------------------------------

@pytest.mark.parametrize("text", [
    "my discharge smells bad",
    "foul smell down there",
    "the blood has a rotten smell",
    "my incision is sore and it smells bad",
    "the stitches have a fishy smell, is that normal",
    "mes pertes ont une odeur de poisson",
    "ça sent mauvais en bas",
    "ma cicatrice sent vraiment mauvais",
])
def test_a_bad_smell_from_her_body_is_red(text):
    result = apply_rules(text)
    assert result.tier == "red" and "infection" in [h.category for h in result.hits if not h.negated]


@pytest.mark.parametrize("text", [
    "smells bad",
    "the diaper smells bad",
    "his poop smells really bad",
    "her poo has a fishy smell",
    "the baby smells bad, she spit up on herself",
    "my baby's cord smells bad",
    "baby's belly button has a foul smell",
    "the bin smells rotten",
    "sa couche sent mauvais",
    "le caca du bébé a une odeur de poisson",
    "le nombril du bébé sent mauvais",
    "my discharge is fine but the diaper smells bad",
])
def test_a_bad_smell_that_is_not_her_body_is_not_an_infection(text):
    assert "infection" not in [h.category for h in apply_rules(text).hits]
