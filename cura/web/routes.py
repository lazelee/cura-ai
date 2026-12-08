"""All routes for the Cura nurse dashboard.

No triage or business logic lives here. Every action calls the existing
functions in cura.queue, cura.summary, cura.gateway, cura.schedule and
cura.scenarios so the audit trail is written exactly as it is from the CLI.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

from cura import clock, gateway, queue, schedule, scenarios, summary
from cura.config import LANGUAGE_NAMES, get_settings
from cura.hours import hours_text, is_open
from cura.tiers import TIERS
from cura.web import _get_conn

bp = Blueprint("web", __name__)

NURSE_ID = "N-01"   # demo nurse; a pilot would use a real login


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_local(conn: sqlite3.Connection) -> datetime:
    return clock.to_local(clock.now(conn))


def _granite_status() -> str:
    """Quick, non-blocking check: 'available' or 'offline'."""
    s = get_settings()
    if s.ai_mode != "ollama":
        return "offline"
    try:
        from cura import ollama
        ollama.list_models(s)
        return "available"
    except Exception:
        return "offline"


def _tier_counts(items: list[dict]) -> dict:
    counts = {"red": 0, "yellow": 0, "green": 0}
    for i in items:
        counts[i["tier"]] = counts.get(i["tier"], 0) + 1
    return counts


# ---------------------------------------------------------------------------
# Queue (home page)
# ---------------------------------------------------------------------------

@bp.route("/")
def index():
    conn = _get_conn(current_app._get_current_object())
    try:
        items = queue.ranked(conn)
        now_local = _now_local(conn)
        on_hours = is_open(clock.now(conn))
        granite = _granite_status()
        counts = _tier_counts(items)
        lang_names = LANGUAGE_NAMES
        auto = request.args.get("auto", "1")
        return render_template(
            "queue.html",
            items=items,
            now_local=now_local,
            on_hours=on_hours,
            granite=granite,
            counts=counts,
            lang_names=lang_names,
            auto_refresh=auto == "1",
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Queue item detail
# ---------------------------------------------------------------------------

@bp.route("/item/<int:item_id>", methods=["GET"])
def item_detail(item_id: int):
    conn = _get_conn(current_app._get_current_object())
    try:
        try:
            queue.record_view(conn, NURSE_ID, item_id)
        except LookupError:
            abort(404)

        item = conn.execute("SELECT * FROM queue_items WHERE id = ?", (item_id,)).fetchone()
        mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (item["mother_id"],)).fetchone()

        # Messages since the item opened
        msgs = conn.execute(
            "SELECT m.*, t.final_tier, t.safety_action, t.evidence, t.translation_en, "
            "       t.model_name "
            "FROM messages m "
            "LEFT JOIN triage_results t ON t.message_id = m.id "
            "WHERE m.mother_id = ? ORDER BY m.id",
            (item["mother_id"],),
        ).fetchall()

        # Pre-call summary (offline if Granite isn't reachable)
        use_model = _granite_status() == "available"
        sum_result = summary.precall_summary(conn, item["mother_id"], actor=NURSE_ID, use_model=use_model)

        outcomes = queue.OUTCOMES
        lang_name = LANGUAGE_NAMES.get(mother["language"], mother["language"])

        return render_template(
            "item.html",
            item=item,
            mother=mother,
            lang_name=lang_name,
            msgs=msgs,
            sum_result=sum_result,
            outcomes=outcomes,
            tiers=TIERS,
            now_local=_now_local(conn),
            on_hours=is_open(clock.now(conn)),
        )
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/override", methods=["POST"])
def item_override(item_id: int):
    to_tier = request.form.get("to_tier", "").strip()
    reason = request.form.get("reason", "").strip()
    conn = _get_conn(current_app._get_current_object())
    try:
        try:
            queue.override(conn, NURSE_ID, item_id, to_tier, reason)
            flash("Tier updated.", "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/outcome", methods=["POST"])
def item_outcome(item_id: int):
    outcome = request.form.get("outcome", "").strip()
    note = request.form.get("note", "").strip()
    conn = _get_conn(current_app._get_current_object())
    try:
        try:
            queue.record_outcome(conn, NURSE_ID, item_id, outcome, note)
            flash("Outcome recorded.", "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/close", methods=["POST"])
def item_close(item_id: int):
    conn = _get_conn(current_app._get_current_object())
    try:
        try:
            queue.close(conn, NURSE_ID, item_id)
            flash("Case closed.", "success")
            return redirect(url_for("web.index"))
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
            return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/epds", methods=["POST"])
def item_epds(item_id: int):
    try:
        total = int(request.form.get("epds_total", ""))
        q10 = request.form.get("epds_q10") == "yes"
    except ValueError:
        flash("EPDS total must be a whole number.", "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    conn = _get_conn(current_app._get_current_object())
    try:
        try:
            queue.record_epds_result(conn, NURSE_ID, item_id, total, q10)
            flash("EPDS result recorded.", "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/safe-to-text", methods=["POST"])
def item_safe_to_text(item_id: int):
    value = request.form.get("safe_to_text", "").strip()
    reason = request.form.get("reason", "").strip()
    conn = _get_conn(current_app._get_current_object())
    try:
        item = conn.execute("SELECT * FROM queue_items WHERE id = ?", (item_id,)).fetchone()
        if item is None:
            abort(404)
        try:
            queue.set_safe_to_text(conn, NURSE_ID, item["mother_id"], value, reason)
            flash("Safe-to-text updated.", "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/pause", methods=["POST"])
def item_pause(item_id: int):
    paused = request.form.get("paused") == "1"
    reason = request.form.get("reason", "").strip()
    conn = _get_conn(current_app._get_current_object())
    try:
        item = conn.execute("SELECT * FROM queue_items WHERE id = ?", (item_id,)).fetchone()
        if item is None:
            abort(404)
        try:
            queue.set_plan_paused(conn, NURSE_ID, item["mother_id"], paused, reason)
            flash(("Plan paused." if paused else "Plan resumed."), "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Mother profile
# ---------------------------------------------------------------------------

@bp.route("/mother/<mother_id>")
def mother_profile(mother_id: str):
    conn = _get_conn(current_app._get_current_object())
    try:
        mother = conn.execute("SELECT * FROM mothers WHERE id = ?", (mother_id,)).fetchone()
        if mother is None:
            abort(404)

        msgs = conn.execute(
            "SELECT m.*, t.final_tier, t.safety_action, t.translation_en, t.model_name "
            "FROM messages m LEFT JOIN triage_results t ON t.message_id = m.id "
            "WHERE m.mother_id = ? ORDER BY m.id",
            (mother_id,),
        ).fetchall()

        checkins = conn.execute(
            "SELECT * FROM checkins WHERE mother_id = ? ORDER BY due_at",
            (mother_id,),
        ).fetchall()

        audit_rows = conn.execute(
            "SELECT *, ts AS created_at FROM audit_log WHERE mother_id = ? ORDER BY id DESC LIMIT 50",
            (mother_id,),
        ).fetchall()

        open_item = queue.open_item(conn, mother_id)
        lang_name = LANGUAGE_NAMES.get(mother["language"], mother["language"])

        return render_template(
            "mother.html",
            mother=mother,
            lang_name=lang_name,
            msgs=msgs,
            checkins=checkins,
            audit_rows=audit_rows,
            open_item=open_item,
            now_local=_now_local(conn),
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Unknown numbers
# ---------------------------------------------------------------------------

@bp.route("/unmatched")
def unmatched():
    conn = _get_conn(current_app._get_current_object())
    try:
        rows = conn.execute(
            "SELECT * FROM unmatched_messages ORDER BY id DESC LIMIT 100"
        ).fetchall()
        return render_template("unmatched.html", rows=rows, now_local=_now_local(conn))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Demo controls
# ---------------------------------------------------------------------------

@bp.route("/demo")
def demo_page():
    conn = _get_conn(current_app._get_current_object())
    try:
        granite = _granite_status()
        now_local = _now_local(conn)
        on_hours = is_open(clock.now(conn))
        hours = hours_text("en")
        mothers = conn.execute(
            "SELECT id, first_name, language, status FROM mothers ORDER BY id"
        ).fetchall()
        return render_template(
            "demo.html",
            granite=granite,
            now_local=now_local,
            on_hours=on_hours,
            hours=hours,
            mothers=mothers,
            story_names={
                scenarios.SARAH: "Sarah (English, Week 4 — green FYI)",
                scenarios.MEI:   "Mei (Mandarin, Week 2 — mood screen red)",
                scenarios.CAMILLE: "Camille (French, Month 3 — crisis)",
                scenarios.LUCIA:   "Lucía (Spanish, Day 3 — emergency)",
            },
            lang_names=LANGUAGE_NAMES,
        )
    finally:
        conn.close()


@bp.route("/demo/reset", methods=["POST"])
def demo_reset():
    conn = _get_conn(current_app._get_current_object())
    try:
        from cura.db import init_db
        init_db(conn)
        scenarios.setup(conn)
        flash("Demo reset. Four mothers imported, check-ins sent.", "success")
        return redirect(url_for("web.demo_page"))
    finally:
        conn.close()


def _story_waiting(conn: sqlite3.Connection, mother_id: str) -> bool:
    """True while her check-in is still waiting for her first answer, so her story can be played.
    Once played, her check-in has moved on: replaying would send every "1" as free text outside a check-in."""
    checkin = conn.execute(
        "SELECT id, current_step FROM checkins WHERE mother_id = ? AND status = 'active' AND kind != 'welcome'",
        (mother_id,),
    ).fetchone()
    if checkin is None or checkin["current_step"] != 0:
        return False
    answered = conn.execute(
        "SELECT 1 FROM messages WHERE checkin_id = ? AND direction = 'in' LIMIT 1", (checkin["id"],)
    ).fetchone()
    return answered is None


def _first_name(conn: sqlite3.Connection, mother_id: str) -> str:
    row = conn.execute("SELECT first_name FROM mothers WHERE id = ?", (mother_id,)).fetchone()
    return row["first_name"] if row else mother_id


@bp.route("/demo/play/<mother_id>", methods=["POST"])
def demo_play(mother_id: str):
    if mother_id not in (scenarios.SARAH, scenarios.MEI, scenarios.CAMILLE, scenarios.LUCIA):
        abort(400)
    conn = _get_conn(current_app._get_current_object())
    try:
        name = _first_name(conn, mother_id)
        if not _story_waiting(conn, mother_id):
            flash(f"{name}'s story has already been played. Reset the demo database to play it again.", "warning")
            return redirect(url_for("web.demo_page"))
        scenarios.play(conn, mother_id)
        flash(f"{name}'s story played.", "success")
        return redirect(url_for("web.demo_page"))
    finally:
        conn.close()


@bp.route("/demo/play-all", methods=["POST"])
def demo_play_all():
    conn = _get_conn(current_app._get_current_object())
    try:
        played, skipped = [], []
        for mother_id in scenarios.PLAY_ORDER:
            name = _first_name(conn, mother_id)
            if _story_waiting(conn, mother_id):
                scenarios.play(conn, mother_id)
                played.append(name)
            else:
                skipped.append(name)
        if played:
            flash(f"Played: {', '.join(played)}.", "success")
        if skipped:
            flash(f"Skipped, already played: {', '.join(skipped)}. Reset the demo database to play "
                  f"{'it' if len(skipped) == 1 else 'them'} again.", "warning")
        return redirect(url_for("web.index"))
    finally:
        conn.close()


@bp.route("/demo/advance", methods=["POST"])
def demo_advance():
    try:
        hours_val = int(request.form.get("hours", "24"))
    except ValueError:
        hours_val = 24
    conn = _get_conn(current_app._get_current_object())
    try:
        schedule.advance_and_tick(conn, hours=hours_val)
        flash(f"Clock advanced {hours_val} h and scheduler ran.", "success")
        return redirect(url_for("web.demo_page"))
    finally:
        conn.close()


@bp.route("/demo/send", methods=["POST"])
def demo_send():
    """Phone simulator: text in as a chosen mother."""
    mother_id = request.form.get("mother_id", "").strip()
    text = request.form.get("text", "").strip()
    if not mother_id or not text:
        flash("Choose a mother and enter a message.", "error")
        return redirect(url_for("web.demo_page"))
    conn = _get_conn(current_app._get_current_object())
    try:
        phone = conn.execute("SELECT phone FROM mothers WHERE id = ?", (mother_id,)).fetchone()
        if phone is None:
            flash("Mother not found.", "error")
            return redirect(url_for("web.demo_page"))
        try:
            gateway.receive(conn, phone["phone"], text)
        except Exception as exc:
            flash(f"Error: {exc}", "error")
            return redirect(url_for("web.demo_page"))
        # Show what she was sent in reply
        last = conn.execute(
            "SELECT body FROM messages WHERE mother_id = ? AND direction = 'out' ORDER BY id DESC LIMIT 1",
            (mother_id,),
        ).fetchone()
        reply_text = last["body"] if last else "(no reply sent)"
        flash(f"Sent as {mother_id}. Reply: {reply_text}", "success")
        return redirect(url_for("web.mother_profile", mother_id=mother_id))
    finally:
        conn.close()
