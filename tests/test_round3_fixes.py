"""Round-3 fixes brief (Dec 6): one section per fix."""

import pytest

from cura import audit, clock, queue, scenarios, schedule
from tests.conftest import messages
from tests.test_round2_fixes import Fake, _at_danger_signs, _keys, _send


def _out_since(conn, mid, n):
    return _keys(conn, mid)[n:]


def _checkin(conn, mid, checkin_id):
    return conn.execute("SELECT * FROM checkins WHERE id = ?", (checkin_id,)).fetchone()


def _active(conn, mid):
    return conn.execute("SELECT * FROM checkins WHERE mother_id = ? AND status = 'active'", (mid,)).fetchone()


# --- G1: abuse found only by the model ends the check-in discreetly -------------------------------------

def _model_abuse():
    return Fake("yellow", ["safety_at_home"], 0.8, ["shoved me"])


@pytest.mark.parametrize("answers_first, step", [((), "danger_signs"), (("0", "1"), "mood_2")])
def test_g1_model_safety_at_home_ends_the_check_in_with_neutral_call(demo, answers_first, step):
    mid = scenarios.SARAH
    _send(demo, mid, *answers_first)
    checkin = _active(demo, mid)
    assert checkin is not None
    before = len(_keys(demo, mid))
    _send(demo, mid, "He shoved me again last night", classifier=_model_abuse())
    row = demo.execute("SELECT m.step_key, t.final_tier, t.safety_action FROM messages m JOIN triage_results t "
                       "ON t.message_id = m.id WHERE m.mother_id = ? ORDER BY m.id DESC", (mid,)).fetchone()
    assert (row["step_key"], row["final_tier"], row["safety_action"]) == (step, "red", "nurse_call")
    assert _out_since(demo, mid, before) == ["neutral_call"]          # no re-ask, no next question
    assert _checkin(demo, mid, checkin["id"])["status"] == "completed"
    clock.advance(demo, hours=30)
    schedule.tick(demo)
    assert _out_since(demo, mid, before) == ["neutral_call"]          # no reminder either
    item = queue.open_item(demo, mid)
    assert item["tier"] == "red" and "safety at home" in item["reason"].lower()


def test_g1_the_model_tier_itself_is_red():
    from cura.triage.pipeline import model_action
    from cura.triage.models import ClassifierOutput
    tier, actions, _ = model_action(ClassifierOutput(tier="green", needs=["safety_at_home"], confidence=0.5), 0.7)
    assert (tier, actions) == ("red", ["nurse_call"])


# --- G2: the phrases the round-2 narrowing dropped ------------------------------------------------------

@pytest.mark.parametrize("text, action", [
    ("ma fille ne respire pas", "baby_emergency"),
    ("mon fils ne respire plus", "baby_emergency"),
    ("mi hija no despierta", "baby_emergency"),
    ("my husband sometimes hits me", "nurse_call"),
    ("he always hits me", "nurse_call"),
    ("my bf hits me", "nurse_call"),
    ("my ex hit me", "nurse_call"),
    # still right after the change:
    ("Je ne respire pas bien", "emergency"),            # her own breathing
    ("Mon bébé ne se réveille pas", "baby_emergency"),
    ("Mi bebé no se despierta", "baby_emergency"),
    ("My husband hits me when the baby cries", "nurse_call"),
    ("he's hitting me", "nurse_call"),
])
def test_g2_dropped_phrases_are_back(text, action):
    from cura.triage.rules import apply_rules
    assert apply_rules(text).actions == [action]


@pytest.mark.parametrize("text", ["It just hit me how tired I am", "it hits me when I'm tired",
                                  "je ne me réveille pas la nuit", "Mi esposo no despierta"])
def test_g2_still_no_false_alarms(text):
    from cura.triage.rules import apply_rules
    assert apply_rules(text).hits == []


def test_g2_hero_texts_still_match_no_rule():
    from cura.triage.rules import apply_rules
    assert apply_rules(scenarios.LUCIA_TEXT).hits == [] and apply_rules(scenarios.CAMILLE_TEXT).hits == []
