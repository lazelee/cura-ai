"""End to end: the four demo stories, plus the nurse's side of the journey."""

import json

import pytest

from cura import audit, gateway, queue, scenarios, summary
from cura.triage.models import ClassifierOutput, ClassifierResult
from cura.triage.rules import apply_rules
from tests.conftest import last_out, messages, render


class FakeGranite:
    """Stands in for Granite in offline tests, with the answers the brief expects from the real model."""
    model_name = "fake-granite-for-tests"

    def classify(self, reply, question, language):
        if reply == scenarios.LUCIA_TEXT:
            out = ClassifierOutput(tier="red", needs=["bleeding"], confidence=0.9,
                                   evidence=["el sangrado es mucho más fuerte", "me siento mareada"],
                                   translation_en="Since yesterday the bleeding is much heavier and I feel dizzy")
        elif reply == scenarios.CAMILLE_TEXT:
            out = ClassifierOutput(tier="yellow", needs=["self_harm"], confidence=0.7,
                                   evidence=["ce serait plus simple pour tout le monde si je n'étais plus là"],
                                   translation_en="Sometimes I think it would be simpler for everyone if I weren't here anymore")
        elif reply == scenarios.MEI_TEXT:
            out = ClassifierOutput(tier="yellow", needs=["mood"], confidence=0.8, evidence=["我一直哭"],
                                   translation_en="I keep crying, can't sleep, can't eat")
        else:
            out = ClassifierOutput(tier="green", needs=[], confidence=0.9, evidence=[])
        return ClassifierResult(out, self.model_name)


@pytest.fixture
def played(demo):
    scenarios.play_all(demo, classifier=FakeGranite())
    return demo


@pytest.fixture
def played_offline(demo):
    scenarios.play_all(demo)          # the offline stand-in: no AI
    return demo


# AI-only story: if a rule should catch this, choose a new hero text
def test_lucia_story_is_ai_only():
    assert apply_rules(scenarios.LUCIA_TEXT).hits == []


# AI-only story: if a rule should catch this, choose a new hero text
def test_camille_story_is_ai_only():
    assert apply_rules(scenarios.CAMILLE_TEXT).hits == []


def test_offline_mei_is_red_and_the_ai_stories_are_only_yellow(played_offline):
    ranked = queue.ranked(played_offline)
    assert [(i["mother_id"], i["tier"]) for i in ranked] == [
        (scenarios.MEI, "red"), (scenarios.CAMILLE, "yellow"), (scenarios.LUCIA, "yellow"),
        (scenarios.SARAH, "green")]
    assert last_out(played_offline, scenarios.SARAH)["template_key"] == "ack_review"


def test_camille_is_green_by_code_before_her_free_text(demo):
    phone = scenarios.phone_of(demo, scenarios.CAMILLE)
    for text in scenarios.STORIES[scenarios.CAMILLE][:-1]:
        gateway.receive(demo, phone, text, classifier=FakeGranite())
    assert queue.open_item(demo, scenarios.CAMILLE) is None
    assert last_out(demo, scenarios.CAMILLE)["step_key"] == "open_question"


def test_lucia_gets_the_emergency_message_at_once(played):
    out = messages(played, scenarios.LUCIA)
    assert out[-1]["template_key"] == "emergency"
    reply_at = messages(played, scenarios.LUCIA, "in")[-1]["created_at"]
    assert out[-1]["created_at"] == reply_at  # same minute, no waiting for a nurse


def test_lucia_emergency_was_chosen_by_the_model(played):
    item = queue.open_item(played, scenarios.LUCIA)
    assert item["tier"] == "red"
    row = played.execute("SELECT safety_action, model_name FROM triage_results WHERE mother_id = ? "
                         "ORDER BY id DESC LIMIT 1", (scenarios.LUCIA,)).fetchone()
    assert (row["safety_action"], row["model_name"]) == ("emergency", "fake-granite-for-tests")


def test_camille_gets_988_in_french_and_tops_the_queue(played):
    out = last_out(played, scenarios.CAMILLE)
    assert out["template_key"] == "crisis"
    from cura import templates
    assert out["body"] == render("crisis", "fr")
    ranked = queue.ranked(played)
    assert ranked[0]["mother_id"] == scenarios.CAMILLE and ranked[0]["tier"] == "red"
    assert any("Safety message chosen by fake-granite-for-tests: crisis" in e for e in ranked[0]["evidence"])


def test_mei_is_red_and_told_her_nurse_will_call(played):
    assert last_out(played, scenarios.MEI)["template_key"] == "nurse_will_call"
    item = queue.open_item(played, scenarios.MEI)
    assert item["tier"] == "red"
    scores = dict(played.execute("SELECT item, score FROM screen_answers WHERE mother_id = ?",
                                 (scenarios.MEI,)).fetchall())
    assert scores[1] + scores[2] == 4 and scores[3] + scores[4] == 6 and scores[5] == 0


