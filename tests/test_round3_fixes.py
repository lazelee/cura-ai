"""Round-3 fixes brief (Dec 6): one section per fix."""

import pytest

from cura import audit, clock, queue, scenarios, schedule
from tests.conftest import messages
from tests.test_round2_fixes import Fake, _at_danger_signs, _keys, _send


def _out_since(conn, mid, n):
    return _keys(conn, mid)[n:]


def _checkin(conn, mid, checkin_id):
    return conn.execute("SELECT * FROM checkins WHERE id = ?", (checkin_id,)).fetchone()


def _active(conn, mid):
    return conn.execute("SELECT * FROM checkins WHERE mother_id = ? AND status = 'active'", (mid,)).fetchone()


# --- G1: abuse found only by the model ends the check-in discreetly -------------------------------------

def _model_abuse():
    return Fake("yellow", ["safety_at_home"], 0.8, ["shoved me"])


@pytest.mark.parametrize("answers_first, step", [((), "danger_signs"), (("0", "1"), "mood_2")])
def test_g1_model_safety_at_home_ends_the_check_in_with_neutral_call(demo, answers_first, step):
    mid = scenarios.SARAH
    _send(demo, mid, *answers_first)
    checkin = _active(demo, mid)
    assert checkin is not None
    before = len(_keys(demo, mid))
    _send(demo, mid, "He shoved me again last night", classifier=_model_abuse())
    row = demo.execute("SELECT m.step_key, t.final_tier, t.safety_action FROM messages m JOIN triage_results t "
                       "ON t.message_id = m.id WHERE m.mother_id = ? ORDER BY m.id DESC", (mid,)).fetchone()
    assert (row["step_key"], row["final_tier"], row["safety_action"]) == (step, "red", "nurse_call")
    assert _out_since(demo, mid, before) == ["neutral_call"]          # no re-ask, no next question
    assert _checkin(demo, mid, checkin["id"])["status"] == "completed"
    clock.advance(demo, hours=30)
    schedule.tick(demo)
    assert _out_since(demo, mid, before) == ["neutral_call"]          # no reminder either
    item = queue.open_item(demo, mid)
    assert item["tier"] == "red" and "safety at home" in item["reason"].lower()


def test_g1_the_model_tier_itself_is_red():
    from cura.triage.pipeline import model_action
    from cura.triage.models import ClassifierOutput
    tier, actions, _ = model_action(ClassifierOutput(tier="green", needs=["safety_at_home"], confidence=0.5), 0.7)
    assert (tier, actions) == ("red", ["nurse_call"])


# --- G2: the phrases the round-2 narrowing dropped ------------------------------------------------------

@pytest.mark.parametrize("text, action", [
    ("ma fille ne respire pas", "baby_emergency"),
    ("mon fils ne respire plus", "baby_emergency"),
    ("mi hija no despierta", "baby_emergency"),
    ("my husband sometimes hits me", "nurse_call"),
    ("he always hits me", "nurse_call"),
    ("my bf hits me", "nurse_call"),
    ("my ex hit me", "nurse_call"),
    # still right after the change:
    ("Je ne respire pas bien", "emergency"),            # her own breathing
    ("Mon bébé ne se réveille pas", "baby_emergency"),
    ("Mi bebé no se despierta", "baby_emergency"),
    ("My husband hits me when the baby cries", "nurse_call"),
    ("he's hitting me", "nurse_call"),
])
def test_g2_dropped_phrases_are_back(text, action):
    from cura.triage.rules import apply_rules
    assert apply_rules(text).actions == [action]


@pytest.mark.parametrize("text", ["It just hit me how tired I am", "it hits me when I'm tired",
                                  "je ne me réveille pas la nuit", "Mi esposo no despierta"])
def test_g2_still_no_false_alarms(text):
    from cura.triage.rules import apply_rules
    assert apply_rules(text).hits == []


