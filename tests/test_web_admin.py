"""Admin pages: Import registry, SMS and Settings.

Covers the sidebar section, sign-in, the bell badge on the new pages (the badge once vanished
on every page except Home and Queue), the import preview writing nothing, confirm importing
exactly once, file checks, other-unit rows, and the read-only SMS and Settings pages.
"""

import io
import os
import re
import tempfile

import pytest

from cura import scenarios
from cura.config import ConfigError, Settings
from cura.db import connect
from cura.registry import OPTIONAL_COLUMNS, REQUIRED_COLUMNS
from cura.web import create_app
from cura.web.admin import EXAMPLE_FILE, MAX_UPLOAD_BYTES

NURSE_ID = "N-01"
TABLES = ("mothers", "checkins", "audit_log", "nurses", "health_units", "messages")
ADMIN_PAGES = ("/import", "/sms", "/settings")


@pytest.fixture(autouse=True)
def _uploads_in_tmp(tmp_path, monkeypatch):
    """Keep test uploads out of the system temp folder."""
    from cura.web import admin
    monkeypatch.setattr(admin, "_UPLOAD_ROOT", tmp_path / "cura-imports")


@pytest.fixture
def db_path():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    conn = connect(tmp.name)
    scenarios.setup(conn)
    conn.close()
    yield tmp.name
    os.unlink(tmp.name)


@pytest.fixture
def client(db_path):
    app = create_app(db_path=db_path)
    app.config["TESTING"] = True
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess["nurse_id"] = NURSE_ID
        yield c


@pytest.fixture
def anon(db_path):
    app = create_app(db_path=db_path)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def _counts(db_path):
    conn = connect(db_path)
    out = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}
    conn.close()
    return out


def _upload(client, data: bytes, name="registry.csv"):
    return client.post("/import", data={"file": (io.BytesIO(data), name)},
                       content_type="multipart/form-data")


def _token(html: str) -> str:
    m = re.search(r'name="token" value="([0-9a-f]{32})"', html)
    assert m, "no import token on the preview page"
    return m.group(1)


def _csv(*rows: str) -> bytes:
    header = ",".join(REQUIRED_COLUMNS)
    return ("\n".join([header, *rows]) + "\n").encode()


def _row(rid="W001", phone="4165550291", unit="TPH-DEMO", safe="yes", birth="2026-12-05", discharge="2026-12-07"):
    return (f"{rid},{unit},Toronto Public Health (demo),N-01,Priya (demo nurse),Test,{phone},en,"
            f"{discharge},{birth},{discharge},N-01,{safe}")


# ---------------------------------------------------------------------------
# Sidebar and page basics
# ---------------------------------------------------------------------------

class TestAdminSection:

    def test_sidebar_has_admin_section_between_main_pages_and_demo(self, client):
        html = client.get("/").data.decode()
        completed = html.index("<span class=\"sidebar-label\">Completed</span>")
        admin = html.index(">Admin</span>")
        imp = html.index(">Import registry</span>")
        sms = html.index(">SMS</span>")
        settings = html.index(">Settings</span>")
        demo = html.index(">Demo only</span>")
        assert completed < admin < imp < sms < settings < demo

    def test_existing_main_links_unchanged(self, client):
        html = client.get("/").data.decode()
        for label in ("Home", "Queue", "Mothers", "Check-ins", "Unknown numbers", "Completed", "Demo tools"):
            assert f'<span class="sidebar-label">{label}</span>' in html

    @pytest.mark.parametrize("url", ADMIN_PAGES)
    def test_pages_render(self, client, url):
        assert client.get(url).status_code == 200

    @pytest.mark.parametrize("url", ADMIN_PAGES)
    def test_active_link_marked(self, client, url):
        html = client.get(url).data.decode()
        assert html.count('aria-current="page"') == 1

    @pytest.mark.parametrize("url", (*ADMIN_PAGES, "/import/template.csv", "/import/example.csv"))
    def test_sign_in_required(self, anon, url):
        r = anon.get(url)
        assert r.status_code == 302 and "/signin" in r.headers["Location"]

    def test_confirm_requires_sign_in(self, anon, db_path):
        before = _counts(db_path)
        r = anon.post("/import/confirm", data={"token": "0" * 32, "action": "import"})
        assert r.status_code == 302 and "/signin" in r.headers["Location"]
        assert _counts(db_path) == before

    @pytest.mark.parametrize("url", ADMIN_PAGES)
    def test_bell_badge_present_on_admin_pages(self, client, url):
        """Regression: the bell count once vanished on pages other than Home and Queue."""
        html = client.get(url).data.decode()
        home = client.get("/").data.decode()
        badge = re.search(r'data-unread="(\d+)" data-unread-red="(\d+)"', html)
        home_badge = re.search(r'data-unread="(\d+)" data-unread-red="(\d+)"', home)
        assert badge and home_badge and badge.groups() == home_badge.groups()


# ---------------------------------------------------------------------------
# Import registry
# ---------------------------------------------------------------------------

