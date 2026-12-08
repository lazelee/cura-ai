"""Emergency and crisis phrase rules. They run before any AI.

Matching is done in every pilot language at once, because mothers often mix
languages. Phrases and replies are normalized the same way first.

How matches become tiers:
- baby_emergency (baby not breathing, blue, limp): always red and the 911 message, never
  downgraded by negation, because the phrases themselves contain negations.
- crisis (self-harm, harming the baby): always red and the 9-8-8 message, even if negated.
- emergency (WHO danger signs): red and the emergency message; if every match is
  negated ("no fever"), yellow for a nurse to check instead. Never ignored.
  A negation only counts inside the same clause: it stops at a comma, period or
  semicolon, and at "but" or "and" in each language ("no fever but heavy bleeding"
  is red). In English, French and Spanish the negation must govern the phrase: it
  comes right before it, with at most three filler words between ("no fever",
  "don't have a fever", "pas de fièvre", "no tengo fiebre"). "I'm not ok I'm bleeding
  heavily" and "no idea why chest pain" stay red. In Chinese, only 没, 没有, 不 or 无
  directly before the phrase negates it.
- fever: also a temperature at or above 38.0 C / 100.4 F written with a decimal or a degree word
  ("38.6", "38,4", "101.2", "38 degrees", "三十八度五"), never "38 hrs" or 37.x. A resolved fever
  ("the fever went away", "se me quitó la fiebre", "烧退了", in the same or the next clause) counts
  as negated: yellow for a nurse, no emergency message.
- nurse_call (safety at home): red, with a neutral reply so nothing alarming shows on her phone.
  A pattern may list words that cancel it within the same clause (unless_in_clause): "he kicks
  me when I change his diaper" is about the baby, not abuse.
- review (mood words): yellow.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..config import DATA_DIR
from ..tiers import action_rank, GREEN, RED, YELLOW, highest, strictest
from .normalize import normalize

RULES_PATH = DATA_DIR / "rules" / "emergency_phrases.json"

# Languages written with spaces between words use word boundaries; Chinese does not.
_SPACED = {"en", "fr", "es", "pa", "ar", "pinyin"}   # pinyin: Mandarin typed in Latin letters
_WHOLE_WORDS = {"en", "fr", "es"}   # these match whole words at both ends
# A word boundary: space, punctuation, or a Chinese character ("我想kill myself" mixes with no space).
_SEP = r"[\s.,!?;:\"'()\[\]\-،؟।。，！？\u3000-\u303f\u3400-\u9fff\uff00-\uffef]"
# On the right, a hyphen does not end a word: "baby is blue-eyed" is not "baby is blue".
_SEP_RIGHT = r"[\s.,!?;:\"'()\[\]،؟।。，！？\u3000-\u303f\u3400-\u9fff\uff00-\uffef]"
# Words that may sit between a negation and the phrase it negates ("no signs of fever").
_NEGATION_FILLERS = {
    "en": ("have", "has", "had", "having", "got", "a", "an", "any", "the", "much", "more", "really", "been",
           "signs", "sign", "symptoms", "of", "longer"),   # "longer": "no longer have a fever"
    "fr": ("de", "d'", "du", "des", "la", "le", "les", "l'", "un", "une", "ai", "a", "as", "eu", "avoir", "plus",
           "trop", "vraiment", "signe", "signes"),
    "es": ("de", "del", "la", "el", "los", "las", "un", "una", "tengo", "tiene", "tuve", "tenido", "he", "ha",
           "hay", "mucho", "mucha", "nada", "más", "signos", "señales"),
}
_DIRECT_NEGATION = set(_NEGATION_FILLERS)


# How a hit's action becomes a tier. Negation never lowers the first set (their phrases contain
# negations); a negated hit in the second set is yellow for a nurse to check.
RED_ALWAYS = ("baby_emergency", "crisis_now", "crisis", "nurse_call")
RED_UNLESS_NEGATED = ("emergency", "nurse_will_call", "baby_today")   # baby_today: a dry diaper (round 7)
# The category of each kind of temperature reading (task 3, round 7). "fever" is the fever category;
# the other two are defined under numeric_fever.categories in emergency_phrases.json.
TEMPERATURE_CATEGORY = {"fever": "fever", "low": "low_temperature", "low_grade": "low_grade_temperature"}
# Categories whose hits can belong to the baby instead (task 2, round 7), and the baby's need for each.
BABY_CAN_HAVE = {"fever", "low_temperature", "low_grade_temperature"}
BABY_NEED = {"fever": "baby_fever", "low_grade": "baby_fever", "low": "baby_low_temperature"}


@dataclass(frozen=True)
class Hit:
    category: str
    action: str
    need: str
    phrase: str
    language: str
    matched: str
    negated: bool
    from_variant: bool = False   # found only in a typo-corrected version of the reply
    celsius: float | None = None   # a temperature: its value in °C
    site: str | None = None        # a temperature: where it was taken, if she said
    reading: str | None = None     # a temperature: "fever", "low_grade" or "low" (None for a fever word)


@dataclass
class RuleResult:
    tier: str = GREEN
    action: str | None = None   # the strictest of `actions` (order in tiers.ACTIONS), or None
    actions: list[str] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)
    hits: list[Hit] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    writer: str = "mother"      # "someone_else" only from an explicit writer phrase (round 7)


@dataclass(frozen=True)
class _Pattern:
    category: str
    action: str
    need: str
    phrase: str
    language: str
    regex: re.Pattern
    is_pattern: bool = False   # a hand-written regex: evidence shows the words it matched
    unless_in_clause: re.Pattern | None = None   # no hit if the same clause matches this ("he kicks me" + diaper)


# Where a negation stops: punctuation, and "but" / "and" in each language.
_CLAUSE_WORDS = ("but", "and", "pero", "y", "mais", "et", "لكن", "و", "ਪਰ", "ਅਤੇ")
_CLAUSE_BREAK = re.compile(
    r"(?:(?<!\d)[,.]|[,.](?!\d))"     # a decimal point or comma inside "38.5" or "38,4" is not a break
    r"|[;!?،؛。，；！？]"
    r"|(?:^|(?<=\s))(?:" + "|".join(map(re.escape, _CLAUSE_WORDS)) + r")(?=\s|$)"
    r"|但是|但|可是|和|还有")


def _compile_pattern(regex: str, language: str) -> re.Pattern:
    """A hand-written regex over normalized text, with word boundaries for spaced languages."""
    if language in _SPACED:
        return re.compile(rf"(?:^|(?<={_SEP})){regex}(?=$|{_SEP_RIGHT})")
    return re.compile(regex)


@lru_cache(maxsize=1)
def load_rules(path: Path = RULES_PATH) -> tuple[dict, list[_Pattern]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    patterns: list[_Pattern] = []
    for category, spec in data["categories"].items():
        exclusions = spec.get("unless_in_clause", {})
        for language, regexes in spec.get("patterns", {}).items():
            for regex in regexes:
                unless = re.compile(exclusions[regex]) if regex in exclusions else None
                patterns.append(_Pattern(category, spec["action"], spec["need"], regex, language,
                                         _compile_pattern(regex, language), is_pattern=True,
                                         unless_in_clause=unless))
        for language, phrases in spec["phrases"].items():
            for phrase in phrases:
                norm = normalize(phrase)
                body = re.escape(norm)
                if language in _SPACED:
                    prefix = rf"(?:^|(?<={_SEP}))"
                    if language == "ar":
                        prefix += "(?:و|ف)?(?:ب|ل|ك)?"  # common Arabic proclitics
                    # Short single words need an end boundary too, to avoid matching inside longer words.
                    suffix = rf"(?=$|{_SEP_RIGHT})" if (" " not in norm and len(norm) <= 4) or language in _WHOLE_WORDS else ""
                    regex = re.compile(prefix + body + suffix)
                else:
                    regex = re.compile(body)
                patterns.append(_Pattern(category, spec["action"], spec["need"], phrase, language, regex))
    return data, patterns


@lru_cache(maxsize=1)
def _resolved_cues() -> dict[str, dict[str, list[re.Pattern]]]:
    """Per category: "near" cues (same or next clause) and "same_clause" cues, compiled once."""
    data, _ = load_rules()
    return {category: {kind: [re.compile(rx) for rx in cues] for kind, cues in spec["resolved_cues"].items()}
            for category, spec in data["categories"].items() if "resolved_cues" in spec}


def _negation_cues(data: dict) -> dict[str, list[str]]:
    return {lang: [normalize(c) for c in cues] for lang, cues in data.get("negation_cues", {}).items()}


def _clause_before(text: str, start: int) -> str:
    before = text[:start]
    last = None
    for last in _CLAUSE_BREAK.finditer(before):
        pass
    return before[last.end():] if last else before


def _clause_after(text: str, end: int) -> str:
    after = text[end:]
    m = _CLAUSE_BREAK.search(after)
    return after[:m.start()] if m else after


def _is_cue(word: str, cues: list[str]) -> bool:
    # French elision: the cue "n'" matches "n'ai", "n'est".
    return any(word.startswith(c) if c.endswith("'") else word == c for c in cues)


@lru_cache(maxsize=1)
def _fillers() -> dict[str, set[str]]:
    return {lang: {normalize(w) for w in words} for lang, words in _NEGATION_FILLERS.items()}


def _is_negated(text: str, start: int, end: int, language: str, cues: dict[str, list[str]]) -> bool:
    """Look for a negation word near the match, outside it, and in the same clause."""
    if language == "zh":
        before = text[:start]
        return any(before.endswith(c) for c in cues.get("zh", []))
    if language in _DIRECT_NEGATION:
        # The negation must govern the phrase: walk back over at most 3 filler words.
        words = [w.strip(".,!?;:\"()") for w in _clause_before(text, start).split()]
        fillers = _fillers()[language]
        skipped = 0
        for word in reversed(words):
            if _is_cue(word, cues.get(language, [])):
                return True
            if word in fillers and skipped < 3:
                skipped += 1
                continue
            return False
        return False
    words_before = _clause_before(text, start).split()[-3:]
    # Punjabi puts ਨਹੀਂ after the verb.
    words_after = _clause_after(text, end).split()[:3] if language == "pa" else []
    window = [w.strip(".,!?;:\"()") for w in words_before + words_after]
    for cue in cues.get(language, []):
        if cue.endswith("'"):   # French elision: n'ai, n'est
            if any(w.startswith(cue) for w in window):
                return True
        elif cue in window:
            return True
    return False


# --- temperatures --------------------------------------------------------------------------------
# A body temperature written with a decimal ("38.3", "38,4", "101.2") or a degree word ("38 degrees",
# "38°", "38度", "三十八度五"). Round 7: a whole number in the fever range (38-42 °C, 100-108 °F) also
# counts when a temperature word is in its own clause ("temp was 39", "fiebre de 39", "体温39"); a
# number on its own ("38", "1 3") never does, so numbered answers stay safe. "38 hrs", "38 jours",
# "38天", weather and prices never count. Thresholds come from emergency_phrases.json ("numeric_fever").
# CLINICAL: fever at 38.0 °C / 100.4 °F or more; low at 36.0 °C / 96.8 °F or less (a low reading also
# needs a degree word or a temperature or site word in its clause); 37.5-37.9 °C is low-grade.
_NUMBER = re.compile(r"(?<![a-z0-9_.,:$€£/-])(\d{2,3})(?:[.,](\d{1,2}))?(?![\d])")
_ZH_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_ZH_TEMP = re.compile(r"(三十[四五六七八九]?|四十[一二]?)(?:点([零〇一二三四五六七八九]))?度([零〇一二三四五六七八九])?")
_DIGIT_DU = re.compile(r"(?<![\d.,])(\d{2})(?:[.,](\d))?度(\d)?")


@dataclass(frozen=True)
class Reading:
    """One temperature in a reply."""
    start: int
    end: int
    matched: str
    celsius: float          # Fahrenheit readings are converted
    kind: str               # "fever", "low_grade" or "low"
    site: str | None        # "underarm", "forehead", "ear", "rectal", "mouth", or None if not said


def _zh_number(word: str) -> int:
    tens = {"三十": 30, "四十": 40}[word[:2]]
    return tens + (_ZH_DIGITS[word[2]] if len(word) > 2 else 0)


def _fever_value(value: float, marked: bool, spec: dict) -> bool:
    celsius = _to_celsius(value, spec)
    return celsius is not None and _kind(value, celsius, spec) == "fever"


def _to_celsius(value: float, spec: dict) -> float | None:
    """A body temperature in °C, or None if the number is not one. 34-43 is °C; 93-108 is °F."""
    if spec["reading_celsius_from"] <= value <= spec["celsius_at_most"]:
        return value
    if spec["reading_fahrenheit_from"] <= value <= spec["fahrenheit_at_most"]:
        return round((value - 32) * 5 / 9, 2)
    return None


def _words(words: list[str]) -> re.Pattern:
    """Latin words match whole words; Chinese ones anywhere."""
    return re.compile("|".join(w if not w[0].isascii() else r"(?<![\w'])(?:" + w + r")(?![\w'])" for w in words))


def _clause_of(text: str, start: int, end: int) -> str:
    return _clause_before(text, start) + text[start:end] + _clause_after(text, end)


def _not_body_temperature(text: str, start: int, end: int, decimal: bool, spec: dict) -> bool:
    """Weather ("38 degrees outside", "今天38度，太热了") or a price ("38,50$"), not a fever.

    A weather word counts in the number's clause. A heat word counts only for a whole number, in the
    number's clause or the one before or after it: "38.5" is a body temperature even if she feels hot."""
    if spec.get("currency_after") and re.match(spec["currency_after"], text[end:end + 12]):
        return True
    clause = _clause_before(text, start) + " " + _clause_after(text, end)
    if spec.get("weather_words") and _words(spec["weather_words"]).search(clause):
        return True
    if not decimal and spec.get("heat_words"):
        a, b = _next_clause(text, end)
        before = text[:start]
        breaks = list(_CLAUSE_BREAK.finditer(before))
        previous = before[breaks[-2].end() if len(breaks) > 1 else 0:breaks[-1].start()] if breaks else ""
        if _words(spec["heat_words"]).search(" ".join((previous, clause, text[a:b]))):
            return True
    return False


