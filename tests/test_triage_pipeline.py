import json

import pytest

from cura.triage.models import ClassifierOutput, ClassifierResult, validate_output
from cura.triage.pipeline import Structured, triage_message


class FakeClassifier:
    model_name = "fake-granite"

    def __init__(self, output=None, error=None):
        self.output, self.error, self.calls = output, error, 0

    def classify(self, reply, question, language):
        self.calls += 1
        return ClassifierResult(self.output, "fake-granite", error=self.error)


def _out(tier, confidence=0.95, **kw):
    return ClassifierOutput(tier=tier, confidence=confidence, **kw)


def _inbound(conn, mother_id, body):
    cur = conn.execute("INSERT INTO messages (mother_id, direction, body, language, status, created_at) "
                       "VALUES (?, 'in', ?, 'en', 'received', '2026-12-09T15:00:00+00:00')", (mother_id, body))
    return cur.lastrowid


@pytest.fixture
def mother(demo):
    return demo.execute("SELECT * FROM mothers WHERE id = 'M002'").fetchone()


def test_model_can_never_lower_a_rule_tier(demo, mother):
    body = "I have a fever and chills"
    out = triage_message(demo, mother, _inbound(demo, "M002", body), body, "q",
                         classifier=FakeClassifier(_out("green")))
    assert out.final_tier == "red" and out.safety_action == "emergency"


def test_model_red_with_no_safety_need_means_nurse_will_call(demo, mother):
    """The "any other red" row: red with no danger-sign, crisis or safety need."""
    body = "things feel very dark lately"
    out = triage_message(demo, mother, _inbound(demo, "M002", body), body, "q",
                         classifier=FakeClassifier(_out("red", needs=["mood"])))
    assert out.final_tier == "red" and out.safety_action == "nurse_will_call"


def test_unusable_model_output_is_yellow(demo, mother):
    body = "baby fussy tonight"
    out = triage_message(demo, mother, _inbound(demo, "M002", body), body, "q",
                         classifier=FakeClassifier(None, error="invalid output"))
    assert out.final_tier == "yellow"


def test_low_confidence_green_becomes_yellow(demo, mother):
    body = "meh"
    out = triage_message(demo, mother, _inbound(demo, "M002", body), body, "q",
                         classifier=FakeClassifier(_out("green", confidence=0.4)))
    assert out.final_tier == "yellow"


def test_numbered_answers_never_reach_the_ai(demo, mother):
    c = FakeClassifier(_out("green"))
    checkin = demo.execute("SELECT id FROM checkins WHERE mother_id = 'M002' LIMIT 1").fetchone()["id"]
    triage_message(demo, mother, _inbound(demo, "M002", "2"), "2", "q", checkin_id=checkin,
                   structured=Structured(mood_item=1, mood_option=2), classifier=c)
    triage_message(demo, mother, _inbound(demo, "M002", "0"), "0", "q", structured=Structured(danger_codes=[]),
                   classifier=c)
    assert c.calls == 0


def test_danger_sign_numbers_are_red(demo, mother):
    out = triage_message(demo, mother, _inbound(demo, "M002", "1 4"), "1 4", "q",
                         structured=Structured(danger_codes=[1, 4]))
    assert out.final_tier == "red" and out.safety_action == "emergency"
    assert set(out.needs) == {"bleeding", "breathing_chest"}


def test_output_validation_drops_made_up_evidence_and_unknown_needs():
    reply = "I can't stop crying"
    out = validate_output(json.dumps({"tier": "yellow", "needs": ["mood"], "confidence": 0.9,
                                      "evidence": ["can't stop crying", "wants to die"]}), reply)
    assert out.evidence == ["can't stop crying"]
    # Round 2 (F6): an unknown need name is dropped instead of throwing the whole verdict away.
    assert validate_output(json.dumps({"tier": "yellow", "needs": ["diagnosis"], "confidence": 0.9}), reply).needs == []
    with pytest.raises(Exception):
        validate_output(json.dumps({"tier": "orange", "confidence": 0.9}), reply)


def test_output_validation_handles_text_around_json():
    raw = 'Here you go: {"tier": "green", "needs": [], "confidence": 0.9, "evidence": []} thanks'
    assert validate_output(raw, "all good").tier == "green"
