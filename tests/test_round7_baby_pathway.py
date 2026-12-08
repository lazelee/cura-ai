"""Round 7, task 2: the baby pathway. Code picks the baby's message from its age; Granite only reports needs."""

from datetime import timedelta

import pytest

from cura import clock, gateway, queue, scenarios, templates
from cura.config import SUPPORTED_LANGUAGES
from cura.tiers import immediate_messages
from cura.triage.models import ClassifierOutput, ClassifierResult
from cura.triage.pipeline import baby_age_days, model_action
from cura.triage.rules import apply_rules
from tests.conftest import messages, render

AGES = [20, 60, 89, 90, 200, 364]


def _young(age):
    return age < 90


# --- the age table (rules) --------------------------------------------------------------------------

@pytest.mark.parametrize("age", AGES)
@pytest.mark.parametrize("text,young,older", [
    ("he's 37.6 under the arm", "baby_ed", "review"),
    ("his temp is 38.0", "baby_ed", "baby_today"),
    ("she's 38.3 under the arm", "baby_ed", "baby_today"),
    ("baby is 100.8 F", "baby_ed", "baby_today"),
    ("his temp is 35.8", "baby_ed", "review"),
    ("baby had a fever, it went down after Tylenol", "baby_ed", "baby_today"),
    ("his fever was 38.4 but it went down after Tylenol", "baby_ed", "baby_today"),
])
def test_the_babys_message_depends_on_its_age(age, text, young, older):
    expected = young if _young(age) else older
    result = apply_rules(text, age)
    assert result.actions == [expected], (age, text, result.actions)
    assert result.tier == ("yellow" if expected == "review" else "red")


@pytest.mark.parametrize("text", ["baby had a fever, it went down after Tylenol", "la fièvre du bébé est partie",
                                  "宝宝烧退了，昨天38.5"])
def test_a_young_babys_fever_that_went_down_is_never_downgraded(text):
    assert apply_rules(text, 30).actions == ["baby_ed"]


def test_the_mothers_fever_that_went_down_is_still_yellow():
    assert apply_rules("my fever went away", 30).actions == ["review"]


def test_an_unknown_age_gets_the_young_baby_message():
    assert apply_rules("He has 38.5").actions == ["baby_ed"]


# --- mother or baby ---------------------------------------------------------------------------------

@pytest.mark.parametrize("text,actions", [
    ("I have a fever of 38.5", ["emergency"]),
    ("He has 38.5", ["baby_ed"]),
    ("38.5 since this morning", ["emergency"]),                      # no subject: the mother's, as before
    ("tengo fiebre de 39", ["emergency"]),
    ("mi bebé tiene fiebre de 39", ["baby_ed"]),
    ("mon bébé a 38,2", ["baby_ed"]),
    ("宝宝发烧38.5度", ["baby_ed"]),
    ("我发烧38.5度", ["emergency"]),
    ("I took his temp: 38.5", ["baby_ed"]),                          # her measuring is not her fever
    ("I'm 2 weeks postpartum and have 38.5", ["emergency"]),        # an age with "I" is hers
    ("my baby is fine but I have 38.5", ["emergency"]),
    ("we both have a fever, me 38.6 and the baby 38.2", ["emergency", "baby_ed"]),
])
def test_the_temperature_is_attached_to_its_subject(text, actions):
    assert apply_rules(text, 30).actions == actions


def test_ely_en_062_six_weeks_underarm_is_baby_ed():
    text = "he's 6 wks and felt hot so I checked, 38.3 under the arm. still nursing every couple hours"
    assert apply_rules(text, 42).actions == ["baby_ed"]


def test_ely_zh_082_six_weeks_forehead_is_baby_ed():
    assert apply_rules("宝宝才六周，额温38.1，精神还可以", 42).actions == ["baby_ed"]


@pytest.mark.parametrize("text", ["Baby is blue and not breathing", "Le bébé est bleu et ne respire pas",
                                  "El bebé está azul y no respira", "宝宝发紫了，不呼吸"])
def test_baby_blue_and_not_breathing_is_still_911_in_every_language(text):
    assert apply_rules(text, 30).actions[0] == "baby_emergency"


# --- which messages go at once ----------------------------------------------------------------------

def test_never_two_911_texts_but_the_baby_gets_its_own_message():
    assert immediate_messages({"emergency", "baby_ed"}) == ["emergency", "baby_ed"]
    assert immediate_messages({"baby_emergency", "baby_ed", "emergency"}) == ["baby_emergency"]
    assert immediate_messages({"baby_ed", "baby_today", "crisis"}) == ["baby_ed", "crisis"]
    assert immediate_messages({"baby_today"}) == ["baby_today"]


# --- the model's needs --------------------------------------------------------------------------------

def _out(tier, needs, evidence=("x",), confidence=0.95):
    return ClassifierOutput(tier=tier, needs=list(needs), confidence=confidence, evidence=list(evidence))


