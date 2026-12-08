"""Round-2 fixes brief (Dec 6): one section per fix."""

import json

import pytest

from cura import clock, gateway, queue, scenarios
from cura.triage.models import ClassifierOutput, ClassifierResult, OfflineClassifier
from tests.conftest import last_out, messages, render


class Fake:
    model_name = "fake-granite-for-tests"

    def __init__(self, tier, needs=(), confidence=0.9, evidence=()):
        self.out = ClassifierOutput(tier=tier, needs=list(needs), confidence=confidence, evidence=list(evidence))
        self.outbound_when_called = None
        self.conn = self.mother_id = None

    def classify(self, reply, question, language):
        if self.conn is not None:
            self.outbound_when_called = [m["template_key"] for m in messages(self.conn, self.mother_id)]
        return ClassifierResult(self.out, self.model_name)


def _at_danger_signs(conn):
    return conn.execute("SELECT mother_id FROM checkins WHERE status = 'active' AND current_step = 0 "
                        "AND kind LIKE 'danger%' ORDER BY mother_id").fetchone()["mother_id"]


def _keys(conn, mid):
    return [m["template_key"] for m in messages(conn, mid)]


def _send(conn, mid, *texts, classifier=None):
    phone = scenarios.phone_of(conn, mid)
    for t in texts:
        clock.advance(conn, minutes=1)
        gateway.receive(conn, phone, t, classifier=classifier)


# --- F1: rules send urgent messages before the model runs ----------------------------------------------

def test_f1_rule_caught_emergency_is_sent_before_the_model_is_called(demo):
    mid = _at_danger_signs(demo)
    spy = Fake("red", ["bleeding"], 0.9, ["bleeding"])
    spy.conn, spy.mother_id = demo, mid
    _send(demo, mid, "I can't stop bleeding", classifier=spy)
    assert spy.outbound_when_called is not None and spy.outbound_when_called[-1] == "emergency_neutral"
    keys = _keys(demo, mid)                                       # round 3 (G4): neutral before the model
    assert keys.count("emergency_neutral") == 1 and "emergency" not in keys     # never sent twice


def test_f1_the_model_adds_an_extra_message_afterwards(demo):
    mid = _at_danger_signs(demo)
    model = Fake("red", ["bleeding", "self_harm"], 0.9, ["bleeding"])
    _send(demo, mid, "I can't stop bleeding", classifier=model)
    keys = _keys(demo, mid)
    assert keys.count("emergency_neutral") == 1 and keys.count("crisis") == 1 and "emergency" not in keys
    assert keys.index("emergency_neutral") < keys.index("crisis")


def test_f1_rules_first_also_for_a_mother_who_stopped(demo):
    mid = scenarios.SARAH
    _send(demo, mid, "STOP")
    spy = Fake("green")
    spy.conn, spy.mother_id = demo, mid
    _send(demo, mid, "I want to kill myself", classifier=spy)
    assert spy.outbound_when_called[-1] == "crisis_neutral"
    assert _keys(demo, mid).count("crisis_neutral") == 1 and "crisis" not in _keys(demo, mid)


def test_f1_a_crash_after_the_rule_message_never_sends_it_twice(demo, monkeypatch):
    from cura import conversation, schedule
    mid = _at_danger_signs(demo)

    def crash(*a, **k):
        raise RuntimeError("power cut")

    monkeypatch.setattr(conversation, "run_models", crash)
    with pytest.raises(RuntimeError):
        _send(demo, mid, "I can't stop bleeding")
    assert _keys(demo, mid)[-1] == "emergency_neutral"              # out before the crash
    monkeypatch.undo()
    clock.advance(demo, minutes=6)
    assert schedule.tick(demo)["recovered"] == 1
    assert _keys(demo, mid).count("emergency_neutral") == 1 and "emergency" not in _keys(demo, mid)