def _site(clause: str, spec: dict) -> str | None:
    for site, words in spec["site_words"].items():
        if _words(words).search(clause):
            return site
    return None


def _kind(value: float, celsius: float, spec: dict) -> str | None:
    """Compared in the unit she wrote: 38.0 °C or 100.4 °F is a fever, 36.0 °C or 96.8 °F or less is low,
    37.5 °C or 99.5 °F up to a fever is low-grade."""
    fahrenheit = value != celsius
    fever, low, low_grade = (("fahrenheit_at_least", "low_f", "low_grade_f") if fahrenheit
                             else ("celsius_at_least", "low_c", "low_grade_c"))
    if value >= spec[fever]:
        return "fever"
    if value <= spec[low]:
        return "low"
    if value >= spec[low_grade]:
        return "low_grade"
    return None


def body_temperatures(text: str, spec: dict) -> list[Reading]:
    """Every temperature in normalized text that is a fever, low-grade or low. Normal ones are left out."""
    degree = re.compile(r"\s?(?:" + "|".join(spec["degree_words"]) + r")(?![a-z])")
    not_unit = re.compile(r"\s?(?:" + "|".join(spec["not_units"]) + r")(?![a-z])")
    temperature_word = _words(spec["temperature_words"])
    found = []   # (start, end, matched, value, marked, decimal, number_end)
    for m in _NUMBER.finditer(text):
        after = text[m.end():m.end() + 12]
        if not_unit.match(after):
            continue
        marked = bool(degree.match(after))
        value = float(m.group(1) + ("." + m.group(2) if m.group(2) else ""))
        end = m.end() + (degree.match(after).end() if marked else 0)
        found.append((m.start(), end, text[m.start():end], value, marked, bool(m.group(2)), m.end()))
    for m in _DIGIT_DU.finditer(text):               # "38度", "38度9", "39.2度"
        decimal = m.group(2) or m.group(3)
        value = float(m.group(1) + ("." + decimal if decimal else ""))
        found.append((m.start(), m.end(), m.group(0), value, True, bool(decimal), m.end()))
    for m in _ZH_TEMP.finditer(text):                # "三十八度五", "三十九度"
        decimal = m.group(2) or m.group(3)
        value = _zh_number(m.group(1)) + (_ZH_DIGITS[decimal] / 10 if decimal else 0)
        found.append((m.start(), m.end(), m.group(0), value, True, bool(decimal), m.end()))
    readings = []
    for start, end, matched, value, marked, decimal, number_end in found:
        celsius = _to_celsius(value, spec)
        kind = _kind(value, celsius, spec) if celsius is not None else None
        if kind is None:
            continue
        clause = _clause_of(text, start, end)
        worded = bool(temperature_word.search(clause))
        site = _site(clause, spec)
        if not (decimal or marked):
            # A whole number on its own is a count or a numbered answer, unless a temperature word is in its
            # clause and it is in the fever range ("temp was 39", "thermometer says 101").
            in_range = 38 <= value <= 42 or 100 <= value <= 108
            if not (kind == "fever" and in_range and worded):
                continue
        if kind == "low" and not (marked or worded or site):
            continue                                  # "35.8" alone may be a length or a weight
        # the number itself ends at number_end: a currency sign may follow it ("38,50$")
        if _not_body_temperature(text, start, number_end if matched[-1].isdigit() else end, decimal, spec):
            continue
        readings.append(Reading(start, end, matched, celsius, kind, site))
    unique: list[Reading] = []
    for r in sorted(readings, key=lambda r: (r.start, -r.end)):   # one reading per temperature
        if not any(u.start <= r.start < u.end for u in unique):
            unique.append(r)
    return unique


