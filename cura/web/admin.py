"""Admin pages of the nurse dashboard: Import registry, SMS and Settings.

They only add pages. Importing calls the same registry.import_csv the command line uses,
so rows are checked, saved and audited exactly as before. SMS and Settings display the
running configuration and never edit it: the hosted demo is public, and credentials
belong in the server's .env, not in a web page.
"""

from __future__ import annotations

import csv
import io
import re
import secrets
import shutil
import tempfile
import time
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

from flask import Response, current_app, render_template, request, url_for
from werkzeug.utils import secure_filename

from cura import clock, registry
from cura.config import LANGUAGE_NAMES, SUPPORTED_LANGUAGES, get_settings
from cura.hours import hours_text
from cura.web import _get_conn
from cura.web.routes import _common, _mask_phone, _now_local, _require_nurse, bp

# ---------------------------------------------------------------------------
# Import registry
# ---------------------------------------------------------------------------

MAX_UPLOAD_BYTES = 1024 * 1024          # 1 MB: thousands of rows
_UPLOAD_ROOT = Path(tempfile.gettempdir()) / "cura-imports"
_TOKEN = re.compile(r"^[0-9a-f]{32}$")
_UPLOAD_MAX_AGE_S = 60 * 60
EXAMPLE_FILE = Path(__file__).resolve().parents[2] / "data" / "demo" / "import_example.csv"


def _prune_uploads() -> None:
    """Remove uploads that were never confirmed or cancelled."""
    if not _UPLOAD_ROOT.exists():
        return
    cutoff = time.time() - _UPLOAD_MAX_AGE_S
    for d in _UPLOAD_ROOT.iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _save_upload(data: bytes, original_name: str) -> str:
    _prune_uploads()
    token = secrets.token_hex(16)
    folder = _UPLOAD_ROOT / token
    folder.mkdir(parents=True, exist_ok=True)
    # The audit entry records the file name, so keep the nurse's (made safe), not a random one.
    name = secure_filename(original_name) or "registry.csv"
    if not name.lower().endswith(".csv"):
        name += ".csv"
    (folder / name).write_bytes(data)
    return token


def _upload_path(token: str) -> Path | None:
    """The saved file for this token, or None. The token is checked so it can never name another path."""
    if not token or not _TOKEN.match(token):
        return None
    folder = _UPLOAD_ROOT / token
    files = [p for p in folder.glob("*.csv") if p.is_file()] if folder.is_dir() else []
    return files[0] if len(files) == 1 else None


def _discard_upload(token: str) -> None:
    if token and _TOKEN.match(token):
        shutil.rmtree(_UPLOAD_ROOT / token, ignore_errors=True)


