"""Hosted demo mode for a public, read-mostly copy of the dashboard.

Set CURA_DEMO_SNAPSHOT to a SQLite file recorded on a machine running IBM Granite (the four
demo stories already played). On start, and on every demo reset, the working database is
replaced with a copy of that snapshot, so every visitor sees the recorded Granite results.
Granite itself does not run on the host; anything new typed into the phone simulator uses
the labelled offline stand-in. No triage logic changes in this mode.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from flask import Flask

from cura.config import ROOT, get_settings


def snapshot_path() -> Path | None:
    raw = os.environ.get("CURA_DEMO_SNAPSHOT", "").strip()
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    return path if path.is_file() else None


def is_hosted() -> bool:
    return snapshot_path() is not None


def restore(db_path: str | Path) -> None:
    """Copy the snapshot into the working database with SQLite's backup API (safe with open connections)."""
    snap = snapshot_path()
    if snap is None:
        raise RuntimeError("CURA_DEMO_SNAPSHOT is not set or the file does not exist")
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{snap}?mode=ro", uri=True)
    dst = sqlite3.connect(str(db_path))
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()


def install(app: Flask) -> None:
    hosted = is_hosted()

    @app.context_processor
    def _hosted_flag():
        return {"hosted_demo": hosted}

    if hosted:
        # Hosts such as Hugging Face Spaces show the app inside a frame on another site.
        # A default (SameSite=Lax) session cookie is not sent there, so sign-in would not stick.
        app.config.update(
            SESSION_COOKIE_SAMESITE="None",
            SESSION_COOKIE_SECURE=True,
            SESSION_COOKIE_PARTITIONED=True,
        )
        db_path = app.config.get("CURA_DB_PATH") or str(get_settings().db_path)
        restore(db_path)