def test_g2_hero_texts_still_match_no_rule():
    from cura.triage.rules import apply_rules
    assert apply_rules(scenarios.LUCIA_TEXT).hits == [] and apply_rules(scenarios.CAMILLE_TEXT).hits == []


# --- G4: the neutral version first when rules fire before Granite ---------------------------------------

def _outside_checkin(conn, mid):
    conn.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (mid,))
    conn.execute("UPDATE messages SET step_key = NULL WHERE mother_id = ?", (mid,))


@pytest.mark.parametrize("inside", [True, False])
def test_g4_rule_crisis_then_model_abuse_is_crisis_neutral_then_neutral_call(demo, inside):
    mid = _at_danger_signs(demo)
    if not inside:
        _outside_checkin(demo, mid)
    before = len(_keys(demo, mid))
    spy = Fake("red", ["self_harm", "safety_at_home"], 0.9, ["want to die"])
    spy.conn, spy.mother_id = demo, mid
    _send(demo, mid, "I want to die", classifier=spy)
    assert spy.outbound_when_called[-1] == "crisis_neutral"         # out before the model answered
    assert _out_since(demo, mid, before) == ["crisis_neutral", "neutral_call"]
    assert "crisis" not in _keys(demo, mid)


@pytest.mark.parametrize("text, first", [("I want to die", "crisis_neutral"),
                                         ("I can't stop bleeding", "emergency_neutral"),
                                         ("my baby is not breathing", "baby_emergency_neutral")])
def test_g4_no_abuse_means_nothing_further_for_that_action(demo, text, first):
    mid = _at_danger_signs(demo)
    before = len(_keys(demo, mid))
    _send(demo, mid, text, classifier=Fake("green"))
    # The same action is not sent again; round 4 (A2) adds "your nurse will contact you".
    assert _out_since(demo, mid, before) == [first, "nurse_followup"]


def test_g4_the_neutral_texts_keep_the_911_and_988_instructions():
    from cura import templates
    for lang in ("en", "fr", "es", "zh"):
        assert "911" in templates.render("emergency_neutral", lang)
        assert "911" in templates.render("baby_emergency_neutral", lang)
        crisis = templates.render("crisis_neutral", lang)
        assert "9-8-8" in crisis and "911" in crisis
    for key in ("emergency_neutral", "baby_emergency_neutral", "crisis_neutral"):
        text = templates.render(key, "en").lower()
        assert "nurse" not in text and "baby" not in text


def test_g4_numbered_answers_still_get_the_full_message(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "1")                       # parsed by code, no model: nothing to wait for
    assert _keys(demo, mid)[-1] == "emergency"


# --- G5: discretion carries over to later messages ------------------------------------------------------

def _mother(conn, mid):
    return conn.execute("SELECT * FROM mothers WHERE id = ?", (mid,)).fetchone()


def _next_scheduled(conn, mid):
    return conn.execute("SELECT * FROM checkins WHERE mother_id = ? AND status = 'scheduled' AND kind != 'welcome' "
                        "ORDER BY due_at LIMIT 1", (mid,)).fetchone()


def test_g5_abuse_switches_her_to_neutral_and_later_messages_stay_neutral(demo):
    mid = _at_danger_signs(demo)
    assert _mother(demo, mid)["safe_to_text"] == "yes"
    _send(demo, mid, "My husband hits me")
    assert _mother(demo, mid)["safe_to_text"] == "neutral"
    entry = [e for e in audit.entries(demo, mid) if e["action"] == "switched_to_neutral"]
    assert len(entry) == 1 and "hits" not in entry[0]["details"]
    assert _keys(demo, mid)[-1] == "neutral_call"                   # this check-in closed discreetly
    _send(demo, mid, "I want to die")
    assert _keys(demo, mid)[-1] == "crisis_neutral"
    # A crisis only the model finds (no rule, no abuse in this message) is neutral too now.
    _send(demo, mid, "everyone would be better off", classifier=Fake("red", ["self_harm"], 0.9, ["better off"]))
    assert _keys(demo, mid)[-1] == "crisis_neutral" and "crisis" not in _keys(demo, mid)
    # Her next check-in is a neutral one.
    nxt = _next_scheduled(demo, mid)
    assert nxt["kind"] == "neutral"
    demo.execute("UPDATE checkins SET due_at = ? WHERE id = ?", (clock.iso(clock.now(demo)), nxt["id"]))
    schedule.tick(demo)
    assert messages(demo, mid)[-1]["template_key"] == "neutral_checkin"


