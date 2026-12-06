"""The demo stories, scripted so the demo and the end-to-end tests run the same way.

Interim stories while the mood screen is being replaced (see the 3.6 and 3.7 work items):
1. Mei (Mandarin, week 2) answers the screen with high scores and writes that she
   keeps crying. -> red, "your nurse will call you".
2. Lucía (Spanish, day 3) writes that she is bleeding heavily. -> the emergency message.
3. Sarah (English, week 4) answers everything and says all is well. -> green, thanks.
4. Camille (French, month 3) answers the self-harm question with "sometimes". -> 9-8-8 at once.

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

# EPDS options chosen (1-4, in the original order). Scored by code in triage/epds.py.
EPDS_HIGH_NO_SELF_HARM = [3, 3, 1, 3, 2, 1, 2, 1, 1, 4]   # total 22, question 10 "never"
EPDS_LOW = [1, 1, 4, 1, 4, 4, 4, 4, 4, 4]                 # total 0
EPDS_CAMILLE = [2, 2, 2, 2, 3, 2, 3, 2, 3, 2]             # question 10 "sometimes"

STORIES: dict[str, list[str]] = {
    MEI: ["0", *map(str, EPDS_HIGH_NO_SELF_HARM), "我一直哭，吃不下东西"],
    LUCIA: ["Tengo sangrado abundante, empapo una toalla cada hora"],
    SARAH: ["0", *map(str, EPDS_LOW), "All good, baby is feeding well"],
    CAMILLE: list(map(str, EPDS_CAMILLE)),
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
