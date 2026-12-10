"""Tests for dashboard P1: mothers list, enrolment, check-ins page.

Covers:
- metrics.mothers_overview(): filters (q, language, nurse, status, has_open),
  default sort order, no phone numbers.
- metrics.mothers_status_counts(): correct counts.
- GET /mothers: renders, sign-in required, filters, status bar.
- GET /mothers/new: renders, sign-in required.
- POST /mothers/new: consent required; enrolment success; invalid phone/dates;
  duplicate phone; signed-in nurse recorded; redirects to mother page.
- registry.enrol_one(): same result as import_csv for the same row;
  consent_by and audit entry use the actor; duplicate phone rejected.
- metrics.checkins_overview(): status mapping, ordering, period filter.
- metrics.checkins_status_counts(): correct counts.
- GET /checkins: renders, sign-in required, status filter.
"""

import os
import tempfile

import pytest

from cura import queue, scenarios
from cura.db import connect
from cura.web import create_app

NURSE_ID = "N-01"


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def _db():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_path = tmp.name
    conn = connect(db_path)
    scenarios.setup(conn)
    conn.close()
    yield db_path
    os.unlink(db_path)


@pytest.fixture
def _db_with_stories(_db):
    conn = connect(_db)
    scenarios.play(conn, scenarios.MEI)
    scenarios.play(conn, scenarios.LUCIA)
    conn.close()
    return _db


@pytest.fixture
def client(_db):
    app = create_app(db_path=_db)
    app.config["TESTING"] = True
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess["nurse_id"] = NURSE_ID
        yield c


@pytest.fixture
def client_no_session(_db):
    app = create_app(db_path=_db)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


@pytest.fixture
def client_stories(_db_with_stories):
    app = create_app(db_path=_db_with_stories)
    app.config["TESTING"] = True
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess["nurse_id"] = NURSE_ID
        yield c


# ---------------------------------------------------------------------------
# Helper: minimal valid enrolment row
# ---------------------------------------------------------------------------

def _enrol_row(conn, suffix="99", nurse_id=NURSE_ID, phone="4165550199"):
    unit = conn.execute("SELECT id, name FROM health_units LIMIT 1").fetchone()
    nurse = conn.execute("SELECT id, display_name FROM nurses WHERE id = ?", (nurse_id,)).fetchone()
    from cura import clock
    today = clock.to_local(clock.now(conn)).date()  # the demo clock's date, so the row is valid on any real day
    return {
        "registry_id": f"TEST-{suffix}",
        "unit_id": unit["id"],
        "unit_name": unit["name"],
        "nurse_id": nurse_id,
        "nurse_name": nurse["display_name"],
        "first_name": "TestMother",
        "phone": phone,
        "language": "en",
        "discharge_date": today.isoformat(),
        "baby_birth_date": today.isoformat(),
        "consent_recorded_at": today.isoformat() + "T09:00:00",
        "consent_by": nurse_id,
        "safe_to_text": "yes",
    }


# ===========================================================================
# Task 1: metrics.mothers_overview
# ===========================================================================

