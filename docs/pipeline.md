# Cura pipeline: journeys, safety and open questions

> **Update in progress (Dec 2026).** This page describes the target design: English, French, Spanish and Mandarin; the PHQ-4 mood screen; Granite through Ollama. The code on this branch still runs the first version (EPDS by text, English/Punjabi/Mandarin/Arabic, offline stand-in) until the update lands. See "What is built and what is next".

## The mother's journey

| Moment | What she experiences | What the system does |
|---|---|---|
| First nurse call (within 48 hours of discharge) | Her nurse explains the check-ins in her language, asks for consent and asks whether it's safe to text. | The nurse records consent and safe-to-text; the unit exports the row. |
| Enrolment | A welcome text in her language: what this is, that we never ask for a health card, money or passwords, how to STOP, and to call 911 in an emergency. | The registry import validates the row and builds her plan. The welcome goes out at once. |
| Days 3 and 7 | "Do you have any of these now?" with six numbered danger signs. She replies with numbers, or 0. | Code parses the numbers, in any script. Any sign triggers the emergency message. |
| Weeks 2, 4 and 6 | Danger signs, then 5 mood questions one at a time (PHQ-4 plus the self-harm question; reply 1-4), then "anything else worrying you?" | Code scores the mood screen. A self-harm answer other than "not at all" triggers 9-8-8 at once. |
| Months 2-12 | Mood questions plus the open question, monthly | Same as weeks 2-6 |
| Any time | She texts in her own words. | Rules and Granite read it side by side. Code picks the strictest fixed reply. |
| She writes words where we asked for a number | "Thank you, your nurse can read your message", then the question again | Her words are triaged first. A red reply ends the check-in with "your nurse will call you". |
| Something is wrong | **Emergency:** "go to emergency now or call 911". **Baby not breathing:** "call 911 now, phone on speaker". **Crisis:** 9-8-8 (English and French: call or text; Spanish and Mandarin: call 911 and say your language if in danger, or call 9-8-8 for an interpreter, or 811). **Otherwise:** "your nurse will call you" or "your nurse will read your message", always with "call 811 any time, or 911 in an emergency". | A red or yellow item in the nurse queue |
| She goes quiet | One gentle reminder after a day | After two days, a nurse is asked to call. |
| Any time | STOP, in any of the four languages | Everything stops. Her nurse can restart it. |
| Neutral mode | Only "reply 1 if OK, 2 for a call", plus neutral safety messages if needed | The nurse screens by phone instead. |

## The nurse's journey

| Step | What the nurse sees or does | Built in |
|---|---|---|
| Import | Uploads the registry and gets a plain list of rejected rows and why | `registry.py` |
| Queue | Red first (crisis, then emergency, then the rest), then yellow; longest waiting first | `queue.ranked` |
| Evidence | Her original words, Granite's machine translation, and the phrase or score that set the tier | `triage_results.evidence` |
| Pre-call summary | Weeks postpartum, mood-screen trend, her words and what to ask. Numbers come from the database only. | `summary.py` |
| Call and outcome | Records what happened: reached, referred, no answer, and so on. When the screen is red, she also gives the EPDS by phone and records the total. | `queue.record_outcome` |
| Close | Only after an outcome is recorded | `queue.close` |
| Override | Can raise or lower a tier, always with a reason | `queue.override` |
| Pause | Can pause or resume a mother's plan, with a reason | `queue.set_plan_paused` |
| Audit | Every view, tier, override, outcome and closure is logged. | `audit_log` |

## Triage rules in one place

The strictest applicable message wins.

| Signal | Tier | Reply to her |
|---|---|---|
| Baby emergency phrase ("my baby isn't breathing"), or Granite says red with a baby-emergency need | Red | "Call 911 now" |
| Crisis phrase (self-harm, harming the baby) in any language, even if negated | Red | 9-8-8 crisis message |
| Self-harm question answered anything but "not at all" | Red | 9-8-8 crisis message |
| Granite reports a self-harm or harm-to-baby need | Red | 9-8-8 crisis message |
| Danger-sign number or phrase | Red | Emergency message |
| Granite says red with a danger-sign need, confident and quoting her words | Red | Emergency message |
| Danger-sign phrase that is negated ("no fever") | Yellow | "Your nurse will read your message" |
| Safety at home ("he hits me") | Red | Neutral "your nurse will read your message" |
| PHQ-2 or GAD-2 score of 3 or more (placeholder) | Red | "Your nurse will call you" at the end of the check-in |
| PHQ-2 or GAD-2 score of exactly 2 (placeholder) | Yellow | "Your nurse will read your message" |
| Mood words, or Granite says yellow | Yellow | Same |
| Bad model output, low confidence, or Ollama unreachable | At least yellow | Same |

All thresholds live in `cura/config.py` (`ClinicalSettings`). They are placeholders until a clinical reviewer signs off.

## What is built and what is next

| Piece | Status |
|---|---|
| Registry import, plans, scheduler, quiet hours, reminders, STOP | Working and tested |
| Phrase rules and number parsing | Working and tested. French and Spanish lists, Traditional Chinese, baby emergencies and clause-aware negation are being added. All lists need native-speaker and clinical review. |
| Mood screen | Moving from the EPDS by text to PHQ-4 plus item 9. The official French, Spanish and Simplified Chinese wording must be pasted in; it is never machine-translated. |
| Granite classifier | Moving to Ollama (local). It can choose stricter safety messages. watsonx.ai and Granite Guardian have been dropped. |
| Offline stand-in | For tests and dry runs only. Never used for the demo video. |
| Message translations | Machine-drafted. They need professional translation and back-translation. |
| Nurse dashboard | Next. The command line is used for now. |
| Labelled test set | The seed rows were written alongside the rules, so their score is not evidence. An independently written set of about 200 replies, with catch rates for rules alone versus rules plus Granite, is the real test. |

## Open questions to settle

1. **Crisis wording.** 9-8-8 texting works in English and French only, and interpreters by phone depend on availability. A clinical reviewer should confirm the Spanish and Mandarin crisis wording (911 first, 9-8-8 with an interpreter, or 811).
2. **After hours.** Who sees red cases overnight? The pilot agreement should set this. 811 is Health811 in Ontario, and 811 is not available in every province.
3. **Week-2 screen.** The 2-week recall at day 14 overlaps the baby blues. Should week-2 reds (other than the self-harm question) be yellow?
4. **Danger-sign urgency.** Should fever or a red wound get "go to emergency now" or "see a doctor today"? The clinical reviewer decides.
5. **Pilot hosting.** Where would a health unit run Granite: its own servers or Canadian cloud? Who maintains the model?
6. **Next languages.** Punjabi (Gurmukhi and Shahmukhi scripts), Arabic, Cantonese and others each need phrase lists, official PHQ translations and a native-speaker test set first.
