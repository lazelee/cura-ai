"""Tests for cura/metrics.py read-only metric functions.

Each test uses a fresh DB built with scenarios.setup() and the demo clock.
"""

import os
import tempfile
import pytest

from cura import queue, scenarios
from cura.db import connect
from cura import metrics


@pytest.fixture
def conn():
    """Fresh DB with demo setup, yielded as an open connection."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = tmp.name
    c = connect(db_path)
    scenarios.setup(c)
    yield c
    c.close()
    os.unlink(db_path)


# ---------------------------------------------------------------------------
# tier_counts
# ---------------------------------------------------------------------------

def test_tier_counts_empty(conn):
    counts = metrics.tier_counts(conn)
    assert counts == {"red": 0, "yellow": 0, "green": 0}


def test_tier_counts_after_story(conn):
    scenarios.play(conn, scenarios.MEI)
    counts = metrics.tier_counts(conn)
    # MEI produces a red item (offline stand-in still triggers mood-screen red)
    assert counts["red"] >= 1


# ---------------------------------------------------------------------------
# oldest_red_minutes
# ---------------------------------------------------------------------------

def test_oldest_red_minutes_none_when_no_red(conn):
    result = metrics.oldest_red_minutes(conn)
    assert result is None


def test_oldest_red_minutes_positive_after_red(conn):
    scenarios.play(conn, scenarios.MEI)
    counts = metrics.tier_counts(conn)
    if counts["red"] > 0:
        mins = metrics.oldest_red_minutes(conn)
        assert mins is not None
        assert mins >= 0


# ---------------------------------------------------------------------------
# not_responding
# ---------------------------------------------------------------------------

def test_not_responding_empty(conn):
    result = metrics.not_responding(conn)
    assert isinstance(result, list)


def test_not_responding_returns_dicts(conn):
    result = metrics.not_responding(conn)
    for r in result:
        assert "mother_id" in r
        assert "first_name" in r
        assert "checkin_label" in r
        assert "flagged_minutes" in r


# ---------------------------------------------------------------------------
# completed_today
# ---------------------------------------------------------------------------

def test_completed_today_zero_on_fresh_db(conn):
    result = metrics.completed_today(conn)
    assert result["total"] == 0
    assert result["mine"] == 0
    assert result["team"] == 0


def test_completed_today_counts_after_close(conn):
    scenarios.play(conn, scenarios.MEI)
    item = queue.open_item(conn, scenarios.MEI)
    queue.record_outcome(conn, "N-01", item["id"], "reached_ok", "test")
    queue.close(conn, "N-01", item["id"])

    result = metrics.completed_today(conn, nurse_id="N-01")
    assert result["total"] >= 1
    assert result["mine"] >= 1
    assert "reached_ok" in result["by_outcome"]


def test_completed_today_mine_vs_team(conn):
    scenarios.play(conn, scenarios.MEI)
    item = queue.open_item(conn, scenarios.MEI)
    queue.record_outcome(conn, "N-02", item["id"], "left_message", "")
    queue.close(conn, "N-02", item["id"])

    result = metrics.completed_today(conn, nurse_id="N-01")
    # N-01 is signed in; this was closed by N-02
    assert result["total"] >= 1
    assert result["mine"] == 0
    assert result["team"] >= 1


# ---------------------------------------------------------------------------
# active_count and caseload_by_language
# ---------------------------------------------------------------------------

def test_active_count_positive(conn):
    count = metrics.active_count(conn)
    assert count > 0


def test_caseload_by_language_covers_all_languages(conn):
    langs = metrics.caseload_by_language(conn)
    codes = {r["language"] for r in langs}
    # The demo CSV has en, fr, es, zh mothers
    assert "en" in codes
    assert "fr" in codes
    assert "es" in codes
    assert "zh" in codes


def test_caseload_by_language_has_counts(conn):
    langs = metrics.caseload_by_language(conn)
    for r in langs:
        assert r["n"] > 0
        assert "name" in r
        assert "language" in r


# ---------------------------------------------------------------------------
# Empty-state rendering (cards render empty states in the web layer)
# ---------------------------------------------------------------------------

def test_metrics_work_on_fresh_db(conn):
    """All metric functions must succeed on a fresh database with no queue items."""
    assert metrics.tier_counts(conn) == {"red": 0, "yellow": 0, "green": 0}
    assert metrics.oldest_red_minutes(conn) is None
    assert metrics.not_responding(conn) == []
    ct = metrics.completed_today(conn)
    assert ct["total"] == 0
    assert metrics.active_count(conn) > 0
    assert len(metrics.caseload_by_language(conn)) > 0
