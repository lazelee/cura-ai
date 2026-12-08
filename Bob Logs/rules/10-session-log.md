# Session Logging Rule

At the end of every task (and whenever Caleb says "log it"), write a session log file and register it in the index.

## File naming

```
Bob Logs/sessions/YYYY-MM-DD_HHMM_<short-slug>.md
```

Use Toronto time (Eastern Time). The short slug describes the task in 2–4 words with hyphens (e.g. `phase0-setup`, `phase1-audit`, `queue-page`).

## Index

After writing the session file, add one line to `Bob Logs/SESSION_LOG.md`:

```
YYYY-MM-DD HH:MM | <mode(s)> | <task summary> | <commit hashes or "none"> | sessions/YYYY-MM-DD_HHMM_<slug>.md
```

## Session file contents

Each session file must contain:

1. **Date and time** (Toronto time)
2. **Bob mode(s)** used
3. **Goal** — Caleb's request, summarized
4. **What I read** — files opened, functions inspected
5. **Decisions and why** — choices made and the reasoning
6. **Files changed** — list with brief description of each change
7. **Commands run and results** — test count, rescore check output, any errors
8. **Commits** — hashes and messages (or "none")
9. **Open questions for Caleb** — anything that needs a decision
10. **Bobcoins before → after** — if Caleb provided the figures

## Where evidence goes

Everything goes in the committed `Bob Logs/` folder: session files in `Bob Logs/sessions/`, task exports in `Bob Logs/exports/`, screenshots in `Bob Logs/screenshots/`, the audit in `Bob Logs/AUDIT.md`. Commit the log files with a plain message that doesn't name Bob (for example "Add session log for the test console").

## Constraints

- No secrets
- Nothing from holdout files
- No `.env` contents
- No team names beyond what's already in `LICENSE`
