# Cura pipeline: journeys, safety and open questions

Languages: English, French, Spanish and Mandarin Chinese (Simplified and Traditional). Granite runs locally through Ollama; in the demo no message data leaves the machine.

## The mother's journey

| Moment | What she experiences | What the system does |
|---|---|---|
| First nurse call (within 48 hours of discharge) | Her nurse explains the check-ins in her language, asks for consent and asks whether it's safe to text. | The nurse records consent and safe-to-text; the unit exports the row. |
| Enrolment | A welcome text in her language: what this is, that we never ask for a health card, money or passwords, how to STOP, and to call 911 in an emergency. | The registry import validates the row and builds her plan. The welcome goes out at once. |
| Days 3 and 7 | "Do you have any of these now?" with six numbered danger signs. She replies with numbers, or 0 (or "no", "rien", "nada", 没有). | Code parses the numbers, including keycaps, "option 3" and Chinese numerals. Any sign triggers the emergency message. |
| Weeks 2, 4 and 6 | Danger signs, then 5 mood questions one at a time (PHQ-4 plus the self-harm question; reply 1-4), then "anything else worrying you?" | Code scores the mood screen. A self-harm answer other than "not at all" triggers 9-8-8 at once. |
| Months 2-12 | Mood questions plus the open question, monthly | Same as weeks 2-6 |
| Any time | She texts in her own words. | Rules and Granite read it side by side. Code picks the strictest fixed reply. If it is green, a green FYI item opens so a nurse still reads it. |
| A late answer | She answers a number after the check-in closed (within 7 days) | It is read against her last question: a late "1" to danger signs gets the emergency message, a late "2" to the self-harm question gets 9-8-8. |
| She writes words where we asked for a number | "Thank you for your message. To finish this check-in, please reply with a number from the list.", then the question again (no promise that a nurse reads it) | Her words are triaged first. A red reply ends the check-in with "your nurse will call you"; a yellow one opens a queue item, so a nurse does read it. |
| Something is wrong | **Emergency:** "go to emergency now or call 911". **Baby not breathing:** "call 911 now, phone on speaker". **Crisis:** 9-8-8 (English and French: call or text; Spanish and Mandarin: call 911 and say your language if in danger, or call 9-8-8 for an interpreter, or 811). **Otherwise:** "your nurse will call you" or "your nurse will read your message", always with "call 811 any time, or 911 in an emergency". | A red or yellow item in the nurse queue |
| She goes quiet | One gentle reminder after a day | After two days, a nurse is asked to call. |
| Any time | STOP, in any of the four languages, also with a courtesy word ("STOP please", "Stop, gracias", "ARRÊT merci", "退订，谢谢") | Everything stops. Her nurse can restart it, with a logged reason (`queue.reenrol`). |
| Neutral mode | Only "reply 1 if OK, 2 for a call", plus neutral safety messages if needed | A yellow "Phone screen due (neutral mode)" item opens at weeks 2 and 6, and the nurse screens by phone. |
| A text from a number not in the registry | An emergency or crisis gets the neutral safety message (English, or Chinese for Chinese script). Anything else gets "This is an automated number. If someone is in danger, call 911. For health advice, call 811.", at most once a day. | Rules only, no model. Kept in `unmatched_messages` (`python -m cura.demo unmatched`), not in the queue. |

## The nurse's journey

| Step | What the nurse sees or does | Built in |
|---|---|---|
| Import | Uploads the registry and gets a plain list of rejected rows and why | `registry.py` |
| Queue | Red first (baby emergency, crisis, emergency, then the rest), then yellow, then green FYI items; longest waiting first | `queue.ranked` |
| Evidence | Her original words (numbered answers shown with their question), the machine translation labelled with the model that made it, the phrase or score that set the tier, and which model chose a safety message | `triage_results.evidence` |
| Pre-call summary | Weeks postpartum, mood-screen trend, her words and what to ask. Numbers come from the database only. | `summary.py` |
| Call and outcome | Records what happened: reached, referred, no answer, and so on. When the screen is red, the nurse also gives the EPDS by phone and records the total and question 10 only; a positive question 10 raises the item to red. | `queue.record_outcome`, `queue.record_epds_result` |
| Close | Only after an outcome is recorded | `queue.close` |
| Override | Can raise or lower a tier, always with a reason | `queue.override` |
| Pause | Can pause or resume a mother's plan, with a reason | `queue.set_plan_paused` |
| Audit | Every view, tier, override, outcome and closure is logged. | `audit_log` |