def test_f1_the_sweep_also_sends_the_rule_message_before_the_model(demo, monkeypatch):
    from cura import conversation, schedule
    mid = _at_danger_signs(demo)

    def crash(*a, **k):
        raise RuntimeError("power cut")

    monkeypatch.setattr(conversation, "_send_rules_first", crash)
    with pytest.raises(RuntimeError):
        _send(demo, mid, "I can't stop bleeding")
    assert not {"emergency", "emergency_neutral"} & set(_keys(demo, mid))
    monkeypatch.undo()
    spy = Fake("green")
    spy.conn, spy.mother_id = demo, mid
    clock.advance(demo, minutes=6)
    schedule.tick(demo, classifier=spy)
    assert spy.outbound_when_called[-1] == "emergency_neutral"
    assert _keys(demo, mid).count("emergency_neutral") == 1


# --- F2: abuse disclosures stay discreet ------------------------------------------------------------

def test_f2_abuse_plus_suicidal_thoughts_gets_neutral_9_8_8_and_a_neutral_close(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "My husband hits me and I want to die")
    keys = _keys(demo, mid)
    assert "crisis_neutral" in keys and "crisis" not in keys
    assert keys[-1] == "neutral_call"
    assert not {"ack_review", "nurse_will_call"} & set(keys[keys.index("crisis_neutral"):])
    assert "safety at home" in queue.open_item(demo, mid)["reason"].lower()


def test_f2_abuse_alone_sends_no_crisis_text(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "My husband hits me")
    keys = _keys(demo, mid)
    assert not {"crisis", "crisis_neutral"} & set(keys)
    assert keys[-1] == "neutral_call"
    assert "safety at home" in queue.open_item(demo, mid)["reason"].lower()


def test_f2_model_reported_safety_at_home_makes_every_message_neutral(demo):
    mid = _at_danger_signs(demo)
    model = Fake("red", ["wound", "safety_at_home"], 0.9, ["really hurts down there"])
    _send(demo, mid, "he pushed me down and now it really hurts down there", classifier=model)   # no rule hit
    keys = _keys(demo, mid)
    assert "emergency_neutral" in keys and "emergency" not in keys
    assert keys[-1] == "neutral_call"
    reason = queue.open_item(demo, mid)["reason"]
    assert reason.startswith("Danger sign reported") and reason.endswith("; safety at home: call with care")


def test_f2_rule_caught_abuse_with_a_danger_sign_is_neutral_before_the_model_runs(demo):
    mid = _at_danger_signs(demo)
    spy = Fake("green")
    spy.conn, spy.mother_id = demo, mid
    _send(demo, mid, "he hit me and my stitches opened", classifier=spy)
    assert spy.outbound_when_called[-1] == "emergency_neutral"
    assert "emergency" not in _keys(demo, mid)


def test_f2_outside_a_check_in_the_close_is_neutral_too(demo):
    sarah = scenarios.SARAH
    demo.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (sarah,))
    demo.execute("UPDATE messages SET step_key = NULL WHERE mother_id = ?", (sarah,))
    _send(demo, sarah, "I'm scared of my husband")
    assert _keys(demo, sarah)[-1] == "neutral_call"


def test_f2_system_prompt_separates_harm_from_another_person():
    from cura.triage.models import SYSTEM_PROMPT
    assert ("Harm or threats from another person are safety_at_home, not self_harm or harm_baby, "
            "unless she also writes about harming herself or her baby.") in SYSTEM_PROMPT


# --- F3: the mood screen holds each questionnaire's own wording --------------------------------------

def _load_script(name):
    import importlib.util
    import sys
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# A FIXTURE ONLY, not the official wording: French labels that differ between the two forms.
GAD7_FR = ["Jamais", "Plusieurs jours", "Plus de la moitié des jours", "Presque tous les jours"]
PHQ9_FR = ["Jamais", "Plusieurs jours", "Plus de sept jours", "Presque tous les jours"]
EN = ["Not at all", "Several days", "More than half the days", "Nearly every day"]


