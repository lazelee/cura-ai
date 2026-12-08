"""Approved message templates. Every message to a mother comes from here."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .config import DATA_DIR, SUPPORTED_LANGUAGES, get_settings
from .hours import hours_text

TEMPLATES_PATH = DATA_DIR / "templates" / "messages.json"


@lru_cache(maxsize=1)
def _load(path: Path = TEMPLATES_PATH) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    for key, by_lang in data["messages"].items():
        missing = [lang for lang in SUPPORTED_LANGUAGES if lang not in by_lang]
        if missing:
            raise ValueError(f"template {key!r} is missing languages: {missing}")
    return data


def keys() -> list[str]:
    return sorted(_load()["messages"])


def status() -> str:
    return _load()["status"]


def localize_label(label: str, language: str) -> str:
    """'Week 2' -> '第2周' etc. Labels are stored in English."""
    match = re.fullmatch(r"(Day|Week|Month) (\d+)", label)
    if not match:
        return label
    unit, n = match.group(1).lower(), match.group(2)
    return _load()["labels"][unit][language].format(n=n)


def safety_keys() -> set[str]:
    return set(_load().get("safety_templates", []))


AFTER_HOURS = "_after_hours"


def max_segments(key: str) -> int:
    """Safety templates, and templates that give the 811 and 911 numbers, may use 4 SMS segments; others 2."""
    base = key.removesuffix(AFTER_HOURS)
    long_ok = safety_keys() | set(_load().get("four_segment_templates", []))
    return 4 if base in long_ok else 2


def variant(key: str, nurses_reading: bool) -> str:
    """The after-hours version of a template ("nurse_will_call_after_hours") when nurses are not
    reading and one exists; otherwise the template itself. The message is sent at once either way."""
    after = key + AFTER_HOURS
    return after if not nurses_reading and after in _load()["messages"] else key


def render(key: str, language: str, **fields: str) -> str:
    """Fill a template. {read_by}, {next_open} and {birth_date} must be given (gateway.send_template
    fills them from the demo clock and the registry); {hours} defaults to the nurses' hours."""
    settings = get_settings()
    messages = _load()["messages"]
    if key not in messages:
        raise KeyError(f"no template {key!r}")
    text = messages[key].get(language) or messages[key]["en"]
    values = {"program": settings.program_name, "unit": settings.health_unit, "name": "", "label": "",
              "health_line": settings.health_line, "hours": hours_text(language)}
    values.update(fields)
    if values.get("label"):
        values["label"] = localize_label(values["label"], language)
    return text.format(**values)


# --- SMS length ---------------------------------------------------------------------------------
# GSM-7: 160 characters in one SMS, 153 per part when split. Extension characters count twice.
# Anything outside GSM-7 (most accents in French and Spanish, all Chinese) is sent as UCS-2:
# 70 characters in one SMS, 67 per part.
_GSM7_BASIC = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
                  "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")
_GSM7_EXTENSION = set("^{}\\[~]|€\f")


def sms_segments(text: str) -> int:
    if all(ch in _GSM7_BASIC or ch in _GSM7_EXTENSION for ch in text):
        units = sum(2 if ch in _GSM7_EXTENSION else 1 for ch in text)
        single, part = 160, 153
    else:
        units = sum(2 if ord(ch) > 0xFFFF else 1 for ch in text)   # UTF-16 code units
        single, part = 70, 67
    if units <= single:
        return 1
    return -(-units // part)
