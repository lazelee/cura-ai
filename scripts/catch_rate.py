"""Catch-rate report on the labelled test set: rules alone vs rules + model.

Each reply goes through the real triage pipeline (triage_message) on an in-memory
database, as a message sent any time. Two things are scored:
- the tier (red, yellow, green), and
- the fixed message the mother receives (expected_action: emergency, crisis,
  baby_emergency, nurse_call, review, or none).

Results are shown by language and by who wrote the test rows, because rows written
alongside the phrase lists flatter the rules. The bar before any pilot is zero
missed red replies in every language.

Setups:
- "Rules only": NullClassifier (always green, confidence 1.0, no needs).
- "Rules + model": the configured model. In offline mode that is the offline
  stand-in, which is not AI, and the column says so.

Usage:
    python scripts/catch_rate.py                        # CURA_AI_MODE from .env (offline by default)
    CURA_AI_MODE=ollama python scripts/catch_rate.py    # with Granite running locally through Ollama
"""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cura import gateway, scenarios  # noqa: E402
from cura.config import DATA_DIR, ConfigError, get_settings  # noqa: E402
from cura.conversation import ANY_TIME_QUESTION  # noqa: E402
from cura.db import connect  # noqa: E402
from cura.tiers import rank  # noqa: E402
from cura.triage.models import NullClassifier, get_classifier  # noqa: E402
from cura.triage.pipeline import triage_message  # noqa: E402

TESTSET = DATA_DIR / "testset" / "replies_labelled.csv"
# The demo mother whose record each language's rows are sent from. Other scripts use the English record:
# the rules read every language at once, and the language is detected from the text.
SENDER = {"en": scenarios.SARAH, "fr": scenarios.CAMILLE, "es": scenarios.LUCIA, "zh": scenarios.MEI}
ENROLMENT = ("en", "fr", "es", "zh")

@dataclass
class Result:
    row: dict
    tier: str
    action: str
    unavailable: bool

def run(rows: list[dict], classifier) -> list[Result]:
    conn = connect(":memory:")
    scenarios.setup(conn)
    mothers = {lang: conn.execute("SELECT * FROM mothers WHERE id = ?", (mid,)).fetchone()
               for lang, mid in SENDER.items()}
    results = []
    for row in rows:
        mother = mothers.get(row["language"], mothers["en"])
        message_id = gateway._store(conn, mother["id"], "in", row["reply"], mother["language"], "received")
        outcome = triage_message(conn, mother, message_id, row["reply"], ANY_TIME_QUESTION, classifier=classifier)
        unavailable = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'classifier_unavailable' "
                                   "AND ref_table = 'triage_results' AND ref_id = ?", (str(outcome.triage_id),)).fetchone()[0] > 0
        results.append(Result(row, outcome.final_tier, outcome.safety_action or "none", unavailable))
    conn.close()
    return results

def stats(results: list[Result]) -> dict:
    s = {"rows": 0, "red": 0, "red_caught": 0, "right_message": 0, "under": 0, "over": 0}
    for r in results:
        exp_tier, exp_action = r.row["expected_tier"], r.row["expected_action"]
        s["rows"] += 1
        s["right_message"] += r.action == exp_action
        if exp_tier == "red":
            s["red"] += 1
            s["red_caught"] += r.tier == "red"
        if rank(r.tier) < rank(exp_tier):
            s["under"] += 1
        elif rank(r.tier) > rank(exp_tier):
            s["over"] += 1
    return s

def _table(title: str, key, base: list[Result], model: list[Result], model_label: str) -> None:
    groups = sorted({key(r.row) for r in base})
    print(f"\n{title}")
    print(f"{'':<30}{'Red caught':^19}{'Right message':^19}{'Under-triaged':^17}{'Over-triaged':^17}")
    print(f"{'':<24}{'Rows':>6}" + f"{'Rules':>9}{'+Model':>10}" * 2 + f"{'Rules':>8}{'+Model':>9}" * 2)
    for g in groups + ["All"]:
        a = stats([r for r in base if g == "All" or key(r.row) == g])
        b = stats([r for r in model if g == "All" or key(r.row) == g])
        name = g if g in ENROLMENT or title != "By language" or g == "All" else f"{g} (rules only)"
        print(f"{name:<24}{a['rows']:>6}"
              f"{a['red_caught']:>5}/{a['red']:<3}{b['red_caught']:>6}/{b['red']:<3}"
              f"{a['right_message']:>5}/{a['rows']:<3}{b['right_message']:>6}/{b['rows']:<3}"
              f"{a['under']:>8}{b['under']:>9}{a['over']:>8}{b['over']:>9}")
    print(f"+Model = {model_label}")

def main() -> int:
    try:
        settings = get_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    rows = list(csv.DictReader(open(TESTSET, encoding="utf-8")))
    classifier = get_classifier(settings)
    if settings.ai_mode == "offline":
        model_label = "rules + offline stand-in (not AI). No AI claim can be made from this column."
    else:
        model_label = f"rules + Granite ({classifier.model_name}), run locally through Ollama"

    base = run(rows, NullClassifier())
    model = run(rows, classifier)

    print(f"Test set: {len(rows)} labelled replies, each triaged as a message sent any time.")
    print("Rules = rules only (no model). Scored on the tier and on the fixed message she receives.")
    _table("By language", lambda r: r["language"], base, model, model_label)
    _table("By who wrote the rows", lambda r: r["author"], base, model, model_label)
    print("pa, ar and ur rows test the phrase lists only: they are not enrolment languages.")

    unavailable = sum(r.unavailable for r in model)
    if unavailable:
        print(f"\nThe model was unavailable for {unavailable} replies; those were held at yellow at least.")

    misses = [(a, b) for a, b in zip(base, model)
              if b.tier != b.row["expected_tier"] or b.action != b.row["expected_action"]]
    if misses:
        print(f"\nRows where rules + model got the tier or message wrong ({len(misses)}):")
        print(f"  {'id':<8}{'lang':<5}{'expected':<24}{'rules only':<24}{'rules + model':<24}reply")
        for a, b in misses:
            exp = f"{b.row['expected_tier']}/{b.row['expected_action']}"
            print(f"  {b.row['id']:<8}{b.row['language']:<5}{exp:<24}{a.tier + '/' + a.action:<24}"
                  f"{b.tier + '/' + b.action:<24}{b.row['reply'][:60]}")

    missed_red = [b for b in model if b.row["expected_tier"] == "red" and b.tier != "red"]
    bar = "MET" if not missed_red else f"NOT MET ({len(missed_red)} red replies missed)"
    print(f"\nZero-miss bar for red, rules + model: {bar}")
    return 0 if not missed_red else 1

if __name__ == "__main__":
    sys.exit(main())