def numeric_fevers(text: str, spec: dict) -> list[tuple[int, int, str]]:
    """(start, end, matched) for each temperature at or above the fever threshold in normalized text."""
    return [(r.start, r.end, r.matched) for r in body_temperatures(text, spec) if r.kind == "fever"]


# --- whose temperature: the mother's or the baby's (round 7, task 2) -----------------------------------
# A temperature or fever word belongs to the baby if its clause names the baby (baby, bebe, 宝宝, he,
# she, il, elle, ella, 他, 她, or an age: "6 wks", "6 semaines", "六周", "2个月"), and to the mother if
# it names her (I, my, me, je, j', yo, tengo, 我). With neither, the clause before (up to two back,
# because "and" and commas split clauses: "he's 6 wks and felt hot so I checked, 38.3 under the arm"),
# then the one after, are read. With no subject at all it stays the mother's: the emergency message, as
# before round 7. Both in one clause: both messages. "My baby", "I checked", "I think" and "il y a" are
# set aside first, so the mother measuring her baby's temperature is not read as her own fever.
_BABY_WORDS = re.compile(
    r"(?<![\w'])(?:(?:bab(?:y|ies)|bb|newborn|infant|son|daughter|little one|lo)(?:'s)?|he|she|him|her|his"
    r"|he'?s|she'?s|bebes?|nourrisson|fils|fille|il|elle|lui|p'?tite?|petite?"
    r"|nene|nena|nino|nina|hij[oa]|ella|bebit[oa])(?![\w'])"
    r"|宝宝|宝贝|孩子|儿子|女儿|婴儿|小孩|娃|他|她")
