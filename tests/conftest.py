import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["CURA_AI_MODE"] = "offline"  # tests never call a live model

from cura import clock, scenarios, templates  # noqa: E402
from cura.db import connect, init_db  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def conn():
    c = connect(":memory:")
    init_db(c)
    clock.set_now(c, scenarios.DEMO_START)
    yield c
    c.close()


@pytest.fixture
def demo(conn):
    """The full demo setup: 40 mothers imported, welcomes and today's check-ins sent."""
    scenarios.setup(conn)
    return conn


def messages(conn, mother_id, direction="out"):
    return conn.execute("SELECT * FROM messages WHERE mother_id = ? AND direction = ? ORDER BY id",
                        (mother_id, direction)).fetchall()


def last_out(conn, mother_id):
    return messages(conn, mother_id)[-1]


# Values for the fields gateway.send_template fills at send time, at their longest realistic length
# (a next opening more than 6 days away names the date), so length tests check the worst case.
SAMPLE_FIELDS = {
    "en": {"read_by": "Wednesday, September 30 at 8:30 a.m.", "next_open": "Wednesday, September 30 at 8:30 a.m.",
           "birth_date": "September 30"},
    "fr": {"read_by": "mercredi 30 septembre à 8 h 30", "next_open": "mercredi 30 septembre à 8 h 30",
           "birth_date": "30 septembre"},
    "es": {"read_by": "el miércoles 30 de septiembre a las 8:30",
           "next_open": "el miércoles 30 de septiembre a las 8:30", "birth_date": "30 de septiembre"},
    "zh": {"read_by": "9月30日（周三）上午8:30", "next_open": "9月30日（周三）上午8:30", "birth_date": "9月30日"},
}


def render(key, language, **fields):
    """templates.render with sample values for the send-time fields."""
    return templates.render(key, language, **{**SAMPLE_FIELDS.get(language, SAMPLE_FIELDS["en"]), **fields})
