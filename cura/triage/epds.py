"""Edinburgh Postnatal Depression Scale scoring, kept for the EPDS the nurse gives by phone.

The EPDS is no longer sent by text (written permission would be needed). When the
text mood screen is red, the nurse gives the EPDS by phone and records only the
total and whether question 10 was positive (queue.record_epds_result).

Scoring follows the published instructions: items 1, 2 and 4 score 0-3 from
the first option to the last; items 3 and 5-10 are reverse scored, 3-0.
Mothers answer each item with the option number 1-4 in the original order.

Safety rule: any answer to item 10 (thoughts of self-harm) other than
"never" (option 4, score 0) is red, at once, whatever the total.

The EPDS wording is copyright the Royal College of Psychiatrists; it is not stored here.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..config import get_settings
from ..tiers import GREEN, RED, YELLOW

FORWARD_ITEMS = {1, 2, 4}
REVERSE_ITEMS = {3, 5, 6, 7, 8, 9, 10}
SELF_HARM_ITEM = 10
ITEM_COUNT = 10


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
