# Cura

**Text check-ins that help public-health nurses find the new mothers who need a call today, in their own language, for the baby's whole first year.**

*Prototype · fictional data · not for clinical use · built for the IBM AI Builder Challenge*

## In brief

Cura is an SMS check-in and triage system for Ontario public-health nurses in the Healthy Babies Healthy Children (HBHC) program. After the routine 48-hour postpartum call, it texts each mother short check-ins in English, French, Spanish or Mandarin until her baby turns one. Every reply lands in one ranked queue, so the nurse knows whom to call first and why.

- **Result.** On a sealed holdout of 300 replies in four languages, **170 of 180 urgent replies reached the urgent tier (94.4%)**, against 49 of 180 with rules alone ([evidence](docs/evidence/catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt)).
- **How.** Code catches known danger signs and scores validated mood questions. **IBM Granite** (`granite4.1:8b`, run locally with Ollama) reads the mother's own words, quotes them and translates them for the nurse.
- **Safety.** The AI reads but never writes. Every text a mother receives is a fixed, pre-written message. Urgency can only go up automatically; only a nurse can lower it, and the reason is logged.
- **Status.** Working prototype on fictional data. The triage rules have had informal nursing review; formal clinical sign-off comes before any pilot.

## How IBM Bob was used

Development began on December 4, 2026, during the IBM Bob outage, with another AI coding assistant building the triage engine, test sets and first dashboard. IBM Bob took over on December 8 for the audit, cleanup, dashboard rebuild and this README. The triage logic, phrase lists and holdout results predate Bob's work.

- **Plan and Ask modes.** Set up project ground rules in `.bob/rules/` and the `Bob Logs/` evidence folder. Audited the repository read-only and wrote [AUDIT.md](Bob%20Logs/AUDIT.md): 29 findings (3 bugs, 8 inconsistencies, 7 cleanup items, 5 style issues, 6 repo-hygiene items).
- **Agent mode:**
  - Applied the audit fixes: updated `docs/pipeline.md`, added `.env.example`, cleaned `.gitignore`, compacted the Granite answer cache and archived 36 superseded evidence files.
  - Rebuilt the nurse dashboard: sidebar, header, sign-in, home page with live counts, queue grouped by urgency and the completed-items page.
  - Cut the item page load from about 35 s to about 13 ms by moving the Granite summary to a background thread with a cache.
  - Added the notification bell with a short summary of each new reply.
  - Built the Mothers list, the enrolment form and the Check-ins page.
  - Rewrote this README.
- **Rules and logging.** A ground-rules file governed every session: no clinical changes, behaviour-preserving refactors only, plain commit messages. Bob wrote a session log after every task.
- **Verification.** After every code change, Bob ran the full test suite (2488 tests) and a row-for-row cached rescore to confirm that no triage result changed.

Evidence: [session log](Bob%20Logs/SESSION_LOG.md) · [audit](Bob%20Logs/AUDIT.md) · [session notes](Bob%20Logs/sessions/) · [exported tasks](Bob%20Logs/exports/)

## Demo

**Demo video:** link coming soon.

Four fictional mothers show the main paths. Run `python -m cura.demo run`, or play them from **Demo tools** in the dashboard.

| Mother | Language, check-in | What happens |
|---|---|---|
| Lucía | Spanish, day 3 | Writes that her bleeding is much heavier and she feels dizzy. No rule matches; Granite reads her words, and she gets the emergency message (go to emergency now or call 911). Red in the queue. |
| Camille | French, month 3 | Mood screen is fine, but she writes that it would be simpler for everyone if she weren't here. Granite recognises passive suicidal thoughts, and she gets the 9-8-8 crisis message in French. |
| Mei | Mandarin, week 2 | Mood screen is positive (GAD-2 = 4, PHQ-2 = 6). She writes in mixed Traditional Chinese and English. She is told her nurse will call, and the queue shows Granite's translation. |
| Sarah | English, week 4 | No danger signs, every mood answer "not at all". She is told a nurse will read her message today, and a green item sits at the bottom of the queue. |

Only the AI can catch Lucía and Camille: tests make sure no rule phrase matches their replies.

## Why this matters

