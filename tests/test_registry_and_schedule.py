import csv
import shutil
from datetime import date

import pytest

from cura import audit, clock, gateway, schedule
from cura.registry import import_csv, normalize_phone
from tests.conftest import FIXTURES, last_out, messages


def test_messy_file_rejects_bad_rows_with_reasons(conn):
    report = import_csv(conn, FIXTURES / "messy_registry.csv")
    assert report.imported == ["T001", "T009"]
    rejected = {rid: " ".join(reasons) for _, rid, reasons in report.rejected}
    assert "language" in rejected["T002"]
    assert "phone" in rejected["T003"]
    assert "consent" in rejected["T004"]
    assert "already" in rejected["T006"]          # same phone as T001
    assert "future" in rejected["T007"]
    assert "quiet" in rejected["T008"]
    assert [rid for _, rid, _ in report.not_enrolled] == ["T005"]  # not safe to text
    assert conn.execute("SELECT COUNT(*) FROM mothers").fetchone()[0] == 2


def test_reimport_is_safe_and_updates_change_the_plan(conn, tmp_path):
    first = import_csv(conn, FIXTURES / "messy_registry.csv")
    again = import_csv(conn, FIXTURES / "messy_registry.csv")
    assert sorted(again.unchanged) == sorted(first.imported) and not again.imported

    # Change T001 to neutral wording: her future check-ins become neutral ones.
    path = tmp_path / "changed.csv"
    rows = list(csv.DictReader(open(FIXTURES / "messy_registry.csv", encoding="utf-8")))
    rows[0]["safe_to_text"] = "neutral"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    report = import_csv(conn, path)
    assert report.updated == ["T001"]
    kinds = {r["kind"] for r in conn.execute(
        "SELECT kind FROM checkins WHERE mother_id = 'T001' AND status = 'scheduled' AND kind != 'welcome'")}
    assert kinds == {"neutral"}


def test_phone_normalization():
    assert normalize_phone("(416) 555-0150") == "+14165550150"
    assert normalize_phone("1 416 555 0150") == "+14165550150"
    assert normalize_phone("555-0150") is None
    assert normalize_phone("+44 20 7946 0958") is None


def test_plan_has_the_agreed_check_ins():
    items = schedule.plan_items(date(2026, 1, 3), date(2026, 1, 1), neutral=False)
    labels = [i.label for i in items]
    assert labels[:5] == ["Day 3", "Day 7", "Week 2", "Week 4", "Week 6"]
    assert labels[5:] == [f"Month {m}" for m in range(2, 13)]
    assert {i.kind for i in items if i.label.startswith("Month")} == {"mood_monthly"}
    assert {i.kind for i in items if i.label.startswith("Week")} == {"danger_mood"}
    assert all(i.kind == "neutral" for i in schedule.plan_items(date(2026, 1, 3), date(2026, 1, 1), neutral=True))


def test_demo_sends_welcomes_then_todays_check_ins(demo):
    welcomes = demo.execute("SELECT COUNT(*) FROM messages WHERE template_key IN ('welcome', 'welcome_neutral')").fetchone()[0]
    assert welcomes == 40
    neutral_welcome = demo.execute("SELECT template_key FROM messages m JOIN mothers x ON x.id = m.mother_id "
                                   "WHERE x.safe_to_text = 'neutral' AND m.step_key = 'welcome'").fetchall()
    assert {r[0] for r in neutral_welcome} == {"welcome_neutral"}
    assert messages(demo, "M031")[-1]["step_key"] == "danger_signs"  # Mei's week 2


def test_quiet_hours_hold_check_ins(conn):
    clock.set_now(conn, clock.parse("2026-12-09T03:30:00+00:00"))  # 22:30 in Toronto
    import_csv(conn, FIXTURES / "messy_registry.csv")
    schedule.tick(conn)  # welcomes go at enrolment
    conn.execute("UPDATE checkins SET due_at = ? WHERE mother_id = 'T001' AND label = 'Day 7'",
                 (clock.iso(clock.now(conn)),))
    stats = schedule.tick(conn)
    assert stats["held_quiet_hours"] >= 1
    assert last_out(conn, "T001")["template_key"] == "welcome"


def test_silence_gets_one_reminder_then_a_nurse_call(demo):
    schedule.advance_and_tick(demo, hours=25)
    keys = [m["template_key"] for m in messages(demo, "M031")]
    assert keys.count("reminder") == 1
    schedule.advance_and_tick(demo, hours=25)
    item = demo.execute("SELECT * FROM queue_items WHERE mother_id = 'M031' AND status = 'open'").fetchone()
    assert item["tier"] == "yellow" and "No reply" in item["reason"]


def test_silence_after_a_concerning_reply_is_red(demo):
    gateway.receive(demo, "+14165550130", "0")          # Mei answers danger signs
    gateway.receive(demo, "+14165550130", "I feel so hopeless")  # free text mid-EPDS -> yellow, re-asked
    schedule.advance_and_tick(demo, hours=50)
    item = demo.execute("SELECT * FROM queue_items WHERE mother_id = 'M031' AND status = 'open'").fetchone()
    assert item["tier"] == "red"


def test_stop_in_her_language_ends_everything(demo):
    gateway.receive(demo, "+14165550130", "停止")
    mother = demo.execute("SELECT status FROM mothers WHERE id = 'M031'").fetchone()
    assert mother["status"] == "stopped"
    assert last_out(demo, "M031")["template_key"] == "stopped"
    left = demo.execute("SELECT COUNT(*) FROM checkins WHERE mother_id = 'M031' AND status IN ('scheduled', 'active')")
    assert left.fetchone()[0] == 0
    schedule.advance_and_tick(demo, hours=24 * 40)
    assert last_out(demo, "M031")["template_key"] == "stopped"


def test_after_stop_only_emergencies_get_a_reply(demo):
    gateway.receive(demo, "+14165550130", "STOP")
    gateway.receive(demo, "+14165550130", "thanks")
    assert last_out(demo, "M031")["template_key"] == "stopped"
    gateway.receive(demo, "+14165550130", "我胸口痛")
    # Round 3 (G4): rule-caught, sent before the model, so neutral; round 4 (A2): then "your nurse will contact you".
    assert [m["template_key"] for m in messages(demo, "M031")[-2:]] == ["emergency_neutral", "nurse_followup"]


@pytest.mark.parametrize("lang", ["pa", "ar"])
def test_punjabi_and_arabic_rows_are_rejected_with_a_language_error(conn, tmp_path, lang):
    rows = list(csv.DictReader(open(FIXTURES / "messy_registry.csv", encoding="utf-8")))
    rows[0]["language"] = lang
    path = tmp_path / "one.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerow(rows[0])
    report = import_csv(conn, path)
    assert not report.imported
    assert "language must be one of" in " ".join(report.rejected[0][2])
