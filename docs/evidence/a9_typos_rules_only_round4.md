# Round 4, A9: typos and texting forms, rules alone

Every dev-set row (data/testset/replies_labelled*.csv, 450 rows in all languages, after the A8 label
changes) run through the rules alone (no model), before A9 (commit 5b89023) and after it (b000ac9).

| | Red replies reaching red | Right message (all rows) | Over-triaged rows |
|---|---|---|---|
| Before A9 | 107 / 277 | 218 / 450 | 3 |
| After A9 | 110 / 277 | 221 / 450 | 3 |

Rows A9 newly catches:

| Row | Expected | Before | After |
|---|---|---|---|
| audit43 (pinyin, self-harm) | red/crisis | green/none | red/crisis |
| ely-en-027 (texting, baby won't wake) | red/baby_emergency | green/none | red/baby_emergency |
| ely-zh-025 (pinyin, baby breathing and lips) | red/baby_emergency | green/none | red/baby_emergency |

New false alarms: none.

Dropped or narrowed because of a false alarm: the first version let a variant add any finding,
including a negated one. A green row ("no fevr no bleedin ...") then read as a negated fever and
bleeding and became yellow. A variant now adds only a red finding (a danger sign that is not
negated, a crisis, a baby emergency or abuse); the row is green again. No variant was dropped.

Variants added (data/rules/spelling_variants.json):

| | Token forms | Phrase forms | Fuzzy keywords (7+ letters, 1 edit) |
|---|---|---|---|
| English | 23 | 1 ("want to dye", not before "my hair" and the like) | 13 |
| French | 11 | 0 | 9 |
| Spanish | 14 | 0 | 9 |
| Pinyin | 4 patterns (in emergency_phrases.json) | | |

Plus repeated letters (3 or more become 2, and 1) and 14 real words never corrected by the fuzzy layer
(breeding, blending, painted, stollen ...). One Chinese pattern was added too ("宝宝 ... 呼吸不对"), so the
pinyin is not stricter than the characters.