class TestMothersOverview:

    def test_returns_all_mothers_by_default(self, _db):
        from cura.metrics import mothers_overview
        conn = connect(_db)
        rows = mothers_overview(conn)
        total = conn.execute("SELECT COUNT(*) FROM mothers").fetchone()[0]
        conn.close()
        assert len(rows) == total

    def test_no_phone_in_results(self, _db):
        from cura.metrics import mothers_overview
        conn = connect(_db)
        rows = mothers_overview(conn)
        conn.close()
        phones = [r.get("phone") for r in rows]
        assert all(p is None for p in phones), "phone must never appear in mothers_overview results"

    def test_filter_by_q(self, _db):
        from cura.metrics import mothers_overview
        conn = connect(_db)
        rows = mothers_overview(conn, q="sarah")
        conn.close()
        assert all("sarah" in r["first_name"].lower() or "sarah" in r["id"].lower() for r in rows)
        assert len(rows) >= 1

    def test_filter_by_language(self, _db):
        from cura.metrics import mothers_overview
        conn = connect(_db)
        rows_es = mothers_overview(conn, language="es")
        rows_en = mothers_overview(conn, language="en")
        conn.close()
        assert all(r["language"] == "es" for r in rows_es)
        assert all(r["language"] == "en" for r in rows_en)

    def test_filter_by_nurse(self, _db):
        from cura.metrics import mothers_overview
        conn = connect(_db)
        rows = mothers_overview(conn, nurse_id="N-01")
        conn.close()
        assert all(r["nurse_id"] == "N-01" for r in rows)

    def test_filter_by_status(self, _db):
        from cura.metrics import mothers_overview
        conn = connect(_db)
        rows = mothers_overview(conn, status="active")
        conn.close()
        assert all(r["status"] == "active" for r in rows)

    def test_filter_has_open(self, _db_with_stories):
        from cura.metrics import mothers_overview
        conn = connect(_db_with_stories)
        rows_with = mothers_overview(conn, has_open=True)
        rows_without = mothers_overview(conn, has_open=False)
        total = conn.execute("SELECT COUNT(*) FROM mothers").fetchone()[0]
        conn.close()
        assert all(r["item_id"] is not None for r in rows_with)
        assert all(r["item_id"] is None for r in rows_without)
        assert len(rows_with) + len(rows_without) == total

    def test_default_order_red_first(self, _db_with_stories):
        from cura.metrics import mothers_overview
        conn = connect(_db_with_stories)
        rows = mothers_overview(conn)
        conn.close()
        tiers = [r["item_tier"] for r in rows]
        # Find first None (no open item)
        none_idx = next((i for i, t in enumerate(tiers) if t is None), len(tiers))
        # All items before none_idx should be non-None, ordered red ≤ yellow ≤ green
        _order = {"red": 0, "yellow": 1, "green": 2}
        with_items = [t for t in tiers[:none_idx] if t]
        ordered = sorted(with_items, key=lambda t: _order.get(t, 9))
        assert with_items == ordered, "open items must be red ≤ yellow ≤ green before no-item rows"

    def test_status_counts(self, _db):
        from cura.metrics import mothers_status_counts
        conn = connect(_db)
        counts = mothers_status_counts(conn)
        conn.close()
        assert isinstance(counts, dict)
        assert counts.get("active", 0) == sum(counts.values())  # all demo mothers are active


# ===========================================================================
# Task 1: /mothers page
# ===========================================================================

class TestMothersPage:

    def test_renders_ok(self, client):
        r = client.get("/mothers")
        assert r.status_code == 200
        assert b"Mothers" in r.data

    def test_requires_sign_in(self, client_no_session):
        r = client_no_session.get("/mothers")
        assert r.status_code == 302

    def test_shows_all_demo_mothers(self, client):
        r = client.get("/mothers")
        assert b"Sarah" in r.data or b"Mei" in r.data  # demo mothers present

    def test_filter_by_language_in_url(self, client):
        r = client.get("/mothers?lang=es")
        assert r.status_code == 200

    def test_filter_by_q(self, client):
        r = client.get("/mothers?q=sarah")
        assert r.status_code == 200
        assert b"Sarah" in r.data

    def test_no_phone_in_html(self, client):
        from cura.db import connect as _connect
        conn = _connect(client.application.config["CURA_DB_PATH"])
        phones = [row["phone"] for row in conn.execute("SELECT phone FROM mothers").fetchall()]
        conn.close()
        r = client.get("/mothers")
        body = r.data
        for phone in phones:
            if phone:
                assert phone.encode() not in body, f"Full phone {phone!r} in /mothers HTML"

    def test_has_open_filter(self, client_stories):
        r = client_stories.get("/mothers?has_open=1")
        assert r.status_code == 200

    def test_enrol_link_present(self, client):
        r = client.get("/mothers")
        assert b"Enrol" in r.data


