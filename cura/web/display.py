"""Display helpers for the dashboard templates, registered as Jinja filters in the app factory.

Timestamps are stored in UTC (ISO strings). The dashboard shows them in the health unit's local time,
and measures waiting against the demo clock (clock.now), never the wall clock. Display only: nothing
here changes stored data.
"""

from __future__ import annotations

import re
from datetime import datetime

from cura import clock


def _parse(value: str | datetime | None) -> datetime | None:
    if not value:
        return None
    try:
        return clock.parse(value) if isinstance(value, str) else value
    except ValueError:
        return None


def _clock_time(dt: datetime) -> str:
    """10:07 AM (no leading zero on the hour, on every platform)."""
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"


def local_time(value: str | datetime | None, style: str = "datetime") -> str:
    """A stored UTC timestamp in local time. style: "time" (10:07 AM), "date" (Wed Dec 9, 2026),
    "day" (Wed Dec 9), or "datetime" (Wed Dec 9, 10:07 AM)."""
    dt = _parse(value)
    if dt is None:
        return "—"
    local = clock.to_local(dt)
    date = f"{local:%a %b} {local.day}"
    if style == "time":
        return _clock_time(local)
    if style == "date":
        return f"{date}, {local.year}"
    if style == "day":
        return date
    return f"{date}, {_clock_time(local)}"


def waited(value: str | datetime | None, now: datetime) -> str:
    """How long since a stored timestamp, against the demo clock: "18 min", "2 h 5 min", "3 days"."""
    dt = _parse(value)
    if dt is None:
        return "—"
    minutes = max(0, int((now - dt).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 24 * 60:
        hours, mins = divmod(minutes, 60)
        return f"{hours} h {mins} min" if mins else f"{hours} h"
    days = minutes // (24 * 60)
    return f"{days} day" if days == 1 else f"{days} days"


def since(value: str | datetime | None, now: datetime) -> str:
    """The local time a wait started: "since 10:07 AM" today, otherwise with the date."""
    dt = _parse(value)
    if dt is None:
        return ""
    if clock.to_local(dt).date() == clock.to_local(now).date():
        return "since " + local_time(dt, "time")
    return "since " + local_time(dt)


_TRAILING = re.compile(r"[\s.!?…。！？]+$")


def _plain(text: str) -> str:
    return _TRAILING.sub("", " ".join(text.split()).casefold())


def adds_something(translation: str | None, original: str | None) -> bool:
    """False when a translation only repeats her text ("1" -> "1", "All good" -> "All good."):
    ignoring case, spaces and final punctuation. Display only; the stored translation is unchanged."""
    if not translation:
        return False
    return _plain(translation) != _plain(original or "")


# ---------------------------------------------------------------------------
# Plain-language reason display mapping (section 4.4)
# Stored text stays unchanged; this is display only.
# ---------------------------------------------------------------------------

_REASON_MAP: list[tuple[str, str]] = [
    ("Self-harm", "Said she has thoughts of not being here"),
    ("Crisis", "Needs crisis support right now"),
    ("Baby emergency", "Baby needs emergency care"),
    ("Baby needs emergency care", "Baby needs emergency care"),
    ("Harm-to-baby", "Concern about baby's safety"),
    ("Possible postpartum psychosis", "Signs that need urgent mental health attention"),
    ("Reported by someone else", "A family member or other person reached out about her"),
    ("Blood pressure reading", "Reported a blood pressure reading"),
    ("Baby needs a check today", "Baby may need to be seen today"),
    ("Danger sign", "Wrote about a danger sign"),
    ("EPDS by phone", "EPDS given by phone"),
    ("Safety at home", "Safety concern at home — discreet mode may apply"),
    ("safety at home", "Safety concern at home — discreet mode may apply"),
    ("Possible safety concern", "Possible safety concern"),
    ("possible safety concern", "Possible safety concern"),
    ("Mood screen: PHQ-2 =", None),   # handled below
    ("FYI: her own words", "Wrote a message; nothing urgent found"),
    ("FYI: message sent", "Wrote a message; nothing urgent found"),
    ("Phone screen due", "Phone screen due"),
    ("Nurse override", None),   # keep as-is
]

_PHQ_LABELS = {
    "PHQ-2": "low mood",
    "GAD-2": "anxiety",
    "EPDS": "postnatal depression",
    "PHQ-9 item 9": "thoughts of self-harm",
}


def plain_reason(text: str | None) -> str:
    """Human-readable version of the stored reason text. Display only."""
    if not text:
        return "—"
    # Mood screen: "Mood screen: PHQ-2 = 6, GAD-2 = 4"  →  "Mood questions: high score for ..."
    if text.startswith("Mood screen:"):
        parts = []
        for chunk in text.replace("Mood screen:", "").split(","):
            chunk = chunk.strip()
            for key, label in _PHQ_LABELS.items():
                if chunk.startswith(key):
                    try:
                        score_part = chunk.split("=")[1].strip()
                        score_str = score_part.split()[0]
                        score = int(score_str)
                        # Max score for PHQ-2 and GAD-2 subscales is 6; item 9 max is 3
                        max_score = 3 if "item 9" in key else 6
                        parts.append(f"high score for {label} ({score} of {max_score})")
                    except (IndexError, ValueError):
                        parts.append(f"high score for {label}")
                    break
            else:
                if chunk:
                    parts.append(chunk)
        if parts:
            return "Mood questions: " + " and ".join(parts)
    for prefix, mapped in _REASON_MAP:
        if mapped and text.startswith(prefix):
            # Append any trailing detail (e.g. "; also wrote…")
            rest = text[len(prefix):]
            return mapped + (f" — {rest.lstrip('; ').strip()}" if rest.strip("; ") else "")
    return text


# ---------------------------------------------------------------------------
# Outcome labels for display
# ---------------------------------------------------------------------------

_OUTCOME_LABELS = {
    "reached_ok": "Spoke with her, nothing more needed",
    "reached_followup": "Spoke with her, follow-up booked",
    "referred_emergency": "Advised emergency care",
    "referred_crisis": "Connected her with crisis support",
    "referred_provider": "Referred to her doctor, midwife or mental-health service",
    "no_answer": "Couldn't reach her",
    "left_message": "Left a message",
}


def outcome_label(key: str | None) -> str:
    """Human-readable outcome for display."""
    if not key:
        return "—"
    return _OUTCOME_LABELS.get(key, key.replace("_", " ").capitalize())


def register(app) -> None:
    app.add_template_filter(local_time, "local_time")
    app.add_template_filter(waited, "waited")
    app.add_template_filter(since, "since")
    app.add_template_filter(plain_reason, "plain_reason")
    app.add_template_filter(outcome_label, "outcome_label")
    app.add_template_test(adds_something, "adds_to")
