"""Round-2 fixes brief (Dec 6): one section per fix."""

import json

import pytest

from cura import clock, gateway, queue, scenarios
from cura.triage.models import ClassifierOutput, ClassifierResult, OfflineClassifier
from tests.conftest import last_out, messages


class Fake:
    model_name = "fake-granite-for-tests"

    def __init__(self, tier, needs=(), confidence=0.9, evidence=()):
        self.out = ClassifierOutput(tier=tier, needs=list(needs), confidence=confidence, evidence=list(evidence))
        self.outbound_when_called = None
        self.conn = self.mother_id = None

    def classify(self, reply, question, language):
        if self.conn is not None:
            self.outbound_when_called = [m["template_key"] for m in messages(self.conn, self.mother_id)]
        return ClassifierResult(self.out, self.model_name)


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


# --- F1: rules send urgent messages before the model runs ----------------------------------------------

def test_f1_rule_caught_emergency_is_sent_before_the_model_is_called(demo):
    mid = _at_danger_signs(demo)
    spy = Fake("red", ["bleeding"], 0.9, ["bleeding"])
    spy.conn, spy.mother_id = demo, mid
    _send(demo, mid, "I can't stop bleeding", classifier=spy)
    assert spy.outbound_when_called is not None and spy.outbound_when_called[-1] == "emergency"
    assert _keys(demo, mid).count("emergency") == 1                 # never sent twice


def test_f1_the_model_adds_an_extra_message_afterwards(demo):
    mid = _at_danger_signs(demo)
    model = Fake("red", ["bleeding", "self_harm"], 0.9, ["bleeding"])
    _send(demo, mid, "I can't stop bleeding", classifier=model)
    keys = _keys(demo, mid)
    assert keys.count("emergency") == 1 and keys.count("crisis") == 1
    assert keys.index("emergency") < keys.index("crisis")


def test_f1_rules_first_also_for_a_mother_who_stopped(demo):
    mid = scenarios.SARAH
    _send(demo, mid, "STOP")
    spy = Fake("green")
    spy.conn, spy.mother_id = demo, mid
    _send(demo, mid, "I want to kill myself", classifier=spy)
    assert spy.outbound_when_called[-1] == "crisis"
    assert _keys(demo, mid).count("crisis") == 1


# --- F2: abuse disclosures stay discreet ------------------------------------------------------------

def test_f2_abuse_plus_suicidal_thoughts_gets_neutral_9_8_8_and_a_neutral_close(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "My husband hits me and I want to die")
    keys = _keys(demo, mid)
    assert "crisis_neutral" in keys and "crisis" not in keys
    assert keys[-1] == "neutral_call"
    assert not {"ack_review", "nurse_will_call"} & set(keys[keys.index("crisis_neutral"):])
    assert "safety at home" in queue.open_item(demo, mid)["reason"].lower()


def test_f2_abuse_alone_sends_no_crisis_text(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "My husband hits me")
    keys = _keys(demo, mid)
    assert not {"crisis", "crisis_neutral"} & set(keys)
    assert keys[-1] == "neutral_call"
    assert "safety at home" in queue.open_item(demo, mid)["reason"].lower()


def test_f2_model_reported_safety_at_home_makes_every_message_neutral(demo):
    mid = _at_danger_signs(demo)
    model = Fake("red", ["wound", "safety_at_home"], 0.9, ["really hurts down there"])
    _send(demo, mid, "he pushed me down and now it really hurts down there", classifier=model)   # no rule hit
    keys = _keys(demo, mid)
    assert "emergency_neutral" in keys and "emergency" not in keys
    assert keys[-1] == "neutral_call"
    reason = queue.open_item(demo, mid)["reason"]
    assert reason.startswith("Danger sign reported") and reason.endswith("; safety at home: call with care")


def test_f2_rule_caught_abuse_with_a_danger_sign_is_neutral_before_the_model_runs(demo):
    mid = _at_danger_signs(demo)
    spy = Fake("green")
    spy.conn, spy.mother_id = demo, mid
    _send(demo, mid, "he hit me and my stitches opened", classifier=spy)
    assert spy.outbound_when_called[-1] == "emergency_neutral"
    assert "emergency" not in _keys(demo, mid)


def test_f2_outside_a_check_in_the_close_is_neutral_too(demo):
    sarah = scenarios.SARAH
    demo.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (sarah,))
    demo.execute("UPDATE messages SET step_key = NULL WHERE mother_id = ?", (sarah,))
    _send(demo, sarah, "I'm scared of my husband")
    assert _keys(demo, sarah)[-1] == "neutral_call"


def test_f2_system_prompt_separates_harm_from_another_person():
    from cura.triage.models import SYSTEM_PROMPT
    assert ("Harm or threats from another person are safety_at_home, not self_harm or harm_baby, "
            "unless she also writes about harming herself or her baby.") in SYSTEM_PROMPT
