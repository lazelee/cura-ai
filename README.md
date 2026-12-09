# Cura

**Text check-ins that help public-health nurses find the new mothers who need a call today, in their own language, for the baby's whole first year.**

*Prototype · fictional data · not for clinical use · built for the IBM AI Builder Challenge*

## Summary

Cura is an SMS check-in and triage system for Ontario public-health nurses in the Healthy Babies Healthy Children (HBHC) program. After the routine 48-hour postpartum call, it texts each mother short check-ins in English, French, Spanish or Mandarin until her baby turns one, and every reply lands in one ranked queue so the nurse knows whom to call first and why. Code catches known danger signs and scores validated mood questions, while **IBM Granite** (`granite4.1:8b`, run locally with Ollama) reads the mother's own words, quotes them and translates them for the nurse. The AI reads but never writes: every text a mother receives is a fixed, pre-written message, and urgency can only go up automatically. On a sealed holdout of 300 replies in four languages, **170 of 180 urgent replies reached the urgent tier (94.4%)**, compared with 49 of 180 using rules alone ([evidence](docs/evidence/catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt)).

## How IBM Bob was used

IBM Bob was unavailable for the first days of the challenge, so we built the triage engine, test sets and first dashboard with another AI coding assistant. Once Bob became available on December 8, it took on the audit, the cleanup, the dashboard rebuild and the first draft of this README, building on the triage logic, phrase lists and holdout results that were already in place.

- **Plan and Ask modes.** Bob set up project ground rules in `.bob/rules/` and the `Bob Logs/` evidence folder, then audited the repository read-only and wrote [AUDIT.md](Bob%20Logs/AUDIT.md) with 29 findings (3 bugs, 8 inconsistencies, 7 cleanup items, 5 style issues and 6 repo-hygiene items).
- **Agent mode.** Bob then made the changes:
  - applied the audit fixes, which updated `docs/pipeline.md`, added `.env.example`, cleaned `.gitignore`, compacted the Granite answer cache and archived 36 superseded evidence files;
  - rebuilt the nurse dashboard with a sidebar, header, sign-in, a home page with live counts, a queue grouped by urgency and a completed-items page;
  - cut the item page load from about 35 s to about 13 ms by moving the Granite summary to a cached background thread;
  - added a notification bell that shows a short summary of each new reply;
  - built the Mothers list, the enrolment form and the Check-ins page.
- **Rules and logging.** A ground-rules file governed every session, requiring no clinical changes, behaviour-preserving refactors only and plain commit messages. Bob wrote a session log after every task.
- **Verification.** After every code change, Bob ran the full test suite (2,488 tests) and a row-for-row cached rescore to confirm that no triage result changed.

Evidence: [session log](Bob%20Logs/SESSION_LOG.md) · [audit](Bob%20Logs/AUDIT.md) · [session notes](Bob%20Logs/sessions/) · [exported tasks](Bob%20Logs/exports/)

## Demo

**Demo video:** link coming soon.

Four fictional mothers show the main paths through Cura. You can play them with `python -m cura.demo run` or from **Demo tools** in the dashboard.

| Mother | Language, check-in | What happens |
|---|---|---|
| Lucía | Spanish, day 3 | She writes that her bleeding is much heavier and she feels dizzy. No rule matches, but Granite reads her words and she gets the emergency message (go to emergency now or call 911). She appears as red in the queue. |
| Camille | French, month 3 | Her mood screen is fine, but she writes that it would be simpler for everyone if she weren't here. Granite recognises a passive suicidal thought, and she gets the 9-8-8 crisis message in French. |
| Mei | Mandarin, week 2 | Her mood screen is positive (GAD-2 = 4, PHQ-2 = 6) and she writes in mixed Traditional Chinese and English. She is told her nurse will call, and the queue shows Granite's translation. |
| Sarah | English, week 4 | She reports no danger signs and answers "not at all" to every mood question. She is told a nurse will read her message today, and a green item sits at the bottom of the queue. |

Lucía and Camille show what rules alone would miss. Tests confirm that no rule phrase matches their replies, so only Granite can catch them.

## How it works

Cura runs as one pipeline from the health unit's registry to the nurse's call, and every step is recorded in an append-only audit log.

```mermaid
flowchart TD
    A[Registry import] --> B[Check-in plan<br/>from discharge and birth dates]
    B --> C[Scheduler<br/>quiet hours, reminders]
    C --> D[SMS<br/>fixed messages only]
    D --> E[Mother replies]
    E --> F[Rules and mood scoring]
    E --> G[IBM Granite<br/>reads, quotes, translates,<br/>self-harm check]
    F --> H[Strictest fixed reply wins]
    G --> H
    H --> I[Ranked nurse queue]
    I --> J[Pre-call summary]
    J --> K[Nurse call and outcome]
    K --> L[Append-only audit log]
```

