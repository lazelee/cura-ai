"""Round 7, task 6: any blood-pressure reading is red, nurse_will_call. Its presence, never its value."""

import pytest

from cura import gateway, queue, scenarios
from cura.triage.rules import apply_rules


@pytest.mark.parametrize("text,reading", [
    ("my BP was 150/95 this morning", "150/95"),
    ("bp 118/76 all good", "118/76"),                       # a normal value is still a reading: no range logic
    ("blood pressure is 140 over 90", "140 over 90"),
    ("130/85", "130/85"),
    ("Ma tension est à 14/9", "14/9"),
    ("ma pression 150/100", "150/100"),
    ("presión 140/90", "140/90"),
    ("la presión estaba en 150/100", "150/100"),
    ("血压150/100", "150/100"),
    ("高压150", "150"),
    ("xue ya 150", "150"),
])
def test_a_blood_pressure_reading_is_red_nurse_will_call(text, reading):
    result = apply_rules(text)
    assert result.tier == "red" and result.actions == ["nurse_will_call"]
    assert [h.matched for h in result.hits if h.category == "blood_pressure"] == [reading]


@pytest.mark.parametrize("text", ["see you 12/09", "appointment 12/09 at 10:30", "it's 24/7 crying", "pain is 9/10",
                                  "rated 10/10", "beaucoup de tension depuis 10 jours", "the baby is 3/4 asleep",
                                  "my bp was fine", "on 2026/12/09"])
def test_dates_times_scores_and_words_alone_are_not_readings(text):
    assert not [h for h in apply_rules(text).hits if h.category == "blood_pressure"]


def test_the_queue_quotes_the_reading_without_interpreting_it(demo):
    mid = scenarios.SARAH
    demo.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (mid,))
    gateway.receive(demo, scenarios.phone_of(demo, mid), "my BP was 150/95 at the pharmacy")
    item = queue.open_item(demo, mid)
    assert item["tier"] == "red"
    assert "Blood pressure reading reported: 150/95 (not interpreted)" in item["reason"]


def test_the_demo_texts_have_no_reading():
    for text in (scenarios.LUCIA_TEXT, scenarios.CAMILLE_TEXT, scenarios.MEI_TEXT, scenarios.SARAH_TEXT):
        assert not [h for h in apply_rules(text).hits if h.category == "blood_pressure"]
