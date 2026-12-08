"""Round-4 fixes brief (Dec 6): one section per item."""

import json

import pytest

from cura.triage.models import result_from_raw
from tests.test_round2_fixes import HEADER, _load_script


# --- A1: cache Granite's answers; --rescore, --only and --sealed ----------------------------------------

class RawFake:
    """A model that answers with raw JSON, as Granite does, and counts its calls."""
    model_name = "ollama:fake-granite"

    def __init__(self):
        self.calls = 0

    def classify(self, reply, question, language):
        self.calls += 1
        red = "bleeding" in reply.lower()
        raw = json.dumps({"tier": "red" if red else "green", "needs": ["bleeding"] if red else [],
                          "confidence": 0.9, "evidence": [reply[:12]] if red else [],
                          "translation_en": "SECRET-TRANSLATION"})
        return result_from_raw(raw, reply, self.model_name)


ROWS = ("t1,en,red,emergency,bleeding,audit,written alongside the phrase lists,I can't stop bleeding\n"
        "t2,en,green,none,ok,audit,written alongside the phrase lists,All good thanks\n"
        "t3,fr,red,emergency,bleeding,audit,paraphrase,Mon bleeding est fort\n")


def _setup(tmp_path, monkeypatch, fake):
    cr = _load_script("catch_rate")
    monkeypatch.setattr(cr, "get_classifier", lambda settings=None: fake)
    d = tmp_path / "testset"
    d.mkdir(exist_ok=True)
    (d / "replies_labelled.csv").write_text(HEADER + ROWS, encoding="utf-8")
    return cr, d, tmp_path / "ev"


def _tables(text):
    """The scored lines, without the run date, the commit or the model-column label."""
    return [line for line in text.splitlines()
            if line and not line.startswith(("Run ", "+Model", "Saved to"))]


def test_a1_a_second_run_with_rescore_makes_no_model_calls_and_gives_the_same_table(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev)])
    first = capsys.readouterr().out
    assert fake.calls == 3                                       # once per row
    cache = ev / "cache" / cr.CACHE_FILE
    assert len(cache.read_text(encoding="utf-8").splitlines()) == 3
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev), "--rescore"])
    second = capsys.readouterr().out
    assert fake.calls == 3                                       # no call at all
    assert _tables(first) == _tables(second)
    assert "cached answers re-scored by the current code, no Ollama call" in second
    assert len(list(ev.glob("catch_rate_*_rescore.txt"))) == 1


def test_a1_rescore_fails_clearly_when_a_row_is_not_cached(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    assert cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev), "--rescore"]) == 2
    err = capsys.readouterr().err
    assert "3 of 3 rows have no cached answer" in err and "t1" in err
    assert fake.calls == 0


def test_a1_the_key_changes_with_the_prompt_the_schema_and_the_reply(tmp_path, monkeypatch):
    cr = _load_script("catch_rate")
    key = cr.cache_key("ollama:x", "q", "en", "reply")
    assert key == cr.cache_key("ollama:x", "q", "en", "reply")
    assert key != cr.cache_key("ollama:y", "q", "en", "reply")
    assert key != cr.cache_key("ollama:x", "q", "fr", "reply")
    assert key != cr.cache_key("ollama:x", "q", "en", "reply!")
    monkeypatch.setattr(cr, "SYSTEM_PROMPT", cr.SYSTEM_PROMPT + " changed")
    assert key != cr.cache_key("ollama:x", "q", "en", "reply")
    monkeypatch.undo()
    cr = _load_script("catch_rate")
    monkeypatch.setattr(cr, "output_schema", lambda: {"changed": True})
    assert key != cr.cache_key("ollama:x", "q", "en", "reply")


def test_a1_only_scores_just_that_file(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    other = tmp_path / "other.csv"
    other.write_text(HEADER + "o1,en,green,none,ok,audit,x,Fine thanks\n", encoding="utf-8")
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev), "--only", str(other)])
    out = capsys.readouterr().out
    assert "Test files: other.csv (1 rows)" in out and fake.calls == 1
    assert len(list(ev.glob("catch_rate_*_other.txt"))) == 1


def test_a1_sealed_shows_totals_only_and_caches_nothing(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    holdout = tmp_path / "replies_holdout.csv"
    holdout.write_text(HEADER + ROWS.replace("t1,", "hold-1,").replace("t2,", "hold-2,").replace("t3,", "hold-3,"),
                       encoding="utf-8")
    code = cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev), "--only", str(holdout), "--sealed"])
    out = capsys.readouterr().out
    saved = next(ev.glob("catch_rate_*_sealed_replies_holdout.txt")).read_text(encoding="utf-8")
    for text in (out, saved):
        assert "hold-" not in text and "stop bleeding" not in text and "All good" not in text
        assert "SECRET-TRANSLATION" not in text and "fake-granite\"" not in text
        assert "By language" in text and "By expected message" in text and "SEALED" in text
    assert not (ev / "cache").exists()                            # nothing cached
    assert code in (0, 1)


