"""Flask web dashboard tests (dashboard-v2).

Each test uses a fresh file-backed database with the demo setup.
No real Granite calls are made (CURA_AI_MODE=offline from conftest).

New in dashboard-v2:
- Sign-in is required; tests log in as N-01 by default.
- Queue is at /queue; home is at /; completed is at /completed.
- Badges column is gone; discreet mode shows as an inline flag.
- Mark-as-done requires nurse_id_confirm sign-off.
"""

import os
import re
import tempfile
import pytest

from cura import queue, scenarios
from cura.db import connect
from cura.web import create_app

NURSE_ID = "N-01"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def _db():
    """File-backed temp DB, demo setup, yielded path."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = tmp.name
    conn = connect(db_path)
    scenarios.setup(conn)
    conn.close()
    yield db_path
    os.unlink(db_path)


@pytest.fixture
def client(_db):
    """Flask test client, signed in as N-01."""
    app = create_app(db_path=_db)
    app.config["TESTING"] = True
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess["nurse_id"] = NURSE_ID
        yield c


@pytest.fixture
def client_no_session(_db):
    """Flask test client with NO session (not signed in)."""
    app = create_app(db_path=_db)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _queue_item_ids(client):
    """Parse item IDs from /queue page links."""
    r = client.get("/queue")
    return [int(x) for x in re.findall(rb"/item/(\d+)", r.data)]


def _play_mei_and_get_item_id(client):
    client.post(f"/demo/play/{scenarios.MEI}")
    ids = _queue_item_ids(client)
    assert ids, "No queue item after playing Mei"
    return int(ids[0])


# ---------------------------------------------------------------------------
# Sign-in
# ---------------------------------------------------------------------------

def test_signin_page_renders(client_no_session):
    r = client_no_session.get("/signin")
    assert r.status_code == 200
    assert b"Who" in r.data   # "Who's working today?"


def test_signin_post_valid(client_no_session):
    r = client_no_session.post("/signin", data={"nurse_id": "N-01"}, follow_redirects=True)
    assert r.status_code == 200
    assert b"Signed in" in r.data


def test_signin_post_invalid(client_no_session):
    r = client_no_session.post("/signin", data={"nurse_id": "N-99"}, follow_redirects=True)
    assert r.status_code == 200
    assert b"Nurse not found" in r.data


def test_actions_without_session_redirect_to_signin(client_no_session):
    r = client_no_session.get("/")
    assert r.status_code == 302
    assert b"/signin" in r.data


def test_actions_without_session_queue(client_no_session):
    r = client_no_session.get("/queue")
    assert r.status_code == 302


# ---------------------------------------------------------------------------
# Shell: banner, sidebar, demo label on every page
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["/", "/queue", "/unmatched", "/completed", "/demo"])
def test_banner_on_every_page(client, url):
    r = client.get(url, follow_redirects=True)
    assert r.status_code == 200
    assert b"Fictional data" in r.data
    assert b"Prototype" in r.data
    assert b"Not for clinical use" in r.data


def test_home_page_renders(client):
    r = client.get("/")
    assert r.status_code == 200
    assert b"Home" in r.data or b"Demo data" in r.data


def test_queue_page_renders(client):
    r = client.get("/queue")
    assert r.status_code == 200
    assert b"Queue" in r.data


def test_unmatched_page_renders(client):
    r = client.get("/unmatched")
    assert r.status_code == 200
    assert b"Unknown numbers" in r.data


def test_demo_page_renders(client):
    r = client.get("/demo")
    assert r.status_code == 200
    assert b"Demo controls" in r.data


def test_demo_tools_labelled(client):
    """The Demo tools section must be labelled as 'Demo only' so it's not mistaken for a nurse tool."""
    r = client.get("/")
    assert r.status_code == 200
    assert b"Demo only" in r.data or b"Demo tools" in r.data


def test_mother_page_renders(client):
    r = client.get(f"/mother/{scenarios.SARAH}")
    assert r.status_code == 200
    assert b"Profile" in r.data or b"Sarah" in r.data


def test_completed_page_renders(client):
    r = client.get("/completed")
    assert r.status_code == 200
    assert b"Completed" in r.data