def _official(**changes):
    data = {
        "attribution": "Developed by Drs. Robert L. Spitzer, Janet B.W. Williams, Kurt Kroenke and colleagues.",
        "sources": {"en": "fixture", "fr": "fixture"},
        "stem_gad7": {"en": "Over the last 2 weeks (GAD)?", "fr": "Au cours des 2 dernières semaines (GAD fixture) ?"},
        "stem_phq9": {"en": "Over the last 2 weeks (PHQ)?", "fr": "Au cours des 2 dernières semaines (PHQ fixture) ?"},
        "items": {k: {"en": f"{k} en", "fr": f"{k} fr fixture"}
                  for k in ("gad7_1", "gad7_2", "phq9_1", "phq9_2", "phq9_9")},
        "options_gad7": {"en": EN, "fr": GAD7_FR},
        "options_phq9": {"en": EN, "fr": PHQ9_FR},
    }
    data.update(changes)
    return data


@pytest.fixture
def french_fixture(tmp_path, monkeypatch):
    from cura.triage import phq
    build = _load_script("build_phq_wording")
    src, out = tmp_path / "official.json", tmp_path / "phq4_item9.json"
    src.write_text(json.dumps(_official(), ensure_ascii=False), encoding="utf-8")
    assert build.main([str(src), "--out", str(out)]) == 0
    monkeypatch.setattr(phq, "SCREEN_PATH", out)
    phq.load_wording.cache_clear(); phq._word_options.cache_clear()
    yield phq
    phq.load_wording.cache_clear(); phq._word_options.cache_clear()


def test_f3_gad7_items_use_gad7_labels_and_phq9_items_use_phq9_labels(french_fixture):
    phq = french_fixture
    w = phq.load_wording()
    assert "Plus de la moitié des jours" in w.prompt(1, "fr") and "Plus de sept jours" not in w.prompt(1, "fr")
    assert "GAD fixture" in w.prompt(2, "fr")
    for n in (3, 4, 5):
        assert "Plus de sept jours" in w.prompt(n, "fr") and "Plus de la moitié" not in w.prompt(n, "fr")
        assert "PHQ fixture" in w.prompt(n, "fr")
    assert w.placeholders() == ["es", "zh"]        # not in the official file: still marked


def test_f3_both_answer_sets_parse_as_words(french_fixture):
    phq = french_fixture
    for item in (1, 3):
        assert phq.parse_word(item, "Plus de sept jours") == 3
        assert phq.parse_word(item, "plus de la moitie des jours") == 3     # accents folded
        assert phq.parse_word(item, "Presque tous les jours.") == 4


def test_f3_mood_1_and_mood_3_reach_a_french_mother_with_their_own_labels(demo, french_fixture):
    mid = scenarios.CAMILLE
    checkin = demo.execute("SELECT * FROM checkins WHERE mother_id = ? AND status = 'active'", (mid,)).fetchone()
    assert checkin is not None
    _send(demo, mid, "0")                                      # no danger signs: the mood screen starts
    first = messages(demo, mid)[-1]
    assert first["template_key"] == "mood_item" and "Plus de la moitié des jours" in first["body"]
    _send(demo, mid, "1", "1")                                  # items 1 and 2
    third = messages(demo, mid)[-1]
    assert third["body"].startswith("3/5") and "Plus de sept jours" in third["body"]
    _send(demo, mid, "Plus de sept jours")                     # PHQ-9 label, read as option 3
    row = demo.execute("SELECT option FROM screen_answers WHERE item = 3 ORDER BY id DESC").fetchone()
    assert row["option"] == 3