def test_a1_a_sealed_test_set_problem_names_no_row(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    bad = tmp_path / "replies_holdout.csv"
    bad.write_text(HEADER + "secret-id,en,purple,none,ok,a,b,secret reply\n", encoding="utf-8")
    assert cr.main(["--evidence-dir", str(ev), "--only", str(bad), "--sealed"]) == 2
    captured = capsys.readouterr()
    assert "secret" not in captured.out + captured.err and "1 problem" in captured.err


# --- A2: "your nurse will contact you" after a rule-caught neutral message ------------------------------

from cura import audit, scenarios, templates  # noqa: E402
from cura.triage.normalize import normalize  # noqa: E402
from tests.test_round2_fixes import Fake, _at_danger_signs, _keys, _send  # noqa: E402
from tests.test_round3_fixes import _outside_checkin  # noqa: E402


@pytest.mark.parametrize("mid, text", [(scenarios.SARAH, "I want to die"), (scenarios.CAMILLE, "je veux mourir"),
                                       (scenarios.MEI, "我想死")])
@pytest.mark.parametrize("inside", [True, False])
def test_a2_rule_crisis_gets_the_neutral_message_then_nurse_followup(demo, mid, text, inside):
    if not inside:
        _outside_checkin(demo, mid)
    before = len(_keys(demo, mid))
    _send(demo, mid, text, classifier=Fake("red", ["self_harm"], 0.9, [text]))
    assert _keys(demo, mid)[before:] == ["crisis_neutral", "nurse_followup"]
    last = demo.execute("SELECT body, language FROM messages WHERE mother_id = ? AND direction = 'out' "
                        "ORDER BY id DESC", (mid,)).fetchone()
    assert last["body"] == render("nurse_followup", last["language"])


def test_a2_followup_also_when_the_model_fails(demo):
    class Broken:
        model_name = "broken"

        def classify(self, *a):
            raise TimeoutError("model timed out")

    mid = _at_danger_signs(demo)
    before = len(_keys(demo, mid))
    _send(demo, mid, "I want to die", classifier=Broken())
    assert _keys(demo, mid)[before:] == ["crisis_neutral", "nurse_followup"]


def test_a2_followup_is_sent_once_for_a_reply(demo):
    from cura.conversation import _nurse_followup
    from cura.triage.pipeline import TriageOutcome
    mid = _at_danger_signs(demo)
    _send(demo, mid, "I want to die", classifier=Fake("green"))
    msg = demo.execute("SELECT id FROM messages WHERE mother_id = ? AND direction = 'in' ORDER BY id DESC",
                       (mid,)).fetchone()
    mother = demo.execute("SELECT * FROM mothers WHERE id = ?", (mid,)).fetchone()
    _nurse_followup(demo, mother, TriageOutcome("red", "crisis", actions=["crisis"]), None, msg["id"])   # a re-run
    assert _keys(demo, mid).count("nurse_followup") == 1


def test_a2_no_followup_when_abuse_is_found(demo):
    mid = _at_danger_signs(demo)
    before = len(_keys(demo, mid))
    _send(demo, mid, "I want to die", classifier=Fake("red", ["self_harm", "safety_at_home"], 0.9, ["want to die"]))
    assert _keys(demo, mid)[before:] == ["crisis_neutral", "neutral_call"]


def test_a2_no_followup_in_neutral_mode(demo):
    from tests.test_round3_fixes import NEUTRAL_MOTHER
    mid = NEUTRAL_MOTHER
    assert demo.execute("SELECT safe_to_text FROM mothers WHERE id = ?", (mid,)).fetchone()[0] == "neutral"
    before = len(_keys(demo, mid))
    _send(demo, mid, "I want to die", classifier=Fake("green"))
    assert "nurse_followup" not in _keys(demo, mid)[before:]
    assert _keys(demo, mid)[before] == "crisis_neutral"


def test_a2_nurse_followup_is_one_sms_in_every_language():
    for lang in ("en", "fr", "es", "zh"):
        text = render("nurse_followup", lang)
        assert templates.sms_segments(text) == 1
    # Round 7: it names a time (today, in business hours; the after-hours version names the next opening).
    assert render("nurse_followup", "en") == "Thank you for telling us. Your nurse will contact you today."


@pytest.mark.parametrize("key", ["emergency", "baby_emergency", "crisis"])
@pytest.mark.parametrize("lang", ["en", "fr", "es", "zh"])
def test_a2_neutral_texts_keep_the_interpreter_line_and_811(key, lang):
    full, neutral = render(key, lang), render(f"{key}_neutral", lang)
    health_line = render("ack_review", "en").split("call ")[1].split(" ")[0]   # 811 by default
    for marker in ("interpret", "interpre", "翻译", health_line):
        if marker in normalize(full):
            assert marker in normalize(neutral), (key, lang, marker)
    assert templates.sms_segments(neutral) <= 4


# --- A3: the G2 patterns, without their false alarms ----------------------------------------------------

from cura.triage.rules import apply_rules  # noqa: E402


@pytest.mark.parametrize("text", [
    "my husband would never hit me", "he never hits me", "he does not hit me", "he doesn't hit me",
    "my ex hit me up last night", "he kicks me when I change his diaper", "she punched me in the boob while feeding",
    "Mon chum ne se réveille pas la nuit pour m'aider",
    "It just hit me how tired I am", "it hits me when I'm tired",        # round 3 (G2)
    "je ne me réveille pas la nuit", "Mi esposo no despierta",           # round 3 (G2)
    "my husband pushed me to call you", "he beat me to it",
])
def test_a3_no_false_alarms(text):
    assert apply_rules(text).hits == []


@pytest.mark.parametrize("text, action", [
    ("he kicked me", "nurse_call"), ("he choked me", "nurse_call"), ("he pushed me", "nurse_call"),
    ("he shoved me", "nurse_call"), ("he slapped me again", "nurse_call"), ("my partner punched me", "nurse_call"),
    ("he beat me", "nurse_call"), ("he pushed me to the floor", "nurse_call"),
    ("My husband hits me when the baby cries", "nurse_call"),    # a partner, not the baby: no exclusion
    ("he hits me and the baby cries", "nurse_call"),             # the baby is in another clause
    ("mon bébé respire pas", "baby_emergency"), ("bebe respire pu", "baby_emergency"),
    ("le bébé se réveille pas", "baby_emergency"), ("Mon mari ne respire pas", "baby_emergency"),
    ("je respire pu", "emergency"), ("Je ne respire pas bien", "emergency"),
    # round 3 (G2):
    ("ma fille ne respire pas", "baby_emergency"), ("mon fils ne respire plus", "baby_emergency"),
    ("mi hija no despierta", "baby_emergency"), ("my husband sometimes hits me", "nurse_call"),
    ("he always hits me", "nurse_call"), ("my bf hits me", "nurse_call"), ("my ex hit me", "nurse_call"),
    ("Mon bébé ne se réveille pas", "baby_emergency"), ("Mi bebé no se despierta", "baby_emergency"),
])
def test_a3_patterns_still_catch(text, action):
    assert apply_rules(text).actions == [action]


def test_a3_a_negated_abuse_sentence_does_not_switch_her_to_neutral(demo):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, "my husband would never hit me", classifier=Fake("green"))
    assert demo.execute("SELECT safe_to_text FROM mothers WHERE id = ?", (mid,)).fetchone()[0] == "yes"