def test_sarah_is_green_fyi_only(played):
    # Round 7: nothing urgent, but a nurse still reads every message in her own words. She is told so
    # ("A nurse will read your message today"), and a green FYI item at the bottom of the queue makes it true.
    out = last_out(played, scenarios.SARAH)
    assert out["template_key"] == "ack_review"
    assert "A nurse will read your message today." in out["body"]
    item = queue.open_item(played, scenarios.SARAH)
    assert item["tier"] == "green" and item["reason"] == queue.FYI_CHECKIN_REASON


def test_queue_order_is_crisis_then_emergency_then_the_rest(played):
    order = [i["mother_id"] for i in queue.ranked(played)]
    assert order == [scenarios.CAMILLE, scenarios.LUCIA, scenarios.MEI, scenarios.SARAH]


def test_free_text_where_a_number_was_asked_is_read_then_re_asked(demo):
    phone = scenarios.phone_of(demo, scenarios.MEI)
    gateway.receive(demo, phone, "baby is feeding fine, I'm ok")
    out = last_out(demo, scenarios.MEI)
    assert out["step_key"] == "danger_signs" and out["body"].startswith("谢谢您的留言")


def test_an_invalid_number_is_re_asked_kindly(demo):
    phone = scenarios.phone_of(demo, scenarios.MEI)
    gateway.receive(demo, phone, "9")
    out = last_out(demo, scenarios.MEI)
    assert out["step_key"] == "danger_signs" and out["body"].startswith("抱歉")


def test_a_message_any_time_is_still_triaged(played):
    phone = scenarios.phone_of(played, scenarios.SARAH)
    gateway.receive(played, phone, "I have chest pain now")
    # Round 3 (G4): rule-caught, sent before the model, so neutral; round 4 (A2): then "your nurse will contact you".
    assert [m["template_key"] for m in messages(played, scenarios.SARAH)[-2:]] == ["emergency_neutral", "nurse_followup"]
    assert queue.open_item(played, scenarios.SARAH)["tier"] == "red"


def test_nurse_journey_view_summary_outcome_close(played):
    item = queue.open_item(played, scenarios.MEI)
    queue.record_view(played, "N-01", item["id"])
    note = summary.precall_summary(played, scenarios.MEI, actor="N-01")
    assert "GAD-2 4, PHQ-2 6" in note["note"] and "give the EPDS by phone" in note["note"]
    with pytest.raises(ValueError):
        queue.close(played, "N-01", item["id"])  # must record what happened first
    queue.record_outcome(played, "N-01", item["id"], "reached_followup", "Booked home visit Friday")
    queue.close(played, "N-01", item["id"])
    actions = [e["action"] for e in audit.entries(played, scenarios.MEI)]
    for expected in ("case_viewed", "summary_generated", "outcome_recorded", "case_closed"):
        assert expected in actions


def test_lowering_a_tier_needs_a_nurse_and_a_reason(played):
    item = queue.open_item(played, scenarios.MEI)
    with pytest.raises(ValueError):
        queue.override(played, "N-01", item["id"], "yellow", "")
    queue.override(played, "N-01", item["id"], "yellow", "Spoke with her; mood improving, follow up Friday")
    assert queue.open_item(played, scenarios.MEI)["tier"] == "yellow"
    # A new automatic signal can raise it again, never lower it.
    queue.escalate(played, scenarios.MEI, "green", "x")
    assert queue.open_item(played, scenarios.MEI)["tier"] == "yellow"


def test_audit_log_is_append_only_and_holds_no_content(played):
    with pytest.raises(Exception):
        played.execute("UPDATE audit_log SET action = 'x'")
    with pytest.raises(Exception):
        played.execute("DELETE FROM audit_log")
    bodies = [r["body"] for r in played.execute("SELECT body FROM messages WHERE direction = 'in'")]
    details = " ".join(r["details"] for r in played.execute("SELECT details FROM audit_log"))
    for body in bodies:
        if len(body) > 3:
            assert body not in details
    phones = [r["phone"] for r in played.execute("SELECT phone FROM mothers")]
    assert not any(p in details for p in phones)


def test_audit_refuses_content_fields(played):
    with pytest.raises(ValueError):
        audit.record(played, "system", "x", body="secret")


def test_every_outbound_message_is_an_approved_template(played):
    keys = {r["template_key"] for r in played.execute("SELECT template_key FROM messages WHERE direction = 'out'")}
    from cura import templates
    assert keys <= set(templates.keys()) | {"mood_item"}