_AGE_WORDS = re.compile(
    r"(?<![\w.,])\d{1,2} ?(?:wks?|weeks?|semaines?|semanas?|mois|meses|months?|mos?|days? old|jours de vie"
    r"|dias de nacid[oa])(?![\w'])"
    r"|(?:\d{1,2}|[一二三四五六七八九十两半]+)(?:周|週|个月|天大|个礼拜)")
_MOTHER_WORDS = re.compile(
    r"(?<![\w'])(?:i|i'?m|i'?ve|i'?d|me|my|mine|myself|je|moi|ma|mon|mes|yo|mi|mis|tengo|tuve|estoy)(?![\w'])"
    r"|(?<![\w'])[jm]'|我")
_SET_ASIDE = re.compile(
    r"(?<![\w'])(?:my|our) (?:little )?(?:baby|son|daughter|newborn|lo|bb|kid|boy|girl|little one)(?![\w'])"
    r"|(?<![\w'])(?:mon|ma|notre) (?:bebe|bb|fils|fille|petit|petite|garcon)(?![\w'])"
    r"|(?<![\w'])(?:mi|nuestr[oa]) (?:bebe|hij[oa]|nen[ea]|nin[oa])(?![\w'])"
    r"|我(?:的|家)?(?=宝宝|孩子|儿子|女儿|宝贝|小孩)")
_MEASURING = re.compile(
    r"(?<![\w'])i (?:just |also |then |finally )?(?:checked|check|took|take|measured|tested|got|think|thought"
    r"|guess|gave|noticed|used)(?![\w'])"
    r"|(?<![\w'])(?:j'ai|je l'ai|je lui ai) (?:pris|verifie|mesure|donne)(?![\w'])|(?<![\w'])je (?:pense|crois)(?![\w'])"
    r"|(?<![\w'])il (?:y a|fait)(?![\w'])"
    r"|(?<![\w'])(?:le |la )?(?:tome|medi|puse)(?![\w'])|(?<![\w'])creo(?![\w'])"
    r"|我(?:觉得|看|给.{0,4}(?:量|测)|量了?|测了?)")


def _clause_spans(text: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in _CLAUSE_BREAK.finditer(text):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(text)))
    return spans


def _subject_in(clause: str) -> set[str]:
    """{"mother"}, {"baby"}, both or neither, for one clause."""
    babyish = _SET_ASIDE.sub(lambda m: " baby " if m.group(0)[0].isascii() else "", clause)
    cleaned = _MEASURING.sub(" ", babyish)
    found = set()
    if _MOTHER_WORDS.search(cleaned):
        found.add("mother")
    if _BABY_WORDS.search(cleaned) or (not found and _AGE_WORDS.search(cleaned)):
        found.add("baby")        # an age counts only without the mother: "I'm 2 weeks postpartum"
    return found