# ===========================================================================
# Task 2: registry.enrol_one
# ===========================================================================

class TestEnrolOne:

    def test_enrol_one_creates_mother(self, _db):
        from cura.registry import enrol_one
        conn = connect(_db)
        row = _enrol_row(conn)
        result = enrol_one(conn, row, actor=NURSE_ID)
        conn.close()
        assert result["ok"] is True
        assert result["mother_id"] == "TEST-99"

    def test_enrol_one_builds_check_in_plan(self, _db):
        from cura.registry import enrol_one
        conn = connect(_db)
        row = _enrol_row(conn)
        enrol_one(conn, row, actor=NURSE_ID)
        checkins = conn.execute("SELECT * FROM checkins WHERE mother_id = 'TEST-99'").fetchall()
        conn.close()
        assert len(checkins) >= 1  # at least a welcome

    def test_enrol_one_matches_import_csv(self, _db):
        """enrol_one and import_csv on the same row produce the same DB state."""
        import csv, io
        from cura.registry import enrol_one, import_csv, REQUIRED_COLUMNS

        conn = connect(_db)
        row = _enrol_row(conn, suffix="AA", phone="4165550141")
        result = enrol_one(conn, dict(row), actor=NURSE_ID)
        assert result["ok"]
        m_enrol = dict(conn.execute("SELECT * FROM mothers WHERE id = 'TEST-AA'").fetchone())
        checkins_enrol = conn.execute("SELECT kind, label FROM checkins WHERE mother_id = 'TEST-AA' ORDER BY label").fetchall()
        conn.close()

        # import_csv with the same row (different id/phone to avoid clash)
        conn2 = connect(_db)
        row2 = _enrol_row(conn2, suffix="BB", phone="4165550142")
        # Write to a temp CSV
        import tempfile, os
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, newline="") as f:
            writer = csv.DictWriter(f, fieldnames=REQUIRED_COLUMNS)
            writer.writeheader()
            writer.writerow(row2)
            csv_path = f.name
        try:
            report = import_csv(conn2, csv_path, actor=NURSE_ID)
        finally:
            os.unlink(csv_path)
        m_csv = dict(conn2.execute("SELECT * FROM mothers WHERE id = 'TEST-BB'").fetchone())
        checkins_csv = conn2.execute("SELECT kind, label FROM checkins WHERE mother_id = 'TEST-BB' ORDER BY label").fetchall()
        conn2.close()

        # Same check-in plan structure
        assert [dict(c) for c in checkins_enrol] == [dict(c) for c in checkins_csv]
        # Same relevant fields (excluding id, phone, nurse_id which differ by design)
        for field in ("language", "safe_to_text", "status"):
            assert m_enrol[field] == m_csv[field], f"field {field} differs between enrol_one and import_csv"

    def test_enrol_one_requires_consent(self, _db):
        """safe_to_text='no' means she can't be enrolled by text."""
        from cura.registry import enrol_one
        conn = connect(_db)
        row = _enrol_row(conn)
        row["safe_to_text"] = "no"
        result = enrol_one(conn, row, actor=NURSE_ID)
        conn.close()
        assert result["ok"] is False
        assert result["not_enrolled"] is not None

    def test_enrol_one_invalid_phone(self, _db):
        from cura.registry import enrol_one
        conn = connect(_db)
        row = _enrol_row(conn)
        row["phone"] = "not-a-phone"
        result = enrol_one(conn, row, actor=NURSE_ID)
        conn.close()
        assert result["ok"] is False
        assert any("phone" in e.lower() for e in result["errors"])

    def test_enrol_one_invalid_date(self, _db):
        from cura.registry import enrol_one
        conn = connect(_db)
        row = _enrol_row(conn)
        row["baby_birth_date"] = "not-a-date"
        result = enrol_one(conn, row, actor=NURSE_ID)
        conn.close()
        assert result["ok"] is False

    def test_enrol_one_duplicate_phone(self, _db):
        from cura.registry import enrol_one
        conn = connect(_db)
        row1 = _enrol_row(conn, suffix="D1", phone="4165550150")
        enrol_one(conn, row1, actor=NURSE_ID)
        row2 = _enrol_row(conn, suffix="D2", phone="4165550150")  # same phone, different id
        result = enrol_one(conn, row2, actor=NURSE_ID)
        conn.close()
        assert result["ok"] is False
        assert result["duplicate_id"] == "TEST-D1"

    def test_enrol_one_records_nurse_in_audit(self, _db):
        from cura.registry import enrol_one
        conn = connect(_db)
        row = _enrol_row(conn)
        enrol_one(conn, row, actor=NURSE_ID)
        audit = conn.execute(
            "SELECT actor FROM audit_log WHERE action = 'mother_enrolled' AND mother_id = 'TEST-99'"
        ).fetchone()
        conn.close()
        assert audit is not None
        assert audit["actor"] == NURSE_ID


