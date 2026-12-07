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
from ..tiers import GREEN, RED, YELLOW, highest, strictest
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


@dataclass
class RuleResult:
    tier: str = GREEN
    action: str | None = None   # the strictest of `actions` (order in tiers.ACTIONS), or None
    actions: list[str] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)
    hits: list[Hit] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)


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


# --- numeric fever -------------------------------------------------------------------------------
# A temperature at or above the threshold, written with a decimal ("38.3", "38,4", "101.2") or a
# degree word ("38 degrees", "38°", "38度", "三十八度五"). "38 hrs", "38 jours", "38天" and 37.x never
# count. Thresholds come from emergency_phrases.json ("numeric_fever"). # CLINICAL
_NUMBER = re.compile(r"(?<![\w.,:$€£/-])(\d{2,3})(?:[.,](\d{1,2}))?(?![\d])")
_ZH_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_ZH_TEMP = re.compile(r"(三十[五六七八九]|四十[一二]?|四十)(?:点([零〇一二三四五六七八九]))?度([零〇一二三四五六七八九])?")
_DIGIT_DU = re.compile(r"(?<![\d.,])(\d{2})(?:[.,](\d))?度(\d)?")


def _zh_number(word: str) -> int:
    tens = {"三十": 30, "四十": 40}[word[:2]]
    return tens + (_ZH_DIGITS[word[2]] if len(word) > 2 else 0)


def _fever_value(value: float, marked: bool, spec: dict) -> bool:
    if spec["celsius_at_least"] <= value <= spec["celsius_at_most"]:
        return True
    return spec["fahrenheit_at_least"] <= value <= spec["fahrenheit_at_most"]


def _words(words: list[str]) -> re.Pattern:
    """Latin words match whole words; Chinese ones anywhere."""
    return re.compile("|".join(w if not w[0].isascii() else r"(?<![\w'])(?:" + w + r")(?![\w'])" for w in words))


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


def numeric_fevers(text: str, spec: dict) -> list[tuple[int, int, str]]:
    """(start, end, matched) for each temperature at or above the fever threshold in normalized text."""
    degree = re.compile(r"\s?(?:" + "|".join(spec["degree_words"]) + r")(?![a-z])")
    not_unit = re.compile(r"\s?(?:" + "|".join(spec["not_units"]) + r")(?![a-z])")
    found = []
    for m in _NUMBER.finditer(text):
        after = text[m.end():m.end() + 12]
        if not_unit.match(after):
            continue
        marked = bool(degree.match(after))
        if not (m.group(2) or marked):
            continue                                  # "38" alone: hours, days, a count...
        value = float(m.group(1) + ("." + m.group(2) if m.group(2) else ""))
        if _fever_value(value, marked, spec):
            end = m.end() + (degree.match(after).end() if marked else 0)
            found.append((m.start(), end, text[m.start():end], bool(m.group(2)), m.end()))
    for m in _DIGIT_DU.finditer(text):               # "38度", "38度9", "39.2度"
        decimal = m.group(2) or m.group(3)
        value = float(m.group(1) + ("." + decimal if decimal else ""))
        if _fever_value(value, True, spec):
            found.append((m.start(), m.end(), m.group(0), bool(decimal), m.end()))
    for m in _ZH_TEMP.finditer(text):                # "三十八度五", "三十九度"
        decimal = m.group(2) or m.group(3)
        value = _zh_number(m.group(1)) + (_ZH_DIGITS[decimal] / 10 if decimal else 0)
        if _fever_value(value, True, spec):
            found.append((m.start(), m.end(), m.group(0), bool(decimal), m.end()))
    # the number itself ends at number_end: a currency sign may follow it ("38,50$")
    found = [(a, b, t) for a, b, t, decimal, number_end in found
             if not _not_body_temperature(text, a, number_end if t[-1].isdigit() else b, decimal, spec)]
    unique = []
    for hit in sorted(found, key=lambda h: (h[0], -h[1])):   # one hit per temperature
        if not any(a <= hit[0] < b for a, b, _ in unique):
            unique.append(hit)
    return unique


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
    if numeric:
        for start, end, matched in numeric_fevers(text, numeric):
            raw.append((None, start, end, matched))
    spans = [(start, end) for _, start, end, _ in raw]
    fever = data["categories"]["fever"]
    resolved = _resolved_cues()
    hits = []
    for p, start, end, matched in raw:
        if p is None:     # a temperature
            category, action, need, phrase, language = "fever", fever["action"], fever["need"], matched, "any"
            negated = False
        else:
            category, action, need, language = p.category, p.action, p.need, p.language
            phrase = matched if p.is_pattern else p.phrase
            negated = _is_negated(text, start, end, p.language, cues)
        if not negated and category in resolved and _is_resolved(
                text, start, end, resolved[category], [s for s in spans if s != (start, end)], numeric or {}):
            negated = True
        hits.append(Hit(category, action, need, phrase, language, matched, negated))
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


def apply_rules(reply: str) -> RuleResult:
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
            red = hit.action in ("baby_emergency", "crisis", "nurse_call") or (hit.action == "emergency" and not hit.negated)
            if red and (hit.category, hit.phrase) not in seen:
                seen.add((hit.category, hit.phrase))
                result.hits.append(Hit(hit.category, hit.action, hit.need, hit.phrase, hit.language,
                                       hit.matched, hit.negated, from_variant=True))

    for hit in result.hits:
        if hit.action in ("baby_emergency", "crisis"):
            tier, action = RED, hit.action
        elif hit.action == "emergency":
            tier, action = (YELLOW, "review") if hit.negated else (RED, "emergency")
        elif hit.action == "nurse_call":
            tier, action = RED, "nurse_call"
        else:
            tier, action = YELLOW, "review"
        result.tier = highest(result.tier, tier)
        if action not in result.actions:
            result.actions.append(action)
        result.action = strictest(result.action, action)
        if hit.need not in result.needs:
            result.needs.append(hit.need)
        note = " (negated or resolved, nurse to check)" if hit.negated and hit.action == "emergency" else ""
        note += " (read through a typo or texting form)" if hit.from_variant else ""
        label = f'"{hit.phrase}" [{hit.category}]{note}'
        if label not in result.evidence:
            result.evidence.append(label)
    return result


def danger_sign_needs(codes: list[int]) -> list[str]:
    data, _ = load_rules()
    mapping = data["danger_sign_codes"]
    return [mapping[str(c)] for c in codes if str(c) in mapping]


def reassurance_words() -> dict[str, list[str]]:
    data, _ = load_rules()
    return {lang: [normalize(w) for w in words] for lang, words in data.get("reassurance_words", {}).items()}
