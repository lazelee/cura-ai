"""Edinburgh Postnatal Depression Scale, scored by code (never by the AI).

Scoring follows the published instructions: items 1, 2 and 4 score 0-3 from
the first option to the last; items 3 and 5-10 are reverse scored, 3-0.
Mothers answer each item with the option number 1-4 in the original order.

Safety rule: any answer to item 10 (thoughts of self-harm) other than
"never" (option 4, score 0) is red, at once, whatever the total.

Wording: the EPDS text is copyright the Royal College of Psychiatrists and is
loaded from a git-ignored local file. See data/epds/epds_items.example.json.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..config import DATA_DIR, get_settings
from ..tiers import GREEN, RED, YELLOW

FORWARD_ITEMS = {1, 2, 4}
REVERSE_ITEMS = {3, 5, 6, 7, 8, 9, 10}
SELF_HARM_ITEM = 10
ITEM_COUNT = 10

EPDS_DIR = DATA_DIR / "epds"


def score_item(item: int, option: int) -> int:
    if item not in FORWARD_ITEMS | REVERSE_ITEMS:
        raise ValueError(f"EPDS item must be 1-10, got {item}")
    if option not in (1, 2, 3, 4):
        raise ValueError(f"EPDS option must be 1-4, got {option}")
    return option - 1 if item in FORWARD_ITEMS else 4 - option


@dataclass
class EpdsResult:
    answered: dict[int, int] = field(default_factory=dict)  # item -> score
    total: int | None = None                                # only when all 10 answered
    complete: bool = False
    tier: str = GREEN
    self_harm_positive: bool = False
    evidence: list[str] = field(default_factory=list)


def evaluate(answers: dict[int, int]) -> EpdsResult:
    """answers maps item number -> option chosen (1-4)."""
    clinical = get_settings().clinical
    result = EpdsResult()
    for item, option in sorted(answers.items()):
        result.answered[item] = score_item(item, option)

    if SELF_HARM_ITEM in result.answered and result.answered[SELF_HARM_ITEM] > 0:
        result.self_harm_positive = True
        result.tier = RED
        result.evidence.append(f"EPDS question 10 (self-harm) answered option {answers[SELF_HARM_ITEM]}, not 'never'")

    if len(result.answered) == ITEM_COUNT:
        result.complete = True
        result.total = sum(result.answered.values())
        if result.total >= clinical.epds_red_at:
            result.tier = RED
            result.evidence.append(f"EPDS total {result.total} (red at {clinical.epds_red_at} or more)")
        elif result.total >= clinical.epds_yellow_at:
            if result.tier != RED:
                result.tier = YELLOW
            result.evidence.append(f"EPDS total {result.total} (yellow at {clinical.epds_yellow_at} or more)")
    return result


@dataclass(frozen=True)
class EpdsWording:
    items: dict[int, dict]
    citation: str
    is_placeholder: bool

    def prompt(self, item: int, language: str) -> str:
        entry = self.items[item]
        question = entry["question"].get(language) or entry["question"]["en"]
        options = entry["options"].get(language) or entry["options"]["en"]
        lines = [f"{item}/10 {question}"] + [f"{i} {text}" for i, text in enumerate(options, start=1)]
        return "\n".join(lines)


def load_wording(directory: Path = EPDS_DIR) -> EpdsWording:
    """Prefer the licensed local file; fall back to placeholders."""
    local = directory / "epds_items.local.json"
    path = local if local.exists() else directory / "epds_items.example.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    items = {entry["item"]: entry for entry in data["items"]}
    if sorted(items) != list(range(1, ITEM_COUNT + 1)):
        raise ValueError(f"{path.name} must define EPDS items 1-10")
    return EpdsWording(items=items, citation=data.get("citation", ""), is_placeholder=not local.exists())