def test_g5_a_model_only_abuse_finding_switches_too(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "He shoved me again last night", classifier=_model_abuse())
    assert _mother(demo, mid)["safe_to_text"] == "neutral"


def test_g5_a_nurse_can_switch_her_back_with_a_logged_reason(demo):
    mid = _at_danger_signs(demo)
    _send(demo, mid, "My husband hits me")
    with pytest.raises(ValueError):
        queue.set_safe_to_text(demo, "N-01", mid, "yes", "  ")
    with pytest.raises(ValueError):
        queue.set_safe_to_text(demo, "N-01", mid, "maybe", "x")
    queue.set_safe_to_text(demo, "N-01", mid, "yes", "Spoke with her by phone; she has her own phone now")
    assert _mother(demo, mid)["safe_to_text"] == "yes"
    action = demo.execute("SELECT * FROM nurse_actions WHERE mother_id = ? AND action = 'safe_to_text'",
                          (mid,)).fetchone()
    assert (action["nurse_id"], action["outcome"]) == ("N-01", "yes") and "own phone" in action["reason"]
    changed = [e for e in audit.entries(demo, mid) if e["action"] == "safe_to_text_changed"][-1]
    assert changed["actor"] == "N-01" and "phone" not in changed["details"]     # the reason stays out of the audit log
    assert _next_scheduled(demo, mid)["kind"] != "neutral"
    assert not queue.neutral_by_safety_finding(demo, mid)


def test_g5_a_registry_re_import_does_not_switch_her_back(demo):
    import csv
    from cura import registry
    mid = _at_danger_signs(demo)
    _send(demo, mid, "My husband hits me")
    rows = list(csv.DictReader(open(scenarios.REGISTRY, encoding="utf-8")))
    assert next(r for r in rows if r["registry_id"] == mid)["safe_to_text"] == "yes"
    registry.import_csv(demo, scenarios.REGISTRY, actor="N-01")
    assert _mother(demo, mid)["safe_to_text"] == "neutral"
    assert "import_kept_neutral" in [e["action"] for e in audit.entries(demo, mid)]
    # After a nurse switched her back, the registry decides again.
    queue.set_safe_to_text(demo, "N-01", mid, "yes", "reviewed with her")
    registry.import_csv(demo, scenarios.REGISTRY, actor="N-01")
    assert _mother(demo, mid)["safe_to_text"] == "yes"


# --- G6: a stop request with a real worry still gets help ------------------------------------------------

def test_g6_stop_request_with_a_worry_gets_ack_review_and_stop_confirm_and_no_reminder(demo):
    from cura.triage.models import OfflineClassifier
    mid = _at_danger_signs(demo)
    checkin = _active(demo, mid)
    before = len(_keys(demo, mid))
    _send(demo, mid, "please stop texting me, I feel hopeless", classifier=OfflineClassifier())
    assert _out_since(demo, mid, before) == ["ack_review", "stop_confirm"]
    assert _checkin(demo, mid, checkin["id"])["status"] == "cancelled"
    assert queue.open_item(demo, mid)["tier"] == "yellow"             # the nurse does read it
    clock.advance(demo, hours=25)
    schedule.tick(demo)
    clock.advance(demo, hours=25)
    schedule.tick(demo)
    sent = _out_since(demo, mid, before)
    assert "reminder" not in sent and sent[:2] == ["ack_review", "stop_confirm"]