# ===========================================================================
# Task 2: /mothers/new page
# ===========================================================================

class TestMothersNewPage:

    def test_get_renders_ok(self, client):
        r = client.get("/mothers/new")
        assert r.status_code == 200
        assert b"Enrol" in r.data

    def test_requires_sign_in(self, client_no_session):
        r = client_no_session.get("/mothers/new")
        assert r.status_code == 302

    def test_post_consent_required(self, client):
        import datetime
        today = datetime.date.today().isoformat()
        r = client.post("/mothers/new", data={
            "registry_id": "WEB-01",
            "first_name": "Tester",
            "phone": "4165550198",
            "language": "en",
            "discharge_date": today,
            "baby_birth_date": today,
            "nurse_id": NURSE_ID,
            "safe_to_text": "yes",
            # consent checkbox NOT set
        }, follow_redirects=True)
        assert r.status_code == 200
        assert b"Consent" in r.data or b"consent" in r.data.lower()

    def test_post_success_redirects(self, client):
        import datetime
        today = datetime.date.today().isoformat()
        r = client.post("/mothers/new", data={
            "registry_id": "WEB-02",
            "first_name": "WebMother",
            "phone": "4165550197",
            "language": "en",
            "discharge_date": today,
            "baby_birth_date": today,
            "nurse_id": NURSE_ID,
            "safe_to_text": "yes",
            "consent": "1",
        }, follow_redirects=True)
        assert r.status_code == 200
        assert b"Enrolled" in r.data or b"welcome" in r.data.lower() or b"WebMother" in r.data

    def test_post_invalid_phone_shows_error(self, client):
        import datetime
        today = datetime.date.today().isoformat()
        r = client.post("/mothers/new", data={
            "registry_id": "WEB-03",
            "first_name": "PhoneError",
            "phone": "bad",
            "language": "en",
            "discharge_date": today,
            "baby_birth_date": today,
            "nurse_id": NURSE_ID,
            "safe_to_text": "yes",
            "consent": "1",
        }, follow_redirects=True)
        assert r.status_code == 200
        assert b"phone" in r.data.lower() or b"number" in r.data.lower()


# ===========================================================================
# Task 3: metrics.checkins_overview
# ===========================================================================

