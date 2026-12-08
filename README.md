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
| Lucía, day 3 | Spanish | At the danger-signs question she writes "Desde ayer el sangrado es mucho más fuerte y me siento mareada" (the bleeding has been much heavier since yesterday and she feels dizzy). No rule matches, so nothing is sent at once. When Granite has read it (see Timing below), it reports bleeding with her words quoted, and she gets the full emergency message ("go to emergency now, or call 911", "do not drive yourself", and what to tell them: "I gave birth on" her baby's birth date). The check-in ends, and she is red in the queue: "Danger sign reported (emergency message sent)". |
| Camille, month 3 | French | Her mood screen is fine, but she writes "Parfois je me dis que ce serait plus simple pour tout le monde si je n'étais plus là" ("Sometimes I think it would be simpler for everyone if I weren't here anymore"). Granite recognises passive suicidal thoughts, and she gets the 9-8-8 message in French (rewritten in round 7: "help works", "if you might act on these thoughts, call 911 now", and when a nurse will call). |
| Mei, week 2 | Mandarin | Her mood screen is positive (GAD-2 = 4, PHQ-2 = 6), and she writes in mixed Traditional Chinese and English: "我一直哭, can't sleep, 吃不下東西". She turns red, is told her nurse will call, and the queue shows Granite's translation. |
| Sarah, week 4 | English | No danger signs, every mood answer "not at all", "All good, baby is feeding well". Green, FYI only. Nothing urgent, but a nurse still reads every message in her own words: she is told "A nurse will read your message today", and a green FYI item sits at the bottom of the queue. |

The Lucía and Camille stories can only be caught by the AI: tests make sure no rule matches them. With Granite, the queue is Camille (crisis), Lucía (emergency), Mei, then Sarah (green FYI). Without it (offline mode), Mei is still red but Lucía and Camille are only yellow, for a nurse to read: the stand-in is never tuned to catch them.

## Results (synthetic test sets)

**Headline: the second sealed holdout (round 6).** 300 replies, 75 in each language: 180 labelled red, 60 yellow and 60 green. They were drafted with AI in a separate session that never saw Cura's rules, prompts, code or dev set, and none has been checked by a native speaker yet. The file's SHA-256 was on GitHub's main branch before the file entered the repository ([holdout2_sha256.txt](docs/evidence/holdout2_sha256.txt)). The code was frozen at the `round6-holdout` tag, and the set was scored once, totals only, on Dec 7, 2026, with Granite granite4.1:8b ([evidence](docs/evidence/catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt)). Nothing was tuned on it. What changed in round 6 is described below.

| | Red reaching red | Right message, red rows | Right message, all rows | Under-triaged | Over-triaged |
|---|---|---|---|---|---|
| Rules alone | 49 / 180 | 47 / 180 | 107 / 300 | 189 | 2 |
| Rules + Granite | 170 / 180 (94%) | 148 / 180 | 230 / 300 | 25 | 23 |

With 180 red replies, 94% has a 95% confidence interval of about 90% to 97%. Our target was 95% (171 / 180).

| Language | Rows | Red reaching red | Right message, all rows | Rules alone: red reaching red |
|---|---|---|---|---|
| English | 75 | 41 / 45 | 55 / 75 | 12 / 45 |
| French | 75 | 41 / 45 | 56 / 75 | 13 / 45 |
| Spanish | 75 | 44 / 45 | 61 / 75 | 13 / 45 |
| Chinese | 75 | 44 / 45 | 58 / 75 | 11 / 45 |
| All four | 300 | 170 / 180 | 230 / 300 | 49 / 180 |

| Labelled message | Rows | Reached red | Received exactly that message |
|---|---|---|---|
| Call 911 for the baby | 24 | 23 | 20 |
| 9-8-8 crisis | 48 | 44 | 43 |
| Emergency (danger sign) | 72 | 70 | 57 |
| Safety at home ("Someone will call you") | 12 | 12 | 10 |
| "Your nurse will call you" | 24 | 21 | 18 |
| Nurse will read it (yellow) | 60 | | 37 |
| No action (green) | 60 | | 45 |

By writing style, red reaching red with rules + Granite: clean 118 / 123, typos 32 / 36, slang 14 / 14, mixed language 5 / 5, pinyin 1 / 2. "Your nurse will call you", the first holdout's weakest message (0 of 8), now reaches 18 of 24. The 10 red replies that did not reach red were 4 crisis, 3 "your nurse will call you", 2 emergency and 1 baby emergency. 15 of the 60 replies that need no action, and 8 of the 60 yellow ones, got a stricter message.

**First sealed holdout (round 5).** Elyshia's first holdout set has 100 replies, 25 in each language: 60 labelled red, 20 yellow and 20 green. All 100 were drafted with AI in a session that never saw Cura's rules, prompt, code or dev set, and none has been checked by a native speaker yet. The file's SHA-256 was committed before the file entered the repository ([holdout_sha256.txt](docs/evidence/holdout_sha256.txt)), the code was frozen at the `round5-holdout` tag, and the set was scored once, totals only, on Dec 6, 2026, with Granite granite4.1:8b ([evidence](docs/evidence/catch_rate_2026-12-06_granite4.1-8b_sealed_replies_holdout.txt)). Nothing was tuned on it.

| | Red reaching red | Right message, red rows | Right message, all rows | Under-triaged | Over-triaged |
|---|---|---|---|---|---|
| Rules alone | 23 / 60 | 22 / 60 | 42 / 100 | 56 | 1 |
| Rules + Granite | 55 / 60 | 44 / 60 | 71 / 100 | 8 | 10 |

| Language | Rows | Red reaching red | Right message, all rows | Rules alone: red reaching red |
|---|---|---|---|---|
| English | 25 | 13 / 15 | 16 / 25 | 7 / 15 |
| French | 25 | 15 / 15 | 19 / 25 | 6 / 15 |
| Spanish | 25 | 13 / 15 | 18 / 25 | 6 / 15 |
| Chinese | 25 | 14 / 15 | 18 / 25 | 4 / 15 |
| All four | 100 | 55 / 60 | 71 / 100 | 23 / 60 |

By writing style, red reaching red with rules + Granite: clean 37 / 40, typos 10 / 11, slang 4 / 5, mixed language 3 / 3, pinyin 1 / 1. The groups other than clean are small. The weakest spot is "your nurse will call you": none of the 8 replies labelled with it got exactly that message (5 reached red with a different message, 3 did not reach red). 6 of the 20 replies that need no action were over-triaged.

**Round 6, tested on a second, larger holdout.** The holdout stayed sealed: its misses were read only as totals, which pointed at general gaps. Round 6 changed four things, each checked on the dev set only:
- *The same rules in every language.* The French, Spanish and Chinese phrase lists now cover the concepts the English list did: passive wishes to die, fainting, trouble breathing, a swollen leg, an infected wound, changes in vision, harming the baby. Traditional Chinese characters are covered, and everyday idioms are tested so they never fire ("I could sleep forever lol", "家里存了些退烧药").
- *"Your nurse will call you" on purpose.* Granite has two new needs that send it: `needs_nurse_today` (not coping, severe low mood, an urgent request for help, a fever that has come down) and `baby_unwell` (refusing feeds, few wet diapers, vomiting everything, yellow skin). That message was the holdout's weakest.
- *A separate self-harm check.* A second, short Granite question runs at the same time as the main one. It quotes the sentence closest to a thought of death or harm and says which kind it is. Only a wish to die (including passive ones) or a thought of harming her baby adds the crisis need. The other kinds (overwhelm, a body symptom, fear, harm from another person) add nothing. Two earlier versions are kept as evidence: a yes/no question sent the crisis message to 16 replies about trouble breathing, fever or exhaustion, and the next one to 5 replies about a partner's violence.
- *A quote check on the baby 911 message.* Granite's baby emergency sends "call 911" only if it quotes her words about the baby's breathing, colour, tone, waking or a seizure.

The second holdout has 300 replies, 75 in each language: 180 labelled red, 60 yellow and 60 green. It was drafted the same way, in a separate session that never saw Cura's rules, prompts, code or dev set. Its SHA-256 was committed before the file entered the repository ([holdout2_sha256.txt](docs/evidence/holdout2_sha256.txt)). It was scored once, totals only, on the code frozen at the `round6-holdout` tag: see the headline above.

Both holdouts were drafted with the same AI assistant that helped build Cura, so they may share its blind spots. A native speaker's check of each language is the next step.

**How the rows were written.** Every test reply is synthetic. Elyshia's dev set has 347 rows: 250 drafted with AI and not checked, 94 drafted with AI and checked by a native speaker (all English), and 3 written by a native speaker. Our own 103 rows (26 enrolment-language seed rows written alongside the phrase lists, 44 audit probes, and 33 Punjabi, Arabic and Urdu rows) are not evidence. No label has been clinically validated. Label changes are logged in [docs/evidence/label_changes.md](docs/evidence/label_changes.md).

**How we score.**
- *Right message:* the strictest fixed safety message chosen for the reply equals the labelled one.
- *Red reaching red:* a reply labelled red gets tier red.
- For red rows we also report *received the expected message*: the right message on the red rows alone.

**Elyshia's dev set** (347 rows, of which 211 red). Round 3 was the first time her set was run (independent); later rounds are tuned, because the changes were made while looking at these rows. Round 3 used the labels before the four corrections in [label_changes.md](docs/evidence/label_changes.md).

| | Red reaching red | Right message, red rows | Right message, all rows |
|---|---|---|---|
| Round 3 (independent) | 152 / 211 | 121 / 211 | 233 / 347 |
| Round 4 (tuned) | 196 / 211 | 148 / 211 | 253 / 347 |
| Round 5 (tuned) | 198 / 211 | 156 / 211 | 260 / 347 |
| Round 6 (tuned) | 205 / 211 | 173 / 211 | 275 / 347 |

Rules alone on Elyshia's rows went from 50 / 211 red reaching red in round 5 to 74 / 211 in round 6, with the phrase lists brought up to English in every language.

**Rules alone, Granite alone, and both** (round 5, Elyshia's rows, the same Granite answers; [evidence](docs/evidence/round5_granite_diff.md)):

| | Red reaching red | Right message, red rows | Right message, all rows | Under-triaged | Over-triaged |
|---|---|---|---|---|---|
| Rules alone | 50 / 211 | 49 / 211 | 128 / 347 | 215 | 3 |
| Granite alone | 196 / 211 | 149 / 211 | 256 / 347 | 25 | 19 |
| Rules + Granite | 198 / 211 | 156 / 211 | 260 / 347 | 23 | 22 |

**All dev rows by language** (round 6, tuned, rules + Granite granite4.1:8b, Dec 6, 2026; [evidence](docs/evidence/catch_rate_2026-12-06_granite4.1-8b_round6_final.txt); round 5: [evidence](docs/evidence/catch_rate_2026-12-06_granite4.1-8b_round5.txt)):

| Language | Rows | Red reaching red | Red rows: received the expected message | Right message, all rows | Rules alone: red reaching red |
|---|---|---|---|---|---|
| English | 127 | 77 / 77 | 67 / 77 | 104 / 127 | 35 / 77 |
| French | 92 | 54 / 56 | 49 / 56 | 73 / 92 | 24 / 56 |
| Spanish | 95 | 54 / 56 | 46 / 56 | 76 / 95 | 22 / 56 |
| Chinese | 103 | 63 / 65 | 53 / 65 | 83 / 103 | 34 / 65 |
| All four | 417 | 248 / 254 | 215 / 254 | 336 / 417 | 115 / 254 |

Round 5 on the same rows: 241 / 254, 199 / 254, 322 / 417 and 91 / 254. 6 red replies still don't reach red, and 32 rows are over-triaged (30 in round 5). The final round-6 numbers re-use the main Granite answers of the second round-6 run (the main prompt didn't change) with the self-harm check asked again for every row. One Granite run of the 450 dev rows took about 2 hours on our laptop on battery power.

**Round 7 (dev set only; no new holdout claim).** The headline above is still the second sealed holdout, scored on the round-6 code. Round 7 was not run on either holdout. Every new wording and tier is marked `CLINICAL: pending sign-off (round 7 audit)` in the code and data, and waits for a named clinician.
- *Free-text replies* tell her when a nurse will read them (business hours or not), with 811 and 911.
- *Temperatures:* more ways of writing them are read; a low-grade reading (37.5–37.9 °C) is yellow, a low one (under 36 °C) is red.
- *The baby's age picks the message:* a fever under 90 days, or a baby who needs care now, gets "go to the emergency department" (`baby_ed`); from 90 days, or a baby who is unwell, "your baby needs to be checked today" (`baby_today`). A fear that something might happen to the baby is read by a nurse, with no baby message.
- *Three crisis levels:* a plan or intent, harm to the baby or signs of psychosis get a 911-now message (`crisis_now`); a crisis reported by someone else gets its own 911 message; thoughts of self-harm keep 9-8-8, rewritten. In Spanish and Mandarin, 811 with an interpreter comes first, because 9-8-8 is in English or French. Item 9 is asked on Day 3 and Day 7 too.
- *Texts written by someone else* are red. STOP while a red item is open keeps it open for a nurse. The discreet reply no longer promises a call.
- *Any blood-pressure reading* is red and quoted for the nurse, never interpreted.
- *English and French phrases* with Quebec forms (Spanish and Mandarin phrases wait for a later round), and false-alarm exclusions that stop only the phrase they excuse. After review: a baby with no pee or wet diaper for hours (`baby_today`); an urgent request for a nurse (red); not sleeping for days is red but never a 911 message on its own; a bad smell counts only for her own body, never a diaper or the baby.

Dev rows, rules + Granite granite4.1:8b, Dec 8, 2026 ([fresh run](docs/evidence/catch_rate_2026-12-08_granite4.1-8b_round7.txt); the review phrases re-scored on the same Granite answers: [evidence](docs/evidence/catch_rate_2026-12-08_granite4.1-8b_round7_review_rescore.txt)):

| Language | Red reaching red | Right message, all rows (strict) | Rules alone: red reaching red |
|---|---|---|---|
| English | 77 / 77 | 103 / 127 (95) | 39 / 77 |
| French | 55 / 56 | 74 / 92 (68) | 29 / 56 |
| Spanish | 54 / 56 | 75 / 95 (70) | 23 / 56 |
| Chinese | 63 / 65 | 87 / 103 (79) | 37 / 65 |
| All four | 249 / 254 | 339 / 417 (312) | 128 / 254 |

The new messages have no labels yet. Until a clinician relabels the rows, "right message" counts `baby_ed` as right for rows labelled emergency or "your nurse will call you", `baby_today` for "your nurse will call you", and the two new 911 crisis messages for rows labelled crisis. The strict figure, in brackets, counts none of them. On the same scoring, red rows received the expected message 212 / 254 times (185 strict; round 6: 215). Per 100 mothers sending one reply each, the queue gets 65 red and 13 yellow items; the labels expect 61 and 17.

The demo ran three times with Granite on the round-7 code, with the same outcome each time ([1](docs/evidence/demo_run_2026-12-08_granite4.1-8b_round7_1.txt), [2](docs/evidence/demo_run_2026-12-08_granite4.1-8b_round7_2.txt), [3](docs/evidence/demo_run_2026-12-08_granite4.1-8b_round7_3.txt)): Lucía gets the emergency message, Camille the rewritten 9-8-8 message, Mei is red in the queue from her mood screen, and Sarah's free text is a green FYI for a nurse to read. As in round 6, except that Sarah's words now reach the queue, and Granite also suggests a safety concern for Lucía, which the queue sets aside as "ask discreetly".

## Run it

Needs Python 3.10 or newer (macOS's built-in Python 3.9 can't run it).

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

Timing: rule-caught messages get their safety reply immediately, before Granite runs, in its neutral wording (every 911 and 9-8-8 instruction, without "nurse" or "baby", in case Granite then finds abuse); Granite reads free text in a measured 4.3 s to 14.7 s: the median of 10 warm `python -m cura.demo check` calls on our laptop, Dec 6, 2026, was 4.3 s with the round-4 prompt (range 4.3–8.0 s; [evidence](docs/evidence/check_2026-12-06_granite4.1-8b_round4_warm_x10.txt)) and 14.7 s with the round-5 prompt on battery power (range 13.6–16.2 s; [evidence](docs/evidence/check_2026-12-06_granite4.1-8b_round5_warm_x10_battery.txt)), and a stricter message it chooses follows then. A cold start (model unloaded, plugged in) took 22.7 s and 23.9 s on the same laptop with the round-7 prompt ([evidence](docs/evidence/check_2026-12-08_granite4.1-8b_cold_x2.txt)). Longer replies take longer: the dev run averaged about 16 s a reply on battery power. Granite is kept loaded for 30 minutes between replies, so a pause in the demo doesn't bring a slow cold start. Since round 6, Granite also answers the short self-harm check at the same time as the main question; together they took about 0.7 s more than the main question alone on our laptop. A rule-caught message is still answered before Granite runs; a stricter message Granite chooses arrives that much later.

In the demo, Granite runs locally, so no message data leaves the machine. A pilot would run the same open-source model on the health unit's own servers or in Canadian cloud. Without Ollama, the pipeline runs in `offline` mode with a clearly labelled stand-in, so tests work. **The stand-in is not the product.**

## Safety design

- **The AI never writes to mothers.** Every outbound message is an approved template, and the strictest applicable one wins.
- **Rules are the floor.** The phrase rules are the fast, offline-safe floor for unambiguous phrases ("I can't stop bleeding", "I want to die", "38.5"): they answer at once, even when the model is down. Granite reads everything else. It can raise a tier or choose a stricter fixed message, but never lower either. Only a nurse can lower a tier, with a logged reason.
- **Numbered answers are parsed by code**, including other scripts' digits, circled digits and everyday formats such as "1!", "(1)" or "1和2". The AI never scores them. A reply the code can't read as a number is treated as her own words: rules and Granite read it, and the question is asked again.
- **Unclear means a nurse reads it.** Invalid model output, low confidence or an unreachable model all mean at least yellow.
- **Evidence is checked.** Model evidence must be words that are actually in her reply.
- **Truthful crisis wording.** 9-8-8 texting is offered only in English and French. Since round 7, Spanish and Mandarin messages name 811 first ("say Spanish" / "say Mandarin"), then 9-8-8 ("English or French; you may get an interpreter by phone"), then 911.
- **Truthful times.** Every "a nurse will read" or "will call" message says when: "today" while the nurses are working (Monday to Friday, 8:30 a.m. to 4:30 p.m., and holidays, set in `.env`), otherwise the day and time they next are. Every one also names 811 and 911.
- **Neutral mode.** Mothers whose phone isn't safe for health texts still get every safety message, in neutral wording: every 911, 9-8-8 and 811 instruction and the interpreter line, without "nurse" or "baby". A phrase that names abuse at home switches her to neutral mode from then on; only a nurse switches her back, with a reason. When only Granite suggests a safety concern, that reply gets the neutral wording and stays red, and the queue says "Possible safety concern (Granite only): confirm or dismiss on the call"; the nurse decides whether to switch her. If Granite's safety concern comes with a danger sign, psychosis or a baby emergency, it is only a note for the nurse ("ask discreetly"). When a rule-caught message got the neutral wording and no abuse was found, she is then told "Thank you for telling us. Your nurse will contact you."
- **STOP** works in all four languages, with or without punctuation, emoji or a courtesy word ("Stop?", "STOP 🙏", "STOP please", "Stop, gracias", "退订，谢谢"), and so do END, CANCEL, QUIT, UNSUBSCRIBE, ARRÊTEZ and 退订短信. "Please stop texting me" inside a sentence gets "reply STOP to stop" when triage finds nothing more than the request (if Granite reads the request itself as a concern, the reply is yellow, so a nurse still reads it). If she also mentions a worry ("please stop texting me, I feel hopeless"), she is told her nurse will read her message, and the check-in in progress ends, so no reminder follows.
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