## Triage rules in one place

The strictest applicable message wins.

| Signal | Tier | Reply to her |
|---|---|---|
| Baby emergency phrase ("my baby isn't breathing"), or Granite reports a baby emergency, says red, is confident and quotes her words describing the baby's breathing, colour, tone, waking or a seizure (round 6) | Red | "Call 911 now" |
| Granite reports a baby emergency otherwise (tier yellow or green, low confidence, no quote, or a quote that doesn't describe the baby's state, such as a partner writing that "someone wants to hurt the baby") | Red | "Your nurse will call you". Never a 911 message on a Granite yellow. |
| Granite reports a baby emergency and a danger sign for the mother (she fainted, has a fever) | Red | The mother's emergency route below, not the baby's 911 message |
| Crisis phrase (self-harm, harming the baby) in any phrase-list language, even if negated | Red | 9-8-8 crisis message |
| Self-harm question answered anything but "not at all" (a number 2-4, or words such as "sometimes", "yes" or "a veces") | Red | 9-8-8 crisis message |
| Granite reports a self-harm or harm-to-baby need, or signs of postpartum psychosis (hearing or seeing things, confusion, strange beliefs about the baby, not sleeping for days) | Red | 9-8-8 crisis message. Psychosis ranks with self-harm in the queue. |
| The self-harm check (round 6): a second, narrow Granite question asked alongside the main one. It quotes the sentence closest to a thought of death or harm and says which kind it is: a wish to die (including passive ones: not waking up, disappearing, others better off without her), harming her baby, overwhelm, a body symptom, fear, or none | Red, for a wish to die or harming her baby only | 9-8-8 crisis message. It can only add a crisis need; without a real quote from her reply it adds nothing. A first yes/no version flagged trouble breathing, fevers and "I'm not coping" as self-harm, so overwhelm, symptoms and fear are kinds of their own that add nothing. |
| Danger-sign number or phrase, or a temperature of 38.0 °C / 100.4 °F or more ("38.5", "101F", "三十八度五"). Not weather ("38 degrees outside", "今天38度，太热了") or a price ("38,50$"). A temperature typed at the danger-signs question is read as her words, never as numbered answers ("36.9" is not 3 and 6) | Red | Emergency message |
| Granite says red with a danger-sign need, confident and quoting her words | Red | Emergency message |
| Granite reports a danger sign otherwise (tier yellow or green, low confidence, or no quote) | Red | "Your nurse will call you". At the danger-signs question, the numbered list is asked again; a number then sends the emergency message. |
| Granite says red otherwise | Red | "Your nurse will call you" |
| Danger-sign phrase that is negated ("no fever", "je n'ai pas de fièvre"): the negation must govern the phrase, in the same clause. A fever that has come down ("it went away", "c'est redescendu", "退烧了") counts the same way | Yellow | "Your nurse will read your message" |
| Safety at home ("he hits me"), from a phrase or from Granite | Red | "Thanks. Someone will call you." Any safety message for the same reply uses its neutral wording (9-8-8 is kept), and the queue reason adds "safety at home: call with care". She is switched to neutral mode only by a phrase or by a nurse. A Granite-only finding gives the neutral wording for that reply, stays red, and the queue reason says "Possible safety concern (Granite only): confirm or dismiss on the call". A Granite safety finding that comes with a danger sign, psychosis or a baby emergency is set aside: the queue reason adds "Granite also suggested a safety concern: ask discreetly". From then on she is in neutral mode (audited as switched_to_neutral): every later message uses neutral wording and her check-ins become neutral ones. Only a nurse switches her back, with a reason (`queue.set_safe_to_text`); a registry re-import does not. |
| PHQ-2 or GAD-2 score of 3 or more (placeholder) | Red | "Your nurse will call you" at the end of the check-in |
| PHQ-2 or GAD-2 score of exactly 2 (placeholder) | Yellow | "Your nurse will read your message" |
| Granite reports that she needs a nurse today (`needs_nurse_today`: severe low mood or anxiety, not coping, can't care for her baby, urgently asks for help, or a fever that has come down) or that the baby is unwell (`baby_unwell`: refusing feeds, very few wet diapers, vomiting everything, yellow skin or eyes) (round 6) | Red | "Your nurse will call you" (never 9-8-8 without a self-harm, harm-to-baby or psychosis need) |
| Mood words, or Granite says yellow | Yellow | Same |
| Bad model output, low confidence, or Ollama unreachable | At least yellow | Same |

Crisis and emergency together send both: the emergency message first, then 9-8-8.
"Quoting her words" means a quote found in her reply after normalization, at least 3 characters long (2 for Chinese); a shorter quote doesn't count.
The phrase rules also read common typos and texting forms ("fevr", "bleeeding", "jveux mourir", "toy harta", pinyin for the highest-risk Chinese phrases), listed in `data/rules/spelling_variants.json`. A typo can only add a red finding, never change how the original words were read.
A rule-caught emergency or crisis is sent before Granite reads the reply, always in its neutral wording: it keeps every 911, 9-8-8 and 811 instruction but leaves out "nurse" and "baby", because Granite may yet find abuse in the same message. The neutral wording keeps the interpreter line ("say your language") and 811. If Granite finds abuse, the reply closes with "Thanks. Someone will call you."; otherwise it closes with "Thank you for telling us. Your nurse will contact you." (not after a full crisis message, which already says so, and not in neutral mode). Anything stricter or extra that Granite finds is sent afterwards, and no safety message is sent twice for one reply. A numbered answer is read by code at once, so it gets the full wording.

All thresholds live in `cura/config.py` (`ClinicalSettings`). They are placeholders until a clinical reviewer signs off.

## What is built and what is next

| Piece | Status |
|---|---|
| Registry import, plans, scheduler, quiet hours, reminders, STOP, re-enrolment | Working and tested |
| Phrase rules and number parsing | Working and tested, in English, French, Spanish and Mandarin (Simplified and Traditional), with baby emergencies, accent folding and clause-aware negation. All lists need native-speaker and clinical review. |
| Mood screen | PHQ-4 plus item 9, working and tested. The English, French, Spanish and Chinese wording is the official wording of each form, copied verbatim (sources in `data/screens/phq4_item9.json`). It is never machine-translated. |
| Granite classifier | Runs locally through Ollama, with schema-constrained output. It can choose stricter fixed safety messages. `python -m cura.demo check` confirms the setup. |
| Offline stand-in | For tests and dry runs only. Never used for the demo video. |
| Message translations | Machine-drafted. They need professional translation and back-translation. |
| Message loss | Unknown numbers, replies stored before a crash, late answers and messages outside a check-in are all handled and tested. |
| Nurse dashboard | Next. The command line is used for now. |
| Labelled test sets | The seed rows were written alongside the rules, so their score is not evidence. Elyshia's independently written dev set (347 rows, mostly AI-drafted, partly native-checked, not clinically validated) was used for tuning, so its numbers are tuned. Her separate holdout set is scored once, sealed (totals only), with the code frozen first. `scripts/catch_rate.py` reports rules alone versus rules plus model, scored on the message she receives; results are in the README. |

## Open questions to settle

1. **Crisis wording.** 9-8-8 texting works in English and French only, and interpreters by phone depend on availability. A clinical reviewer should confirm the Spanish and Mandarin crisis wording (911 first, 9-8-8 with an interpreter, or 811).
2. **After hours.** Who sees red cases overnight? The pilot agreement should set this. 811 is Health811 in Ontario, and 811 is not available in every province.
3. **Week-2 screen.** The 2-week recall at day 14 overlaps the baby blues. Should week-2 reds (other than the self-harm question) be yellow? A question for the clinical reviewer.
4. **Danger-sign urgency.** Should fever or a red wound get "go to emergency now" or "see a doctor today"? The clinical reviewer decides.
5. **Pilot hosting.** The plan is the same open-source Granite model, run on the health unit's own servers or in Canadian cloud. Which one, and who maintains the model?
6. **Next languages.** Punjabi (Gurmukhi and Shahmukhi scripts), Arabic, Cantonese and others each need phrase lists, official PHQ translations and a native-speaker test set first.
