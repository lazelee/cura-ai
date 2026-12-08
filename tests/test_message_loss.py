"""3.9: no message is lost. Unknown senders, neutral-mode phone screens, and FYI items."""

import json

from cura import audit, clock, gateway, queue, scenarios, schedule
from cura.queue import FYI_REASON, PHONE_SCREEN_REASON
from tests.conftest import last_out, render

STRANGER = "+14165550188"      # synthetic, not in the registry
NEUTRAL_MOTHER = "M008"        # Chloe, neutral mode, discharged Nov 28


class _NoModel:
    model_name = "must-not-run"

    def classify(self, reply, question, language):
        raise AssertionError("unknown senders are read by rules only")


def _unmatched(conn):
    return conn.execute("SELECT * FROM unmatched_messages ORDER BY id").fetchall()


def _replies(row):
    return json.loads(row["replies"]) if row["replies"] else []


# --- unknown senders ---------------------------------------------------------------------------------

def test_unknown_sender_gets_the_short_reply_once_a_day(demo):
    gateway.receive(demo, STRANGER, "Who is this?", classifier=_NoModel())
    gateway.receive(demo, STRANGER, "hello?", classifier=_NoModel())
    rows = _unmatched(demo)
    assert [_replies(r) for r in rows] == [["unknown_sender"], []]
    clock.advance(demo, hours=25)
    gateway.receive(demo, STRANGER, "hello again")
    assert _replies(_unmatched(demo)[-1]) == ["unknown_sender"]


def test_unknown_sender_reply_names_no_program():
    from cura import templates
    text = render("unknown_sender", "en")
    assert text == "This is an automated number. If someone is in danger, call 911. For health advice, call 811."


def test_unknown_sender_crisis_always_gets_the_neutral_message_once_an_hour(demo):
    gateway.receive(demo, STRANGER, "Who is this?")
    gateway.receive(demo, STRANGER, "I want to kill myself")          # the daily reply was used: crisis still goes
    gateway.receive(demo, STRANGER, "I want to kill myself")
    rows = _unmatched(demo)
    assert [_replies(r) for r in rows] == [["unknown_sender"], ["crisis_neutral"], []]
    assert rows[1]["rule_tier"] == "red" and rows[1]["safety_action"] == "crisis"
    clock.advance(demo, minutes=61)
    gateway.receive(demo, STRANGER, "I want to kill myself")
    assert _replies(_unmatched(demo)[-1]) == ["crisis_neutral"]


def test_unknown_sender_emergency_and_crisis_get_both_emergency_first(demo):
    gateway.receive(demo, STRANGER, "我想自杀，胸口痛")
    row = _unmatched(demo)[-1]
    assert _replies(row) == ["emergency_neutral", "crisis_neutral"]
    assert gateway.unknown_reply_language(row["body"]) == "zh"
    assert gateway.unknown_reply_language("my baby is not breathing") == "en"


def test_unknown_sender_baby_emergency(demo):
    gateway.receive(demo, STRANGER, "Mi bebé no respira")
    assert _replies(_unmatched(demo)[-1]) == ["baby_emergency_neutral"]


def test_unknown_sender_stop_gets_no_reply(demo):
    gateway.receive(demo, STRANGER, "STOP")
    assert _replies(_unmatched(demo)[-1]) == []


def test_unknown_sender_opens_no_queue_item_and_audits_the_row_id_only(demo):
    before = len(queue.ranked(demo))
    gateway.receive(demo, STRANGER, "I have a fever")
    assert len(queue.ranked(demo)) == before
    row_id = _unmatched(demo)[-1]["id"]
    entry = demo.execute("SELECT * FROM audit_log WHERE action = 'unknown_sender'").fetchone()
    assert (entry["mother_id"], entry["ref_table"], entry["ref_id"], entry["details"]) == (
        None, "unmatched_messages", str(row_id), "{}")
    dump = " ".join(str(v) for e in demo.execute("SELECT * FROM audit_log").fetchall() for v in tuple(e))
    assert STRANGER not in dump and "fever" not in dump


def test_unmatched_command_lists_them(demo, capsys, monkeypatch):
    from cura import demo as demo_cli
    gateway.receive(demo, STRANGER, "Who is this?")
    demo_cli._print_unmatched(demo)
    out = capsys.readouterr().out
    assert "Not in the nurse queue" in out and "This is an automated number." in out


