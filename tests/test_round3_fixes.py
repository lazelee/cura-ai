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
