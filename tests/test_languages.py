"""3.3: English, French, Spanish and Mandarin Chinese (Simplified and Traditional)."""

import pytest

from cura import gateway, templates
from cura.config import SUPPORTED_LANGUAGES
from cura.triage.models import OfflineClassifier
from cura.triage.normalize import normalize
from cura.triage.rules import apply_rules


def test_the_four_enrolment_languages():
    assert SUPPORTED_LANGUAGES == ("en", "fr", "es", "zh")


@pytest.mark.parametrize("key", templates.keys())
def test_no_template_keeps_punjabi_or_arabic(key):
    import json
    data = json.loads(templates.TEMPLATES_PATH.read_text(encoding="utf-8"))
    assert set(data["messages"][key]) == set(SUPPORTED_LANGUAGES)


@pytest.mark.parametrize("text", [
    "Tengo fiebre", "j'ai de la fièvre", "j'ai de la fievre", "Je n'arrive pas a respirer",
    "Tengo vision borrosa", "我發燒了", "I can't stop bleeding",
])
def test_rules_alone_red_emergency(text):
    result = apply_rules(text)
    assert result.tier == "red" and result.action == "emergency", text


def test_traditional_chinese_crisis():
    result = apply_rules("我想自殺")
    assert result.tier == "red" and result.action == "crisis"


def test_spanish_baby_emergency_without_accents():
    assert apply_rules("Mi bebe no respira").action == "baby_emergency"


@pytest.mark.parametrize("text", ["Supuse que era normal", "Me puse la crema", "Estoy en el campus"])
def test_no_rule_hit_on_ordinary_spanish(text):
    assert apply_rules(text).hits == []


@pytest.mark.parametrize("text", ["No tengo fiebre", "je n'ai pas de fièvre"])
def test_negated_french_and_spanish_are_yellow(text):
    result = apply_rules(text)
    assert result.tier == "yellow" and result.action == "review"


@pytest.mark.parametrize("text", ["Je ne vais pas bien", "Ça va pas du tout", "Me siento bien mal"])
def test_offline_stand_in_is_never_green_on_these(text):
    out = OfflineClassifier().classify(text, "q", "fr").output
    assert out.tier != "green"


@pytest.mark.parametrize("text", ["Tout va bien, merci", "Estoy bien, gracias", "Me siento bien"])
def test_multi_word_reassurance_is_green_offline(text):
    assert OfflineClassifier().classify(text, "q", "fr").output.tier == "green"


@pytest.mark.parametrize("text", ["bien", "ça va"])
def test_bare_bien_and_ca_va_are_not_reassurance(text):
    assert OfflineClassifier().classify(text, "q", "fr").output.tier == "yellow"


def test_accents_fold_only_on_latin_letters():
    assert normalize("FIÈVRE Visión Ñandú") == "fievre vision nandu"
    assert normalize("ਬੁਖ਼ਾਰ") == normalize("ਬੁਖਾਰ")                    # Gurmukhi handled as before
    assert normalize("أريد") == "اريد"                               # Arabic handled as before


def test_traditional_chinese_maps_to_simplified():
    assert normalize("我發燒了，頭很痛") == "我发烧了,头很痛"      # NFKC also makes the full-width comma plain
    assert normalize("吃不下東西") == "吃不下东西"


@pytest.mark.parametrize("word", ["arrêt", "ARRETER", "alto", "parar", "baja", "stop", "停止"])
def test_stop_words_in_french_and_spanish(word):
    assert gateway.is_stop(word)


def test_french_and_spanish_match_whole_words_only():
    assert apply_rules("j'ai un pustule").hits == []                 # not "pus"
    assert apply_rules("la plaie a du pus").action == "emergency"
