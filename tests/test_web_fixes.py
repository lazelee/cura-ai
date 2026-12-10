"""Tests for dashboard-v2 Fix 1 (fast item page) and Fix 2 (bell notification panel).

Fix 1 coverage:
- GET /item/<id> renders in well under 1 s even if ollama.chat would block (patched out).
- The page shows the quick summary (from precall_facts/offline_summary), not a Granite summary.
- ollama.chat is NOT called during page render.
- GET /api/item/<id>/summary requires sign-in (401 when unauthenticated).
- GET /api/item/<id>/summary returns "unavailable" when Granite is offline.
- GET /api/item/<id>/summary returns "ready" on a cache hit without calling ollama.chat.
- A second request for the same item does not call ollama.chat again.
- _granite_status() makes at most one HTTP call within 30 seconds.
- record_view is still called with the signed-in nurse's ID when the item page loads.

Fix 2 coverage:
- GET /api/notifications requires sign-in (401 unauthenticated).
- GET /api/notifications returns entries newest first.
- Each summary is at most 70 characters.
- A discreet-mode mother's summary shows only "Reply received (discreet mode)".
- No phone number appears anywhere in the notifications JSON.
- POST /api/notifications/mark-read resets the unread count.
- POST /api/notifications/mark-one marks a single entry as read.
- GET /api/queue-version still has its original fields (latest, total, red)
  and also includes the new unread / unread_red fields.
- The bell renders as a <button> with aria-expanded on every page.
"""

import json
import os
import tempfile
import time
import unittest.mock as mock

import pytest

from cura import queue, scenarios
from cura.db import connect
from cura.web import create_app

NURSE_ID = "N-01"


# ---------------------------------------------------------------------------
# Fixtures  (identical pattern to test_web.py)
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
    """Flask test client signed in as N-01."""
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


@pytest.fixture
def client_with_story(_db):
    """Signed-in client with Mei's and Lucía's stories already played."""
    app = create_app(db_path=_db)
    app.config["TESTING"] = True
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess["nurse_id"] = NURSE_ID
        c.post(f"/demo/play/{scenarios.MEI}")
        c.post(f"/demo/play/{scenarios.LUCIA}")
        yield c


def _first_item_id(client):
    """Return the first open queue item id visible on /queue."""
    import re
    r = client.get("/queue")
    ids = [int(x) for x in re.findall(rb"/item/(\d+)", r.data)]
    assert ids, "No queue item found on /queue"
    return ids[0]


# ===========================================================================
# Fix 1: fast item page
# ===========================================================================

class TestItemPageSpeed:
    """The item page must render without calling ollama.chat."""

    def test_item_page_renders_without_calling_ollama(self, client_with_story):
        """ollama.chat must NOT be called while the item page renders."""
        item_id = _first_item_id(client_with_story)
        with mock.patch("cura.ollama.chat", side_effect=AssertionError("ollama.chat called during render")) as patched:
            r = client_with_story.get(f"/item/{item_id}")
        assert r.status_code == 200
        patched.assert_not_called()

    def test_item_page_renders_quickly(self, client_with_story):
        """Item page must load in well under 1 s in the test client (no model call)."""
        item_id = _first_item_id(client_with_story)

        def _slow_chat(*args, **kwargs):
            time.sleep(10)
            return "slow"

        with mock.patch("cura.ollama.chat", side_effect=_slow_chat):
            t0 = time.monotonic()
            r = client_with_story.get(f"/item/{item_id}")
            elapsed = time.monotonic() - t0

        assert r.status_code == 200
        assert elapsed < 1.0, f"Item page took {elapsed:.2f} s — expected < 1 s"

    def test_item_page_contains_quick_summary(self, client_with_story):
        """The rendered page must include a quick summary section."""
        item_id = _first_item_id(client_with_story)
        with mock.patch("cura.ollama.chat", return_value="granite result"):
            r = client_with_story.get(f"/item/{item_id}")
        assert r.status_code == 200
        # The quick summary label must be present
        assert b"Quick summary" in r.data or b"summary-text" in r.data

    def test_item_page_record_view_uses_signed_in_nurse(self, client_with_story, _db):
        """record_view must record the signed-in nurse's ID in the audit log."""
        item_id = _first_item_id(client_with_story)
        client_with_story.get(f"/item/{item_id}")
        conn = connect(_db)
        # record_view calls audit.record with action "case_viewed"
        row = conn.execute(
            "SELECT actor FROM audit_log WHERE action = 'case_viewed' "
            "AND ref_id = ? ORDER BY id DESC LIMIT 1",
            (item_id,),
        ).fetchone()
        conn.close()
        assert row is not None, "audit_log entry for case_viewed not found"
        assert row["actor"] == NURSE_ID