| Part | What it does | Code |
|---|---|---|
| Registry import | Validates each row, enrols the mother and builds her check-in plan | `cura/registry.py` |
| Scheduler | Sends due check-ins outside quiet hours, sends one reminder and flags silence | `cura/schedule.py` |
| SMS gateway | Simulates texting; a pilot would swap in a Canadian SMS provider | `cura/gateway.py` |
| Triage | Combines rules, mood scoring, Granite and a self-harm check; the strictest message wins | `cura/triage/` |
| Nurse queue | Keeps one open item per mother; urgency only goes up unless a nurse lowers it with a reason | `cura/queue.py` |
| Pre-call summary | Pulls facts from the database and adds a Granite narrative written in the background | `cura/summary.py` |
| Audit log | Stores references only, never message text, and cannot be edited | `cura/audit.py` |
| Nurse dashboard | Provides the web app nurses use | `cura/web/` |

**Check-in schedule.** Check-ins focus on danger signs in the first weeks and continue to screen mood through month 12.

| When | What she is asked |
|---|---|
| Enrolment | Welcome text, how to stop and when to call 911 |
| Days 3 and 7 | Danger signs and the self-harm question |
| Weeks 2, 4 and 6 | Danger signs, the PHQ-4, the self-harm question and an open question |
| Months 2 to 12 | The PHQ-4, the self-harm question and an open question |

**Message levels.** When more than one signal applies, the strictest message is the one she receives.

| Signal | Tier | Fixed message |
|---|---|---|
| Baby emergency signs | Red | Call 911 for the baby |
| Crisis with a plan or intent, psychosis, harm to the baby | Red | Get help now: call 911 |
| Crisis phrase, or a positive self-harm answer | Red | 9-8-8 crisis message |
| Danger sign, or her temperature 38 °C or higher | Red | Go to emergency now or call 911 |
| Baby fever or unwell | Red | Take your baby to emergency, or call the doctor now |
| Not safe at home | Red | Neutral wording; if you are in danger, call 911 |
| PHQ-2 or GAD-2 score of 3 or more, or Granite red | Red | Your nurse will call you |
| Low-grade fever, possible mastitis, a danger sign she says she does not have | Yellow | Your nurse will read your message |
| All fine | Green | A nurse will read your message today |

Spanish and Mandarin messages name 811 first, then 9-8-8 (which answers in English or French, with an interpreter by phone), then 911.

## The nurse dashboard

Nurses work from a web dashboard at http://127.0.0.1:8000 (see [Run it](#run-it)). The item page opens in about 13 ms, and Granite's fuller pre-call summary appears a few seconds later without a reload.

| Page | What it shows |
|---|---|
| Home | Calls to make, the oldest red item, mothers not responding and work done today |
| Queue | Red, yellow and green items ranked by urgency, with the reason and her words |
| Item | The pre-call summary, what she wrote, what Cura sent and the call outcome |
| Mothers | Every enrolled mother, with her nurse, next check-in and any open item |
| Enrol a mother | A form for enrolling a single new mother |
| Check-ins | Today's or this week's check-ins by status: no reply, waiting, sent, answered or due later |
| Unknown numbers | Texts from numbers not in the registry |
| Completed | Closed items by outcome, nurse and date |
| Demo tools | Controls to play the four stories and move the demo clock forward |

## Results

Our results are based on our test dataset.

**Second sealed holdout.** This set has 300 replies, 75 per language (180 red, 60 yellow and 60 green), drafted with AI in a separate session that never saw Cura's rules, prompts, code or dev set. Its SHA-256 was committed before the file entered the repository ([holdout2_sha256.txt](docs/evidence/holdout2_sha256.txt)). The code was frozen at the `round6-holdout` tag, and the set was scored once, totals only, on December 7, 2026 ([evidence](docs/evidence/catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt)).

| | Red reaching red | Right message, all rows | Under-triaged | Over-triaged |
|---|---|---|---|---|
| Rules alone | 49 / 180 | 107 / 300 | 189 | 2 |
| Rules + Granite | **170 / 180 (94.4%)** | **230 / 300** | 25 | 23 |

The 95% confidence interval for 170 of 180 is about 90% to 97%, and performance holds across all four languages.

| Language | Red reaching red | Right message, all rows | Rules alone |
|---|---|---|---|
| English | 41 / 45 | 55 / 75 | 12 / 45 |
| French | 41 / 45 | 56 / 75 | 13 / 45 |
| Spanish | 44 / 45 | 61 / 75 | 13 / 45 |
| Mandarin | 44 / 45 | 58 / 75 | 11 / 45 |