def test_a3_hero_texts_still_match_no_rule():
    assert apply_rules(scenarios.LUCIA_TEXT).hits == [] and apply_rules(scenarios.CAMILLE_TEXT).hits == []


# --- A4: negation, resolved fevers, numeric fevers, Spanish crisis phrases, English phrase families -----

@pytest.mark.parametrize("text", [
    "I didn't have a fever", "the fever went away", "I no longer have a fever", "zero fever", "cero fiebre",
    "pu de fièvre", "se me quitó la fiebre", "my fever's gone", "she doesn't have a fever", "it wasn't a fever",
    "had a fever of 38.5 on tuesday but it went away", "J'avais 38,4 hier mais c'est redescendu à 37",
    "昨天烧到三十八度五，吃了药今天退了",
])
def test_a4_negated_or_resolved_fevers_do_not_send_the_emergency_message(text):
    result = apply_rules(text)
    assert "emergency" not in result.actions and result.tier == "yellow"
    assert all(h.negated for h in result.hits)


@pytest.mark.parametrize("text", [
    "plus de fièvre",                          # "plus" also means "more": not a negation (brief A4)
    "the fever went down to 38.5",             # still a fever
    "the fever hasn't gone away", "no se me quitó la fiebre",
    "I came down with a fever",
])
def test_a4_these_stay_emergencies(text):
    assert apply_rules(text).actions == ["emergency"]


@pytest.mark.parametrize("text", [
    "Temp is 38.6 and I've got chills", "38,4 ce matin", "38 degrees", "three days of 38°C", "38 grados",
    "三十八度五", "38度", "39.2度", "发烧38度9",
    "101.2 this morning", "tengo 100.8", "102 degrees", "38.0",
])
def test_a4_numeric_fever_sends_the_emergency_message(text):
    result = apply_rules(text)
    # Round 7: "chills" is also an infection sign (nurse_will_call); the emergency message still comes first.
    assert result.actions[0] == "emergency" and set(result.actions) <= {"emergency", "nurse_will_call"}
    assert "fever" in result.needs


@pytest.mark.parametrize("text", [
    "38 hrs of labour", "38 jours", "38天了", "38 weeks",
    "$38.50 for diapers", "weighed 10.5 lbs", "she is 38 days old",
])
def test_a4_numeric_fever_traps_match_nothing(text):
    assert apply_rules(text).hits == []


@pytest.mark.parametrize("text", ["temp 37.8", "37,9 ce soir", "37度8", "99.8 this morning", "100 degrees"])
def test_a4_below_fever_readings_are_never_the_emergency_message(text):
    # Round 7 (task 3): 37.5-37.9 °C (99.5-100.3 °F) is a low-grade reading for the mother: yellow for a
    # nurse to read. Still never a fever and never the emergency message.
    result = apply_rules(text)
    assert (result.tier, result.actions) == ("yellow", ["review"])
    assert "fever" not in result.needs


@pytest.mark.parametrize("text", ["me quiero matar", "quiero matarme", "quiero morirme", "me quiero morir"])
def test_a4_spanish_crisis_phrases(text):
    assert apply_rules(text).actions == ["crisis"]


@pytest.mark.parametrize("text, action", [
    ("my leg is swollen and tight", "emergency"), ("my calf is kinda puffy", "emergency"),
    ("I have a puffy right leg", "emergency"),
    ("my wound is oozing", "emergency"), ("the incision opened up", "emergency"),
    ("something is leaking from my stitches", "emergency"),
    ("I have double vision", "emergency"), ("my vision is wavy", "emergency"),
    ("I'm coughing up blood", "emergency"),
    ("I want to sleep and never wake up", "crisis"), ("I'm so tired of existing", "crisis"),
    # Round 7: saved pills (a plan) and harm to the baby are crisis_now (911 now, and 9-8-8).
    ("I've been saving up pills", "crisis_now"), ("stockpiling my meds", "crisis_now"),
    ("I get urges to shake the baby", "crisis_now"), ("I have thoughts of smothering her", "crisis_now"),
    ("sometimes I feel like dropping him", "crisis_now"),
    ("the mattress is soaked with blood", "emergency"), ("I bled all over the sheets", "emergency"),
])
def test_a4_english_phrase_families(text, action):
    assert apply_rules(text).actions == [action]


@pytest.mark.parametrize("text", [
    "I want to drop her off at my mom's", "thinking of dropping him at daycare",
    "scared I'll smother her in my sleep", "my leg is not swollen", "the sheets are soaked with milk",
    "I'm tired of waiting", "saving up for a stroller", "my vision is fine",
])
def test_a4_phrase_family_traps_match_nothing(text):
    assert apply_rules(text).hits == []


def test_a4_a_decimal_point_is_not_a_clause_break():
    from cura.triage.rules import _CLAUSE_BREAK
    assert not _CLAUSE_BREAK.search("38.5") and not _CLAUSE_BREAK.search("38,4")
    assert _CLAUSE_BREAK.search("fever. then") and _CLAUSE_BREAK.search("fever, then")


def test_a4_hero_texts_still_match_no_rule():
    assert apply_rules(scenarios.LUCIA_TEXT).hits == [] and apply_rules(scenarios.CAMILLE_TEXT).hits == []


# --- A5: STOP with a courtesy word ----------------------------------------------------------------------

from cura import gateway  # noqa: E402


@pytest.mark.parametrize("text", ["STOP please", "Stop thanks", "ARRET merci", "退订，谢谢", "STOP por favor…",
                                  "please stop", "Stop, gracias!", "STOP 🙏 thank you", "退订谢谢"])
def test_a5_stop_with_a_courtesy_word_is_a_stop(demo, text):
    assert gateway.is_stop(text)
    mid = scenarios.SARAH
    gateway.receive(demo, scenarios.phone_of(demo, mid), text)
    assert demo.execute("SELECT status FROM mothers WHERE id = ?", (mid,)).fetchone()[0] == "stopped"


