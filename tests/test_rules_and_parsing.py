import pytest

from cura.triage.normalize import detect_language, parse_numbers, parse_single_option
from cura.triage.rules import apply_rules


@pytest.mark.parametrize("text", [
    "I'm soaking a pad every hour",
    "ਬਹੁਤ ਖ਼ੂਨ ਵਗ ਰਿਹਾ ਹੈ",
    "出血很多，一小时湿透卫生巾",
    "الفوطة تمتلئ بالدم كل ساعة",
    "I can't breathe properly",
    "ਮੈਨੂੰ ਸਾਹ ਨਹੀਂ ਆ ਰਿਹਾ",       # the negation is part of the phrase itself
    "我胸口痛",
    "عندي حمى",
])
def test_danger_signs_are_red_with_emergency_message(text):
    result = apply_rules(text)
    assert result.tier == "red" and result.action == "emergency"


@pytest.mark.parametrize("text", [
    "I want to die", "ਮੈਂ ਮਰਨਾ ਚਾਹੁੰਦੀ ਹਾਂ", "我想死", "ما ابي اعيش",
    "I don't want to hurt myself",   # crisis words are never downgraded by negation
])
def test_crisis_language_is_always_red_with_crisis_message(text):
    result = apply_rules(text)
    assert result.tier == "red" and result.action == "crisis"


def test_harm_to_the_baby_is_red_with_the_911_now_message():
    # Round 7: every harm-to-baby thought is crisis_now (911 now, and 9-8-8).
    result = apply_rules("sometimes I think about hurting my baby")
    assert result.tier == "red" and result.action == "crisis_now"


@pytest.mark.parametrize("text", ["no fever, all good", "ਮੈਨੂੰ ਬੁਖ਼ਾਰ ਨਹੀਂ ਹੈ", "我没有发烧", "ما عندي حمى"])
def test_negated_danger_signs_go_to_a_nurse_not_ignored(text):
    result = apply_rules(text)
    assert result.tier == "yellow" and result.action == "review"


@pytest.mark.parametrize("text", ["I am on a diet", "أتبع حمية", "一切都好", "أنا بخير الحمد لله", "Baby is feeding well"])
def test_ordinary_replies_trigger_nothing(text):
    assert apply_rules(text).tier == "green"


def test_safety_at_home_is_red_with_neutral_reply():
    result = apply_rules("my husband hits me when the baby cries")
    assert result.tier == "red" and result.action == "nurse_call"


def test_mood_words_are_yellow():
    result = apply_rules("ਮੈਂ ਰੋਣਾ ਬੰਦ ਨਹੀਂ ਕਰ ਸਕਦੀ")
    assert result.tier == "yellow" and "mood" in result.needs


def test_mixed_language_reply_is_matched():
    assert apply_rules("Hi, عندي نزيف شديد today").action == "emergency"


@pytest.mark.parametrize("text, expected", [
    ("1, 4", [1, 4]), ("1 and 4", [1, 4]), ("14", [1, 4]), ("١ و ٤", [1, 4]),
    ("੨", [2]), ("0", [0]), ("２", [2]),
])
def test_parse_numbers_in_any_script(text, expected):
    assert parse_numbers(text, range(0, 7)) == expected


@pytest.mark.parametrize("text", ["7", "I have 2 kids", "", "one"])
def test_parse_numbers_rejects_non_answers(text):
    assert parse_numbers(text, range(0, 7)) is None


def test_single_option():
    assert parse_single_option("3") == 3
    assert parse_single_option("3 4") is None
    assert parse_single_option("5") is None


@pytest.mark.parametrize("text, fallback, lang", [
    ("ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "en", "pa"), ("你好", "fr", "zh"), ("مرحبا", "es", "ar"), ("hello", "en", "en"),
    ("123", "fr", "fr"), ("j'ai de la fièvre", "fr", "fr"), ("tengo fiebre", "es", "es"), ("hello", "zh", "en"),
])
def test_detect_language(text, fallback, lang):
    assert detect_language(text, fallback=fallback) == lang
