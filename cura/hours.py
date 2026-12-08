"""When nurses read messages, and how to say it in each language.

The hours are settings (config.Settings: nurse_days, nurse_open, nurse_close, holidays), placeholders
until the health unit confirms them. Times are local (CURA_TIMEZONE, America/Toronto by default).
Callers pass the demo clock's time (clock.now(conn)), never the wall clock.

Messages that make a promise about time have two versions: one for business hours ("A nurse will
read your message today") and one for after hours ("Our nurses are off now and will read this on
Monday at 8:30 a.m."). Safety messages are never delayed for quiet hours; only their wording changes.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from . import clock
from .config import get_settings

WEEKDAYS = {
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "fr": ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"),
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
    "zh": ("周一", "周二", "周三", "周四", "周五", "周六", "周日"),
}
MONTHS = {
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December"),
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
           "octobre", "novembre", "décembre"),
    "es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
           "octubre", "noviembre", "diciembre"),
}
TODAY = {"en": "today", "fr": "aujourd'hui", "es": "hoy", "zh": "今天"}
# A next opening further away than this names the date too ("Monday, January 4 at 8:30 a.m."),
# so a weekday name alone is never ambiguous.
WEEKDAY_ONLY_WITHIN = timedelta(days=6)


def _lang(language: str) -> str:
    return language if language in WEEKDAYS else "en"


def is_open(when: datetime) -> bool:
    """Are nurses reading messages at this moment?"""
    s = get_settings()
    local = clock.to_local(when)
    return (local.weekday() in s.nurse_days and local.date() not in s.holidays
            and s.nurse_open <= local.time().replace(tzinfo=None) < s.nurse_close)


def next_open(when: datetime) -> datetime:
    """The next time nurses start reading (local time). If they are reading now, `when` itself."""
    if is_open(when):
        return clock.to_local(when)
    s = get_settings()
    local = clock.to_local(when)
    day = local.date()
    for _ in range(400):
        if day.weekday() in s.nurse_days and day not in s.holidays:
            opening = datetime.combine(day, s.nurse_open, tzinfo=clock.local_tz())
            if opening > local:
                return opening
        day += timedelta(days=1)
    raise ValueError("no nurse working day in the next 400 days: check nurse_days and CURA_HOLIDAYS")


def format_time(t: time, language: str) -> str:
    """8:30 a.m. / 8 h 30 / 8:30 / 上午8:30."""
    lang = _lang(language)
    if lang == "fr":
        return f"{t.hour} h {t.minute:02d}" if t.minute else f"{t.hour} h"
    if lang == "es":
        return f"{t.hour}:{t.minute:02d}"
    h12 = t.hour % 12 or 12
    if lang == "zh":
        part = "上午" if t.hour < 12 else ("中午" if t.hour == 12 else "下午")
        return f"{part}{h12}:{t.minute:02d}"
    clock_text = f"{h12}:{t.minute:02d}" if t.minute else f"{h12}"
    return f"{clock_text} {'a.m.' if t.hour < 12 else 'p.m.'}"


def format_date(d: date, language: str) -> str:
    """December 4 / 4 décembre / 4 de diciembre / 12月4日 (no year)."""
    lang = _lang(language)
    if lang == "zh":
        return f"{d.month}月{d.day}日"
    if lang == "fr":
        return f"{'1er' if d.day == 1 else d.day} {MONTHS['fr'][d.month - 1]}"
    if lang == "es":
        return f"{d.day} de {MONTHS['es'][d.month - 1]}"
    return f"{MONTHS['en'][d.month - 1]} {d.day}"


def next_open_text(when: datetime, language: str) -> str:
    """The next opening, localized: "Monday at 8:30 a.m." / "lundi à 8 h 30" / "el lunes a las 8:30" /
    "周一上午8:30". Written to follow "on" / "until" in English, and to stand alone in the others."""
    lang = _lang(language)
    opening = next_open(when)
    weekday = WEEKDAYS[lang][opening.weekday()]
    t = format_time(opening.time(), lang)
    far = opening - clock.to_local(when) > WEEKDAY_ONLY_WITHIN
    if lang == "fr":
        return f"{weekday} {format_date(opening.date(), 'fr')} à {t}" if far else f"{weekday} à {t}"
    if lang == "es":
        article = "a la" if opening.hour == 1 else "a las"
        day = f"{weekday} {format_date(opening.date(), 'es')}" if far else weekday
        return f"el {day} {article} {t}"
    if lang == "zh":
        return f"{format_date(opening.date(), 'zh')}（{weekday}）{t}" if far else f"{weekday}{t}"
    return f"{weekday}, {format_date(opening.date(), 'en')} at {t}" if far else f"{weekday} at {t}"


def read_by_text(when: datetime, language: str) -> str:
    """When a nurse will read a message sent now: "today" while open, else the next opening."""
    return TODAY[_lang(language)] if is_open(when) else next_open_text(when, language)


def _day_range(days: tuple[int, ...], lang: str) -> str:
    names = WEEKDAYS[lang]
    ordered = sorted(set(days))
    contiguous = ordered == list(range(ordered[0], ordered[-1] + 1)) if ordered else False
    if contiguous and len(ordered) > 2:
        first, last = names[ordered[0]], names[ordered[-1]]
        return {"en": f"{first} to {last}", "fr": f"du {first} au {last}", "es": f"de {first} a {last}",
                "zh": f"{first}至{last}"}[lang]
    joined = {"en": ", ", "fr": ", ", "es": ", ", "zh": "、"}[lang]
    return joined.join(names[d] for d in ordered)


def hours_text(language: str) -> str:
    """"Monday to Friday, 8:30 a.m. to 4:30 p.m." in the mother's language."""
    s = get_settings()
    lang = _lang(language)
    days = _day_range(s.nurse_days, lang)
    start, end = format_time(s.nurse_open, lang), format_time(s.nurse_close, lang)
    if lang == "fr":
        return f"{days}, de {start} à {end}"
    if lang == "es":
        return f"{days}, de {start} a {end}"
    if lang == "zh":
        return f"{days}{start}至{end}"
    return f"{days}, {start} to {end}"
