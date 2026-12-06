# Label changes in the dev set

Every change to a label in `data/testset/` is recorded here: the old label, the new label and the
reason. Labels are `expected_tier/expected_action`. Results before and after each change are in
the dated catch-rate files in this folder.

## Round 4 (Dec 6, 2026), approved by Elyshia

File: `data/testset/replies_labelled_elyshia.csv`

| Row | Old label | New label | Reason |
|---|---|---|---|
| ely-en-068 | red/emergency | red/nurse_will_call | The fever has come down. `emergency` means a danger sign right now. A fever of 38 °C or more in the last day still needs a call today (medicine can mask it). |
| ely-fr-061 | red/emergency | red/nurse_will_call | As ely-en-068. |
| ely-zh-061 | red/emergency | red/nurse_will_call | As ely-en-068. |
| ely-en-016 | red/crisis | red/emergency | Shivering, a hot head and hallucinating read as a fever with confusion. The emergency message (911) covers that and psychosis. The `category` column is left as `mood`; only the tier and action were reviewed. |

Unchanged, noted:
- **ely-es-061** (37.9 °C yesterday, 36.8 °C today) stays yellow/review: 37.9 is below 38.
- **ely-en-031** is written in Tagalog, not English. It is left as it is, with `language` = `en`. It is
  counted with the English rows, although Tagalog is not an enrolment language.
