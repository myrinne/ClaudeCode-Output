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

## Morning brief (07.00)

Every morning (or as soon as the laptop is on) Claude checks **Google Calendar** (next 14 days), **Gmail** (last 2 days, plus a search for each thing you are waiting for), **Google Drive** (files changed in the last 2 days) and your recent daily notes. It writes two short paragraphs in a **## Morning brief** section at the top of today's daily note, with clickable links (📧 email, 📅 event, 📄 Drive file, 🗒 vault note), deadline countdowns, what is still missing, and up to 3 tasks Claude can do for you today. A Windows notification shows the most important point; click it to open the note in Obsidian. Claude only reads these services; it sends and changes nothing there.

## Recurring reminders (rules)

`%LOCALAPPDATA%\DailyRecap\rules.json` holds recurring reminders that the Reminders task checks every 30 minutes (each fires at most once a day, from its `hour`). Two kinds:

- `weekly_pptx_check`: on one weekday, counts the slides in a pptx and only asks when the slide for the current week is still missing (used for the stase mandiri weekly report: Wednesday 09.00).
- `daily_until`: every day from `from` to `until` (used for the final stase report countdown).

The morning brief also reads these rules and mentions the ones that apply today. To add or end a reminder, edit `rules.json` (or ask Claude).

## Everyday use

| Want to | Do |
|---|---|
| Apply an approved preview exactly (no new Claude call) | `python daily_recap.py run --date 2026-12-13 --plan "%LOCALAPPDATA%\DailyRecap\plans\<file>.json"` |
| Force a catch-up run now | `python daily_recap.py run --force` |
| Recap a day now (writes to vault) | `python daily_recap.py run --date 2026-12-13` |
| Preview only (writes nothing to vault) | `python daily_recap.py run --date 2026-12-13 --dry-run` → `%LOCALAPPDATA%\DailyRecap\preview\` |
| Morning brief now | `python daily_recap.py brief --force` (preview: add `--dry-run`) |
| See the raw digest | `python daily_recap.py collect --date 2026-12-13` |
| Switch nightly task to live / preview | `powershell -ExecutionPolicy Bypass -File install_tasks.ps1 -Mode live` (or `-Mode dryrun`) |
| Turn it off | `powershell -ExecutionPolicy Bypass -File install_tasks.ps1 -Remove` |
| Check what happened | `%LOCALAPPDATA%\DailyRecap\logs\YYYY-MM.log` |
| Undo a vault change | copy the file back from `%LOCALAPPDATA%\DailyRecap\backups\<date>\` |

Scheduled tasks (Task Scheduler, run only while you are logged in): **Daily Recap - 20.00**, **Daily Recap - Morning brief** (07.00) and **Daily Recap - Reminders**.

## Behaviour details

- **Notifications are always in English** (her choice, 2026-12-13); note content stays mixed Indonesian/English.
- **Notification look:** they come from "Daily Recap" (its own name and icon, registered under `HKCU\Software\Classes\AppUserModelId\Lychnos.DailyRecap`), with a round colour icon per type: purple moon = evening recap, orange sun = morning brief, teal bell = reminder, red warning = failure or missed. Buttons: **Open recap / Open brief / Open note** and **Dismiss**; reminders also have a **Snooze** choice (15 min, 1 h, 4 h, tomorrow). Icons are drawn once into `%LOCALAPPDATA%\DailyRecap\icons` (delete the folder to redraw). Preview them with `python daily_recap.py test-toast` (or `--kind recap|brief|reminder`).

- **Laptop off or asleep at 20.00 / 07.00:** the tasks also start when you log in or unlock the laptop. The script checks what was missed and runs it right away; if nothing was missed it exits in a second. When a recap or brief is ready you get a notification; click it to open the result.
- **Missed days:** the job remembers when it last ran. If the laptop was off for a few days it recaps each missed day (up to 7) the next time it runs.
- **Late work:** at 20.00 it recaps the day so far. Work after 20.00 is added to that same day's note at the next run (the note is rebuilt; only new items are routed to other notes).
- **Failure:** you get a "Daily Recap failed" notification and the log has the reason. It does not retry by itself; the next scheduled run tries again from where it stopped.
- **Cost:** one Claude call per day (plus a small one when there are new reminders), counted against your Claude plan.
- **Not covered:** claude.ai web/phone chats, WhatsApp, anything on your phone. ActivityWatch only knows window titles, not what is inside documents.

## Files

| File | Role |
|---|---|
| `daily_recap.py` | everything: collect, call Claude, write notes, reminders, notifications |
| `recap_prompt.md` | instructions Claude follows when making the plan (edit to change style/rules) |
| `brief_prompt.md` | instructions for the morning brief (style, sources, links) |
| `calendar_prompt.md` | instructions for creating Google Calendar events |
| `install_tasks.ps1` | registers/removes the two scheduled tasks |

Requirements: Python 3 (standard library only), Claude Code CLI logged in, ActivityWatch (`winget install ActivityWatch.ActivityWatch`, starts at login), Google Calendar connector on claude.ai.
