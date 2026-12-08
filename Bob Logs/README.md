# Bob Logs

Evidence of how IBM Bob was used to develop Cura. Development began on December 4, 2026, during the IBM Bob outage; IBM Bob joined the project on December 8 when the issues were resolved.

| Path | What it is |
|---|---|
| `SESSION_LOG.md` | One line per Bob session: date, mode, task, commits, link to the session file |
| `sessions/` | One file per session, written by Bob: goal, what it read, decisions, files changed, commands run, commits |
| `AUDIT.md` | Bob's read-only audit of the repository (Phase 1): consistency, logic, code quality and file clean-up findings |
| `exports/` | Full task transcripts exported from IBM Bob ("Export Current Task") |
| `screenshots/` | Screenshots of IBM Bob at work |
| `rules/` | The custom rules Bob followed in this project (copied from the workspace's `.bob/rules/`) |

The commits Bob made are on the `bob/polish` branch and are listed in `SESSION_LOG.md` and in each session file.
