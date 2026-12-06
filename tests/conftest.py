import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["CURA_AI_MODE"] = "offline"  # tests never call a live model

from cura import clock, scenarios  # noqa: E402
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