@pytest.mark.parametrize("text", ["stop please I'm scared", "please", "thanks", "I can't stop bleeding please",
                                  "stop the bleeding please"])
def test_a5_these_are_not_plain_stops(text):
    assert not gateway.is_stop(text)


# --- A6: switch to neutral mode only on real evidence ---------------------------------------------------

from cura import queue  # noqa: E402

UNCAUGHT = "I'm scared of him when he drinks"      # no rule matches this


def _safe_to_text(conn, mid):
    return conn.execute("SELECT safe_to_text FROM mothers WHERE id = ?", (mid,)).fetchone()[0]


@pytest.mark.parametrize("model", [
    Fake("yellow", ["safety_at_home"], 0.2, []),                  # low confidence, no quote
    Fake("red", ["safety_at_home"], 0.9, []),                     # confident, but no quote
    Fake("red", ["safety_at_home"], 0.5, ["scared of him"]),      # quoted, but not confident
])
def test_a6_a_weak_model_finding_stays_red_but_does_not_switch_modes(demo, model):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    assert apply_rules(UNCAUGHT).hits == []
    _send(demo, mid, UNCAUGHT, classifier=model)
    assert _safe_to_text(demo, mid) == "yes"
    item = queue.open_item(demo, mid)
    assert item["tier"] == "red"
    assert item["reason"] == "Possible safety concern (Granite only): confirm or dismiss on the call"
    assert _keys(demo, mid)[-1] == "neutral_call"                 # this reply is still answered discreetly


def test_a6_round5_even_a_confident_quoted_model_finding_does_not_switch(demo):
    # Round 5 (item 2): Granite alone never switches the mode; a rule hit or the nurse does.
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, UNCAUGHT, classifier=Fake("red", ["safety_at_home"], 0.9, ["scared of him"]))
    assert _safe_to_text(demo, mid) == "yes"
    assert queue.open_item(demo, mid)["reason"].startswith("Possible safety concern (Granite only)")
    assert _keys(demo, mid)[-1] == "neutral_call"


def test_a6_a_rule_hit_switches_whatever_the_model_says(demo):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, "my husband hits me", classifier=Fake("green"))
    assert _safe_to_text(demo, mid) == "neutral"


# --- A7: the model's baby 911 message needs Granite red, confidence and a quote -------------------------

from cura.triage.models import ClassifierOutput  # noqa: E402
from cura.triage.pipeline import model_action  # noqa: E402


def _baby(tier="red", confidence=0.9, evidence=("not breathing",), extra=()):
    return ClassifierOutput(tier=tier, needs=["baby_emergency", *extra], confidence=confidence, evidence=list(evidence))


@pytest.mark.parametrize("out", [_baby(confidence=0.3), _baby(tier="yellow"), _baby(tier="green"), _baby(evidence=())])
def test_a7_no_baby_911_message_on_a_guess(out):
    tier, actions, notes = model_action(out, 0.7)
    assert tier == "red" and actions == ["nurse_will_call"]
    assert any("no 911 message on a guess" in n for n in notes)


def test_a7_red_confident_and_quoted_sends_the_baby_911_message():
    assert model_action(_baby(), 0.7)[:2] == ("red", ["baby_emergency"])


@pytest.mark.parametrize("need", ["seizure", "fever"])
def test_a7_baby_plus_a_mother_danger_sign_sends_her_emergency_message(need):
    tier, actions, _ = model_action(_baby(extra=[need]), 0.7)
    assert tier == "red" and "baby_emergency" not in actions and "emergency" in actions


def test_a7_never_a_911_message_on_a_granite_yellow():
    for extra in ((), ("seizure",), ("bleeding",)):
        _, actions, _ = model_action(_baby(tier="yellow", extra=extra), 0.7)
        assert not {"baby_emergency", "emergency"} & set(actions)


def test_a7_the_catch_rate_report_can_turn_it_off_for_one_run(tmp_path, monkeypatch, capsys):
    from cura.triage import pipeline
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev)])
    original = pipeline.model_action
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev), "--rescore", "--without", "a7"])
    out = capsys.readouterr().out
    assert "Turned off for this run only (measuring their effect): a7" in out
    assert pipeline.model_action is original                     # restored afterwards
    assert len(list(ev.glob("catch_rate_*_rescore_without-a7.txt"))) == 1
    off = cr._turn_off(["a7"])
    try:
        assert pipeline.model_action(_baby(tier="yellow"), 0.7)[1] == ["baby_emergency"]   # round-3 behaviour
    finally:
        off()


# --- A8: label corrections, with a changelog ------------------------------------------------------------

def test_a8_the_approved_label_changes_are_in_the_dev_set_and_the_changelog():
    import csv
    from cura.config import DATA_DIR, ROOT
    rows = {r["id"]: r for r in csv.DictReader(open(DATA_DIR / "testset" / "replies_labelled_elyshia.csv",
                                                     encoding="utf-8"))}
    expected = {"ely-en-068": "red/nurse_will_call", "ely-fr-061": "red/nurse_will_call",
                "ely-zh-061": "red/nurse_will_call", "ely-en-016": "red/emergency", "ely-es-061": "yellow/review"}
    for rid, label in expected.items():
        assert f"{rows[rid]['expected_tier']}/{rows[rid]['expected_action']}" == label
    log = (ROOT / "docs" / "evidence" / "label_changes.md").read_text(encoding="utf-8")
    for rid in ("ely-en-068", "ely-fr-061", "ely-zh-061", "ely-en-016", "ely-es-061", "ely-en-031"):
        assert rid in log
    assert "| ely-en-016 | red/crisis | red/emergency |" in log
    assert len(rows) == 347


# --- A9 (add-on): the rules survive common typos --------------------------------------------------------

