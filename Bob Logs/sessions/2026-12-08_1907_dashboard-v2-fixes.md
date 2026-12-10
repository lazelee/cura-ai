# Session Log: Dashboard v2 — Fixes (fast item page + notification bell)

**Date/time:** 2026-12-08 (Toronto time)
**Mode:** Agent

---

## Goal

Apply the two performance and UX fixes from `BOB_DASHBOARD_FIXES_2.md` on `dashboard-v2`:

**Fix 1 — Fast item page (target: ≤ 2 s)**
- Item page renders instantly with Quick summary (precall_facts + offline_summary); no Granite call during render.
- JS polls `/api/item/<id>/summary` after page load; swaps in Granite result when ready.
- In-memory summary cache keyed by `(mother_id, latest_triage_result_id)`, thread-safe `threading.Lock`.
- Background worker pre-generates summaries for red/yellow items on queue/home page load.
- `_granite_status()` cached 30 s, 1 s HTTP timeout.

**Fix 2 — Bell notification panel**
- Bell is now `<button aria-expanded aria-controls>` (not a link).
- Dropdown panel: 380 px, max 60% viewport height, scrollable.
- Each entry: urgency tag + first name + "N min ago" + 70-char plain-language summary.
- Discreet-mode mothers: "Reply received (discreet mode)".
- `GET /api/notifications?limit=30` — returns entries from last 48 h demo-clock time.
- `POST /api/notifications/mark-read` and `POST /api/notifications/mark-one`.
- `/api/queue-version` extended with `unread` and `unread_red`.
- Read state in Flask session.

---

## What I read

- `BOB_DASHBOARD_FIXES_2.md` — fixes brief
- `Bob Logs/rules/00-cura-ground-rules.md` — ground rules
- `cura/web/routes.py` — existing routes (all fixes code, found duplicate `granite=` kwarg bug)
- `cura/web/__init__.py` — app factory (`CURA_DB_PATH` config key)
- `cura/web/display.py` — `plain_reason()` for notification summaries
- `cura/summary.py` — `precall_facts()`, `offline_summary()`, `precall_summary()`
- `cura/metrics.py` — metric functions
- `cura/queue.py` — `record_view()` → writes `audit_log`, not `nurse_actions`
- `cura/audit.py` — `audit_log` schema (columns: ts, actor, action, mother_id, ref_table, ref_id, details)
- `tests/test_web.py` — existing test patterns, fixtures, helper functions
- `Bob Logs/SESSION_LOG.md`, `Bob Logs/sessions/2026-12-08_1830_dashboard-v2-p0.md`

---

## Decisions and why

1. **Duplicate `granite=` kwarg bug in `item_detail`** — `_common()` already includes `granite` in its return dict. The `item_detail` route was also passing `granite=granite_status_val` explicitly, causing a `TypeError: got multiple values for keyword argument 'granite'`. Removed the redundant explicit kwarg; `_common()` handles it.

2. **No `metrics.recent_replies()` function** — the brief suggested adding one. The notifications endpoint is simple enough to build inline in routes.py without a new metrics function; the SQL is a one-shot query. Added if the need grows.

3. **Cache key uses `latest triage_result_id`** — when a new message arrives, a new `triage_result` row is created, changing the cache key. Old cached summaries are simply abandoned (not evicted); memory usage is negligible for a prototype.

4. **Background worker reuses `_granite_status()`** — if Granite goes offline mid-queue, jobs silently skip; the cache TTL means the check is cheap.

5. **Mock target for `_granite_status` test** — `get_settings` is imported at module level in `routes.py` from `cura.config`. The test must patch `cura.web.routes.get_settings` (the name bound in routes), not `cura.config.get_settings`.

6. **`record_view` audit check** — `queue.record_view()` calls `audit.record()` with `action='case_viewed'` into `audit_log.action`. The test queried the wrong table (`nurse_actions`) initially; corrected to query `audit_log WHERE action = 'case_viewed'`.

---

## Files changed

| File | Change |
|---|---|
| `cura/web/routes.py` | Granite status cache (30 s), summary cache (thread-safe), background worker, `item_detail` fast render (no Granite during render), removed duplicate `granite=` kwarg, `/api/item/<id>/summary`, `/api/notifications`, `/api/notifications/mark-read`, `/api/notifications/mark-one`, `/api/queue-version` extended with `unread`/`unread_red` |
| `cura/web/templates/item.html` | Step 1 "Before you call": shows `quick_note` with `id="summary-text"` / `id="summary-label"`; `data-has-granite` hint for JS; shows cached Granite result immediately if present |
| `cura/web/templates/base.html` | Bell `<a>` → `<button id="bell-btn" aria-expanded aria-controls="bell-panel">`; `<div id="bell-panel" hidden>` with header, entries list, footer |
| `cura/web/static/cura.css` | Bell panel styles: `.bell-container`, `.header-bell` button reset, `.bell-dot`, `.bell-panel`, `.bell-entry`, `.bell-panel-header/footer/entries` |
| `cura/web/static/cura.js` | Async Granite summary loader; bell panel open/close/Esc/click-outside/arrow-nav; mark-one on entry click; mark-all; 15 s badge poll |
| `tests/test_web_fixes.py` | **New** — 35 tests covering Fix 1 and Fix 2 |

---

## Timing measurements (Flask test client, offline Granite)

| Scenario | Time |
|---|---|
| Item page (cold, Granite offline) | 13 ms |
| Item page (second visit, same key) | 1 ms |
| `/api/item/<id>/summary` (Granite offline) | 0 ms (returns `unavailable` immediately) |

**Target:** ≤ 2 s. **Result:** 13 ms cold. ✓

With real Granite running, the page would open at ~13 ms and the Granite summary would appear after the Granite call time (typically 5–20 s), without blocking the page.

---

## Commands run and results

```
python -m pytest -q --tb=no
```
**Before (P0 baseline):** 2409 passed  
**After:** 2444 passed (35 new tests, 0 regressions)

---

## Commits

- `4bc77ed` — Fast item page and notification bell panel

---

## Open questions for Caleb

1. **Live Granite timing** — to record the real "first open" and "cached" times, run `python -m cura.demo run` then `python -m cura.web`, sign in as N-01, open Lucía's item page (browser network tab), and note:
   - Time to DOMContentLoaded (should be ≤ 2 s).
   - Time until "Summary by IBM Granite" appears (the async JS fetch).
   Please add those numbers to this log.

2. **Discreet-mode verification (Fix 2 checklist item e)** — to verify discreet mode hides words in the bell panel, set one mother to discreet mode via the item page "More actions" then open the bell panel. The entry should show only "Reply received (discreet mode)".

3. **P1 items** — ready to continue with 4.7 (item page as guided call), 4.8 (mothers list + mother page tabs), 4.9 (enrolment form), 4.10 (auto-refresh update bar), 4.11 (check-ins page).

---

**Reminder for Caleb:** Please export this task into `Bob Logs/exports/`.