class TestImportDownloads:

    def test_template_has_every_column_and_no_rows(self, client):
        r = client.get("/import/template.csv")
        assert r.mimetype == "text/csv"
        lines = r.data.decode().strip().splitlines()
        assert lines == [",".join([*REQUIRED_COLUMNS, *OPTIONAL_COLUMNS])]

    def test_example_file_is_served(self, client):
        r = client.get("/import/example.csv")
        assert r.status_code == 200 and r.data == EXAMPLE_FILE.read_bytes()


class TestImportPreview:

    def test_preview_writes_nothing(self, client, db_path):
        before = _counts(db_path)
        r = _upload(client, EXAMPLE_FILE.read_bytes(), "import_example.csv")
        assert r.status_code == 200
        assert _counts(db_path) == before

    def test_preview_of_example_file(self, client):
        html = _upload(client, EXAMPLE_FILE.read_bytes(), "import_example.csv").data.decode()
        assert "Nothing has been saved yet." in html
        counts = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", re.search(r'class="import-counts">(.*?)</ul>', html, re.S).group(1)))
        assert "3 new mothers" in counts and "1 to update" in counts
        assert "1 not enrolled by text" in counts and "1 rejected" in counts
        assert "phone must be a 10-digit" in html
        assert "Import 4 mothers" in html

    def test_preview_masks_phone_numbers(self, client):
        html = _upload(client, EXAMPLE_FILE.read_bytes(), "import_example.csv").data.decode()
        assert "555-0201" not in html and "5550201" not in html
        assert "••• ••• 201" in html

    def test_nothing_to_import_has_no_import_button(self, client):
        html = _upload(client, _csv(_row(safe="no"))).data.decode()
        assert "There is nothing new to import" in html
        assert 'value="import"' not in html


