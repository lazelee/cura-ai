# Cura

Cura is an SMS check-in and triage system that helps Ontario public-health nurses find the new mothers who need a call today. After the routine 48-hour postpartum call, it texts each mother short check-ins in English, French, Spanish or Mandarin until her baby turns one, then ranks every reply in a single nurse queue. It is a working prototype on fictional data, built for the IBM AI Builder Challenge.

**Demo video:** link coming soon.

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

1. **Schedule:** Cura imports the health unit's registry and builds each mother's check-in plan from her discharge and birth dates. Early check-ins focus on danger signs, and mood is screened with the PHQ-4 through month 12.
2. **Check in:** The scheduler sends fixed, pre-written texts outside quiet hours, sends one reminder and flags silence for the nurse.
3. **Triage:** Code catches known danger signs and scores the mood questions. IBM Granite (`granite4.1:8b`, run locally with Ollama) reads her free text, quotes her words, translates them for the nurse and runs a separate self-harm check. The strictest fixed message that applies goes out at once.
4. **Follow up:** Each reply lands in one queue ranked red, yellow and green, with her words, a translation and a pre-call summary on screen. The nurse records the call outcome in an append-only audit log.

The AI reads but never writes to mothers. Urgency can only go up automatically, and only a nurse can lower it, with a logged reason. When Granite is unsure, gives invalid output or cannot be reached, the reply is marked at least yellow so a nurse reads it.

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

- **Schedule:** Cura imports the health unit's registry and builds each mother's check-in plan from her discharge and birth dates. Early check-ins focus on danger signs, and mood is screened with the PHQ-4 through month 12.
- **Check-ins:** The scheduler sends fixed, pre-written texts outside quiet hours, sends one reminder and flags silence for the nurse.
- **Triage:** Code catches known danger signs and scores the mood questions. IBM Granite (granite4.1:8b, run locally with Ollama) reads her free text, quotes her words, translates them for the nurse and runs a separate self-harm check. The strictest fixed message that applies goes out at once.
- **Follow Up:** Each reply lands in one queue ranked red, yellow and green, with her words, a translation and a pre-call summary on screen. The nurse records the call outcome in an append-only audit log.

The AI reads but never writes to mothers. Urgency can only go up automatically, and only a nurse can lower it, with a logged reason. When Granite is unsure, gives invalid output or cannot be reached, the reply is marked at least yellow so a nurse reads it.
## The nurse dashboard

Nurses work from a web dashboard at http://127.0.0.1:8000 (see [Run it](#run-it)).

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

## How IBM Bob was used

- **Plan and Ask modes:** Bob set up project ground rules and audited the repository read-only. The audit, in [AUDIT.md](Bob%20Logs/AUDIT.md), lists 29 findings.
- **Agent mode:** Bob applied the audit fixes and archived 36 superseded evidence files. It also rebuilt the nurse dashboard, cut the item page load from about 35 s to about 13 ms, added the notification bell, and built the Mothers, Enrol and Check-ins pages.

IBM Bob was unavailable for the first days of the challenge, so the triage engine, test sets and first dashboard were built with Claude Code before December 8. After every code change, Bob ran all 2,488 tests and a row-for-row rescore to confirm that no triage result changed. It logged every session in the [session log](Bob%20Logs/SESSION_LOG.md).

## Results

Our results are based on our test dataset.

On a sealed holdout of 300 replies in four languages, **170 of 180 urgent replies reached the urgent tier (94.4%)**, compared with 49 of 180 using rules alone ([evidence](docs/evidence/catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt)). The holdout's SHA-256 was committed before scoring, and the set was scored once. Results were consistent across languages: 41 of 45 in English and French, and 44 of 45 in Spanish and Mandarin. On a laptop, Granite took a median of 4.3 s per reply when warm.

## Run it

Cura needs Python 3.10 or later and runs without a GPU in offline mode.

```bash
git clone https://github.com/lazelee/cura-ai.git
cd cura-ai
pip install -r requirements.txt
```

To use IBM Granite, install Ollama from ollama.com/download and run:

```bash
ollama pull granite4.1:8b       # about 5.3 GB
cp .env.example .env            # set CURA_AI_MODE=ollama and OLLAMA_MODEL=granite4.1:8b
python -m cura.demo check       # confirms Granite answers in the expected format
```

> If you skip the Granite setup, set `CURA_AI_MODE=offline`. Cura then uses its rules and an offline stand-in for Granite.

### How to run the demo

1. **Start** the dashboard with `python -m cura.web` and open http://127.0.0.1:8000.
2. **Open** Demo tools and play the four stories. Lucía writes in Spanish about heavy bleeding and dizziness. Camille writes in French about a passive suicidal thought. Mei's Mandarin mood screen is positive, and Sarah, in English, is doing well.
3. **Review** the Queue. Lucía, Camille and Mei appear as red, and Sarah appears as green.
4. **Open** an item to see her words, the translation, the message Cura sent and the pre-call summary. Then record a call outcome and find it on the Completed page.

Lucía's and Camille's replies match no rule phrase, so only Granite can catch them. You can also play the stories in the terminal with `python -m cura.demo run`.

### How to run the tests

```bash
CURA_AI_MODE=offline python -m pytest -q
```

The suite has 2,488 tests and runs in a few minutes without a GPU. To reproduce the catch-rate figures, run `python scripts/catch_rate.py`. It scores every labelled reply through the real triage pipeline and saves a dated result in `docs/evidence/`.

## License

Copyright (c) 2026 Caleb Lee and Elyshia Binarto. All rights reserved. See [LICENSE](LICENSE).

The PHQ-4 and PHQ-9 wording is used as published by Drs. Robert L. Spitzer, Janet B.W. Williams, Kurt Kroenke and colleagues, with an educational grant from Pfizer Inc.; no permission is required to reproduce, translate, display or distribute it. The EPDS is © Royal College of Psychiatrists; Cura does not store it, and the nurse gives it by phone.
