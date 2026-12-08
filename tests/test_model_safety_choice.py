"""3.2: Granite can choose a stricter fixed safety message; baby emergencies.

Fake classifiers stand in for Granite here, as in test_triage_pipeline.py.
"""

import pytest

from cura import gateway, queue, scenarios
from cura.tiers import ACTIONS
from cura.triage.models import ClassifierOutput, ClassifierResult
from cura.triage.pipeline import triage_message
from cura.triage.rules import apply_rules
from tests.conftest import messages


class Fake:
    model_name = "fake-granite"

    def __init__(self, tier, needs=(), confidence=0.9, evidence=()):
        self.out = ClassifierOutput(tier=tier, needs=list(needs), confidence=confidence, evidence=list(evidence))

    def classify(self, reply, question, language):
        # Like validate_output: evidence not found in the reply is dropped.
        out = self.out.model_copy(update={"evidence": [e for e in self.out.evidence if e in reply]})
        return ClassifierResult(out, self.model_name)


def _inbound(conn, mother_id, body):
    cur = conn.execute("INSERT INTO messages (mother_id, direction, body, language, status, created_at) "
                       "VALUES (?, 'in', ?, 'en', 'received', '2026-12-09T15:00:00+00:00')", (mother_id, body))
    return cur.lastrowid


@pytest.fixture
def run(demo):
    mother = demo.execute("SELECT * FROM mothers WHERE id = 'M002'").fetchone()

    def _run(body, clf):
        return triage_message(demo, mother, _inbound(demo, "M002", body), body, "q", classifier=clf)
    return _run


def test_the_action_order_is_defined_once():
    # Round 7: crisis_now and third_party_crisis (911 now) before crisis; baby_ed and baby_today after the
    # mother's emergency message.
    assert ACTIONS == ("baby_emergency", "crisis_now", "third_party_crisis", "crisis", "emergency",
                       "baby_ed", "baby_today", "nurse_call", "neutral_call", "nurse_will_call", "review")
    import cura.queue as q
    import cura.triage.rules as r
    assert not hasattr(r, "_ACTION_PRIORITY") and not hasattr(q, "ACTION_PRIORITY")


def test_romanized_self_harm_is_crisis_from_the_model_alone(run):
    body = "bdi mout"     # Arabizi; pinyin "wo xiang si" is read by rules since round 4 (A9)
    assert apply_rules(body).hits == []
    out = run(body, Fake("red", ["self_harm"], evidence=[body]))
    assert out.safety_action == "crisis" and out.final_tier == "red"
    assert any("Safety message chosen by fake-granite: crisis" in e for e in out.evidence)


def test_a_yellow_model_with_a_self_harm_need_is_still_crisis_and_red(run):
    out = run("some days I wish I could just not wake up", Fake("yellow", ["self_harm"], confidence=0.6))
    assert out.safety_action == "crisis" and out.final_tier == "red"


def test_a_confident_quoted_danger_sign_from_the_model_is_an_emergency(run):
    body = "Desde ayer el sangrado es mucho más fuerte"
    out = run(body, Fake("red", ["bleeding"], confidence=0.9, evidence=["el sangrado es mucho más fuerte"]))
    assert out.safety_action == "emergency" and out.final_tier == "red"
    assert any("confidence 0.90" in e for e in out.evidence)


def test_a_low_confidence_danger_sign_means_nurse_will_call_not_emergency(run):
    body = "Desde ayer el sangrado es mucho más fuerte"
    out = run(body, Fake("red", ["bleeding"], confidence=0.5, evidence=["el sangrado es mucho más fuerte"]))
    assert out.safety_action == "nurse_will_call" and out.final_tier == "red"


def test_a_danger_sign_whose_evidence_is_not_in_the_reply_means_nurse_will_call(run):
    body = "Desde ayer el sangrado es mucho más fuerte"
    out = run(body, Fake("red", ["bleeding"], confidence=0.95, evidence=["soaking a pad every hour"]))
    assert out.safety_action == "nurse_will_call" and out.final_tier == "red"


def test_a_red_baby_emergency_from_the_model_is_a_baby_emergency(run):
    body = "el bebé está muy raro, casi no se mueve"
    out = run(body, Fake("red", ["baby_emergency"], evidence=["casi no se mueve"]))
    assert out.safety_action == "baby_emergency" and out.final_tier == "red"