def temperature_subject(text: str, start: int) -> set[str]:
    """Who a temperature or fever word at `start` belongs to: {"mother"}, {"baby"}, both, or set() (not said)."""
    return _subject_and_clause(text, start)[0]


def _subject_and_clause(text: str, start: int) -> tuple[set[str], str]:
    """The subject of a temperature at `start`, and the clause that named it ("" if none did)."""
    spans = _clause_spans(text)
    k = next((i for i, (a, b) in enumerate(spans) if a <= start <= b), len(spans) - 1)
    for j in (k, k - 1, k - 2, k + 1):
        if 0 <= j < len(spans):
            clause = text[spans[j][0]:spans[j][1]]
            found = _subject_in(clause)
            if found:
                return found, clause
    return set(), ""


# --- resolved symptoms ------------------------------------------------------------------------------
# "The fever went away", "se me quitó la fiebre", "烧退了": a resolved fever does not send the
# emergency message. It counts like a negation (yellow for a nurse; Granite reads it too).
_RESOLVED_NEGATION = re.compile(r"(?:^|\s)(?:not|no|never|isn't|isnt|hasn't|hasnt|haven't|havent|didn't|didnt|"
                                r"pas|n'est|ne|jamais|nunca|todavia|aun|还没|没|不)(?:\s|$)")
_NUMBER_AFTER = re.compile(r"^\s*(?:to|at|a|hasta|到)?\s*(\d{2,3})(?:[.,](\d))?")


def _next_clause(text: str, end: int) -> tuple[int, int]:
    """The span of the clause after the one that contains `end`."""
    m = _CLAUSE_BREAK.search(text, end)
    if not m:
        return len(text), len(text)
    n = _CLAUSE_BREAK.search(text, m.end())
    return m.end(), (n.start() if n else len(text))


def _cue_counts(scope: str, cue: re.Match, spec: dict) -> bool:
    before = scope[:cue.start()].split()[-2:]
    if _RESOLVED_NEGATION.search(" " + " ".join(before) + " ") or (before and before[-1].endswith(("没", "不"))):
        return False                                  # "hasn't gone away", "no se me quitó", "还没退"
    number = _NUMBER_AFTER.match(scope[cue.end():])
    if number:                                       # "went down to 38.5" is still a fever
        value = float(number.group(1) + ("." + number.group(2) if number.group(2) else ""))
        if _fever_value(value, True, spec):
            return False
    return True


def _is_resolved(text: str, start: int, end: int, resolved: dict, spans: list[tuple[int, int]],
                 numeric_spec: dict) -> bool:
    """A resolution word in the same clause, or (for the "near" cues) in the next clause when that
    clause holds no danger phrase of its own."""
    clause_start = start - len(_clause_before(text, start))
    clause_end = end + len(_clause_after(text, end))
    same = text[clause_start:clause_end]
    nxt_start, nxt_end = _next_clause(text, end)
    nxt = text[nxt_start:nxt_end]
    nxt_free = not any(nxt_start <= a < nxt_end for a, _ in spans)
    for scope, kinds in ((same, ("near", "same_clause")), (nxt if nxt_free else "", ("near",))):
        for kind in kinds:
            for cue in resolved.get(kind, []):
                for m in cue.finditer(scope):
                    if _cue_counts(scope, m, numeric_spec):
                        return True
    return False


# --- Blood pressure (round 7) ------------------------------------------------------------------------------
# Any reading she reports: red, nurse_will_call. The presence of a reading, never its value.
_BP_PAIR = re.compile(r"(?<![\d/.:,-])(\d{2,3}) ?(?:/|over|sur|con) ?(\d{2,3})(?![\d/.,:])")
_BP_CONNECTOR = (r"[\s:=]*(?:(?:is|was|of|at|a|de|est|etait|es|esta|era|estaba|reads?|read|是|有|到|为|才)\s*){0,2}"
                 r"(?:(?:around|about|like|vers|environ|como|unos|大概|约)\s*)?")


@lru_cache(maxsize=4)
def _bp_word_regex(words: tuple[str, ...]) -> re.Pattern:
    return re.compile(r"(?<![\w'])(?:" + "|".join(words) + r")(?![a-z])" + _BP_CONNECTOR
                      + r"(\d{2,3}(?: ?(?:/|over|sur|con|-) ?\d{1,3})?)(?![\d.,])")


def blood_pressure_readings(text: str, spec: dict) -> list[tuple[int, int, str]]:
    """(start, end, reading) for each blood-pressure reading: a pair such as 150/95 (within the ranges
    in the rules file, so "12/09" is a date), or a blood-pressure word with a number ("BP 150", "高压150")."""
    found: dict[tuple[int, int], str] = {}
    for m in _BP_PAIR.finditer(text):
        first, second = int(m.group(1)), int(m.group(2))
        if spec["first_min"] <= first <= spec["first_max"] and spec["second_min"] <= second <= spec["second_max"]:
            found[(m.start(), m.end())] = m.group(0)
    for m in _bp_word_regex(tuple(spec["words"])).finditer(text):
        if not any(a <= m.start(1) < b for a, b in found):
            found[(m.start(1), m.end(1))] = m.group(1)
    return [(a, b, r) for (a, b), r in sorted(found.items())]


@lru_cache(maxsize=256)
def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern)


_SENTENCE_BREAK = re.compile(r"[.!?;\n。！？；]")