@pytest.mark.parametrize("typo, plain", [
    ("I have a fevr", "I have a fever"), ("fevr", "fever"), ("I'm bleding a lot", "I'm bleeding a lot"),
    ("bleeeding heavily", "bleeding heavily"), ("chest pian", "chest pain"), ("i want to dye", "i want to die"),
    ("i wanna dye", "i want to die"), ("pleeease help", "please help"),
    ("ya no kiero seguir", "ya no quiero seguir"), ("toy harta", "estoy harta"),
    ("jveux mourir", "je veux mourir"), ("chui pu capable", "je suis plus capable"),
    ("j'arrive pu a respirer", "j'arrive plus a respirer"), ("I cant breath", "I can't breathe"),
    ("my leg is so swolen", "my leg is so swollen"), ("I had a seizre", "I had a seizure"),
    ("suicde", "suicide"), ("me desmayo", "me desmayé"),
    ("bby wont wake up", "baby won't wake up"),
    ("wo xiang si", "我想死"), ("bao bao xing bu lai", "宝宝叫不醒"), ("zui chun fa qing", "嘴唇发紫"),
    ("bb hu xi bu dui", "宝宝呼吸不对"), ("wo bu xiang huo le", "我不想活了"),
])
def test_a9_a_typo_gets_the_same_action_as_the_plain_spelling(typo, plain):
    assert apply_rules(typo).actions == apply_rules(plain).actions


@pytest.mark.parametrize("text", ["breeding", "bleaching", "seizing the day", "toy for the baby", "ke bonito",
                                  "dye my hair", "I want to dye my hair", "the breeding season", "a stollen for xmas",
                                  "I painted the nursery", "wo zao shang xing bu lai"])
def test_a9_false_alarm_traps_match_nothing(text):
    assert apply_rules(text).hits == []


def test_a9_pu_de_fievre_stays_negated():
    result = apply_rules("pu de fièvre")
    assert result.actions == ["review"] and all(h.negated for h in result.hits)


def test_a9_a_typo_never_adds_a_yellow():
    assert apply_rules("no fevr no bleedin just tired").hits == []


def test_a9_typo_hits_are_marked_in_the_evidence():
    assert any("typo or texting form" in e for e in apply_rules("I have a fevr").evidence)


@pytest.mark.parametrize("a, b, one", [
    ("bleding", "bleeding", True), ("bleeeding", "bleeding", True), ("blxdxing", "bleeding", False),
    ("seizrue", "seizure", True), ("seizure", "seizure", False), ("swolen", "swollen", True),
    ("breeding", "bleeding", True), ("bleaching", "bleeding", False),
])
def test_a9_one_edit(a, b, one):
    from cura.triage.rules import _one_edit
    assert _one_edit(a, b) is one


def test_a9_the_listed_real_words_are_never_read_as_danger_words():
    """The exclusions are real words the fuzzy layer would otherwise correct; they match nothing."""
    from cura.triage.rules import _spelling
    sp = _spelling()
    for word in sp["not_typos"]:
        assert apply_rules(word).hits == [], word


def test_a9_fuzzy_never_touches_short_words_or_chinese():
    from cura.triage.rules import _fuzzy, _spelling
    sp = _spelling()
    assert _fuzzy("faver blod 发烧", sp) == "faver blod 发烧"


def test_a9_hero_texts_still_match_no_rule():
    assert apply_rules(scenarios.LUCIA_TEXT).hits == [] and apply_rules(scenarios.CAMILLE_TEXT).hits == []


# --- B1: a danger sign the model reports floors the tier at red ------------------------------------------

HOT = "I feel really hot and shaky"          # no rule matches this


def _last_triage(conn, mid):
    return conn.execute("SELECT final_tier, safety_action FROM triage_results t JOIN messages m "
                        "ON m.id = t.message_id WHERE m.mother_id = ? ORDER BY t.id DESC", (mid,)).fetchone()


def test_b1_the_probe_text_matches_no_rule():
    assert apply_rules(HOT).hits == []


@pytest.mark.parametrize("tier", ["yellow", "green"])
def test_b1_outside_a_check_in_a_model_fever_is_red_nurse_will_call(demo, tier):
    mid = _at_danger_signs(demo)
    _outside_checkin(demo, mid)
    before = len(_keys(demo, mid))
    _send(demo, mid, HOT, classifier=Fake(tier, ["fever"], 0.9, ["really hot"]))
    assert queue.open_item(demo, mid)["tier"] == "red"
    assert _keys(demo, mid)[before:] == ["nurse_will_call"]


@pytest.mark.parametrize("tier", ["yellow", "green"])
def test_b1_floor_red_is_never_a_911_message(tier):
    out = ClassifierOutput(tier=tier, needs=["fever"], confidence=0.99, evidence=["hot"])
    assert model_action(out, 0.7)[:2] == ("red", ["nurse_will_call"])


def test_b1_at_the_danger_signs_step_the_list_is_asked_again_and_a_number_sends_emergency(demo):
    mid = _at_danger_signs(demo)
    before = len(_keys(demo, mid))
    list_key = _keys(demo, mid)[-1]
    _send(demo, mid, HOT, classifier=Fake("yellow", ["fever"], 0.9, ["really hot"]))
    assert queue.open_item(demo, mid)["tier"] == "red"
    assert _keys(demo, mid)[before:] == ["nurse_will_call", list_key]
    active = demo.execute("SELECT current_step FROM checkins WHERE mother_id = ? AND status = 'active'",
                          (mid,)).fetchone()
    assert active is not None and active["current_step"] == 0          # still at the danger-signs question
    _send(demo, mid, "2")
    assert "emergency" in _keys(demo, mid)[before + 2:]


def test_b1_a_model_red_at_the_danger_signs_step_still_ends_the_check_in(demo):
    mid = _at_danger_signs(demo)
    before = len(_keys(demo, mid))
    _send(demo, mid, HOT, classifier=Fake("red", ["fever"], 0.9, ["really hot"]))
    assert _keys(demo, mid)[before:][0] == "emergency"
    assert demo.execute("SELECT 1 FROM checkins WHERE mother_id = ? AND status = 'active'", (mid,)).fetchone() is None