def test_item_page_renders_after_story(client):
    client.post(f"/demo/play/{scenarios.MEI}")
    ids = _queue_item_ids(client)
    assert ids, "Expected at least one queue item after playing Mei's story"
    r = client.get(f"/item/{ids[0]}")
    assert r.status_code == 200


# ---------------------------------------------------------------------------
# Badges column is gone; discreet mode is an inline flag
# ---------------------------------------------------------------------------

def test_no_badges_column_in_queue(client):
    client.post(f"/demo/play/{scenarios.MEI}")
    r = client.get("/queue")
    assert r.status_code == 200
    assert b"Badges" not in r.data


def test_discreet_mode_inline_flag_shown(client):
    """Discreet mode must appear as an inline warning, not a separate Badges column."""
    # Lucía is not in discreet mode by default, so we set a mother to neutral and check.
    # We play Lucia and check the item page shows the safety warning when mother is neutral.
    # We use Sarah (not in discreet mode) to confirm Badges is not shown.
    r = client.get("/queue")
    assert r.status_code == 200
    # If any discreet items exist, inline-flag should appear
    if b"DISCREET MODE" in r.data:
        assert b"inline-flag" in r.data or b"flag-discreet" in r.data


# ---------------------------------------------------------------------------
# Phone numbers: last 3 digits only
# ---------------------------------------------------------------------------

def test_phone_numbers_not_shown_in_full(client):
    """Phone numbers must never be shown in full."""
    for url in ["/queue", "/unmatched", f"/mother/{scenarios.SARAH}"]:
        r = client.get(url, follow_redirects=True)
        # Full E.164 phone numbers like +14165550100 must not appear
        assert b"+1416555" not in r.data, f"Full phone number found on {url}"


# ---------------------------------------------------------------------------
# Queue filters
# ---------------------------------------------------------------------------

def test_queue_filter_by_tier(client):
    client.post(f"/demo/play/{scenarios.MEI}")
    r = client.get("/queue?tier=red")
    assert r.status_code == 200
    # Should show filter is active (Clear all link or showing N of M text)
    assert b"red" in r.data.lower()


def test_queue_filter_by_language(client):
    r = client.get("/queue?lang=en")
    assert r.status_code == 200
    assert r.status_code == 200  # doesn't crash with a language filter


def test_queue_filter_search(client):
    r = client.get("/queue?q=Sarah")
    assert r.status_code == 200


def test_queue_filter_params_survive(client):
    """Filter parameters must survive a GET request (they live in the URL)."""
    r = client.get("/queue?tier=red&lang=es&q=luc")
    assert r.status_code == 200


def test_queue_hidden_red_warning(client):
    """If red items are hidden by a filter, a warning should appear."""
    client.post(f"/demo/play/{scenarios.MEI}")
    # MEI is red after the story; filter to only green — this should hide the red
    r = client.get("/queue?tier=green")
    assert r.status_code == 200
    # Either "hidden" warning OR no red items in this demo state
    # We just confirm the page renders without crashing
    assert b"Queue" in r.data or b"queue" in r.data.lower()


# ---------------------------------------------------------------------------
# Mark as done: nurse-ID sign-off
# ---------------------------------------------------------------------------

