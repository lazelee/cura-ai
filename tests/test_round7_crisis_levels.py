"""Round 7, task 4: three crisis levels, 811 first in Spanish and Mandarin, item 9 on Day 3 and Day 7."""

import pytest

from cura import clock, gateway, queue, scenarios, schedule
from cura.tiers import immediate_messages
from cura.triage.models import ClassifierOutput, ClassifierResult
from cura.triage.pipeline import model_action
from cura.triage.rules import apply_rules
from tests.conftest import messages, render


class Fake:
    model_name = "fake-granite-for-tests"

    def __init__(self, tier, needs, evidence, confidence=0.95):
        self.out = ClassifierOutput(tier=tier, needs=needs, confidence=confidence, evidence=evidence)

    def classify(self, reply, question, language):
        return ClassifierResult(self.out.model_copy(), self.model_name)


def _out(tier, needs, evidence=("x",), confidence=0.95):
    return ClassifierOutput(tier=tier, needs=list(needs), confidence=confidence, evidence=list(evidence))


def _free(conn, mother_id):
    conn.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (mother_id,))


def _keys(conn, mother_id):
    return [m["template_key"] for m in messages(conn, mother_id)]


# --- which level ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("needs,action", [
    (["psychosis"], "crisis_now"),
    (["harm_baby"], "crisis_now"),
    (["self_harm"], "crisis"),
    (["self_harm", "psychosis"], "crisis_now"),
])
def test_model_crisis_levels(needs, action):
    tier, actions, _ = model_action(_out("red", needs), 0.7)
    assert tier == "red" and actions[0] == action
    assert immediate_messages(actions) == [action]       # never crisis_now and crisis together


@pytest.mark.parametrize("out", [_out("yellow", ["psychosis"]), _out("red", ["harm_baby"], confidence=0.3),
                                 _out("red", ["psychosis"], evidence=())])
def test_a_guess_gets_988_not_the_911_now_message(out):
    tier, actions, notes = model_action(out, 0.7)
    assert (tier, actions) == ("red", ["crisis"])
    assert any("no 911-now message on a guess" in n for n in notes)


@pytest.mark.parametrize("text,action", [
    ("I'm going to kill myself tonight", "crisis_now"),
    ("I have a plan to take all my pills", "crisis_now"),
    ("I've been saving up my pills", "crisis_now"),
    ("je vais en finir ce soir", "crisis_now"),
    ("voy a matarme esta noche", "crisis_now"),
    ("我今晚就想自杀", "crisis_now"),
    ("I'm scared I'll shake the baby", "crisis_now"),
    ("I want to die", "crisis"),
    ("sometimes I wish I would never wake up", "crisis"),
    ("I'm not going to kill myself, just so tired", "crisis"),       # negated intent: still red and 9-8-8
    ("I would never hurt my baby but I keep picturing it", "crisis"),
])
def test_rule_crisis_levels(text, action):
    result = apply_rules(text)
    assert result.tier == "red" and result.action == action


@pytest.mark.parametrize("text", ["I have a plan for bedtime tonight", "tengo un plan para el fin de semana",
                                  "j'ai un plan pour la sieste"])
def test_ordinary_plans_are_not_crisis(text):
    assert apply_rules(text).actions == []


def test_one_911_message_then_the_baby_message():
    assert immediate_messages({"crisis_now", "emergency", "crisis"}) == ["crisis_now"]
    assert immediate_messages({"crisis_now", "baby_ed"}) == ["crisis_now", "baby_ed"]
    assert immediate_messages({"baby_emergency", "crisis_now"}) == ["baby_emergency"]
    assert immediate_messages({"emergency", "crisis"}) == ["emergency", "crisis"]
    assert immediate_messages({"third_party_crisis", "crisis"}) == ["third_party_crisis"]


# --- end to end -----------------------------------------------------------------------------------------

def test_camilles_passive_thoughts_stay_crisis_not_crisis_now(demo):
    mid = scenarios.CAMILLE
    _free(demo, mid)
    text = scenarios.CAMILLE_TEXT
    gateway.receive(demo, scenarios.phone_of(demo, mid), text, classifier=Fake("red", ["self_harm"], [text]))
    keys = _keys(demo, mid)
    assert "crisis" in keys and "crisis_now" not in keys
    assert queue.open_item(demo, mid)["reason"].startswith("Self-harm thoughts (9-8-8 sent)")