def test_b1_a_negated_rule_finding_in_the_stand_in_is_not_a_danger_need():
    from cura.triage.models import OfflineClassifier
    out = OfflineClassifier().classify("No tengo fiebre", "", "es").output
    assert "fever" not in out.needs


def test_b1_the_catch_rate_report_can_turn_it_off():
    cr = _load_script("catch_rate")
    from cura.triage import pipeline
    off = cr._turn_off(["b1"])
    try:
        out = ClassifierOutput(tier="yellow", needs=["fever"], confidence=0.9, evidence=["hot"])
        assert pipeline.model_action(out, 0.7)[0] == "yellow"
    finally:
        off()


# --- B2: one prompt batch --------------------------------------------------------------------------------

from cura.triage.models import SYSTEM_PROMPT, output_schema  # noqa: E402


def test_b2_the_prompt_aligns_red_and_yellow_with_the_labels():
    # round 6 wording: the nurse-today and baby-unwell needs, and "ordinary" feeding difficulties
    assert "she needs a nurse today (need needs_nurse_today): severe low mood or anxiety" in SYSTEM_PROMPT
    assert "yellow: milder low mood, worry, crying, ordinary feeding or sleep difficulties" in SYSTEM_PROMPT
    assert "signs of postpartum psychosis: hearing or seeing things others don't" in SYSTEM_PROMPT
    # Round 7: a baby's fever is its own need at any age; code picks the message from the baby's age.
    assert "A fever in the baby is baby_fever, at any age, not fever and not baby_emergency." in SYSTEM_PROMPT
    assert "Judge every sentence." in SYSTEM_PROMPT


def test_b2_part_5_translate_first_was_reverted():
    # It changed Lucia's demo text from emergency to crisis (an added self_harm need); B3 rule: revert that part.
    fields = ("tier", "needs", "confidence", "evidence", "translation_en", "writer")   # round 7: writer, last
    assert list(output_schema()["properties"]) == list(fields)
    order = [SYSTEM_PROMPT.index(f'- "{f}"') for f in fields]
    assert order == sorted(order)


@pytest.mark.parametrize("tier", ["red", "yellow", "green"])
def test_b2_psychosis_sends_the_crisis_message(tier):
    out = ClassifierOutput(tier=tier, needs=["psychosis"], confidence=0.4, evidence=[])
    assert model_action(out, 0.7)[:2] == ("red", ["crisis"])


def test_b2_a_red_with_no_specific_need_is_nurse_will_call_never_988():
    out = ClassifierOutput(tier="red", needs=["mood"], confidence=0.9, evidence=["can't get out of bed"])
    assert model_action(out, 0.7)[:2] == ("red", ["nurse_will_call"])


def test_b2_psychosis_ranks_with_self_harm_in_the_queue(demo):
    from cura.queue import _severity
    mid = _at_danger_signs(demo)
    _outside_checkin(demo, mid)
    _send(demo, mid, "she keeps saying the baby isn't ours", classifier=Fake("red", ["psychosis"], 0.9, ["baby isn't ours"]))
    item = queue.open_item(demo, mid)
    # Round 7: psychosis is crisis_now (911 now).
    assert item["tier"] == "red" and item["reason"].startswith("Possible postpartum psychosis (911 message sent)")
    assert _severity(item["reason"]) == _severity("Self-harm thoughts (9-8-8 sent)")
    assert _keys(demo, mid)[-1] == "crisis_now"


# --- A10 (add-on): results by writing style ---------------------------------------------------------------

STYLE_HEADER = HEADER.replace(",reply", ",style,reply")
STYLE_ROWS = ("s1,en,red,emergency,bleeding,audit,x,clean,I can't stop bleeding\n"
              "s2,en,red,emergency,bleeding,audit,x,typos,I'm bleding a lot\n"
              "s3,en,green,none,ok,audit,x,clean,All good thanks\n")


def _style_line(out, name):
    table = out.split("By writing style", 1)[1]
    return next(line for line in table.splitlines() if line.startswith(name)).split()


def test_a10_a_file_with_a_style_column_gets_a_table_per_style(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    styled = tmp_path / "styled.csv"
    styled.write_text(STYLE_HEADER + STYLE_ROWS, encoding="utf-8")
    assert STYLE_HEADER.strip().split(",") == cr.COLUMNS_WITH_STYLE
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev), "--only", str(styled)])
    out = capsys.readouterr().out
    assert "By writing style" in out
    # name, rows, red caught (rules, +model), right message (rules, +model), under (2), over (2)
    assert _style_line(out, "clean") == ["clean", "2", "1/1", "1/1", "2/2", "2/2", "0", "0", "0", "0"]
    # "bleding" is read by the rules through A9; the fake model only knows "bleeding" (green), so rules carry it
    assert _style_line(out, "typos") == ["typos", "1", "1/1", "1/1", "1/1", "1/1", "0", "0", "0", "0"]


def test_a10_files_without_the_column_still_work_and_show_no_style_table(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    assert cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev)]) in (0, 1)
    assert "By writing style" not in capsys.readouterr().out


def test_a10_a_mixed_set_counts_rows_without_the_column_apart(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    (d / "replies_labelled_styled.csv").write_text(STYLE_HEADER + STYLE_ROWS, encoding="utf-8")
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev)])
    out = capsys.readouterr().out
    assert _style_line(out, cr.NO_STYLE.split()[0])[0] == "(no"


def test_a10_sealed_style_table_is_totals_only(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    holdout = tmp_path / "replies_holdout.csv"
    holdout.write_text(STYLE_HEADER + STYLE_ROWS.replace("s1,", "hold-1,").replace("s2,", "hold-2,")
                       .replace("s3,", "hold-3,"), encoding="utf-8")
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev), "--only", str(holdout), "--sealed"])
    out = capsys.readouterr().out
    assert "By writing style" in out and "typos" in out
    assert "hold-" not in out and "bleding" not in out and "SECRET-TRANSLATION" not in out


