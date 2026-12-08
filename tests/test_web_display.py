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
    """A Flask test client and a connection to the same file-backed demo database.
    The client is signed in as N-01 so protected routes are reachable."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    conn = connect(tmp.name)
    scenarios.setup(conn)
    app = create_app(db_path=tmp.name)
    app.config["TESTING"] = True
    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess["nurse_id"] = "N-01"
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
    page = client.get("/queue").get_data(as_text=True)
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


# --- 2. the prototype banner ---------------------------------------------------------------------------

def _contrast(fg: str, bg: str) -> float:
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    a, b = lum(fg), lum(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def test_the_banner_is_a_sticky_warning_strip_with_aa_contrast(web):
    client, _ = web
    css = client.get("/static/cura.css").get_data(as_text=True)
    rule = css[css.index(".banner-prototype {"):]
    rule = rule[:rule.index("}")]
    assert "position: sticky" in rule and "top: 0" in rule
    assert "#f1c21b" in rule and "color: #161616" in rule
    assert _contrast("#161616", "#f1c21b") >= 4.5
    page = client.get("/").get_data(as_text=True)
    assert ('<div class="banner-prototype" role="banner">\n'
            '  Fictional data &nbsp;·&nbsp; Prototype &nbsp;·&nbsp; Not for clinical use\n</div>') in page


# --- 3. a translation that only repeats her text is not shown ----------------------------------------------

@pytest.mark.parametrize("translation,original,shown", [
    ("1", "1", False), ("All good.", "All good", False), ("all  GOOD!", "All good", False),
    ("", "Hola", False), (None, "Hola", False),
    ("I feel dizzy", "me siento mareada", True), ("All good, baby is feeding well.", "All good", True),
])
def test_adds_something(translation, original, shown):
    from cura.web.display import adds_something
    assert adds_something(translation, original) is shown


def test_the_item_page_hides_a_repeated_translation_and_keeps_a_real_one(web):
    client, conn = web
    scenarios.play(conn, scenarios.LUCIA)
    lucia = conn.execute("SELECT id FROM messages WHERE mother_id = ? AND direction = 'in'", (scenarios.LUCIA,)).fetchone()
    conn.execute("UPDATE triage_results SET translation_en = 'Since yesterday the bleeding is much heavier' "
                 "WHERE message_id = ?", (lucia["id"],))
    conn.commit()
    item_id = queue.open_item(conn, scenarios.LUCIA)["id"]
    assert 'class="msg-translation"' in client.get(f"/item/{item_id}").get_data(as_text=True)
    conn.execute("UPDATE triage_results SET translation_en = ? WHERE message_id = ?",
                 (scenarios.LUCIA_TEXT + ".", lucia["id"]))
    conn.commit()
    page = client.get(f"/item/{item_id}").get_data(as_text=True)
    assert 'class="msg-translation"' not in page      # the timeline line and its model tag
    stored = conn.execute("SELECT translation_en FROM triage_results WHERE message_id = ?", (lucia["id"],)).fetchone()
    assert stored["translation_en"] == scenarios.LUCIA_TEXT + "."          # display only


# --- 4. a demo story can't be played twice --------------------------------------------------------------

def _inbound(conn, mother_id):
    return conn.execute("SELECT COUNT(*) FROM messages WHERE mother_id = ? AND direction = 'in'",
                        (mother_id,)).fetchone()[0]


def test_a_story_plays_once_then_says_it_was_already_played(web):
    client, conn = web
    page = client.post(f"/demo/play/{scenarios.LUCIA}", follow_redirects=True).get_data(as_text=True)
    assert "Lucía&#39;s story played." in page
    sent = _inbound(conn, scenarios.LUCIA)
    assert sent == len(scenarios.STORIES[scenarios.LUCIA])
    page = client.post(f"/demo/play/{scenarios.LUCIA}", follow_redirects=True).get_data(as_text=True)
    assert ("Lucía&#39;s story has already been played. Reset the demo database to play it again.") in page
    assert _inbound(conn, scenarios.LUCIA) == sent                   # nothing was sent the second time


def test_play_all_plays_every_story_on_a_fresh_demo(web):
    client, conn = web
    page = client.post("/demo/play-all", follow_redirects=True).get_data(as_text=True)
    assert "Played: Sarah, Mei, Camille, Lucía." in page and "Skipped" not in page
    for mother_id, texts in scenarios.STORIES.items():
        assert _inbound(conn, mother_id) == len(texts)


def test_play_all_skips_stories_already_played_and_says_which(web):
    client, conn = web
    client.post(f"/demo/play/{scenarios.SARAH}")
    sarah = _inbound(conn, scenarios.SARAH)
    page = client.post("/demo/play-all", follow_redirects=True).get_data(as_text=True)
    assert "Played: Mei, Camille, Lucía." in page
    assert "Skipped, already played: Sarah. Reset the demo database to play it again." in page
    assert _inbound(conn, scenarios.SARAH) == sarah
    page = client.post("/demo/play-all", follow_redirects=True).get_data(as_text=True)
    assert "Played:" not in page
    assert "Skipped, already played: Sarah, Mei, Camille, Lucía." in page
    assert all(_inbound(conn, m) == len(t) for m, t in scenarios.STORIES.items())


def test_reset_lets_a_story_play_again(web):
    client, conn = web
    client.post(f"/demo/play/{scenarios.LUCIA}")
    client.post("/demo/reset")
    page = client.post(f"/demo/play/{scenarios.LUCIA}", follow_redirects=True).get_data(as_text=True)
    assert "Lucía&#39;s story played." in page
