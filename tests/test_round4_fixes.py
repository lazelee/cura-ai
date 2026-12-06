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
