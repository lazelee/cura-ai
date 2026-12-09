"""Hosted demo mode: the dashboard loads a recorded snapshot and Reset restores it."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from cura.config import ROOT
from cura.web import create_app

SNAPSHOT = ROOT / "data" / "demo" / "hosted_snapshot.db"


def _count(db: Path, sql: str) -> int:
    conn = sqlite3.connect(str(db))
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def hosted_client(tmp_path, monkeypatch):
    from cura.web import routes
    monkeypatch.setenv("CURA_DEMO_SNAPSHOT", str(SNAPSHOT))
    monkeypatch.setitem(routes._granite_cache, "status", None)
    monkeypatch.setitem(routes._granite_cache, "checked_at", 0.0)
    db = tmp_path / "hosted.db"
    app = create_app(db_path=db)
    app.config["TESTING"] = True
    return app.test_client(), db


def test_snapshot_is_committed_with_granite_results():
    assert SNAPSHOT.is_file()
    assert _count(SNAPSHOT, "SELECT COUNT(*) FROM triage_results WHERE model_name LIKE 'ollama:granite%'") >= 4
    assert _count(SNAPSHOT, "SELECT COUNT(*) FROM queue_items WHERE status = 'open'") == 4


def test_hosted_start_loads_snapshot(hosted_client):
    client, db = hosted_client
    assert _count(db, "SELECT COUNT(*) FROM queue_items") == 4
    page = client.get("/signin").get_data(as_text=True)
    assert "hosted demo" in page


def test_hosted_reset_restores_snapshot(hosted_client):
    client, db = hosted_client
    with client.session_transaction() as sess:
        sess["nurse_id"] = "N-01"
    before = _count(db, "SELECT COUNT(*) FROM messages")
    client.post("/demo/send", data={"mother_id": "M001", "text": "feeling tired today"})
    assert _count(db, "SELECT COUNT(*) FROM messages") > before
    resp = client.post("/demo/reset", follow_redirects=True)
    assert "recorded Granite results" in resp.get_data(as_text=True)
    assert _count(db, "SELECT COUNT(*) FROM messages") == before


def test_hosted_sidebar_label(hosted_client):
    client, _ = hosted_client
    with client.session_transaction() as sess:
        sess["nurse_id"] = "N-01"
    page = client.get("/queue").get_data(as_text=True)
    assert "Granite: recorded results" in page


def test_local_mode_is_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv("CURA_DEMO_SNAPSHOT", raising=False)
    app = create_app(db_path=tmp_path / "local.db")
    page = app.test_client().get("/signin").get_data(as_text=True)
    assert "hosted demo" not in page