def test_psychosis_sends_crisis_now_and_names_it_in_the_queue(demo):
    mid = scenarios.SARAH
    _free(demo, mid)
    text = "the baby isn't mine, someone swapped him at the hospital"         # no rule phrase: Granite alone
    assert apply_rules(text).actions == []
    gateway.receive(demo, scenarios.phone_of(demo, mid), text, classifier=Fake("red", ["psychosis"], [text]))
    assert _keys(demo, mid)[-1] == "crisis_now"
    assert queue.open_item(demo, mid)["reason"].startswith("Possible postpartum psychosis (911 message sent)")


def test_a_rule_caught_plan_goes_first_in_its_neutral_wording(demo):
    mid = scenarios.SARAH
    _free(demo, mid)
    gateway.receive(demo, scenarios.phone_of(demo, mid), "I'm going to kill myself tonight")
    keys = _keys(demo, mid)
    assert "crisis_now_neutral" in keys and "crisis_neutral" not in keys
    item = queue.open_item(demo, mid)
    assert item["tier"] == "red" and "(911 message sent)" in item["reason"]


def test_the_crisis_message_after_hours_names_the_next_opening(demo):
    mid = scenarios.CAMILLE
    _free(demo, mid)
    clock.set_now(demo, clock.to_local(clock.now(demo)).replace(hour=21))
    text = scenarios.CAMILLE_TEXT
    gateway.receive(demo, scenarios.phone_of(demo, mid), text, classifier=Fake("red", ["self_harm"], [text]))
    last = messages(demo, mid)[-1]
    assert last["template_key"] == "crisis_after_hours"
    assert "jusqu'à jeudi à 8 h 30" in last["body"] and "9-8-8" in last["body"]


# --- the messages ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("key", ["crisis", "crisis_after_hours", "crisis_now", "crisis_neutral", "crisis_now_neutral"])
@pytest.mark.parametrize("lang,word,may", [("es", '"Spanish"', "puede que"), ("zh", "“Mandarin”", "可能")])
def test_spanish_and_mandarin_put_811_first_and_say_may(key, lang, word, may):
    text = render(key, lang)
    assert text.index("811") < text.index("9-8-8") and may in text and word in text


def test_the_english_texts_are_the_briefs():
    assert render("crisis_now", "en") == ("Please get help now. Call 911 or have someone take you to emergency. "
                                         "Ask someone to stay with you and the baby. You can also call or text "
                                         "9-8-8 any time.")
    assert render("crisis", "en").endswith("If you might act on these thoughts, call 911 now. A nurse will call you today.")
    assert render("third_party_crisis", "en") == ("Thank you for telling us. Please call 911 now. Stay with her "
                                                 "and don't leave her alone with the baby.")


# --- item 9 on Day 3 and Day 7 ---------------------------------------------------------------------------

def test_day_3_and_day_7_ask_item_9():
    assert schedule.STEPS["danger_signs"] == ["danger_signs", "mood_5", "open_question"]


def test_a_day_3_check_in_asks_item_9_with_a_one_line_intro_and_2_is_crisis(demo):
    mid = scenarios.LUCIA                                  # baby 5 days old: the Day 3 check-in
    phone = scenarios.phone_of(demo, mid)
    clock.advance(demo, minutes=1)
    gateway.receive(demo, phone, "0")
    out = messages(demo, mid)
    assert [m["template_key"] for m in out[-2:]][0] == "mood_intro_one"
    assert out[-1]["step_key"] == "mood_5"
    clock.advance(demo, minutes=1)
    gateway.receive(demo, phone, "2")
    assert "crisis" in _keys(demo, mid)
    assert queue.open_item(demo, mid)["tier"] == "red"


def test_a_day_3_item_9_of_1_goes_on_to_the_open_question(demo):
    mid = scenarios.LUCIA
    phone = scenarios.phone_of(demo, mid)
    for answer in ("0", "1"):
        clock.advance(demo, minutes=1)
        gateway.receive(demo, phone, answer)
    assert messages(demo, mid)[-1]["step_key"] == "open_question"