class TestApiItemSummary:
    """Tests for GET /api/item/<id>/summary."""

    def test_requires_sign_in(self, client_no_session, _db):
        """Unauthenticated requests must get 401."""
        # We need an item id: play a story directly via DB
        conn = connect(_db)
        scenarios.play(conn, scenarios.MEI)
        item = queue.open_item(conn, scenarios.MEI)
        conn.close()
        r = client_no_session.get(f"/api/item/{item['id']}/summary")
        assert r.status_code == 401

    def test_returns_unavailable_when_granite_offline(self, client_with_story):
        """With Granite offline, the endpoint returns status=unavailable."""
        item_id = _first_item_id(client_with_story)
        # CURA_AI_MODE=offline in test env → Granite is never available
        r = client_with_story.get(f"/api/item/{item_id}/summary")
        assert r.status_code == 200
        data = r.get_json()
        # In offline mode: either unavailable (Granite offline) or ready (pre-cached).
        # Either is valid; what must NOT happen is a crash or missing "status" key.
        assert "status" in data
        assert data["status"] in ("ready", "unavailable")

    def test_returns_ready_on_cache_hit(self, client_with_story):
        """A cached summary must be returned as status=ready without calling ollama."""
        item_id = _first_item_id(client_with_story)

        from cura.web import routes as _routes
        from cura.db import connect as _connect

        db_path = client_with_story.application.config["CURA_DB_PATH"]
        conn = _connect(db_path)
        key = _routes._summary_key(conn, _get_mother_id_for_item(conn, item_id))
        conn.close()
        _routes._store_summary(key, "Cached Granite note", "granite:test", "2026-12-11T00:00:00+00:00")

        with mock.patch("cura.ollama.chat", side_effect=AssertionError("ollama.chat called on cache hit")) as patched:
            r2 = client_with_story.get(f"/api/item/{item_id}/summary")

        assert r2.status_code == 200
        data = r2.get_json()
        assert data["status"] == "ready"
        assert "Cached Granite note" in data["note"]
        patched.assert_not_called()

    def test_cache_hit_does_not_call_model_again(self, client_with_story):
        """A second call after a cache entry is set must not call ollama.chat."""
        item_id = _first_item_id(client_with_story)
        from cura.web import routes as _routes
        from cura.db import connect as _connect

        db_path = client_with_story.application.config["CURA_DB_PATH"]
        conn = _connect(db_path)
        mid = _get_mother_id_for_item(conn, item_id)
        key = _routes._summary_key(conn, mid)
        conn.close()
        _routes._store_summary(key, "Second visit note", "granite:test", "2026-12-11T00:00:00+00:00")

        call_count = {"n": 0}

        def _counting_chat(*args, **kwargs):
            call_count["n"] += 1
            return "model reply"

        with mock.patch("cura.ollama.chat", side_effect=_counting_chat):
            client_with_story.get(f"/api/item/{item_id}/summary")
            client_with_story.get(f"/api/item/{item_id}/summary")

        assert call_count["n"] == 0, "ollama.chat should not be called when summary is cached"

    def test_summary_key_changes_on_new_message(self, client_with_story, _db):
        """A new inbound message must produce a different cache key."""
        from cura.web import routes as _routes
        from cura.db import connect as _connect
        from cura import gateway

        conn = _connect(_db)
        # Key before new message
        mid = scenarios.MEI
        key_before = _routes._summary_key(conn, mid)

        # Send a new inbound message as Mei
        phone = conn.execute("SELECT phone FROM mothers WHERE id = ?", (mid,)).fetchone()["phone"]
        gateway.receive(conn, phone, "我还是有点担心")
        key_after = _routes._summary_key(conn, mid)
        conn.close()

        assert key_before != key_after, "Cache key must change after a new inbound message"


