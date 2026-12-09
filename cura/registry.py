"""Import a health unit's registry of consented mothers from a spreadsheet (CSV).

The nurse enrols a mother at the first postpartum call, records her consent and
asks whether it is safe to text. The unit exports those rows; we import them.

Every row is checked. Bad rows are rejected with plain reasons and nothing is
half-imported. Re-running the same file is safe: unchanged rows are skipped and
changed rows are updated (and their future check-ins rebuilt).
"""

from __future__ import annotations

import csv
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from . import audit, clock
from .config import LANGUAGE_NAMES, SUPPORTED_LANGUAGES
from .db import transaction
from .queue import neutral_by_safety_finding
from .schedule import build_plan, rebuild_future_plan

REQUIRED_COLUMNS = (
    "registry_id", "unit_id", "unit_name", "nurse_id", "nurse_name", "first_name", "phone", "language",
    "discharge_date", "baby_birth_date", "consent_recorded_at", "consent_by", "safe_to_text",
)
OPTIONAL_COLUMNS = ("quiet_start_hour", "quiet_end_hour")
_ID = re.compile(r"^[A-Za-z0-9\-]{1,32}$")
_PLAN_FIELDS = ("discharge_date", "baby_birth_date", "safe_to_text")
_UPDATABLE = ("first_name", "phone", "language", "discharge_date", "baby_birth_date", "consent_recorded_at",
              "consent_by", "safe_to_text", "quiet_start_hour", "quiet_end_hour", "nurse_id")


@dataclass
class ImportReport:
    imported: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    not_enrolled: list[tuple[int, str, str]] = field(default_factory=list)   # (row, id, reason)
    rejected: list[tuple[int, str, list[str]]] = field(default_factory=list)  # (row, id, reasons)

    def summary(self) -> str:
        lines = [f"Imported {len(self.imported)}, updated {len(self.updated)}, unchanged {len(self.unchanged)}, "
                 f"not enrolled by text {len(self.not_enrolled)}, rejected {len(self.rejected)}."]
        for row, rid, reason in self.not_enrolled:
            lines.append(f"  Row {row} ({rid}): not enrolled by text. {reason}")
        for row, rid, reasons in self.rejected:
            lines.append(f"  Row {row} ({rid or 'no id'}): rejected. " + " ".join(reasons))
        return "\n".join(lines)


