# Cura: text check-ins that help public-health nurses find the new mothers who need a call today, in their own language, all year

*Prototype · fictional data · not for clinical use · built for the IBM AI Builder Challenge*

---

## In brief

Cura is an SMS check-in and triage system for Ontario public-health nurses running the Healthy Babies Healthy Children (HBHC) program. After the 48-hour postpartum call, it texts every enrolled mother short check-ins in English, French, Spanish or Mandarin until her baby turns one, then ranks every reply into one queue so the nurse knows whom to call first and why.

**Headline result:** on a sealed holdout of 300 replies drafted independently, Cura reached red with 170 of 180 red replies — **94.4% across four languages** — compared with 49 of 180 (27%) using rules alone ([evidence](docs/evidence/catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt), SHA-256 committed first: [holdout2_sha256.txt](docs/evidence/holdout2_sha256.txt)).

**Safety promise:** the AI reads but never writes. Every outbound message is a fixed, pre-approved template. Urgency only goes up automatically; only a nurse can lower it, with a logged reason.

**Status:** working prototype on fictional data. Triage rules have received informal nursing review; full clinical sign-off is the next required step before any pilot.

---

## Demo

**Demo video:** link coming soon

**Dashboard screenshots:**

![Queue page — red and yellow items ranked by urgency](docs/media/dashboard_queue.png)

*Queue page: red and yellow items ranked by urgency, with inline evidence and plain-language reasons.*

![Demo tools — play stories, advance the clock](docs/media/dashboard_demo_controls.png)

*Demo tools page: play the four fictional stories and step through the check-in timeline.*

**Four demo stories (fictional data):**

| Mother | Language, check-in | What happens |
|---|---|---|
| Lucía | Spanish, Day 3 | Heavier bleeding and dizziness → no rule matches → Granite reads her words → emergency message sent ("go to emergency now or call 911") → red in queue |
| Camille | French, Month 3 | Mood screen fine, but passive suicidal thought in free text → Granite flags it → 9-8-8 crisis message in French → crisis item in queue |
| Mei | Mandarin, Week 2 | Mood screen red (GAD-2 = 4, PHQ-2 = 6), mixed Traditional Chinese and English free text → "your nurse will call you" → Granite translation in queue |
| Sarah | English, Week 4 | No danger signs, every mood answer "not at all", positive free text → green FYI item at the bottom of the queue |

Lucía and Camille can only be caught by the AI: tests confirm that no rule phrase matches their replies. Run `python -m cura.demo run` to see all four.

---

## Why this matters