class TestImportConfirm:

    def test_confirm_imports_and_audits_as_the_nurse(self, client, db_path):
        html = _upload(client, EXAMPLE_FILE.read_bytes(), "import_example.csv").data.decode()
        before = _counts(db_path)
        r = client.post("/import/confirm", data={"token": _token(html), "action": "import"})
        out = r.data.decode()
        assert "3 enrolled, 1 updated" in out
        after = _counts(db_path)
        assert after["mothers"] == before["mothers"] + 3
        conn = connect(db_path)
        for rid in ("M101", "M102", "M103"):
            assert conn.execute("SELECT 1 FROM mothers WHERE id = ?", (rid,)).fetchone()
            assert conn.execute("SELECT 1 FROM checkins WHERE mother_id = ? AND kind = 'welcome'", (rid,)).fetchone()
        assert conn.execute("SELECT 1 FROM mothers WHERE id IN ('M104', 'M105')").fetchone() is None
        assert conn.execute("SELECT nurse_id FROM mothers WHERE id = 'M002'").fetchone()["nurse_id"] == "N-01"
        audit = conn.execute("SELECT actor, details FROM audit_log WHERE action = 'registry_imported' "
                             "ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        assert audit["actor"] == NURSE_ID and '"file": "import_example.csv"' in audit["details"]

    def test_refresh_or_second_click_never_imports_twice(self, client, db_path):
        html = _upload(client, EXAMPLE_FILE.read_bytes(), "import_example.csv").data.decode()
        token = _token(html)
        client.post("/import/confirm", data={"token": token, "action": "import"})
        after_first = _counts(db_path)
        r = client.post("/import/confirm", data={"token": token, "action": "import"})
        assert "no longer waiting" in r.data.decode()
        assert _counts(db_path) == after_first

    def test_cancel_changes_nothing(self, client, db_path):
        html = _upload(client, EXAMPLE_FILE.read_bytes(), "import_example.csv").data.decode()
        before = _counts(db_path)
        token = _token(html)
        r = client.post("/import/confirm", data={"token": token, "action": "cancel"})
        assert "Import cancelled" in r.data.decode()
        r = client.post("/import/confirm", data={"token": token, "action": "import"})
        assert "no longer waiting" in r.data.decode()
        assert _counts(db_path) == before

    @pytest.mark.parametrize("token", ("", "../../etc/passwd", "x" * 32, "0" * 31, "0" * 32))
    def test_bad_tokens_import_nothing(self, client, db_path, token):
        before = _counts(db_path)
        r = client.post("/import/confirm", data={"token": token, "action": "import"})
        assert "no longer waiting" in r.data.decode()
        assert _counts(db_path) == before

    def test_import_matches_command_line_import(self, client, db_path, tmp_path):
        """The page uses registry.import_csv, so the same file gives the same mothers and plans."""
        from cura.registry import import_csv
        other = tmp_path / "cli.db"
        conn = connect(other)
        scenarios.setup(conn)
        import_csv(conn, EXAMPLE_FILE, actor=NURSE_ID)
        cli = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM mothers WHERE id IN ('M101','M102','M103')")}
        cli_plans = conn.execute("SELECT mother_id, kind, label, due_at FROM checkins "
                                 "WHERE mother_id IN ('M101','M102','M103') ORDER BY mother_id, label").fetchall()
        conn.close()
        html = _upload(client, EXAMPLE_FILE.read_bytes(), "import_example.csv").data.decode()
        client.post("/import/confirm", data={"token": _token(html), "action": "import"})
        conn = connect(db_path)
        web = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM mothers WHERE id IN ('M101','M102','M103')")}
        web_plans = conn.execute("SELECT mother_id, kind, label, due_at FROM checkins "
                                 "WHERE mother_id IN ('M101','M102','M103') ORDER BY mother_id, label").fetchall()
        conn.close()
        assert web == cli
        assert [tuple(r) for r in web_plans] == [tuple(r) for r in cli_plans]


class TestImportFileChecks:

    def test_no_file(self, client):
        r = client.post("/import", data={}, content_type="multipart/form-data")
        assert "Choose a CSV file" in r.data.decode()

    def test_not_a_csv(self, client, db_path):
        before = _counts(db_path)
        r = _upload(client, b"%PDF-1.4", "registry.pdf")
        assert "Choose a .csv file" in r.data.decode()
        assert _counts(db_path) == before

    def test_too_large(self, client):
        r = _upload(client, b"a" * (MAX_UPLOAD_BYTES + 10))
        assert "larger than 1 MB" in r.data.decode()

    def test_empty(self, client):
        assert "The file is empty." in _upload(client, b"").data.decode()

    def test_header_only(self, client):
        assert "no mothers" in _upload(client, _csv()).data.decode()

    def test_missing_columns(self, client):
        r = _upload(client, b"registry_id,first_name\nW1,Test\n")
        assert "missing these columns" in r.data.decode() and "phone" in r.data.decode()

    def test_not_utf8(self, client):
        data = _csv(_row()).replace(b"Test", "Chloé".encode("latin-1"))
        assert "not saved as UTF-8" in _upload(client, data).data.decode()

    def test_other_health_unit_blocks_the_whole_file(self, client, db_path):
        before = _counts(db_path)
        html = _upload(client, _csv(_row("W001"), _row("W002", "4165550292", unit="OTHER-UNIT"))).data.decode()
        assert "Nothing was imported" in html and "another health unit" in html
        assert "Row 3 (W002)" in html
        assert 'name="token"' not in html
        assert _counts(db_path) == before

    def test_birth_after_demo_clock_is_rejected_with_reason(self, client):
        """Dates are checked against the demo clock, as everywhere else in Cura."""
        html = _upload(client, _csv(_row(birth="2026-12-20", discharge="2026-12-21"))).data.decode()
        assert "baby_birth_date is in the future." in html

    def test_errors_are_escaped(self, client):
        html = _upload(client, _csv(_row(rid="<script>x</script>"))).data.decode()
        assert "<script>x</script>" not in html


# ---------------------------------------------------------------------------
# SMS and Settings
# ---------------------------------------------------------------------------

class TestSmsPage:

    def test_shows_simulated_gateway(self, client):
        html = client.get("/sms").data.decode()
        assert "SIMULATED" in html and "no real SMS is sent" in html
        assert "CURA_SMS_PROVIDER=simulated" in html

    def test_counts_match_the_database(self, client, db_path):
        conn = connect(db_path)
        sent = conn.execute("SELECT COUNT(*) FROM messages WHERE direction = 'out'").fetchone()[0]
        received = conn.execute("SELECT COUNT(*) FROM messages WHERE direction = 'in'").fetchone()[0]
        conn.close()
        html = client.get("/sms").data.decode()
        assert f"<td>Texts sent to mothers</td><td>{sent}</td><td>{sent}</td>" in html  # all sent on the demo day
        assert f"<td>Replies from mothers</td><td>{received}</td><td>{received}</td>" in html

    def test_has_no_form(self, client):
        assert "<form" not in client.get("/sms").data.decode().split('class="admin-page"')[1]

    def test_viewing_writes_nothing(self, client, db_path):
        before = _counts(db_path)
        client.get("/sms")
        client.get("/settings")
        assert _counts(db_path) == before


class TestSettingsPage:

    def test_shows_running_settings(self, client):
        html = client.get("/settings").data.decode()
        for text in ("Toronto Public Health (demo)", "America/Toronto", "Monday to Friday", "811",
                     "English", "French", "Spanish", "Mandarin Chinese", "CURA_AI_MODE", "CURA_SMS_PROVIDER"):
            assert text in html
        assert "Offline stand-in" in html  # tests run with CURA_AI_MODE=offline

    def test_has_no_form(self, client):
        assert "<form" not in client.get("/settings").data.decode().split('class="admin-page"')[1]

    def test_shows_no_paths_or_urls(self, client):
        html = client.get("/settings").data.decode()
        assert ".db" not in html and "localhost:11434" not in html


class TestSmsProviderSetting:

    def test_default_is_simulated(self, monkeypatch):
        monkeypatch.delenv("CURA_SMS_PROVIDER", raising=False)
        assert Settings().sms_provider == "simulated"

    def test_blank_is_simulated(self, monkeypatch):
        monkeypatch.setenv("CURA_SMS_PROVIDER", "  ")
        assert Settings().sms_provider == "simulated"

    def test_unknown_provider_stops_startup(self, monkeypatch):
        monkeypatch.setenv("CURA_SMS_PROVIDER", "twilio")
        with pytest.raises(ConfigError, match="no adapter"):
            Settings()
