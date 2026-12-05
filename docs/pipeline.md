# Cura pipeline: journeys, safety and open questions

## The mother's journey

| Moment | What she experiences | What the system does |
|---|---|---|
| First nurse call (within 48 hours of discharge) | Her nurse explains the check-ins in her language, asks for consent and asks whether it's safe to text | Nurse records consent and safe-to-text; the unit exports the row |
| Enrolment | A welcome text in her language: what this is, that we never ask for a health card, money or passwords, how to STOP, call 911 in an emergency | Registry import validates the row and builds her plan; the welcome goes at once |
| Day 3 and day 7 | "Do you have any of these now?" with six numbered danger signs; reply with numbers or 0 | Code parses the numbers (any script); any sign → emergency message |
| Weeks 2, 4, 6 | Danger signs, then 10 EPDS questions one at a time (reply 1-4), then "anything else worrying you?" | EPDS scored by code; question 10 positive → 9-8-8 at once |
| Months 2-12 | EPDS plus the open question, monthly | Same |
| Any time | She texts in her own words, in any language | Rules, then Guardian, then Granite; fixed reply chosen by code |
| If she writes words where we asked for a number | "Thank you, your nurse can read your message" and the question again | Her words are triaged first; red ends the check-in with "your nurse will call you" |
| If something is wrong | Emergency: "go to emergency now or call 911". Crisis: "call or text 9-8-8 now". Otherwise "your nurse will call you" or "your nurse will read your message" | Red or yellow item in the nurse queue |
| If she goes quiet | One gentle reminder after a day | After two days a nurse is asked to call |
| Any time | STOP (or ਬੰਦ, 停止, توقف) | Everything stops; her nurse can restart it |
| Neutral mode | Only "reply 1 if OK, 2 for a call" | Nurse screens by phone instead |

## The nurse's journey

| Step | What the nurse sees or does | Built in |
|---|---|---|
| Import | Uploads the registry; gets a plain list of rejected rows and why | `registry.py` |
| Queue | Red first (crisis, then emergency, then the rest), then yellow; longest waiting first | `queue.ranked` |
| Evidence | Her original words, an English translation, and the phrase or score that set the tier | `triage_results.evidence` |
| Pre-call summary | Weeks postpartum, EPDS trend, her words, what to ask; numbers from the database only | `summary.py` |
| Call and outcome | Records what happened (reached, referred, no answer...) | `queue.record_outcome` |
| Close | Only after an outcome is recorded | `queue.close` |
| Override | Can raise or lower a tier, always with a reason | `queue.override` |
| Pause | Can pause or resume a mother's plan, with a reason | `queue.set_plan_paused` |
| Audit | Every view, tier, override, outcome and closure is logged | `audit_log` |

## Triage rules in one place

| Signal | Tier | Reply to her |
|---|---|---|
| Crisis phrase (self-harm, harming the baby), any language, even negated | Red | 9-8-8 crisis message |
| EPDS question 10 answered anything but "never" | Red | 9-8-8 crisis message |
| Danger sign number, or danger-sign phrase | Red | Emergency message |
| Danger-sign phrase that is negated ("no fever") | Yellow | "Your nurse will read your message" |
| Safety at home ("he hits me") | Red | Neutral "your nurse will read your message" |
| EPDS total at or above 13 (placeholder) | Red | "Your nurse will call you" at the end of the check-in |
| EPDS total 10-12 (placeholder) | Yellow | "Your nurse will read your message" |
| Mood words, or model says yellow | Yellow | Same |
| Guardian flag, bad model output, low confidence | At least yellow | Same |
| Model says red | Red | "Your nurse will call you" |

All thresholds live in `cura/config.py` (`ClinicalSettings`) and are placeholders until the clinical advisor signs off.

## What is real and what is a placeholder

| Piece | Status |
|---|---|
| Registry import, plans, scheduler, quiet hours, reminders, STOP | Working, tested |
| Rules in four languages, number parsing in four scripts | Working, tested; phrase lists need native-speaker and clinical review |
| EPDS scoring and the question 10 rule | Working, tested; wording must be added locally (licensed) |
| Granite classifier and Guardian on watsonx.ai | Written against the watsonx.ai REST API; needs a first live run with credentials |
| Offline stand-in | For tests and dry runs only; never for the demo video |
| Message translations | Machine-drafted; need professional translation and back-translation |
| Nurse dashboard | Next (command line for now) |
| Labelled test set | 52 seed replies written alongside the rules, so the offline score is not evidence. The paraphrase cases (en13, pa13, zh13, ar13) show what rules alone miss and why Granite is needed. An independently written 200-reply set is the real test. |

## Open questions to settle

1. **9-8-8 languages.** The crisis line answers in English and French. What should the Punjabi, Mandarin and Arabic
   crisis messages say about interpretation, and is there a better first contact for each language?
2. **After hours.** Who sees red cases overnight? The pilot agreement should set this (for example Health811 in the template).
3. **Granite Guardian in Toronto.** Confirm the text-detection endpoint is offered in `ca-tor`; if not, run Guardian
   through the chat endpoint in Toronto rather than sending replies to another region.
4. **EPDS by text.** Confirm each translation's licence allows SMS delivery; otherwise use a secure link.
5. **Punjabi script.** Templates are in Gurmukhi. Pakistani Punjabi speakers need Shahmukhi.
6. **Danger-sign wording and urgency.** Should fever or a red wound get "go to emergency now" or "see a doctor today"?
   The clinical advisor decides.
