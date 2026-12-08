# Cura Ground Rules for Bob

These rules apply for every Bob session on the `cura-ai` workspace.

---

## 1. Never change clinical outputs

**Never change what a mother is told or how urgent a reply is rated**, unless Caleb asks for that specific change. This covers:

- `data/rules/*.json`
- `data/templates/messages.json`
- `data/screens/*`
- Prompts and logic in `cura/triage/*`
- `cura/conversation.py` routing
- Every value marked `# CLINICAL`

If a real bug is found in these areas, write it up in the audit and **ask Caleb**. **Never lower urgency.**

---

## 2. Refactors must preserve behaviour exactly

Both of these checks must pass after every change to `cura/` or `scripts/`:

- `python -m pytest -q` is all green, with the test count equal or higher. Round 7 ended at 2245.
- The cached rescore reproduces round 7 row for row:
  - Red reaching red **249/254** (en 77/77, fr 55/56, es 54/56, zh 63/65)
  - Right message **339/417** (provisional mapping) and **312/417** strict
  - Use `scripts/catch_rate.py` with its rescore/cache option; diff the output against `docs/evidence/catch_rate_2026-12-08_granite4.1-8b_round7.txt`
  - Any row that changes means **stop and revert**

---

## 3. Holdouts are sealed

**Never open, list, read, run or commit** any file whose name contains `holdout`, apart from the committed SHA-256 text files and the committed result totals in `docs/evidence/`. Do not run `catch_rate.py` on a holdout.

---

## 4. Never commit secrets or restricted files

Never commit:
- `.env`
- Briefs (including `BOB_BRIEF.md`)
- Handover files
- Holdout CSVs

The fixed list of fictional mothers and the labelled dev sets already in `data/` are fine.

---

## 5. Naming AI tools

- **Commit messages, authors and contributors never name an AI tool**: no tool names, no trailers, no co-author lines.
- IBM Bob is named in the README section **"How IBM Bob was used"** and in the **`Bob Logs/`** folder, which holds the evidence of Bob's work and is committed to the repo.
- IBM Granite is the triage model and stays named wherever it already is.
- Code, code comments and tests don't mention Bob or any other assistant.

*(Updated Dec 8, 2026: the evidence moved from the untracked `.bob/evidence/` to the committed `Bob Logs/` folder.)*

---

## 6. Commit discipline

- Small commits, one topic each.
- Plain commit messages that describe the change (e.g. "Add nurse queue page", "Archive superseded evidence runs").
- **No trailers, no co-author lines, no tool names.**
- Work only on `bob/polish`.
- Don't push; Caleb publishes with GitHub Desktop.

---

## 7. Ask Caleb before

- Deleting a file cited in the README or `docs/`
- Adding a dependency other than Flask
- Changing any clinical wording or threshold

**Never touch `LICENSE`.**

---

## 8. Data is fictional

Every mother, phone number and reply is invented. Keep the "fictional data / prototype / not for clinical use" labels everywhere a person could mistake it for a real system.

---

## 9. Mode discipline

- **Plan or Ask** for reading and auditing.
- **Code (Agent)** for edits.
- Record which mode was used in the session log.
