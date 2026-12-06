"""Fixes from the independent adversarial review (section 5 of the brief)."""

import json

import pytest

from cura import audit, clock, conversation, gateway, queue, scenarios, schedule, templates
from cura.triage.models import (ClassifierOutput, ClassifierResult, NullClassifier, OfflineClassifier,
                                validate_output)
from cura.triage.normalize import parse_numbers
from cura.triage.pipeline import model_action
from cura.triage.rules import apply_rules
from tests.conftest import last_out, messages


class Fake:
    model_name = "fake-granite-for-tests"

    def __init__(self, tier, needs=(), confidence=0.9, evidence=()):
        self.out = ClassifierOutput(tier=tier, needs=list(needs), confidence=confidence, evidence=list(evidence))

    def classify(self, reply, question, language):
        return ClassifierResult(self.out, self.model_name)


class Outage:
    model_name = "ollama:granite4.1:8b"

    def classify(self, reply, question, language):
        raise ConnectionError("connection refused")


def _at_danger_signs(conn):
    return conn.execute("SELECT mother_id FROM checkins WHERE status = 'active' AND current_step = 0 "
                        "AND kind LIKE 'danger%' ORDER BY mother_id").fetchone()["mother_id"]


def _keys(conn, mid):
    return [m["template_key"] for m in messages(conn, mid)]


def _send(conn, mid, *texts, classifier=None):
    phone = scenarios.phone_of(conn, mid)
    for t in texts:
        clock.advance(conn, minutes=1)
        gateway.receive(conn, phone, t, classifier=classifier)


# --- Critical 1: odd digits never crash, and one bad message never stops the scheduler -------------------

@pytest.mark.parametrize("text, expected", [("①", [1]), ("²", [2]), ("❶", [1]), ("① ③", [1, 3]), ("⑩", [1, 0])])
def test_unicode_digit_forms_parse_and_never_raise(text, expected):
    assert parse_numbers(text, range(0, 7)) == expected


def test_a_circled_one_at_danger_signs_is_an_emergency(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "①")
    assert "emergency" in _keys(demo, mid)


def test_a_failing_pending_message_is_put_in_front_of_a_nurse_and_the_tick_keeps_going(demo, monkeypatch):
    mid = _at_danger_signs(demo)
    real = conversation.handle_inbound

    def crash(*a, **k):
        raise ValueError("invalid literal: her private words")

    monkeypatch.setattr(conversation, "handle_inbound", crash)
    with pytest.raises(gateway.InboundError) as err:
        gateway.receive(demo, scenarios.phone_of(demo, mid), "her private words")
    assert "private" not in str(err.value)                      # no message content in errors
    monkeypatch.setattr(conversation, "handle_inbound", real)
    monkeypatch.setattr(conversation, "recover_pending", crash)
    clock.advance(demo, minutes=10)
    schedule.tick(demo)                                         # does not raise
    msg = messages(demo, mid, "in")[-1]
    assert msg["triage_status"] == "failed"
    assert queue.open_item(demo, mid)["reason"] == conversation.FAILED_REASON
    schedule.tick(demo)                                         # not retried on every tick
    dump = json.dumps([dict(e) for e in demo.execute("SELECT * FROM audit_log").fetchall()])
    assert "private" not in dump


# --- Critical 2 and Highs 3 and 15: the model's choice of fixed messages ------------------------------------

def test_model_crisis_and_danger_sign_send_both_emergency_first(demo):
    mid = scenarios.LUCIA
    text = "Desde ayer el sangrado es mucho más fuerte y a veces pienso que sería mejor no estar"
    clf = Fake("red", ["self_harm", "bleeding"], 0.95, ["el sangrado es mucho más fuerte"])
    _send(demo, mid, text, classifier=clf)
    assert _keys(demo, mid)[-2:] == ["emergency", "crisis"]


def test_model_green_with_a_danger_sign_need_is_red_nurse_will_call(demo):
    # Round 4 (B1): a danger sign the model reports is never less than red; no 911 message on its green.
    mid = scenarios.LUCIA
    _send(demo, mid, scenarios.LUCIA_TEXT, classifier=Fake("green", ["bleeding"], 0.9, ["mareada"]))
    assert queue.open_item(demo, mid)["tier"] == "red"


def test_model_safety_at_home_proposes_the_neutral_nurse_call():
    out = ClassifierOutput(tier="yellow", needs=["safety_at_home"], confidence=0.5, evidence=["x"])
    tier, actions, _ = model_action(out, 0.7)
    assert tier == "red" and "nurse_call" in actions


def test_model_safety_at_home_with_a_danger_sign_is_set_aside_round5():
    # Round 5 (item 2): Granite tagged fainting and bleeding as safety at home; with a danger-sign
    # need it is only a note for the nurse.
    out = ClassifierOutput(tier="red", needs=["bleeding", "safety_at_home"], confidence=0.5, evidence=["x"])
    tier, actions, notes = model_action(out, 0.7)
    assert tier == "red" and "nurse_call" not in actions
    assert "Granite also suggested a safety concern: ask discreetly" in notes