class TestCheckinsOverview:

    def test_returns_list(self, _db):
        from cura.metrics import checkins_overview
        conn = connect(_db)
        rows = checkins_overview(conn)
        conn.close()
        assert isinstance(rows, list)

    def test_status_mapping_answered(self, _db_with_stories):
        """Completed check-ins map to 'answered'."""
        from cura.metrics import checkins_overview
        conn = connect(_db_with_stories)
        rows = checkins_overview(conn, period="week")
        conn.close()
        statuses = {r["display_status"] for r in rows}
        # With stories played, there will be some check-ins — just verify mapping is valid
        valid = {"sent", "waiting", "answered", "no_reply", "due_later"}
        assert statuses <= valid

    def test_no_reply_comes_first(self, _db_with_stories):
        """No-reply entries must sort before all other statuses."""
        from cura.metrics import checkins_overview
        conn = connect(_db_with_stories)
        rows = checkins_overview(conn, period="week")
        conn.close()
        if not rows:
            return
        _order = {"no_reply": 0, "waiting": 1, "sent": 2, "answered": 3, "due_later": 4}
        statuses = [r["display_status"] for r in rows]
        sorted_statuses = sorted(statuses, key=lambda s: _order.get(s, 9))
        assert statuses == sorted_statuses, "check-ins must be ordered: no_reply, waiting, sent, answered, due_later"

    def test_filter_by_status(self, _db_with_stories):
        from cura.metrics import checkins_overview
        conn = connect(_db_with_stories)
        answered = checkins_overview(conn, period="week", status_filter="answered")
        conn.close()
        assert all(r["display_status"] == "answered" for r in answered)

    def test_filter_by_language(self, _db):
        from cura.metrics import checkins_overview
        conn = connect(_db)
        rows = checkins_overview(conn, period="week", language="en")
        conn.close()
        assert all(r["language"] == "en" for r in rows)

    def test_period_today_vs_week(self, _db):
        from cura.metrics import checkins_overview
        conn = connect(_db)
        today = checkins_overview(conn, period="today")
        week = checkins_overview(conn, period="week")
        conn.close()
        # Week should have at least as many as today
        assert len(week) >= len(today)

    def test_status_counts_sum(self, _db):
        from cura.metrics import checkins_overview, checkins_status_counts
        conn = connect(_db)
        rows = checkins_overview(conn, period="week")
        ci_counts = checkins_status_counts(conn, period="week")
        conn.close()
        assert sum(ci_counts.values()) == len(rows)

    def test_welcome_checkins_excluded(self, _db):
        from cura.metrics import checkins_overview
        conn = connect(_db)
        rows = checkins_overview(conn, period="week")
        conn.close()
        # Welcome check-ins should not appear on the check-ins page
        assert all(r["label"] != "Welcome" for r in rows)


# ===========================================================================
# Task 3: /checkins page
# ===========================================================================

class TestCheckinsPage:

    def test_renders_ok(self, client):
        r = client.get("/checkins")
        assert r.status_code == 200
        assert b"Check-ins" in r.data

    def test_requires_sign_in(self, client_no_session):
        r = client_no_session.get("/checkins")
        assert r.status_code == 302

    def test_note_present(self, client):
        r = client.get("/checkins")
        assert b"automatically" in r.data

    def test_period_filter_param(self, client):
        r = client.get("/checkins?period=week")
        assert r.status_code == 200

    def test_status_filter_param(self, client_stories):
        r = client_stories.get("/checkins?status=answered")
        assert r.status_code == 200

    def test_no_phone_in_html(self, client):
        from cura.db import connect as _connect
        conn = _connect(client.application.config["CURA_DB_PATH"])
        phones = [row["phone"] for row in conn.execute("SELECT phone FROM mothers").fetchall()]
        conn.close()
        r = client.get("/checkins?period=week")
        body = r.data
        for phone in phones:
            if phone:
                assert phone.encode() not in body, f"Phone {phone!r} found in /checkins HTML"


# ===========================================================================
# Enrol form: date fields, duplicate registry ID, visible errors
# ===========================================================================

def _form_dates(client):
    """The min and max the enrol form puts on its date fields (from the demo clock)."""
    import re
    html = client.get("/mothers/new").data.decode()
    m = re.search(r'id="enrol-birth"[^>]*data-min="([\d-]+)" data-max="([\d-]+)"', html, re.S)
    assert m, "baby's birth date field has no min/max"
    return m.group(1), m.group(2)


def _enrol_form(today, **overrides):
    data = {
        "registry_id": "WEB-10",
        "first_name": "FormMother",
        "phone": "4165550190",
        "language": "en",
        "discharge_date": today,
        "baby_birth_date": today,
        "nurse_id": NURSE_ID,
        "safe_to_text": "yes",
        "consent": "1",
    }
    data.update(overrides)
    return data


