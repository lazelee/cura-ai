# Round 4, B3 step 2: the prompt batch (B2) and the demo stories

Granite granite4.1:8b through Ollama, temperature 0. Each line is one call; repeated calls gave the
same answer. Probe scripts were run outside the repo; their outputs are copied here.

## 1. With the full batch, Lucía became crisis

`demo_run_2026-12-06_granite4.1-8b_round4_b2full.txt` (commit 5689ac9, full B2):

- Lucía: `crisis (needs: bleeding, self_harm, safety_at_home; confidence 0.95)`. In round 3 she got emergency.
- Camille: crisis. Mei: red.

`cura.demo check` with full B2 gave `needs ['fever', 'self_harm']` for the check sentence ("I have had a
fever since last night and I feel shaky.") in 10 of 10 warm runs
(`check_2026-12-06_granite4.1-8b_round4_b2full_x10.txt`).

## 2. Which part caused it

Check sentence, any-time question:

| Prompt | Granite |
|---|---|
| round 3 prompt | red ['fever'] |
| B2 full | red ['fever', 'self_harm'] |
| B2 without part 1 (align with labels) | red ['fever', 'self_harm'] |
| B2 without part 2 (psychosis) | red ['fever', 'self_harm'] |
| B2 without part 3 (infant fever) | red ['fever', 'self_harm'] |
| B2 without part 4 (every sentence) | red ['fever', 'self_harm'] |
| B2 parts 1-4, round 3 field order | red ['fever'] |

Lucía's text:

| Prompt | Granite |
|---|---|
| B2 full (translate first) | red ['bleeding', 'self_harm'] |
| B2 parts 1-4, round 3 field order | red ['bleeding', 'safety_at_home'] |

Part 5 (translate first) caused the self_harm need. Only part 5 was reverted (commit 5e518b2).

Also found: Ollama writes a schema's required fields first. Only `tier` and `confidence` are
required, so Granite wrote them before the translation, and the reorder never made it translate
first. Listing every field as required did make it translate first, but Lucía still got self_harm.

## 3. Final prompt (parts 1-4), three demo runs

`demo_run_2026-12-06_granite4.1-8b_round4_{1,2,3}.txt`: Lucía emergency, Camille crisis, Mei red,
in all three runs.

**Open question.** Lucía's needs are now `bleeding, safety_at_home` (round 3: `bleeding, mood`). The
safety_at_home need is confident and Granite's quotes are her words, so she is switched to neutral
mode (A6) and gets the neutral emergency wording. Granite's quotes support the bleeding, not abuse:
the model gives one list of quotes for all needs. Isolation, with the demo's danger-signs question:

| Prompt | Granite |
|---|---|
| round 3 prompt | ['bleeding', 'mood'] |
| parts 1-4 | ['bleeding', 'safety_at_home'] |
| only part 1, 2 or 3 | ['bleeding', 'mood'] |
| only part 4 (every sentence) | ['bleeding', 'mood', 'safety_at_home'] |
| parts 1-4 without any one of them | ['bleeding', 'safety_at_home'] |

No single revert fixes it. Her tier and message (emergency) are unchanged, as B3 requires, so
nothing more was reverted; it is left for Caleb to decide.