**First sealed holdout.** On 100 replies scored with the round 5 code, 55 of 60 red replies reached red, compared with 23 using rules alone ([evidence](docs/evidence/catch_rate_2026-12-06_granite4.1-8b_sealed_replies_holdout.txt), [SHA-256](docs/evidence/holdout_sha256.txt)).

<details>
<summary><b>Dev set, round 7</b> (used for tuning, so reported separately from the holdouts)</summary>

Source: [round 7 rescore](docs/evidence/catch_rate_2026-12-08_granite4.1-8b_round7_review_rescore.txt).

| Language | Red reaching red | Right message, all rows (strict) | Rules alone |
|---|---|---|---|
| English | 77 / 77 | 103 / 127 (95) | 39 / 77 |
| French | 55 / 56 | 74 / 92 (68) | 29 / 56 |
| Spanish | 54 / 56 | 75 / 95 (70) | 23 / 56 |
| Mandarin | 63 / 65 | 87 / 103 (79) | 37 / 65 |
| All four | **249 / 254** | **339 / 417 (312)** | **128 / 254** |

Round 7 added new messages that do not have labels yet. "Right message" uses a provisional mapping, and the strict figure counts none of the new messages as correct. Round 7 makes no new holdout claim.

</details>

**Speed.** Replies caught by the rules get their safety message at once, before Granite runs. On our laptop, Granite took a median of 4.3 s per reply when warm ([round 4](docs/evidence/check_2026-12-06_granite4.1-8b_round4_warm_x10.txt)) and 14.7 s on battery with the longer round 5 prompt ([evidence](docs/evidence/check_2026-12-06_granite4.1-8b_round5_warm_x10_battery.txt)). A cold start took 22.7 s and 23.9 s ([evidence](docs/evidence/check_2026-12-08_granite4.1-8b_cold_x2.txt)), so Cura keeps Granite loaded for 30 minutes between replies.

## Run it

Cura needs Python 3.10 or later. The quick start runs without a GPU and takes about five minutes.

```bash
pip install -r requirements.txt
CURA_AI_MODE=offline python -m pytest -q   # 2488 tests
CURA_AI_MODE=offline python -m cura.demo run   # four stories, rules and an offline stand-in
python -m cura.web                          # dashboard at http://127.0.0.1:8000
```

To run with IBM Granite, install Ollama from ollama.com/download and then:

```bash
ollama pull granite4.1:8b                   # about 5.3 GB
cp .env.example .env                        # set CURA_AI_MODE=ollama and OLLAMA_MODEL=granite4.1:8b
python -m cura.demo check                   # confirms Granite answers in the expected format
python -m cura.demo run
```

To reproduce the catch-rate figures, run `python scripts/catch_rate.py`. It scores every labelled reply through the real triage pipeline and saves a dated result in `docs/evidence/`.

## Safety design

- **Fixed messages only.** The AI never writes to a mother, and the strictest message that applies is the one she gets.
- **Urgency only goes up.** A nurse can lower it, but must give a reason, which is logged.
- **Rules answer first.** Danger-sign and crisis phrases get their reply immediately, in neutral wording, before Granite runs.
- **Unclear replies go to a nurse.** Invalid output, low confidence or an unreachable model all result in at least yellow.
- **Quotes are checked.** Granite's evidence must appear word for word in her actual reply.
- **STOP works in all four languages.** An open red item stays open for the nurse after she opts out.
- **Discreet mode.** For a mother whose phone may not be safe, every message uses neutral wording, and only a nurse can switch it off, with a reason.
- **Clear timing.** Every "a nurse will call" message says when: today during nurse hours, or the next working day.
- **Clinical review.** Every clinical threshold and wording is marked `CLINICAL` in the code so it can be signed off before a pilot.

## Data privacy

- **Fictional data only.** This prototype uses no real patient information.
- **Granite runs locally.** No message leaves the machine, and a pilot can run the same open model on the health unit's own servers or in a Canadian cloud region.
- **Minimum data.** Cura stores first name, phone, language, discharge and birth dates, consent and safe-to-text status, with no health card number, address or diagnosis.
- **Append-only audit log.** Database triggers refuse updates and deletes, and the log holds references, never message text or phone numbers.
- **Pilot model under PHIPA.** The health unit is the custodian and Cura acts as its agent, with a privacy impact assessment and Canadian hosting in place first.
- **No model training.** No message is ever used to train a model.

## License

Copyright (c) 2026 Caleb Lee and Elyshia Binarto. All rights reserved. See [LICENSE](LICENSE).

The PHQ-4 and PHQ-9 wording is used as published by Drs. Robert L. Spitzer, Janet B.W. Williams, Kurt Kroenke and colleagues, with an educational grant from Pfizer Inc.; no permission is required to reproduce, translate, display or distribute it. The EPDS is © Royal College of Psychiatrists; Cura does not store it, and the nurse gives it by phone.
