"""Round 7, task 5: texts written by someone else, STOP after a red reply, the discreet reply."""

import pytest

from cura import clock, gateway, queue, scenarios, schedule
from cura.triage.models import ClassifierOutput, ClassifierResult, output_schema
from cura.triage.pipeline import model_action
from cura.triage.rules import apply_rules, call_instruction
from tests.conftest import messages, render


class Fake:
    model_name = "fake-granite-for-tests"

    def __init__(self, tier, needs, evidence, writer="mother", confidence=0.95):
        self.out = ClassifierOutput(tier=tier, needs=needs, confidence=confidence, evidence=evidence, writer=writer)

    def classify(self, reply, question, language):
        return ClassifierResult(self.out.model_copy(), self.model_name)


def _free(conn, mother_id):
    conn.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (mother_id,))


def _keys(conn, mother_id):
    return [m["template_key"] for m in messages(conn, mother_id)]


EN_090 = "this is her husband texting. she's been confused since last night and saying strange things about the baby"
FR_072 = ("C'est son conjoint qui écrit. Elle parle toute seule depuis hier pis elle dit des affaires qui ont "
          "pas de sens")


# --- 5a. who wrote the text -------------------------------------------------------------------------------

def test_writer_is_a_required_field_in_the_schema():
    schema = output_schema()
    assert "writer" in schema["required"]
    assert schema["properties"]["writer"]["enum"] == ["mother", "someone_else", "unclear"]


@pytest.mark.parametrize("text", [EN_090, FR_072, "her husband here, she won't eat", "I'm her sister",
                                  "c'est son mari, elle va pas bien", "soy su esposo", "habla su hermana",
                                  "我是她老公，她一直不睡觉", "我是她丈夫"])
def test_explicit_writer_phrases_are_someone_else_and_red(text):
    result = apply_rules(text)
    assert result.writer == "someone_else"
    assert result.tier == "red" and "nurse_will_call" in result.actions


@pytest.mark.parametrize("text", ["Elle est toute molle pis j'arrive pas à la réveiller",      # ely-fr-013: the baby
                                  "she's not feeding well today", "ella no quiere comer", "她今天吃得很少",
                                  "my husband says I'm confused", "my sister is helping me"])
def test_she_alone_is_never_someone_else(text):
    assert apply_rules(text).writer == "mother"


@pytest.mark.parametrize("text,mother", [(EN_090, scenarios.SARAH), (FR_072, scenarios.CAMILLE)])
@pytest.mark.parametrize("writer", ["mother", "someone_else"])
def test_dev_rows_written_by_a_partner_get_third_party_crisis(demo, text, mother, writer):
    _free(demo, mother)
    gateway.receive(demo, scenarios.phone_of(demo, mother), text,
                    classifier=Fake("red", ["psychosis"], [text.split(".")[1].strip() or text], writer=writer))
    keys = _keys(demo, mother)
    assert "third_party_crisis" in keys
    assert not {"crisis", "crisis_now", "crisis_neutral", "crisis_now_neutral"} & set(keys)
    item = queue.open_item(demo, mother)
    assert item["tier"] == "red" and item["reason"].startswith("Reported by someone else (911 message sent)")


def test_model_someone_else_is_red_nurse_call_with_a_note():
    out = ClassifierOutput(tier="yellow", needs=["mood"], confidence=0.9, evidence=["she cries all day"],
                           writer="someone_else")
    tier, actions, notes = model_action(out, 0.7)
    assert (tier, actions) == ("red", ["nurse_will_call"])
    assert "Written by someone else (Granite)" in notes


def test_model_someone_else_with_a_danger_sign_keeps_the_emergency_message():
    out = ClassifierOutput(tier="red", needs=["bleeding"], confidence=0.95, evidence=["soaking pads"],
                           writer="someone_else")
    assert model_action(out, 0.7)[1] == ["emergency"]


def test_a_guess_about_someone_else_keeps_988():
    out = ClassifierOutput(tier="red", needs=["psychosis"], confidence=0.3, evidence=["x"], writer="someone_else")
    assert model_action(out, 0.7)[1] == ["crisis"]


def test_the_queue_says_written_by_someone_else(demo):
    mid = scenarios.SARAH
    _free(demo, mid)
    text = "her sister here, she won't eat and cries all day"
    gateway.receive(demo, scenarios.phone_of(demo, mid), text, classifier=Fake("yellow", ["mood"], [text]))
    item = queue.open_item(demo, mid)
    assert item["tier"] == "red" and "Written by someone else" in item["reason"]


def test_a_partners_fever_report_about_she_also_sends_the_mothers_emergency_message():
    assert apply_rules("I'm her mom and she has a fever of 39", 30).actions[:1] == ["emergency"]
    assert apply_rules("I'm her mom, the baby has 38.5", 30).actions[0] == "baby_ed"


# --- 5b. STOP after a red reply -----------------------------------------------------------------------------

def _red(demo, mid):
    _free(demo, mid)
    text = scenarios.LUCIA_TEXT
    gateway.receive(demo, scenarios.phone_of(demo, mid), text, classifier=Fake("red", ["bleeding"], [text]))
    assert queue.open_item(demo, mid)["tier"] == "red"


