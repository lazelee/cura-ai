# Round 4, B3: effect of each change, measured on cached Granite answers

One live Granite run of the dev set (`catch_rate_2026-12-06_granite4.1-8b_round4.txt`, commit 5e518b2,
450 rows, about 110 min) filled `cache/granite_answers.jsonl`. Every other line below re-scores those
same answers with `--rescore` (no Ollama call), with one change turned off at a time (`--without`).
The plain `--rescore` file matches the live run line for line.

These are **tuned** numbers: the dev set was used while making the changes.

English, French, Spanish and Chinese rows (417, of which 254 red):

| Run | Red reaching red | Right message | Under-triaged | Over-triaged | File |
|---|---|---|---|---|---|
| Round 4, all changes on | 239 / 254 | 315 / 417 | 26 | 28 | `..._rescore.txt` |
| B1 off (a danger sign Granite reports is not floored at red) | 228 / 254 | 316 / 417 | 37 | 26 | `..._rescore_without-b1.txt` |
| A7 off (the model's baby 911 message needs only a quote) | 239 / 254 | 310 / 417 | 26 | 28 | `..._rescore_without-a7.txt` |
| A7 and B1 off | 228 / 254 | 311 / 417 | 37 | 26 | `..._rescore_without-a7_without-b1.txt` |
| Labels before A8 (current code) | 239 / 254 | 316 / 417 | 26 | 28 | `..._rescore_before-a8-labels.txt` |

- **B1:** 11 more red replies reach red; 1 fewer right message; 2 more over-triaged rows.
- **A7:** 5 more right messages (fewer 911 baby messages on a guess); no change in red caught.
- **A8:** with the corrected labels, 1 fewer row counts as right: the code was not changed for it.

Elyshia's set alone (347 rows, 211 red):

| | Red reaching red | Right message, all rows | Right message, red rows |
|---|---|---|---|
| Round 3 (`catch_rate_2026-12-06_granite4.1-8b_2.txt`, labels before A8) | 152 / 211 | 233 / 347 | |
| Round 4, labels before A8 | 196 / 211 | 254 / 347 | |
| Round 4, labels after A8 | 196 / 211 | 253 / 347 | 148 / 211 |

Rules alone before and after A9 (typos): `a9_typos_rules_only_round4.md`.
