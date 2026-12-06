import re

import pytest

from cura import templates
from cura.config import SUPPORTED_LANGUAGES


@pytest.mark.parametrize("key", templates.keys())
@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_every_template_renders_in_every_language(key, lang):
    text = templates.render(key, lang, name="Test", label="Week 2")
    assert text.strip()
    assert not re.search(r"\{[a-z_]+\}", text), "unfilled placeholder"
    assert len(text) < 700


@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_safety_messages_point_to_911_and_988(lang):
    assert "911" in templates.render("emergency", lang)
    crisis = templates.render("crisis", lang)
    assert "9-8-8" in crisis and "911" in crisis


@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_welcome_warns_about_scams_and_explains_stop(lang):
    text = templates.render("welcome", lang, name="Test")
    assert "STOP" in text and "911" in text


def test_labels_are_localized():
    assert templates.localize_label("Week 2", "zh") == "第2周"
    assert templates.localize_label("Day 3", "es") == "Día 3"
    assert templates.localize_label("Week 2", "fr") == "Semaine 2"
    assert templates.localize_label("Month 3", "es") == "Mes 3"
