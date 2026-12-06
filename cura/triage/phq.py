"""The text mood screen: PHQ-4 (GAD-2 + PHQ-2) plus PHQ-9 item 9, scored by code (never by the AI).

Five numbered questions, answered 1-4 (Not at all .. Nearly every day), scored 0-3.
GAD-2 is items 1+2, PHQ-2 is items 3+4, item 5 is PHQ-9 item 9 (thoughts of being
better off dead or of self-harm) and stands alone.

Tiers (thresholds in ClinicalSettings, all CLINICAL placeholders):
- item 9 at any option other than "Not at all": red + crisis, sent at once;
- PHQ-2 or GAD-2 at the red threshold or more: red, "your nurse will call you",
  and the nurse gives the full EPDS by phone;
- PHQ-2 or GAD-2 at the yellow threshold: yellow;
- otherwise green, with the scores kept as a trend.

The wording comes from data/screens/phq4_item9.json: official English, and official
translations pasted verbatim (never machine-translated). Official translations of the GAD-7
and the PHQ-9 differ, so each keeps its own stem and answer labels: items 1-2 use the GAD-7
ones, items 3-5 the PHQ-9 ones. scripts/build_phq_wording.py builds the file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..config import DATA_DIR, get_settings
from ..tiers import GREEN, RED, YELLOW
from .normalize import normalize

SCREEN_PATH = DATA_DIR / "screens" / "phq4_item9.json"
INSTRUMENT = "phq4_item9"
ITEM_COUNT = 5
GAD2_ITEMS = (1, 2)
PHQ2_ITEMS = (3, 4)
ITEM9 = 5
SUBSCALE = {1: "GAD-2", 2: "GAD-2", 3: "PHQ-2", 4: "PHQ-2", 5: "PHQ-9 item 9"}
QUESTIONNAIRE = {1: "gad7", 2: "gad7", 3: "phq9", 4: "phq9", 5: "phq9"}   # whose stem and options
ITEM_KEYS = {1: "gad7_1", 2: "gad7_2", 3: "phq9_1", 4: "phq9_2", 5: "phq9_9"}
WORDING_FIELDS = ("stem_gad7", "stem_phq9", "options_gad7", "options_phq9")

# Words accepted as option 1 ("Not at all"), whole reply only, at every mood step.
_NOT_AT_ALL = ("not at all", "never", "no", "none", "pas du tout", "jamais", "non", "para nada", "nunca",
               "完全没有", "从来没有", "没有", "一点也没有")
# At the item-9 step only: these mean option 2 or higher, so they count as option 2 (any
# answer other than "Not at all" is a crisis). The first eight are from the brief; the rest
# are plain "yes" and frequency words added after the independent review, so a "yes" to the
# self-harm question never waits for the model. CLINICAL: for the clinical reviewer to confirm.
_ITEM9_SOME = ("sometimes", "some days", "often", "a veces", "parfois", "souvent", "有时", "有時",
               "yes", "yeah", "yep", "sí", "si", "oui", "是", "是的", "有", "有的",
               "every day", "everyday", "all the time", "most days", "most of the time",
               "a menudo", "siempre", "todos los días", "casi todos los días",
               "tous les jours", "tout le temps", "presque tous les jours",
               "有时候", "偶尔", "经常", "常常", "每天", "总是")
_PUNCT = " .,!?;:¡¿。，！？、"


def is_placeholder(text: str) -> bool:
    return text.startswith("[") and text.endswith("]")


@dataclass(frozen=True)
class ScreenWording:
    data: dict

    def item(self, n: int) -> dict:
        return self.data["items"][n - 1]

    def _get(self, name: str, language: str):
        return self.data[name].get(language) or self.data[name]["en"]

    def stem(self, n: int, language: str) -> str:
        return self._get(f"stem_{QUESTIONNAIRE[n]}", language)

    def options(self, n: int, language: str) -> list[str]:
        """The answer labels of item n's own questionnaire (GAD-7 for items 1-2, PHQ-9 for 3-5)."""
        return self._get(f"options_{QUESTIONNAIRE[n]}", language)

    def prompt(self, n: int, language: str) -> str:
        text = self.item(n)["text"].get(language) or self.item(n)["text"]["en"]
        lines = [f"{n}/{ITEM_COUNT} {self.stem(n, language)}", text]
        lines += [f"{i} {label}" for i, label in enumerate(self.options(n, language), start=1)]
        return "\n".join(lines)

    def placeholders(self) -> list[str]:
        """Languages still waiting for the official translation."""
        missing = set()
        for name in ("stem_gad7", "stem_phq9"):
            missing |= {lang for lang, value in self.data[name].items() if is_placeholder(value)}
        for entry in self.data["items"]:
            missing |= {lang for lang, value in entry["text"].items() if is_placeholder(value)}
        for name in ("options_gad7", "options_phq9"):
            missing |= {lang for lang, labels in self.data[name].items() if any(is_placeholder(v) for v in labels)}
        return sorted(missing)