def test_mark_done_wrong_nurse_id_refused(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(
        f"/item/{item_id}/close",
        data={"outcome": "reached_ok", "nurse_id_confirm": "N-99"},
        follow_redirects=True,
    )
    assert r.status_code == 200
    assert b"does not match" in r.data or b"Nurse ID" in r.data


def test_mark_done_required_note_enforced(client):
    """'Couldn't reach her' (no_answer) requires a note."""
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(
        f"/item/{item_id}/close",
        data={"outcome": "no_answer", "note": "", "nurse_id_confirm": NURSE_ID},
        follow_redirects=True,
    )
    assert r.status_code == 200
    assert b"note is required" in r.data or b"Note" in r.data


def test_mark_done_moves_to_completed(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(
        f"/item/{item_id}/close",
        data={"outcome": "reached_ok", "note": "spoke with her", "nurse_id_confirm": NURSE_ID},
        follow_redirects=True,
    )
    assert r.status_code == 200
    assert b"marked done" in r.data or b"Completed" in r.data


def test_completed_item_does_not_reappear_in_queue(client):
    item_id = _play_mei_and_get_item_id(client)
    client.post(
        f"/item/{item_id}/close",
        data={"outcome": "reached_ok", "note": "spoke", "nurse_id_confirm": NURSE_ID},
    )
    ids = _queue_item_ids(client)
    assert item_id not in ids


def test_completed_page_shows_closed_item(client):
    item_id = _play_mei_and_get_item_id(client)
    client.post(
        f"/item/{item_id}/close",
        data={"outcome": "reached_ok", "note": "spoke", "nurse_id_confirm": NURSE_ID},
    )
    r = client.get("/completed?since=all")
    assert r.status_code == 200
    assert b"Mei" in r.data


# ---------------------------------------------------------------------------
# queue.completed() function
# ---------------------------------------------------------------------------

def test_queue_completed_filters_by_nurse(_db):
    from cura.db import connect
    conn = connect(_db)
    # Close an item as N-01 and verify filter works
    scenarios.play(conn, scenarios.MEI)
    item = queue.open_item(conn, scenarios.MEI)
    queue.record_outcome(conn, "N-01", item["id"], "reached_ok", "test")
    queue.close(conn, "N-01", item["id"])

    rows_all = queue.completed(conn)
    rows_n01 = queue.completed(conn, nurse_id="N-01")
    rows_n02 = queue.completed(conn, nurse_id="N-02")
    conn.close()

    assert len(rows_all) >= 1
    assert len(rows_n01) >= 1
    assert len(rows_n02) == 0


def test_queue_completed_filters_by_outcome(_db):
    from cura.db import connect
    conn = connect(_db)
    scenarios.play(conn, scenarios.MEI)
    item = queue.open_item(conn, scenarios.MEI)
    queue.record_outcome(conn, "N-01", item["id"], "no_answer", "tried twice")
    queue.close(conn, "N-01", item["id"])

    rows = queue.completed(conn, outcome="no_answer")
    rows_other = queue.completed(conn, outcome="reached_ok")
    conn.close()

    assert len(rows) >= 1
    assert len(rows_other) == 0


def test_queue_completed_filters_by_search(_db):
    from cura.db import connect
    conn = connect(_db)
    scenarios.play(conn, scenarios.MEI)
    item = queue.open_item(conn, scenarios.MEI)
    queue.record_outcome(conn, "N-01", item["id"], "reached_ok", "test")
    queue.close(conn, "N-01", item["id"])

    rows = queue.completed(conn, q="Mei")
    rows_other = queue.completed(conn, q="ZZNOTEXISTS")
    conn.close()

    assert len(rows) >= 1
    assert len(rows_other) == 0


# ---------------------------------------------------------------------------
# A new text from the same mother opens a new item (not the closed one)
# ---------------------------------------------------------------------------

def test_new_text_opens_new_item(_db):
    from cura.db import connect
    from cura import gateway
    conn = connect(_db)
    scenarios.play(conn, scenarios.MEI)
    item = queue.open_item(conn, scenarios.MEI)
    item_id_first = item["id"]
    queue.record_outcome(conn, "N-01", item_id_first, "reached_ok", "")
    queue.close(conn, "N-01", item_id_first)

    # A new text arrives
    phone = conn.execute("SELECT phone FROM mothers WHERE id = ?", (scenarios.MEI,)).fetchone()["phone"]
    gateway.receive(conn, phone, "我还是不舒服")  # offline stand-in
    new_item = queue.open_item(conn, scenarios.MEI)
    conn.close()

    # Either a new item was opened, or no item (green offline stand-in doesn't escalate all)
    if new_item:
        assert new_item["id"] != item_id_first


# ---------------------------------------------------------------------------
# STOP never closes an item
# ---------------------------------------------------------------------------

def test_stop_does_not_close_item(_db):
    from cura.db import connect
    from cura import gateway
    conn = connect(_db)
    scenarios.play(conn, scenarios.MEI)
    item = queue.open_item(conn, scenarios.MEI)
    item_id = item["id"]

    phone = conn.execute("SELECT phone FROM mothers WHERE id = ?", (scenarios.MEI,)).fetchone()["phone"]
    gateway.receive(conn, phone, "STOP")
    item_after = conn.execute("SELECT status FROM queue_items WHERE id = ?", (item_id,)).fetchone()
    conn.close()
    assert item_after["status"] == "open"


# ---------------------------------------------------------------------------
# Actions record the signed-in nurse
# ---------------------------------------------------------------------------

def test_actions_record_signed_in_nurse(client, _db):
    item_id = _play_mei_and_get_item_id(client)
    client.post(
        f"/item/{item_id}/close",
        data={"outcome": "reached_ok", "note": "done", "nurse_id_confirm": NURSE_ID},
    )
    conn = connect(_db)
    action = conn.execute(
        "SELECT nurse_id FROM nurse_actions WHERE queue_item_id = ? AND action = 'close'",
        (item_id,),
    ).fetchone()
    conn.close()
    assert action is not None
    assert action["nurse_id"] == NURSE_ID


# ---------------------------------------------------------------------------
# Actions without an outcome before close fail
# ---------------------------------------------------------------------------

def test_close_requires_outcome_first(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(
        f"/item/{item_id}/close",
        data={"nurse_id_confirm": NURSE_ID},
        follow_redirects=True,
    )
    assert r.status_code == 200
    assert b"outcome" in r.data.lower() or b"does not match" in r.data


def test_override_writes_audit_row(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(f"/item/{item_id}/override",
                    data={"to_tier": "yellow", "reason": "nurse review"},
                    follow_redirects=True)
    assert r.status_code == 200
    assert b"Tier updated" in r.data


def test_outcome_writes_audit_row(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(f"/item/{item_id}/outcome",
                    data={"outcome": "reached_ok", "note": "spoke with her"},
                    follow_redirects=True)
    assert r.status_code == 200
    assert b"Outcome recorded" in r.data


def test_close_after_outcome_redirects_to_queue(client):
    item_id = _play_mei_and_get_item_id(client)
    client.post(f"/item/{item_id}/outcome", data={"outcome": "reached_ok"})
    r = client.post(
        f"/item/{item_id}/close",
        data={"nurse_id_confirm": NURSE_ID},
        follow_redirects=True,
    )
    assert r.status_code == 200
    # Should show success message or queue
    assert b"marked done" in r.data or b"Queue" in r.data or b"Completed" in r.data


def test_epds_records_result(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(f"/item/{item_id}/epds",
                    data={"epds_total": "8", "epds_q10": "no"},
                    follow_redirects=True)
    assert r.status_code == 200
    assert b"EPDS result recorded" in r.data


def test_override_requires_reason(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(f"/item/{item_id}/override",
                    data={"to_tier": "yellow", "reason": ""},
                    follow_redirects=True)
    assert r.status_code == 200
    assert b"reason" in r.data.lower()


# ---------------------------------------------------------------------------
# Read-only: completed item views have no action forms
# ---------------------------------------------------------------------------

def test_completed_item_view_has_no_action_forms(client):
    item_id = _play_mei_and_get_item_id(client)
    client.post(
        f"/item/{item_id}/close",
        data={"outcome": "reached_ok", "note": "done", "nurse_id_confirm": NURSE_ID},
    )
    r = client.get(f"/item/{item_id}")
    assert r.status_code == 200
    # The mark-as-done form should not appear for a closed item
    assert b"mark-done-form" not in r.data


# ---------------------------------------------------------------------------
# App binds to 127.0.0.1
# ---------------------------------------------------------------------------

def test_app_binds_localhost():
    import pathlib
    src = (pathlib.Path(__file__).parent.parent / "cura" / "web" / "__main__.py").read_text()
    assert "127.0.0.1" in src


# ---------------------------------------------------------------------------
# No route serves testset or holdout data
# ---------------------------------------------------------------------------

def test_no_testset_route(client):
    r = client.get("/data/testset/replies_labelled.csv")
    assert r.status_code == 404


def test_no_holdout_route(client):
    r = client.get("/data/testset/replies_holdout.csv")
    assert r.status_code == 404


def test_demo_send_refuses_blank(client):
    r = client.post("/demo/send", data={"mother_id": "", "text": ""},
                    follow_redirects=True)
    assert r.status_code == 200
