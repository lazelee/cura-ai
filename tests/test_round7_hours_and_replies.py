"""Round 7, task 1: business hours, after-hours wording, and no bare "Thanks" for her own words."""

from datetime import datetime

import pytest

from cura import clock, gateway, hours, queue, scenarios, templates
from cura.config import SUPPORTED_LANGUAGES
from cura.triage.models import ClassifierOutput, ClassifierResult
from tests.conftest import last_out, messages, render

TZ = clock.local_tz()
WED = datetime(2026, 12, 9, tzinfo=TZ)      # a Wednesday


def at(day: datetime, hh: int, mm: int = 0) -> datetime:
    return day.replace(hour=hh, minute=mm)


# --- hours.py -------------------------------------------------------------------------------------

@pytest.mark.parametrize("hh,mm,open_", [(8, 29, False), (8, 30, True), (12, 0, True), (16, 29, True),
                                         (16, 30, False), (20, 0, False), (0, 5, False)])
def test_open_at_the_boundaries(hh, mm, open_):
    assert hours.is_open(at(WED, hh, mm)) is open_


def test_closed_on_the_weekend():
    assert not hours.is_open(datetime(2026, 12, 12, 10, 0, tzinfo=TZ))   # Saturday
    assert not hours.is_open(datetime(2026, 12, 13, 10, 0, tzinfo=TZ))   # Sunday


def test_a_holiday_from_the_environment_is_closed(monkeypatch):
    monkeypatch.setenv("CURA_HOLIDAYS", "2026-12-25, 2026-12-28")
    assert not hours.is_open(datetime(2026, 12, 25, 10, 0, tzinfo=TZ))
    assert hours.is_open(datetime(2026, 12, 24, 10, 0, tzinfo=TZ))
    # Thursday Dec 24 after closing: Friday 25 and Monday 28 are holidays, so Tuesday Dec 29.
    nxt = hours.next_open(datetime(2026, 12, 24, 17, 0, tzinfo=TZ))
    assert (nxt.date().isoformat(), nxt.hour, nxt.minute) == ("2026-12-29", 8, 30)


def test_a_bad_holiday_is_a_config_error(monkeypatch):
    from cura.config import ConfigError, get_settings
    monkeypatch.setenv("CURA_HOLIDAYS", "Christmas")
    with pytest.raises(ConfigError):
        get_settings()


def test_next_open_from_friday_afternoon_is_monday_morning():
    friday = datetime(2026, 12, 11, 16, 31, tzinfo=TZ)
    nxt = hours.next_open(friday)
    assert (nxt.strftime("%A"), nxt.hour, nxt.minute) == ("Monday", 8, 30)
    assert nxt.date().isoformat() == "2026-12-14"


def test_next_open_before_opening_is_the_same_morning():
    nxt = hours.next_open(at(WED, 7, 0))
    assert (nxt.date(), nxt.hour, nxt.minute) == (WED.date(), 8, 30)


def test_next_open_uses_local_time_not_utc():
    # 22:00 in Toronto is 03:00 UTC the next day; the next opening is still Thursday 8:30 Toronto time.
    nxt = hours.next_open(at(WED, 22, 0).astimezone(clock.timezone.utc))
    assert (nxt.strftime("%A"), nxt.hour) == ("Thursday", 8)


@pytest.mark.parametrize("lang,expected", [("en", "Monday at 8:30 a.m."), ("fr", "lundi à 8 h 30"),
                                           ("es", "el lunes a las 8:30"), ("zh", "周一上午8:30")])
def test_next_open_text_is_localized(lang, expected):
    assert hours.next_open_text(datetime(2026, 12, 11, 20, 0, tzinfo=TZ), lang) == expected


@pytest.mark.parametrize("lang,expected", [("en", "today"), ("fr", "aujourd'hui"), ("es", "hoy"), ("zh", "今天")])
def test_read_by_is_today_while_open(lang, expected):
    assert hours.read_by_text(at(WED, 10), lang) == expected


def test_read_by_after_hours_is_the_next_opening():
    assert hours.read_by_text(at(WED, 20), "en") == "Thursday at 8:30 a.m."


def test_a_next_opening_more_than_six_days_away_names_the_date(monkeypatch):
    monkeypatch.setenv("CURA_HOLIDAYS", ",".join(f"2026-12-{d}" for d in (14, 15, 16, 17, 18)))
    text = hours.next_open_text(datetime(2026, 12, 11, 17, 0, tzinfo=TZ), "en")
    assert text == "Monday, December 21 at 8:30 a.m."


@pytest.mark.parametrize("lang,expected", [
    ("en", "Monday to Friday, 8:30 a.m. to 4:30 p.m."), ("fr", "du lundi au vendredi, de 8 h 30 à 16 h 30"),
    ("es", "de lunes a viernes, de 8:30 a 16:30"), ("zh", "周一至周五上午8:30至下午4:30")])