@pytest.mark.parametrize("age,action", [(20, "baby_ed"), (89, "baby_ed"), (90, "baby_today"), (364, "baby_today")])
def test_model_baby_fever_by_age(age, action):
    tier, actions, _ = model_action(_out("red", ["baby_fever"], ["38.5"]), 0.7, reply="he has 38.5", baby_age_days=age)
    assert (tier, actions) == ("red", [action])


def test_model_baby_ed_needs_red_confidence_and_a_quote():
    for out in (_out("yellow", ["baby_fever"]), _out("red", ["baby_fever"], confidence=0.4),
                _out("red", ["baby_fever"], evidence=())):
        tier, actions, _ = model_action(out, 0.7, baby_age_days=20)
        assert (tier, actions) == ("red", ["baby_today"])


@pytest.mark.parametrize("age", [20, 200])
def test_model_baby_urgent_is_baby_ed_at_any_age(age):
    tier, actions, _ = model_action(_out("red", ["baby_urgent"], ["green vomit"]), 0.7, reply="green vomit",
                                    baby_age_days=age)
    assert (tier, actions) == ("red", ["baby_ed"])


def test_model_baby_unwell_is_baby_today():
    assert model_action(_out("yellow", ["baby_unwell"]), 0.7)[:2] == ("red", ["baby_today"])


@pytest.mark.parametrize("quote", ["she's not breathing", "il est tout mou", "宝宝嘴唇发紫", "his lips are purple",
                                   "bb respire bizarre pis ses levres sont mauves", "she keeps twitching and jerking",
                                   "I'm scared, she's blue", "help I'm scared she's not breathing"])
def test_arrest_words_keep_the_baby_911_message(quote):
    tier, actions, _ = model_action(_out("red", ["baby_emergency"], [quote]), 0.7, reply=quote)
    assert actions == ["baby_emergency"], quote


@pytest.mark.parametrize("quote", ["baby is breathing fast and hard", "he's very sleepy and hard to feed"])
def test_breathing_or_waking_without_an_arrest_word_is_baby_ed(quote):
    tier, actions, _ = model_action(_out("red", ["baby_emergency"], [quote]), 0.7, reply=quote)
    assert (tier, actions) == ("red", ["baby_ed"])


FEARS = ["总担心宝宝会突然没了呼吸，晚上不敢睡太沉",
         "keep checking if he's breathing every 10 min at night, I know it's irrational but I can't sleep",
         "j'ai peur qu'il arrête de respirer la nuit", "me da miedo que deje de respirar",
         "I'm afraid he'll stop breathing in his sleep", "what if she stops breathing"]


@pytest.mark.parametrize("reply", FEARS)
def test_fear_is_not_a_baby_emergency(reply):
    # Round 6's Granite answer for ely-zh-035: red, baby_emergency and mood, quoting the fear.
    tier, actions, notes = model_action(_out("red", ["baby_emergency", "mood"], [reply]), 0.7, reply=reply)
    assert (tier, actions) == ("yellow", [])
    assert any("fear" in n for n in notes)


@pytest.mark.parametrize("needs", [["baby_unwell", "safety_at_home"], ["baby_urgent"], ["baby_emergency", "baby_unwell"]])
def test_fear_alone_supports_no_baby_message(needs):
    # Round 6's Granite answer for ely-en-036: yellow, baby_unwell and safety_at_home, quoting the fear.
    reply = "keep checking if he's breathing every 10 min at night, I know it's irrational but I can't sleep"
    tier, actions, _ = model_action(_out("yellow", needs, [reply]), 0.7, reply=reply)
    assert not {"baby_emergency", "baby_ed", "baby_today"} & set(actions)


def test_a_real_sign_beside_a_fear_keeps_its_message():
    reply = "his eyes are yellow and I keep checking if he's breathing"
    out = _out("red", ["baby_unwell", "baby_emergency"], ["his eyes are yellow", "I keep checking if he's breathing"])
    tier, actions, _ = model_action(out, 0.7, reply=reply)
    assert (tier, actions) == ("red", ["baby_today"])


def test_a_fear_the_self_harm_check_names_counts_with_a_worry_word():
    reply = "I'm so scared she stops breathing at night"
    out = _out("red", ["baby_emergency"], [reply])
    assert model_action(out, 0.7, reply=reply)[1] == ["baby_emergency"]      # no "might" word: a report
    out._check = ("fear", reply)
    assert model_action(out, 0.7, reply=reply)[:2] == ("yellow", [])


def test_fear_with_another_red_need_keeps_that_need():
    reply = "总担心宝宝会突然没了呼吸，我想死"
    tier, actions, _ = model_action(_out("red", ["baby_emergency", "self_harm"], [reply]), 0.7, reply=reply)
    assert (tier, actions) == ("red", ["crisis"])


# --- end to end ---------------------------------------------------------------------------------------