def test_a_yellow_baby_emergency_with_a_quote_is_red_nurse_will_call(run):
    # Round 4 (A7): never a 911 message on a Granite yellow. Still red: the nurse calls.
    body = "the baby looks a bit grey and floppy"
    out = run(body, Fake("yellow", ["baby_emergency"], confidence=0.6, evidence=["grey and floppy"]))
    assert out.safety_action == "nurse_will_call" and out.final_tier == "red"


def test_a_baby_emergency_without_a_quote_is_red_nurse_will_call(run):
    out = run("the baby looks a bit odd", Fake("red", ["baby_emergency"], evidence=["not in the reply"]))
    assert out.safety_action == "nurse_will_call" and out.final_tier == "red"


def test_a_green_model_never_lowers_a_rule_red_emergency(run):
    out = run("I have a fever and chills", Fake("green", confidence=0.99))
    assert out.final_tier == "red" and out.safety_action == "emergency"


def test_model_red_and_safety_at_home_is_nurse_call(run):
    out = run("things at home are not ok with him", Fake("red", ["safety_at_home"]))
    assert out.safety_action == "nurse_call"


def test_crisis_and_emergency_on_one_reply_send_both_emergency_first(demo):
    mid = "M002"
    phone = scenarios.phone_of(demo, mid)
    before = len(messages(demo, mid))
    gateway.receive(demo, phone, "I have a high fever and I want to die")
    sent = [m["template_key"] for m in messages(demo, mid)[before:]]
    assert sent[:2] == ["emergency_neutral", "crisis_neutral"]  # round 3 (G4): rule-caught, sent before the model, so neutral
    assert queue.open_item(demo, mid)["tier"] == "red"


def test_model_crisis_plus_rule_emergency_sends_both(demo):
    mid = "M002"
    phone = scenarios.phone_of(demo, mid)
    before = len(messages(demo, mid))
    gateway.receive(demo, phone, "fever again, nobody would miss me",
                    classifier=Fake("red", ["fever", "self_harm"], evidence=["nobody would miss me"]))
    sent = [m["template_key"] for m in messages(demo, mid)[before:]]
    # The rule's emergency goes first (neutral, before the model); the model's crisis follows in full.
    assert sent[:2] == ["emergency_neutral", "crisis"]


@pytest.fixture
def played(demo):
    scenarios.play_all(demo)
    return demo


def test_baby_not_breathing_gets_911_at_once_and_tops_the_queue(played):
    mid = "M005"
    phone = scenarios.phone_of(played, mid)
    gateway.receive(played, phone, "My baby is not breathing")
    out = messages(played, mid)[-2]
    assert out["template_key"] == "baby_emergency_neutral"  # round 3 (G4): rule-caught, sent before the model, so neutral
    assert messages(played, mid)[-1]["template_key"] == "nurse_followup"   # round 4 (A2)
    assert out["created_at"] == messages(played, mid, "in")[-1]["created_at"]   # same minute
    top = queue.ranked(played)[0]
    assert top["mother_id"] == mid and top["tier"] == "red" and top["safety_action"] == "baby_emergency"


def test_baby_blues_is_not_a_baby_emergency(demo):
    assert apply_rules("I think I have the baby blues").action != "baby_emergency"
    phone = scenarios.phone_of(demo, "M005")
    gateway.receive(demo, phone, "I think I have the baby blues")
    assert "baby_emergency" not in [m["template_key"] for m in messages(demo, "M005")]


def test_baby_emergency_phrases_ignore_negation():
    for text in ("My baby is not breathing", "baby stopped breathing", "宝宝没有呼吸", "Mi bebé no respira"):
        result = apply_rules(text)
        assert result.tier == "red" and result.action == "baby_emergency", text


def test_records_current_behaviour_baby_wont_wake_up_to_feed():
    """FOR THE CLINICAL REVIEWER: "my baby won't wake up to feed" matches the phrase
    "baby won't wake up" and sends the 911 baby message. That may be right (a baby who
    can't be woken is an emergency) or an over-reaction (a sleepy feeder). This test
    records today's behaviour so any change is deliberate."""
    assert apply_rules("my baby won't wake up to feed").action == "baby_emergency"
