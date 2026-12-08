# docs/evidence — file index

Files at the top level are cited in `README.md` or `docs/pipeline.md`.
Superseded runs and intermediate ablations are in `archive/`.
The Granite answer cache is in `cache/` (gitignored; needed for local rescore).

## Active evidence files

| File | What it shows | Used in |
|---|---|---|
| [`catch_rate_2026-12-08_granite4.1-8b_round7.txt`](catch_rate_2026-12-08_granite4.1-8b_round7.txt) | Round 7 — fresh live Granite run on the full dev set (450 rows) | README "Round 7" fresh-run link |
| [`catch_rate_2026-12-08_granite4.1-8b_round7_review_rescore.txt`](catch_rate_2026-12-08_granite4.1-8b_round7_review_rescore.txt) | Round 7 — **canonical**: review phrases re-scored on the same Granite answers; numbers in README round-7 table | README "Round 7" evidence link |
| [`catch_rate_2026-12-08_granite4.1-8b_round7_postcompact_rescore.txt`](catch_rate_2026-12-08_granite4.1-8b_round7_postcompact_rescore.txt) | Round 7 — rescore after cache compaction; confirms compact() preserved all answers | Internal verification; matches review_rescore row for row |
| [`catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt`](catch_rate_2026-12-07_granite4.1-8b_sealed_replies_holdout2.txt) | Second sealed holdout (300 replies) scored once on round-6 code | README headline claim (94%) |
| [`catch_rate_2026-12-06_granite4.1-8b_sealed_replies_holdout.txt`](catch_rate_2026-12-06_granite4.1-8b_sealed_replies_holdout.txt) | First sealed holdout (100 replies) scored once on round-5 code | README "First sealed holdout" table |
| [`catch_rate_2026-12-06_granite4.1-8b_round6_final.txt`](catch_rate_2026-12-06_granite4.1-8b_round6_final.txt) | Round 6 — final dev-set run; language-breakdown table in README | README "All dev rows by language (round 6)" table |
| [`catch_rate_2026-12-06_granite4.1-8b_round5.txt`](catch_rate_2026-12-06_granite4.1-8b_round5.txt) | Round 5 — dev-set run; comparison row in README round-6 table | README "All dev rows by language" footnote |
| [`holdout2_sha256.txt`](holdout2_sha256.txt) | SHA-256 of the second holdout CSV, committed before the file entered the repo | README second holdout integrity claim |
| [`holdout_sha256.txt`](holdout_sha256.txt) | SHA-256 of the first holdout CSV | README first holdout integrity claim |
| [`round5_granite_diff.md`](round5_granite_diff.md) | Rules alone vs Granite alone vs both, round 5, Elyshia's rows | README "Rules alone, Granite alone, and both" table |
| [`label_changes.md`](label_changes.md) | Log of four label corrections | README "How the rows were written" footnote |
| [`demo_run_2026-12-08_granite4.1-8b_round7_1.txt`](demo_run_2026-12-08_granite4.1-8b_round7_1.txt) | Round 7 demo run 1 of 3 (all three same outcome) | README demo runs claim |
| [`demo_run_2026-12-08_granite4.1-8b_round7_2.txt`](demo_run_2026-12-08_granite4.1-8b_round7_2.txt) | Round 7 demo run 2 of 3 | README demo runs claim |
| [`demo_run_2026-12-08_granite4.1-8b_round7_3.txt`](demo_run_2026-12-08_granite4.1-8b_round7_3.txt) | Round 7 demo run 3 of 3 | README demo runs claim |
| [`check_2026-12-06_granite4.1-8b_round4_warm_x10.txt`](check_2026-12-06_granite4.1-8b_round4_warm_x10.txt) | 10 warm `cura.demo check` calls, round-4 prompt: median 4.3 s (range 4.3–8.0 s) | README timing paragraph (4.3 s / round-4) |
| [`check_2026-12-06_granite4.1-8b_round5_warm_x10_battery.txt`](check_2026-12-06_granite4.1-8b_round5_warm_x10_battery.txt) | 10 warm `cura.demo check` calls, round-5 prompt, on battery: median 14.7 s (range 13.6–16.2 s) | README timing paragraph (14.7 s / round-5 battery) |

**Cold-start figures (16.9 s and 38.3 s) in the README timing paragraph have no evidence file.** See open question below.

## archive/

Intermediate runs, ablations and superseded evidence. Full history is in git.

