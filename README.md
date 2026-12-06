# Cura

Multilingual postpartum check-ins for public health nurses. Uses IBM Granite, run locally with Ollama.

After the public health nurse's first call, new mothers get short text check-ins in their own language until the baby turns one. They can answer with a number or in their own words, at any time. Code catches known danger signs and scores a short mood screen. IBM Granite reads every free-text reply, including reworded, mixed-language and Traditional Chinese messages, and can choose a stricter fixed safety message when rules miss something. Every mother lands in one ranked queue, so nurses call the ones who need them first.

> **Status: prototype on synthetic data.** All mothers and messages are fictional. Message translations are machine-drafted and nothing has been clinically reviewed yet.

## Languages

English, French, Spanish and Mandarin Chinese:
- Mandarin and Spanish are Toronto's #1 and #4 non-official home languages (2021 census).
- English and French are Canada's official languages.
- All four are supported by Granite.
- The 9-8-8 crisis line answers texts in English and French.

Punjabi, Arabic, Cantonese and other languages are next steps. The existing Punjabi and Arabic phrase lists are kept, because the rules read every list at once and catch mixed-language texts.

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
     fixed safety reply (rules: at once)           ranked nurse queue
     (911 / 9-8-8 / 811 / "your nurse            (crisis first, then emergency;
      will call you")                              evidence + machine translation)
                                                            │
                                    pre-call summary ─► call ─► outcome ─► close
                                                            │
                                              append-only audit log
```

See [docs/pipeline.md](docs/pipeline.md) for both user journeys, the safety rules and the open questions.

## Mood screen

By text, mothers answer the **PHQ-4** (GAD-2 for anxiety: GAD-7 items 1 and 2; PHQ-2 for depression: PHQ-9 items 1 and 2) plus **PHQ-9 item 9**, the self-harm question. That's 5 numbered questions, scored by code, never by the AI. Answers in words ("not at all", "a veces") are accepted too.

| Answer pattern | Tier | What happens |
|---|---|---|
| Item 9 answered anything other than "not at all" | Red, crisis | The 9-8-8 message is sent at once |
| PHQ-2 or GAD-2 score of 3 or more | Red | The nurse gives the full EPDS by phone |
| PHQ-2 or GAD-2 score of exactly 2 | Yellow | |
| Lower scores | Not flagged | Tracked as a trend |

All thresholds are placeholders until a clinical reviewer signs them off. The EPDS is not sent by text: the nurse gives it by phone and records only the total and whether question 10 was positive (`queue.record_epds_result`).

The wording in all four languages is copied verbatim from the official PHQ-9 and GAD-7 forms and their official translations (`data/screens/phq4_item9.json`, with the source of each language); validated wording is never machine-translated. The two forms differ, even in English, so each keeps its own stem and answer labels: the two anxiety questions use the GAD-7 ones, the other three the PHQ-9 ones. The file is built from `data/screens/phq_official_wording.json` with `python scripts/build_phq_wording.py data/screens/phq_official_wording.json`, which refuses to write anything while a value is empty or still marked `[CHECK]`. A language without official wording would show a marked placeholder, and `python -m cura.demo run` would print a warning.

*PHQ-9 and GAD-7 (the source of the PHQ-4 items): developed by Drs. Robert L. Spitzer, Janet B.W. Williams, Kurt Kroenke and colleagues, with an educational grant from Pfizer Inc. No permission required to reproduce, translate, display or distribute.*

## Demo stories (fictional)

| Mother | Language | What happens |
|---|---|---|
| Lucía, day 3 | Spanish | She writes that her bleeding has got much heavier since yesterday, in words no rule matches. Granite flags a danger sign, and she gets the emergency message once Granite has read it (about 4–5 s with the model warm; see Timing below). |
| Camille, month 3 | French | Her mood screen is fine, but she writes "Parfois je me dis que mon bébé serait mieux sans moi" ("Sometimes I think my baby would be better off without me"). Granite recognises passive suicidal thoughts, and she gets the 9-8-8 message in French. |
| Mei, week 2 | Mandarin | Her mood screen is positive (GAD-2 = 4, PHQ-2 = 6), and she writes in mixed Traditional Chinese and English: "我一直哭, can't sleep, 吃不下東西". She turns red, is told her nurse will call, and the queue shows Granite's translation. |
| Sarah, week 4 | English | No danger signs, every mood answer "not at all", "All good, baby is feeding well". She is thanked and not queued. |

The Lucía and Camille stories can only be caught by the AI: tests make sure no rule matches them. With Granite, the queue is Camille (crisis), Lucía (emergency), then Mei. Without it (offline mode), Mei is still red but Lucía and Camille are only yellow, for a nurse to read: the stand-in is never tuned to catch them.

## Results (synthetic test sets)

**How the rows were written.** Every test reply is synthetic. Elyshia's dev set has 347 rows: 250 drafted with AI and not checked, 94 drafted with AI and checked by a native speaker (all English), and 3 written by a native speaker. Our own 103 rows (26 enrolment-language seed rows written alongside the phrase lists, 44 audit probes, and 33 Punjabi, Arabic and Urdu rows) are not evidence. No label has been clinically validated. Label changes are logged in [docs/evidence/label_changes.md](docs/evidence/label_changes.md).

**Sealed holdout:** pending. Elyshia's holdout set is scored once, totals only, by language, with the code frozen at the `round4-holdout` tag.

**Dev set, after tuning (tuned numbers: the round-4 changes were made while looking at these rows).** Rules + Granite (granite4.1:8b), English, French, Spanish and Chinese rows, Dec 6, 2026 ([evidence](docs/evidence/catch_rate_2026-12-06_granite4.1-8b_round4.txt)):

| Language | Rows | Red replies reaching red | Right message | Rules alone: red reaching red |
|---|---|---|---|---|
| English | 127 | 75 / 77 | 100 / 127 | 32 / 77 |
| French | 92 | 51 / 56 | 62 / 92 | 16 / 56 |
| Spanish | 95 | 52 / 56 | 69 / 95 | 19 / 56 |
| Chinese | 103 | 61 / 65 | 84 / 103 | 24 / 65 |
| All four | 417 | 239 / 254 | 315 / 417 | 91 / 254 |

15 red replies still don't reach red, and 28 rows are over-triaged.

**Round-3 baseline** on Elyshia's set (before tuning, first time it was run): 152 / 211 red replies reached red and 233 / 347 got the right message. After round 4 (tuned): 196 / 211 and 253 / 347. The effect of each round-4 change is in [docs/evidence/rescore_effects_round4.md](docs/evidence/rescore_effects_round4.md).

## Run it

```bash
python -m pip install -r requirements.txt
python -m pytest -q            # unit and end-to-end tests
python -m cura.demo run        # import the fictional mothers, play the demo stories, show the nurse queue
python scripts/catch_rate.py   # rules alone vs rules + model, by language, by who wrote the rows and how
```

More demo commands: `python -m cura.demo queue | inbox <id> | reply <id> "text" | advance 24 | summary <id> | audit <id> | unmatched | text-from <phone> "text"`.

The catch-rate report runs each labelled reply through the real triage pipeline and scores both the tier and the fixed message she would receive. In offline mode its model column is labelled "rules + offline stand-in (not AI)". The seed rows were written alongside the phrase lists, so their score is not evidence; an independently written set is the real test. It reads `data/testset/replies_labelled.csv` and every `replies_labelled_*.csv` beside it (the independent set arrives as `replies_labelled_elyshia.csv`). The headline "All" row counts English, French, Spanish and Chinese only; Punjabi, Arabic and Urdu rows test the phrase lists and are counted apart. Each run saves its output, dated, in `docs/evidence/`, next to the saved `check` and `run` outputs.

## Run with Granite locally

1. Install Ollama from ollama.com/download and open it.
2. Download the model: `ollama pull granite4.1:8b`. On lower-memory laptops, `ibm/granite4:3b` may work, but it is untested: run `python -m cura.demo check` and the catch-rate report with it before relying on it.
3. Copy `.env.example` to `.env` and set `CURA_AI_MODE=ollama` and `OLLAMA_MODEL=granite4.1:8b`.
4. Run `python -m cura.demo check` to confirm Ollama is reachable, the model is downloaded and its output passes the schema.

Timing: rule-caught messages get their safety reply immediately, before Granite runs, in its neutral wording (every 911 and 9-8-8 instruction, without "nurse" or "baby", in case Granite then finds abuse); Granite reads free text in a measured 4.3 s (median of 10 warm `python -m cura.demo check` calls on our laptop, Dec 6, 2026; range 4.3–8.0 s), and a stricter message it chooses follows then. A cold start takes longer (16.9 s for the first call). Granite is kept loaded for 30 minutes between replies, so a pause in the demo doesn't bring a slow cold start.

In the demo, Granite runs locally, so no message data leaves the machine. A pilot would run the same open-source model on the health unit's own servers or in Canadian cloud. Without Ollama, the pipeline runs in `offline` mode with a clearly labelled stand-in, so tests work. **The stand-in is not the product.**

## Safety design

- **The AI never writes to mothers.** Every outbound message is an approved template, and the strictest applicable one wins.
- **Rules are the floor.** Granite can raise a tier or choose a stricter fixed message, but never lower either. Only a nurse can lower a tier, with a logged reason.
- **Numbered answers are parsed by code**, including other scripts' digits, circled digits and everyday formats such as "1!", "(1)" or "1和2". The AI never scores them. A reply the code can't read as a number is treated as her own words: rules and Granite read it, and the question is asked again.
- **Unclear means a nurse reads it.** Invalid model output, low confidence or an unreachable model all mean at least yellow.
- **Evidence is checked.** Model evidence must be words that are actually in her reply.
- **Truthful crisis wording.** 9-8-8 texting is offered only in English and French. Spanish and Mandarin speakers are told to call 911 and say their language if in danger, or to call 9-8-8 and ask for an interpreter, or 811.
- **Neutral mode.** Mothers whose phone isn't safe for health texts still get every safety message, in neutral wording: every 911, 9-8-8 and 811 instruction and the interpreter line, without "nurse" or "baby". A reply that suggests abuse at home (a phrase, or a confident Granite finding that quotes her) switches her to neutral mode from then on; only a nurse switches her back, with a reason. When a rule-caught message got the neutral wording and no abuse was found, she is then told "Thank you for telling us. Your nurse will contact you."
- **STOP** works in all four languages, with or without punctuation, emoji or a courtesy word ("Stop?", "STOP 🙏", "STOP please", "Stop, gracias", "退订，谢谢"), and so do END, CANCEL, QUIT, UNSUBSCRIBE, ARRÊTEZ and 退订短信. "Please stop texting me" inside a sentence gets "reply STOP to stop", but only after triage finds no safety concern (green, or yellow with nothing more than "read her message"). If she also mentions a worry ("please stop texting me, I feel hopeless"), she is told her nurse will read her message, and the check-in in progress ends, so no reminder follows.
- **No message is lost.** A reply stored but not yet triaged is picked up by the scheduler; one that still can't be read automatically opens a yellow item for a nurse to read. Texts from unknown numbers are read by rules only: emergencies and crises always get the neutral safety message, anything else gets one short reply a day that names no program, and nothing goes to the queue. A green message sent outside a check-in opens a green FYI item, so "your nurse will read your message" is true.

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
