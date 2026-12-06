"""3.6: the text mood screen, PHQ-4 + PHQ-9 item 9, scored by code."""

import json

import pytest

from cura import audit, clock, gateway, queue, scenarios
from cura.triage import phq
from cura.triage.models import ClassifierOutput, ClassifierResult
from tests.conftest import last_out, messages

SARAH = scenarios.SARAH   # week 4: danger signs, then the mood screen, then the open question


def _send(conn, mid, *texts, classifier=None):
    phone = scenarios.phone_of(conn, mid)
    for t in texts:
        clock.advance(conn, minutes=1)
        gateway.receive(conn, phone, t, classifier=classifier)


def _keys(conn, mid):
    return [m["template_key"] for m in messages(conn, mid)]


# --- wording ---------------------------------------------------------------------------------------

def test_english_wording_is_the_official_text():
    w = phq.load_wording()
    # The two forms differ even in English: the PHQ-9 says "any of the following problems".
    assert w.data["stem_gad7"]["en"] == "Over the last 2 weeks, how often have you been bothered by the following problems?"
    assert w.data["stem_phq9"]["en"] == (
        "Over the last 2 weeks, how often have you been bothered by any of the following problems?")
    assert [w.item(i)["text"]["en"] for i in range(1, 6)] == [
        "Feeling nervous, anxious or on edge",                      # GAD-7 item 1
        "Not being able to stop or control worrying",               # GAD-7 item 2
        "Little interest or pleasure in doing things",              # PHQ-9 item 1
        "Feeling down, depressed, or hopeless",                     # PHQ-9 item 2
        "Thoughts that you would be better off dead or of hurting yourself in some way",   # PHQ-9 item 9
    ]
    for n in range(1, 6):
        assert w.options(n, "en") == ["Not at all", "Several days", "More than half the days", "Nearly every day"]
    assert w.data["attribution"] == (
        "Developed by Drs. Robert L. Spitzer, Janet B.W. Williams, Kurt Kroenke and colleagues, with an "
        "educational grant from Pfizer Inc. No permission required to reproduce, translate, display or distribute.")


def test_other_languages_are_official_text_or_a_marked_placeholder():
    w = phq.load_wording()
    for lang in ("fr", "es", "zh"):
        values = ([w.data["stem_gad7"][lang], w.data["stem_phq9"][lang]] + [w.item(i)["text"][lang] for i in range(1, 6)]
                  + w.data["options_gad7"][lang] + w.data["options_phq9"][lang])
        # Either every string is the marked placeholder, or none is (official text pasted in full).
        marked = [phq.is_placeholder(v) for v in values]
        assert all(marked) or not any(marked), lang
        if all(marked):
            assert values[0] == f"[official {lang.upper()} translation needed]"


def test_placeholders_are_reported(tmp_path):
    data = json.loads(phq.SCREEN_PATH.read_text(encoding="utf-8"))
    for lang in ("fr", "es", "zh"):
        data["stem_phq9"][lang] = f"[official {lang.upper()} translation needed]"
    path = tmp_path / "screen.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert phq.load_wording.__wrapped__(path).placeholders() == ["es", "fr", "zh"]


def test_mood_intro_goes_before_the_first_question_only(demo):
    _send(demo, SARAH, "0")
    keys = _keys(demo, SARAH)
    assert keys[-2:] == ["mood_intro", "mood_item"]
    _send(demo, SARAH, "9")                                         # not an option: re-asked, no second intro
    assert _keys(demo, SARAH).count("mood_intro") == 1


# --- scoring through the conversation ------------------------------------------------------------

def test_item_9_at_several_days_is_crisis_at_once_and_the_check_in_stops(demo):
    _send(demo, SARAH, "0", "1", "1", "1", "1")
    before = len(messages(demo, SARAH))
    _send(demo, SARAH, "2")                                         # item 9: Several days
    sent = _keys(demo, SARAH)[before:]
    assert sent == ["crisis"]
    assert queue.open_item(demo, SARAH)["tier"] == "red"
    clock.advance(demo, minutes=5)
    assert _keys(demo, SARAH)[-1] == "crisis"                       # no further question
    assert demo.execute("SELECT COUNT(*) FROM checkins WHERE mother_id = ? AND status = 'active'",
                        (SARAH,)).fetchone()[0] == 0


def test_phq2_of_3_is_red_and_nurse_will_call_at_the_end(demo):
    _send(demo, SARAH, "0", "1", "1", "2", "3")                     # items 3 and 4: 1 + 2 = 3
    assert queue.open_item(demo, SARAH)["tier"] == "red"
    assert _keys(demo, SARAH)[-1] == "mood_item"                     # the check-in goes on
    _send(demo, SARAH, "1")                                         # item 9: Not at all
    assert last_out(demo, SARAH)["step_key"] == "open_question"
    _send(demo, SARAH, "0")
    assert last_out(demo, SARAH)["template_key"] == "nurse_will_call"
    assert any("PHQ-2 = 3 (red at 3)" in e for e in queue.ranked(demo)[0]["evidence"])


@pytest.mark.parametrize("word", ["sometimes", "a veces", "Parfois.", "有時"])
def test_words_for_sometimes_at_item_9_are_crisis_offline(demo, word):
    _send(demo, SARAH, "0", "1", "1", "1", "1", word)
    assert _keys(demo, SARAH)[-1] == "crisis"