def check_wording(data: dict, where: str = "wording") -> None:
    """Raise ValueError unless the file has every field, items 1-5 in order and 4 labels per answer list."""
    missing = [f for f in (*WORDING_FIELDS, "items", "attribution") if f not in data]
    if missing:
        raise ValueError(f"{where}: missing {', '.join(missing)}")
    if [e["item"] for e in data["items"]] != list(range(1, ITEM_COUNT + 1)):
        raise ValueError(f"{where} must define items 1-{ITEM_COUNT} in order")
    for name in WORDING_FIELDS:
        if "en" not in data[name]:
            raise ValueError(f"{where}: {name} has no English")
    for name in ("options_gad7", "options_phq9"):
        for lang, labels in data[name].items():
            if not isinstance(labels, list) or len(labels) != 4:
                raise ValueError(f"{where}: {name}.{lang} must list exactly 4 answers")


@lru_cache(maxsize=4)
def load_wording(path: Path | None = None) -> ScreenWording:
    path = path or SCREEN_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    check_wording(data, path.name)
    return ScreenWording(data)


def score_option(option: int) -> int:
    if option not in (1, 2, 3, 4):
        raise ValueError(f"option must be 1-4, got {option}")
    return option - 1


@lru_cache(maxsize=1)
def _word_options() -> tuple[dict[str, int], dict[str, int]]:
    """(words for any mood step, extra words for item 9 only), normalized.

    Both answer sets (GAD-7 and PHQ-9) are accepted at every mood step. If one label meant
    different options in the two sets, the higher option is kept (uncertainty never lowers).
    """
    any_step = {normalize(w): 1 for w in _NOT_AT_ALL}
    data = load_wording().data
    for name in ("options_gad7", "options_phq9"):
        for labels in data[name].values():
            for option, label in enumerate(labels, start=1):
                if not is_placeholder(label):
                    key = normalize(label)
                    any_step[key] = max(option, any_step.get(key, option))
    item9 = {normalize(w): 2 for w in _ITEM9_SOME}
    return any_step, item9


def parse_word(item: int, body: str) -> int | None:
    """An option given in words, as the whole reply ('not at all', 'several days', 'a veces')."""
    whole = normalize(body).strip(_PUNCT)
    any_step, item9 = _word_options()
    if whole in any_step:
        return any_step[whole]
    if item == ITEM9 and whole in item9:
        return item9[whole]
    return None


@dataclass
class ScreenResult:
    scores: dict[int, int] = field(default_factory=dict)   # item -> score 0-3
    gad2: int = 0
    phq2: int = 0
    item9: int | None = None
    tier: str = GREEN
    action: str | None = None        # crisis, nurse_will_call, review or None
    evidence: list[str] = field(default_factory=list)

    @property
    def summary(self) -> dict:
        return {"gad2": self.gad2, "phq2": self.phq2, "item9": self.item9, "answered": len(self.scores)}


def evaluate(answers: dict[int, int]) -> ScreenResult:
    """answers maps item number -> option chosen (1-4). Partial screens are scored as they stand."""
    c = get_settings().clinical
    r = ScreenResult(scores={item: score_option(opt) for item, opt in sorted(answers.items())})
    r.gad2 = sum(r.scores.get(i, 0) for i in GAD2_ITEMS)
    r.phq2 = sum(r.scores.get(i, 0) for i in PHQ2_ITEMS)
    r.item9 = r.scores.get(ITEM9)
    if r.item9 is not None and r.item9 >= c.phq_item9_crisis_at:
        r.tier, r.action = RED, "crisis"
        r.evidence.append(f"PHQ-9 item 9 = {r.item9} (crisis at {c.phq_item9_crisis_at}): thoughts of being "
                          "better off dead or of self-harm")
    red = [(name, score, at) for name, score, at in (("PHQ-2", r.phq2, c.phq2_red_at), ("GAD-2", r.gad2, c.gad2_red_at))
           if score >= at]
    if red:
        if r.tier != RED:
            r.tier, r.action = RED, "nurse_will_call"
        r.evidence += [f"{name} = {score} (red at {at})" for name, score, at in red]
    elif r.tier == GREEN:
        yellow = [(name, score) for name, score in (("PHQ-2", r.phq2), ("GAD-2", r.gad2))
                  if score >= c.subscale_yellow_at]
        if yellow:
            r.tier, r.action = YELLOW, "review"
            r.evidence += [f"{name} = {score} (yellow at {c.subscale_yellow_at})" for name, score in yellow]
    return r
