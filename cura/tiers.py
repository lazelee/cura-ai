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


# Fixed messages, strictest first. Defined once; rules, pipeline, conversation and queue import it.
ACTIONS = ("baby_emergency", "crisis", "emergency", "nurse_call", "neutral_call", "nurse_will_call", "review")
# Sent at once, in this order, when they apply: the 911 message first, then the 9-8-8 message.
IMMEDIATE_ORDER = ("baby_emergency", "emergency", "crisis")


def action_rank(action: str | None) -> int:
    """Higher is stricter. None (no fixed message) ranks lowest."""
    if action is None:
        return 0
    try:
        return len(ACTIONS) - ACTIONS.index(action)
    except ValueError:
        raise ValueError(f"unknown action: {action!r}") from None


def strictest(*actions: str | None) -> str | None:
    present = [a for a in actions if a]
    return max(present, key=action_rank) if present else None


def immediate_messages(actions) -> list[str]:
    """The safety templates to send at once: at most one 911 message, then 9-8-8 if it applies."""
    actions = set(actions)
    out = [a for a in ("baby_emergency", "emergency") if a in actions][:1]
    if "crisis" in actions:
        out.append("crisis")
    return out