@pytest.mark.parametrize("change, problem", [
    ({"stem_phq9": {"en": "Over the last 2 weeks?", "fr": "[CHECK] Au cours des"}}, "[CHECK]"),
    ({"options_gad7": {"en": EN, "fr": ["Jamais", "", "x", "y"]}}, "empty"),
    ({"stem_gad7": {"en": "Over the last 2 weeks?"}}, "stem_gad7 has no fr"),
    ({"options_phq9": {"en": EN, "fr": PHQ9_FR[:3]}}, "exactly 4"),
])
def test_f3_build_script_fails_loudly_and_writes_nothing(tmp_path, capsys, change, problem):
    build = _load_script("build_phq_wording")
    src, out = tmp_path / "official.json", tmp_path / "out.json"
    src.write_text(json.dumps(_official(**change), ensure_ascii=False), encoding="utf-8")
    assert build.main([str(src), "--out", str(out)]) == 1
    assert not out.exists()
    err = capsys.readouterr().err
    assert "FAILED" in err and problem in err


def test_f3_the_shipped_file_has_both_sets():
    from cura.triage import phq
    data = phq.load_wording().data
    assert all(name in data for name in phq.WORDING_FIELDS) and "stem" not in data and "options" not in data


# --- F4: "please stop texting me" works with real models ----------------------------------------------

@pytest.mark.parametrize("text", ["please stop texting me", "dejen de enviarme mensajes"])
def test_f4_a_stop_request_gets_stop_confirm_with_the_offline_stand_in(demo, text):
    mid = scenarios.SARAH
    _send(demo, mid, text, classifier=OfflineClassifier())
    assert _keys(demo, mid)[-1] == "stop_confirm"


def test_f4_a_yellow_review_model_still_confirms_but_a_safety_action_never_does(demo):
    mid = scenarios.SARAH
    _send(demo, mid, "please stop texting me", classifier=Fake("yellow", ["other"], 0.6))
    assert _keys(demo, mid)[-1] == "stop_confirm"
    # Round 5 (item 5): Granite's safety_at_home alone on a stop request no longer blocks the STOP text.
    other = scenarios.LUCIA
    _send(demo, other, "please stop texting me", classifier=Fake("yellow", ["self_harm"], 0.9))
    assert "stop_confirm" not in _keys(demo, other)


def test_f4_cant_stop_bleeding_is_still_an_emergency(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "I can't stop bleeding", classifier=OfflineClassifier())
    keys = _keys(demo, mid)
    assert "emergency_neutral" in keys and "stop_confirm" not in keys     # round 3 (G4): neutral first


# --- F5: baby emergencies are about the baby -----------------------------------------------------------

def test_f5_system_prompt_keeps_baby_emergency_for_the_baby():
    from cura.triage.models import SYSTEM_PROMPT
    # Round 7: arrest-type signs only (blue or grey, limp or floppy, a seizure).
    assert ("baby_emergency is only about the baby (not breathing, blue or grey, limp or floppy, unresponsive, "
            "a seizure). The mother fainting or feeling faint is a danger sign for the mother, not baby_emergency."
            ) in SYSTEM_PROMPT


def test_f5_a_model_that_says_baby_emergency_for_her_fainting_still_sends_her_emergency_first(demo):
    mid = _at_danger_signs(demo)
    spy = Fake("red", ["baby_emergency"], 0.9, ["fainted"])
    spy.conn, spy.mother_id = demo, mid
    _send(demo, mid, "I fainted this morning", classifier=spy)
    assert spy.outbound_when_called[-1] == "emergency_neutral"   # hers, before the model answered
    keys = _keys(demo, mid)
    safety = [k for k in keys if k.split("_neutral")[0] in ("emergency", "baby_emergency", "crisis")]
    assert safety[0] == "emergency_neutral" and safety.count("emergency_neutral") == 1


# --- F6: model output is cleaned before validation ----------------------------------------------------

def _validate(**data):
    from cura.triage.models import validate_output
    data.setdefault("confidence", 0.9)
    return validate_output(json.dumps(data), "I am bleeding a lot")


def test_f6_a_capitalised_tier_is_accepted():
    assert _validate(tier="Red", needs=["Bleeding"]).tier == "red"
    assert _validate(tier=" YELLOW ", needs=[]).tier == "yellow"


