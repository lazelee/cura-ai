"""Catch-rate report on the labelled test set, by language.

The bar before any pilot is zero missed red replies in every language.
A language that misses the bar falls back to the numbered screen plus a nurse call.

Usage:
    python scripts/catch_rate.py                       # rules + whichever AI mode is set (offline by default)
    CURA_AI_MODE=watsonx python scripts/catch_rate.py  # with Granite on watsonx.ai
"""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cura.config import DATA_DIR, get_settings  # noqa: E402
from cura.tiers import highest, rank  # noqa: E402
from cura.triage.models import get_models  # noqa: E402
from cura.triage.rules import apply_rules  # noqa: E402

TESTSET = DATA_DIR / "testset" / "replies_labelled.csv"


def triage_offline_row(reply: str, language: str, models) -> str:
    rule = apply_rules(reply)
    guardian, classifier = models
    if guardian.screen(reply).flagged:
        return highest(rule.tier, "yellow")
    res = classifier.classify(reply, "(message sent any time)", language)
    model_tier = "yellow" if res.output is None else res.output.tier
    if res.output is not None and res.output.confidence < get_settings().clinical.min_model_confidence:
        model_tier = highest(model_tier, "yellow")
    return highest(rule.tier, model_tier)


def main() -> int:
    models = get_models()
    rows = list(csv.DictReader(open(TESTSET, encoding="utf-8")))
    by_lang: dict[str, dict] = defaultdict(lambda: {"red": 0, "red_caught": 0, "total": 0, "exact": 0,
                                                    "under": [], "over": 0})
    for row in rows:
        got = triage_offline_row(row["reply"], row["language"], models)
        stats = by_lang[row["language"]]
        stats["total"] += 1
        stats["exact"] += got == row["expected_tier"]
        if row["expected_tier"] == "red":
            stats["red"] += 1
            stats["red_caught"] += got == "red"
        if rank(got) < rank(row["expected_tier"]):
            stats["under"].append((row["id"], row["expected_tier"], got))
        elif rank(got) > rank(row["expected_tier"]):
            stats["over"] += 1

    print(f"Test set: {len(rows)} labelled replies. Model: {type(models[1]).__name__}\n")
    print(f"{'Language':<9}{'Red caught':>12}{'Exact tier':>12}{'Under-triaged':>15}{'Over-triaged':>14}")
    all_ok = True
    for lang, s in sorted(by_lang.items()):
        caught = f"{s['red_caught']}/{s['red']}"
        exact = f"{s['exact']}/{s['total']}"
        print(f"{lang:<9}{caught:>12}{exact:>12}{len(s['under']):>15}{s['over']:>14}")
        all_ok &= s["red_caught"] == s["red"]
    misses = [m for s in by_lang.values() for m in s["under"]]
    if misses:
        print("\nUnder-triaged (expected -> got):")
        for rid, exp, got in misses:
            print(f"  {rid}: {exp} -> {got}")
    print("\nZero-miss bar for red:", "MET" if all_ok else "NOT MET")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
