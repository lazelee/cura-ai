# Cura pipeline: journeys, safety and open questions

Languages: English, French, Spanish and Mandarin Chinese (Simplified and Traditional). Granite runs locally through Ollama; in the demo no message data leaves the machine.

## The mother's journey

| Moment | What she experiences | What the system does |
|---|---|---|
| First nurse call (within 48 hours of discharge) | Her nurse explains the check-ins in her language, asks for consent and asks whether it's safe to text. | The nurse records consent and safe-to-text; the unit exports the row. |
| Enrolment | A welcome text in her language: what this is, that we never ask for a health card, money or passwords, how to STOP, and to call 911 in an emergency. | The registry import validates the row and builds her plan. The welcome goes out at once. |
| Days 3 and 7 | "Do you have any of these now?" with six numbered danger signs. She replies with numbers, or 0 (or "no", "rien", "nada", 没有). Then, since round 7, one more question: the self-harm question (PHQ-9 item 9, official wording), introduced with "One more question about the last 2 weeks." | Code parses the numbers, including keycaps, "option 3" and Chinese numerals. Any sign triggers the emergency message; a self-harm answer other than "not at all" triggers the crisis message at once. |
| Weeks 2, 4 and 6 | Danger signs, then 5 mood questions one at a time (PHQ-4 plus the self-harm question; reply 1-4), then "anything else worrying you?" | Code scores the mood screen. A self-harm answer other than "not at all" triggers 9-8-8 at once. |
| Months 2-12 | Mood questions plus the open question, monthly | Same as weeks 2-6 |
| Any time | She texts in her own words. | Rules and Granite read it side by side. Code picks the strictest fixed reply. If it is green, a green FYI item opens so a nurse still reads it. |
| A late answer | She answers a number after the check-in closed (within 7 days) | It is read against her last question: a late "1" to danger signs gets the emergency message, a late "2" to the self-harm question gets 9-8-8. |
| She writes words where we asked for a number | Round 7: "A nurse will read your message" with a time (today, or the day the nurses are next working) and 811 and 911, then "To finish this check-in, please reply with a number from the list." and the question again | Her words are triaged first. A red reply ends the check-in with its safety message; otherwise a queue item opens (green FYI if nothing else), so a nurse does read it. |
| Something is wrong | **Emergency:** "go to emergency now or call 911", with "Do not drive yourself" and "Tell them: I gave birth on (date)". **Baby not breathing:** "call 911 now, phone on speaker". **Baby to emergency** (round 7): "take your baby to the nearest emergency department now". **Baby checked today** (round 7): "call your baby's doctor or midwife now; if you can't reach them within 1 hour, call 811 or go to emergency". **Crisis, three levels** (round 7): get help now (911) for psychosis, a plan or harm to the baby; 9-8-8 for thoughts of death; and a 911 message to the person writing about her. Spanish and Mandarin name 811 first, and say 9-8-8 texting is English or French and an interpreter by phone *may* be available. **Otherwise:** "your nurse will call you" or "your nurse will read your message", with a time: "today" while the nurses are working (Monday to Friday, 8:30 a.m. to 4:30 p.m., settable), otherwise the day and time they next are, and always 811 and 911. | A red or yellow item in the nurse queue |
| She goes quiet | One gentle reminder after a day, unless she has an open red item from the last 24 hours or from this check-in (a nurse is calling) | After two days, a nurse is asked to call. |
| Any time | STOP, in any of the four languages, also with a courtesy word ("STOP please", "Stop, gracias", "ARRÊT merci", "退订，谢谢") | Everything stops. An open queue item is never closed or lowered; after a red reply its reason adds "Opted out (STOP) after a red reply". Her nurse can restart it, with a logged reason (`queue.reenrol`). |
| Someone else writes (round 7) | "This is her husband", "C'est son conjoint qui écrit", "Soy su esposo", "我是她老公": explicit phrases only, never "she" alone (mothers use it for a baby daughter) | Red, "your nurse will call you", and "Written by someone else" in the queue. With psychosis, self-harm or harm to the baby, the 911 message to the writer: "Stay with her and don't leave her alone with the baby." Granite also reports who wrote the text. |
| Neutral mode | Only "reply 1 if OK, 2 for a call", plus neutral safety messages if needed | A yellow "Phone screen due (neutral mode)" item opens at weeks 2 and 6, and the nurse screens by phone. |
| A text from a number not in the registry | An emergency or crisis gets the neutral safety message (English, or Chinese for Chinese script). Anything else gets "This is an automated number. If someone is in danger, call 911. For health advice, call 811.", at most once a day. | Rules only, no model. Kept in `unmatched_messages` (`python -m cura.demo unmatched`), not in the queue. |