def normalize_phone(raw: str) -> str | None:
    """North American numbers to E.164 (+1XXXXXXXXXX)."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10:
        digits = "1" + digits
    if len(digits) == 11 and digits.startswith("1") and digits[1] not in "01":
        return "+" + digits
    return None


def _date(value: str, label: str, errors: list[str]) -> date | None:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        errors.append(f"{label} must be a date like 2026-12-01.")
        return None


def validate_row(row: dict[str, str], today: date) -> tuple[dict | None, list[str], str | None]:
    """Returns (clean record, errors, not-enrolled reason)."""
    errors: list[str] = []
    rid = (row.get("registry_id") or "").strip()
    if not _ID.match(rid):
        errors.append("registry_id is missing or has invalid characters.")
    first_name = (row.get("first_name") or "").strip()
    if not first_name or len(first_name) > 40:
        errors.append("first_name is required (40 characters at most).")
    phone = normalize_phone(row.get("phone", ""))
    if phone is None:
        errors.append("phone must be a 10-digit Canadian or US number.")
    language = (row.get("language") or "").strip().lower()
    if language not in SUPPORTED_LANGUAGES:
        names = ", ".join(f"{code} ({LANGUAGE_NAMES[code]})" for code in SUPPORTED_LANGUAGES)
        errors.append(f"language must be one of {names}.")
    birth = _date(row.get("baby_birth_date", ""), "baby_birth_date", errors)
    discharge = _date(row.get("discharge_date", ""), "discharge_date", errors)
    if birth and birth > today:
        errors.append("baby_birth_date is in the future.")
    if birth and birth < today - timedelta(days=365):
        errors.append("baby is over one year old, so the program has ended.")
    if birth and discharge and not (birth <= discharge <= birth + timedelta(days=60)):
        errors.append("discharge_date must be on or after the birth, within 60 days.")
    consent_at = (row.get("consent_recorded_at") or "").strip()
    consent_by = (row.get("consent_by") or "").strip()
    if not consent_at or not consent_by:
        errors.append("consent must be recorded (consent_recorded_at and consent_by).")
    safe = (row.get("safe_to_text") or "").strip().lower()
    if safe not in {"yes", "neutral", "no"}:
        errors.append("safe_to_text must be yes, neutral or no.")
    quiet = []
    for col in OPTIONAL_COLUMNS:
        value = (row.get(col) or "").strip()
        if value == "":
            quiet.append(None)
        elif value.isdigit() and 0 <= int(value) <= 23:
            quiet.append(int(value))
        else:
            errors.append(f"{col} must be an hour from 0 to 23.")
    if len(quiet) == 2 and (quiet[0] is None) != (quiet[1] is None):
        errors.append("give both quiet_start_hour and quiet_end_hour, or neither.")
    for col in ("unit_id", "unit_name", "nurse_id", "nurse_name"):
        if not (row.get(col) or "").strip():
            errors.append(f"{col} is required.")

    if errors:
        return None, errors, None
    if safe == "no":
        return None, [], "Not safe to text, so her nurse follows up by phone."
    record = {
        "id": rid, "unit_id": row["unit_id"].strip(), "unit_name": row["unit_name"].strip(),
        "nurse_id": row["nurse_id"].strip(), "nurse_name": row["nurse_name"].strip(),
        "first_name": first_name, "phone": phone, "language": language,
        "discharge_date": discharge.isoformat(), "baby_birth_date": birth.isoformat(),
        "consent_recorded_at": consent_at, "consent_by": consent_by, "safe_to_text": safe,
        "quiet_start_hour": quiet[0], "quiet_end_hour": quiet[1],
    }
    return record, [], None


def import_csv(conn: sqlite3.Connection, path: Path | str, actor: str = "system") -> ImportReport:
    report = ImportReport()
    today = clock.to_local(clock.now(conn)).date()
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"the file is missing columns: {', '.join(missing)}")
        rows = list(reader)

    seen_phones: dict[tuple[str, str], str] = {}
    for index, row in enumerate(rows, start=2):  # row 1 is the header
        record, errors, not_enrolled = validate_row(row, today)
        rid = (row.get("registry_id") or "").strip()
        if not_enrolled:
            report.not_enrolled.append((index, rid, not_enrolled))
            continue
        if errors:
            report.rejected.append((index, rid, errors))
            continue
        key = (record["unit_id"], record["phone"])
        if key in seen_phones and seen_phones[key] != record["id"]:
            report.rejected.append((index, rid, [f"phone is already used by {seen_phones[key]} in this file."]))
            continue
        seen_phones[key] = record["id"]
        clash = conn.execute("SELECT id FROM mothers WHERE unit_id = ? AND phone = ? AND id != ?",
                             (record["unit_id"], record["phone"], record["id"])).fetchone()
        if clash:
            report.rejected.append((index, rid, [f"phone is already registered to {clash['id']}."]))
            continue
        _upsert(conn, record, report, actor)

    audit.record(conn, actor, "registry_imported", None, file=Path(path).name,
                 imported=len(report.imported), updated=len(report.updated), unchanged=len(report.unchanged),
                 rejected=len(report.rejected), not_enrolled=len(report.not_enrolled))
    return report


def _upsert(conn: sqlite3.Connection, r: dict, report: ImportReport, actor: str) -> None:
    now = clock.iso(clock.now(conn))
    with transaction(conn):
        conn.execute("INSERT OR IGNORE INTO health_units (id, name) VALUES (?, ?)", (r["unit_id"], r["unit_name"]))
        conn.execute("INSERT OR IGNORE INTO nurses (id, unit_id, display_name) VALUES (?, ?, ?)",
                     (r["nurse_id"], r["unit_id"], r["nurse_name"]))
        existing = conn.execute("SELECT * FROM mothers WHERE id = ?", (r["id"],)).fetchone()
        if existing is None:
            conn.execute(
                "INSERT INTO mothers (id, unit_id, nurse_id, first_name, phone, language, discharge_date, "
                "baby_birth_date, consent_recorded_at, consent_by, safe_to_text, quiet_start_hour, quiet_end_hour, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (r["id"], r["unit_id"], r["nurse_id"], r["first_name"], r["phone"], r["language"],
                 r["discharge_date"], r["baby_birth_date"], r["consent_recorded_at"], r["consent_by"],
                 r["safe_to_text"], r["quiet_start_hour"], r["quiet_end_hour"], now, now))
            audit.record(conn, actor, "mother_enrolled", r["id"], language=r["language"],
                         safe_to_text=r["safe_to_text"], consent_by=r["consent_by"])
            mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (r["id"],)).fetchone()
            build_plan(conn, mother)
            report.imported.append(r["id"])
            return
        if existing["unit_id"] != r["unit_id"]:
            raise ValueError(f"{r['id']} belongs to another health unit")
        if (existing["safe_to_text"] == "neutral" and r["safe_to_text"] != "neutral"
                and neutral_by_safety_finding(conn, r["id"])):
            # A safety finding switched her to neutral: only a nurse, with a reason, switches back.
            r = dict(r, safe_to_text="neutral")
            audit.record(conn, actor, "import_kept_neutral", r["id"])
        changed = [c for c in _UPDATABLE if existing[c] != r[c]]
        if not changed:
            report.unchanged.append(r["id"])
            return
        sets = ", ".join(f"{c} = ?" for c in changed)
        conn.execute(f"UPDATE mothers SET {sets}, updated_at = ? WHERE id = ?",
                     [r[c] for c in changed] + [now, r["id"]])
        audit.record(conn, actor, "mother_updated", r["id"], fields=changed)
        if any(c in _PLAN_FIELDS for c in changed):
            rebuild_future_plan(conn, conn.execute("SELECT * FROM mothers WHERE id = ?", (r["id"],)).fetchone())
        report.updated.append(r["id"])


def enrol_one(conn: sqlite3.Connection, row: dict, actor: str) -> dict:
    """Enrol a single mother via a form submission.

    ``row`` must contain the same fields as a CSV row (registry_id, unit_id,
    unit_name, nurse_id, nurse_name, first_name, phone, language,
    discharge_date, baby_birth_date, consent_recorded_at, consent_by,
    safe_to_text).  Behaves identically to importing a one-row CSV.

    Returns a dict with keys:
      ok (bool), mother_id (str|None), errors (list[str]),
      not_enrolled (str|None), duplicate_id (str|None)
    """
    today = clock.to_local(clock.now(conn)).date()
    record, errors, not_enrolled = validate_row(row, today)
    if errors:
        return {"ok": False, "mother_id": None, "errors": errors,
                "not_enrolled": None, "duplicate_id": None}
    if not_enrolled:
        return {"ok": False, "mother_id": None, "errors": [],
                "not_enrolled": not_enrolled, "duplicate_id": None}

    # Check for duplicate phone in this unit (different mother id)
    if record:
        clash = conn.execute(
            "SELECT id FROM mothers WHERE unit_id = ? AND phone = ? AND id != ?",
            (record["unit_id"], record["phone"], record["id"]),
        ).fetchone()
        if clash:
            return {"ok": False, "mother_id": None,
                    "errors": ["This number is already enrolled."],
                    "not_enrolled": None, "duplicate_id": clash["id"]}

    report = ImportReport()
    _upsert(conn, record, report, actor)
    mother_id = record["id"]
    return {"ok": True, "mother_id": mother_id, "errors": [],
            "not_enrolled": None, "duplicate_id": None}