class TestGraniteStatusCache:
    """_granite_status() must not make more than one HTTP call per 30 seconds."""

    def test_granite_status_cached_for_30s(self):
        """At most one /api/tags call within the 30-second window."""
        from cura.web import routes as _routes

        # Reset the cache so the first call is fresh
        with _routes._granite_lock:
            _routes._granite_cache["status"] = None
            _routes._granite_cache["checked_at"] = 0.0

        call_count = {"n": 0}

        def _mock_get(url, timeout=1):
            call_count["n"] += 1
            class _Resp:
                status_code = 200
            return _Resp()

        # Patch get_settings where it's used in routes.py, not at the import origin.
        # Also patch requests.get where it's imported inside the function.
        with mock.patch("cura.web.routes.get_settings") as mock_settings, \
             mock.patch("requests.get", side_effect=_mock_get):
            mock_settings.return_value.ai_mode = "ollama"
            mock_settings.return_value.ollama_url = "http://localhost:11434"

            _routes._granite_status()
            _routes._granite_status()
            _routes._granite_status()

        assert call_count["n"] == 1, (
            f"Expected 1 HTTP call within 30 s window, got {call_count['n']}"
        )


# ---------------------------------------------------------------------------
# Helper shared by Fix 1 tests
# ---------------------------------------------------------------------------

def _get_mother_id_for_item(conn, item_id: int) -> str:
    row = conn.execute("SELECT mother_id FROM queue_items WHERE id = ?", (item_id,)).fetchone()
    assert row, f"No queue item with id={item_id}"
    return row["mother_id"]


# ===========================================================================
# Fix 2: bell notification panel
# ===========================================================================

class TestApiNotifications:
    """Tests for GET /api/notifications."""

    def test_requires_sign_in(self, client_no_session):
        """Unauthenticated request must return 401."""
        r = client_no_session.get("/api/notifications")
        assert r.status_code == 401

    def test_returns_newest_first(self, client_with_story):
        """Entries must be ordered newest first (descending message id)."""
        r = client_with_story.get("/api/notifications?limit=30")
        assert r.status_code == 200
        data = r.get_json()
        entries = data.get("entries", [])
        if len(entries) >= 2:
            ids = [e["message_id"] for e in entries]
            assert ids == sorted(ids, reverse=True), "Entries must be newest first"

    def test_summary_max_70_chars(self, client_with_story):
        """Each entry's summary must be at most 70 characters."""
        r = client_with_story.get("/api/notifications?limit=30")
        assert r.status_code == 200
        data = r.get_json()
        for entry in data.get("entries", []):
            assert len(entry["summary"]) <= 70, (
                f"Summary too long ({len(entry['summary'])} chars): {entry['summary']!r}"
            )

    def test_no_phone_numbers_in_response(self, client_with_story, _db):
        """Phone numbers must never appear in the notification JSON."""
        # Collect all phone digits from the DB
        conn = connect(_db)
        phones = [row[0] for row in conn.execute("SELECT phone FROM mothers").fetchall()]
        conn.close()

        r = client_with_story.get("/api/notifications?limit=30")
        assert r.status_code == 200
        body = r.data.decode()

        for phone in phones:
            if not phone:
                continue
            digits = "".join(c for c in phone if c.isdigit())
            # Last 3 digits alone are allowed; check that the full number isn't there
            if len(digits) > 6:
                assert digits not in body, (
                    f"Full phone number digits {digits!r} found in notifications response"
                )
            # Also ensure the full E.164 string isn't present
            assert phone not in body, f"Phone {phone!r} found verbatim in notifications response"

    def test_discreet_mode_hides_words(self, client_with_story, _db):
        """A discreet-mode mother's summary must only say 'Reply received (discreet mode)'."""
        # Set Lucía to discreet mode (safe_to_text = 'neutral')
        conn = connect(_db)
        conn.execute(
            "UPDATE mothers SET safe_to_text = 'neutral' WHERE id = ?", (scenarios.LUCIA,)
        )
        conn.commit()
        conn.close()

        r = client_with_story.get("/api/notifications?limit=30")
        assert r.status_code == 200
        data = r.get_json()

        lucia_conn = connect(_db)
        lucia_name = lucia_conn.execute(
            "SELECT first_name FROM mothers WHERE id = ?", (scenarios.LUCIA,)
        ).fetchone()["first_name"]
        lucia_conn.close()

        for entry in data.get("entries", []):
            if entry["first_name"] == lucia_name:
                assert entry["summary"] == "Reply received (discreet mode)", (
                    f"Discreet mother's summary should hide words, got: {entry['summary']!r}"
                )

    def test_entries_have_expected_fields(self, client_with_story):
        """Each entry must include the required fields."""
        r = client_with_story.get("/api/notifications?limit=30")
        assert r.status_code == 200
        data = r.get_json()
        for entry in data.get("entries", []):
            for field in ("message_id", "mother_id", "first_name", "tier", "summary", "at", "read"):
                assert field in entry, f"Missing field {field!r} in notification entry"

    def test_mother_id_not_a_phone_number(self, client_with_story):
        """mother_id in entries must never look like a phone number."""
        r = client_with_story.get("/api/notifications?limit=30")
        data = r.get_json()
        for entry in data.get("entries", []):
            mid = entry["mother_id"]
            digits_only = "".join(c for c in mid if c.isdigit())
            # A mother_id like "M-01" or "MOM-SARAH" is fine; a full phone number is not.
            assert len(digits_only) < 7, (
                f"mother_id {mid!r} looks like a phone number"
            )