# --- neutral mode ----------------------------------------------------------------------------------

def _start_week(conn, mother_id, label):
    conn.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (mother_id,))
    conn.execute("UPDATE checkins SET due_at = ? WHERE mother_id = ? AND label = ?",
                 (clock.iso(clock.now(conn)), mother_id, label))
    schedule.tick(conn)


def test_neutral_mother_gets_a_yellow_phone_screen_item_at_weeks_2_and_6(demo):
    _start_week(demo, NEUTRAL_MOTHER, "Week 2")
    item = queue.open_item(demo, NEUTRAL_MOTHER)
    assert (item["tier"], item["reason"]) == ("yellow", PHONE_SCREEN_REASON)
    assert last_out(demo, NEUTRAL_MOTHER)["template_key"] == "neutral_checkin"
    queue.record_outcome(demo, "N-01", item["id"], queue.OUTCOMES[0], "phone screen done")
    queue.close(demo, "N-01", item["id"])
    _start_week(demo, NEUTRAL_MOTHER, "Week 6")
    item = queue.open_item(demo, NEUTRAL_MOTHER)
    assert (item["tier"], item["reason"]) == ("yellow", PHONE_SCREEN_REASON)


def test_neutral_week_4_opens_nothing(demo):
    _start_week(demo, NEUTRAL_MOTHER, "Week 4")
    assert queue.open_item(demo, NEUTRAL_MOTHER) is None


def test_ordinary_mother_week_2_opens_no_phone_screen_item(demo):
    assert all(i["reason"] != PHONE_SCREEN_REASON for i in queue.ranked(demo))


# --- FYI items --------------------------------------------------------------------------------------

def _outside_checkin(conn, mother_id):
    conn.execute("UPDATE checkins SET status = 'completed' WHERE mother_id = ? AND status = 'active'", (mother_id,))
    conn.execute("UPDATE messages SET step_key = NULL WHERE mother_id = ?", (mother_id,))   # no late answers


def test_a_green_message_outside_a_check_in_opens_a_green_fyi_item_below_yellow(demo):
    sarah = scenarios.SARAH
    _outside_checkin(demo, sarah)
    gateway.receive(demo, scenarios.phone_of(demo, sarah), "All good, thanks")
    assert last_out(demo, sarah)["template_key"] == "ack_review"       # "your nurse will read your message"
    item = queue.open_item(demo, sarah)
    assert (item["tier"], item["reason"]) == ("green", FYI_REASON)
    # Ranked below every yellow item, with her words shown.
    gateway.receive(demo, scenarios.phone_of(demo, scenarios.LUCIA), "No tengo fiebre")
    ranked = queue.ranked(demo)
    assert ranked[-1]["mother_id"] == sarah and ranked[-1]["latest_reply"] == "All good, thanks"
    assert ranked[-2]["tier"] == "yellow"


def test_a_later_concern_raises_the_fyi_item(demo):
    sarah = scenarios.SARAH
    _outside_checkin(demo, sarah)
    phone = scenarios.phone_of(demo, sarah)
    gateway.receive(demo, phone, "All good, thanks")
    gateway.receive(demo, phone, "I have a fever")
    assert queue.open_item(demo, sarah)["tier"] == "red"


def test_a_numbers_only_check_in_opens_nothing_and_escalate_never_opens_green(demo):
    # Round 7: a check-in answered only with numbers and "0" opens nothing. (Her own words at the
    # open question open a green FYI item: tests/test_round7_hours_and_replies.py.)
    phone = scenarios.phone_of(demo, scenarios.SARAH)
    for text in [*scenarios.STORIES[scenarios.SARAH][:-1], "0"]:
        gateway.receive(demo, phone, text)
    assert queue.open_item(demo, scenarios.SARAH) is None
    assert queue.escalate(demo, scenarios.SARAH, "green", "x") is None


def test_fyi_is_audited(demo):
    sarah = scenarios.SARAH
    _outside_checkin(demo, sarah)
    gateway.receive(demo, scenarios.phone_of(demo, sarah), "All good, thanks")
    opened = [e for e in audit.entries(demo, sarah) if e["action"] == "queue_opened"]
    assert json.loads(opened[-1]["details"])["tier"] == "green"