def test_f6_unknown_needs_are_dropped_and_green_becomes_yellow():
    out = _validate(tier="green", needs=["suicide"])
    assert (out.tier, out.needs) == ("yellow", [])
    out = _validate(tier="red", needs=["bleeding", "haemorrhage", 7])
    assert (out.tier, out.needs) == ("red", ["bleeding"])
    assert _validate(tier="green", needs=[]).tier == "green"        # nothing dropped: stays green


def test_f6_other_problems_still_fail():
    with pytest.raises(Exception):
        _validate(tier="orange")
    with pytest.raises(Exception):
        _validate(tier="red", confidence=3)


def test_f6_a_capitalised_verdict_reaches_triage(demo):
    from cura.triage.models import validate_output

    class Raw:
        model_name = "fake-granite-for-tests"

        def classify(self, reply, question, language):
            out = validate_output(json.dumps({"tier": "Red", "needs": ["bleeding", "hemorrhage"], "confidence": 0.9,
                                              "evidence": ["much heavier"]}), reply)
            return ClassifierResult(out, self.model_name)

    mid = _at_danger_signs(demo)
    _send(demo, mid, "the blood is much heavier since yesterday", classifier=Raw())
    assert "emergency" in _keys(demo, mid)


# --- F7: quoted evidence must be real -----------------------------------------------------------------

def test_f7_short_quotes_do_not_count():
    from cura.triage.models import quoted_in
    reply = "the blood is much heavier since yesterday"
    assert not quoted_in("e", reply) and not quoted_in("is", reply) and not quoted_in(" e e ", reply)
    assert quoted_in("the", reply) and quoted_in("much heavier", reply)
    assert quoted_in("血多", "血多了") and not quoted_in("血", "血多了")      # 2 characters for Chinese


def test_f7_a_one_letter_quote_never_unlocks_the_emergency_message(demo):
    from cura.triage.models import validate_output

    class OneLetter:
        model_name = "fake-granite-for-tests"

        def classify(self, reply, question, language):
            out = validate_output(json.dumps({"tier": "red", "needs": ["bleeding"], "confidence": 0.95,
                                              "evidence": ["e"]}), reply)
            return ClassifierResult(out, self.model_name)

    mid = _at_danger_signs(demo)
    _send(demo, mid, "the blood is much heavier since yesterday", classifier=OneLetter())   # no rule hit
    keys = _keys(demo, mid)
    assert "emergency" not in keys and "nurse_will_call" in keys
    row = demo.execute("SELECT safety_action FROM triage_results ORDER BY id DESC").fetchone()
    assert row["safety_action"] == "nurse_will_call"


# --- F8: phrase false alarms -----------------------------------------------------------------------------

@pytest.mark.parametrize("text, actions", [
    ("Je ne respire pas bien", ["emergency"]),              # her own breathing, not the baby's
    ("Mon bébé ne respire pas", ["baby_emergency"]),
    ("Il ne respire plus", ["baby_emergency"]),
    ("Mi esposo no despierta", []),
    ("Mi bebé no despierta", ["baby_emergency"]),
    ("It just hit me how tired I am", []),
    ("It hits me sometimes how lucky we are", []),
    ("He hit me last night", ["nurse_call"]),
    ("My husband hits me when the baby cries", ["nurse_call"]),
    ("My partner hit me", ["nurse_call"]),
])
def test_f8_phrases_name_who_they_are_about(text, actions):
    from cura.triage.rules import apply_rules
    assert apply_rules(text).actions == actions


def test_f8_it_just_hit_me_opens_no_safety_item(demo):
    mid = scenarios.SARAH
    _send(demo, mid, "It just hit me how tired I am", classifier=Fake("green"))
    item = queue.open_item(demo, mid)
    assert item is None or ("safety" not in item["reason"].lower() and item["tier"] != "red")
    assert "neutral_call" not in _keys(demo, mid)


def test_f8_hero_texts_are_still_ai_only():
    from cura.triage.rules import apply_rules
    assert apply_rules(scenarios.LUCIA_TEXT).hits == []
    assert apply_rules(scenarios.CAMILLE_TEXT).hits == []


