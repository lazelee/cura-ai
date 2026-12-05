"""Triage tiers. The order matters: tiers are combined by taking the highest."""

from __future__ import annotations

GREEN, YELLOW, RED = "green", "yellow", "red"
_ORDER = {GREEN: 0, YELLOW: 1, RED: 2}
TIERS = (GREEN, YELLOW, RED)


def rank(tier: str) -> int:
    try:
        return _ORDER[tier]
    except KeyError:
        raise ValueError(f"unknown tier: {tier!r}") from None


def highest(*tiers: str | None) -> str:
    """Escalate only: the result is never lower than any input."""
    present = [t for t in tiers if t]
    if not present:
        return GREEN
    return max(present, key=rank)
