"""Dashboard display fixes: local times and waiting against the demo clock, the prototype banner,
translations that only repeat her text, and demo stories that can't be played twice. Display only."""

import os
import re
import tempfile
from datetime import datetime, timezone

import pytest

from cura import clock, queue, scenarios
from cura.db import connect
from cura.web import create_app
from cura.web.display import local_time, since, waited


@pytest.fixture
def web():
    """A Flask test client and a connection to the same file-backed demo database."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    conn = connect(tmp.name)
    scenarios.setup(conn)
    app = create_app(db_path=tmp.name)
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client, conn
    conn.close()
    os.unlink(tmp.name)


# --- 1. waiting and local times ------------------------------------------------------------------------

def test_waiting_reads_in_minutes_against_the_demo_clock(web):
    client, conn = web
    clock.set_now(conn, datetime(2026, 12, 9, 15, 7, tzinfo=timezone.utc))      # 10:07 AM Toronto
    queue.escalate(conn, scenarios.SARAH, "yellow", "Test item")
    clock.set_now(conn, datetime(2026, 12, 9, 15, 25, tzinfo=timezone.utc))     # 10:25 AM Toronto
    conn.commit()
    page = client.get("/").get_data(as_text=True)
    assert "18 min" in page and "since 10:07 AM" in page
    assert "2026-12-09 15:07" not in page


@pytest.mark.parametrize("minutes,text", [(0, "0 min"), (18, "18 min"), (60, "1 h"), (125, "2 h 5 min"),
                                          (24 * 60, "1 day"), (3 * 24 * 60 + 7, "3 days")])
def test_waited(minutes, text):
    now = datetime(2026, 12, 9, 15, 25, tzinfo=timezone.utc)
    start = datetime.fromtimestamp(now.timestamp() - minutes * 60, tz=timezone.utc)
    assert waited(clock.iso(start), now) == text


def test_local_time_and_since():
    now = datetime(2026, 12, 9, 15, 25, tzinfo=timezone.utc)
    assert local_time("2026-12-09T15:07:00+00:00") == "Wed Dec 9, 10:07 AM"
    assert local_time("2026-12-09T15:07:00+00:00", "time") == "10:07 AM"
    assert local_time("2026-12-09T15:07:00+00:00", "date") == "Wed Dec 9, 2026"
    assert since("2026-12-09T15:07:00+00:00", now) == "since 10:07 AM"
    assert since("2026-12-08T15:07:00+00:00", now) == "since Tue Dec 8, 10:07 AM"
    assert local_time(None) == "—"


@pytest.mark.parametrize("url", ["/", "/unmatched", "/demo", f"/mother/{scenarios.LUCIA}"])
def test_no_page_shows_a_raw_utc_timestamp(web, url):
    client, conn = web
    scenarios.play(conn, scenarios.LUCIA)
    conn.commit()
    page = client.get(url).get_data(as_text=True)
    assert not re.search(r"20\d\d-\d\d-\d\d[ T]\d\d:\d\d", page)


def test_the_item_page_shows_local_times(web):
    client, conn = web
    scenarios.play(conn, scenarios.LUCIA)
    conn.commit()
    item_id = queue.open_item(conn, scenarios.LUCIA)["id"]
    page = client.get(f"/item/{item_id}").get_data(as_text=True)
    assert not re.search(r"20\d\d-\d\d-\d\d[ T]\d\d:\d\d", page)
    assert "Wed Dec 9, 10:" in page
