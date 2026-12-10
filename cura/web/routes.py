"""All routes for the Cura nurse dashboard.

No triage or business logic lives here. Every action calls the existing
functions in cura.queue, cura.summary, cura.gateway, cura.schedule and
cura.scenarios so the audit trail is written exactly as it is from the CLI.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from datetime import datetime, timedelta

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from cura import clock, gateway, metrics, queue, schedule, scenarios, summary
from cura.config import LANGUAGE_NAMES, get_settings
from cura.hours import hours_text, is_open
from cura.tiers import TIERS
from cura.web import _get_conn
from cura.web.display import _OUTCOME_LABELS

bp = Blueprint("web", __name__)


# ---------------------------------------------------------------------------
# Nurse session helpers
# ---------------------------------------------------------------------------

def _signed_in_nurse(conn: sqlite3.Connection) -> dict | None:
    """Return the nurse row for the signed-in nurse, or None."""
    nurse_id = session.get("nurse_id")
    if not nurse_id:
        return None
    row = conn.execute("SELECT * FROM nurses WHERE id = ?", (nurse_id,)).fetchone()
    return dict(row) if row else None


def _require_nurse(conn: sqlite3.Connection):
    """Return nurse dict or redirect to sign-in."""
    nurse = _signed_in_nurse(conn)
    if nurse is None:
        return None, redirect(url_for("web.signin"))
    return nurse, None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_local(conn: sqlite3.Connection) -> datetime:
    return clock.to_local(clock.now(conn))


# ---------------------------------------------------------------------------
# Granite status cache (30-second TTL, 1-second timeout on the HTTP check)
# ---------------------------------------------------------------------------

_granite_cache: dict = {"status": None, "checked_at": 0.0}
_granite_lock = threading.Lock()


def _granite_status() -> str:
    """Cached Granite availability check. At most one HTTP call per 30 seconds."""
    with _granite_lock:
        age = time.monotonic() - _granite_cache["checked_at"]
        if _granite_cache["status"] is not None and age < 30:
            return _granite_cache["status"]
    s = get_settings()
    if s.ai_mode != "ollama":
        result = "offline"
    else:
        try:
            import requests as _req
            from cura import ollama as _ol
            resp = _req.get(s.ollama_url + "/api/tags", timeout=1)
            result = "available" if resp.status_code == 200 else "offline"
        except Exception:
            result = "offline"
    with _granite_lock:
        _granite_cache["status"] = result
        _granite_cache["checked_at"] = time.monotonic()
    return result


# ---------------------------------------------------------------------------
# Pre-call summary cache: keyed by (mother_id, latest_triage_result_id)
# Thread-safe; a new message from the mother changes the key.
# ---------------------------------------------------------------------------

_summary_cache: dict = {}      # key → {"note": str, "source": str, "generated_at": str}
_summary_lock = threading.Lock()


def _summary_key(conn: sqlite3.Connection, mother_id: str) -> tuple:
    """Cache key: (mother_id, id of her most recent triage result)."""
    row = conn.execute(
        "SELECT id FROM triage_results WHERE mother_id = ? ORDER BY id DESC LIMIT 1",
        (mother_id,),
    ).fetchone()
    return (mother_id, row["id"] if row else 0)


def _cached_summary(key: tuple) -> dict | None:
    with _summary_lock:
        return _summary_cache.get(key)


def _store_summary(key: tuple, note: str, source: str, generated_at: str) -> None:
    with _summary_lock:
        _summary_cache[key] = {"note": note, "source": source, "generated_at": generated_at}


# ---------------------------------------------------------------------------
# Background summary worker: one thread, one job at a time
# ---------------------------------------------------------------------------

_bg_queue: list = []           # list of (mother_id, db_path, actor) tuples
_bg_lock = threading.Lock()
_bg_running = False


def _bg_worker() -> None:
    """Background thread: generate Granite summaries for queued items one at a time."""
    global _bg_running
    from cura.db import connect as _connect
    while True:
        with _bg_lock:
            if not _bg_queue:
                _bg_running = False
                return
            mother_id, db_path, actor = _bg_queue.pop(0)
        try:
            conn = _connect(db_path)
            try:
                key = _summary_key(conn, mother_id)
                if _cached_summary(key) is not None:
                    continue   # already cached by a nurse request
                if _granite_status() != "available":
                    continue
                result = summary.precall_summary(conn, mother_id, actor=actor, use_model=True)
                _store_summary(key, result["note"], result["source"],
                               clock.iso(clock.now(conn)))
            finally:
                conn.close()
        except Exception:
            pass   # never crash the worker


def _enqueue_background_summaries(all_items: list[dict], db_path: str) -> None:
    """Queue background Granite summary generation for items that have no cached summary.
    Red items first, then yellow. No-op when Granite is offline."""
    if _granite_status() != "available":
        return
    global _bg_running
    ordered = (
        [i for i in all_items if i["tier"] == "red"]
        + [i for i in all_items if i["tier"] == "yellow"]
    )
    with _bg_lock:
        queued_ids = {t[0] for t in _bg_queue}
        for i in ordered:
            mid = i["mother_id"]
            if mid not in queued_ids:
                _bg_queue.append((mid, db_path, "system"))
        if not _bg_running and _bg_queue:
            _bg_running = True
            t = threading.Thread(target=_bg_worker, daemon=True)
            t.start()


def _tier_counts(items: list[dict]) -> dict:
    counts = {"red": 0, "yellow": 0, "green": 0}
    for i in items:
        counts[i["tier"]] = counts.get(i["tier"], 0) + 1
    return counts


# Extra demo nurses: added automatically so the sign-in page has at least 3 names.
# These rows are only inserted if the unit already exists (i.e. after a demo reset).
_EXTRA_NURSES = [
    ("N-03", "TPH-DEMO", "Maya Chen (demo nurse)"),
]


def _ensure_demo_nurses(conn: sqlite3.Connection) -> None:
    """Insert extra demo nurse rows so the sign-in page shows at least 3 names."""
    unit_exists = conn.execute("SELECT 1 FROM health_units WHERE id = 'TPH-DEMO'").fetchone()
    if not unit_exists:
        return
    for nid, uid, name in _EXTRA_NURSES:
        conn.execute(
            "INSERT OR IGNORE INTO nurses (id, unit_id, display_name) VALUES (?, ?, ?)",
            (nid, uid, name),
        )
    conn.commit()


def _nurses(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    _ensure_demo_nurses(conn)
    return conn.execute("SELECT * FROM nurses ORDER BY id").fetchall()


def _mask_phone(phone: str) -> str:
    """Show only last 3 digits: ••• ••• 101"""
    if not phone:
        return "•••"
    digits = "".join(c for c in phone if c.isdigit())
    return f"••• ••• {digits[-3:]}" if len(digits) >= 3 else "•••"


def _baby_age(birth_date_str: str | None, now_local: datetime) -> str:
    """Human-friendly age: 'baby 3 days', 'baby 2 weeks', 'baby 3 months'."""
    if not birth_date_str:
        return ""
    try:
        birth = datetime.strptime(birth_date_str, "%Y-%m-%d").date()
        days = (now_local.date() - birth).days
        if days < 0:
            return ""
        if days < 14:
            return f"baby {days} day{'s' if days != 1 else ''}"
        if days < 60:
            weeks = days // 7
            return f"baby {weeks} week{'s' if weeks != 1 else ''}"
        months = days // 30
        return f"baby {months} month{'s' if months != 1 else ''}"
    except (ValueError, TypeError):
        return ""


# ---------------------------------------------------------------------------
# Bell notifications: one definition of "unread" shared by the badge and panel
# ---------------------------------------------------------------------------

# The bell lists inbound replies from the last 48 hours of demo-clock time.
_BELL_WINDOW = timedelta(hours=48)


def _bell_since(conn: sqlite3.Connection) -> str:
    return clock.iso(clock.now(conn) - _BELL_WINDOW)


def _bell_read_state() -> tuple[str, set]:
    """Read state is kept in the session: a mark-all timestamp plus individually read ids."""
    last_read = session.get("notifications_last_read") or "1970-01-01T00:00:00+00:00"
    read_set = set(session.get("notifications_read", []))
    return last_read, read_set


def _bell_is_read(msg_id: int, created_at: str, last_read: str, read_set: set) -> bool:
    return msg_id in read_set or created_at <= last_read


def _bell_unread(conn: sqlite3.Connection) -> dict:
    """Unread reply counts for the bell badge, over exactly the replies the panel lists."""
    if not session.get("nurse_id"):
        return {"unread": 0, "unread_red": 0}
    last_read, read_set = _bell_read_state()
    rows = conn.execute(
        "SELECT m.id, m.created_at, t.final_tier "
        "FROM messages m "
        "JOIN triage_results t ON t.message_id = m.id "
        "JOIN mothers mo ON mo.id = m.mother_id "
        "WHERE m.direction = 'in' AND m.created_at > ?",
        (_bell_since(conn),),
    ).fetchall()
    unread = 0
    unread_red = 0
    for r in rows:
        if not _bell_is_read(r["id"], r["created_at"], last_read, read_set):
            unread += 1
            if r["final_tier"] == "red":
                unread_red += 1
    return {"unread": unread, "unread_red": unread_red}


def _bell_context(conn: sqlite3.Connection) -> dict:
    counts = _bell_unread(conn)
    return {"bell_unread": counts["unread"], "bell_unread_red": counts["unread_red"]}


def _common(conn: sqlite3.Connection, nurse: dict | None = None) -> dict:
    now_local = _now_local(conn)
    return dict(
        now_local=now_local,
        on_hours=is_open(clock.now(conn)),
        granite=_granite_status(),
        lang_names=LANGUAGE_NAMES,
        signed_in=nurse,
        health_unit=get_settings().health_unit,
        **_bell_context(conn),
    )


# ---------------------------------------------------------------------------
# Sign-in
# ---------------------------------------------------------------------------

@bp.route("/signin", methods=["GET", "POST"])
def signin():
    conn = _get_conn(current_app._get_current_object())
    try:
        if request.method == "POST":
            nurse_id = request.form.get("nurse_id", "").strip()
            nurse = conn.execute("SELECT * FROM nurses WHERE id = ?", (nurse_id,)).fetchone()
            if nurse is None:
                flash("Nurse not found. Please choose your name.", "error")
            else:
                session["nurse_id"] = nurse["id"]
                flash(f"Signed in as {nurse['display_name']} ({nurse['id']}).", "success")
                return redirect(url_for("web.index"))
        nurses = _nurses(conn)
        return render_template("signin.html", nurses=nurses, **_common(conn))
    finally:
        conn.close()


@bp.route("/signout", methods=["POST"])
def signout():
    session.clear()
    flash("Signed out.", "success")
    return redirect(url_for("web.signin"))


# ---------------------------------------------------------------------------
# Home dashboard
# ---------------------------------------------------------------------------

@bp.route("/")
def index():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir

        now_local = _now_local(conn)
        all_items = queue.ranked(conn)
        counts = _tier_counts(all_items)

        # P0 home cards
        oldest_red = metrics.oldest_red_minutes(conn)
        top_red = [i for i in all_items if i["tier"] == "red"][:3]
        not_resp = metrics.not_responding(conn)
        done_today = metrics.completed_today(conn, nurse_id=nurse["id"])
        lang_counts = metrics.caseload_by_language(conn)

        return render_template(
            "home.html",
            nurse=nurse,
            counts=counts,
            oldest_red=oldest_red,
            top_red=top_red,
            not_responding=not_resp,
            done_today=done_today,
            lang_counts=lang_counts,
            baby_age=_baby_age,
            **_common(conn, nurse),
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Queue (filtered list)
# ---------------------------------------------------------------------------

@bp.route("/queue")
def queue_page():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir

        # --- filter parameters from GET ---
        tier_filter = request.args.getlist("tier")          # e.g. ["red","yellow"]
        lang_filter = request.args.get("lang", "").strip()
        assigned_filter = request.args.get("assigned", "")  # "mine" or ""
        q_filter = request.args.get("q", "").strip()

        all_items = queue.ranked(conn)
        now_local = _now_local(conn)
        counts = _tier_counts(all_items)

        # Apply filters
        filtered = all_items
        if tier_filter:
            filtered = [i for i in filtered if i["tier"] in tier_filter]
        if lang_filter:
            filtered = [i for i in filtered if i["language"] == lang_filter]
        if assigned_filter == "mine":
            filtered = [i for i in filtered if i.get("nurse_id") == nurse["id"]]
        if q_filter:
            q_low = q_filter.lower()
            filtered = [i for i in filtered if q_low in i["first_name"].lower()
                        or q_low in i["mother_id"].lower()]

        # Safety: warn if any red items are hidden
        total_red = counts["red"]
        shown_red = sum(1 for i in filtered if i["tier"] == "red")
        hidden_red = total_red - shown_red

        # Attach baby age to each item
        for i in filtered:
            i["baby_age"] = _baby_age(i.get("baby_birth_date"), now_local)

        # Determine available languages for filter dropdown
        languages = sorted({i["language"] for i in all_items})
        any_filter_active = bool(tier_filter or lang_filter or assigned_filter or q_filter)

        return render_template(
            "queue.html",
            items=filtered,
            all_items=all_items,
            counts=counts,
            hidden_red=hidden_red,
            tier_filter=tier_filter,
            lang_filter=lang_filter,
            assigned_filter=assigned_filter,
            q_filter=q_filter,
            languages=languages,
            any_filter_active=any_filter_active,
            nurse=nurse,
            **_common(conn, nurse),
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
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir
        nurse_id = nurse["id"]

        try:
            queue.record_view(conn, nurse_id, item_id)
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

        # Quick summary: template-built, instant, no Granite call during page render.
        # Granite summary is loaded async via /api/item/<id>/summary after the page opens.
        facts = summary.precall_facts(conn, item["mother_id"])
        quick_note = summary.offline_summary(facts)

        # Check if a cached Granite summary already exists (second visit = instant).
        key = _summary_key(conn, item["mother_id"])
        cached = _cached_summary(key)

        outcomes = queue.OUTCOMES
        lang_name = LANGUAGE_NAMES.get(mother["language"], mother["language"])
        now_local = _now_local(conn)

        return render_template(
            "item.html",
            item=item,
            mother=mother,
            lang_name=lang_name,
            msgs=msgs,
            quick_note=quick_note,
            cached_summary=cached,
            outcomes=outcomes,
            outcome_labels=_OUTCOME_LABELS,
            tiers=TIERS,
            nurse=nurse,
            baby_age=_baby_age(mother["baby_birth_date"], now_local),
            mask_phone=_mask_phone(mother["phone"]),
            **_common(conn, nurse),
        )
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/override", methods=["POST"])
def item_override(item_id: int):
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir
        to_tier = request.form.get("to_tier", "").strip()
        reason = request.form.get("reason", "").strip()
        try:
            queue.override(conn, nurse["id"], item_id, to_tier, reason)
            flash("Tier updated.", "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/close", methods=["POST"])
def item_close(item_id: int):
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir

        nurse_id = nurse["id"]
        typed_id = request.form.get("nurse_id_confirm", "").strip()
        outcome = request.form.get("outcome", "").strip()
        note = request.form.get("note", "").strip()

        # Nurse-ID sign-off check
        if typed_id != nurse_id:
            flash("Nurse ID does not match. Please type your ID exactly as shown.", "error")
            return redirect(url_for("web.item_detail", item_id=item_id))

        # Required notes
        needs_note = {"referred_emergency", "referred_crisis", "no_answer"}
        if outcome in needs_note and not note:
            flash("A note is required for this outcome.", "error")
            return redirect(url_for("web.item_detail", item_id=item_id))

        # Discreet mode voicemail check
        if outcome == "left_message":
            item_row = conn.execute("SELECT * FROM queue_items WHERE id = ?", (item_id,)).fetchone()
            if item_row:
                mom = conn.execute("SELECT * FROM mothers WHERE id = ?", (item_row["mother_id"],)).fetchone()
                if mom and mom["safe_to_text"] == "neutral":
                    confirm_neutral = request.form.get("confirm_neutral_message") == "1"
                    if not confirm_neutral:
                        flash("She is in discreet mode. Tick the confirmation before leaving a message.", "error")
                        return redirect(url_for("web.item_detail", item_id=item_id))

        try:
            if outcome:
                queue.record_outcome(conn, nurse_id, item_id, outcome, note)
            queue.close(conn, nurse_id, item_id)
            # Get mother name for confirmation
            item_row = conn.execute("SELECT mother_id FROM queue_items WHERE id = ?", (item_id,)).fetchone()
            mom = conn.execute("SELECT first_name FROM mothers WHERE id = ?",
                               (item_row["mother_id"],)).fetchone() if item_row else None
            name = mom["first_name"] if mom else "Case"
            flash(
                f"{name}'s case is marked done and moved to Completed.",
                "success",
            )
            return redirect(url_for("web.queue_page"))
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
            return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/outcome", methods=["POST"])
def item_outcome(item_id: int):
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir
        outcome = request.form.get("outcome", "").strip()
        note = request.form.get("note", "").strip()
        try:
            queue.record_outcome(conn, nurse["id"], item_id, outcome, note)
            flash("Outcome recorded.", "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/epds", methods=["POST"])
def item_epds(item_id: int):
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir
        try:
            total = int(request.form.get("epds_total", ""))
            q10 = request.form.get("epds_q10") == "yes"
        except ValueError:
            flash("EPDS total must be a whole number.", "error")
            return redirect(url_for("web.item_detail", item_id=item_id))
        try:
            queue.record_epds_result(conn, nurse["id"], item_id, total, q10)
            flash("EPDS result recorded.", "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/safe-to-text", methods=["POST"])
def item_safe_to_text(item_id: int):
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir
        value = request.form.get("safe_to_text", "").strip()
        reason = request.form.get("reason", "").strip()
        item = conn.execute("SELECT * FROM queue_items WHERE id = ?", (item_id,)).fetchone()
        if item is None:
            abort(404)
        try:
            queue.set_safe_to_text(conn, nurse["id"], item["mother_id"], value, reason)
            flash("Safe-to-text updated.", "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


@bp.route("/item/<int:item_id>/pause", methods=["POST"])
def item_pause(item_id: int):
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir
        paused = request.form.get("paused") == "1"
        reason = request.form.get("reason", "").strip()
        item = conn.execute("SELECT * FROM queue_items WHERE id = ?", (item_id,)).fetchone()
        if item is None:
            abort(404)
        try:
            queue.set_plan_paused(conn, nurse["id"], item["mother_id"], paused, reason)
            flash(("Plan paused." if paused else "Plan resumed."), "success")
        except (ValueError, LookupError) as exc:
            flash(str(exc), "error")
        return redirect(url_for("web.item_detail", item_id=item_id))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Completed page
# ---------------------------------------------------------------------------

@bp.route("/completed")
def completed_page():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir

        since_filter = request.args.get("since", "today")
        nurse_filter = request.args.get("nurse", "")
        outcome_filter = request.args.get("outcome", "")
        q_filter = request.args.get("q", "").strip()

        now_local = _now_local(conn)
        if since_filter == "today":
            from cura.metrics import _today_utc_start
            since_val = _today_utc_start(conn)
        elif since_filter == "7days":
            from cura import clock as _cl
            from datetime import timedelta, timezone
            d = _cl.to_local(_cl.now(conn)).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=6)
            since_val = d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
        else:
            since_val = None

        rows = queue.completed(
            conn,
            since=since_val,
            nurse_id=nurse_filter or None,
            outcome=outcome_filter or None,
            q=q_filter or None,
        )

        nurses = _nurses(conn)
        for r in rows:
            r["baby_age"] = _baby_age(None, now_local)  # birth_date not in completed dict yet

        return render_template(
            "completed.html",
            rows=rows,
            nurses=nurses,
            outcomes=queue.OUTCOMES,
            outcome_labels=_OUTCOME_LABELS,
            since_filter=since_filter,
            nurse_filter=nurse_filter,
            outcome_filter=outcome_filter,
            q_filter=q_filter,
            nurse=nurse,
            **_common(conn, nurse),
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Mother profile
# ---------------------------------------------------------------------------

@bp.route("/mother/<mother_id>")
def mother_profile(mother_id: str):
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir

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
        now_local = _now_local(conn)

        return render_template(
            "mother.html",
            mother=mother,
            lang_name=lang_name,
            msgs=msgs,
            checkins=checkins,
            audit_rows=audit_rows,
            open_item=open_item,
            baby_age=_baby_age(mother["baby_birth_date"], now_local),
            mask_phone=_mask_phone(mother["phone"]),
            nurse=nurse,
            **_common(conn, nurse),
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
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir
        rows = conn.execute(
            "SELECT * FROM unmatched_messages ORDER BY id DESC LIMIT 100"
        ).fetchall()
        return render_template("unmatched.html", rows=rows, nurse=nurse, **_common(conn, nurse))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Mothers list
# ---------------------------------------------------------------------------

@bp.route("/mothers")
def mothers_list():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir

        q_filter = request.args.get("q", "").strip()
        lang_filter = request.args.get("lang", "").strip()
        assigned_filter = request.args.get("assigned", "")
        status_filter = request.args.get("status", "").strip()
        has_open_filter = request.args.get("has_open", "")

        has_open = True if has_open_filter == "1" else (False if has_open_filter == "0" else None)
        nurse_id_filter = nurse["id"] if assigned_filter == "mine" else None

        rows = metrics.mothers_overview(
            conn,
            q=q_filter or None,
            language=lang_filter or None,
            nurse_id=nurse_id_filter,
            status=status_filter or None,
            has_open=has_open,
        )
        status_counts = metrics.mothers_status_counts(conn)
        languages = sorted({r["language"] for r in conn.execute("SELECT language FROM mothers").fetchall()})
        any_filter = bool(q_filter or lang_filter or assigned_filter or status_filter or has_open_filter)

        return render_template(
            "mothers.html",
            rows=rows,
            status_counts=status_counts,
            languages=languages,
            q_filter=q_filter,
            lang_filter=lang_filter,
            assigned_filter=assigned_filter,
            status_filter=status_filter,
            has_open_filter=has_open_filter,
            any_filter=any_filter,
            nurse=nurse,
            **_common(conn, nurse),
        )
    finally:
        conn.close()


# Registry validation messages name CSV columns; the enrol form shows the field labels instead.
_ENROL_FIELD_LABELS = (
    ("baby_birth_date", "Baby's birth date"),
    ("discharge_date", "Discharge date"),
    ("registry_id", "Registry ID"),
    ("first_name", "First name"),
)


def _enrol_error_text(err: str) -> str:
    for column, label in _ENROL_FIELD_LABELS:
        err = err.replace(column, label)
    if err.startswith("phone must"):
        err = "Phone" + err[len("phone"):]
    elif err.startswith("language must"):
        err = "Choose a language."
    elif err.startswith("baby is over"):
        err = "The baby is over one year old, so the program has ended."
    return err


@bp.route("/mothers/new", methods=["GET", "POST"])
def mothers_new():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir

        from cura import registry
        from cura.config import SUPPORTED_LANGUAGES

        nurses = _nurses(conn)
        field_errors: dict[str, str] = {}
        form_values: dict = {}
        # Date pickers: a baby is in the program for one year. Setting min and max also stops
        # browsers from accepting a 6-digit year when a nurse types the date.
        today_local = _now_local(conn).date()
        date_min = (today_local - timedelta(days=365)).isoformat()
        date_max = today_local.isoformat()

        if request.method == "POST":
            form = request.form
            consent_checked = form.get("consent") == "1"
            if not consent_checked:
                field_errors["consent"] = "Consent is required before enrolling."

            now_local = _now_local(conn)
            # Look up the health unit from the DB
            unit_row = conn.execute("SELECT id, name FROM health_units LIMIT 1").fetchone()
            unit_id = unit_row["id"] if unit_row else "TPH-DEMO"
            unit_name = unit_row["name"] if unit_row else "Toronto Public Health (demo)"
            row = {
                "registry_id": form.get("registry_id", "").strip(),
                "unit_id": unit_id,
                "unit_name": unit_name,
                "nurse_id": form.get("nurse_id", nurse["id"]).strip(),
                "nurse_name": conn.execute(
                    "SELECT display_name FROM nurses WHERE id = ?",
                    (form.get("nurse_id", nurse["id"]).strip(),)
                ).fetchone()["display_name"] if conn.execute(
                    "SELECT 1 FROM nurses WHERE id = ?",
                    (form.get("nurse_id", nurse["id"]).strip(),)
                ).fetchone() else nurse["display_name"],
                "first_name": form.get("first_name", "").strip(),
                "phone": form.get("phone", "").strip(),
                "language": form.get("language", "").strip(),
                "discharge_date": form.get("discharge_date", "").strip(),
                "baby_birth_date": form.get("baby_birth_date", "").strip(),
                "consent_recorded_at": now_local.strftime("%Y-%m-%dT%H:%M:%S"),
                "consent_by": nurse["id"],
                "safe_to_text": form.get("safe_to_text", "yes").strip(),
            }
            form_values = dict(form)

            # This form only adds new mothers. The registry import updates a matching ID,
            # so an existing ID would silently change that mother instead of enrolling one.
            existing = conn.execute(
                "SELECT id FROM mothers WHERE id = ?", (row["registry_id"],)
            ).fetchone() if row["registry_id"] else None
            if existing:
                field_errors["registry_id"] = (
                    "This registry ID is already enrolled. "
                    f"<a href=\"{url_for('web.mother_profile', mother_id=existing['id'])}\">View that mother.</a>"
                )

            if not field_errors:
                result = registry.enrol_one(conn, row, actor=nurse["id"])
                if result["ok"]:
                    # Find the welcome check-in due_at for the success message
                    welcome = conn.execute(
                        "SELECT due_at FROM checkins WHERE mother_id = ? AND kind = 'welcome'",
                        (result["mother_id"],)
                    ).fetchone()
                    welcome_time = ""
                    if welcome:
                        from cura.web.display import local_time
                        welcome_time = local_time(welcome["due_at"])
                    flash(
                        f"Enrolled. Her welcome text is scheduled for {welcome_time}."
                        if welcome_time else "Enrolled successfully.",
                        "success",
                    )
                    conn.close()
                    return redirect(url_for("web.mother_profile", mother_id=result["mother_id"]))
                errors, duplicate_id = result["errors"], result.get("duplicate_id")
            else:
                # Missing consent or a taken registry ID: still check the other fields,
                # so the nurse sees every problem at once instead of one per try.
                _, errors, _ = registry.validate_row(row, today_local)
                duplicate_id = None

            if field_errors or errors or duplicate_id:
                linked = {"registry_id"} if existing else set()
                if duplicate_id:
                    linked.add("phone")
                    field_errors["phone"] = (
                        f"This number is already enrolled. "
                        f"<a href=\"{url_for('web.mother_profile', mother_id=duplicate_id)}\">View that mother.</a>"
                    )
                for err in errors:
                    # Map validation error text to field names
                    if "first_name" in err:
                        field_errors.setdefault("first_name", err)
                    elif "phone" in err or "number" in err.lower():
                        field_errors.setdefault("phone", err)
                    elif "language" in err:
                        field_errors.setdefault("language", err)
                    elif "discharge_date" in err or "discharge" in err:
                        field_errors.setdefault("discharge_date", err)
                    elif "baby_birth_date" in err or "baby" in err.lower() or "birth" in err.lower():
                        field_errors.setdefault("baby_birth_date", err)
                    elif "consent" in err:
                        field_errors.setdefault("consent", err)
                    elif "registry_id" in err:
                        field_errors.setdefault("registry_id", err)
                    else:
                        field_errors.setdefault("_general", err)
                for key, err in field_errors.items():
                    if key not in linked:
                        field_errors[key] = _enrol_error_text(err)

        return render_template(
            "mothers_new.html",
            nurses=nurses,
            field_errors=field_errors,
            form_values=form_values,
            date_min=date_min,
            date_max=date_max,
            languages=SUPPORTED_LANGUAGES,
            nurse=nurse,
            **_common(conn, nurse),
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Check-ins page
# ---------------------------------------------------------------------------

@bp.route("/checkins")
def checkins_page():
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            conn.close()
            return redir

        period = request.args.get("period", "today")
        if period not in ("today", "week"):
            period = "today"
        status_filter = request.args.get("status", "").strip()
        lang_filter = request.args.get("lang", "").strip()
        assigned_filter = request.args.get("assigned", "")
        nurse_id_filter = nurse["id"] if assigned_filter == "mine" else None

        rows = metrics.checkins_overview(
            conn,
            period=period,
            status_filter=status_filter or None,
            language=lang_filter or None,
            nurse_id=nurse_id_filter,
        )
        ci_counts = metrics.checkins_status_counts(conn, period=period)
        languages = sorted({r["language"] for r in rows})

        return render_template(
            "checkins.html",
            rows=rows,
            ci_counts=ci_counts,
            period=period,
            status_filter=status_filter,
            lang_filter=lang_filter,
            assigned_filter=assigned_filter,
            languages=languages,
            nurse=nurse,
            **_common(conn, nurse),
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# API: pre-call summary (async Granite, cached)
# ---------------------------------------------------------------------------

@bp.route("/api/item/<int:item_id>/summary")
def api_item_summary(item_id: int):
    """Return the pre-call summary for an open item.

    Status values:
      "ready"       — Granite summary available (cached or just generated)
      "unavailable" — Granite offline or failed; quick summary returned
    """
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            return jsonify({"error": "unauthenticated"}), 401

        item = conn.execute("SELECT * FROM queue_items WHERE id = ?", (item_id,)).fetchone()
        if item is None:
            return jsonify({"error": "not found"}), 404

        mother_id = item["mother_id"]
        key = _summary_key(conn, mother_id)
        cached = _cached_summary(key)
        if cached:
            return jsonify({"status": "ready", **cached})

        # Not cached. Try to generate now (this is the async call from JS).
        if _granite_status() != "available":
            facts = summary.precall_facts(conn, mother_id)
            quick = summary.offline_summary(facts)
            return jsonify({"status": "unavailable", "note": quick, "source": "template"})

        # Generate the Granite summary synchronously (this call comes from JS, not page render).
        try:
            result = summary.precall_summary(conn, mother_id, actor=nurse["id"], use_model=True)
            generated_at = clock.iso(clock.now(conn))
            _store_summary(key, result["note"], result["source"], generated_at)
            return jsonify({"status": "ready", "note": result["note"],
                            "source": result["source"], "generated_at": generated_at})
        except Exception:
            facts = summary.precall_facts(conn, mother_id)
            quick = summary.offline_summary(facts)
            return jsonify({"status": "unavailable", "note": quick, "source": "template"})
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# API endpoint for auto-refresh poll + bell counts
# ---------------------------------------------------------------------------

@bp.route("/api/queue-version")
def api_queue_version():
    conn = _get_conn(current_app._get_current_object())
    try:
        row = conn.execute(
            "SELECT MAX(escalated_at) AS latest, COUNT(*) AS total "
            "FROM queue_items WHERE status = 'open'"
        ).fetchone()
        red_count = conn.execute(
            "SELECT COUNT(*) AS n FROM queue_items WHERE status = 'open' AND tier = 'red'"
        ).fetchone()["n"]

        # Unread counts for the bell, computed the same way as the panel's read flags
        bell = _bell_unread(conn)

        return jsonify({
            "latest": row["latest"],
            "total": row["total"],
            "red": red_count,
            "unread": bell["unread"],
            "unread_red": bell["unread_red"],
        })
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# API: notifications panel
# ---------------------------------------------------------------------------

@bp.route("/api/notifications")
def api_notifications():
    """Recent inbound replies for the bell panel. Newest first, up to `limit`."""
    conn = _get_conn(current_app._get_current_object())
    try:
        nurse, redir = _require_nurse(conn)
        if redir:
            return jsonify({"error": "unauthenticated"}), 401

        limit = min(int(request.args.get("limit", 30)), 100)
        since_ts = _bell_since(conn)

        rows = conn.execute(
            "SELECT m.id AS message_id, m.mother_id, mo.first_name, "
            "       t.final_tier, t.safety_action, mo.safe_to_text, "
            "       m.body, t.translation_en, t.evidence, "
            "       m.created_at, q.id AS item_id, t.model_name "
            "FROM messages m "
            "JOIN triage_results t ON t.message_id = m.id "
            "JOIN mothers mo ON mo.id = m.mother_id "
            "LEFT JOIN queue_items q ON q.mother_id = m.mother_id AND q.status = 'open' "
            "WHERE m.direction = 'in' AND m.created_at > ? "
            "ORDER BY m.id DESC LIMIT ?",
            (since_ts, limit),
        ).fetchall()

        last_read, read_set = _bell_read_state()

        from cura.web.display import plain_reason

        entries = []
        for r in rows:
            msg_id = r["message_id"]
            is_discreet = r["safe_to_text"] == "neutral"
            # Build 70-char summary: never expose words for discreet mothers
            if is_discreet:
                summary_text = "Reply received (discreet mode)"
            else:
                reason = r["safety_action"] or ""
                # Use plain_reason of the queue item reason or fall back to translation/words
                plain = plain_reason(reason) if reason else None
                if not plain:
                    words = r["translation_en"] or r["body"] or ""
                    plain = (words[:67] + "…") if len(words) > 70 else words
                summary_text = plain[:70]

            read = _bell_is_read(msg_id, r["created_at"], last_read, read_set)
            entries.append({
                "message_id": msg_id,
                "mother_id": r["mother_id"],
                "first_name": r["first_name"],
                "tier": r["final_tier"] or "green",
                "summary": summary_text,
                "at": r["created_at"],
                "read": read,
                "item_id": r["item_id"],
            })

        return jsonify({"entries": entries, **_bell_unread(conn)})
    finally:
        conn.close()


@bp.route("/api/notifications/mark-read", methods=["POST"])
def api_notifications_mark_read():
    """Mark all notifications as read (sets last_read to demo-clock now)."""
    nurse_id = session.get("nurse_id")
    if not nurse_id:
        return jsonify({"error": "unauthenticated"}), 401
    conn = _get_conn(current_app._get_current_object())
    try:
        session["notifications_last_read"] = clock.iso(clock.now(conn))
        session["notifications_read"] = []
        return jsonify({"ok": True})
    finally:
        conn.close()


@bp.route("/api/notifications/mark-one", methods=["POST"])
def api_notifications_mark_one():
    """Mark a single notification as read."""
    nurse_id = session.get("nurse_id")
    if not nurse_id:
        return jsonify({"error": "unauthenticated"}), 401
    msg_id = request.json.get("message_id") if request.is_json else None
    try:
        msg_id = int(msg_id) if msg_id is not None else None
    except (TypeError, ValueError):
        msg_id = None
    if msg_id is not None:
        read_set = list(session.get("notifications_read", []))
        if msg_id not in read_set:
            read_set.append(msg_id)
        session["notifications_read"] = read_set[-200:]  # cap at 200
    return jsonify({"ok": True})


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
        nurse = _signed_in_nurse(conn)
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
            signed_in=nurse,
            health_unit=get_settings().health_unit,
            **_bell_context(conn),
        )
    finally:
        conn.close()


@bp.route("/demo/reset", methods=["POST"])
def demo_reset():
    from . import hosted
    if hosted.is_hosted():
        app = current_app._get_current_object()
        hosted.restore(app.config.get("CURA_DB_PATH") or str(get_settings().db_path))
        with _summary_lock:
            _summary_cache.clear()
        flash("Demo reset to the recorded Granite results.", "success")
        return redirect(url_for("web.demo_page"))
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