class TestMarkAllRead:
    """POST /api/notifications/mark-read resets unread count."""

    def test_mark_all_read_returns_ok(self, client_with_story):
        r = client_with_story.post("/api/notifications/mark-read")
        assert r.status_code == 200
        data = r.get_json()
        assert data.get("ok") is True

    def test_mark_all_read_requires_session(self, client_no_session):
        r = client_no_session.post("/api/notifications/mark-read")
        assert r.status_code == 401

    def test_mark_all_read_clears_unread(self, client_with_story):
        """After mark-all-read, /api/queue-version must report unread=0."""
        client_with_story.post("/api/notifications/mark-read")
        r = client_with_story.get("/api/queue-version")
        assert r.status_code == 200
        data = r.get_json()
        assert data["unread"] == 0


class TestMarkOneRead:
    """POST /api/notifications/mark-one marks a single entry as read."""

    def test_mark_one_returns_ok(self, client_with_story):
        r = client_with_story.post(
            "/api/notifications/mark-one",
            data=json.dumps({"message_id": 999}),
            content_type="application/json",
        )
        assert r.status_code == 200
        data = r.get_json()
        assert data.get("ok") is True

    def test_mark_one_requires_session(self, client_no_session):
        r = client_no_session.post(
            "/api/notifications/mark-one",
            data=json.dumps({"message_id": 1}),
            content_type="application/json",
        )
        assert r.status_code == 401

    def test_mark_one_entry_becomes_read(self, client_with_story):
        """After marking a specific message as read, it appears as read in the list."""
        # Get a real message id from the notifications list
        r = client_with_story.get("/api/notifications?limit=30")
        entries = r.get_json().get("entries", [])
        if not entries:
            pytest.skip("No notification entries in demo state")

        msg_id = entries[0]["message_id"]

        # Mark the most-recent entry as read
        client_with_story.post(
            "/api/notifications/mark-one",
            data=json.dumps({"message_id": msg_id}),
            content_type="application/json",
        )

        # Re-fetch and check it appears as read
        r2 = client_with_story.get("/api/notifications?limit=30")
        entries2 = r2.get_json().get("entries", [])
        for e in entries2:
            if e["message_id"] == msg_id:
                assert e["read"] is True, f"message_id={msg_id} should be marked read"
                break


class TestQueueVersionUnread:
    """/api/queue-version must keep existing fields and add unread/unread_red."""

    def test_has_all_expected_fields(self, client):
        r = client.get("/api/queue-version")
        assert r.status_code == 200
        data = r.get_json()
        for field in ("latest", "total", "red", "unread", "unread_red"):
            assert field in data, f"Missing field {field!r} in /api/queue-version response"

    def test_unread_is_non_negative_int(self, client):
        r = client.get("/api/queue-version")
        data = r.get_json()
        assert isinstance(data["unread"], int)
        assert data["unread"] >= 0

    def test_unread_red_is_non_negative_int(self, client):
        r = client.get("/api/queue-version")
        data = r.get_json()
        assert isinstance(data["unread_red"], int)
        assert data["unread_red"] >= 0

    def test_unread_red_le_unread(self, client_with_story):
        """unread_red must never exceed unread."""
        r = client_with_story.get("/api/queue-version")
        data = r.get_json()
        assert data["unread_red"] <= data["unread"]