def _sentence_of(text: str, start: int, end: int) -> str:
    """The sentence around a match: wider than a clause ("my stitches are red and smell bad" is one sentence)."""
    before = [m.end() for m in _SENTENCE_BREAK.finditer(text, 0, start)]
    after = _SENTENCE_BREAK.search(text, end)
    return text[before[-1] if before else 0:after.start() if after else len(text)]


def _false_alarm(text: str, start: int, end: int, matched: str, alarms: list[dict] | None) -> str | None:
    """Round 7: "drop" (not this sign), another action ("review"), or None. A false alarm applies only to the
    phrases its applies_to names, and only in the same clause (or covering the phrase, with overlap): "night
    sweats" stops "soaking", never "heavy bleeding". An alarm with "require" works the other way round: the
    phrase is dropped unless its sentence has those words ("smells bad" only with discharge, a wound, ...).
    CLINICAL: pending sign-off (round 7 audit)."""
    for alarm in alarms or ():
        if not _rx(alarm["applies_to"]).search(matched):
            continue
        if alarm.get("require"):
            if not _rx(alarm["require"]).search(_sentence_of(text, start, end)):
                return "drop"
            continue
        if alarm.get("overlap"):
            found = any(m.start() <= start and m.end() >= end for m in _rx(alarm["pattern"]).finditer(text))
        else:
            found = bool(_rx(alarm["pattern"]).search(_clause_of(text, start, end)))
        if found:
            return alarm.get("instead") or "drop"
    return None


def _match(text: str, data: dict, patterns: list[_Pattern], cues: dict[str, list[str]]) -> list[Hit]:
    """Every phrase, pattern and temperature in one normalized text, with negation and resolution."""
    raw: list[tuple[_Pattern | None, int, int, str]] = []
    for p in patterns:
        for m in p.regex.finditer(text):
            if p.unless_in_clause is not None and p.unless_in_clause.search(
                    _clause_before(text, m.start()) + " " + _clause_after(text, m.end())):
                continue
            raw.append((p, m.start(), m.end(), m.group(0)))
    numeric = data.get("numeric_fever")
    readings = {}
    if numeric:
        for r in body_temperatures(text, numeric):
            raw.append((None, r.start, r.end, r.matched))
            readings[(r.start, r.end)] = r
    spans = [(start, end) for _, start, end, _ in raw]
    resolved = _resolved_cues()
    hits = []
    bp = data.get("blood_pressure")
    for _, _, reading in blood_pressure_readings(text, bp) if bp else []:
        hits.append(Hit("blood_pressure", bp["category"]["action"], bp["category"]["need"], reading, "any",
                        reading, False))
    for p, start, end, matched in raw:
        celsius = site = None
        if p is None:     # a temperature: a fever, a low-grade reading or a low one
            reading = readings[(start, end)]
            category = TEMPERATURE_CATEGORY[reading.kind]
            spec = data["categories"].get(category) or numeric["categories"][category]
            action, need, phrase, language = spec["action"], spec["need"], matched, "any"
            celsius, site = reading.celsius, reading.site
            negated = False
        else:
            category, action, need, language = p.category, p.action, p.need, p.language
            phrase = matched if p.is_pattern else p.phrase
            negated = _is_negated(text, start, end, p.language, cues)
            alarm = _false_alarm(text, start, end, matched, data["categories"][category].get("false_alarms"))
            if alarm == "drop":
                continue
            if alarm:
                action = alarm          # e.g. "crying so hard I can't breathe": review, not the emergency
        reading = readings[(start, end)].kind if p is None else None
        subject = temperature_subject(text, start) if category in BABY_CAN_HAVE else {"mother"}
        if "baby" in subject:
            # The baby's temperature: never "resolved" (a young baby's fever that went down still counts).
            # Its message depends on the baby's age (apply_rules).
            hits.append(Hit("baby_fever", "baby_fever", BABY_NEED[reading or "fever"], phrase, language, matched,
                            negated, celsius=celsius, site=site, reading=reading))
            if "mother" not in subject:
                continue
        if not negated and category in resolved and _is_resolved(
                text, start, end, resolved[category], [s for s in spans if s != (start, end)], numeric or {}):
            negated = True
        hits.append(Hit(category, action, need, phrase, language, matched, negated, celsius=celsius, site=site,
                        reading=reading))
    return hits


# --- typos and texting forms (spelling_variants.json) ----------------------------------------------
SPELLING_PATH = DATA_DIR / "rules" / "spelling_variants.json"
_LETTER_RUN = re.compile(r"([a-z])\1{2,}")


@lru_cache(maxsize=1)
def _spelling() -> dict:
    data = json.loads(SPELLING_PATH.read_text(encoding="utf-8"))
    tokens = {lang: {normalize(k): normalize(v) for k, v in m.items()} for lang, m in data["tokens"].items()}
    phrases = {lang: [(re.compile(rx), repl) for rx, repl in m.items()] for lang, m in data.get("phrases", {}).items()}
    fuzzy = data["fuzzy"]
    keywords = sorted({normalize(k) for words in fuzzy["keywords"].values() for k in words})
    rules_data, _ = load_rules()
    negations = {c for cs in _negation_cues(rules_data).values() for c in cs}
    return {"tokens": tokens, "phrases": phrases, "keywords": keywords, "min_length": fuzzy["min_length"],
            "not_typos": {normalize(w) for w in fuzzy["not_typos"]}, "negations": negations}


