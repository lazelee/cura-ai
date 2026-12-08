"""3.4: truthful wording, neutral safety variants, and SMS length."""

import re

import pytest

from cura import clock, gateway, schedule, templates
from cura.config import SUPPORTED_LANGUAGES
from cura.gateway import NEUTRAL_ALLOWED, NeutralModeError
from tests.conftest import render

FORBIDDEN = {
    "en": ["nurse", "baby", "health", "mood", "depress"],
    "fr": ["infirmi", "bébé", "santé", "humeur", "dépress"],
    "es": ["enfermer", "bebé", "salud", "ánimo", "depresi"],
    "zh": ["护士", "宝宝", "婴儿", "健康", "情绪", "抑郁"],
}
ALL_FORBIDDEN = [w for words in FORBIDDEN.values() for w in words]


def _clean(text: str) -> bool:
    low = text.casefold()
    return not any(w in low for w in ALL_FORBIDDEN)


@pytest.mark.parametrize("key", sorted(NEUTRAL_ALLOWED))
@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_neutral_templates_never_name_health_topics(key, lang):
    text = render(key, lang, name="Alex", label="Week 2")
    assert _clean(text), f"{key}/{lang}: {text}"


# --- truthful wording ----------------------------------------------------------------------------

@pytest.mark.parametrize("lang", ["en", "fr"])
def test_crisis_offers_988_texting_only_in_english_and_french(lang):
    text = render("crisis", lang)
    assert "9-8-8" in text and "911" in text
    assert re.search(r"text|textez", text, re.I)


@pytest.mark.parametrize("key", ["crisis", "crisis_after_hours", "crisis_now", "crisis_neutral", "crisis_now_neutral"])
@pytest.mark.parametrize("lang", ["es", "zh"])
def test_crisis_in_spanish_and_chinese_says_988_texting_is_english_or_french(lang, key):
    # Round 7 (4b): 9-8-8 texting is English or French only, so 811 comes first and the 9-8-8 sentence
    # says so, with "may" for the phone interpreter.
    text = render(key, lang)
    assert "9-8-8" in text and "911" in text and "811" in text
    assert text.index("811") < text.index("9-8-8")
    assert ("inglés o francés" in text) if lang == "es" else ("英语或法语" in text)
    assert ("puede que haya un intérprete" in text) if lang == "es" else ("可能有翻译" in text)


@pytest.mark.parametrize("key", templates.keys())
@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_no_template_tells_anyone_to_text_911(key, lang):
    text = render(key, lang, name="Alex", label="Week 2").casefold()
    assert not re.search(r"(text|textez|texto|短信)[^.。]{0,15}911", text)


@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_nurse_will_call_is_time_neutral_and_names_811_and_911(lang):
    text = render("nurse_will_call", lang)
    assert "811" in text and "911" in text
    assert not re.search(r"soon|bientôt|pronto|很快", text)


@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_emergency_no_longer_claims_the_nurse_was_alerted(lang):
    text = render("emergency", lang)
    assert not re.search(r"alerted|prévenu|avisamos|已通知", text)


def test_welcome_names_the_nurses_hours():
    # Round 7: the welcome says when nurses read, not just "on weekdays".
    assert "Nurses read messages Monday to Friday, 8:30 a.m. to 4:30 p.m." in render("welcome", "en", name="A")


def test_health_line_number_is_a_setting(monkeypatch):
    monkeypatch.setenv("HEALTH_LINE_NUMBER", "1-866-797-0000")
    text = render("ack_review", "en")
    assert "1-866-797-0000" in text and "811" not in text


# --- neutral mode enforced in send_text ----------------------------------------------------------

def _neutral_mother(conn):
    return conn.execute("SELECT * FROM mothers WHERE safe_to_text = 'neutral' ORDER BY id").fetchone()


def _start_neutral_checkin(conn, mother):
    nxt = conn.execute("SELECT id FROM checkins WHERE mother_id = ? AND status = 'scheduled' AND kind = 'neutral' "
                       "ORDER BY due_at LIMIT 1", (mother["id"],)).fetchone()
    conn.execute("UPDATE checkins SET due_at = ? WHERE id = ?", (clock.iso(clock.now(conn)), nxt["id"]))
    schedule.tick(conn)