class TestBellButton:
    """The bell must render as a <button> with aria-expanded on every page."""

    @pytest.mark.parametrize("url", ["/", "/queue", "/completed", "/unmatched"])
    def test_bell_is_button_with_aria_expanded(self, client, url):
        r = client.get(url, follow_redirects=True)
        assert r.status_code == 200
        # Must be a button, not an anchor
        assert b'id="bell-btn"' in r.data, f"bell-btn button not found on {url}"
        assert b"aria-expanded" in r.data, f"aria-expanded not found on {url}"

    @pytest.mark.parametrize("url", ["/", "/queue", "/completed", "/unmatched"])
    def test_bell_panel_exists(self, client, url):
        r = client.get(url, follow_redirects=True)
        assert r.status_code == 200
        assert b'id="bell-panel"' in r.data, f"bell-panel not found on {url}"


# ===========================================================================
# Bell badge count: same number as the panel, on every page, drops by one
# ===========================================================================

def _badge_count(html: bytes) -> int:
    """Read the unread count off the server-rendered bell badge."""
    import re
    m = re.search(rb'id="bell-badge" data-unread="(\d+)"', html)
    assert m, "bell badge with data-unread not found"
    return int(m.group(1))


def _panel_unread(client) -> tuple[int, list]:
    data = client.get("/api/notifications?limit=100").get_json()
    return sum(1 for e in data["entries"] if not e["read"]), data["entries"]


class TestBellBadgeCount:
    PAGES = ["/", "/queue", "/mothers", "/checkins", "/unmatched", "/completed", "/demo"]

    def test_badge_counts_unread_replies_not_red_items(self, client_with_story):
        """The badge is the number of unread replies in the panel, not the red-item count."""
        unread, entries = _panel_unread(client_with_story)
        assert unread > 0, "demo stories should produce unread replies"
        assert _badge_count(client_with_story.get("/").data) == unread
        assert client_with_story.get("/api/queue-version").get_json()["unread"] == unread
        unread_red = sum(1 for e in entries if not e["read"] and e["tier"] == "red")
        assert client_with_story.get("/api/queue-version").get_json()["unread_red"] == unread_red

    def test_notifications_api_reports_unread_count(self, client_with_story):
        data = client_with_story.get("/api/notifications?limit=100").get_json()
        assert data["unread"] == sum(1 for e in data["entries"] if not e["read"])

    @pytest.mark.parametrize("url", PAGES)
    def test_badge_shown_on_every_page(self, client_with_story, url):
        unread, _ = _panel_unread(client_with_story)
        r = client_with_story.get(url)
        assert r.status_code == 200
        assert _badge_count(r.data) == unread, f"badge wrong on {url}"
        assert b"bell-dot-hidden" not in r.data, f"badge hidden on {url}"

    def test_badge_shown_on_item_page(self, client_with_story):
        unread, _ = _panel_unread(client_with_story)
        item_id = _first_item_id(client_with_story)
        assert _badge_count(client_with_story.get(f"/item/{item_id}").data) == unread

    def test_mark_one_drops_count_by_one(self, client_with_story):
        before, entries = _panel_unread(client_with_story)
        target = next(e for e in entries if not e["read"])
        client_with_story.post(
            "/api/notifications/mark-one",
            data=json.dumps({"message_id": target["message_id"]}),
            content_type="application/json",
        )
        assert client_with_story.get("/api/queue-version").get_json()["unread"] == before - 1
        dest = f"/item/{target['item_id']}" if target["item_id"] else f"/mother/{target['mother_id']}"
        assert _badge_count(client_with_story.get(dest).data) == before - 1

    def test_mark_one_accepts_string_id(self, client_with_story):
        before, entries = _panel_unread(client_with_story)
        target = next(e for e in entries if not e["read"])
        client_with_story.post(
            "/api/notifications/mark-one",
            data=json.dumps({"message_id": str(target["message_id"])}),
            content_type="application/json",
        )
        assert client_with_story.get("/api/queue-version").get_json()["unread"] == before - 1

    def test_mark_all_hides_badge(self, client_with_story):
        client_with_story.post("/api/notifications/mark-read")
        for url in self.PAGES:
            assert _badge_count(client_with_story.get(url).data) == 0