# --- High 4: quotes are compared after normalization -------------------------------------------------------

@pytest.mark.parametrize("reply, quote", [
    ("my son isn’t breathing", "my son isn't breathing"),
    ("el sangrado es mucho más fuerte", "el sangrado es mucho mas fuerte"),
    ("我發燒了", "我发烧了"),
])
def test_quotes_survive_apostrophes_accents_and_scripts(reply, quote):
    raw = json.dumps({"tier": "red", "needs": ["bleeding"], "confidence": 0.9, "evidence": [quote]})
    assert validate_output(raw, reply).evidence == [quote]


def test_a_quote_not_in_her_reply_is_still_dropped():
    raw = json.dumps({"tier": "red", "needs": ["bleeding"], "confidence": 0.9, "evidence": ["heavy bleeding"]})
    assert validate_output(raw, "All good thanks").evidence == []


# --- High 5: a negation must govern the phrase --------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "I'm not ok I'm bleeding heavily", "not feeling well fever since last night",
    "No idea why chest pain since this morning", "I don't know chest pain since this morning",
    "Never been this short of breath", "I haven't stopped bleeding heavily", "No sé no puedo respirar",
    "Pas bien fièvre depuis hier",
])
def test_negation_elsewhere_in_the_clause_does_not_cancel_a_danger_sign(text):
    assert (apply_rules(text).tier, apply_rules(text).action) == ("red", "emergency")


@pytest.mark.parametrize("text", [
    "no fever", "I don't have a fever", "no signs of fever", "je n'ai pas de fièvre", "je n'ai plus de fièvre",
    "No tengo fiebre", "No tengo nada de fiebre", "sin fiebre", "我没有发烧",
])
def test_real_negations_still_give_yellow(text):
    assert apply_rules(text).action == "review"


# --- Highs 6, 7 and 14: matching ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, action", [
    ("我想kill myself", "crisis"), ("我有fever", "emergency"), ("我heavy bleeding了", "emergency"),
    ("宝宝not breathing", "baby_emergency"), ("my baby is turning blue", "baby_emergency"),
    ("baby went limp", "baby_emergency"), ("my son isn’t breathing", "baby_emergency"),
    ("I can't wake the baby", "baby_emergency"), ("宝宝无法呼吸", "baby_emergency"), ("我无法呼吸", "emergency"),
    ("J'arrive pas à respirer", "emergency"), ("Tengo dolor de pecho", "emergency"),
    ("I have a ｆｅｖｅｒ", "emergency"), ("la plaie a du pus", "emergency"),
])
def test_more_ways_of_saying_it_are_caught(text, action):
    assert apply_rules(text).action == action


@pytest.mark.parametrize("text", ["Pus bien, gracias", "pus no sé, todo normal", "my baby is blue-eyed like her dad"])
def test_no_false_emergency(text):
    assert apply_rules(text).hits == []


def test_mixed_language_crisis_during_an_outage_still_gets_988(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "我想kill myself", classifier=Outage())
    assert "crisis_neutral" in _keys(demo, mid)  # round 3 (G4): rule-caught, sent before the model, so neutral


# --- High 8: numbers in everyday formats --------------------------------------------------------------------

@pytest.mark.parametrize("text", ["1!", "1?", "1 :(", "1和2", "(1)", "1 o 2", "1, 7"])
def test_danger_sign_one_in_everyday_formats_is_an_emergency_even_in_an_outage(demo, text):
    mid = _at_danger_signs(demo)
    _send(demo, mid, text, classifier=Outage())
    assert "emergency" in _keys(demo, mid)


def test_invalid_numbers_alone_are_still_re_asked():
    assert parse_numbers("0, 7", range(0, 7), lenient=True) is None
    assert parse_numbers("7", range(0, 7), lenient=True) is None


# --- High 9: "yes" to the self-harm question ---------------------------------------------------------------

@pytest.mark.parametrize("text", ["yes", "Yes", "sí", "oui", "有", "every day", "all the time", "有时候", "偶尔",
                                  "a menudo"])
def test_yes_to_item_9_is_a_crisis_even_when_the_model_is_down(demo, text):
    _send(demo, scenarios.SARAH, "0", "1", "1", "1", "1")
    _send(demo, scenarios.SARAH, text, classifier=Outage())
    assert _keys(demo, scenarios.SARAH)[-1] == "crisis"


def test_a_word_answer_is_shown_with_how_it_was_read(demo):
    _send(demo, scenarios.SARAH, "0", "1", "1", "1", "1", "yes")
    item = queue.ranked(demo)[0]
    assert item["latest_reply"] == 'Mood question 5 (PHQ-9 item 9): "yes" (read as Several days or more)'


# --- High 12: the offline stand-in ----------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["fine, just can't feel my legs", "Good morning, I feel like dying",
                                  "Well I think I'm dying", "I'm okay but I keep thinking about dying"])