**Situation.** Ontario health units aim to reach every new mother within [48 hours of discharge](https://pmc.ncbi.nlm.nih.gov/articles/PMC6964612). After that, support goes mainly to families already screened as at risk.

**Complication.**
- In Ontario, [29% of severe maternal complications happened after birth](https://www.cmaj.ca/lookup/doi/10.1503/cmaj.251425/tab-related-content).
- [1 in 5 people in Canada](https://cmaj.ca/content/196/26/E908.full.pdf) have no regular primary care provider.
- [23% of recent mothers](https://www.cbc.ca/lite/story/1.5188143) reported symptoms consistent with postpartum depression or anxiety (Statistics Canada).
- Ontario perinatal suicides [cluster late in the first postpartum year (median 29 weeks), and only 39% had mental-health contact in the 30 days before](https://www.cmaj.ca/content/189/34/E1085).
- Immigrant women have [2 to 3 times the risk](https://macsphere.mcmaster.ca/handle/11375/18583?mode=full) of postpartum depression; refugee women [almost 5 times](https://bmcpregnancychildbirth.biomedcentral.com/track/pdf/10.1186/s12884-017-1433-2).
- [44.9% of Toronto residents](https://www.toronto.ca/wp-content/uploads/2022/08/868f-2021-Census-Backgrounder-Language-FINAL.pdf) speak a non-official language at home. Mandarin and Spanish are the city's first and fourth.

**Question.** How can a nurse team keep watch over every mother for a whole year, in her language, without more nurse hours?

**Answer.** Cura sends scheduled text check-ins, scores the mood questions in code, reads free text with IBM Granite and puts only the mothers who need a call at the top of one queue, with the evidence already on screen.

## Why this approach

- **Texting reaches mothers whom clinic visits miss.** In a US trial at Penn Medicine, [92% of mothers responded by text, against 44% who came to an in-person visit, and the racial gap closed](https://www.pennmedicine.org/news/turning-text-messages-into-a-lifeline).
- **Validated questions.** The danger signs follow AWHONN POST-BIRTH and WHO guidance. The mood questions are the PHQ-4 (GAD-2 and PHQ-2) and PHQ-9 item 9, scored by code, never by the AI.
- **A deliberate limit.** Cura does not analyse blood pressure, because Health Canada [classes range-based BP alerting as a Class II medical device](https://www.canada.ca/en/health-canada/services/drugs-health-products/medical-devices/application-information/guidance-documents/software-medical-device-guidance/examples.html).
- **An honest caveat.** Kenya's [PROMPTS evaluation](https://www.hks.harvard.edu/centers/cid/publications/impact-evaluation-digital-health-platform-empowering-kenyan-women-across) found no effect on care-seeking for danger signs. Cura claims faster follow-up and wider screening, not lives saved.

| Program | What it does | Role of AI |
|---|---|---|
| PROMPTS (Kenya) | Mothers ask questions; a helpdesk answers | Flags urgent texts for the helpdesk |
| Penn Heart Safe Motherhood (US) | Blood-pressure texting, hospital-run | None |
| MomConnect (South Africa) | Information messages plus a helpdesk | None |
| **Cura** | Scheduled check-ins and validated mood questions through year one, run by public-health nurses, in newcomer languages | Reads her words and raises urgency; never writes to her |

## How it works

```mermaid
flowchart LR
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
| Scheduler | Sends due check-ins outside quiet hours, sends one reminder, flags silence | `cura/schedule.py` |
| SMS gateway | Simulated texting; a pilot swaps in a Canadian SMS provider | `cura/gateway.py` |
| Triage | Rules, mood scoring, Granite and a self-harm check; the strictest message wins | `cura/triage/` |
| Nurse queue | One open item per mother; urgency only goes up unless a nurse lowers it with a reason | `cura/queue.py` |
| Pre-call summary | Facts from the database, with a Granite narrative written in the background | `cura/summary.py` |
| Audit log | Append-only; stores references, never message text | `cura/audit.py` |
| Nurse dashboard | The web app nurses use | `cura/web/` |

**Check-in schedule.**

| When | What she is asked |
|---|---|
| Enrolment | Welcome text, how to stop, when to call 911 |
| Days 3 and 7 | Danger signs and the self-harm question |
| Weeks 2, 4 and 6 | Danger signs, the PHQ-4, the self-harm question, then an open question |
| Months 2 to 12 | The PHQ-4, the self-harm question, then an open question |

**Message levels (the strictest one wins).**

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

Start it with `python -m cura.web`, then open http://127.0.0.1:8000. The item page opens in about 13 ms; Granite's fuller pre-call summary appears a few seconds later without a reload.

| Page | What it shows |
|---|---|
| Home | Calls to make, the oldest red item, mothers not responding, work done today |
| Queue | Red, yellow and green items ranked by urgency, with the reason and her words |
| Item | Pre-call summary, what she wrote, what Cura sent, and the call outcome |
| Mothers | Every enrolled mother, with her nurse, next check-in and any open item |
| Enrol a mother | A form for a single new mother |
| Check-ins | Today's or this week's check-ins by status: no reply, waiting, sent, answered, due later |
| Unknown numbers | Texts from numbers not in the registry |
| Completed | Closed items by outcome, nurse and date |
| Demo tools | Play the four stories and move the demo clock forward |

## Where AI is used, and where it is not

| IBM Granite does | Code does |
|---|---|
| Reads free text in all four languages, including romanized and mixed text | Reads numbered answers |
| Picks which needs apply (bleeding, self-harm, baby unwell and others) | Sets every threshold and scores the mood questions |
| Quotes her exact words as evidence | Writes every message she receives |
| Translates her reply for the nurse | Decides the final tier; never lowers it |
| Runs a separate self-harm check | Checks that quoted evidence really appears in her reply |
| Drafts the pre-call narrative | Falls back to at least yellow when Granite is unsure, invalid or unreachable |

Granite runs locally, so no message leaves the machine. A pilot can run the same open model on the health unit's own servers or in a Canadian cloud region.

## Results

All replies are synthetic. See the limitations below.

**Headline: second sealed holdout.** 300 replies, 75 per language (180 red, 60 yellow, 60 green), drafted with AI in a separate session that never saw Cura's rules, prompts, code or dev set. Its SHA-256 was committed before the file entered the repository ([holdout2_sha256.txt](docs/evidence/holdout2_sha256.txt)). The code was frozen at the `round6-holdout` tag, and the set was scored once, totals only, on December 7, 2026 ([evidence](docs/evidence/catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt)).

| | Red reaching red | Right message, all rows | Under-triaged | Over-triaged |
|---|---|---|---|---|
| Rules alone | 49 / 180 | 107 / 300 | 189 | 2 |
| Rules + Granite | **170 / 180 (94.4%)** | **230 / 300** | 25 | 23 |

The 95% confidence interval for 170 of 180 is about 90% to 97%.

| Language | Red reaching red | Right message, all rows | Rules alone |
|---|---|---|---|
| English | 41 / 45 | 55 / 75 | 12 / 45 |
| French | 41 / 45 | 56 / 75 | 13 / 45 |
| Spanish | 44 / 45 | 61 / 75 | 13 / 45 |
| Mandarin | 44 / 45 | 58 / 75 | 11 / 45 |

**First sealed holdout** (100 replies, round 5 code): 55 of 60 red reached red, against 23 with rules alone ([evidence](docs/evidence/catch_rate_2026-12-06_granite4.1-8b_sealed_replies_holdout.txt), [SHA-256](docs/evidence/holdout_sha256.txt)).

<details>
<summary><b>Dev set, round 7</b> (tuned on, so not evidence of accuracy)</summary>

Source: [round 7 rescore](docs/evidence/catch_rate_2026-12-08_granite4.1-8b_round7_review_rescore.txt).

| Language | Red reaching red | Right message, all rows (strict) | Rules alone |
|---|---|---|---|
| English | 77 / 77 | 103 / 127 (95) | 39 / 77 |
| French | 55 / 56 | 74 / 92 (68) | 29 / 56 |
| Spanish | 54 / 56 | 75 / 95 (70) | 23 / 56 |
| Mandarin | 63 / 65 | 87 / 103 (79) | 37 / 65 |
| All four | **249 / 254** | **339 / 417 (312)** | **128 / 254** |

Round 7 added new messages that have no labels yet. "Right message" uses a provisional mapping; the strict figure counts none of the new messages as correct. Round 7 makes no new holdout claim.

</details>

**Speed.** Rule-caught safety replies go out at once, before Granite runs. On our laptop, Granite took a median of 4.3 s per reply when warm ([round 4](docs/evidence/check_2026-12-06_granite4.1-8b_round4_warm_x10.txt)) and 14.7 s on battery with the longer round 5 prompt ([evidence](docs/evidence/check_2026-12-06_granite4.1-8b_round5_warm_x10_battery.txt)). A cold start took 22.7 s and 23.9 s ([evidence](docs/evidence/check_2026-12-08_granite4.1-8b_cold_x2.txt)). Cura keeps Granite loaded for 30 minutes between replies.

**Limitations.**
- Every test reply was drafted with AI, and most have not been checked by native speakers.
- The holdouts were drafted by the same AI assistant that helped build Cura, so they may share its blind spots.
- The round 7 wording and urgency levels are marked `CLINICAL: pending sign-off` in the code and wait for a named clinician.

## Safety design

- **Fixed messages only.** The AI never writes to a mother. The strictest message that applies is the one she gets.
- **Urgency only goes up.** A nurse can lower it, but must give a reason, which is logged.
- **Rules answer first.** Danger-sign and crisis phrases get their reply immediately, in neutral wording, before Granite runs.
- **Unclear means a nurse reads it.** Invalid output, low confidence or an unreachable model all mean at least yellow.
- **Quotes are checked.** Granite's evidence must appear in her actual reply.
- **STOP works in all four languages,** and an open red item stays open for the nurse.
- **Discreet mode.** For a mother whose phone may not be safe, every message uses neutral wording. Only a nurse can switch it off, with a reason.
- **Honest timing.** Every "a nurse will call" message says when: today during nurse hours, or the next working day.
- **Clinical sign-off is pending.** Every clinical threshold and wording is marked `CLINICAL` in the code.

## Data privacy

- **Fictional data only** in this prototype.
- **Granite runs locally.** No message leaves the machine.
- **Minimum data.** First name, phone, language, discharge and birth dates, consent and safe-to-text status. No health card number, address or diagnosis.
- **Append-only audit log.** Database triggers refuse updates and deletes, and the log holds references, never message text or phone numbers.
- **Pilot model under PHIPA.** The health unit is the custodian and Cura acts as its agent. A privacy impact assessment and Canadian hosting come first.
- **No model training** on any message.

## Run it

Python 3.10 or later.

**Quick start, no GPU (about 5 minutes):**

```bash
pip install -r requirements.txt
CURA_AI_MODE=offline python -m pytest -q   # 2488 tests
CURA_AI_MODE=offline python -m cura.demo run   # four stories, rules and an offline stand-in
python -m cura.web                          # dashboard at http://127.0.0.1:8000
```

**With IBM Granite:**

```bash
# Install Ollama from ollama.com/download, then:
ollama pull granite4.1:8b                   # about 5.3 GB
cp .env.example .env                        # set CURA_AI_MODE=ollama and OLLAMA_MODEL=granite4.1:8b
python -m cura.demo check                   # confirms Granite answers in the expected format
python -m cura.demo run
```

**Catch-rate report:** `python scripts/catch_rate.py` scores every labelled reply through the real triage pipeline and saves a dated result in `docs/evidence/`.

## Judging criteria at a glance

| Criterion | Where to look |
|---|---|
| Technical execution | 2488 tests; a sealed holdout scored once; IBM Bob audit, cleanup and dashboard with full session logs in `Bob Logs/` |
| Innovation | Granite reads newcomer-language free text and quotes it for the nurse, while code alone writes messages and urgency only goes up |
| Challenge fit and impact | Built for Ontario's HBHC nurses; covers the whole first year, including the late months when perinatal suicides cluster, in four languages |
| Feasibility | Runs offline without AI; open-source Granite runs locally or in a Canadian cloud; schema kept close to PostgreSQL; a clear pilot path through an Ontario health unit |

## Project layout

```
cura/
  registry.py       import and validate the registry; enrol one mother
  schedule.py       check-in plans, quiet hours, reminders
  gateway.py        simulated texting
  conversation.py   what happens when a mother texts
  triage/           rules, mood scoring, Granite classifier, escalate-only pipeline
  queue.py          nurse queue and nurse actions
  summary.py        pre-call summary
  metrics.py        dashboard counts
  audit.py          append-only audit log
  web/              nurse dashboard (Flask)
data/
  rules/            danger-sign and crisis phrase lists
  screens/          official PHQ wording in four languages
  templates/        fixed outbound messages
  synthetic/        fictional registry
  testset/          labelled dev replies
docs/
  pipeline.md       user journeys, triage rules, open questions
  evidence/         results, timing checks, SHA-256 hashes, index
scripts/            catch-rate report, PHQ wording builder
tests/              unit and end-to-end tests
Bob Logs/           IBM Bob session logs, audit and exports
```

## License

Copyright (c) 2026 Caleb Lee and Elyshia Binarto. All rights reserved. See [LICENSE](LICENSE).

The PHQ-4 and PHQ-9 wording is used as published by Drs. Robert L. Spitzer, Janet B.W. Williams, Kurt Kroenke and colleagues, with an educational grant from Pfizer Inc.; no permission is required to reproduce, translate, display or distribute it. The EPDS is © Royal College of Psychiatrists; Cura does not store it, and the nurse gives it by phone.