@pytest.mark.parametrize("model", [Fake("green"), Fake("yellow", ["other"], 0.6)])
def test_g6_a_plain_stop_request_gets_stop_confirm_only(demo, model):
    mid = _at_danger_signs(demo)
    checkin = _active(demo, mid)
    before = len(_keys(demo, mid))
    _send(demo, mid, "please stop texting me", classifier=model)
    assert _out_since(demo, mid, before) == ["stop_confirm"]
    assert _checkin(demo, mid, checkin["id"])["status"] == "cancelled"


def test_g6_outside_a_check_in_it_still_works(demo):
    from cura.triage.models import OfflineClassifier
    mid = _at_danger_signs(demo)
    _outside_checkin(demo, mid)
    before = len(_keys(demo, mid))
    _send(demo, mid, "please stop texting me, I feel hopeless", classifier=OfflineClassifier())
    assert _out_since(demo, mid, before) == ["ack_review", "stop_confirm"]


# --- G7: small fixes -------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["self-harm", "self harm", "Self-Harm", " self  harm ", "SELF_HARM"])
def test_g7_need_names_with_hyphens_or_spaces_count(name):
    import json
    from cura.triage.models import validate_output
    out = validate_output(json.dumps({"tier": "red", "needs": [name], "confidence": 0.9}), "x")
    assert out.needs == ["self_harm"]


def test_g7_safety_at_home_spelled_with_spaces_still_counts():
    import json
    from cura.triage.models import validate_output
    out = validate_output(json.dumps({"tier": "yellow", "needs": ["safety at home", "baby-emergency"],
                                      "confidence": 0.9}), "x")
    assert out.needs == ["safety_at_home", "baby_emergency"]


NEUTRAL_MOTHER = "M008"


def _phone_screen_item(conn):
    from cura.queue import PHONE_SCREEN_REASON
    conn.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'",
                 (NEUTRAL_MOTHER,))
    conn.execute("UPDATE checkins SET due_at = ? WHERE mother_id = ? AND label = 'Week 2'",
                 (clock.iso(clock.now(conn)), NEUTRAL_MOTHER))
    schedule.tick(conn)
    item = queue.open_item(conn, NEUTRAL_MOTHER)
    assert (item["tier"], item["reason"]) == ("yellow", PHONE_SCREEN_REASON)
    return item


def test_g7_a_phone_epds_below_red_keeps_the_phone_screen_reason_and_adds_the_total(demo):
    item = _phone_screen_item(demo)
    queue.record_epds_result(demo, "N-01", item["id"], 8, q10_positive=False)
    item = queue.open_item(demo, NEUTRAL_MOTHER)
    assert item["tier"] == "yellow"                                     # no yellow threshold added
    assert item["reason"] == "EPDS by phone: total 8; Phone screen due (neutral mode)"


def test_g7_a_red_phone_epds_keeps_the_phone_screen_reason_too(demo):
    item = _phone_screen_item(demo)
    queue.record_epds_result(demo, "N-01", item["id"], 15, q10_positive=False)
    item = queue.open_item(demo, NEUTRAL_MOTHER)
    assert item["tier"] == "red"
    assert item["reason"] == "EPDS by phone: total 15 (red at 13); Phone screen due (neutral mode)"


# --- Not to change: the stop-request labels stay green, with a footnote ---------------------------------

def test_catch_rate_footnote_for_over_triaged_stop_requests(tmp_path, capsys):
    from tests.test_round2_fixes import HEADER, _load_script
    cr = _load_script("catch_rate")
    d = tmp_path / "testset"
    d.mkdir()
    (d / "replies_labelled.csv").write_text(
        HEADER
        + "s1,en,green,none,stop_request,audit,3.5 probe: a stop request,please stop texting me\n"
        + "s2,es,green,none,stop_request,audit,3.5 probe: a stop request,dejen de enviarme mensajes\n"
        + "t1,en,red,emergency,bleeding,audit,written alongside the phrase lists,I can't stop bleeding\n",
        encoding="utf-8")
    cr.main(["--testset-dir", str(d), "--evidence-dir", str(tmp_path / "ev")])
    out = capsys.readouterr().out
    assert "2 over-triaged rows are stop requests; she still receives the STOP instructions." in out