# --- F9: keep the model warm -----------------------------------------------------------------------------

@pytest.mark.parametrize("status_first", [200, 400])
def test_f9_every_chat_call_asks_ollama_to_keep_the_model_loaded(monkeypatch, status_first):
    from cura import ollama
    sent = []

    class Resp:
        def __init__(self, status):
            self.status_code = status

        def json(self):
            return {"message": {"content": "{}"}}

    def fake_post(url, json=None, timeout=None):
        sent.append(dict(json))
        return Resp(status_first if len(sent) == 1 else 200)

    monkeypatch.setattr("cura.ollama.requests.post", fake_post)
    ollama.chat("granite4.1:8b", "system", "user", format={"type": "object"})
    assert sent and all(p["keep_alive"] == "30m" for p in sent)      # the json-mode retry too


# --- F10: "say your language" in Spanish and Chinese emergencies ---------------------------------------

@pytest.mark.parametrize("key", ["emergency", "emergency_neutral"])
@pytest.mark.parametrize("lang, line", [("es", "Diga su idioma para tener un intérprete."),
                                        ("zh", "请说出您的语言以获得翻译。")])
def test_f10_spanish_and_chinese_emergencies_say_how_to_get_an_interpreter(key, lang, line):
    from cura import templates
    text = render(key, lang)
    assert line in text and "911" in text
    assert templates.sms_segments(text) <= 4                    # the safety limit


# --- F11: honest evidence in the catch-rate report ------------------------------------------------------

HEADER = "id,language,expected_tier,expected_action,category,author,how_written,reply\n"


def _testset(tmp_path, extra=None):
    d = tmp_path / "testset"
    d.mkdir()
    (d / "replies_labelled.csv").write_text(
        HEADER
        + "t1,en,red,emergency,bleeding,audit,written alongside the phrase lists,I can't stop bleeding\n"
        + "t2,en,green,none,ok,audit,written alongside the phrase lists,All good thanks\n"
        + "t3,ar,red,crisis,self_harm,audit,romanized,bdi mout\n", encoding="utf-8")
    if extra is not None:
        (d / "replies_labelled_elyshia.csv").write_text(HEADER + extra, encoding="utf-8")
    return d


def test_f11_loads_the_main_file_and_every_extra_file(tmp_path):
    cr = _load_script("catch_rate")
    d = _testset(tmp_path, "ely-en-001,en,red,crisis,self_harm,elyshia,paraphrase by a nurse,I don't want to be here\n")
    rows = cr.load_rows(d)
    assert [r["id"] for r in rows] == ["t1", "t2", "t3", "ely-en-001"]
    assert rows[-1]["_file"] == "replies_labelled_elyshia.csv" and rows[-1]["author"] == "elyshia"


@pytest.mark.parametrize("extra, problem", [
    ("t1,en,red,emergency,x,elyshia,y,repeated id\n", "repeated id"),
    ("e1,en,orange,none,x,elyshia,y,bad tier\n", "expected_tier"),
    ("e1,en,red,call_911,x,elyshia,y,bad action\n", "expected_action"),
])
def test_f11_a_bad_extra_file_fails_loudly(tmp_path, capsys, extra, problem):
    cr = _load_script("catch_rate")
    d = _testset(tmp_path, extra)
    assert cr.main(["--testset-dir", str(d), "--evidence-dir", str(tmp_path / "ev")]) == 2
    assert problem in capsys.readouterr().err
    assert not (tmp_path / "ev").exists()