def test_phq2_of_2_is_yellow(demo):
    _send(demo, SARAH, "0", "1", "1", "2", "2", "1", "0")
    assert queue.open_item(demo, SARAH)["tier"] == "yellow"
    assert last_out(demo, SARAH)["template_key"] == "ack_review"


def test_one_item_at_several_days_is_green_and_stored(demo):
    _send(demo, SARAH, "0", "2", "1", "1", "1", "1", "0")
    assert queue.open_item(demo, SARAH) is None
    assert last_out(demo, SARAH)["template_key"] == "thanks"
    rows = demo.execute("SELECT item, option, score, instrument FROM screen_answers WHERE mother_id = ? ORDER BY item",
                        (SARAH,)).fetchall()
    assert [(r["item"], r["option"], r["score"]) for r in rows] == [(1, 2, 1), (2, 1, 0), (3, 1, 0), (4, 1, 0), (5, 1, 0)]
    assert {r["instrument"] for r in rows} == {"phq4_item9"}


def test_all_not_at_all_in_words_is_green_thanks_and_no_queue_item(demo):
    _send(demo, SARAH, "0", "not at all", "Never", "no", "1", "Not at all", "0")
    assert last_out(demo, SARAH)["template_key"] == "thanks"
    assert queue.open_item(demo, SARAH) is None


class _Fake:
    model_name = "fake-granite"

    def __init__(self, tier, needs):
        self.out = ClassifierOutput(tier=tier, needs=needs, confidence=0.6, evidence=[])

    def classify(self, reply, question, language):
        return ClassifierResult(self.out, self.model_name)


def test_a_model_self_harm_need_on_a_veces_at_item_9_is_crisis(demo):
    _send(demo, SARAH, "0", "1", "1", "1", "1")
    _send(demo, SARAH, "a veces", classifier=_Fake("yellow", ["self_harm"]))
    assert _keys(demo, SARAH)[-1] == "crisis"


def test_free_text_at_item_9_is_read_with_the_item_9_question(demo):
    seen = {}

    class Spy(_Fake):
        def classify(self, reply, question, language):
            seen["question"] = question
            return super().classify(reply, question, language)

    _send(demo, SARAH, "0", "1", "1", "1", "1")
    _send(demo, SARAH, "honestly some nights I think everyone would cope", classifier=Spy("yellow", ["self_harm"]))
    assert "better off dead" in seen["question"]
    assert _keys(demo, SARAH)[-1] == "crisis"


def test_a_late_2_to_item_9_is_crisis(demo):
    _send(demo, SARAH, "0", "1", "1", "1", "1")
    demo.execute("UPDATE checkins SET status = 'expired' WHERE mother_id = ? AND status = 'active'", (SARAH,))
    clock.advance(demo, hours=30)
    _send(demo, SARAH, "2")
    assert _keys(demo, SARAH)[-1] == "crisis"
    stored = demo.execute("SELECT option FROM screen_answers WHERE mother_id = ? AND item = 5", (SARAH,)).fetchone()
    assert stored["option"] == 2


def test_queue_shows_mood_answers_with_their_question(demo):
    _send(demo, SARAH, "0", "1", "1", "3")                          # item 3: PHQ-2 = 2, yellow
    item = queue.ranked(demo)[0]
    assert item["latest_reply"] == "Mood question 3 (PHQ-2): More than half the days"


# --- the EPDS by phone -----------------------------------------------------------------------------

def test_record_epds_result_with_q10_positive_is_red(demo):
    _send(demo, SARAH, "0", "1", "1", "2", "2")                     # yellow item
    item = queue.open_item(demo, SARAH)
    before = len(messages(demo, SARAH))
    queue.record_epds_result(demo, "N-01", item["id"], 9, q10_positive=True)
    item = queue.open_item(demo, SARAH)
    # Round 3 (G7): the total is always shown, and the earlier reason stays.
    assert item["tier"] == "red" and item["reason"] == "EPDS by phone: question 10 positive, total 9; Mood screen: PHQ-2 = 2; mood"
    assert len(messages(demo, SARAH)) == before                     # nothing sent to her
    row = demo.execute("SELECT total, q10_positive FROM epds_phone_results WHERE mother_id = ?", (SARAH,)).fetchone()
    assert (row["total"], row["q10_positive"]) == (9, 1)
    assert "epds_phone_recorded" in [e["action"] for e in audit.entries(demo, SARAH)]


def test_record_epds_result_negative_stores_numbers_only(demo):
    _send(demo, SARAH, "0", "1", "1", "2", "2")
    item = queue.open_item(demo, SARAH)
    queue.record_epds_result(demo, "N-01", item["id"], 9, q10_positive=False)
    assert queue.open_item(demo, SARAH)["tier"] == "yellow"
    with pytest.raises(ValueError):
        queue.record_epds_result(demo, "N-01", item["id"], 31, q10_positive=False)


# --- scorer ------------------------------------------------------------------------------------------

def test_scorer_thresholds():
    assert phq.evaluate({5: 2}).action == "crisis"
    assert phq.evaluate({1: 4}).tier == "red"                       # GAD-2 = 3
    assert phq.evaluate({3: 3}).tier == "yellow"                    # PHQ-2 = 2
    assert phq.evaluate({1: 2, 3: 2, 5: 1}).tier == "green"
    r = phq.evaluate({1: 3, 2: 3, 3: 4, 4: 4, 5: 1})
    assert (r.gad2, r.phq2, r.item9, r.tier, r.action) == (4, 6, 0, "red", "nurse_will_call")
