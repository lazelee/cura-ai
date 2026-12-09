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

IBM Bob was unavailable for the first days of the challenge, so we built the triage engine, test sets and first dashboard with another AI coding assistant. When Bob became available on December 8, it took on the audit, the cleanup, the dashboard rebuild and this README. The triage logic, phrase lists and holdout results came before Bob's work.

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

The months after birth, sometimes called the fourth trimester, are when most of the danger is and the least care is.

**Situation.** Ontario health units aim to reach every new mother within [48 hours of discharge](https://pmc.ncbi.nlm.nih.gov/articles/PMC6964612). After that call, support goes mainly to families already screened as at risk, and everyone else is expected to reach out if something goes wrong.

### 1. Most of the danger comes after she goes home

- **Most deaths are preventable, and most happen after discharge.** US review committees found that [more than 4 in 5 pregnancy-related deaths were preventable, and over half happened between 7 days and one year after delivery](https://archive.cdc.gov/www_cdc_gov/media/releases/2022/p0919-pregnancy-related-deaths.html) (US).
- **Mental health is the leading cause.** Mental health conditions, including suicide and overdose, caused [almost 1 in 4 pregnancy-related deaths, more than any other cause](https://archive.cdc.gov/www_cdc_gov/media/releases/2022/p0919-pregnancy-related-deaths.html) (US), and these deaths [happen disproportionately later in the postpartum period](https://www.npr.org/sections/health-shots/2022/10/21/1129115162/maternal-mortality-childbirth-deaths-prevention).
- **Ontario shows the same pattern.** [Nearly 3 in 10 severe maternal complications happened after birth](https://www.cmaj.ca/lookup/doi/10.1503/cmaj.251425/tab-related-content). Ontario perinatal suicides [cluster late in the first year (median 29 weeks), and about 3 in 5 of these mothers had no mental-health contact in the 30 days before](https://www.cmaj.ca/content/189/34/E1085).
- **Canada's numbers are rising, and likely undercounted.** Canada's maternal deaths [rose by nearly a fifth from 2015 to 2023](https://www.thinkglobalhealth.org/article/the-mysterious-rise-in-canadas-maternal-mortality). The Society of Obstetricians and Gynaecologists of Canada says [late maternal deaths, typically from heart or mental-health causes, now make up most maternal deaths and are the ones least captured](https://sogc.org/en/content/featured-news/Canada-needs-better-data-on-why-women-are-dying-during-and-after-pregnancy.aspx).
- **Mood problems are common.** [Almost 1 in 4 recent mothers in Canada](https://www.cbc.ca/lite/story/1.5188143) reported symptoms consistent with postpartum depression or anxiety (Statistics Canada).

### 2. The usual follow-up does not reach her

- **Visits get missed.** [As many as 2 in 5 women skip their postpartum visit, more among low-income women of colour, and almost 1 in 4 employed mothers are back at work within 10 days](https://www.propublica.org/article/maternal-care-ob-gyns-american-college-of-obstetricians-and-gynecologists) (US, ACOG).
- **Clinic-based checks leave mothers behind.** At Penn Medicine, when mothers were asked to come back to the office for a blood-pressure check, [only 1 in 3 Black mothers returned, against 56% of other mothers](https://community.the-hospitalist.org/content/texting-improves-postpregnancy-hypertension-monitoring-black-women) (US).
- **Warning-sign teaching is squeezed into discharge.** In one US study, [85% of postpartum nurses spent 15 minutes or less on warning signs before discharge](https://lamaze.org/Connecting-the-Dots/Post/postbirth-an-acronym-that-can-reduce-maternal-mortality-and-morbidity-in-the-postpartum-period), during the most exhausting days of a mother's life.
- **Many have no one else to call.** [1 in 5 people in Canada](https://cmaj.ca/content/196/26/E908.full.pdf) have no regular primary care provider.
- **The mothers at highest risk get the least care.** Immigrant women have [2 to 3 times the risk](https://macsphere.mcmaster.ca/handle/11375/18583?mode=full) of postpartum depression, and refugee women [almost 5 times](https://bmcpregnancychildbirth.biomedcentral.com/track/pdf/10.1186/s12884-017-1433-2). Yet in Ontario, [about 1 in 7 immigrant mothers used postpartum mental-health services, against about 1 in 5 other mothers](https://pmc.ncbi.nlm.nih.gov/articles/PMC5066549).
- **Language is a barrier.** [44.9% of Toronto residents](https://www.toronto.ca/wp-content/uploads/2022/08/868f-2021-Census-Backgrounder-Language-FINAL.pdf) speak a non-official language at home. Mandarin and Spanish are the city's first and fourth.

### 3. Texting works when someone acts on every reply

- **Mothers answer texts.** In Penn's trial, [92% of mothers texted their blood pressure, against 44% who came to an office visit](https://nudgeunit.upenn.edu/heart-safe-motherhood) (US).
- **The equity gap closed.** In the same program, [text-based monitoring eliminated the racial gap](https://community.the-hospitalist.org/content/texting-improves-postpregnancy-hypertension-monitoring-black-women) that office visits had left.
- **Outcomes improved.** Readmissions for blood-pressure complications at Penn [fell from 1 in 20 mothers to 1 in 100](https://inquirer.com/health/philadelphia-hospitals-postpartum-blood-pressure-readmissions-20240717.html), and participants had [fewer emergency visits, fewer hospitalisations and lower health-care costs](https://www.pennmedicine.org/news/turning-text-messages-into-a-lifeline).
- **The lesson.** Penn's program worked because a clinical team acted on every reading. Information alone is not enough (see the PROMPTS caveat below). Cura applies the same idea to the whole first year, to danger signs and mood rather than blood pressure, and to replies written in the mother's own words and language, with her public-health nurse acting on them.

### 4. Missing it is expensive

- Untreated perinatal depression and anxiety cost about [US$31,800 for each affected mother and child](https://pmc.ncbi.nlm.nih.gov/articles/PMC7204436) through the child's fifth birthday, in health care, lost earnings and the child's health (US).
- In Canada, [up to 105,000 people a year may experience perinatal mood and anxiety disorders, the most common complication of pregnancy](https://openparliament.ca/committees/health/44-1/108/dr-tina-montreuil-1/only).

**The gap in one line.** After the 48-hour call, a mother who is not flagged as high risk has to notice a problem, decide it is serious and find someone who speaks her language. The mothers least able to do that are the ones most at risk.

**Question.** How can a nurse team keep watch over every mother for a whole year, in her language, without more nurse hours?

**Answer.** Cura sends scheduled text check-ins, scores the mood questions in code, reads free text with IBM Granite and puts only the mothers who need a call at the top of one queue, with the evidence already on screen. Nurses spend their time on the calls that matter, and no mother has to wait until she reaches out.

## Why this approach

Each design choice answers a specific part of the problem.

| Choice | Why we made it |
|---|---|
| **Text messages, not an app** | Texting works on any phone, with no download, data plan or account, and mothers answer texts far more often than they come to a visit (section 3 above). |
| **Cura asks on a schedule** | A mother should not have to recognise a danger sign before anyone hears about it. Check-ins are timed to the risk: danger signs early, mood all year, through the late months when perinatal suicides cluster. |
| **Her public-health nurse follows up** | HBHC nurses already meet her at the 48-hour call and already have the mandate. Cura extends their reach instead of adding a new service or a call centre, and every call outcome is recorded. |
| **Validated questions, scored by code** | The danger signs follow AWHONN POST-BIRTH and WHO guidance. The mood questions are the PHQ-4 and PHQ-9 item 9. Scores are consistent, auditable and comparable over time. |
| **AI that reads her words** | Mothers write in their own words, with typos, slang and mixed languages. On the sealed holdout, rules alone caught 49 of 180 urgent replies; with IBM Granite reading her words, 170 of 180. |
| **AI that never writes to her** | A generated message can be wrong at the worst moment. Every text she receives is fixed, pre-written and reviewable, so the AI can only raise urgency, never give advice. |
| **A local, open model** | IBM Granite is open and runs on the health unit's own machines, so replies never leave its control. That fits PHIPA and keeps costs predictable. |
| **Four languages first** | Mandarin and Spanish are Toronto's first and fourth non-official home languages; English and French are Canada's official languages. Spanish and Mandarin messages point to 811 first, because 9-8-8 texting answers only in English and French. |
| **No blood-pressure analysis** | Health Canada [classes range-based BP alerting as a Class II medical device](https://www.canada.ca/en/health-canada/services/drugs-health-products/medical-devices/application-information/guidance-documents/software-medical-device-guidance/examples.html). Cura records a reading for the nurse but never interprets it. |

### An honest caveat: texting alone does not get mothers to act on danger signs

The closest large program is [PROMPTS](https://www.hks.harvard.edu/centers/cid/publications/impact-evaluation-digital-health-platform-empowering-kenyan-women-across), Jacaranda Health's SMS service in Kenya, which has enrolled more than 750,000 women. It sends information and appointment reminders and runs a two-way helpdesk. A cluster randomised trial in 40 health facilities across 8 counties found small gains in knowledge, birth preparedness, routine care-seeking, newborn care and postpartum care. Seeking care for danger signs was the only area with no significant effect.

Our reading: telling a mother about danger signs, and giving her a helpdesk, still leaves her to notice the sign, decide it matters and reach out. Cura is built around that gap.

- **Cura asks; she only has to answer.** Every check-in asks about danger signs and mood directly, by number. She does not have to start the conversation or know what counts as serious.
- **A danger sign gets a specific instruction at once:** go to emergency now or call 911, do not drive yourself, and what to tell them. It is not general advice.
- **Her own nurse follows up.** An urgent reply puts her at the top of her public-health nurse's queue, with her words and a translation on screen. The nurse records the call outcome, so a missed follow-up shows.
- **Silence is a signal.** No reply brings one reminder, then a flag for the nurse.
- **Mood is screened all year.** Check-ins continue to month 12, which covers the late months when perinatal suicides cluster.

**What we claim, and what we do not.** Cura does not promise that mothers will act on danger signs, and it does not claim to save lives. It claims faster nurse follow-up and wider screening, and a pilot would measure both: the share of mothers screened at each check-in, the time from an urgent reply to a nurse's call, and the urgent replies that were missed.

| Program | Who starts the contact | Who follows up | Scope |
|---|---|---|---|
| PROMPTS (Kenya) | The mother texts a question; the service sends reminders | A central helpdesk | Pregnancy and early postpartum |
| Penn Heart Safe Motherhood (US) | The mother texts blood-pressure readings on a schedule | The hospital's clinical team | Blood pressure, first weeks after birth |
| MomConnect (South Africa) | The service sends stage-based information; the mother can text a helpdesk | A national helpdesk | Pregnancy and infancy information |
| **Cura** | **The service asks scheduled questions; she answers** | **Her own public-health nurse, ranked by urgency** | **Danger signs and mood through the baby's first year, in four languages** |

## How it works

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

### Limitations, how we reduce them, and what comes next

| Limitation | How we reduce it now | What comes next |
|---|---|---|
| Every test reply was drafted with AI, and most have not been checked by native speakers. | Two sealed holdouts, each hashed and committed before scoring and scored once. The replies cover typos, slang, mixed languages and pinyin. | Native-speaker review of the test sets and messages. In a pilot, a test set built from real replies, with consent and identifiers removed. |
| The holdouts were drafted by the same AI assistant that helped build Cura, so they may share its blind spots. | They were drafted in a separate session that never saw Cura's rules, prompts, code or dev set. Results are reported with a confidence interval. | A holdout written by nurses and native speakers who have never seen Cura. |
| 10 of 180 urgent replies in the holdout did not reach red. | Danger-sign and crisis phrases get a reply from the rules at once. A nurse reads every reply, including green ones. An unclear answer becomes at least yellow, and silence is flagged. | Review each miss and extend the phrase lists and prompt. In a pilot, nurses audit a sample of green replies to measure misses. |
| Clinical wording and urgency levels are not yet signed off. | Every threshold and message is marked `CLINICAL` in the code. Feedback from a registered nurse and an independent nursing-practice review shaped round 7. | Sign-off by a named clinician before any pilot. |
| Texting is simulated and Cura runs on one laptop. | The SMS gateway is a separate module, and the schema is kept close to PostgreSQL. | A Canadian SMS provider, a privacy impact assessment, Canadian hosting and the health unit's single sign-on. |
| Medical-device status is not settled. | Cura does not interpret blood pressure or other readings, and the AI never instructs a mother. | A regulatory opinion under Health Canada's software as a medical device guidance. |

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
