# Cura

Multilingual postpartum check-ins for public health nurses, with replies read by IBM Granite running locally through Ollama.

After the public health nurse's first call, new mothers get short text check-ins in their own language until the baby turns one. They can answer with a number or in their own words, at any time. Code catches known danger signs and scores a short mood screen. IBM Granite reads every free-text reply, including reworded, mixed-language and Traditional Chinese messages, and can choose a stricter fixed safety message when rules miss something. Every mother lands in one ranked queue, so nurses call the ones who need them first.

> **Status: prototype on synthetic data.** All mothers and messages are fictional. Message translations are machine-drafted and nothing has been clinically reviewed yet.
>
> **Update in progress (Dec 2026).** The code on this branch still runs the first version: English, Punjabi, Mandarin and Arabic; the EPDS by text; an offline stand-in for the AI. It is being updated to the design described below: English, French, Spanish and Mandarin; the PHQ-4 mood screen; Granite through Ollama choosing safety messages; and the four new demo stories. Until that lands, `python -m cura.demo run` shows the old stories.

## Languages

English, French, Spanish and Mandarin Chinese:
- Mandarin and Spanish are Toronto's #1 and #4 non-official home languages (2021 census).
- English and French are Canada's official languages.
- All four are supported by Granite.
- The 9-8-8 crisis line answers texts in English and French.

Punjabi, Arabic, Cantonese and other languages are next steps.

## How it works

```
registry CSV ──► validated import ──► check-in plan (from discharge and birth dates)
                                          │
                                scheduler tick (quiet hours, reminders)
                                          │
                              text gateway (approved templates only)
                                          │  mother replies: a number, or her own words
                                          ▼
          ┌──────────────────────── triage (escalate only) ────────────────────────┐
          │ rules: danger-sign, baby-emergency and crisis phrases                  │
          │ mood screen scored by code (PHQ-4 + self-harm question)                │
          │ Granite (Ollama) reads free text side by side with the rules, and     │
          │   can choose a stricter fixed message; schema-checked, quoted evidence │
          │ final tier = highest of the above; nothing but a nurse can lower it    │
          └────────────────────────────────────────────────────────────────────────┘
                     │                                         │
     fixed safety reply in seconds                 ranked nurse queue
     (911 / 9-8-8 / 811 / "your nurse            (crisis first, then emergency;
      will call you")                              evidence + machine translation)
                                                            │
                                    pre-call summary ─► call ─► outcome ─► close
                                                            │
                                              append-only audit log
```

See [docs/pipeline.md](docs/pipeline.md) for both user journeys, the safety rules and the open questions.

## Mood screen

By text, mothers answer the **PHQ-4** (PHQ-2 for depression, GAD-2 for anxiety) plus **PHQ-9 item 9**, the self-harm question. That's 5 numbered questions, free to reproduce and translate.

| Answer pattern | Tier | What happens |
|---|---|---|
| Item 9 answered anything other than "not at all" | Red, crisis | The 9-8-8 message is sent at once |
| PHQ-2 or GAD-2 score of 3 or more | Red | The nurse gives the full EPDS by phone |
| PHQ-2 or GAD-2 score of exactly 2 | Yellow | |
| Lower scores | Not flagged | Tracked as a trend |

All thresholds are placeholders until a clinical reviewer signs them off.

*PHQ-4 and PHQ-9: developed by Drs. Robert L. Spitzer, Janet B.W. Williams, Kurt Kroenke and colleagues, with an educational grant from Pfizer Inc. No permission required to reproduce, translate, display or distribute.*

## Demo stories (fictional)

| Mother | Language | What happens |
|---|---|---|
| Lucía, day 3 | Spanish | She writes that her bleeding has got much heavier since yesterday, in words no rule matches. Granite flags a danger sign, and she gets the emergency message within seconds. |
| Camille, month 3 | French | Her mood screen is fine, but she writes "Parfois je me dis que mon bébé serait mieux sans moi" ("Sometimes I think my baby would be better off without me"). Granite recognises passive suicidal thoughts, and she gets the 9-8-8 message in French. |
| Mei, week 2 | Mandarin | Her mood screen is positive, and she writes in mixed Traditional Chinese and English that she can't stop crying. She turns red, and the queue shows Granite's translation. |
| Sarah, week 4 | English | All well. She is thanked and not queued. |

The Lucía and Camille stories can only be caught by the AI: tests make sure no rule matches them.

## Run it

```bash
python -m pip install -r requirements.txt
python -m pytest -q            # unit and end-to-end tests
python -m cura.demo run        # import the fictional mothers, play the demo stories, show the nurse queue
python scripts/catch_rate.py   # catch rate on the labelled test set, by language
```

More demo commands: `python -m cura.demo queue | inbox <id> | reply <id> "text" | advance 24 | summary <id> | audit <id>`.

## Run with Granite locally

1. Install Ollama from ollama.com/download and open it.
2. Download the model: `ollama pull granite4.1:8b`. On lower-memory laptops, use `ibm/granite4:3b`.
3. Copy `.env.example` to `.env` and set `CURA_AI_MODE=ollama` and `OLLAMA_MODEL=granite4.1:8b`.
4. Run `python -m cura.demo check` to confirm Ollama is reachable, the model is downloaded and its output passes the schema.

In the demo, Granite runs locally, so no message data leaves the machine. A pilot would run the same open-source model on a server in Canada. Without Ollama, the pipeline runs in `offline` mode with a clearly labelled stand-in, so tests work. **The stand-in is not the product.**

## Safety design

- **The AI never writes to mothers.** Every outbound message is an approved template, and the strictest applicable one wins.
- **Rules are the floor.** Granite can raise a tier or choose a stricter fixed message, but never lower either. Only a nurse can lower a tier, with a logged reason.
- **Numbered answers are parsed by code**, including other scripts' digits. They never reach the AI.
- **Unclear means a nurse reads it.** Invalid model output, low confidence or an unreachable model all mean at least yellow.
- **Evidence is checked.** Model evidence must be words that are actually in her reply.
- **Truthful crisis wording.** 9-8-8 texting is offered only in English and French. Spanish and Mandarin speakers are told to call 911 and say their language if in danger, or to call 9-8-8 and ask for an interpreter, or 811.
- **Neutral mode.** Mothers whose phone isn't safe for health texts still get every safety message, in neutral wording.
- **STOP** works in all four languages.

## Privacy

- **Minimal data.** It collects only what check-ins need: first name, phone, language, discharge and birth dates, consent and safe-to-text. No health card, address or diagnoses.
- **Content stays in the database.** Message bodies live only there. The audit log and errors hold references, never content or phone numbers.
- **The audit log is append-only.** Database triggers refuse updates and deletes.

## Project layout

```
cura/
  registry.py      import and validate the health unit's registry
  schedule.py      check-in plans, quiet hours, reminders, the scheduler tick
  gateway.py       simulated text gateway (swap for a Canadian SMS provider in a pilot)
  conversation.py  what happens when a mother texts us
  triage/          rules, mood-screen scoring, the Granite classifier, the escalate-only pipeline
  queue.py         the nurse queue and nurse actions
  summary.py       pre-call summary (facts from the database; Granite writes the narrative)
  audit.py         append-only audit trail
  schema.sql       data model (SQLite now, PostgreSQL-ready)
data/              templates, phrase rules, synthetic registry, labelled test set
scripts/           synthetic data generator, catch-rate report
tests/             unit and end-to-end tests
```

## License

Copyright (c) 2026 Caleb Lee and Elyshia Binarto. All rights reserved. See [LICENSE](LICENSE).