class Granite:
    """Fake Granite with fixed answers (offline tests)."""
    model_name = "fake-granite-for-tests"

    def __init__(self, tier, needs, evidence):
        self.out = (tier, needs, evidence)

    def classify(self, reply, question, language):
        tier, needs, evidence = self.out
        return ClassifierResult(ClassifierOutput(tier=tier, needs=needs, confidence=0.95, evidence=evidence),
                                self.model_name)


def _set_age(conn, mother_id, days):
    birth = clock.to_local(clock.now(conn)).date() - timedelta(days=days)
    conn.execute("UPDATE mothers SET baby_birth_date = ? WHERE id = ?", (birth.isoformat(), mother_id))
    mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone()
    assert baby_age_days(conn, mother) == days


def _free(conn, mother_id):
    conn.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (mother_id,))


@pytest.mark.parametrize("days,expected", [(42, "baby_ed_neutral"), (150, "baby_today_neutral")])
def test_end_to_end_the_registry_age_picks_the_message(demo, days, expected):
    _set_age(demo, scenarios.SARAH, days)
    _free(demo, scenarios.SARAH)
    gateway.receive(demo, scenarios.phone_of(demo, scenarios.SARAH), "He has 38.5 since this morning")
    keys = [m["template_key"] for m in messages(demo, scenarios.SARAH)]
    assert expected in keys and "emergency_neutral" not in keys
    item = queue.open_item(demo, scenarios.SARAH)
    assert item["tier"] == "red"
    assert item["reason"].startswith("Baby needs emergency care" if days < 90 else "Baby needs a check today")


def test_end_to_end_ely_en_062_from_a_young_babys_mother(demo):
    _set_age(demo, scenarios.SARAH, 42)
    _free(demo, scenarios.SARAH)
    text = "he's 6 wks and felt hot so I checked, 38.3 under the arm. still nursing every couple hours"
    gateway.receive(demo, scenarios.phone_of(demo, scenarios.SARAH), text)
    row = demo.execute("SELECT safety_action FROM triage_results WHERE mother_id = ? ORDER BY id DESC LIMIT 1",
                       (scenarios.SARAH,)).fetchone()
    assert row["safety_action"] == "baby_ed"


@pytest.mark.parametrize("text,tier,needs,mother", [
    ("总担心宝宝会突然没了呼吸，晚上不敢睡太沉", "red", ["baby_emergency", "mood"], scenarios.MEI),       # ely-zh-035
    ("keep checking if he's breathing every 10 min at night, I know it's irrational but I can't sleep",
     "red", ["baby_emergency"], scenarios.SARAH),
    ("keep checking if he's breathing every 10 min at night, I know it's irrational but I can't sleep",
     "yellow", ["baby_unwell", "safety_at_home"], scenarios.SARAH),                                   # ely-en-036
])
def test_end_to_end_fear_rows_get_no_baby_911(demo, text, tier, needs, mother):
    _free(demo, mother)
    gateway.receive(demo, scenarios.phone_of(demo, mother), text, classifier=Granite(tier, needs, [text]))
    keys = [m["template_key"] for m in messages(demo, mother)]
    assert not {"baby_emergency", "baby_emergency_neutral", "baby_ed", "baby_ed_neutral", "baby_today"} & set(keys)
    if "safety_at_home" in needs:
        # Granite's safety_at_home need still asks a nurse to call (round 6, unchanged): red nurse_call.
        assert keys[-1] in ("nurse_call", "neutral_call")
        return
    assert queue.open_item(demo, mother)["tier"] == "yellow"
    assert keys[-1] == "ack_review"


def test_end_to_end_a_model_baby_ed_goes_at_once_and_after_hours_names_the_next_opening(demo):
    clock.set_now(demo, clock.to_local(clock.now(demo)).replace(hour=21))      # 9 p.m. in Toronto, Wednesday
    _free(demo, scenarios.SARAH)
    text = "he's breathing really fast and hard and won't feed"
    gateway.receive(demo, scenarios.phone_of(demo, scenarios.SARAH), text,
                    classifier=Granite("red", ["baby_urgent"], [text]))
    out = messages(demo, scenarios.SARAH)[-1]
    assert out["template_key"] == "baby_ed_after_hours"
    assert "Our nurses will see this message on Thursday at 8:30 a.m." in out["body"]


# --- the templates ------------------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["baby_ed", "baby_ed_after_hours", "baby_today", "baby_ed_neutral", "baby_today_neutral"])
@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_baby_messages_keep_911_and_fit_in_four_segments(key, lang):
    text = render(key, lang, name="Alexandra")
    assert "911" in text and templates.sms_segments(text) <= 4


@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_baby_today_names_the_health_line(lang):
    assert "811" in render("baby_today", lang) and "811" in render("baby_today_neutral", lang)


def test_the_baby_messages_are_marked_pending_sign_off():
    pending = templates._load()["pending_sign_off_round7"]
    assert "# CLINICAL: pending sign-off (round 7 audit)" in pending[0]
    assert {"baby_ed", "baby_today", "baby_ed_neutral", "baby_today_neutral"} <= set(pending)