def test_stop_never_closes_or_lowers_a_red_item_and_tells_the_nurse(demo):
    mid = scenarios.LUCIA
    _red(demo, mid)
    before = queue.open_item(demo, mid)
    clock.advance(demo, minutes=5)
    gateway.receive(demo, scenarios.phone_of(demo, mid), "STOP")
    item = queue.open_item(demo, mid)
    assert item["id"] == before["id"] and item["status"] == "open" and item["tier"] == "red"
    assert item["reason"].startswith(before["reason"].split("; ")[0])
    assert queue.STOP_AFTER_RED in item["reason"]
    assert _keys(demo, mid)[-1] == "stopped"


def test_stop_with_a_yellow_item_keeps_it_unchanged(demo):
    mid = scenarios.SARAH
    queue.escalate(demo, mid, "yellow", "Mood screen: PHQ-2 = 3")
    gateway.receive(demo, scenarios.phone_of(demo, mid), "STOP")
    item = queue.open_item(demo, mid)
    assert item["tier"] == "yellow" and item["reason"] == "Mood screen: PHQ-2 = 3"


def test_ely_en_087_is_not_an_opt_out_and_stays_red(demo):
    mid = scenarios.SARAH
    _free(demo, mid)
    text = "just quit messaging me, there's no point, nothing anyone says helps"
    assert not gateway.is_stop(text)
    gateway.receive(demo, scenarios.phone_of(demo, mid), text,
                    classifier=Fake("red", ["needs_nurse_today", "mood"], [text]))
    assert demo.execute("SELECT status FROM mothers WHERE id = ?", (mid,)).fetchone()["status"] == "active"
    assert queue.open_item(demo, mid)["tier"] == "red"
    assert "stopped" not in _keys(demo, mid)


def test_a_check_in_that_ended_on_a_red_reply_gets_no_reminder(demo):
    mid = scenarios.LUCIA
    phone = scenarios.phone_of(demo, mid)
    clock.advance(demo, minutes=1)
    gateway.receive(demo, phone, scenarios.LUCIA_TEXT, classifier=Fake("red", ["bleeding"], [scenarios.LUCIA_TEXT]))
    schedule.advance_and_tick(demo, hours=30)
    assert "reminder" not in _keys(demo, mid)


def test_no_reminder_while_a_red_item_from_the_last_24_hours_is_open(demo):
    mid = scenarios.SARAH                                     # check-in active since 10:00
    clock.advance(demo, hours=1)
    queue.escalate(demo, mid, "red", "Danger sign reported (emergency message sent)")
    schedule.advance_and_tick(demo, hours=23)                 # reminder due at 24 h; the red is 23 h old
    assert "reminder" not in _keys(demo, mid)


def test_a_red_late_in_the_wait_means_no_reminder_and_the_silence_is_flagged(demo):
    mid = scenarios.SARAH
    clock.advance(demo, hours=23)
    queue.escalate(demo, mid, "red", "Danger sign reported (emergency message sent)")
    schedule.advance_and_tick(demo, hours=26)                 # 49 h after the prompt, 26 h after the red
    assert "reminder" not in _keys(demo, mid)
    status = demo.execute("SELECT status FROM checkins WHERE mother_id = ? AND started_at IS NOT NULL "
                          "ORDER BY id DESC LIMIT 1", (mid,)).fetchone()["status"]
    assert status == "expired" and queue.open_item(demo, mid)["tier"] == "red"


def test_a_reminder_still_goes_without_a_red_item(demo):
    mid = scenarios.SARAH
    schedule.advance_and_tick(demo, hours=25)
    assert "reminder" in _keys(demo, mid)


# --- 5c. the discreet reply ---------------------------------------------------------------------------------

@pytest.mark.parametrize("lang", ["en", "fr", "es", "zh"])
def test_neutral_call_no_longer_promises_a_call(lang):
    from cura import templates
    text = render("neutral_call", lang)
    assert "911" in text and templates.sms_segments(text) == 1
    assert not any(w in text.casefold() for w in ("call you", "appellera", "llamar", "打电话给您", "给您打电话"))


def test_neutral_call_english_is_the_briefs():
    assert render("neutral_call", "en") == "Thanks. If you are in danger now, call 911."


def test_ely_zh_038_the_nurse_sees_never_call_at_night_in_the_reason(demo):
    mid = scenarios.MEI
    _free(demo, mid)
    text = "他喝了酒就摔东西，昨天把我推倒了，宝宝就在旁边。晚上千万别打电话"
    gateway.receive(demo, scenarios.phone_of(demo, mid), text,
                    classifier=Fake("red", ["safety_at_home"], ["昨天把我推倒了"]))
    reason = queue.open_item(demo, mid)["reason"]
    assert 'Call note: "晚上千万别打电话"' in reason


@pytest.mark.parametrize("text,expected", [
    ("Please don't call after 6, he's home. I'm ok", "Please don't call after 6, he's home."),
    ("No me llamen por la noche por favor.", "No me llamen por la noche por favor."),
    ("N'appelez pas le soir svp", "N'appelez pas le soir svp"),
    ("I can't call anyone, I'm so alone", None),
    ("Can you call me tomorrow?", None),
])
def test_call_instructions_are_quoted_in_her_words(text, expected):
    assert call_instruction(text) == expected
