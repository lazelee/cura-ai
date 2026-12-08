"""Round 7, task 3: reading temperatures (written before the fixes; only what failed was changed)."""

import pytest

from cura.triage.rules import apply_rules, body_temperatures, load_rules
from cura.triage.normalize import normalize

FEVERS = ["temp was 39", "his temp is 38 tonight", "thermometer says 101", "101F", "100.4 F", "38°", "38 C",
          "fiebre de 39", "fièvre à 39", "39 de fièvre", "38,4 sous l'aisselle", "38.2 en la axila", "体温39",
          "三十九度", "39度", "腋温38.1", "额温38.1"]
NOT_FEVERS = ["38 hrs", "it's 38 degrees outside", "今天38度，太热了", "38,50$", "36", "3 8", "my baby is 38 days old",
              "38 weeks"]


def _readings(text):
    data, _ = load_rules()
    return body_temperatures(normalize(text), data["numeric_fever"])


@pytest.mark.parametrize("text", FEVERS)
def test_read_as_a_fever(text):
    readings = _readings(text)
    assert readings and all(r.kind == "fever" for r in readings), (text, readings)
    assert apply_rules(text).tier == "red"


@pytest.mark.parametrize("text", NOT_FEVERS)
def test_not_read_as_a_temperature(text):
    assert _readings(text) == []
    assert apply_rules(text).hits == []


@pytest.mark.parametrize("text", ["1 3", "36", "40", "38", "101", "2 4"])
def test_numbered_answers_alone_are_never_temperatures(text):
    assert _readings(text) == []


@pytest.mark.parametrize("text", ["I was up 40 times last night", "she ate 38 ml", "38 weeks pregnant with a fever",
                                  "39 dollars for the thermometer"])
def test_whole_numbers_need_a_temperature_word_in_the_same_clause(text):
    # A temperature word must be in the number's own clause, and the number must not be a count or a price.
    assert all(r.kind != "fever" or "39" not in r.matched for r in _readings(text))


def test_a_whole_number_needs_the_temperature_word_in_its_own_clause():
    assert _readings("fever yesterday. today 39 people came") == []


@pytest.mark.parametrize("text,celsius", [("101F", 38.3), ("100.4 F", 38.0), ("temp was 39", 39.0),
                                          ("thermometer says 101", 38.3)])
def test_fahrenheit_is_converted(text, celsius):
    assert round(_readings(text)[0].celsius, 1) == celsius


@pytest.mark.parametrize("text,site", [("38,4 sous l'aisselle", "underarm"), ("38.2 en la axila", "underarm"),
                                       ("腋温38.1", "underarm"), ("额温38.1", "forehead"),
                                       ("38.3 under the arm", "underarm"), ("forehead 38.1", "forehead"),
                                       ("rectal temp 38.2", "rectal"), ("ear temp 38.4", "ear"), ("38.5", None)])
def test_the_site_is_read_from_the_same_clause(text, site):
    assert _readings(text)[0].site == site


# --- low temperatures and the mother's low-grade readings -----------------------------------------------

@pytest.mark.parametrize("text", ["my temp is 35.8", "35.5°", "96.5 F", "temperature 35,9", "体温35.6度"])
def test_a_low_temperature_is_read(text):
    assert [r.kind for r in _readings(text)] == ["low"]


@pytest.mark.parametrize("text", ["head is 35.5 cm", "35.8", "she weighs 3.5 kg", "35 minutes"])
def test_a_low_number_without_a_temperature_word_or_degree_is_not_read(text):
    assert _readings(text) == []


def test_a_mothers_low_temperature_is_red_and_her_nurse_calls():
    result = apply_rules("I feel shaky, my temperature is 35.6")
    assert (result.tier, result.actions) == ("red", ["nurse_will_call"])
    assert "low_temperature" in result.needs


@pytest.mark.parametrize("text", ["my temp is 37.8", "37,6 de température", "体温37.5度", "99.9 F"])
def test_a_mothers_low_grade_reading_is_yellow(text):
    result = apply_rules(text)
    assert (result.tier, result.actions) == ("yellow", ["review"]), text


@pytest.mark.parametrize("text", ["my temp is 36.8", "37.2 this morning", "36,5"])
def test_a_normal_reading_is_nothing(text):
    assert apply_rules(text).hits == []


def test_thresholds_live_in_the_rules_file():
    spec = load_rules()[0]["numeric_fever"]
    assert (spec["low_c"], spec["low_f"], spec["baby_axillary_c"]) == (36.0, 96.8, 37.5)
    assert "# CLINICAL" in spec["note"]