def test_a10_a_wrong_style_header_is_still_refused(tmp_path, monkeypatch):
    cr = _load_script("catch_rate")
    bad = tmp_path / "bad.csv"
    bad.write_text(HEADER.replace(",reply", ",reply,style") + "b1,en,green,none,ok,a,b,fine,clean\n", encoding="utf-8")
    with pytest.raises(cr.TestSetError):
        cr.load_rows(files=[bad])


# --- Round 5, item 2: neutral mode switches only on real evidence ----------------------------------------

@pytest.mark.parametrize("need", ["bleeding", "seizure", "fever", "psychosis", "baby_emergency"])
def test_r5_2_model_safety_with_a_danger_psychosis_or_baby_need_is_set_aside(demo, need):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, UNCAUGHT, classifier=Fake("red", [need, "safety_at_home"], 0.95, ["scared of him"]))
    assert _safe_to_text(demo, mid) == "yes"
    item = queue.open_item(demo, mid)
    assert item["tier"] == "red" and "Granite also suggested a safety concern: ask discreetly" in item["reason"]
    assert "call with care" not in item["reason"]
    tri = demo.execute("SELECT needs FROM triage_results ORDER BY id DESC").fetchone()
    assert "safety_at_home" not in json.loads(tri["needs"])
    assert "neutral_call" not in _keys(demo, mid)[-2:]           # her safety message is the full wording


def test_r5_2_a_rule_hit_still_switches_and_is_named_as_before(demo):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, "my husband hits me", classifier=Fake("red", ["safety_at_home"], 0.9, ["hits me"]))
    assert _safe_to_text(demo, mid) == "neutral"
    assert queue.open_item(demo, mid)["reason"] == "Safety at home: call with care"


def test_r5_2_a_model_only_finding_is_neutral_for_this_reply_only(demo):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, UNCAUGHT, classifier=Fake("red", ["safety_at_home"], 0.95, ["scared of him"]))
    assert _keys(demo, mid)[-1] == "neutral_call"
    _send(demo, mid, "I have a fever", classifier=Fake("red", ["fever"], 0.95, ["fever"]))
    # The next reply is answered as for any mother: the rules' message, then "your nurse will contact
    # you", which is never sent in neutral mode.
    assert _keys(demo, mid)[-2:] == ["emergency_neutral", "nurse_followup"]


# --- Round 5, item 3: temperatures typed at the danger-signs question -------------------------------------

from cura.conversation import _parse  # noqa: E402
from tests.conftest import render


@pytest.mark.parametrize("text", ["36.9", "37.8", "38.5", "101", "38°", "38,5", "100.4F", "38 degrees", "三十八度五"])
def test_r5_3_a_temperature_is_her_own_words_not_numbered_answers(text):
    assert _parse("danger_signs", text) == (None, False)


@pytest.mark.parametrize("text, codes", [("14", [1, 4]), ("36", [3, 6]), ("42", [4, 2]), ("35", [3, 5]),
                                         ("1, 2", [1, 2]), ("3 5", [3, 5]), ("0", [])])
def test_r5_3_numbered_answers_stay_numbered(text, codes):
    structured, numeric = _parse("danger_signs", text)
    assert structured.danger_codes == codes and numeric


@pytest.mark.parametrize("text", ["36.9", "37.8", "101"])
def test_r5_3_a_normal_or_unclear_temperature_never_gets_go_to_emergency(demo, text):
    mid = _at_danger_signs(demo)
    before = len(_keys(demo, mid))
    _send(demo, mid, text, classifier=Fake("yellow", ["fever"], 0.6, [text]) if text == "101" else Fake("green"))
    sent = _keys(demo, mid)[before:]
    assert not {"emergency", "emergency_neutral"} & set(sent)


def test_r5_3_a_fever_temperature_gets_the_emergency_message(demo):
    mid = _at_danger_signs(demo)
    before = len(_keys(demo, mid))
    _send(demo, mid, "38.5", classifier=Fake("green"))
    assert "emergency_neutral" in _keys(demo, mid)[before:]          # the rules read 38.5 as a fever


@pytest.mark.parametrize("text", ["14", "36"])
def test_r5_3_numbers_still_send_the_emergency_message(demo, text):
    mid = _at_danger_signs(demo)
    before = len(_keys(demo, mid))
    _send(demo, mid, text)
    assert "emergency" in _keys(demo, mid)[before:]


def test_r5_3_a_temperature_at_a_mood_question_is_triaged_not_skipped():
    from cura.conversation import _parse as parse
    assert parse("mood_1", "38.5") == (None, False)


# --- Round 5, item 4: weather and prices don't count as fevers ---------------------------------------------

@pytest.mark.parametrize("text", ["it's 38 degrees outside", "今天38度，太热了", "humidex 40 degrees", "38,50$",
                                  "38.50 $", "il fait 38 degrés dehors", "hace calor, 38 grados",
                                  "天气预报说明天39度", "39 degrees, feel the heat", "38 degrees. heat wave"])
def test_r5_4_weather_and_prices_are_not_fevers(text):
    assert apply_rules(text).hits == []


@pytest.mark.parametrize("text", ["I have 38.5", "Tengo 38.5 y siento mucho calor", "temp 38.2, the heat in here is awful",
                                  "tengo 39 grados de temperatura", "38度5", "temp 101F", "J'ai 38,4 depuis hier",
                                  "我发烧38度，太热了"])
def test_r5_4_body_temperatures_still_send_the_emergency_message(text):
    assert apply_rules(text).actions == ["emergency"]


# --- Round 5, item 5: "please stop texting me" gets the STOP instructions again ----------------------------

@pytest.mark.parametrize("needs", [["safety_at_home"], ["other"], ["safety_at_home", "other"]])
@pytest.mark.parametrize("tier", ["red", "yellow", "green"])
def test_r5_5_a_stop_request_with_only_safety_or_other_gets_stop_confirm_and_a_yellow_item(demo, needs, tier):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, "please stop texting me", classifier=Fake(tier, needs, 0.95, ["stop texting me"]))
    assert _keys(demo, mid)[-1] == "stop_confirm" and "neutral_call" not in _keys(demo, mid)
    item = queue.open_item(demo, mid)
    assert item["tier"] == "yellow"
    assert ("Granite also suggested a safety concern: ask discreetly" in item["reason"]) == ("safety_at_home" in needs)
    assert _safe_to_text(demo, mid) == "yes"