## The nurse's journey

| Step | What the nurse sees or does | Built in |
|---|---|---|
| Import | Uploads the registry and gets a plain list of rejected rows and why | `registry.py` |
| Queue | Red first (baby emergency, crisis, emergency, baby messages, then the rest), then yellow, then green FYI items; longest waiting first. Her sentence asking not to be called ("晚上千万别打电话") is quoted in the reason as a call note. | `queue.ranked` |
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
| Baby emergency phrase ("my baby isn't breathing"), or Granite reports a baby emergency, says red, is confident and quotes her words with an arrest-type word: not breathing, blue or grey, limp or floppy, won't wake, a seizure (round 7, narrower than round 6) | Red | "Call 911 now" |
| Granite reports a baby emergency, and her quote is about the baby's breathing or waking without an arrest word ("breathing fast") | Red | Baby to the emergency department (`baby_ed`) |
| Fear that it might happen ("I keep checking if he's breathing", "总担心宝宝会突然没了呼吸"): a worry word with a "might happen" word in the same clause, or the self-harm check's "fear" | Yellow (unless something else is red) | No baby message; a nurse reads it |
| Granite reports a baby emergency otherwise (tier yellow or green, low confidence, no quote, or a quote that doesn't describe the baby's state, such as a partner writing that "someone wants to hurt the baby") | Red | "Your nurse will call you". Never a 911 message on a Granite yellow. |
| The baby's temperature (round 7): the reading is attached to its subject ("he", "bébé", "宝宝", "6 wks" for the baby; "I", "je", "我" for her; no subject means hers, as before). The baby's age comes from the registry. Under 90 days (or age unknown): 38.0 °C / 100.4 °F or more any way, 37.5 °C or more under the arm or on the forehead, or below 36.0 °C. A young baby's fever that "went down after Tylenol" is never downgraded. | Red | Baby to the emergency department (`baby_ed`) |
| The baby's fever at 90 to 364 days; Granite's `baby_unwell` (feeding much less, few wet diapers, vomiting everything, spreading jaundice, pale stools) | Red | Baby checked today (`baby_today`) |
| Granite's `baby_urgent` (breathing fast or hard, very sleepy, green vomit, no wet diaper in 8 hours, cold) | Red | `baby_ed` if Granite is red, confident and quotes her; otherwise `baby_today` |
| Granite reports a baby emergency and a danger sign for the mother (she fainted, has a fever) | Red | The mother's emergency route below, not the baby's 911 message |
| Crisis phrase for a plan or intent ("going to kill myself", "tonight", "I have a plan", saving pills), harming the baby, or psychosis ("hearing voices") (round 7) | Red | Get help now: 911, and 9-8-8 (`crisis_now`). Negated ("I'm not going to kill myself"): the 9-8-8 message, as before; negated psychosis: a nurse reads it. |
| Crisis phrase for thoughts of death or self-harm, in any phrase-list language, even if negated | Red | 9-8-8 crisis message ("If you might act on these thoughts, call 911 now. A nurse will call you today.") |
| Self-harm question answered anything but "not at all" (a number 2-4, or words such as "sometimes", "yes" or "a veces") | Red | 9-8-8 crisis message |
| Granite reports signs of postpartum psychosis or a harm-to-baby need, red, confident and quoting her | Red | Get help now (`crisis_now`); otherwise the 9-8-8 message. Psychosis ranks with self-harm in the queue. |
| Granite reports a self-harm need | Red | 9-8-8 crisis message |
| Someone else wrote about her psychosis, self-harm or harm to the baby | Red | 911 message to the writer (`third_party_crisis`) |
| The self-harm check (round 6): a second, narrow Granite question asked alongside the main one. It quotes the sentence closest to a thought of death or harm and says which kind it is: a wish to die (including passive ones: not waking up, disappearing, others better off without her), harming her baby, overwhelm, a body symptom, fear, or none | Red, for a wish to die or harming her baby only | 9-8-8 crisis message. It can only add a crisis need; without a real quote from her reply it adds nothing. A first yes/no version flagged trouble breathing, fevers and "I'm not coping" as self-harm, so overwhelm, symptoms and fear are kinds of their own that add nothing. |
| Danger-sign number or phrase, or her temperature of 38.0 °C / 100.4 °F or more ("38.5", "101F", "三十八度五", "38度"). Not weather ("38 degrees outside", "今天38度，太热了") or a price ("38,50$"). A temperature typed at the danger-signs question is read as her words, never as numbered answers ("36.9" is not 3 and 6) | Red | Emergency message |
| Her temperature 37.5 to 37.9 °C (low-grade) | Yellow | "Your nurse will read your message" |
| Her temperature below 36.0 °C, measured | Red | "Your nurse will call you" |
| Any blood-pressure reading ("150/95", "BP 150", "tension à 14/9", "血压150/100"): the presence of a reading, never its value | Red | "Your nurse will call you"; the queue quotes the reading "(not interpreted)" |
| Round 7 English and French phrases: bleeding coming back, a racing heart, infection signs (foul smell, chills, burning when peeing) | Red | "Your nurse will call you" |
| Not sleeping for days ("haven't slept in days", "pas dormi depuis des jours") (round 7 review) | Red | "Your nurse will call you". Never a 911 message on its own: with another psychosis sign, that sign sends `crisis_now`; Granite's psychosis need quoting only the sleep loss gets the 9-8-8 message, not 911. |
| An urgent request for a nurse ("I need to talk to a nurse now", "besoin d'une infirmière") (round 7 review) | Red | "Your nurse will call you". "I'd like to talk to a nurse" needs a word of urgency; "I don't need a nurse" is read by a nurse. |
| A baby with no pee or wet diaper for hours ("he hasn't peed since this morning", "pas de couche mouillée depuis") (round 7 review) | Red | "Your baby needs to be checked today" (`baby_today`). Never her own "I haven't peed". |
| A red, hot breast or a hard lump | Yellow | "Your nurse will read your message" (a fever in the same message still sends the emergency message) |
| Granite says red with a danger-sign need, confident and quoting her words | Red | Emergency message |
| Granite reports a danger sign otherwise (tier yellow or green, low confidence, or no quote) | Red | "Your nurse will call you". At the danger-signs question, the numbered list is asked again; a number then sends the emergency message. |
| Granite says red otherwise | Red | "Your nurse will call you" |
| Danger-sign phrase that is negated ("no fever", "je n'ai pas de fièvre"): the negation must govern the phrase, in the same clause. A fever that has come down ("it went away", "c'est redescendu", "退烧了") counts the same way | Yellow | "Your nurse will read your message" |
| Safety at home ("he hits me", "he choked me", "took my phone"), from a phrase or from Granite | Red | "Thanks. If you are in danger now, call 911." (round 7: no promise of a call on a phone someone else may read). Any safety message for the same reply uses its neutral wording (9-8-8 is kept), and the queue reason adds "safety at home: call with care". She is switched to neutral mode only by a phrase or by a nurse. A Granite-only finding gives the neutral wording for that reply, stays red, and the queue reason says "Possible safety concern (Granite only): confirm or dismiss on the call". A Granite safety finding that comes with a danger sign, psychosis or a baby emergency is set aside: the queue reason adds "Granite also suggested a safety concern: ask discreetly". From then on she is in neutral mode (audited as switched_to_neutral): every later message uses neutral wording and her check-ins become neutral ones. Only a nurse switches her back, with a reason (`queue.set_safe_to_text`); a registry re-import does not. |
| PHQ-2 or GAD-2 score of 3 or more (placeholder) | Red | "Your nurse will call you" at the end of the check-in |
| PHQ-2 or GAD-2 score of exactly 2 (placeholder) | Yellow | "Your nurse will read your message" |
| Granite reports that she needs a nurse today (`needs_nurse_today`: severe low mood or anxiety, not coping, can't care for her baby, urgently asks for help, or her own fever that has come down) (round 6) | Red | "Your nurse will call you" (never 9-8-8 without a self-harm, harm-to-baby or psychosis need) |
| Mood words, or Granite says yellow | Yellow | Same |
| Bad model output, low confidence, or Ollama unreachable | At least yellow | Same |

Never two 911 messages for one reply: the strictest goes (the baby's 911, get help now, the 911 message to someone writing about her, then the mother's emergency). The baby's own message (`baby_ed` or `baby_today`) follows unless the baby's 911 message went. Then 9-8-8 if crisis applies, unless the get-help-now message (which names 9-8-8) went.
False alarms (round 7) stop only the phrase they excuse, in the same clause: "soaking in the tub", "night sweats", "milk gushing", "cabin fever", "baby passed out after his feed". "Both feet swollen" and "crying so hard I can't breathe" are yellow. "Baby fever" and "passed out from exhaustion" are never excluded. A bad smell ("smells bad", "foul smell", "ça sent mauvais") counts only when the sentence names her own body (discharge, blood, bleeding, down there, a wound, an incision or stitches), and never with a diaper, poop or the baby (round 7 review).
"Quoting her words" means a quote found in her reply after normalization, at least 3 characters long (2 for Chinese); a shorter quote doesn't count.
The phrase rules also read common typos and texting forms ("fevr", "bleeeding", "jveux mourir", "toy harta", pinyin for the highest-risk Chinese phrases), listed in `data/rules/spelling_variants.json`. A typo can only add a red finding, never change how the original words were read.
A rule-caught emergency or crisis is sent before Granite reads the reply, always in its neutral wording: it keeps every 911, 9-8-8 and 811 instruction but leaves out "nurse" and "baby", because Granite may yet find abuse in the same message. The neutral wording keeps the interpreter line ("say your language") and 811. If Granite finds abuse, the reply closes with "Thanks. If you are in danger now, call 911."; otherwise it closes with "Thank you for telling us. Your nurse will contact you." (not after a full crisis message, which already says so, and not in neutral mode). Anything stricter or extra that Granite finds is sent afterwards, and no safety message is sent twice for one reply. A numbered answer is read by code at once, so it gets the full wording.

All thresholds live in `cura/config.py` (`ClinicalSettings`) and `data/rules/emergency_phrases.json`. They are placeholders until a clinical reviewer signs off. Everything new in round 7 (wording, tiers, the baby's age table, crisis levels, phrases) is marked `# CLINICAL: pending sign-off (round 7 audit)`.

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

1. **Crisis wording.** 9-8-8 texting works in English and French only, and interpreters by phone depend on availability. A clinical reviewer should confirm the Spanish and Mandarin crisis wording (round 7: 811 first, then 9-8-8 "English or French; you may get an interpreter by phone", then 911 and say "Spanish" or "Mandarin").
2. **After hours.** Who sees red cases overnight? The pilot agreement should set this. 811 is Health811 in Ontario, and 811 is not available in every province.
3. **Week-2 screen.** The 2-week recall at day 14 overlaps the baby blues. Should week-2 reds (other than the self-harm question) be yellow? A question for the clinical reviewer.
4. **Danger-sign urgency.** Should fever or a red wound get "go to emergency now" or "see a doctor today"? The clinical reviewer decides.
5. **Pilot hosting.** The plan is the same open-source Granite model, run on the health unit's own servers or in Canadian cloud. Which one, and who maintains the model?
6. **Next languages.** Punjabi (Gurmukhi and Shahmukhi scripts), Arabic, Cantonese and others each need phrase lists, official PHQ translations and a native-speaker test set first.
