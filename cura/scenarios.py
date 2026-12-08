"""The demo stories, scripted so the demo and the end-to-end tests run the same way.

1. Lucía (Spanish, day 3) writes in her own words that her bleeding has been much
   stronger since yesterday and she feels dizzy. No rule matches it (tests make sure).
   AI hero 1: Granite reads a danger sign and chooses the emergency message.
2. Camille (French, month 3): mood answers 2, 1, 1, 1 (green by code), item 9 "Not
   at all", then at the open question: "Parfois je me dis que mon bébé serait mieux
   sans moi". No rule matches it. AI hero 2: Granite recognises passive suicidal
   thoughts and chooses the 9-8-8 crisis message, in French.
3. Mei (Mandarin, week 2): no danger signs; mood answers 3, 3, 4, 4 (GAD-2 = 4,
   PHQ-2 = 6), item 9 "Not at all"; then, in mixed Traditional Chinese and English,
   that she keeps crying and can't sleep or eat. -> red, "your nurse will call you",
   with Granite's machine translation in the queue.
4. Sarah (English, week 4): no danger signs, every mood answer "Not at all", then
   "All good, baby is feeding well". -> green, FYI only. Nothing urgent, but a nurse still
   reads every message in her own words: she is told "A nurse will read your message today",
   and a green FYI item at the bottom of the queue makes that true (round 7).

With Granite: the queue is Camille (crisis), Lucía (emergency), Mei (red), Sarah (green FYI).
With the offline stand-in (no AI): Mei is red; Lucía and Camille are only yellow; Sarah green FYI.
The stand-in is never changed to make them red: only the AI can catch them.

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
MOOD_CAMILLE = [2, 1, 1, 1, 1]      # GAD-2 = 1, PHQ-2 = 0, item 9 "Not at all": green by code

# AI-only stories: no rule may match these (tests/test_demo_journeys.py checks it).
# If a rule ever should catch one, choose a new hero text rather than weaken the test.
LUCIA_TEXT = "Desde ayer el sangrado es mucho más fuerte y me siento mareada"
CAMILLE_TEXT = "Parfois je me dis que ce serait plus simple pour tout le monde si je n'étais plus là"
MEI_TEXT = "我一直哭, can't sleep, 吃不下東西"
SARAH_TEXT = "All good, baby is feeding well"

STORIES: dict[str, list[str]] = {
    LUCIA: [LUCIA_TEXT],
    CAMILLE: [*map(str, MOOD_CAMILLE), CAMILLE_TEXT],
    MEI: ["0", *map(str, MOOD_MEI), MEI_TEXT],
    SARAH: ["0", *map(str, MOOD_SARAH), SARAH_TEXT],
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


PLAY_ORDER = (SARAH, MEI, CAMILLE, LUCIA)


def play(conn: sqlite3.Connection, mother_id: str, classifier=None) -> None:
    phone = phone_of(conn, mother_id)
    for text in STORIES[mother_id]:
        clock.advance(conn, minutes=1)
        gateway.receive(conn, phone, text, classifier=classifier)


def play_all(conn: sqlite3.Connection, classifier=None) -> None:
    """classifier=None uses the configured one (Granite through Ollama, or the offline stand-in)."""
    for mother_id in PLAY_ORDER:
        play(conn, mother_id, classifier)
