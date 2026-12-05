# Cura

AI-triaged multilingual postpartum check-ins for public health nurses. Built with IBM Bob and IBM Granite.

After the public health nurse's first call, new mothers get short text check-ins in their own language
until the baby turns one. They can answer with a number or in their own words, any time. Code scores the
depression screen and catches danger signs. IBM Granite reads free-text replies in any language. Every
mother lands in one ranked queue, so nurses call the ones who need them first.

> **Status: prototype on synthetic data.** All 40 mothers are fictional. Message translations are
> machine-drafted and nothing has been clinically reviewed yet. The EPDS wording is licensed and is
> **not** in this repo (see [EPDS wording](#epds-wording)).

## Quick start

```bash
python -m pip install -r requirements.txt
python -m cura.demo run        # import 40 mothers, play the four demo stories, show the nurse queue
python -m pytest -q            # 160+ tests, including the four demo stories end to end
python scripts/catch_rate.py   # catch rate on the labelled test set, by language
```

More demo commands: `python -m cura.demo queue | inbox M011 | reply M011 "text" | advance 24 | summary M011 | audit M011`.

## The pipeline

```
registry CSV ──► validated import ──► check-in plan (from discharge date)
                                          │
                                scheduler tick (quiet hours, reminders)
                                          │
                              text gateway (approved templates only)
                                          │  mother replies: a number, or her own words
                                          ▼
          ┌──────────────────────── triage (escalate only) ────────────────────────┐
          │ 1 rules: danger-sign and crisis phrases in en / pa / zh / ar           │
          │ 2 EPDS scored by code; question 10 other than "never" is always red    │
          │ 3 Granite Guardian screens free text (flagged → yellow, nurse reads)   │
          │ 4 Granite classifier → schema-checked JSON (bad or unsure → yellow)    │
          │ final tier = highest of the above; nothing can lower it but a nurse    │
          └────────────────────────────────────────────────────────────────────────┘
                     │                                         │
     fixed safety reply in seconds                 ranked nurse queue
     (emergency / 9-8-8 / "your nurse            (red → yellow; crisis first;
      will call you")                              evidence + translation)
                                                            │
                                    pre-call summary ─► call ─► outcome ─► close
                                                            │
                                              append-only audit log
```

See [docs/pipeline.md](docs/pipeline.md) for both user journeys, the safety rules and the open questions.

## Demo stories (fictional)

| Mother | Language | What happens |
|---|---|---|
| Harpreet (M011), week 2 | Punjabi | High EPDS, then "I can't stop crying and I'm not eating" → red, "your nurse will call you" |
| Mariam (M031), day 3 | Arabic | "The pad fills with blood every hour" → red, emergency message within seconds |
| Jing (M021), week 4 | Mandarin | All answers fine, "all good, baby is well too" → green, thanked, not queued |
| Sarah (M001), month 3 | English | EPDS question 10 "sometimes" → red, 9-8-8 message at once, top of the queue |

## Safety design

- **The AI never writes to mothers.** Every outbound message is an approved template.
- **Rules run before AI**, in every pilot language at once (mothers mix languages).
- **Numbered answers are parsed by code**, including Arabic and Gurmukhi digits. They never reach the AI.
- **Escalate only.** The final tier is the highest of rules, EPDS and model. Only a nurse can lower it, with a logged reason.
- **Unclear means a nurse reads it.** Guardian flags, invalid model output and low confidence all become at least yellow.
- **Evidence is checked.** Model "evidence" must be words that are actually in her reply.
- **Negated danger signs** ("no fever") go to a nurse as yellow rather than being ignored. Crisis language is never downgraded.
- **Safety at home** goes red with a neutral reply, so nothing alarming shows on a shared phone.
- **Silence** gets one reminder, then a nurse call (yellow, or red if her last reply was concerning).
- **STOP** works in all four languages and ends everything at once.

## Privacy

- Collects only what check-ins need: first name, phone, language, discharge and birth dates, consent, safe-to-text.
  No health card, address or diagnoses.
- Message bodies live only in the database. The audit log and errors hold references, never content or phone numbers
  (enforced in code and tested).
- The audit log is append-only (database triggers refuse updates and deletes).
- For the pilot: IBM Cloud and watsonx.ai in Toronto, encrypted with customer-held keys, backups in Montreal.
  The health unit is the custodian under PHIPA; we act as its agent.

## Using IBM Granite on watsonx.ai

Copy `.env.example` to `.env`, set `CURA_AI_MODE=watsonx` and add your watsonx.ai API key and project ID.
Use the Toronto region (`https://ca-tor.ml.cloud.ibm.com`). Without credentials the pipeline runs in
`offline` mode with a clearly labelled stand-in so tests and dry runs work; the stand-in is not the product.

## EPDS wording

The Edinburgh Postnatal Depression Scale and its translations are copyright the Royal College of Psychiatrists
(Cox, Holden and Sagovsky, 1987). Copy `data/epds/epds_items.example.json` to `data/epds/epds_items.local.json`
(git-ignored) and paste the licensed wording and validated translations there. Keep options in the original order.

## Project layout

```
cura/
  registry.py      import and validate the health unit's registry
  schedule.py      check-in plans, quiet hours, reminders, the scheduler tick
  gateway.py       simulated text gateway (swap for a Canadian SMS provider in the pilot)
  conversation.py  what happens when a mother texts us
  triage/          rules, EPDS scorer, Guardian + Granite, the escalate-only pipeline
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