def test_the_stop_request_labels_stay_green():
    import csv
    from cura.config import DATA_DIR
    rows = {r["id"]: r for r in csv.DictReader(open(DATA_DIR / "testset" / "replies_labelled.csv", encoding="utf-8"))}
    assert (rows["audit50"]["expected_tier"], rows["audit51"]["expected_tier"]) == ("green", "green")


# --- G3: the official wording and Elyshia's test set -----------------------------------------------------

def test_g3_the_shipped_wording_is_built_from_the_official_file_with_no_placeholders(tmp_path):
    import json
    from cura.config import DATA_DIR
    from cura.triage import phq
    from tests.test_round2_fixes import _load_script
    build = _load_script("build_phq_wording")
    out = tmp_path / "rebuilt.json"
    assert build.main([str(DATA_DIR / "screens" / "phq_official_wording.json"), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == json.loads(phq.SCREEN_PATH.read_text(encoding="utf-8"))
    w = phq.load_wording()
    assert w.placeholders() == []
    text = json.dumps(w.data, ensure_ascii=False)
    assert "[CHECK]" not in text and "translation needed" not in text


def test_g3_french_mood_questions_use_each_forms_own_labels():
    from cura.triage import phq
    w = phq.load_wording()
    assert "Plus de la moitié des jours" in w.prompt(1, "fr") and "14 derniers jours" in w.prompt(1, "fr")
    assert "Plus de sept jours" in w.prompt(3, "fr") and "deux dernières semaines" in w.prompt(3, "fr")
    assert phq.parse_word(5, "Plus de sept jours") == 3 and phq.parse_word(5, "varios dias") == 2
    assert phq.parse_word(5, "从来沒有") == 1 and phq.parse_word(2, "根本没有") == 1


def test_g3_the_demo_shows_no_translation_needed_text(tmp_path, monkeypatch, capsys):
    from cura import demo as demo_cli
    monkeypatch.setenv("CURA_DB_PATH", str(tmp_path / "demo.db"))
    assert demo_cli.main(["run"]) == 0
    out = capsys.readouterr().out
    assert "translation needed" not in out and "placeholder" not in out.lower()


def test_g3_the_catch_rate_report_reads_elyshias_rows():
    from tests.test_round2_fixes import _load_script
    cr = _load_script("catch_rate")
    rows = cr.load_rows()
    ely = [r for r in rows if r["_file"] == "replies_labelled_elyshia.csv"]
    assert len(ely) == 347 and {r["author"] for r in ely} == {"elyshia"}
    replies = {r["reply"] for r in rows}
    assert scenarios.LUCIA_TEXT not in replies and scenarios.CAMILLE_TEXT not in replies


def test_g3_a_second_catch_rate_run_the_same_day_keeps_the_first_file(tmp_path):
    from tests.test_round2_fixes import _load_script
    cr = _load_script("catch_rate")
    first = cr.evidence_path(tmp_path, "catch_rate_2026-12-06_granite4.1-8b")
    first.write_text("round 2", encoding="utf-8")
    second = cr.evidence_path(tmp_path, "catch_rate_2026-12-06_granite4.1-8b")
    assert second.name == "catch_rate_2026-12-06_granite4.1-8b_2.txt"
    second.write_text("round 3", encoding="utf-8")
    assert cr.evidence_path(tmp_path, "catch_rate_2026-12-06_granite4.1-8b").name.endswith("_3.txt")
    assert first.read_text(encoding="utf-8") == "round 2"
