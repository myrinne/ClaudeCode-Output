# Daily Recap

Every evening at 20.00 (or as soon as the laptop is on, if it was off at 20.00) this job writes a recap of the day into `ClaudeCode Vault\Daily\YYYY-MM-DD.md`, adds the important bits to the right vault notes, and sets reminders.

## How it works (plain words)

1. **Collect.** A script gathers what happened that day:
   - your Claude Code sessions (your requests and Claude's final answers),
   - git commits,
   - files you changed in OneDrive Documents, Downloads and Desktop,
   - laptop activity from **ActivityWatch** (which app/window was active and for how long; it ignores time away from the keyboard).
2. **Think.** Claude reads that digest plus your Brain dump. It can only *read* the vault. It answers with a plan: summary, decisions, open loops, projects touched, top 3 for tomorrow, where to file new information, and dated reminders.
3. **Write.** The script (not Claude) writes the plan:
   - **Daily note:** fills Summary, Meetings, Decisions, Open loops, Projects touched, Knowledge, Top 3, plus two new sections at the bottom: *Activity (ActivityWatch)* and *Vault updates (auto)*. Its text sits between hidden `<!-- ai-recap -->` markers, so a rerun replaces only its own text. **Brain dump and Daily log are never touched.**
   - **Other notes:** only *adds* short dated lines (`- 2026-12-13: ... ([[2026-12-13]])`) under a heading, or creates a note that does not exist yet (max 5 per night). It never deletes or rewrites existing text. Identity, Daily (other days), Templates, Archive, Attachments, Reference and `#airestricted` notes are off-limits. Every change is listed in *Vault updates (auto)*.
   - **Backups:** every note is copied to `%LOCALAPPDATA%\DailyRecap\backups\<date>\` before it is changed.
4. **Remind.** Dated tasks become reminders:
   - Windows notification at **20.00 the evening before** and **07.00 on the day** (checked every 30 min and at login; a missed one shows when you next log in),
   - a private **Google Calendar** event at 08.00 on the due date with popups 12 hours before and at the start (reaches your phone).

Patient privacy: the recap uses counts for clinical batches, never patient full names or NRM. Digests, plans, logs, backups and reminders stay in `%LOCALAPPDATA%\DailyRecap` (never in this public repo).

## Everyday use

| Want to | Do |
|---|---|
| Recap a day now (writes to vault) | `python daily_recap.py run --date 2026-12-13` |
| Preview only (writes nothing to vault) | `python daily_recap.py run --date 2026-12-13 --dry-run` → `%LOCALAPPDATA%\DailyRecap\preview\` |
| See the raw digest | `python daily_recap.py collect --date 2026-12-13` |
| Switch nightly task to live / preview | `powershell -ExecutionPolicy Bypass -File install_tasks.ps1 -Mode live` (or `-Mode dryrun`) |
| Turn it off | `powershell -ExecutionPolicy Bypass -File install_tasks.ps1 -Remove` |
| Check what happened | `%LOCALAPPDATA%\DailyRecap\logs\YYYY-MM.log` |
| Undo a vault change | copy the file back from `%LOCALAPPDATA%\DailyRecap\backups\<date>\` |

Scheduled tasks (Task Scheduler, run only while you are logged in): **Daily Recap - 20.00** and **Daily Recap - Reminders**.

## Behaviour details

- **Missed days:** the job remembers when it last ran. If the laptop was off for a few days it recaps each missed day (up to 7) the next time it runs.
- **Late work:** at 20.00 it recaps the day so far. Work after 20.00 is added to that same day's note at the next run (the note is rebuilt; only new items are routed to other notes).
- **Failure:** you get a "Daily Recap gagal" notification and the log has the reason. It does not retry by itself; the next scheduled run tries again from where it stopped.
- **Cost:** one Claude call per day (plus a small one when there are new reminders), counted against your Claude plan.
- **Not covered:** claude.ai web/phone chats, WhatsApp, anything on your phone. ActivityWatch only knows window titles, not what is inside documents.

## Files

| File | Role |
|---|---|
| `daily_recap.py` | everything: collect, call Claude, write notes, reminders, notifications |
| `recap_prompt.md` | instructions Claude follows when making the plan (edit to change style/rules) |
| `calendar_prompt.md` | instructions for creating Google Calendar events |
| `install_tasks.ps1` | registers/removes the two scheduled tasks |

Requirements: Python 3 (standard library only), Claude Code CLI logged in, ActivityWatch (`winget install ActivityWatch.ActivityWatch`, starts at login), Google Calendar connector on claude.ai.