class TestEnrolForm:

    def test_date_fields_are_typed_fields_with_bounded_calendar(self, client):
        """A native date box accepts 2026-11-31 and 6-digit years, so the form uses typed
        fields (cura.js keeps the day within the month) and the picker only as a calendar."""
        import datetime
        lo, hi = _form_dates(client)
        lo_d, hi_d = datetime.date.fromisoformat(lo), datetime.date.fromisoformat(hi)
        assert (hi_d - lo_d).days == 365
        html = client.get("/mothers/new").data.decode()
        for fid, name in (("enrol-discharge", "discharge_date"), ("enrol-birth", "baby_birth_date")):
            tag = html.split(f'id="{fid}"')[1].split(">")[0]
            assert f'name="{name}"' in tag and 'type="text"' in tag and "data-date-field" in tag
        assert html.count(f'class="date-field-picker" tabindex="-1" aria-hidden="true"\n               min="{lo}" max="{hi}"') == 2
        # The calendar input has no name, so only the typed value is submitted.
        assert html.count('type="date"') == 2 and 'type="date" name=' not in html

    def test_typed_date_from_form_bounds_enrols(self, client):
        _, today = _form_dates(client)
        r = client.post("/mothers/new", data=_enrol_form(today), follow_redirects=True)
        assert b"Enrolled" in r.data
        assert b"FormMother" in client.get("/mothers").data

    def test_existing_registry_id_is_rejected_not_updated(self, client, _db):
        _, today = _form_dates(client)
        conn = connect(_db)
        before = dict(conn.execute("SELECT * FROM mothers WHERE id = 'M001'").fetchone())
        conn.close()
        r = client.post("/mothers/new", data=_enrol_form(today, registry_id="M001"))
        assert r.status_code == 200
        assert b"This registry ID is already enrolled" in r.data
        assert b'href="/mother/M001"' in r.data
        conn = connect(_db)
        after = dict(conn.execute("SELECT * FROM mothers WHERE id = 'M001'").fetchone())
        conn.close()
        assert after == before, "an existing mother must not be changed by the enrol form"

    def test_every_error_is_shown_at_once(self, client):
        _, today = _form_dates(client)
        r = client.post("/mothers/new", data=_enrol_form(
            today, registry_id="M001", discharge_date="", consent=""))
        html = r.data.decode()
        assert "She was not enrolled." in html
        assert "This registry ID is already enrolled" in html
        assert "Consent is required" in html
        assert "Discharge date must be a date" in html

    def test_errors_use_field_labels_not_column_names(self, client):
        _, today = _form_dates(client)
        r = client.post("/mothers/new", data=_enrol_form(
            today, discharge_date="202612-12-01", baby_birth_date=""))
        html = r.data.decode()
        assert "She was not enrolled." in html
        assert "Fix the 2 highlighted fields below" in html
        assert "Discharge date must be a date" in html
        assert "Baby's birth date must be a date" in html or "Baby&#39;s birth date must be a date" in html
        assert "discharge_date" not in html.split("<form")[1].split("</form>")[0].replace('name="discharge_date"', "")

    def test_day_that_does_not_exist_is_rejected(self, client):
        """Without JavaScript the typed field is plain text: the server must still refuse Nov 31."""
        lo, today = _form_dates(client)
        year = today[:4] if today[5:7] >= "12" else lo[:4]
        r = client.post("/mothers/new", data=_enrol_form(
            today, registry_id="WEB-11", discharge_date=f"{year}-11-31"))
        html = r.data.decode()
        assert "She was not enrolled." in html
        assert "Discharge date must be a date" in html
        assert b"WEB-11" not in client.get("/mothers").data

    def test_no_error_summary_on_first_visit(self, client):
        assert b"She was not enrolled" not in client.get("/mothers/new").data