| File | What it shows |
|---|---|
| `rescore_effects_round4.md` | Round 4 B3 ablation summary: effect of B1 (danger-sign floor), A7 (baby 911 quote), A8 (label corrections) |
| `a9_typos_rules_only_round4.md` | Round 4 typos ablation: rules alone before and after A9 (typo phrase lists) |
| `b2_hero_check_round4.md` | Round 4 B3 step 2: prompt batch B2 and demo stories; why translate-first order was reverted |
| `catch_rate_2026-12-06_granite4.1-8b_2.txt` | Round 3 run on Elyshia's set (labels before A8) — cited in `rescore_effects_round4.md` |
| `catch_rate_2026-12-06_granite4.1-8b_round4.txt` | Round 4 live run — filled the original cache |
| `catch_rate_2026-12-06_granite4.1-8b_rescore.txt` | Round 4 rescore (all changes on) |
| `catch_rate_2026-12-06_granite4.1-8b_rescore_without-b1.txt` | Round 4 ablation: B1 off |
| `catch_rate_2026-12-06_granite4.1-8b_rescore_without-a7.txt` | Round 4 ablation: A7 off |
| `catch_rate_2026-12-06_granite4.1-8b_rescore_without-a7_without-b1.txt` | Round 4 ablation: A7 and B1 off |
| `catch_rate_2026-12-06_granite4.1-8b_rescore_before-a8-labels.txt` | Round 4 rescore with pre-A8 labels |
| `catch_rate_2026-12-06_granite4.1-8b.txt` | Pre-round-4 run |
| `catch_rate_2026-12-06_granite4.1-8b_round6.txt` | Round 6 intermediate run (not final) |
| `catch_rate_2026-12-06_granite4.1-8b_round6_rules_on_round5_answers.txt` | Round 6 intermediate: round-5 Granite answers with round-6 rules |
| `catch_rate_2026-12-06_granite4.1-8b_round6a_without-r6_baby_quote.txt` | Round 6 ablation: baby-quote check off |
| `catch_rate_2026-12-06_granite4.1-8b_round6a_without-r6_check.txt` | Round 6 ablation: self-harm check off |
| `catch_rate_2026-12-06_granite4.1-8b_round6a_without-r6_nurse_today.txt` | Round 6 ablation: needs_nurse_today off |
| `catch_rate_2026-12-06_granite4.1-8b_round6a_yes-no-check.txt` | Round 6 self-harm check v1 (yes/no) — 16 false positives |
| `check_2026-12-06_granite4.1-8b.txt` | Old check output |
| `check_2026-12-06_granite4.1-8b_round3.txt` | Round 3 check output |
| `check_2026-12-06_granite4.1-8b_round4_b2full_x10.txt` | Round 4 B2 full prompt: 10 warm checks (linked in `b2_hero_check_round4.md`) |
| `demo_run_2026-12-06_granite4.1-8b_1.txt` | Pre-round-4 demo run 1 |
| `demo_run_2026-12-06_granite4.1-8b_2.txt` | Pre-round-4 demo run 2 |
| `demo_run_2026-12-06_granite4.1-8b_3.txt` | Pre-round-4 demo run 3 |
| `demo_run_2026-12-06_granite4.1-8b_round3_1.txt` | Round 3 demo run 1 |
| `demo_run_2026-12-06_granite4.1-8b_round3_2.txt` | Round 3 demo run 2 |
| `demo_run_2026-12-06_granite4.1-8b_round3_3.txt` | Round 3 demo run 3 |
| `demo_run_2026-12-06_granite4.1-8b_round4_1.txt` | Round 4 demo run 1 |
| `demo_run_2026-12-06_granite4.1-8b_round4_2.txt` | Round 4 demo run 2 |
| `demo_run_2026-12-06_granite4.1-8b_round4_3.txt` | Round 4 demo run 3 |
| `demo_run_2026-12-06_granite4.1-8b_round4_b2full.txt` | Round 4 B2 full prompt demo run (linked in `b2_hero_check_round4.md`) |
| `demo_run_2026-12-06_granite4.1-8b_round5_1.txt` | Round 5 demo run 1 |
| `demo_run_2026-12-06_granite4.1-8b_round5_2.txt` | Round 5 demo run 2 |
| `demo_run_2026-12-06_granite4.1-8b_round5_3.txt` | Round 5 demo run 3 |
| `demo_run_2026-12-06_granite4.1-8b_round6_1.txt` | Round 6 demo run 1 |
| `demo_run_2026-12-06_granite4.1-8b_round6_2.txt` | Round 6 demo run 2 |
| `demo_run_2026-12-06_granite4.1-8b_round6_3.txt` | Round 6 demo run 3 |

## Open question

**Cold-start timing (README line 217):** "A cold start takes longer (16.9 s and 38.3 s measured)." These figures have no evidence file. Options:
- **Re-measure**: run `python -m cura.demo check` twice from a cold Ollama (after `ollama stop`), save the output as `check_2026-12-08_granite4.1-8b_cold_x2.txt`, and link it.
- **Remove**: drop the sentence or replace it with a note that cold-start times vary by hardware.

Please decide and let Bob know.
