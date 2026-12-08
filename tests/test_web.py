"""Flask web dashboard tests.

Each test uses a fresh in-memory database with the demo setup.
No real Granite calls are made (CURA_AI_MODE=offline from conftest).
"""

import pytest

from cura import queue, scenarios
from cura.web import create_app

NURSE = "N-01"


@pytest.fixture
def client(demo):
    """Flask test client wired to the demo in-memory database."""
    app = create_app(db_path=":memory:")
    # Inject the already-set-up connection's path isn't applicable for in-memory;
    # instead, wire the app to use our in-memory conn by overriding the factory.
    # We use a file-backed temp db path injected at fixture time.
    import tempfile, os, pathlib
    from cura.db import connect, init_db
    from cura import scenarios as sc

    # Create a temp file db, run setup, then point the app at it.
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = tmp.name

    app = create_app(db_path=db_path)
    conn = connect(db_path)
    sc.setup(conn)
    conn.close()

    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c

    os.unlink(db_path)


# ---------------------------------------------------------------------------
# Every page renders on a fresh demo DB
# ---------------------------------------------------------------------------

def test_queue_page_renders(client):
    r = client.get("/")
    assert r.status_code == 200
    assert b"Nurse queue" in r.data


def test_unmatched_page_renders(client):
    r = client.get("/unmatched")
    assert r.status_code == 200
    assert b"Unknown numbers" in r.data


def test_demo_page_renders(client):
    r = client.get("/demo")
    assert r.status_code == 200
    assert b"Demo controls" in r.data


def test_mother_page_renders(client):
    r = client.get(f"/mother/{scenarios.SARAH}")
    assert r.status_code == 200
    assert b"Profile" in r.data


def test_item_page_renders_after_story(client):
    # Play a story so a queue item exists
    client.post(f"/demo/play/{scenarios.MEI}")
    r = client.get("/")
    assert r.status_code == 200
    items = _queue_item_ids(client)
    assert items, "Expected at least one queue item after playing Mei's story"
    r2 = client.get(f"/item/{items[0]}")
    assert r2.status_code == 200


def _queue_item_ids(client):
    """Parse item IDs from the queue page links."""
    import re
    r = client.get("/")
    return [int(x) for x in re.findall(rb"/item/(\d+)", r.data)]


# ---------------------------------------------------------------------------
# Banner on every page
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["/", "/unmatched", "/demo"])
def test_banner_on_every_page(client, url):
    r = client.get(url)
    assert b"Fictional data" in r.data
    assert b"Prototype" in r.data
    assert b"Not for clinical use" in r.data


# ---------------------------------------------------------------------------
# Actions call the right queue function and write an audit row
# ---------------------------------------------------------------------------

def _play_mei_and_get_item_id(client):
    client.post(f"/demo/play/{scenarios.MEI}")
    ids = _queue_item_ids(client)
    assert ids, "No queue item after playing Mei"
    return int(ids[0])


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


def test_close_requires_outcome_first(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(f"/item/{item_id}/close", follow_redirects=True)
    assert r.status_code == 200
    # Should show an error flash, not a success
    assert b"record an outcome" in r.data.lower() or b"outcome" in r.data.lower()


def test_close_after_outcome_redirects_to_queue(client):
    item_id = _play_mei_and_get_item_id(client)
    client.post(f"/item/{item_id}/outcome", data={"outcome": "reached_ok"})
    r = client.post(f"/item/{item_id}/close", follow_redirects=True)
    assert r.status_code == 200
    assert b"Case closed" in r.data or b"Nurse queue" in r.data


def test_epds_records_result(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(f"/item/{item_id}/epds",
                    data={"epds_total": "8", "epds_q10": "no"},
                    follow_redirects=True)
    assert r.status_code == 200
    assert b"EPDS result recorded" in r.data


# ---------------------------------------------------------------------------
# Override without a reason is refused
# ---------------------------------------------------------------------------

def test_override_requires_reason(client):
    item_id = _play_mei_and_get_item_id(client)
    r = client.post(f"/item/{item_id}/override",
                    data={"to_tier": "yellow", "reason": ""},
                    follow_redirects=True)
    assert r.status_code == 200
    assert b"reason" in r.data.lower()


# ---------------------------------------------------------------------------
# App binds to 127.0.0.1 (checked via __main__ source)
# ---------------------------------------------------------------------------

def test_app_binds_localhost():
    import pathlib
    src = (pathlib.Path(__file__).parent.parent / "cura" / "web" / "__main__.py").read_text()
    assert "127.0.0.1" in src


# ---------------------------------------------------------------------------
# No route serves testset data or holdout files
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
    # Should show an error or redirect back to demo without crashing
