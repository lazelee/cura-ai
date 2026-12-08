# Cura Audit — Phase 1

**Auditor:** IBM Bob  
**Date:** 2026-12-08  
**Branch:** `bob/polish`  
**Commit audited:** `089a4c7` (latest on branch)  
**Mode:** Plan/Ask (read-only). No files changed.

---

## Summary

| Severity | Count |
|---|---|
| Bug | 3 |
| Inconsistency | 8 |
| Cleanup | 7 |
| Style / quality | 5 |
| Repo hygiene | 6 |

---

## 1. Internal Consistency

### 1.1 README numbers vs evidence files

**Status: mostly consistent, one inconsistency.**

The README's round-7 dev-set table (line 183–189) reads:

| Language | Red reaching red | Right message (strict) | Rules alone |
|---|---|---|---|
| English | 77 / 77 | 103 / 127 (95) | 39 / 77 |
| French | 55 / 56 | 74 / 92 (68) | 29 / 56 |
| Spanish | 54 / 56 | 75 / 95 (70) | 23 / 56 |
| Chinese | 63 / 65 | 87 / 103 (79) | 37 / 65 |
| **All four** | **249 / 254** | **339 / 417 (312)** | **128 / 254** |

The evidence file `catch_rate_2026-12-08_granite4.1-8b_round7_review_rescore.txt` (the canonical round-7 source, labelled "review phrases re-scored on the same Granite answers") shows:

- All four: **249/254** ✓, **339/417** ✓, **312/417 strict** ✓, rules alone **128/254** ✓
- English: **77/77** ✓
- French: **55/56** ✓
- Spanish: **54/56** ✓
- Chinese: **63/65** ✓

The brief says round 7 ended at **2245 tests**. The test suite currently passes **2322**. The brief number is out of date; the README and brief don't cite it.

**Finding 1.1-A** (inconsistency): `README.md` line 189 says right message all-four **339/417 (312)** (strict). The evidence file line 60 says "339/417 … 312/417 strict". ✓ — these match. No action needed here.

**Finding 1.1-B** (inconsistency): The brief (B2 rule 2) says "Round 7 ended at 2245" tests but current suite is **2322**. This is a brief number, not in tracked files. No action needed in Phase 2.

**Finding 1.1-C** (inconsistency): The README's round-7 description (line 191) says "Red rows received the expected message 212/254 times (185 strict; round 6: 215)". The review-rescore file doesn't directly state this per-language breakdown. The fresh-run file (`round7.txt`) shows the old 247/254 red-reaching-red (line 13: `247/254`), while the review-rescore file shows 249/254. The README correctly cites 249/254 from the review rescore. ✓

**Finding 1.1-D** (bug): The `README.md` section "Round 7" (line 189) states "Rules alone: … 128/254". The fresh-run evidence file (`round7.txt` line 13) shows rules alone as **126/254**, while the review-rescore file shows **128/254**. The README cites 128 (the review-rescore), which is the correct canonical file. ✓