def _outbound(conn, mother_id):
    return conn.execute("SELECT template_key, body FROM messages WHERE mother_id = ? AND direction = 'out' "
                        "ORDER BY id", (mother_id,)).fetchall()


def test_a_neutral_mother_writing_i_want_to_die_gets_crisis_neutral(demo):
    mother = _neutral_mother(demo)
    gateway.receive(demo, mother["phone"], "I want to die")
    assert _outbound(demo, mother["id"])[-1]["template_key"] == "crisis_neutral"


def test_a_neutral_mothers_whole_journey_never_shows_a_forbidden_word(demo):
    mother = _neutral_mother(demo)
    _start_neutral_checkin(demo, mother)
    for text in ["my head is spinning today", "1", "2"]:   # free text at the check-in, an answer, then a late number
        clock.advance(demo, minutes=1)
        gateway.receive(demo, mother["phone"], text)
    for text in ["I want to die", "please stop texting me", "STOP"]:
        clock.advance(demo, minutes=1)
        gateway.receive(demo, mother["phone"], text)
    sent = _outbound(demo, mother["id"])
    assert sent and all(r["template_key"] in NEUTRAL_ALLOWED for r in sent), [r["template_key"] for r in sent]
    for r in sent:
        assert _clean(r["body"]), r["body"]
    assert sent[-1]["template_key"] == "stopped_neutral"


@pytest.mark.parametrize("key", ["danger_signs", "open_question", "mood_intro"])
def test_send_text_refuses_other_templates_for_a_neutral_mother(demo, key):
    mother = _neutral_mother(demo)
    with pytest.raises(NeutralModeError):
        gateway.send_text(demo, mother, "x", key)


def test_reprompt_after_text_becomes_the_plain_reprompt_in_neutral_mode(demo):
    mother = _neutral_mother(demo)
    _start_neutral_checkin(demo, mother)
    gateway.receive(demo, mother["phone"], "hmm not sure")
    last = _outbound(demo, mother["id"])[-1]
    assert last["template_key"] == "neutral_checkin"
    assert last["body"].startswith(render("reprompt", mother["language"]))


# --- SMS length -----------------------------------------------------------------------------------

# Over the 2-segment limit and kept whole, listed for Caleb: French and Spanish need letters outside
# GSM-7, so they go as UCS-2 (67 characters per part), and these can't fit in 2 parts without dropping
# required content or misspelling words (the brief also requires the "Día" label). Any accented name,
# such as Lucía, puts every message to her in UCS-2 too. Needs Caleb's decision.
# Round 7: the welcome may use 4 segments (it names the nurses' hours), and fits.
KNOWN_OVER_LIMIT = {("danger_signs", "fr"), ("danger_signs", "es")}


@pytest.mark.parametrize("key", templates.keys())
@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_segment_counts(key, lang):
    text = render(key, lang, name="Alexandra", label="Month 12")
    limit = templates.max_segments(key)
    segments = templates.sms_segments(text)
    if (key, lang) in KNOWN_OVER_LIMIT:
        assert segments > limit, f"{key}/{lang} now fits: remove it from KNOWN_OVER_LIMIT"
    else:
        assert segments <= limit, f"{key}/{lang}: {segments} segments (limit {limit})"


def test_segment_counter():
    assert templates.sms_segments("a" * 160) == 1 and templates.sms_segments("a" * 161) == 2
    assert templates.sms_segments("a" * 306) == 2 and templates.sms_segments("a" * 307) == 3
    assert templates.sms_segments("ê" * 70) == 1 and templates.sms_segments("ê" * 71) == 2
    assert templates.sms_segments("您" * 134) == 2 and templates.sms_segments("您" * 135) == 3
    assert templates.sms_segments("€" * 80) == 1 and templates.sms_segments("€" * 81) == 2


@pytest.mark.parametrize("key", ["emergency", "baby_emergency", "crisis", "emergency_neutral",
                                 "baby_emergency_neutral", "crisis_neutral"])
@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_safety_templates_keep_their_numbers(key, lang):
    text = render(key, lang)
    assert "911" in text
    if key.startswith("crisis"):
        assert "9-8-8" in text
