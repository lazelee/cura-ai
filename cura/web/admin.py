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

from flask import Response, current_app, render_template, request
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
        return [], [], "Save the file as CSV UTF-8 and try again."
    except csv.Error:
        return [], [], "This file can't be read as a CSV."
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
        return [], "Missing columns: " + ", ".join(missing) + ".", []
    if not rows:
        return [], "No rows in the file.", []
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
        "rejected": [{"row": r, "id": rid, "reason": " ".join(reasons)} for r, rid, reasons in report.rejected],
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
            return _import_page(conn, nurse, error="Choose a file.")
        if not upload.filename.lower().endswith(".csv"):
            return _import_page(conn, nurse, error="Only .csv files can be imported.")
        data = upload.stream.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            return _import_page(conn, nurse, error=f"File is over {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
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
            return _import_page(conn, nurse, error="The file couldn't be checked. Nothing was imported.")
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
            return _import_page(conn, nurse, error="This upload has expired. Upload the file again.")
        # Checked again: the database may have changed since the preview.
        rows, error, other_unit = _check_file(conn, path, _dashboard_unit(conn))
        if error or other_unit:
            _discard_upload(token)
            return _import_page(conn, nurse, error=error, other_unit=other_unit, file_name=path.name)
        try:
            report = registry.import_csv(conn, path, actor=nurse["id"])
        except Exception:
            return _import_page(conn, nurse, error="Import stopped with an error. Check Mothers before trying again.")
        finally:
            _discard_upload(token)
        view = _report_view(report, rows)
        return _import_page(conn, nurse, stage="done", file_name=path.name, **view)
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
        }
        return render_template("sms.html", nurse=nurse, provider=get_settings().sms_provider,
                               activity=activity, **_common(conn, nurse))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _clock(t: dtime) -> str:
    return t.strftime("%-I:%M %p")


def _recorded_model(conn) -> str | None:
    """The Granite model behind the recorded results the hosted demo restores, if any."""
    row = conn.execute("SELECT model_name FROM triage_results WHERE model_name LIKE 'ollama:%' "
                       "ORDER BY id DESC LIMIT 1").fetchone()
    return row["model_name"].removeprefix("ollama:") if row else None


@bp.route("/settings")
def settings_page():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            return redir
        from cura.web.hosted import is_hosted
        s = get_settings()
        c = s.clinical
        if s.ai_mode == "ollama":
            ai_mode, model = "IBM Granite (local)", s.ollama_model
        elif is_hosted() and _recorded_model(conn):
            ai_mode, model = "IBM Granite (recorded results)", _recorded_model(conn)
        else:
            ai_mode, model = "Offline stand-in", "None"
        days = hours_text("en").split(",")[0]

        def f(label, value):
            return {"label": label, "value": value}

        sections = [
            {"key": "unit", "title": "Health unit", "fields": [
                f("Program name", s.program_name),
                f("Health unit", s.health_unit),
                f("Time zone", s.timezone),
            ]},
            {"key": "hours", "title": "Nurse hours", "fields": [
                f("Days", days),
                f("Opens", _clock(s.nurse_open)),
                f("Closes", _clock(s.nurse_close)),
                f("Check-ins sent", _clock(dtime(s.send_hour))),
                f("Quiet hours", f"{_clock(dtime(s.quiet_start_hour))} – {_clock(dtime(s.quiet_end_hour))}"),
                f("Holidays", ", ".join(d.isoformat() for d in s.holidays) or "None"),
            ]},
            {"key": "ai", "title": "AI", "fields": [
                f("Mode", ai_mode),
                f("Model", model),
                f("Send to nurse below confidence", f"{c.min_model_confidence:.0%}"),
            ]},
            {"key": "safety", "title": "Safety", "fields": [
                f("Health line", s.health_line),
                f("PHQ-2 red at", c.phq2_red_at),
                f("GAD-2 red at", c.gad2_red_at),
                f("Item 9 crisis", "Any answer but \u201cNot at all\u201d"),
                f("EPDS yellow / red", f"{c.epds_yellow_at} / {c.epds_red_at}"),
                f("Reminder after no reply", f"{c.reminder_after_hours} hours"),
                f("Nurse call after no reply", f"{c.nurse_call_after_hours} hours"),
            ]},
            {"key": "sms", "title": "Text messages", "fields": [
                f("SMS provider", "Simulated" if s.sms_provider == "simulated" else s.sms_provider),
            ]},
        ]
        languages = [(code, LANGUAGE_NAMES[code], True) for code in SUPPORTED_LANGUAGES]
        return render_template("settings.html", nurse=nurse, sections=sections, languages=languages,
                               **_common(conn, nurse))
    finally:
        conn.close()