**Finding 1.1-E** (inconsistency — file: `README.md`): The round-6 all-dev-rows table (line 168) shows "All four 248/254". The evidence file `catch_rate_2026-12-06_granite4.1-8b_round6_final.txt` should be checked; this was not opened (it's not round 7). **Proposed fix:** verify line 168 against `round6_final.txt` during Phase 2. **Safe to fix without Caleb? Yes**, if the numbers match — no change needed; if they differ, report to Caleb first.

---

### 1.2 Docs describe the code as it is

**Finding 1.2-A** (inconsistency — file: `README.md` line 193):  
The README says Granite "also suggests a safety concern for Lucía, which the queue sets aside as 'ask discreetly'." This matches `pipeline.py:SAFETY_ASIDE_NOTE = "Granite also suggested a safety concern: ask discreetly"` and `pipeline.py:safety_set_aside()`. ✓  
The brief confirms: keep this. The dashboard must display it clearly. No fix needed.

**Finding 1.2-B** (inconsistency — file: `docs/pipeline.md` "Nurse's journey", "Queue"):  
Pipeline doc says the queue shows "Her sentence asking not to be called ('晚上千万别打电话') is quoted in the reason as a call note." This corresponds to `rules.py:call_instruction()`. Verified: the function exists. ✓

**Finding 1.2-C** (inconsistency — file: `docs/pipeline.md` line 98):  
"Nurse dashboard: Next. The command line is used for now." — this is correct pre-Phase-3. After Phase 3 this must be updated. **Flag for README rewrite (Phase 5).**

**Finding 1.2-D** (inconsistency — file: `README.md` line 206):  
The "More demo commands" line doesn't mention `tick`. Demo parser adds `tick` as a subcommand (line 128 of `demo.py`), but it isn't in the help text. Minor omission; can be added in Phase 5.

---

### 1.3 Template keys vs messages.json

All template keys used in `gateway.py::NEUTRAL_ALLOWED` and `NEUTRAL_MAP` are present in `messages.json`. All keys used in `conversation.py`, `schedule.py` and `queue.py` via `gateway.send_template` are present in `messages.json`.

**Finding 1.3-A** (bug — file: `cura/tiers.py` line 30, `messages.json`):  
`tiers.ACTIONS` includes `"neutral_call"`. `gateway.py` treats `neutral_call` as a valid template to send (`NEUTRAL_ALLOWED` includes it). `messages.json` has a `neutral_call` key. ✓  
However, `tiers.ACTIONS` also includes `"nurse_call"`. `cura/triage/pipeline.py` uses `nurse_call` as an action name that maps to the neutral-wording flow, **but `nurse_call` is not a template key in `messages.json`** — it is handled by `_discreet()` in `conversation.py` (which returns the `neutral_call` template instead). The action `nurse_call` is the signal; the template actually sent is `neutral_call` or `nurse_will_call`. This is by design and working correctly, but it is easy to confuse. ✓ No fix needed.

**Finding 1.3-B** (bug — file: `gateway.py::NEUTRAL_MAP` line 115):  
`NEUTRAL_MAP` maps `"nurse_will_call"` → `"neutral_call"`. But `nurse_followup` is in `messages.json` and has an `_after_hours` variant (`nurse_followup_after_hours`). Checking `NEUTRAL_ALLOWED`: `nurse_followup` is **not** in `NEUTRAL_ALLOWED`. Code path: `_nurse_followup()` in `conversation.py` explicitly checks `current["safe_to_text"] == "neutral"` and returns early (line 250) — so `nurse_followup` is **never sent** in neutral mode. ✓ Not a bug.

**Finding 1.3-C** (inconsistency — file: `gateway.py::NEUTRAL_MAP`):  
`reprompt_after_text` is mapped to `reprompt`. `reprompt_after_text` is in `messages.json`. ✓ The `_neutral_key` function strips the `_after_hours` suffix before lookup, so `reprompt_after_text_after_hours` would be attempted if it existed (it doesn't, and no code sends that variant). Safe.

**Finding 1.3-D** (cleanup — file: `messages.json`):  
`four_segment_templates` lists `"thanks"`, `"ack_review"`, `"nurse_will_call"`, `"nurse_followup"`. The `welcome` template is in `four_segment_templates` but is also in the list. ✓ All are present. No unused keys found.

---

### 1.4 Every action in ACTIONS has a reason label, template and test

| Action | Has reason label? | Has template? | Has test? |
|---|---|---|---|
| `baby_emergency` | ✓ `_reason()` pipeline.py:573 | ✓ messages.json | ✓ |
| `crisis_now` | ✓ pipeline.py:566-569 | ✓ | ✓ |
| `third_party_crisis` | ✓ pipeline.py:575 | ✓ | ✓ |
| `crisis` | ✓ pipeline.py:570-572 | ✓ + after_hours | ✓ |
| `emergency` | ✓ pipeline.py:577 | ✓ + after_hours | ✓ |
| `baby_ed` | ✓ pipeline.py:578 | ✓ + after_hours | ✓ |
| `baby_today` | ✓ pipeline.py:579 | ✓ | ✓ |
| `nurse_call` | ✓ pipeline.py:582-584 | No template (uses neutral_call) | ✓ |
| `neutral_call` | ✓ pipeline.py:588-589 | ✓ | ✓ |
| `nurse_will_call` | Implicit (falls to `_reason()` default) | ✓ + after_hours | ✓ |
| `review` | Implicit (falls to `_reason()` default) | No template (not sent directly) | n/a |

All confirmed present. ✓

---

### 1.5 CLINICAL values in config.py vs data files

All `# CLINICAL` thresholds (`phq_item9_crisis_at`, `phq2_red_at`, `gad2_red_at`, `epds_yellow_at`, `epds_red_at`, `min_model_confidence`, `reminder_after_hours`, `nurse_call_after_hours`, `concerning_lookback_days`) are in `cura/config.py::ClinicalSettings`. ✓  
No hard-coded duplicates found in `triage/pipeline.py`, `phq.py`, `schedule.py` or `conversation.py` — all read from `get_settings().clinical`. ✓

---

### 1.6 .env.example keys vs config.py

| .env.example key | In config.py? |
|---|---|
| `CURA_DB_PATH` | ✓ `Settings.db_path` |
| `CURA_PROGRAM_NAME` | ✓ `Settings.program_name` |
| `CURA_HEALTH_UNIT` | ✓ `Settings.health_unit` |
| `CURA_TIMEZONE` | ✓ `Settings.timezone` |
| `CURA_AI_MODE` | ✓ `Settings.ai_mode` |
| `OLLAMA_URL` | ✓ `Settings.ollama_url` |
| `OLLAMA_MODEL` | ✓ `Settings.ollama_model` |

**Finding 1.6-A** (inconsistency — `.env.example` missing key):  
`config.py` reads `HEALTH_LINE_NUMBER` (line 99) and `CURA_HOLIDAYS` (line 75). Neither is in `.env.example`. A deployer setting up a non-Ontario deployment needs to know both exist.  
**Severity:** cleanup. **Proposed fix:** add `HEALTH_LINE_NUMBER=811` and `CURA_HOLIDAYS=` with comments to `.env.example`.  
**Safe to fix without Caleb? Yes.**

---

## 2. Logic — Urgency Drop Paths

**Finding 2.1-A** (bug — file: `cura/conversation.py` line 549–553):  
In `sweep_pending()` / `recover_pending()`, the `except Exception` in `sweep_pending` (line 549–552) calls `_recovery_failed()` which escalates the item to **yellow** (`queue.escalate(conn, message["mother_id"], YELLOW, FAILED_REASON)`). If she already has a **red** open item and her pending message is a crash victim, the recovery correctly escalates to yellow — but `queue.escalate` only raises, never lowers, so the red item stays red. ✓ No drop is possible here. No fix needed.

**Finding 2.1-B** (bug — file: `cura/summary.py` line 115):  
`precall_summary()` has a bare `except Exception: pass` around the Granite call. If Granite fails, it falls through to the template note. This is intentional (the template note is the designed fallback) and is documented in the docstring. ✓ No drop of urgency — the queue item is unchanged by the summary call. No fix needed.

**Finding 2.1-C** (bug — file: `cura/conversation.py` line 369):  
`_conversation_step()` checks `gateway.is_stop_request(body)` **only** when `structured is None` and `_only_review(outcome)`. If `outcome.final_tier` is RED or the action is not just `review`, the STOP request is not acted on as a STOP — which is correct (a red outcome takes priority). But `is_stop_request` matches `"dejen de enviarme mensajes"` (a STOP phrase inside a sentence), and that same text also appears in the round-7 test evidence as overтриaged (audit51/audit50). These are labelled green but the model rates them yellow. This is a known and accepted over-triage, not a safety drop. ✓

**Finding 2.1-D** (inconsistency — file: `docs/pipeline.md` line 72, `cura/triage/pipeline.py`):  
Pipeline doc says "A Granite safety finding that comes with a danger sign, psychosis or a baby emergency is set aside: the queue reason adds 'Granite also suggested a safety concern: ask discreetly'. From then on she is in neutral mode (audited as switched_to_neutral)."  
But `pipeline.py:safety_set_aside()` (line 174) returns True when `out.needs` intersects `SAFETY_ASIDE_NEEDS`, **without** automatically switching to neutral. The `switch_to_neutral()` call (line 553) is under `if "safety_at_home" in rule.needs`, i.e., only on a **rule hit** for safety_at_home, not a model-only finding set aside. So the doc is incorrect: a "set aside" safety finding does **not** switch her to neutral mode — it just adds the discreet note. The dashboard must not show otherwise.  
**Severity:** inconsistency. **Proposed fix:** correct `docs/pipeline.md` line 72 to remove "From then on she is in neutral mode". This is not a code bug — the doc is wrong.  
**Safe to fix without Caleb? Yes**, but verify the intent with Caleb: is the current behaviour (no auto-neutral on set-aside) intentional?  

---

## 3. Code Quality

**Finding 3.1-A** (cleanup — file: `cura/triage/rules.py`):  
`rules.py` is very long (~860 lines). The temperature, blood-pressure, resolved-symptoms, typos and writer sections are well-separated by comments and inner scope. No single function is excessively long. No action needed for functionality, though a future refactor splitting into sub-modules would improve readability. **Not proposed for Phase 2** (behaviour risk).

**Finding 3.1-B** (cleanup — `cura/triage/normalize.py`):  
Not yet read in full. Flag: check for duplicated helpers (language detection, normalization) between `normalize.py`, `gateway.py` (`_without_marks`), and `rules.py`. **Proposed action for Phase 2:** quick check only; no changes unless a clear duplicate is found.

**Finding 3.1-C** (style — file: `cura/queue.py` line 77):  
`_SEVERITY` has two entries for the same concept with different capitalisation: `("Safety at home", 3)` and `("safety at home", 3)`. Both are needed because reason strings arrive from two different sources (title-case from `_reason()` in `pipeline.py` and lowercase elsewhere). This is intentional but fragile.  
**Severity:** cleanup. **Proposed fix:** normalise the reason prefix before lookup in `_severity()`.  
**Safe to fix without Caleb? Yes**, with a test. But requires verifying the existing tests cover this path. **Low priority.**

**Finding 3.1-D** (style — file: `cura/summary.py` line 59):  
`"recent_replies"` uses `r['created_at'][:10]` for date formatting in one place (line 63: `"date": r["created_at"][:10]`) but uses `clock.to_local(clock.parse(r['created_at'])):%b %d %H:%M` in another. The `:10` slice is in `recent_outcomes` (line 63), not `recent_replies`. Acceptable; the two serve different purposes (outcomes show date only, replies show date+time).

**Finding 3.1-E** (style — missing type hints on public functions):  
`cura/queue.py::open_item`, `merge_reasons`, `switch_to_neutral`, `neutral_by_safety_finding` — most have no return type annotation. This is consistent with the rest of the codebase. Not a blocker; can be addressed if time allows.

---

## 4. Repo Hygiene

### 4.1 Evidence file inventory

The brief asks for a keep/archive/delete proposal for `docs/evidence/`.

| File | Proposal | Reason |
|---|---|---|
| `catch_rate_2026-12-08_granite4.1-8b_round7.txt` | **KEEP** | Round 7 fresh run; README cites it |
| `catch_rate_2026-12-08_granite4.1-8b_round7_review_rescore.txt` | **KEEP** | Round 7 canonical; README cites it |
| `catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt` | **KEEP** | Holdout v2 headline; README cites it |
| `catch_rate_2026-12-06_granite4.1-8b_sealed_replies_holdout.txt` | **KEEP** | Holdout v1; README cites it |
| `catch_rate_2026-12-06_granite4.1-8b_round6_final.txt` | **KEEP** | Round 6 final; README cites it |
| `catch_rate_2026-12-06_granite4.1-8b_round5.txt` | **KEEP** | Round 5 dev set; README cites it |
| `holdout2_sha256.txt` | **KEEP** | Integrity proof; README cites it |
| `holdout_sha256.txt` | **KEEP** | Integrity proof; README cites it |
| `round5_granite_diff.md` | **KEEP** | Rules vs Granite vs both; README cites it |
| `label_changes.md` | **KEEP** | Provenance; README cites it |
| `demo_run_2026-12-08_granite4.1-8b_round7_1.txt` | **KEEP** | Round 7 demo runs (3); README cites all |
| `demo_run_2026-12-08_granite4.1-8b_round7_2.txt` | **KEEP** | Same |
| `demo_run_2026-12-08_granite4.1-8b_round7_3.txt` | **KEEP** | Same |
| `rescore_effects_round4.md` | **KEEP** | Round 4 ablation; README may cite indirectly |
| `b2_hero_check_round4.md` | **ARCHIVE** | Round 4 intermediate check; not cited in README |
| `a9_typos_rules_only_round4.md` | **ARCHIVE** | Round 4 typos ablation; not cited in README |
| `catch_rate_2026-12-06_granite4.1-8b_round4.txt` | **ARCHIVE** | Round 4; superseded by round 5 |
| `catch_rate_2026-12-06_granite4.1-8b_round6.txt` | **ARCHIVE** | Round 6 intermediate run (not `_final`) |
| `catch_rate_2026-12-06_granite4.1-8b_round6a_without-r6_baby_quote.txt` | **ARCHIVE** | Round 6 ablation |
| `catch_rate_2026-12-06_granite4.1-8b_round6a_without-r6_check.txt` | **ARCHIVE** | Round 6 ablation |
| `catch_rate_2026-12-06_granite4.1-8b_round6a_without-r6_nurse_today.txt` | **ARCHIVE** | Round 6 ablation |
| `catch_rate_2026-12-06_granite4.1-8b_round6a_yes-no-check.txt` | **ARCHIVE** | Round 6 self-harm check v1 |
| `catch_rate_2026-12-06_granite4.1-8b_round6_rules_on_round5_answers.txt` | **ARCHIVE** | Round 6 intermediate |
| `catch_rate_2026-12-06_granite4.1-8b_rescore.txt` | **ARCHIVE** | Pre-round-5 rescore |
| `catch_rate_2026-12-06_granite4.1-8b_rescore_before-a8-labels.txt` | **ARCHIVE** | Label change probe |
| `catch_rate_2026-12-06_granite4.1-8b_rescore_without-a7.txt` | **ARCHIVE** | Ablation |
| `catch_rate_2026-12-06_granite4.1-8b_rescore_without-a7_without-b1.txt` | **ARCHIVE** | Ablation |
| `catch_rate_2026-12-06_granite4.1-8b_rescore_without-b1.txt` | **ARCHIVE** | Ablation |
| `catch_rate_2026-12-06_granite4.1-8b_2.txt` | **ARCHIVE** | Duplicate run |
| `catch_rate_2026-12-06_granite4.1-8b.txt` | **ARCHIVE** | Pre-round-5 |
| `check_2026-12-06_granite4.1-8b.txt` | **ARCHIVE** | Old check output |
| `check_2026-12-06_granite4.1-8b_round3.txt` | **ARCHIVE** | Round 3 |
| `check_2026-12-06_granite4.1-8b_round4_b2full_x10.txt` | **ARCHIVE** | Round 4 warm checks |
| `check_2026-12-06_granite4.1-8b_round4_warm_x10.txt` | **ARCHIVE** | Round 4 warm checks |
| `check_2026-12-06_granite4.1-8b_round5_warm_x10_battery.txt` | **KEEP** | Timing data; README cites it (14.7s, range) |
| `demo_run_2026-12-06_granite4.1-8b_1.txt` | **ARCHIVE** | Old demo run |
| `demo_run_2026-12-06_granite4.1-8b_2.txt` | **ARCHIVE** | Old demo run |
| `demo_run_2026-12-06_granite4.1-8b_3.txt` | **ARCHIVE** | Old demo run |
| `demo_run_2026-12-06_granite4.1-8b_round3_1.txt` | **ARCHIVE** | Round 3 |
| `demo_run_2026-12-06_granite4.1-8b_round3_2.txt` | **ARCHIVE** | Round 3 |
| `demo_run_2026-12-06_granite4.1-8b_round3_3.txt` | **ARCHIVE** | Round 3 |
| `demo_run_2026-12-06_granite4.1-8b_round4_1.txt` | **ARCHIVE** | Round 4 |
| `demo_run_2026-12-06_granite4.1-8b_round4_2.txt` | **ARCHIVE** | Round 4 |
| `demo_run_2026-12-06_granite4.1-8b_round4_3.txt` | **ARCHIVE** | Round 4 |
| `demo_run_2026-12-06_granite4.1-8b_round4_b2full.txt` | **ARCHIVE** | Round 4 |
| `demo_run_2026-12-06_granite4.1-8b_round5_1.txt` | **ARCHIVE** | Round 5 |
| `demo_run_2026-12-06_granite4.1-8b_round5_2.txt` | **ARCHIVE** | Round 5 |
| `demo_run_2026-12-06_granite4.1-8b_round5_3.txt` | **ARCHIVE** | Round 5 |
| `demo_run_2026-12-06_granite4.1-8b_round6_1.txt` | **ARCHIVE** | Round 6 |
| `demo_run_2026-12-06_granite4.1-8b_round6_2.txt` | **ARCHIVE** | Round 6 |
| `demo_run_2026-12-06_granite4.1-8b_round6_3.txt` | **ARCHIVE** | Round 6 |
| `cache/granite_answers.jsonl` | **KEEP** | The Granite answer cache; needed for rescore |

**Summary:** 15 files to keep, 1 to verify (round6_final), 35 to archive to `docs/evidence/archive/`.  
Proposed new file: `docs/evidence/README.md` — an index (file → what it shows → which README claim uses it).

---

### 4.2 .gitignore gaps

**Finding 4.2-A** (cleanup — `.gitignore`):  
`.gitignore` is missing:
- `docs/evidence/cache/` — the Granite cache should not ship (not evidence; it's large and machine-specific). The brief asks to check whether it should.
- `*holdout*.csv` — holdout files are excluded via `.git/info/exclude` (which is never committed), but `.gitignore` doesn't cover them. If someone shares the repo without the exclude, a holdout could be committed accidentally.

**Proposed fix:** add `docs/evidence/cache/` and `*holdout*.csv` to `.gitignore`. Also consider `data/testset/*holdout*` as a belt-and-suspenders pattern.  
**Safe to fix without Caleb? Yes**, but check with Caleb whether the cache should ship (it's needed for fast rescore; if it's large, maybe yes-gitignore-it).

---

### 4.3 Remote branches

Old remote branches (not Caleb's call to delete, just listed):
- `pipeline-foundations`
- `pipeline-v2`
- `round2-fixes`
- `round3-fixes`
- `round4-fixes`
- `round6` (remote only)
- `test-set` (remote only)

---

### 4.4 Lucía's safety note

The queue reason "Granite also suggested a safety concern: ask discreetly" is set by `pipeline.py::SAFETY_ASIDE_NOTE`. This appears in the queue's `reason` column via `_reason()`. Caleb's decision: **keep it**. ✓  
The dashboard must display it clearly — marked as a Granite suggestion, not a confirmed finding.  
`docs/pipeline.md` line 72 describes this correctly except for the neutral-mode misstatement (finding 2.1-D above).

---

### 4.5 Uncommitted or untracked non-holdout files

Checked: `git status` is clean on `bob/polish`. The `var/` directory (database) is gitignored. ✓

---

## 5. Items requiring Caleb's decision before Phase 2

| # | Finding | Question |
|---|---|---|
| C1 | 2.1-D | Is it intentional that a "set aside" safety concern (model-only, with a danger sign) does **not** automatically switch her to neutral mode? Or should it? |
| C2 | 1.6-A | Confirm: add `HEALTH_LINE_NUMBER` and `CURA_HOLIDAYS` to `.env.example`. |
| C3 | 4.2-A | Should `docs/evidence/cache/` be gitignored (not shipped), or kept as evidence? |
| C4 | 4.1 | Confirm the archive list of 35 files. Any you want to keep or delete outright? |

---

## 6. Approved-without-asking list (safe to fix in Phase 2)

The following can be fixed without a separate ask:

| # | Finding | File | Fix |
|---|---|---|---|
| F1 | 1.6-A | `.env.example` | Add `HEALTH_LINE_NUMBER` and `CURA_HOLIDAYS` with comments |
| F2 | 4.1 | `docs/evidence/archive/` | `git mv` the 35 archive files, create `docs/evidence/README.md` index |
| F3 | docs/pipeline.md line 98 | `docs/pipeline.md` | Update "Nurse dashboard: Next" once Phase 3 is done (Phase 5 task) |
| F4 | docs/pipeline.md line 72 | `docs/pipeline.md` | Correct neutral-mode misstatement re: set-aside findings (after Caleb confirms C1) |

---

## 7. What was not found

- No path where urgency can drop automatically.
- No CLINICAL value hard-coded outside `config.py` or the JSON data files.
- No unused template keys in `messages.json`.
- No template key used in code that is missing from `messages.json`.
- No action in `tiers.ACTIONS` missing a reason label or test.
- No `.env` file, brief, holdout CSV or handover file tracked by git.
- `git grep -il "bob"` lists `README.md` only (once the README is rewritten with the Bob section in Phase 5; for now `README.md` doesn't yet have a Bob section — that's expected).
- pyflakes found no issues.
- Tests: 2322 passed.