def test_f11_report_has_how_written_a_separate_non_enrolment_line_ai_value_and_a_dated_file(tmp_path, capsys):
    from datetime import datetime
    cr = _load_script("catch_rate")
    d = _testset(tmp_path, "ely-en-001,en,red,crisis,self_harm,elyshia,paraphrase by a nurse,I don't want to be here\n")
    code = cr.main(["--testset-dir", str(d), "--evidence-dir", str(tmp_path / "ev")])
    out = capsys.readouterr().out
    assert "By how the rows were written" in out and "paraphrase by a nurse" in out
    lines = out.splitlines()
    all_line = next(l for l in lines if l.startswith("All (en, fr, es, zh)"))
    assert all_line.split()[5] == "3"                                 # 3 enrolment rows, the Arabic one apart
    assert any(l.startswith("Not enrolment languages") for l in lines)
    assert any(l.startswith("  ar (phrase lists only)") for l in lines)
    ai = next(l for l in lines if l.startswith("AI-added value: rows the rules miss: "))
    assert ai == "AI-added value: rows the rules miss: 1; caught by the model: 0 (offline stand-in, not AI)"
    files = list((tmp_path / "ev").glob("catch_rate_*.txt"))
    assert [f.name for f in files] == [f"catch_rate_{datetime.now():%Y-%m-%d}_offline-stand-in.txt"]
    saved = files[0].read_text(encoding="utf-8")
    assert "By how the rows were written" in saved and f"exit {code}" in saved


def test_f11_model_tag_in_the_file_name():
    cr = _load_script("catch_rate")

    class S:
        ai_mode = "ollama"

    class C:
        model_name = "ollama:granite4.1:8b"

    assert cr._model_tag(S, C) == "granite4.1-8b"


# --- F12: STOP variants ----------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["STOP 🙏", "Stop?", "stop!!!", "END", "Cancel.", "QUIT", "unsubscribe",
                                  "ARRÊTEZ", "Arrêt", "arretez", "退订短信", "STOP 👍🏽", "❤️ stop ❤️", "ਬੰਦ ਕਰੋ"])
def test_f12_stop_variants_stop(text):
    assert gateway.is_stop(text)


@pytest.mark.parametrize("text", ["stop bleeding?", "I can't stop", "please stop texting me", "no", "?", "🙏",
                                  "the end of the bleeding", "停止呼吸"])
def test_f12_other_messages_are_not_stop(text):
    assert not gateway.is_stop(text)


def test_f12_stop_with_an_emoji_stops_her_messages(demo):
    mid = scenarios.SARAH
    _send(demo, mid, "STOP 🙏")
    assert demo.execute("SELECT status FROM mothers WHERE id = ?", (mid,)).fetchone()["status"] == "stopped"
    assert _keys(demo, mid)[-1] == "stopped"


# --- F13: small fixes ------------------------------------------------------------------------------------

def test_f13_a_later_more_severe_result_at_the_same_tier_is_listed_too(demo):
    mid = scenarios.SARAH
    _send(demo, mid, "0", "3", "3")                        # GAD-2 = 4: red
    first = queue.open_item(demo, mid)
    assert first["tier"] == "red" and "GAD-2 = 4" in first["reason"] and "PHQ-2" not in first["reason"]
    _send(demo, mid, "4", "4")                              # PHQ-2 = 6, still red
    reason = queue.open_item(demo, mid)["reason"]
    assert "PHQ-2 = 6" in reason and "GAD-2 = 4" in reason
    assert reason.count("Mood screen") == 1                 # the newer scores replace the older line
    assert "queue_reason_updated" in [e["action"] for e in __import__("cura.audit").audit.entries(demo, mid)]


def test_f13_merge_lists_the_most_serious_first_and_drops_repeats():
    assert queue.merge_reasons("Danger sign reported (emergency message sent)",
                               "Self-harm or harm-to-baby concern (9-8-8 sent)") == (
        "Self-harm or harm-to-baby concern (9-8-8 sent); Danger sign reported (emergency message sent)")
    assert queue.merge_reasons("Self-harm or harm-to-baby concern (9-8-8 sent)", "Mood screen: PHQ-2 = 6; mood") == (
        "Self-harm or harm-to-baby concern (9-8-8 sent); Mood screen: PHQ-2 = 6; mood")
    same = "Danger sign reported (emergency message sent)"
    assert queue.merge_reasons(same, same) == same
    assert queue.merge_reasons("Reply needs a nurse to read it", "mood") == "mood"