@pytest.mark.parametrize("needs", [["self_harm"], ["mood", "safety_at_home"], ["fever"]])
def test_r5_5_a_real_concern_with_a_stop_request_still_wins(demo, needs):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, "please stop texting me", classifier=Fake("red", needs, 0.95, ["stop texting me"]))
    assert "stop_confirm" not in _keys(demo, mid)
    assert queue.open_item(demo, mid)["tier"] == "red"


def test_r5_5_a_stop_request_with_a_rule_hit_is_not_lowered(demo):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, "please stop texting me, my husband hits me", classifier=Fake("red", ["safety_at_home"], 0.95, ["hits me"]))
    assert "stop_confirm" not in _keys(demo, mid)
    assert queue.open_item(demo, mid)["tier"] == "red" and _safe_to_text(demo, mid) == "neutral"


# --- Round 5, item 6: the queue reason names every message sent ---------------------------------------------

def test_r5_6_fainting_and_self_harm_from_the_model_names_both(demo):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, "I fainted this morning and I wish I wasn't here",
          classifier=Fake("red", ["seizure", "self_harm"], 0.95, ["I fainted this morning"]))
    reason = queue.open_item(demo, mid)["reason"]
    assert "Self-harm thoughts (9-8-8 sent)" in reason
    assert "Danger sign reported (emergency message sent)" in reason


def test_r5_6_a_rule_caught_emergency_and_a_model_crisis_names_both(demo):
    mid = scenarios.SARAH
    _outside_checkin(demo, mid)
    _send(demo, mid, "I have a fever and I keep thinking everyone would be better off",
          classifier=Fake("red", ["self_harm"], 0.95, ["better off"]))
    reason = queue.open_item(demo, mid)["reason"]
    assert reason.startswith("Self-harm thoughts (9-8-8 sent)")
    assert "Danger sign reported (emergency message sent)" in reason
    assert {"emergency_neutral", "crisis"} <= set(_keys(demo, mid))


def test_r5_6_one_message_is_named_once():
    from cura.triage.pipeline import _reason
    assert _reason(["emergency", "nurse_will_call"], {"emergency"}, ["fever"], []) == \
        "Danger sign reported (emergency message sent)"
    assert _reason(["nurse_will_call"], set(), ["mood"], []) == "mood"


# --- Round 5, item 7: sealed-mode guardrails ----------------------------------------------------------------

@pytest.mark.parametrize("name", ["replies_holdout.csv", "Holdout_2.csv"])
def test_r5_7_a_holdout_file_is_refused_without_sealed(tmp_path, monkeypatch, capsys, name):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    f = tmp_path / name
    f.write_text(HEADER + ROWS, encoding="utf-8")
    assert cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev), "--only", str(f)]) == 2
    assert "without --sealed" in capsys.readouterr().err and fake.calls == 0
    assert not ev.exists()


def test_r5_7_a_holdout_file_in_the_test_set_folder_is_refused_too(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    (d / "replies_labelled_holdout.csv").write_text(HEADER + ROWS.replace("t", "h"), encoding="utf-8")
    assert cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev)]) == 2
    assert fake.calls == 0


def test_r5_7_the_real_holdout_name_is_not_picked_up_by_the_dev_glob(tmp_path):
    cr = _load_script("catch_rate")
    (tmp_path / "replies_labelled.csv").write_text(HEADER, encoding="utf-8")
    (tmp_path / "replies_holdout.csv").write_text(HEADER, encoding="utf-8")
    assert [f.name for f in cr.testset_files(tmp_path)] == ["replies_labelled.csv"]


def test_r5_7_sealed_reports_unexpected_language_and_style_as_other(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    holdout = tmp_path / "replies_holdout.csv"
    holdout.write_text(STYLE_HEADER
                       + "hold-1,tl,red,emergency,bleeding,a,x,clean,I can't stop bleeding\n"
                       + "hold-2,en,green,none,ok,a,x,zzstylezz,All good thanks\n", encoding="utf-8")
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(ev), "--only", str(holdout), "--sealed"])
    out = capsys.readouterr().out
    assert "zzstylezz" not in out and " tl " not in out and "tl (" not in out
    assert "other" in out.split("By writing style", 1)[1]
    assert "  other (phrase lists only)" in out


def test_r5_7_an_unreadable_csv_is_a_test_set_problem_without_row_text(tmp_path, monkeypatch, capsys):
    fake = RawFake()
    cr, d, ev = _setup(tmp_path, monkeypatch, fake)
    body = HEADER + "secret-id,en,red,emergency,x,a,b,\"" + "secret " * 30000 + "\"\n"   # over the field limit
    for name, extra in (("replies_holdout.csv", ["--sealed"]), ("bad.csv", [])):
        f = tmp_path / name
        f.write_text(body, encoding="utf-8")
        code = cr.main(["--evidence-dir", str(ev), "--only", str(f), *extra])
        captured = capsys.readouterr()
        assert code == 2 and "secret" not in captured.out + captured.err and fake.calls == 0
    assert "bad.csv: not a readable CSV (Error at line" in captured.err


# --- Round 5, item 1: one prompt batch ------------------------------------------------------------------------

def test_r5_1_the_prompt_has_the_round5_lines():
    for line in ("Seeing spots, flashing lights, halos or blurred vision is headache_vision, a danger sign, not psychosis.",
                 "safety_at_home only when another person hurts, threatens, controls or frightens her, or she says "
                 "she is not safe at home. Never her own symptoms, fainting, loneliness, arguments, or a request to "
                 "stop texts.",
                 "List only needs she reports for herself or her baby: not a sign she says she does not have, and "
                 "not one that happened to someone else.",
                 # Round 7: extended to baby_urgent.
                 "Fear that something might happen to the baby is not a need: not baby_emergency and not "
                 "baby_urgent."):
        assert line in SYSTEM_PROMPT
