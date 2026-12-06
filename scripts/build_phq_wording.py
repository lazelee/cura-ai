"""Build data/screens/phq4_item9.json from the official PHQ-9 and GAD-7 wording.

Input: Elyshia's phq_official_wording.json, copied verbatim from the official forms:

    {
      "attribution": "...",
      "sources": ...,                                   # where each translation came from
      "stem_gad7":    {"en": "...", "fr": "...", ...},
      "stem_phq9":    {"en": "...", "fr": "...", ...},
      "items": {
        "gad7_1": {"en": "...", ...}, "gad7_2": {...},  # GAD-2
        "phq9_1": {...}, "phq9_2": {...},               # PHQ-2
        "phq9_9": {...}                                 # PHQ-9 item 9
      },
      "options_gad7": {"en": ["...", "...", "...", "..."], ...},
      "options_phq9": {"en": ["...", "...", "...", "..."], ...}
    }

The script refuses to write anything (exit 1) if any value is empty or still contains
[CHECK], if a language is missing from some field, or if English is missing. A language
the file doesn't cover (of en, fr, es, zh) keeps its marked placeholder, and the demo keeps
warning about it. Validated wording is never machine-translated: paste, don't translate.

Usage:
    python scripts/build_phq_wording.py path/to/phq_official_wording.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cura.triage import phq  # noqa: E402

ENROLMENT_LANGUAGES = ("en", "fr", "es", "zh")
SUBSCALE_SOURCE = {"gad7_1": "GAD-7 item 1", "gad7_2": "GAD-7 item 2", "phq9_1": "PHQ-9 item 1",
                   "phq9_2": "PHQ-9 item 2", "phq9_9": "PHQ-9 item 9"}


class WordingError(ValueError):
    pass


def _problems(value, where: str) -> list[str]:
    """Every empty value or [CHECK] marker, anywhere in the file."""
    if isinstance(value, dict):
        if not value:
            return [f"{where} is empty"]
        return [p for k, v in value.items() for p in _problems(v, f"{where}.{k}")]
    if isinstance(value, list):
        if not value:
            return [f"{where} is empty"]
        return [p for i, v in enumerate(value, start=1) for p in _problems(v, f"{where}[{i}]")]
    if value is None or (isinstance(value, str) and not value.strip()):
        return [f"{where} is empty"]
    if isinstance(value, str) and "[CHECK]" in value:
        return [f"{where} still contains [CHECK]"]
    return []


def build(official: dict) -> dict:
    """The phq4_item9.json content, or WordingError listing every problem found."""
    problems = []
    required = ["attribution", "sources", "stem_gad7", "stem_phq9", "options_gad7", "options_phq9", "items"]
    problems += [f"{key} is missing" for key in required if key not in official]
    problems += [f"items.{key} is missing" for key in phq.ITEM_KEYS.values()
                 if key not in official.get("items", {})]
    problems += _problems(official, "file")
    if problems:
        raise WordingError(problems)

    per_language = {"stem_gad7": official["stem_gad7"], "stem_phq9": official["stem_phq9"],
                    "options_gad7": official["options_gad7"], "options_phq9": official["options_phq9"],
                    **{f"items.{k}": official["items"][k] for k in phq.ITEM_KEYS.values()}}
    languages = sorted({lang for field in per_language.values() for lang in field})
    if "en" not in languages:
        problems.append("English (en) is missing")
    for name, field in per_language.items():
        problems += [f"{name} has no {lang}" for lang in languages if lang not in field]
        if name.startswith("options_"):
            problems += [f"{name}.{lang} must list exactly 4 answers" for lang, labels in field.items()
                         if not isinstance(labels, list) or len(labels) != 4]
        else:
            problems += [f"{name}.{lang} must be text" for lang, text in field.items() if not isinstance(text, str)]
    if problems:
        raise WordingError(problems)

    def with_placeholders(field: dict, options: bool = False) -> dict:
        out = dict(field)
        for lang in ENROLMENT_LANGUAGES:
            if lang not in out:
                mark = f"[official {lang.upper()} translation needed]"
                out[lang] = [mark] * 4 if options else mark
        return out

    attribution = official["attribution"]
    data = {
        "instrument": "PHQ-4 (GAD-2 + PHQ-2) plus PHQ-9 item 9",
        "source": official["sources"],
        "attribution": attribution["en"] if isinstance(attribution, dict) else attribution,
        "rule": ("Validated wording is never machine-translated. Official translations of the GAD-7 and the PHQ-9 "
                 "differ (stems and answer labels), so each keeps its own: items 1-2 (GAD-2) use the GAD-7 stem "
                 "and options, items 3-5 (PHQ-2 and item 9) the PHQ-9 ones. Built by scripts/build_phq_wording.py "
                 "from the official wording; do not edit by hand."),
        "stem_gad7": with_placeholders(official["stem_gad7"]),
        "stem_phq9": with_placeholders(official["stem_phq9"]),
        "options_gad7": with_placeholders(official["options_gad7"], options=True),
        "options_phq9": with_placeholders(official["options_phq9"], options=True),
        "items": [{"item": n, "key": key, "source": SUBSCALE_SOURCE[key], "subscale": phq.SUBSCALE[n],
                   "text": with_placeholders(official["items"][key])}
                  for n, key in phq.ITEM_KEYS.items()],
    }
    if isinstance(attribution, dict):
        data["attribution_translations"] = attribution
    if official.get("notes"):
        data["source_notes"] = official["notes"]   # how the wording was copied from the forms
    phq.check_wording(data, "built wording")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/build_phq_wording.py")
    parser.add_argument("official", type=Path, help="phq_official_wording.json")
    parser.add_argument("--out", type=Path, default=phq.SCREEN_PATH)
    args = parser.parse_args(argv)
    try:
        official = json.loads(args.official.read_text(encoding="utf-8"))
        data = build(official)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"FAILED: cannot read {args.official}: {exc}", file=sys.stderr)
        return 1
    except WordingError as exc:
        print(f"FAILED: {args.official} is not ready; nothing was written.", file=sys.stderr)
        for problem in exc.args[0]:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    missing = phq.ScreenWording(data).placeholders()
    print(f"Wrote {args.out}" + (f". Still placeholders for: {', '.join(missing)}" if missing else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
