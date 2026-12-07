"""3.1: Granite through Ollama only, and an inbound flow that never loses a message."""

import json
import subprocess

import pytest
import requests

from cura import audit, clock, conversation, demo as demo_cli, gateway, queue, scenarios, schedule
from cura.config import ROOT, ConfigError, Settings
from cura.triage import models
from cura.triage.models import ClassifierOutput, OllamaClassifier, output_schema
from tests.conftest import last_out, messages

def _at_danger_signs(conn) -> str:
    """A demo mother whose open check-in is waiting for the danger-sign answer."""
    return conn.execute("SELECT mother_id FROM checkins WHERE status = 'active' AND current_step = 0 "
                        "AND kind LIKE 'danger%' ORDER BY mother_id").fetchone()["mother_id"]


def _settings(monkeypatch, **env):
    for key in ("CURA_AI_MODE", "OLLAMA_MODEL", "OLLAMA_URL"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return Settings()


# --- configuration -------------------------------------------------------------------------------

def test_ollama_mode_without_a_model_is_a_clear_startup_error(monkeypatch):
    with pytest.raises(ConfigError, match="OLLAMA_MODEL"):
        _settings(monkeypatch, CURA_AI_MODE="ollama")


def test_an_unknown_ai_mode_fails_at_startup(monkeypatch):
    with pytest.raises(ConfigError, match="CURA_AI_MODE"):
        _settings(monkeypatch, CURA_AI_MODE="watson" + "x")   # the dropped cloud mode


def test_ollama_url_has_a_local_default(monkeypatch):
    s = _settings(monkeypatch, CURA_AI_MODE="ollama", OLLAMA_MODEL="granite4.1:8b")
    assert s.ollama_url == "http://localhost:11434" and s.model_name == "ollama:granite4.1:8b"


def test_no_trace_of_the_dropped_cloud_service():
    out = subprocess.run(["git", "grep", "-il", "watson" + "x", "--", "cura", "tests", ".env.example"],
                         cwd=ROOT, capture_output=True, text=True)
    assert out.stdout.strip() == ""


# --- the Ollama classifier, with requests mocked ---------------------------------------------------

class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def _ollama_settings(monkeypatch):
    return _settings(monkeypatch, CURA_AI_MODE="ollama", OLLAMA_MODEL="granite4.1:8b")


def test_ollama_classifier_sends_the_right_request_and_parses_the_reply(monkeypatch):
    settings = _ollama_settings(monkeypatch)
    sent = {}
    reply = "I have had a fever since last night"
    content = json.dumps({"tier": "red", "needs": ["fever"], "confidence": 0.9,
                          "evidence": ["fever since last night"], "translation_en": reply})

    def fake_post(url, json=None, timeout=None):
        # round 6: two requests (the main answer and the self-harm check); keep the main one
        if json["format"] == output_schema():
            sent.update(url=url, payload=json, timeout=timeout)
        return _Resp(200, {"model": "granite4.1:8b", "message": {"role": "assistant", "content": content},
                           "done": True})

    monkeypatch.setattr("cura.ollama.requests.post", fake_post)
    result = OllamaClassifier(settings).classify(reply, "q", "en")
    payload = sent["payload"]
    assert sent["url"] == "http://localhost:11434/api/chat"
    assert payload["stream"] is False and payload["options"]["temperature"] == 0
    assert payload["format"] == output_schema()
    assert payload["model"] == "granite4.1:8b" and sent["timeout"] == 60
    assert result.model_name == "ollama:granite4.1:8b"
    assert isinstance(result.output, ClassifierOutput) and result.output.tier == "red"
    assert result.output.evidence == ["fever since last night"]


def test_a_rejected_schema_falls_back_to_json_mode(monkeypatch):
    settings = _ollama_settings(monkeypatch)
    formats = []
    content = json.dumps({"tier": "green", "needs": [], "confidence": 0.9, "evidence": []})

    def fake_post(url, json=None, timeout=None):
        formats.append(json["format"])
        if isinstance(json["format"], dict):
            return _Resp(400, {"error": "invalid format"})
        return _Resp(200, {"message": {"content": content}})

    monkeypatch.setattr("cura.ollama.requests.post", fake_post)
    assert OllamaClassifier(settings).classify("all good", "q", "en").output.tier == "green"
    assert isinstance(formats[0], dict) and formats[1] == "json"


def test_unreachable_ollama_is_classifier_unavailable_and_at_least_yellow(demo, monkeypatch):
    mid = _at_danger_signs(demo)
    settings = _ollama_settings(monkeypatch)

    def refused(*a, **k):
        raise requests.ConnectionError("connection refused")

    monkeypatch.setattr("cura.ollama.requests.post", refused)
    phone = scenarios.phone_of(demo, mid)
    gateway.receive(demo, phone, "baby is fussy tonight", classifier=OllamaClassifier(settings))
    item = queue.open_item(demo, mid)
    assert item is not None and item["tier"] in ("yellow", "red")
    actions = [e["action"] for e in audit.entries(demo, mid)]
    assert "classifier_unavailable" in actions


def test_a_model_reply_that_fails_the_schema_is_at_least_yellow(demo, monkeypatch):
    mid = _at_danger_signs(demo)
    settings = _ollama_settings(monkeypatch)
    monkeypatch.setattr("cura.ollama.requests.post",
                        lambda *a, **k: _Resp(200, {"message": {"content": '{"tier": "orange"}'}}))
    phone = scenarios.phone_of(demo, mid)
    gateway.receive(demo, phone, "baby is fussy tonight", classifier=OllamaClassifier(settings))
    assert queue.open_item(demo, mid)["tier"] in ("yellow", "red")


def test_a_classifier_that_raises_never_crashes_triage(demo):
    mid = _at_danger_signs(demo)
    class Broken:
        model_name = "broken"

        def classify(self, *a):
            raise RuntimeError("boom")

    phone = scenarios.phone_of(demo, mid)
    gateway.receive(demo, phone, "baby is fussy tonight", classifier=Broken())
    assert queue.open_item(demo, mid)["tier"] == "yellow"


def test_check_in_offline_mode_says_no_ai_and_fails(monkeypatch, capsys):
    code = demo_cli.check(_settings(monkeypatch, CURA_AI_MODE="offline"))
    assert code != 0 and "No AI is configured" in capsys.readouterr().out


def test_check_fails_when_ollama_is_unreachable(monkeypatch, capsys):
    settings = _ollama_settings(monkeypatch)

    def refused(*a, **k):
        raise requests.ConnectionError()

    monkeypatch.setattr("cura.ollama.requests.get", refused)
    assert demo_cli.check(settings) != 0 and "not reachable" in capsys.readouterr().out


def test_check_names_the_pull_command_when_the_model_is_missing(monkeypatch, capsys):
    settings = _ollama_settings(monkeypatch)
    monkeypatch.setattr("cura.ollama.requests.get", lambda *a, **k: _Resp(200, {"models": [{"name": "other:1b"}]}))
    assert demo_cli.check(settings) != 0 and "ollama pull granite4.1:8b" in capsys.readouterr().out


# --- the inbound flow ---------------------------------------------------------------------------

def test_offline_evidence_is_labelled_as_the_stand_in(demo):
    mid = _at_danger_signs(demo)
    phone = scenarios.phone_of(demo, mid)
    gateway.receive(demo, phone, "I have a fever")
    row = demo.execute("SELECT evidence, model_name FROM triage_results ORDER BY id DESC LIMIT 1").fetchone()
    assert row["model_name"] == "offline-stand-in"
    assert "[offline-stand-in]" in row["evidence"] and "[model]" not in row["evidence"]


def test_a_crash_between_triage_and_the_next_question_keeps_the_triage_and_safety_message(demo, monkeypatch):
    mid = _at_danger_signs(demo)
    def crash(*a, **k):
        raise RuntimeError("power cut")

    monkeypatch.setattr(conversation, "_conversation_step", crash)
    phone = scenarios.phone_of(demo, mid)
    with pytest.raises(RuntimeError):
        gateway.receive(demo, phone, "1")
    msg = messages(demo, mid, "in")[-1]
    assert msg["triage_status"] == "done"
    assert demo.execute("SELECT COUNT(*) FROM triage_results WHERE message_id = ?", (msg["id"],)).fetchone()[0] == 1
    assert last_out(demo, mid)["template_key"] == "emergency"


def test_a_crash_before_triage_is_recovered_by_tick_as_an_emergency(demo, monkeypatch):
    mid = _at_danger_signs(demo)
    def crash(*a, **k):
        raise RuntimeError("power cut")

    monkeypatch.setattr(conversation, "_triage_step", crash)
    phone = scenarios.phone_of(demo, mid)
    with pytest.raises(RuntimeError):
        gateway.receive(demo, phone, "1")
    msg = messages(demo, mid, "in")[-1]
    assert msg["triage_status"] == "pending" and msg["step_key"] == "danger_signs"
    monkeypatch.undo()

    clock.advance(demo, minutes=2)
    schedule.tick(demo)                                   # too soon: left alone
    assert messages(demo, mid, "in")[-1]["triage_status"] == "pending"
    clock.advance(demo, minutes=4)
    stats = schedule.tick(demo)
    assert stats["recovered"] == 1
    assert messages(demo, mid, "in")[-1]["triage_status"] == "done"
    row = demo.execute("SELECT * FROM triage_results WHERE message_id = ?", (msg["id"],)).fetchone()
    assert row["final_tier"] == "red" and row["safety_action"] == "emergency"
    assert row["model_name"] is None                      # parsed by code, not read as free text
    assert last_out(demo, mid)["template_key"] == "emergency"
    assert "triage_recovered" in [e["action"] for e in audit.entries(demo, mid)]


@pytest.mark.parametrize("body", ["STOP", "0"])
def test_stop_and_zero_are_never_swept(demo, body):
    mid = _at_danger_signs(demo)
    phone = scenarios.phone_of(demo, mid)
    if body == "0":
        gateway.receive(demo, phone, "0")                 # danger signs: none -> on to the open question
    gateway.receive(demo, phone, body)
    msg = messages(demo, mid, "in")[-1]
    assert msg["triage_status"] == "skipped"
    clock.advance(demo, minutes=10)
    assert schedule.tick(demo)["recovered"] == 0
    assert demo.execute("SELECT COUNT(*) FROM triage_results WHERE message_id = ?", (msg["id"],)).fetchone()[0] == 0


def test_a_number_is_read_against_its_own_question_if_the_check_in_moved_on(demo, monkeypatch):
    """If the step changes between parsing and the transaction, a number is not misread or lost:
    it is read against the question stored with it (as the sweep does), so a danger-sign "1" is
    still an emergency. (Changed after the independent review: the brief read it as free text.)"""
    mid = _at_danger_signs(demo)
    phone = scenarios.phone_of(demo, mid)
    real = conversation._triage_step
    calls = []

    def moved(conn, mother, message_id, body, checkin, step, structured, verdict):
        if not calls:
            conn.execute("UPDATE checkins SET current_step = current_step + 1 WHERE id = ?", (checkin["id"],))
        calls.append(structured)
        return real(conn, mother, message_id, body, checkin, step, structured, verdict)

    monkeypatch.setattr(conversation, "_triage_step", moved)
    gateway.receive(demo, phone, "1")
    msg = messages(demo, mid, "in")[-1]
    row = demo.execute("SELECT * FROM triage_results WHERE message_id = ?", (msg["id"],)).fetchone()
    assert row["model_name"] is None and row["safety_action"] == "emergency"   # danger sign 1, by code
    assert msg["triage_status"] == "done" and msg["step_key"] == "danger_signs"
    assert "emergency" in [m["template_key"] for m in messages(demo, mid)]
    actions = [e["action"] for e in audit.entries(demo, mid)]
    assert "answer_after_checkin_moved" in actions
