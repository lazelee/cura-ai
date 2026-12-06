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
_SPACED = {"en", "fr", "es", "pa", "ar"}
_WHOLE_WORDS = {"en", "fr", "es"}   # these match whole words at both ends
# A word boundary: space, punctuation, or a Chinese character ("我想kill myself" mixes with no space).
_SEP = r"[\s.,!?;:\"'()\[\]\-،؟।。，！？\u3000-\u303f\u3400-\u9fff\uff00-\uffef]"
# On the right, a hyphen does not end a word: "baby is blue-eyed" is not "baby is blue".
_SEP_RIGHT = r"[\s.,!?;:\"'()\[\]،؟।。，！？\u3000-\u303f\u3400-\u9fff\uff00-\uffef]"
# Words that may sit between a negation and the phrase it negates ("no signs of fever").
_NEGATION_FILLERS = {
    "en": ("have", "has", "had", "having", "got", "a", "an", "any", "the", "much", "more", "really", "been",
           "signs", "sign", "symptoms", "of"),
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
    r"[,.;!?،؛。，；！？]"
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


def apply_rules(reply: str) -> RuleResult:
    data, patterns = load_rules()
    cues = _negation_cues(data)
    text = normalize(reply)
    result = RuleResult()

    for p in patterns:
        for m in p.regex.finditer(text):
            if p.unless_in_clause is not None and p.unless_in_clause.search(
                    _clause_before(text, m.start()) + " " + _clause_after(text, m.end())):
                continue
            negated = _is_negated(text, m.start(), m.end(), p.language, cues)
            phrase = m.group(0) if p.is_pattern else p.phrase
            result.hits.append(Hit(p.category, p.action, p.need, phrase, p.language, m.group(0), negated))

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
        note = " (negated, nurse to check)" if hit.negated and hit.action == "emergency" else ""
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