@pytest.mark.parametrize("total, tier", [(12, "yellow"), (13, "red"), (20, "red")])
def test_f13_a_phone_epds_total_at_the_red_threshold_raises_the_item(demo, total, tier):
    mid = scenarios.SARAH
    _send(demo, mid, "0", "1", "1", "2", "2")                # PHQ-2 = 2: yellow
    item = queue.open_item(demo, mid)
    assert item["tier"] == "yellow"
    queue.record_epds_result(demo, "N-01", item["id"], total, q10_positive=False)
    item = queue.open_item(demo, mid)
    assert item["tier"] == tier
    if tier == "red":
        assert item["reason"] == f"EPDS by phone: total {total} (red at 13); Mood screen: PHQ-2 = 2; mood"   # G7 keeps both


def test_f13_epds_on_a_red_item_adds_to_the_reason(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "1")                                   # danger sign: red
    item = queue.open_item(demo, mid)
    queue.record_epds_result(demo, "N-01", item["id"], 15, q10_positive=True)
    reason = queue.open_item(demo, mid)["reason"]
    assert reason.startswith("Danger sign reported") and "EPDS by phone: question 10 positive, total 15" in reason


def test_f13_translation_is_labelled_with_the_model_that_made_it(demo, capsys):
    from cura import demo as demo_cli, summary
    from cura.triage.models import translation_label
    assert translation_label("ollama:granite4.1:8b") == "Machine translation (granite4.1:8b)"
    assert translation_label(None) == "Machine translation"
    model = Fake("yellow", ["mood"], 0.9)
    model.out.translation_en = "I keep crying"
    _send(demo, scenarios.MEI, "我一直哭", classifier=model)
    demo_cli._print_queue(demo)
    out = capsys.readouterr().out
    assert "Machine translation (fake-granite-for-tests): I keep crying" in out and "(Granite)" not in out
    note = summary.precall_summary(demo, scenarios.MEI, use_model=False)["note"]
    assert 'Machine translation (fake-granite-for-tests): "I keep crying"' in note


def test_f13_demo_run_shows_the_template_summary_even_with_granite(tmp_path, monkeypatch, capsys):
    from cura import demo as demo_cli, summary
    monkeypatch.setenv("CURA_DB_PATH", str(tmp_path / "demo.db"))
    calls = []
    real = summary.precall_summary

    def spy(conn, mother_id, actor="system", use_model=True):
        calls.append(use_model)
        return real(conn, mother_id, actor, use_model)

    monkeypatch.setattr(summary, "precall_summary", spy)
    assert demo_cli.main(["run"]) == 0
    out = capsys.readouterr().out
    assert calls == [False]
    assert "Pre-call summary for" in out and "(template from the database, not AI-written)" in out


def test_f13_a_template_summary_never_calls_the_model(demo, monkeypatch):
    from cura import ollama, summary
    monkeypatch.setenv("CURA_AI_MODE", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "granite4.1:8b")
    monkeypatch.setattr(ollama, "chat", lambda *a, **k: (_ for _ in ()).throw(AssertionError("model called")))
    assert summary.precall_summary(demo, scenarios.MEI, use_model=False)["source"] == "template"


def test_f13_docs_drift_is_fixed():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "within seconds" not in readme
    assert "rule-caught messages get their safety reply immediately" in readme
    assert "5–15 s" not in readme                                    # round 4: the measured warm timing instead
    assert "Granite reads free text in a measured 4.3 s to 14.7 s: the median of 10 warm" in readme
    assert "`ibm/granite4:3b` may work, but it is untested" in readme
    assert "IBM Cloud Databases" not in (root / "cura" / "schema.sql").read_text(encoding="utf-8")
    pipeline = (root / "docs" / "pipeline.md").read_text(encoding="utf-8")
    assert "To finish this check-in, please reply with a number from the list." in pipeline
    assert "your nurse can read your message" not in pipeline