def _read_rows(path: Path) -> tuple[list[dict], list[str], str | None]:
    """(rows, missing required columns, error). Same reading rules as registry.import_csv."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames or []
            rows = list(reader)
    except UnicodeDecodeError:
        return [], [], ("The file is not saved as UTF-8 text. In your spreadsheet, choose "
                        "Save as → CSV UTF-8, then upload it again.")
    except csv.Error:
        return [], [], "The file could not be read as a CSV. Check that it is a comma-separated file."
    if not fieldnames:
        return [], [], "The file is empty."
    missing = [c for c in registry.REQUIRED_COLUMNS if c not in fieldnames]
    return rows, missing, None


def _other_unit_rows(conn, rows: list[dict], unit_id: str) -> list[tuple[int, str, str]]:
    """Rows this dashboard must not import: another health unit's mothers.

    The registry import would add a new health unit for them, or stop part-way when the ID
    belongs to another unit, so the whole file is held back until they are removed.
    """
    found = []
    for index, row in enumerate(rows, start=2):  # row 1 is the header
        rid = (row.get("registry_id") or "").strip()
        row_unit = (row.get("unit_id") or "").strip()
        if row_unit and row_unit != unit_id:
            found.append((index, rid, f"is for health unit {row_unit}, not {unit_id}."))
            continue
        if rid:
            existing = conn.execute("SELECT unit_id FROM mothers WHERE id = ?", (rid,)).fetchone()
            if existing and existing["unit_id"] != unit_id:
                found.append((index, rid, "this registry ID belongs to another health unit."))
    return found


def _check_file(conn, path: Path, unit_id: str) -> tuple[list[dict], str | None, list]:
    """(rows, blocking error, other-unit rows). Nothing is written."""
    rows, missing, error = _read_rows(path)
    if error:
        return [], error, []
    if missing:
        return [], "The file is missing these columns: " + ", ".join(missing) + ".", []
    if not rows:
        return [], "The file has a header row but no mothers.", []
    return rows, None, _other_unit_rows(conn, rows, unit_id)


def _dry_run(conn, path: Path, actor: str) -> registry.ImportReport:
    """Run the real import inside one transaction and roll it back, so the preview shows exactly
    what Import will do (same checks, same order) while writing nothing, not even to the audit log."""
    conn.execute("BEGIN")
    try:
        return registry.import_csv(conn, path, actor=actor)
    finally:
        conn.execute("ROLLBACK")


def _rows_by_id(rows: list[dict]) -> dict[str, dict]:
    """The last row for each registry ID (what the import ends with when an ID repeats)."""
    by_id: dict[str, dict] = {}
    for row in rows:
        rid = (row.get("registry_id") or "").strip()
        if rid:
            by_id[rid] = row
    return by_id


def _people(ids: list[str], by_id: dict[str, dict]) -> list[dict]:
    out = []
    for rid in dict.fromkeys(ids):  # keep order, drop repeats
        row = by_id.get(rid, {})
        lang = (row.get("language") or "").strip().lower()
        out.append({
            "id": rid,
            "first_name": (row.get("first_name") or "").strip(),
            "language": LANGUAGE_NAMES.get(lang, lang),
            "phone": _mask_phone(row.get("phone") or ""),
            "nurse": (row.get("nurse_name") or "").strip(),
            "safe_to_text": (row.get("safe_to_text") or "").strip().lower(),
        })
    return out


def _report_view(report: registry.ImportReport, rows: list[dict]) -> dict:
    by_id = _rows_by_id(rows)
    return {
        "added": _people(report.imported, by_id),
        "updated": _people(report.updated, by_id),
        "unchanged": _people(report.unchanged, by_id),
        "not_enrolled": [{"row": r, "id": rid, "reason": reason} for r, rid, reason in report.not_enrolled],
        "rejected": [{"row": r, "id": rid, "reasons": reasons} for r, rid, reasons in report.rejected],
        "total_rows": len(rows),
    }


def _import_page(conn, nurse, **ctx):
    ctx.setdefault("error", None)
    ctx.setdefault("stage", "upload")
    return render_template(
        "import.html",
        nurse=nurse,
        required_columns=registry.REQUIRED_COLUMNS,
        optional_columns=registry.OPTIONAL_COLUMNS,
        languages=[(c, LANGUAGE_NAMES[c]) for c in SUPPORTED_LANGUAGES],
        max_mb=MAX_UPLOAD_BYTES // (1024 * 1024),
        has_example=EXAMPLE_FILE.is_file(),
        **ctx,
        **_common(conn, nurse),
    )


def _dashboard_unit(conn) -> str:
    row = conn.execute("SELECT id FROM health_units LIMIT 1").fetchone()
    return row["id"] if row else "TPH-DEMO"


@bp.route("/import", methods=["GET", "POST"])
def import_registry():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            return redir
        if request.method == "GET":
            return _import_page(conn, nurse)

        # Step 1: upload, check and preview. Nothing is saved to the database here.
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            return _import_page(conn, nurse, error="Choose a CSV file to upload.")
        if not upload.filename.lower().endswith(".csv"):
            return _import_page(conn, nurse, error="Choose a .csv file. Other file types can't be imported.")
        data = upload.stream.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            return _import_page(conn, nurse, error=f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB. "
                                                   "Split it into smaller files.")
        if not data.strip():
            return _import_page(conn, nurse, error="The file is empty.")

        token = _save_upload(data, upload.filename)
        path = _upload_path(token)
        rows, error, other_unit = _check_file(conn, path, _dashboard_unit(conn))
        if error or other_unit:
            _discard_upload(token)
            return _import_page(conn, nurse, error=error, other_unit=other_unit, file_name=path.name)
        try:
            report = _dry_run(conn, path, nurse["id"])
        except Exception:
            _discard_upload(token)
            return _import_page(conn, nurse, error="The file could not be checked. Nothing was imported.")
        view = _report_view(report, rows)
        return _import_page(conn, nurse, stage="preview", token=token, file_name=path.name, **view)
    finally:
        conn.close()


@bp.route("/import/confirm", methods=["POST"])
def import_registry_confirm():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            return redir
        token = request.form.get("token", "")
        if request.form.get("action") == "cancel":
            _discard_upload(token)
            return _import_page(conn, nurse, cancelled=True)
        path = _upload_path(token)
        if path is None:
            # Already imported (a refresh or a second click) or expired: never import twice.
            return _import_page(conn, nurse, error="This upload is no longer waiting. If you meant to import it, "
                                                   "upload the file again.")
        # Checked again: the database may have changed since the preview.
        rows, error, other_unit = _check_file(conn, path, _dashboard_unit(conn))
        if error or other_unit:
            _discard_upload(token)
            return _import_page(conn, nurse, error=error, other_unit=other_unit, file_name=path.name)
        try:
            report = registry.import_csv(conn, path, actor=nurse["id"])
        except Exception:
            return _import_page(conn, nurse, error="The import stopped with an error. Rows saved before it "
                                                   "are kept; check the Mothers page before trying again.")
        finally:
            _discard_upload(token)
        view = _report_view(report, rows)
        welcome = None
        if report.imported:
            marks = ",".join("?" * len(report.imported))
            first = conn.execute(f"SELECT MIN(due_at) AS due FROM checkins WHERE kind = 'welcome' "
                                 f"AND mother_id IN ({marks})", report.imported).fetchone()
            welcome = first["due"] if first else None
        return _import_page(conn, nurse, stage="done", file_name=path.name, welcome_due=welcome, **view)
    finally:
        conn.close()


@bp.route("/import/template.csv")
def import_template():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            return redir
    finally:
        conn.close()
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow([*registry.REQUIRED_COLUMNS, *registry.OPTIONAL_COLUMNS])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=cura_registry_template.csv"})


@bp.route("/import/example.csv")
def import_example():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            return redir
    finally:
        conn.close()
    if not EXAMPLE_FILE.is_file():
        return Response("Not found", status=404)
    return Response(EXAMPLE_FILE.read_bytes(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=cura_registry_example.csv"})


# ---------------------------------------------------------------------------
# SMS
# ---------------------------------------------------------------------------

def _local_day_bounds_utc(conn) -> tuple[str, str]:
    """Start and end of the demo clock's local day, as UTC ISO strings like the messages table stores."""
    local_now = _now_local(conn)
    start = datetime.combine(local_now.date(), dtime(0, 0), tzinfo=local_now.tzinfo)
    end = start + timedelta(days=1)
    return clock.iso(start), clock.iso(end)