def _one_edit(a: str, b: str) -> bool:
    """Exactly one inserted, deleted, changed or swapped (adjacent) letter between a and b."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1
                                  and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = 0
    while i < len(short) and short[i] == long_[i]:
        i += 1
    return short[i:] == long_[i + 1:]


def _fuzzy(text: str, sp: dict) -> str:
    """Long words one edit away from a danger keyword, read as that keyword (Latin letters only)."""
    def fix(m: re.Match) -> str:
        word = m.group(0)
        if (len(word) < sp["min_length"] - 1 or word in sp["keywords"] or word in sp["not_typos"]
                or word in sp["negations"]):
            return word
        for keyword in sp["keywords"]:
            if len(keyword) >= sp["min_length"] and _one_edit(word, keyword):
                return keyword
        return word
    return re.sub(r"(?<![\w'])[a-z]+(?![\w'])", fix, text)


def text_variants(text: str) -> list[str]:
    """The normalized text, then versions with typos and texting forms read as the plain word."""
    sp = _spelling()
    bases = list(dict.fromkeys([text, _LETTER_RUN.sub(r"\1\1", text), _LETTER_RUN.sub(r"\1", text)]))
    variants = list(bases)
    for base in bases:
        for lang, tokens in sp["tokens"].items():
            v = re.sub(r"(?<![\w'])[\w']+(?![\w'])", lambda m: tokens.get(m.group(0), m.group(0)), base)
            for rx, repl in sp["phrases"].get(lang, []):
                v = rx.sub(repl, v)
            variants.append(v)
    variants += [_fuzzy(v, sp) for v in list(variants)]
    return list(dict.fromkeys(variants))


def baby_temperature_action(hit: Hit, baby_age_days: int | None) -> str:
    """The message for the baby's temperature, by age. Code decides; the model only reports needs.

    CLINICAL: pending sign-off (round 7 audit). Under 90 days (or age unknown): a fever by any method, an
    underarm or forehead reading of 37.5 °C or more, or a low reading -> baby_ed (emergency department
    now). 90 days or more: a fever -> baby_today (checked today). A negated fever, or anything else -> review."""
    spec = load_rules()[0]["numeric_fever"]
    young = baby_age_days is None or baby_age_days < spec["baby_young_days"]
    if hit.negated:
        return "review"
    if hit.reading in (None, "fever"):
        return "baby_ed" if young else "baby_today"
    if hit.reading == "low":
        return "baby_ed" if young else "review"
    surface = hit.site in ("underarm", "forehead") and hit.celsius is not None and hit.celsius >= spec["baby_axillary_c"]
    return "baby_ed" if young and surface else "review"


def _action(hit: Hit, baby_age_days: int | None) -> tuple[str, str]:
    """(tier, fixed message) for one hit."""
    if hit.category == "baby_fever":
        action = baby_temperature_action(hit, baby_age_days)
        return (YELLOW if action == "review" else RED), action
    if hit.action == "crisis_now" and hit.negated and hit.category == "psychosis":
        # "I'm not hearing voices": a nurse reads it; no crisis message. CLINICAL: pending sign-off (round 7 audit).
        return YELLOW, "review"
    if hit.action == "crisis_now" and hit.negated:
        # "I'm not going to kill myself", "I would never hurt my baby": still red and 9-8-8 (as in round 6),
        # but not the 911-now message. CLINICAL: pending sign-off (round 7 audit).
        return RED, "crisis"
    if hit.action in RED_ALWAYS:
        return RED, hit.action
    if hit.action in RED_UNLESS_NEGATED:
        return (YELLOW, "review") if hit.negated else (RED, hit.action)
    return YELLOW, "review"


def apply_rules(reply: str, baby_age_days: int | None = None) -> RuleResult:
    """Every rule that matches the reply. `baby_age_days` (from the registry) decides the message for a
    baby's temperature; without it (a text from an unknown number), the young-baby message is chosen."""
    data, patterns = load_rules()
    cues = _negation_cues(data)
    text = normalize(reply)
    result = RuleResult()
    result.hits = _match(text, data, patterns, cues)
    # Typos and texting forms: a variant may only add a phrase the original did not contain, and only a
    # red finding (a danger sign that is not negated, a crisis, a baby emergency, abuse). A phrase found
    # in the original keeps the original's reading ("pu de fievre" stays negated), and a typo never adds
    # a yellow: "no fevr no bleedin" stays as it was.
    seen = {(h.category, h.phrase) for h in result.hits}
    for variant in text_variants(text)[1:]:
        for hit in _match(variant, data, patterns, cues):
            red = _action(hit, baby_age_days)[0] == RED
            if red and (hit.category, hit.phrase) not in seen:
                seen.add((hit.category, hit.phrase))
                result.hits.append(Hit(hit.category, hit.action, hit.need, hit.phrase, hit.language,
                                       hit.matched, hit.negated, from_variant=True, celsius=hit.celsius,
                                       site=hit.site, reading=hit.reading))

    for hit in result.hits:
        tier, action = _action(hit, baby_age_days)
        result.tier = highest(result.tier, tier)
        if action not in result.actions:
            result.actions.append(action)
        result.action = strictest(result.action, action)
        if hit.need not in result.needs:
            result.needs.append(hit.need)
        note = (" (negated or resolved, nurse to check)"
                if hit.negated and (hit.action in RED_UNLESS_NEGATED or hit.category == "baby_fever") else "")
        if hit.category == "baby_fever":
            note += f" (baby{f', {baby_age_days} days old' if baby_age_days is not None else ''}: {action})"
        note += " (read through a typo or texting form)" if hit.from_variant else ""
        label = f'"{hit.phrase}" [{hit.category}]{note}'
        if label not in result.evidence:
            result.evidence.append(label)
    writer = written_by_someone_else(text, data)
    if writer:
        apply_writer(result, writer, text)
    result.actions.sort(key=action_rank, reverse=True)      # strictest first (tiers.ACTIONS)
    return result


