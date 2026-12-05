"""Generate the synthetic registry: 40 fictional mothers in four languages.

Everything here is invented. Phone numbers use the 555-0100 to 555-0199 range,
which is reserved for fiction. Dates are set relative to the demo day so that
check-ins fall due during the demo.

Usage: python scripts/make_synthetic_registry.py [--demo-day 2026-12-09]
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "synthetic" / "mothers.csv"

NAMES = {
    "en": ["Sarah", "Emily", "Olivia", "Hannah", "Megan", "Laura", "Rachel", "Chloe", "Amanda", "Jessica"],
    "pa": ["Harpreet", "Simran", "Manpreet", "Gurpreet", "Jaspreet", "Navneet", "Amandeep", "Kiranjit", "Parminder", "Rajveer"],
    "zh": ["Jing", "Fang", "Na", "Xue", "Min", "Ying", "Hui", "Lan", "Mei", "Xiu"],
    "ar": ["Mariam", "Fatima", "Aisha", "Huda", "Layla", "Rania", "Salma", "Yasmin", "Zainab", "Amal"],
}
NURSES = [("N-01", "Priya (demo nurse)"), ("N-02", "Daniel (demo nurse)")]
UNIT = ("TPH-DEMO", "Toronto Public Health (demo)")

# The four demo stories: (language, index, days since discharge on demo day, days in hospital)
DEMO = {
    ("pa", 0): (14, 2),   # Harpreet: Week 2 check-in (danger signs + EPDS) is due on demo day
    ("ar", 0): (3, 2),    # Mariam: Day 3 danger-sign check-in is due on demo day
    ("zh", 0): (28, 2),   # Jing: Week 4 check-in is due on demo day
}


def build(demo_day: date, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    n = 0
    for lang in ("en", "pa", "zh", "ar"):
        for i, name in enumerate(NAMES[lang]):
            if (lang, i) in DEMO:
                since_discharge, stay = DEMO[(lang, i)]
                discharge = demo_day - timedelta(days=since_discharge)
                birth = discharge - timedelta(days=stay)
            elif (lang, i) == ("en", 0):
                birth = date(demo_day.year, demo_day.month - 3, demo_day.day) if demo_day.month > 3 \
                    else date(demo_day.year - 1, demo_day.month + 9, demo_day.day)  # Month 3 due on demo day
                discharge = birth + timedelta(days=2)
            else:
                since_birth = rng.choice([2, 5, 9, 12, 20, 33, 45, 70, 100, 140, 200, 260, 320])
                birth = demo_day - timedelta(days=since_birth)
                discharge = min(birth + timedelta(days=rng.choice([1, 2, 3])), demo_day)
            nurse_id, nurse_name = NURSES[n % 2]
            safe = "neutral" if (lang, i) in {("en", 7), ("pa", 6), ("ar", 8)} else "yes"
            quiet = ("22", "9") if (lang, i) in {("zh", 4), ("en", 3)} else ("", "")
            rows.append({
                "registry_id": f"M{n + 1:03d}",
                "unit_id": UNIT[0], "unit_name": UNIT[1],
                "nurse_id": nurse_id, "nurse_name": nurse_name,
                "first_name": name,
                "phone": f"+1416555{100 + n:04d}",
                "language": lang,
                "discharge_date": discharge.isoformat(),
                "baby_birth_date": birth.isoformat(),
                "consent_recorded_at": min(discharge + timedelta(days=1), demo_day).isoformat(),
                "consent_by": nurse_id,
                "safe_to_text": safe,
                "quiet_start_hour": quiet[0], "quiet_end_hour": quiet[1],
            })
            n += 1
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo-day", default="2026-12-09")
    args = parser.parse_args()
    rows = build(date.fromisoformat(args.demo_day))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} fictional mothers to {OUT}")


if __name__ == "__main__":
    main()