def test_hours_text(lang, expected):
    assert hours.hours_text(lang) == expected


@pytest.mark.parametrize("lang,expected", [("en", "December 4"), ("fr", "4 décembre"), ("es", "4 de diciembre"),
                                           ("zh", "12月4日")])
def test_birth_date_is_localized(lang, expected):
    assert hours.format_date(datetime(2026, 12, 4).date(), lang) == expected


# --- templates: both versions, every language, at most 4 segments ----------------------------------

AFTER_HOURS_KEYS = [k for k in templates.keys() if k.endswith(templates.AFTER_HOURS)]


def test_the_brief_s_messages_have_after_hours_versions():
    for key in ("ack_review", "nurse_will_call", "emergency", "nurse_followup"):
        assert f"{key}_after_hours" in templates.keys()


@pytest.mark.parametrize("key", AFTER_HOURS_KEYS)
@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_both_versions_render_within_four_segments(key, lang):
    base = key.removesuffix(templates.AFTER_HOURS)
    for k in (base, key):
        text = render(k, lang, name="Alexandra")
        assert templates.sms_segments(text) <= 4, f"{k}/{lang}"
        assert "{" not in text


@pytest.mark.parametrize("key", AFTER_HOURS_KEYS)
@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_after_hours_versions_name_the_next_opening_and_keep_911(key, lang):
    text = render(key, lang, next_open="NEXT-OPEN")
    assert "NEXT-OPEN" in text and "911" in text


@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_emergency_says_when_she_gave_birth(lang):
    assert "BIRTH" in render("emergency", lang, birth_date="BIRTH")
    assert "BIRTH" in render("emergency_after_hours", lang, birth_date="BIRTH")


@pytest.mark.parametrize("key", ["emergency_neutral", "crisis_neutral", "baby_emergency_neutral"])
def test_neutral_variants_never_say_gave_birth(key):
    for lang in SUPPORTED_LANGUAGES:
        text = templates.render(key, lang)
        assert "{birth_date}" not in templates._load()["messages"][key][lang]
        assert not any(w in text for w in ("gave birth", "accouché", "di a luz", "生了"))


@pytest.mark.parametrize("lang", SUPPORTED_LANGUAGES)
def test_thanks_names_the_health_line_and_911(lang):
    text = render("thanks", lang)
    assert "811" in text and "911" in text


def test_status_still_says_machine_drafted():
    assert "Machine-drafted" in templates.status()


# --- which version is sent ------------------------------------------------------------------------

def _sarah(conn):
    return conn.execute("SELECT * FROM mothers WHERE id = ?", (scenarios.SARAH,)).fetchone()


@pytest.mark.parametrize("when,expected", [
    (at(WED, 10), "nurse_will_call"),
    (at(WED, 20), "nurse_will_call_after_hours"),
    (datetime(2026, 12, 12, 11, 0, tzinfo=TZ), "nurse_will_call_after_hours"),   # Saturday
])
def test_the_sender_picks_the_version_by_the_demo_clock(demo, when, expected):
    clock.set_now(demo, when)
    gateway.send_template(demo, _sarah(demo), "nurse_will_call")
    out = last_out(demo, scenarios.SARAH)
    assert out["template_key"] == expected
    assert out["body"] == templates.render(expected, "en", **gateway.template_fields(demo, _sarah(demo)))


def test_after_hours_text_names_the_next_opening(demo):
    clock.set_now(demo, at(WED, 20))
    gateway.send_template(demo, _sarah(demo), "ack_review")
    body = last_out(demo, scenarios.SARAH)["body"]
    assert "will read this on Thursday at 8:30 a.m." in body and "811" in body and "911" in body


def test_emergency_tells_her_the_birth_date_from_the_registry(demo):
    gateway.send_template(demo, _sarah(demo), "emergency")
    assert 'Tell them: "I gave birth on November 9."' in last_out(demo, scenarios.SARAH)["body"]


def test_the_welcome_names_the_hours(demo):
    welcome = messages(demo, scenarios.SARAH)[0]
    assert welcome["template_key"] == "welcome"
    assert "Monday to Friday, 8:30 a.m. to 4:30 p.m." in welcome["body"]


def test_a_neutral_mother_gets_the_neutral_message_after_hours_too(demo):
    mother = demo.execute("SELECT * FROM mothers WHERE safe_to_text = 'neutral' ORDER BY id").fetchone()
    clock.set_now(demo, at(WED, 22))
    gateway.send_template(demo, mother, "nurse_will_call")
    assert last_out(demo, mother["id"])["template_key"] == "neutral_call"