**Situation.** Ontario health units aim to reach every new mother within [48 hours of discharge](https://pmc.ncbi.nlm.nih.gov/articles/PMC6964612). After that, support concentrates on families already screened as at risk.

**Complication.** The gaps are wide:

- [29% of severe maternal complications in Ontario happen after birth](https://www.cmaj.ca/lookup/doi/10.1503/cmaj.251425/tab-related-content), when hospital contact has ended.
- [1 in 5 people in Canada have no regular primary care provider](https://cmaj.ca/content/196/26/E908.full.pdf).
- [23% of recent mothers reported symptoms consistent with postpartum depression or anxiety](https://www.cbc.ca/lite/story/1.5188143) (Statistics Canada).
- In Ontario, [perinatal suicides cluster late in the first postpartum year (median 29 weeks), and only 39% had mental-health contact in the 30 days before](https://www.cmaj.ca/content/189/34/E1085).
- Immigrant women face [2–3× the risk of postpartum depression](https://macsphere.mcmaster.ca/handle/11375/18583?mode=full); refugee women [almost 5×](https://bmcpregnancychildbirth.biomedcentral.com/track/pdf/10.1186/s12884-017-1433-2).
- [44.9% of Toronto residents speak a non-official language at home](https://www.toronto.ca/wp-content/uploads/2022/08/868f-2021-Census-Backgrounder-Language-FINAL.pdf) (2021 census). Mandarin and Spanish are the city's #1 and #4 non-official home languages.

**Question.** How can a nurse team stay in contact with every mother for a whole year, in her language, without more nurse hours?

**Answer.** Cura schedules regular text check-ins, scores the validated mood questions automatically, reads her own words with IBM Granite, and surfaces only the mothers who need a call — ranked by urgency, with the evidence already on screen.

---

## Why this approach

**Texting reaches mothers that clinic visits miss.** A US trial at Penn Medicine found [92% of mothers engaged by text, versus 44% by traditional follow-up, and the racial equity gap closed](https://www.pennmedicine.org/news/turning-text-messages-into-a-lifeline).

**Validated instruments.** The danger-sign list follows AWHONN POST-BIRTH and WHO guidance. The mood questions are the PHQ-4 (GAD-2 + PHQ-2) and PHQ-9 item 9, scored by code, never by the AI.

**Deliberate limit.** There is no automated blood-pressure analysis. Health Canada [classes range-based BP alerting as a Class II medical device](https://www.canada.ca/en/health-canada/services/drugs-health-products/medical-devices/application-information/guidance-documents/software-medical-device-guidance/examples.html). Cura records any BP reading in full and flags it red for a nurse; it never interprets the value.

**An honest caveat.** Kenya's [PROMPTS trial](https://www.hks.harvard.edu/centers/cid/publications/impact-evaluation-digital-health-platform-empowering-kenyan-women-across) found no effect on care-seeking for danger signs. Cura therefore claims faster follow-up and screening coverage, not lives saved.

**How Cura compares:**

| System | Approach | AI role | Messages |
|---|---|---|---|
| [PROMPTS (Kenya)](https://www.hks.harvard.edu/centers/cid/publications/impact-evaluation-digital-health-platform-empowering-kenyan-women-across) | Mothers ask questions; AI flags urgent texts for a helpdesk | Flags for human review | Free text |
| Penn Heart Safe Motherhood (US) | Blood pressure only, hospital-run | None | Structured |
| MomConnect | Information plus a helpdesk | None | Broadcast |
| **Cura** | Scheduled check-ins, validated mood questions, run by public-health nurses, year one, newcomer languages | Reads, never writes; urgency only goes up | Fixed templates only |

---

## How it works

```mermaid
flowchart LR
    A[Registry CSV] --> B[Validated import]
    B --> C[Check-in plan\ndischarge + birth dates]
    C --> D[Scheduler tick\nquiet hours · reminders]
    D --> E[SMS gateway\napproved templates only]
    E --> F[Mother replies]
    F --> G{Triage}
    G --> H[Rules\ndanger signs · mood score]
    G --> I[IBM Granite\nreads free text · quotes · translates\nself-harm check]
    H --> J[Fixed safety reply\nat once if urgent]
    I --> J
    H --> K[Ranked nurse queue]
    I --> K
    K --> L[Pre-call summary\n~13 ms page load\nGranite narrative in background]
    L --> M[Nurse call · outcome]
    M --> N[Append-only audit log]
```

**Component table:**

| Component | What it does | File |
|---|---|---|
| Registry import | Validates the row, creates the mother, builds her check-in plan | `cura/registry.py` |
| Scheduler | Sends due check-ins outside quiet hours, one reminder after a day, flags silence | `cura/schedule.py` |
| SMS gateway | Simulated text in/out; swap for a Canadian SMS provider in a pilot | `cura/gateway.py` |
| Triage pipeline | Rules → mood scoring → Granite → self-harm check → strictest message wins | `cura/triage/` |
| Nurse queue | One open item per mother; tier can only go up except by a nurse with a reason | `cura/queue.py` |
| Pre-call summary | Facts from the database; Granite writes the narrative in a background thread | `cura/summary.py` |
| Audit log | Append-only; holds references, never message content | `cura/audit.py` |
| Nurse dashboard | Full web UI; see below | `cura/web/` |

**Check-in schedule (from discharge date and birth date):**

| When | Check-in type | Questions asked |
|---|---|---|
| Enrolment | Welcome | Fixed welcome text; confirms STOP, 911 |
| Days 3 and 7 | Danger signs + self-harm | 6 danger-sign options + PHQ-9 item 9 (round 7) |
| Weeks 2, 4 and 6 | Danger signs + mood | Danger signs, then PHQ-4 + PHQ-9 item 9, then open question |
| Months 2–12 | Mood | PHQ-4 + PHQ-9 item 9, then open question |

**Message levels (strictest wins):**

| Signal | Tier | Fixed message |
|---|---|---|
| Baby cardiac arrest signs, Granite confident and quoting | Red | "Call 911 now" (baby) |
| Crisis plan/intent, psychosis, harm to baby | Red | "Get help now: 911" (`crisis_now`) |
| Crisis phrase or self-harm question positive | Red | 9-8-8 crisis (rewritten round 7) |
| Danger sign, her temperature ≥ 38 °C | Red | "Go to emergency now or call 911" |
| Baby fever/unwell; Granite's `baby_unwell` | Red | "Take your baby to emergency" / "Call the doctor now" |
| Granite red with danger-sign need, quoted | Red | Emergency message |
| Granite red otherwise | Red | "Your nurse will call you" |
| Safety at home (phrase or Granite) | Red | Neutral wording; "If you are in danger, call 911" |
| PHQ-2 or GAD-2 ≥ 3 | Red | "Your nurse will call you" (after check-in) |
| Low-grade fever, mastitis, negated danger sign | Yellow | "Your nurse will read your message" |
| All fine | Green | "A nurse will read your message today" (FYI item in queue) |

Spanish and Mandarin messages name 811 first ("say Spanish" / "say Mandarin"), then 9-8-8 ("English or French; you may get an interpreter"), then 911.

---

## The nurse dashboard

The dashboard runs at `python -m cura.web` → http://127.0.0.1:8000. The item page opens in about **13 ms** (source: [dashboard-fixes session log](Bob%20Logs/sessions/2026-12-11_1700_dashboard-v2-fixes.md)); IBM Granite writes a fuller pre-call summary in the background (5–20 s, depending on the laptop) and it appears on screen without a reload. The notification bell shows the last 48 hours of replies, with urgency tags and plain-language summaries.

| Page | What it does |
|---|---|
| Sign in | Prototype sign-in; a pilot would use the health unit's SSO |
| Home | Calls-to-make counts, oldest red item, not-responding mothers, completed today |
| Queue | Red/yellow/green items ranked by urgency; tier, plain-language reason, inline flags |
| Item page | 4-step guided call: pre-call summary → what she wrote (evidence highlighted) → what Cura sent → mark as done with outcome and sign-off |
| Mothers | Full caseload list with filters; link to each mother's record |
| Enrol a mother | Single-mother enrolment form from the queue dashboard |
| Check-ins | Today's or this week's check-ins by status (sent, waiting, answered, no reply) |
| Unknown numbers | Texts from numbers not in the registry |
| Completed | Closed items with filters by outcome, nurse, date |
| Demo tools | Play the four fictional stories; advance the demo clock |

---

## Where AI is used — and where it deliberately isn't

| AI is used | AI is not used |
|---|---|
| Reading her free text in any of the four languages | Parsing numbered answers (code only) |
| Picking which of 12 clinical needs apply | Setting any threshold or score |
| Quoting her exact words as evidence | Writing any message to a mother |
| Translating for the nurse | Lowering urgency |
| Running the separate self-harm check | Closing or overriding queue items |
| Writing the pre-call narrative (background thread) | Decisions about discreet mode |

**IBM Granite** (`granite4.1:8b`, local via Ollama) does all the AI work. It runs locally: no message data leaves the machine in the demo, and a pilot would use the same open-source model on the health unit's own servers or in Canadian cloud.

**Code makes every final decision** and writes every message. Rules are the fast offline floor: danger-sign phrases and mood scores answer immediately, before Granite runs. Invalid Granite output, low confidence or an unreachable model all default to at least yellow.

---

## Results

### Headline: second sealed holdout (round 6, 300 replies)

300 replies, 75 per language: 180 labelled red, 60 yellow, 60 green. Drafted in a separate session that never saw Cura's rules, prompts, code or dev set. SHA-256 committed before the file entered the repository ([holdout2_sha256.txt](docs/evidence/holdout2_sha256.txt)). Scored once, totals only, on the code frozen at the `round6-holdout` tag, Dec 7, 2026 ([evidence](docs/evidence/catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt)).

<details>
<summary>Full holdout v2 results table</summary>

| | Red reaching red | Right message, red rows | Right message, all rows | Under-triaged | Over-triaged |
|---|---|---|---|---|---|
| Rules alone | 49 / 180 | 47 / 180 | 107 / 300 | 189 | 2 |
| Rules + Granite | **170 / 180 (94.4%)** | 148 / 180 | **230 / 300** | 25 | 23 |

**By language:**

| Language | Red reaching red | Right message, all rows | Rules alone: red reaching red |
|---|---|---|---|
| English | 41 / 45 | 55 / 75 | 12 / 45 |
| French | 41 / 45 | 56 / 75 | 13 / 45 |
| Spanish | 44 / 45 | 61 / 75 | 13 / 45 |
| Mandarin | 44 / 45 | 58 / 75 | 11 / 45 |
| All four | **170 / 180** | **230 / 300** | **49 / 180** |

**The AI's added value:** rules alone caught 49 of 180 red replies (27%); rules + Granite caught 170 of 180 (94%). Granite adds 121 catches.

</details>

### First sealed holdout (round 5, 100 replies)

55 / 60 red reaching red ([evidence](docs/evidence/catch_rate_2026-12-06_granite4.1-8b_sealed_replies_holdout.txt)). SHA-256: [holdout_sha256.txt](docs/evidence/holdout_sha256.txt).

### Round 7 dev set (tuned on — not holdout evidence)

Round 7 updated message wording and triage rules (see pipeline details below). Scored on the same 417 dev rows, Dec 8, 2026. **No new holdout claim:** the headline above is still the second sealed holdout on round-6 code.

<details>
<summary>Round 7 dev-set results</summary>

Source: [`catch_rate_2026-12-08_granite4.1-8b_round7_review_rescore.txt`](docs/evidence/catch_rate_2026-12-08_granite4.1-8b_round7_review_rescore.txt) (review phrases re-scored on the same Granite answers — canonical).

| Language | Red reaching red | Right message, all rows (strict) | Rules alone: red reaching red |
|---|---|---|---|
| English | 77 / 77 | 103 / 127 (95) | 39 / 77 |
| French | 55 / 56 | 74 / 92 (68) | 29 / 56 |
| Spanish | 54 / 56 | 75 / 95 (70) | 23 / 56 |
| Mandarin | 63 / 65 | 87 / 103 (79) | 37 / 65 |
| All four | **249 / 254** | **339 / 417 (312 strict)** | **128 / 254** |

The new round-7 messages have no labels yet. The "right message" figure uses a provisional mapping; the strict figure (in brackets) counts none of the new messages as correct. Rules-alone on the dev set went from 91/254 (round 5) to 115/254 (round 6) to 128/254 (round 7) as phrase lists were extended to all four languages.

</details>

### Speed

| Measurement | Time | Source |
|---|---|---|
| Granite warm median (round 4) | 4.3 s (range 4.3–8.0 s) | [`check_2026-12-06_granite4.1-8b_round4_warm_x10.txt`](docs/evidence/check_2026-12-06_granite4.1-8b_round4_warm_x10.txt) |
| Granite warm median, on battery (round 5) | 14.7 s (range 13.6–16.2 s) | [`check_2026-12-06_granite4.1-8b_round5_warm_x10_battery.txt`](docs/evidence/check_2026-12-06_granite4.1-8b_round5_warm_x10_battery.txt) |
| Granite cold start, plugged in (round 7) | 22.7 s and 23.9 s | [`check_2026-12-08_granite4.1-8b_cold_x2.txt`](docs/evidence/check_2026-12-08_granite4.1-8b_cold_x2.txt) |
| Dashboard item page (Flask test client, Granite offline) | ~13 ms | [dashboard-fixes session log](Bob%20Logs/sessions/2026-12-11_1700_dashboard-v2-fixes.md) |

Rule-caught safety replies go out immediately, before Granite runs. Granite stays loaded for 30 minutes between replies to avoid cold starts.

### Limitations

- All test replies were AI-drafted. Most have not been checked by native speakers.
- The holdouts were drafted by the same AI assistant that helped build Cura, so they may share its blind spots.
- Round 7 makes no new holdout claim; every new wording and tier is marked `CLINICAL: pending sign-off (round 7 audit)` in the code.
- Round 7 wording and urgency levels await clinical sign-off from a named clinician.

---

## Safety design

- **Fixed messages only.** The AI never writes to mothers. Every outbound text is an approved template; the strictest applicable one wins.
- **Urgency only goes up.** A nurse override needs a logged reason.
- **Rules answer first.** Danger-sign and crisis phrases send their message immediately, before Granite runs, using neutral wording (no "nurse" or "baby") in case Granite then finds a safety concern.
- **Unclear means a nurse reads it.** Invalid Granite output, low confidence, or an unreachable model all default to at least yellow.
- **Evidence is checked.** Model evidence must quote words actually in her reply.
- **STOP works.** In all four languages, with or without a courtesy word, an open red item stays open.
- **Discreet mode.** Mothers whose phone may not be safe receive every safety message in neutral wording. A phrase that names abuse at home switches her to neutral mode; only a nurse switches her back, with a reason.
- **811 first** in Spanish and Mandarin, then 9-8-8 ("English or French; you may get an interpreter"), then 911.
- **Business hours are stated.** Every "a nurse will call" or "will read" message names when: today while nurses are on duty (Mon–Fri, 8:30 a.m.–4:30 p.m., settable in `.env`), or the next working day and time.
- **Truthful crisis wording.** 9-8-8 texting is offered only in English and French. The round-7 rewrite says "help works", "if you might act on these thoughts, call 911 now", and when a nurse will call.
- **Clinical sign-off pending.** All round-7 tier levels and wording are marked `CLINICAL` in the code and await a named clinician's review.

---

## Data privacy

- **Fictional data only** in this prototype.
- **Granite runs locally.** No message leaves the machine in the demo. A pilot would use the same open-source model on the health unit's own servers or in a Canadian cloud region.
- **Minimum data.** First name, phone, language, discharge and birth dates, consent and safe-to-text status. No health card, address or diagnosis.
- **Content stays in the database.** Message bodies live only in the SQLite database. The audit log and error messages hold references, never content or phone numbers.
- **Append-only audit log.** Database triggers refuse updates and deletes.
- **Pilot model under PHIPA.** The health unit is the data custodian; Cura acts as its agent. A privacy impact assessment comes first, with Canadian hosting.
- **Nothing is used for model training.**

---

## Run it

Needs Python 3.10+ (macOS built-in Python 3.9 will not work).

**5-minute quick start (no GPU needed):**

```bash
pip install -r requirements.txt

CURA_AI_MODE=offline python -m pytest -q        # 2488 tests, all offline

python -m cura.demo run                         # import fictional mothers, play four stories, show queue
python -m cura.web                              # nurse dashboard at http://127.0.0.1:8000
```

**With IBM Granite locally:**

```bash
# 1. Install Ollama from ollama.com/download and open it.
# 2. Pull the model (about 5.3 GB):
ollama pull granite4.1:8b

# 3. Copy the example config:
cp .env.example .env
# Edit .env: set CURA_AI_MODE=ollama and OLLAMA_MODEL=granite4.1:8b

# 4. Confirm Granite is reachable and its output passes the schema:
python -m cura.demo check

# 5. Run the full demo:
python -m cura.demo run
```

Lower-memory laptops: `ollama pull ibm/granite4:3b` (about 2 GB) may work, but it is untested — run `python -m cura.demo check` and the catch-rate report before relying on it.

**Catch-rate report:**

```bash
python scripts/catch_rate.py
```

Scores every labelled reply through the real triage pipeline. In offline mode the model column is labelled "rules + offline stand-in (not AI)". Saves dated output in `docs/evidence/`.

**More demo commands:**

```
python -m cura.demo queue
python -m cura.demo inbox <id>
python -m cura.demo reply <id> "text"
python -m cura.demo advance 24
python -m cura.demo summary <id>
python -m cura.demo audit <id>
python -m cura.demo unmatched
python -m cura.demo text-from <phone> "text"
```

---

## How IBM Bob was used

IBM Bob is an AI coding assistant from IBM. This section is the only place in the README that names it.

- **Plan/Ask mode:** set up project rules (`.bob/rules/`) and the `Bob Logs/` evidence layout. Audited the full repository read-only and produced [`Bob Logs/AUDIT.md`](Bob%20Logs/AUDIT.md) with 29 findings: 3 bugs, 8 inconsistencies, 7 cleanup items, 5 style issues and 6 repo-hygiene items.
- **Agent mode:**
  - Applied the audit fixes: updated `docs/pipeline.md`, added `.env.example`, cleaned `.gitignore`, compacted the Granite answer cache, archived 36 superseded evidence files.
  - Built dashboard v2 from scratch: dark sidebar, slim header with sign-in, home page with live metrics cards, queue with tier grouping and inline flags, item page as a 4-step guided call, completed-items page.
  - Cut the item page from ~35 s to ~13 ms by moving Granite to a background thread with an in-memory cache.
  - Added the notification bell: a dropdown panel showing the last 48 hours of replies with urgency tags and 70-character plain-language summaries.
  - Built the Mothers list, single-mother enrolment form and Check-ins page.
  - Rewrote this README.
- **Rules and logging:** a ground-rules file in `.bob/rules/` governed every session (web layer only, no clinical changes, plain commit messages). A session log was written after every task.

**Verification:** every code change was followed by the full 2488-test suite and a row-for-row cached rescore to confirm no triage output changed.

**Timeline:** development began during the IBM Bob outage that started December 4, 2026, using another AI coding assistant for the triage engine, test sets and early dashboard. IBM Bob took over on December 8, 2026, for the audit, cleanup, dashboard v2 and this README. The core triage logic, phrase lists and holdout results predate Bob's involvement.

Full session logs: [Bob%20Logs/SESSION_LOG.md](Bob%20Logs/SESSION_LOG.md) · [Bob%20Logs/AUDIT.md](Bob%20Logs/AUDIT.md) · [Bob%20Logs/sessions/](Bob%20Logs/sessions/) · [Bob%20Logs/exports/](Bob%20Logs/exports/)

---

## Judging criteria at a glance

| Criterion | Where the repo shows it |
|---|---|
| **Technical execution** | 2488 tests (run `pytest -q`); sealed holdout scored once; Granite reads all four languages; row-for-row rescore after every code change; 122 commits with evidence-linked results; full nurse dashboard |
| **Innovation** | AI reads newcomer-language free text and quotes evidence back to the nurse; urgency-only-up design; self-harm check runs alongside main triage; 13 ms item page with async Granite summary |
| **Challenge fit & real-world impact** | Built for the HBHC program in Ontario; addresses language barriers, postpartum mental health gaps and limited nurse hours; clinical instruments (PHQ-4, WHO danger signs); discreet mode for unsafe home situations |
| **Feasibility & implementation** | Offline mode runs without any AI; PostgreSQL-ready schema; `.env.example` with every setting; pilot path to Toronto Public Health or Peel HBHC; open-source Granite via Ollama, deployable in Canadian cloud |

---

## Feasibility and roadmap

**Pilot path:** Toronto Public Health or Peel HBHC → 6-month pilot with one nurse team and one cohort → evaluate response rates, nurse time saved and clinical flags missed → expand to more units.

[HBHC and BORN Ontario](https://www.bornontario.ca/initiatives-resources/perinatal-and-paediatric-care/healthy-babies-healthy-children-program/)

**What's needed before a pilot:**

- Clinical sign-off on all triage thresholds and message wording (a named clinician)
- Native-speaker review of French, Spanish and Mandarin messages
- A privacy impact assessment under PHIPA
- A regulatory opinion on medical-device status under Health Canada SaMD guidance
- An SMS provider (e.g. Twilio or a Canadian carrier gateway)
- Single sign-on integration for the dashboard (the health unit's SSO)

**Later integration:** HCD-ISCIS (Ontario's public health information system) and BORN Ontario.

**AI hosting:** running on IBM watsonx or on-premises Granite in a Canadian region, so no message data crosses the border.

**Deliberately not built yet:** two-level escalation (nurse → manager), and a nurse-approved answer library for common questions.

---

## Project layout

```
cura/
  registry.py      import and validate the health unit's registry; enrol_one() for the dashboard
  schedule.py      check-in plans, quiet hours, reminders, the scheduler tick
  gateway.py       simulated text gateway (swap for a Canadian SMS provider in a pilot)
  conversation.py  what happens when a mother texts
  triage/          rules, mood-screen scoring, the Granite classifier, the escalate-only pipeline
  queue.py         the nurse queue and nurse actions
  summary.py       pre-call summary (database facts + Granite narrative)
  metrics.py       read-only metric functions for the dashboard
  audit.py         append-only audit trail
  schema.sql       data model (SQLite now, PostgreSQL-ready)
  web/
    routes.py      all Flask routes
    display.py     Jinja filters and display helpers
    templates/     base, home, queue, item, mothers, checkins, completed, unmatched, demo, signin
    static/        cura.css, cura.js
data/
  rules/           danger-sign, crisis and baby-emergency phrase lists (English, French, Spanish, Mandarin)
  screens/         PHQ wording in all four languages (official translations, never machine-translated)
  synthetic/       fictional registry CSV
  testset/         labelled reply CSV files
  templates/       fixed outbound message templates
docs/
  evidence/        catch-rate results, demo runs, timing checks, SHA-256 hashes, evidence index
  pipeline.md      full user journeys, all triage rules, open questions
  media/           dashboard screenshots
scripts/
  catch_rate.py    scores every labelled reply through the real triage pipeline
  build_phq_wording.py  builds PHQ wording JSON from official sources
tests/             unit and end-to-end tests (2488 total)
Bob Logs/
  SESSION_LOG.md   one line per Bob session
  AUDIT.md         29-finding audit from December 8, 2026
  sessions/        full session notes
  exports/         exported session archives
```

---

## Acknowledgements, license and disclaimer

**Acknowledgements.** The triage rules had informal feedback from a registered nurse, and an independent nursing-practice review. Neither is a formal clinical sign-off; that is the next required step.

**License.** Copyright (c) 2026 Caleb Lee and Elyshia Binarto. All rights reserved. See [LICENSE](LICENSE).

Third-party notes:
- **PHQ-4 / PHQ-9** wording is used as published by Drs. Robert L. Spitzer, Janet B.W. Williams, Kurt Kroenke and colleagues (educational grant from Pfizer Inc.). No permission required to reproduce, translate, display or distribute.
- **EPDS** (Edinburgh Postnatal Depression Scale) is © Royal College of Psychiatrists. It is not stored; the nurse gives it by phone and records only the total and whether question 10 was positive.

**Disclaimer.** This is not a medical device and is not for clinical use. All data in this prototype is fictional.
