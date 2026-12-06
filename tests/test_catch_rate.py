"""3.8: the catch-rate report runs the real pipeline and scores the message she receives."""

import csv
import importlib.util
import sys
from pathlib import Path

from cura.tiers import ACTIONS
from cura.triage.models import NullClassifier, OfflineClassifier

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("catch_rate", ROOT / "scripts" / "catch_rate.py")
catch_rate = importlib.util.module_from_spec(spec)
sys.modules["catch_rate"] = catch_rate   # dataclasses need the module registered
spec.loader.exec_module(catch_rate)

ROWS = list(csv.DictReader(open(catch_rate.TESTSET, encoding="utf-8")))


def test_test_set_columns_and_labels():
    assert list(ROWS[0]) == ["id", "language", "expected_tier", "expected_action", "category", "author",
                             "how_written", "reply"]
    assert len({r["id"] for r in ROWS}) == len(ROWS)
    for r in ROWS:
        assert r["expected_tier"] in ("red", "yellow", "green"), r["id"]
        assert r["expected_action"] in set(ACTIONS) | {"none"}, r["id"]
        assert (r["expected_tier"] == "green") == (r["expected_action"] == "none"), r["id"]
        assert r["author"] in ("seed-written-with-rules", "audit", "elyshia"), r["id"]
        assert r["reply"].strip(), r["id"]


def test_the_hero_texts_are_not_in_the_test_set():
    from cura import scenarios
    replies = {r["reply"] for r in ROWS}
    assert scenarios.LUCIA_TEXT not in replies and scenarios.CAMILLE_TEXT not in replies


def test_null_classifier_is_green_with_no_needs():
    out = NullClassifier().classify("anything", "q", "en").output
    assert (out.tier, out.needs, out.confidence) == ("green", [], 1.0)


def test_rules_only_misses_romanized_text_and_scores_the_message():
    # Arabizi (romanized Arabic): no rule reads it. Pinyin "wo xiang si" is read by rules since round 4 (A9).
    rows = [{"id": "t1", "language": "ar", "expected_tier": "red", "expected_action": "crisis",
             "author": "audit", "reply": "bdi mout"},
            {"id": "t2", "language": "es", "expected_tier": "red", "expected_action": "emergency",
             "author": "audit", "reply": "Tengo fiebre"}]
    base = catch_rate.run(rows, NullClassifier())
    assert [(r.tier, r.action) for r in base] == [("green", "none"), ("red", "emergency")]
    s = catch_rate.stats(base)
    assert (s["red"], s["red_caught"], s["right_message"], s["under"]) == (2, 1, 1, 1)
    offline = catch_rate.run(rows, OfflineClassifier())
    assert offline[0].tier == "yellow"          # the stand-in never passes it as green


def test_report_labels_the_offline_column_as_not_ai(capsys, tmp_path):
    catch_rate.main(["--evidence-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert "rules + offline stand-in (not AI)" in out
    assert "By who wrote the rows" in out and "seed-written-with-rules" in out