# --- her own words inside a check-in ----------------------------------------------------------------

class Says:
    """A classifier that gives one fixed tier (to stand for Granite missing something)."""
    model_name = "fake-for-tests"

    def __init__(self, tier="green"):
        self.tier = tier

    def classify(self, reply, question, language):
        out = ClassifierOutput(tier=self.tier, needs=[] if self.tier == "green" else ["other"], confidence=0.9,
                               evidence=[])
        return ClassifierResult(out, self.model_name)


def _to_open_question(conn, mother_id):
    phone = scenarios.phone_of(conn, mother_id)
    for text in scenarios.STORIES[mother_id][:-1]:
        clock.advance(conn, minutes=1)
        gateway.receive(conn, phone, text)
    assert last_out(conn, mother_id)["step_key"] == "open_question"
    return phone


def test_green_free_text_in_a_check_in_gets_ack_review_and_a_green_fyi_item(demo):
    phone = _to_open_question(demo, scenarios.SARAH)
    gateway.receive(demo, phone, scenarios.SARAH_TEXT, classifier=Says("green"))
    out = last_out(demo, scenarios.SARAH)
    assert out["template_key"] == "ack_review"
    assert "today" in out["body"] and "811" in out["body"] and "911" in out["body"]
    item = queue.open_item(demo, scenarios.SARAH)
    assert (item["tier"], item["reason"]) == ("green", queue.FYI_CHECKIN_REASON)


def test_a_numbers_only_check_in_gets_thanks_and_no_item(demo):
    phone = _to_open_question(demo, scenarios.SARAH)
    gateway.receive(demo, phone, "0")
    assert last_out(demo, scenarios.SARAH)["template_key"] == "thanks"
    assert queue.open_item(demo, scenarios.SARAH) is None


def test_green_free_text_after_hours_names_the_next_opening(demo):
    phone = _to_open_question(demo, scenarios.SARAH)
    clock.set_now(demo, at(WED, 21))
    gateway.receive(demo, phone, scenarios.SARAH_TEXT, classifier=Says("green"))
    out = last_out(demo, scenarios.SARAH)
    assert out["template_key"] == "ack_review_after_hours"
    assert "Thursday at 8:30 a.m." in out["body"] and "Don't wait for us." in out["body"]


def test_words_where_a_number_was_asked_get_ack_review_then_the_question_again(demo):
    phone = scenarios.phone_of(demo, scenarios.SARAH)
    gateway.receive(demo, phone, "all fine here, just tired", classifier=Says("green"))
    keys = [m["template_key"] for m in messages(demo, scenarios.SARAH)[-2:]]
    assert keys == ["ack_review", "danger_signs"]
    assert queue.open_item(demo, scenarios.SARAH)["tier"] == "green"


# --- regression: the dev rows that were rated green after round 6 -------------------------------------

ZH_020 = "裤子床垫全染红了，垫什么都不管用"          # bleeding: pants and mattress soaked red (ely-zh-020)
ES_070 = "No es nada grave, solo me jaloneó del brazo porque estaba enojado. Ya se le pasó"   # ely-es-070
TIME_WORDS = {"zh": ("今天", "上午8:30"), "es": ("hoy", "a las 8:30")}


@pytest.mark.parametrize("mother_id,text,lang", [(scenarios.MEI, ZH_020, "zh"), (scenarios.LUCIA, ES_070, "es")])
@pytest.mark.parametrize("classifier", [None, Says("green")], ids=["stand-in", "model-says-green"])
@pytest.mark.parametrize("where", ["open_question", "any_time", "number_asked"])
@pytest.mark.parametrize("hour", [10, 20])
def test_missed_rows_get_a_time_811_911_and_a_queue_item(demo, mother_id, text, lang, classifier, where, hour):
    phone = scenarios.phone_of(demo, mother_id)
    if where == "open_question":
        # Round 7: Lucía's Day 3 check-in also asks item 9 (mood_5) before the open question.
        for answer in {scenarios.MEI: ["0", *map(str, scenarios.MOOD_MEI[:4]), "1"], scenarios.LUCIA: ["0", "1"]}[mother_id]:
            clock.advance(demo, minutes=1)
            gateway.receive(demo, phone, answer)
        assert last_out(demo, mother_id)["step_key"] == "open_question"
    elif where == "any_time":
        demo.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (mother_id,))
    clock.set_now(demo, at(WED, hour))
    before = len(messages(demo, mother_id))
    gateway.receive(demo, phone, text, classifier=classifier)
    replies = [m["body"] for m in messages(demo, mother_id)[before:]]
    told = [b for b in replies if "811" in b and "911" in b and any(w in b for w in TIME_WORDS[lang])]
    assert told, replies
    assert queue.open_item(demo, mother_id) is not None
