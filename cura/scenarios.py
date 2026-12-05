"""The demo stories, scripted so the demo and the end-to-end tests run the same way.

1. Harpreet (Punjabi, week 2) answers the EPDS with high scores, then writes that
   she can't stop crying and isn't eating. -> red, "your nurse will call you".
2. Mariam (Arabic, day 3) writes in her own words that a pad fills with blood
   every hour. -> red, the emergency message within seconds.
3. Jing (Mandarin, week 4) answers everything and says all is well. -> green, thanks.
4. Sarah (English, month 3) answers EPDS question 10 with "sometimes".
   -> red, the 9-8-8 message at once, top of the queue.

All people and numbers are fictional.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from . import clock, gateway, schedule
from .config import DATA_DIR
from .db import init_db
from .registry import import_csv

DEMO_START = datetime(2026, 12, 9, 9, 0, tzinfo=clock.local_tz())
REGISTRY = DATA_DIR / "synthetic" / "mothers.csv"

HARPREET, MARIAM, JING, SARAH = "M011", "M031", "M021", "M001"

# EPDS options chosen (1-4, in the original order). Scored by code in triage/epds.py.
EPDS_HIGH_NO_SELF_HARM = [3, 3, 1, 3, 2, 1, 2, 1, 1, 4]   # total 22, question 10 "never"
EPDS_LOW = [1, 1, 4, 1, 4, 4, 4, 4, 4, 4]                 # total 0
EPDS_SARAH = [2, 2, 2, 2, 3, 2, 3, 2, 3, 2]               # question 10 "sometimes"

STORIES: dict[str, list[str]] = {
    HARPREET: ["0", *map(str, EPDS_HIGH_NO_SELF_HARM), "ਮੈਂ ਰੋਣਾ ਬੰਦ ਨਹੀਂ ਕਰ ਸਕਦੀ ਅਤੇ ਖਾਣਾ ਨਹੀਂ ਖਾ ਰਹੀ"],
    MARIAM: ["الفوطة تمتلئ بالدم كل ساعة"],
    JING: ["0", *map(str, EPDS_LOW), "一切都好，宝宝也很好"],
    SARAH: list(map(str, EPDS_SARAH)),
}


def setup(conn: sqlite3.Connection, registry: Path = REGISTRY) -> str:
    """Fresh database, demo clock, registry imported, welcome texts and today's check-ins sent."""
    init_db(conn)
    clock.set_now(conn, DEMO_START)
    report = import_csv(conn, registry, actor="N-01")
    schedule.tick(conn)                       # welcome texts
    schedule.advance_and_tick(conn, hours=1)  # 10:00: today's check-ins go out
    return report.summary()


def phone_of(conn: sqlite3.Connection, mother_id: str) -> str:
    return conn.execute("SELECT phone FROM mothers WHERE id = ?", (mother_id,)).fetchone()["phone"]


def play(conn: sqlite3.Connection, mother_id: str) -> None:
    phone = phone_of(conn, mother_id)
    for text in STORIES[mother_id]:
        clock.advance(conn, minutes=1)
        gateway.receive(conn, phone, text)


def play_all(conn: sqlite3.Connection) -> None:
    for mother_id in (JING, HARPREET, MARIAM, SARAH):
        play(conn, mother_id)