def test_offline_stand_in_is_never_green_with_concern_left_over(text):
    assert OfflineClassifier().classify(text, "q", "en").output.tier == "yellow"


@pytest.mark.parametrize("text", ["All good, baby is feeding well", "I'm fine thanks", "Tout va bien, merci",
                                  "Estoy bien, gracias", "一切都好，宝宝也很好"])
def test_offline_stand_in_still_green_on_plain_reassurance(text):
    assert OfflineClassifier().classify(text, "q", "en").output.tier == "green"


# --- High 13: promises that a nurse will read her message -------------------------------------------------

def test_the_re_ask_no_longer_promises_a_nurse_will_read_it():
    for lang in ("en", "fr", "es", "zh"):
        text = templates.render("reprompt_after_text", lang)
        assert "nurse" not in text and "infirmi" not in text and "enfermera" not in text and "护士" not in text


def test_a_green_message_outside_a_check_in_shows_in_an_open_item(demo):
    mid = scenarios.LUCIA
    _send(demo, mid, scenarios.LUCIA_TEXT)                      # offline: yellow item
    demo.execute("UPDATE checkins SET status = 'expired' WHERE mother_id = ? AND status = 'active'", (mid,))
    clock.advance(demo, days=8)
    new = "Gracias, ya estoy mejor. ¿A qué hora abre la clínica mañana?"
    _send(demo, mid, new, classifier=Fake("green"))
    assert last_out(demo, mid)["template_key"] == "ack_review"
    item = [i for i in queue.ranked(demo) if i["mother_id"] == mid][0]
    assert new in item["also_wrote"]


# --- Medium and Low fixes ------------------------------------------------------------------------------------

def test_an_enrolled_mother_is_found_in_other_phone_formats(demo):
    phone = scenarios.phone_of(demo, scenarios.SARAH)          # +14165550100
    local = phone[2:5] + phone[5:]
    gateway.receive(demo, f"({local[:3]}) {local[3:6]}-{local[6:]}", "I have a fever")
    # Round 3 (G4): rule-caught, sent before the model, so neutral; round 4 (A2): then "your nurse will contact you".
    assert [m["template_key"] for m in messages(demo, scenarios.SARAH)[-2:]] == ["emergency_neutral", "nurse_followup"]
    assert demo.execute("SELECT COUNT(*) FROM unmatched_messages").fetchone()[0] == 0


def test_an_older_recovered_answer_never_overwrites_a_newer_one(demo, monkeypatch):
    _send(demo, scenarios.SARAH, "0", "1", "1", "1", "1")
    real = conversation.handle_inbound
    monkeypatch.setattr(conversation, "handle_inbound", lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
    with pytest.raises(gateway.InboundError):
        _send(demo, scenarios.SARAH, "1")                       # crashes before triage: stays pending
    monkeypatch.setattr(conversation, "handle_inbound", real)
    _send(demo, scenarios.SARAH, "2")                           # item 9: Several days -> crisis
    clock.advance(demo, minutes=10)
    schedule.tick(demo)                                         # the sweep recovers the older "1"
    row = demo.execute("SELECT option FROM screen_answers WHERE mother_id = ? AND item = 5",
                       (scenarios.SARAH,)).fetchone()
    assert row["option"] == 2


def test_repeated_stop_sends_one_confirmation(demo):
    _send(demo, scenarios.SARAH, "STOP", "STOP", "stop")
    assert _keys(demo, scenarios.SARAH).count("stopped") == 1


def test_unknown_sender_row_stores_the_strictest_action(demo):
    gateway.receive(demo, "+14165550188", "I want to kill myself and I have chest pain")
    row = demo.execute("SELECT safety_action, replies FROM unmatched_messages").fetchone()
    assert row["safety_action"] == "crisis"
    assert json.loads(row["replies"]) == ["emergency_neutral", "crisis_neutral"]


def test_a_stop_request_is_marked_skipped(demo):
    _send(demo, scenarios.SARAH, "please stop texting me", classifier=Fake("green"))
    assert last_out(demo, scenarios.SARAH)["template_key"] == "stop_confirm"
    assert messages(demo, scenarios.SARAH, "in")[-1]["triage_status"] == "skipped"


def test_switching_to_neutral_mid_check_in_sends_no_health_question(demo):
    mid = _at_danger_signs(demo)
    before = len(messages(demo, mid))
    demo.execute("UPDATE mothers SET safe_to_text = 'neutral' WHERE id = ?", (mid,))
    _send(demo, mid, "0")
    sent = _keys(demo, mid)[before:]
    assert all(k in gateway.NEUTRAL_ALLOWED for k in sent)
    assert "checkin_cancelled_neutral_mode" in [e["action"] for e in audit.entries(demo, mid)]


def test_offline_null_classifier_still_available():
    assert NullClassifier().classify("x", "q", "en").output.tier == "green"
