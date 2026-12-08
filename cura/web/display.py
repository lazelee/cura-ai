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
    or "datetime" (Wed Dec 9, 10:07 AM)."""
    dt = _parse(value)
    if dt is None:
        return "—"
    local = clock.to_local(dt)
    date = f"{local:%a %b} {local.day}"
    if style == "time":
        return _clock_time(local)
    if style == "date":
        return f"{date}, {local.year}"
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


def register(app) -> None:
    app.add_template_filter(local_time, "local_time")
    app.add_template_filter(waited, "waited")
    app.add_template_filter(since, "since")
    app.add_template_test(adds_something, "adds_to")