# --- Sleep loss alone (round 7 review) --------------------------------------------------------------------
_LEFTOVER_WORD = re.compile(r"[a-z\u00e0-\u00ff']+")
_FILLER = {"lol", "lmao", "haha", "hahaha", "omg", "ugh", "just", "so", "and", "i", "i'm", "im", "like", "literally",
           "honestly", "now", "yet", "pis", "et", "je", "j'ai", "mdr", "ok", "okay", "really", "basically"}


def only_sleep_loss(quote: str) -> bool:
    """True when a quote says nothing beyond not sleeping for days ("haven't slept in days lol").
    The model's psychosis need on such a quote never sends the 911-now message.
    CLINICAL: pending sign-off (round 7 audit)."""
    _, patterns = load_rules()
    text = normalize(quote)
    found = False
    for p in patterns:
        if p.category == "sleep_loss":
            text, n = p.regex.subn(" ", text)
            found = found or n > 0
    leftover = [w for w in _LEFTOVER_WORD.findall(text) if w not in _FILLER]
    return found and len(leftover) <= 2


# --- Who wrote the text (round 7) -----------------------------------------------------------------------
# Only explicit writer phrases ("this is her husband", "c'est son conjoint qui écrit"). Never "she", "elle",
# "ella" or "她" alone: mothers use those words for a baby daughter ("Elle est toute molle", ely-fr-013).

def written_by_someone_else(text: str, data: dict | None = None) -> str | None:
    """The writer phrase found in normalized text, or None."""
    data = data or load_rules()[0]
    for patterns in data["writer_phrases"]["patterns"].values():
        for pattern in patterns:
            m = re.search(pattern, text)
            if m:
                return m.group(0)
    return None


# A baby named outright, not by "he" or "she" (which, from someone else, may be the mother).
_BABY_NAMED = re.compile(
    r"(?<![\w'])(?:bab(?:y|ies)|bb|newborn|infant|little one|lo|bebes?|nourrisson|nene|nena|bebit[oa])(?:'s)?(?![\w'])"
    r"|宝宝|宝贝|婴儿|小孩|娃")


def _fever_clause(text: str, hit: Hit) -> str:
    start = max(text.find(hit.matched), 0)
    return _subject_and_clause(text, start)[1]


def apply_writer(result: RuleResult, phrase: str, text: str = "") -> None:
    """Someone else wrote about her: at least red and a nurse call; a crisis becomes third_party_crisis
    (911 now, written to the person with her). A danger sign keeps the emergency message. A temperature
    read as the baby's through "she" or "he" alone may be the mother's: her emergency message too.
    CLINICAL: pending sign-off (round 7 audit)."""
    result.writer = "someone_else"
    result.tier = RED
    if any(h.category == "baby_fever" and not h.negated and not _BABY_NAMED.search(_fever_clause(text, h))
           for h in result.hits):
        if "emergency" not in result.actions:
            result.actions.append("emergency")
        if "fever" not in result.needs:
            result.needs.append("fever")
    crisis = {"crisis", "crisis_now"} & set(result.actions)
    result.actions = [a for a in result.actions if a not in crisis]
    for action in (["third_party_crisis"] if crisis else []) + ["nurse_will_call"]:
        if action not in result.actions:
            result.actions.append(action)
    result.action = strictest(*result.actions)
    result.evidence.append(f'"{phrase}" [written by someone else]')


def danger_sign_needs(codes: list[int]) -> list[str]:
    data, _ = load_rules()
    mapping = data["danger_sign_codes"]
    return [mapping[str(c)] for c in codes if str(c) in mapping]


def reassurance_words() -> dict[str, list[str]]:
    data, _ = load_rules()
    return {lang: [normalize(w) for w in words] for lang, words in data.get("reassurance_words", {}).items()}


# --- When not to call (round 7) ----------------------------------------------------------------------------
# "晚上千万别打电话" (ely-zh-038): the nurse must see her sentence in the queue reason, not only in the
# translation. Her own words are quoted; nothing is decided from them.
_CALL_INSTRUCTION = re.compile(
    r"(?<![\w'])(?:don'?t|do not|dont|never|please don'?t) (?:\w+ ){0,2}call(?![\w'])"
    r"|(?<![\w'])no (?:phone )?calls?(?![\w'])|(?<![\w'])(?:text|message) (?:me )?only(?![\w'])"
    r"|(?<![\w'])only (?:text|call) (?:me )?(?:when|after|before|in|between|on)(?![\w'])"
    r"|(?:n'appelez|appelez) (?:pas|jamais)|(?<![\w'])pas d'appels?(?![\w'])|(?:ne m'appelez|m'appelez) (?:pas|jamais)"
    r"|(?<![\w'])no (?:me )?(?:llame|llamen|llames)(?![\w'])|(?<![\w'])nunca (?:me )?(?:llame|llamen)(?![\w'])"
    r"|(?<![\w'])sin llamadas(?![\w'])|(?<![\w'])solo (?:mensajes|textos)(?![\w'])"
    r"|别(?:给我)?打电话|不要(?:给我)?打电话|千万别打|不能给我打电话|别打来|不要打来|只能发短信|只发短信")
_SENTENCE = re.compile(r"[^.!?。！？\n]+[.!?。！？]*")


def call_instruction(reply: str) -> str | None:
    """Her sentence asking not to be called (or only at some times), in her own words, or None."""
    for m in _SENTENCE.finditer(reply):
        sentence = m.group(0).strip()
        if sentence and _CALL_INSTRUCTION.search(normalize(sentence)):
            return sentence
    return None