@bp.route("/sms")
def sms_page():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            return redir
        start, end = _local_day_bounds_utc(conn)

        def count(sql: str, *args) -> int:
            return conn.execute(sql, args).fetchone()[0]

        activity = {
            "sent_today": count("SELECT COUNT(*) FROM messages WHERE direction = 'out' "
                                "AND created_at >= ? AND created_at < ?", start, end),
            "received_today": count("SELECT COUNT(*) FROM messages WHERE direction = 'in' "
                                    "AND created_at >= ? AND created_at < ?", start, end),
            "unknown_today": count("SELECT COUNT(*) FROM unmatched_messages "
                                   "WHERE received_at >= ? AND received_at < ?", start, end),
            "sent_total": count("SELECT COUNT(*) FROM messages WHERE direction = 'out'"),
            "received_total": count("SELECT COUNT(*) FROM messages WHERE direction = 'in'"),
            "unknown_total": count("SELECT COUNT(*) FROM unmatched_messages"),
        }
        last = conn.execute("SELECT MAX(created_at) FROM messages").fetchone()[0]
        return render_template("sms.html", nurse=nurse, provider=get_settings().sms_provider,
                               activity=activity, last_message_at=last, **_common(conn, nurse))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _hour(h: int) -> str:
    return dtime(h, 0).strftime("%-I %p").replace("AM", "a.m.").replace("PM", "p.m.")


