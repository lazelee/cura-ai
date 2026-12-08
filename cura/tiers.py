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
# Round 7: baby_ed (the baby to the emergency department now) and baby_today (the baby checked today);
# crisis_now (911 now: psychosis, a plan or intent, harm to the baby) and third_party_crisis (someone else
# wrote about her). CLINICAL: pending sign-off (round 7 audit).
ACTIONS = ("baby_emergency", "crisis_now", "third_party_crisis", "crisis", "emergency",
           "baby_ed", "baby_today", "nurse_call", "neutral_call", "nurse_will_call", "review")
# Sent at once when they apply: one 911 message, then the baby's message, then 9-8-8 (immediate_messages).
IMMEDIATE_ORDER = ("baby_emergency", "crisis_now", "third_party_crisis", "emergency", "baby_ed", "baby_today",
                   "crisis")
# The messages that tell her to call 911 now. Never two for one reply.
NINE_ONE_ONE = ("baby_emergency", "crisis_now", "third_party_crisis", "emergency")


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
    """The safety templates to send at once, never two 911 texts for one reply:
    - at most one 911 message, the strictest: the baby's (baby_emergency), the crisis ones (crisis_now,
      third_party_crisis) or the mother's (emergency);
    - then the baby's own message (baby_ed, else baby_today), unless the baby 911 message went: the
      mother's emergency message is about her, so a sick baby still gets its own (both have a fever);
    - then 9-8-8 if crisis applies, unless crisis_now (which names 9-8-8) or third_party_crisis (written
      to someone else) went."""
    actions = set(actions)
    out = [a for a in NINE_ONE_ONE if a in actions][:1]
    if "baby_emergency" not in out:
        out += [a for a in ("baby_ed", "baby_today") if a in actions][:1]
    if "crisis" in actions and not {"crisis_now", "third_party_crisis"} & set(out):
        out.append("crisis")
    return out
