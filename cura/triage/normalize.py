"""Text normalization, language detection and parsing of numbered answers.

Numbered answers (danger-sign codes, EPDS options) are parsed here by code,
never by the AI. Mothers may type digits in their own script, so Arabic-Indic,
Eastern Arabic and Gurmukhi digits are converted first.
"""

from __future__ import annotations

import re
import unicodedata

_DIGIT_MAP = {}
for base in (0x0660, 0x06F0, 0x0A66, 0xFF10):  # Arabic-Indic, Eastern Arabic, Gurmukhi, full-width
    for i in range(10):
        _DIGIT_MAP[base + i] = str(i)

# Arabic: drop diacritics and tatweel, unify letter variants.
_AR_DIACRITICS = re.compile("[ً-ْٰـ]")
_AR_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})

# Gurmukhi: drop the nukta so ਖ਼/ਖ, ਜ਼/ਜ, ਸ਼/ਸ match either spelling.
_PA_MAP = str.maketrans({"ਖ਼": "ਖ", "ਗ਼": "ਗ", "ਜ਼": "ਜ",
                         "ਫ਼": "ਫ", "ਲ਼": "ਲ", "ਸ਼": "ਸ"})
_PA_NUKTA = "਼"

_CONNECTORS = {"and", "&", "و", "ਅਤੇ", "ਤੇ", "和", "跟"}


def normalize_digits(text: str) -> str:
    return text.translate(_DIGIT_MAP)


def normalize(text: str) -> str:
    """Normalize for phrase matching. Applied the same way to replies and to phrase lists."""
    text = unicodedata.normalize("NFC", text)
    text = normalize_digits(text)
    text = text.replace("’", "'").replace("‘", "'")
    text = text.casefold()
    text = _AR_DIACRITICS.sub("", text).translate(_AR_MAP)
    text = text.replace(_PA_NUKTA, "")
    text = unicodedata.normalize("NFD", text).replace(_PA_NUKTA, "")
    text = unicodedata.normalize("NFC", text).translate(_PA_MAP)
    return re.sub(r"\s+", " ", text).strip()


def detect_language(text: str, fallback: str) -> str:
    """Script-based detection for the four pilot languages; fall back to her registered language."""
    counts = {"pa": 0, "zh": 0, "ar": 0, "en": 0}
    for ch in text:
        cp = ord(ch)
        if 0x0A00 <= cp <= 0x0A7F:
            counts["pa"] += 1
        elif 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF:
            counts["zh"] += 1
        elif 0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F:
            counts["ar"] += 1
        elif ch.isascii() and ch.isalpha():
            counts["en"] += 1
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else fallback


def parse_numbers(text: str, allowed: range) -> list[int] | None:
    """Return the numbers if the reply is only numbers (plus separators and 'and').

    '1, 4', '1 and 4', '١ و ٤' and '14' (for single-digit codes) all give [1, 4].
    Returns None for anything else, so free text goes to triage instead.
    """
    cleaned = normalize_digits(text).strip().casefold()
    if not cleaned:
        return None
    tokens = [t for t in re.split(r"[\s,.;/+&\-،、，。]+", cleaned) if t]
    tokens = [t for t in tokens if t not in _CONNECTORS]
    if not tokens or not all(t.isdigit() for t in tokens):
        return None
    numbers: list[int] = []
    for token in tokens:
        # '14' with single-digit codes means 1 and 4.
        digits = [int(d) for d in token] if max(allowed) < 10 and len(token) > 1 else [int(token)]
        for n in digits:
            if n not in allowed:
                return None
            if n not in numbers:
                numbers.append(n)
    return numbers


def parse_single_option(text: str, options: range = range(1, 5)) -> int | None:
    numbers = parse_numbers(text, options)
    if numbers and len(numbers) == 1:
        return numbers[0]
    return None