@bp.route("/settings")
def settings_page():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            return redir
        s = get_settings()
        c = s.clinical
        groups = [
            {"title": "Health unit", "rows": [
                ("Program name", s.program_name, "CURA_PROGRAM_NAME"),
                ("Health unit", s.health_unit, "CURA_HEALTH_UNIT"),
                ("Time zone", s.timezone, "CURA_TIMEZONE"),
            ]},
            {"title": "Nurse hours", "rows": [
                ("Nurses read messages", hours_text("en"), "config.py (confirm with the health unit)"),
                ("Holidays", ", ".join(d.isoformat() for d in s.holidays) or "None set", "CURA_HOLIDAYS"),
                ("Check-ins sent at", _hour(s.send_hour), "config.py"),
                ("Quiet hours", f"{_hour(s.quiet_start_hour)} to {_hour(s.quiet_end_hour)} "
                                "(check-ins wait; safety replies never wait)", "config.py, or per mother in the registry"),
            ]},
            {"title": "AI", "rows": [
                ("Mode", "IBM Granite through Ollama, on this computer" if s.ai_mode == "ollama"
                 else "Offline stand-in (no AI; for tests and dry runs)", "CURA_AI_MODE"),
                ("Model", s.ollama_model if s.ai_mode == "ollama" else "None", "OLLAMA_MODEL"),
                ("Low-confidence cut-off", f"Below {c.min_model_confidence:.0%} goes to a nurse as yellow",
                 "config.py (clinical sign-off)"),
            ]},
            {"title": "Safety and triage", "rows": [
                ("Health line in safety messages", s.health_line, "HEALTH_LINE_NUMBER"),
                ("Mood screen item 9", "Any answer other than “Not at all” is a crisis",
                 "config.py (clinical sign-off)"),
                ("PHQ-2 red", f"{c.phq2_red_at} or more", "config.py (clinical sign-off)"),
                ("GAD-2 red", f"{c.gad2_red_at} or more", "config.py (clinical sign-off)"),
                ("EPDS by phone", f"Yellow at {c.epds_yellow_at}, red at {c.epds_red_at}",
                 "config.py (clinical sign-off)"),
                ("No reply", f"Reminder after {c.reminder_after_hours} hours, nurse call after "
                             f"{c.nurse_call_after_hours} hours", "config.py (clinical sign-off)"),
            ]},
            {"title": "Languages", "rows": [
                ("Supported", ", ".join(LANGUAGE_NAMES[x] for x in SUPPORTED_LANGUAGES),
                 "config.py, plus a reviewed message library for each new language"),
            ]},
            {"title": "Text messages", "rows": [
                ("Gateway", "Simulated (no real SMS is sent)" if s.sms_provider == "simulated" else s.sms_provider,
                 "CURA_SMS_PROVIDER"),
            ]},
        ]
        return render_template("settings.html", nurse=nurse, groups=groups, ai_mode=s.ai_mode,
                               **_common(conn, nurse))
    finally:
        conn.close()
