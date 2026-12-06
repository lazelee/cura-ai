"""The demo stories, scripted so the demo and the end-to-end tests run the same way.

Interim stories while the AI stories are being added (see the 3.7 work item):
1. Mei (Mandarin, week 2): no danger signs; mood answers 3, 3, 4, 4 (GAD-2 = 4,
   PHQ-2 = 6), item 9 "Not at all"; then, in mixed Traditional Chinese and English,
   that she keeps crying. -> red, "your nurse will call you".
2. Lucía (Spanish, day 3) writes that she is bleeding heavily. -> the emergency message.
3. Sarah (English, week 4): no danger signs, every mood answer "Not at all", all well.
   -> green, thanks, no queue item.
4. Camille (French, month 3): mood answers 2, 1, 1, 1, then item 9 "Several days".
   -> 9-8-8 at once.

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

SARAH, CAMILLE, LUCIA, MEI = "M001", "M011", "M021", "M031"

# Mood screen options (1-4: Not at all .. Nearly every day), items 1-5. Scored by code in triage/phq.py.
MOOD_MEI = [3, 3, 4, 4, 1]          # GAD-2 = 4, PHQ-2 = 6, item 9 "Not at all"
MOOD_SARAH = [1, 1, 1, 1, 1]        # all "Not at all"
MOOD_CAMILLE = [2, 1, 1, 1, 2]      # item 9 "Several days"
MEI_TEXT = "我一直哭, can't sleep, 吃不下東西"

STORIES: dict[str, list[str]] = {
    MEI: ["0", *map(str, MOOD_MEI), MEI_TEXT],
    LUCIA: ["Tengo sangrado abundante, empapo una toalla cada hora"],
    SARAH: ["0", *map(str, MOOD_SARAH), "All good, baby is feeding well"],
    CAMILLE: list(map(str, MOOD_CAMILLE)),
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
    for mother_id in (SARAH, MEI, LUCIA, CAMILLE):
        play(conn, mother_id)
