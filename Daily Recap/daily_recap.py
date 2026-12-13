"""Daily Recap: nightly summary of the day into the Obsidian vault.

Subcommands
  run      [--date YYYY-MM-DD] [--dry-run] [--no-calendar]   nightly job (Task Scheduler, 20:00)
  collect  --date YYYY-MM-DD                                 print the raw digest (debug)
  brief    [--date D] [--dry-run] [--force] [--no-calendar]  07:00 morning brief at the top of today's note
  notify                                                     show due reminders as Windows toasts
  test-toast [--kind recap|brief|reminder]                   show sample toasts

Design
  * Claude never writes to the vault. It reads the day's digest (read-only tools) and
    returns a JSON plan. This script applies the plan:
      - daily note: only text between <!-- ai-recap:start/end --> markers changes;
        Brain dump and Daily log are never touched.
      - other notes: add-only (append lines under a heading, or create a note that does
        not exist yet). Every touched file is backed up first.
  * Private material (digests, logs, backups, reminders) lives in %LOCALAPPDATA%\\DailyRecap,
    never in the git repo (the repo is public).
Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path

# ----------------------------------------------------------------------------- config
HOME = Path.home()
DOCS = HOME / "OneDrive" / "Documents"
VAULT = DOCS / "ClaudeCode Vault"
OUTPUT_REPO = DOCS / "ClaudeCode Output"
STATE = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData" / "Local")) / "DailyRecap"
CLAUDE = HOME / ".local" / "bin" / "claude.exe"
PROMPT_FILE = Path(__file__).with_name("recap_prompt.md")
CAL_PROMPT_FILE = Path(__file__).with_name("calendar_prompt.md")
BRIEF_PROMPT_FILE = Path(__file__).with_name("brief_prompt.md")
BRIEF_HEADING = "## Morning brief"
BRIEF_TOOLS = [
    "Read", "Glob", "Grep",
    "mcp__claude_ai_Google_Calendar__list_events", "mcp__claude_ai_Google_Calendar__search_events",
    "mcp__claude_ai_Google_Calendar__get_event",
    "mcp__claude_ai_Gmail__search_threads", "mcp__claude_ai_Gmail__get_thread", "mcp__claude_ai_Gmail__get_message",
    "mcp__claude_ai_Google_Drive__search_files", "mcp__claude_ai_Google_Drive__list_recent_files",
    "mcp__claude_ai_Google_Drive__get_file_metadata", "mcp__claude_ai_Google_Drive__read_file_content",
]
AW_URL = "http://localhost:5600/api/0"
RECAP_HOUR = 20                 # the nightly run covers the day up to this hour
EVENING_HOUR, MORNING_HOUR = 20, 7
JOB_MARKER = "DAILY-RECAP-JOB"  # first words of every prompt this script sends; excluded from digests
CLAUDE_TIMEOUT = 25 * 60
MAX_DIGEST_CHARS = 150_000
MAX_ACTIONS, MAX_NEW_NOTES = 25, 5
GIT_EXTRA_ROOTS = [Path("C:/dev")]
PRUNE_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages", ".obsidian",
              ".trash", ".claude", "dist", "build", ".next", "logs", "tmp", "cache", ".cache"}
ROUTE_ALLOWED_TOP = {"Projects", "People", "Areas", "Decisions", "Meetings", "Knowledge", "MOC", "Inbox"}
INDEX_TOP = ROUTE_ALLOWED_TOP | {"Reference"}

AI_START, AI_END = "<!-- ai-recap:start -->", "<!-- ai-recap:end -->"
SECTION_HEADINGS = {           # JSON key -> daily-note heading (from Templates/Template_Daily.md)
    "summary": "## Summary",
    "meetings": "## Meetings / discussions",
    "decisions": "## Decisions / signals",
    "open_loops": "## Open loops",
    "projects_touched": "## Projects touched",
    "knowledge": "## Knowledge / links",
    "top3": "## Top 3 for tomorrow",
}
ACTIVITY_HEADING = "## Activity (ActivityWatch)"
UPDATES_HEADING = "## Vault updates (auto)"
PLACEHOLDER_RES = [re.compile(p) for p in (
    r"^-\s*\[ \]\s*$", r"^\[\[\s*\]\]$", r"^\d\.\s*$", r"^-\s*$",
    r"^-\s*\*\*\[Time / meeting\]:\*\*\s*$", r"^-\s*(Attendees|Key points|Decisions|Action items):\s*$")]

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOCAL_TZ = datetime.now().astimezone().tzinfo


# ----------------------------------------------------------------------------- helpers
def now() -> datetime:
    return datetime.now().astimezone()


def day_bounds(d: date) -> tuple[datetime, datetime]:
    start = datetime.combine(d, time(0), LOCAL_TZ)
    return start, start + timedelta(days=1)


def log(msg: str) -> None:
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    line = f"{now():%Y-%m-%d %H:%M:%S} {msg}"
    with open(STATE / "logs" / f"{now():%Y-%m}.log", "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    try:
        print(line)
    except Exception:
        pass


def fmt_dur(seconds: float) -> str:
    m = int(round(seconds / 60))
    return f"{m // 60}j{m % 60:02d}m" if m >= 60 else f"{m}m"


def read_text(p: Path) -> str:
    with open(p, encoding="utf-8", errors="replace", newline="") as fh:
        return fh.read()


def write_atomic(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".recap-tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, p)


def is_restricted(text: str) -> bool:
    return "#airestricted" in text[:3000]


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(p: Path, data) -> None:
    write_atomic(p, json.dumps(data, ensure_ascii=False, indent=2))


# ----------------------------------------------------------------------------- collectors
_SYS_RE = re.compile(r"<(system-reminder|local-command-stdout|command-message)>.*?</\1>", re.S)


def _clean_user_text(content) -> str:
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return ""
        text = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    else:
        return ""
    text = _SYS_RE.sub("", text).strip()
    if not text or text.startswith(("Caveat:", "[SYSTEM NOTIFICATION", "<task-notification>", JOB_MARKER)):
        return ""
    return text


def _short(text: str, n: int) -> str:
    text = re.sub(r"\n{3,}", "\n\n", text.strip())
    return text if len(text) <= n else text[:n].rstrip() + " [...]"


def collect_sessions(d: date, since: datetime) -> tuple[list[dict], int]:
    start, end = day_bounds(d)
    sessions = []
    for f in (HOME / ".claude" / "projects").glob("*/*.jsonl"):
        if "ClaudeCode-Vault" in f.parent.name:      # this job's own runs (cwd = vault)
            continue
        try:
            if datetime.fromtimestamp(f.stat().st_mtime, LOCAL_TZ) < start:
                continue
        except OSError:
            continue
        turns, cwd, cur = [], None, None
        try:
            fh = open(f, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if '"type":"user"' not in line and '"type":"assistant"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if (e.get("isSidechain") or e.get("isMeta") or e.get("isCompactSummary")
                        or e.get("isVisibleInTranscriptOnly") or not e.get("timestamp")):
                    continue
                ts = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).astimezone(LOCAL_TZ)
                if not (start <= ts < end):
                    continue
                cwd = cwd or e.get("cwd")
                content = (e.get("message") or {}).get("content")
                if e["type"] == "user":
                    text = _clean_user_text(content)
                    if text:
                        cur = {"time": ts, "prompt": text, "answer": "", "results": []}
                        turns.append(cur)
                elif cur is not None and isinstance(content, list):
                    for b in content:
                        if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip():
                            cur["answer"] = b["text"]
                            cur["results"] += re.findall(r"^(?:result|failed|needs input):.*$", b["text"], re.M)
        if not turns:
            continue
        label = "?"
        if cwd:
            m = re.search(r"\\\.claude\\worktrees\\([^\\]+)", cwd)
            label = f"worktree {m.group(1)}" if m else Path(cwd).name
        sessions.append({"label": label, "cwd": cwd, "turns": turns})
    sessions.sort(key=lambda s: s["turns"][0]["time"])
    new_turns = sum(1 for s in sessions for t in s["turns"] if t["time"] >= since)
    return sessions, new_turns


def render_sessions(sessions: list[dict], since: datetime, answer_chars: int) -> str:
    out = []
    for s in sessions:
        t0, t1 = s["turns"][0]["time"], s["turns"][-1]["time"]
        out.append(f"\n### Session: {s['label']} ({t0:%H:%M}-{t1:%H:%M}, {len(s['turns'])} prompts)")
        for t in s["turns"]:
            tag = "[NEW] " if t["time"] >= since else ""
            out.append(f"- {tag}{t['time']:%H:%M} USER: {_short(t['prompt'], 900)}")
            if t["answer"]:
                out.append(f"  CLAUDE (final): {_short(t['answer'], answer_chars)}")
            for r in t["results"][-2:]:
                out.append(f"  OUTCOME: {_short(r, 300)}")
    return "\n".join(out)


def _git_repos() -> list[Path]:
    repos = [OUTPUT_REPO] if (OUTPUT_REPO / ".git").exists() else []
    for root in GIT_EXTRA_ROOTS:
        if root.is_dir():
            repos += [p for p in root.iterdir() if (p / ".git").exists()]
    return repos


def collect_git(d: date, since: datetime) -> tuple[list[str], int]:
    start, end = day_bounds(d)
    lines, seen, new = [], set(), 0
    for repo in _git_repos():
        try:
            r = subprocess.run(["git", "-C", str(repo), "log", "--all", f"--since={start.isoformat()}",
                                f"--until={end.isoformat()}", "--date=iso-strict", "--format=%ad|%h|%s"],
                               capture_output=True, text=True, encoding="utf-8", timeout=60, creationflags=NO_WINDOW)
        except Exception:
            continue
        for row in r.stdout.splitlines():
            try:
                ad, h, subj = row.split("|", 2)
            except ValueError:
                continue
            if h in seen:
                continue
            seen.add(h)
            ts = datetime.fromisoformat(ad).astimezone(LOCAL_TZ)
            is_new = ts >= since
            new += is_new
            lines.append(f"- {'[NEW] ' if is_new else ''}{ts:%H:%M} [{repo.name}] {subj}")
    return sorted(lines, key=lambda x: x.replace("[NEW] ", "")), new


def collect_files(d: date, since: datetime) -> tuple[list[str], int]:
    start, end = day_bounds(d)
    lo, hi = start.timestamp(), end.timestamp()
    hits = []
    roots = [DOCS, HOME / "Downloads", HOME / "Desktop"]
    for root in roots:
        if not root.is_dir():
            continue
        shallow = root != DOCS
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [] if shallow else [n for n in dirnames if n not in PRUNE_DIRS and not n.startswith("~")]
            for fn in filenames:
                if fn.startswith(("~$", ".")) or fn.endswith((".tmp", ".recap-tmp")):
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    mt = os.stat(p).st_mtime
                except OSError:
                    continue
                if lo <= mt < hi:
                    hits.append((mt, p))
    hits.sort()
    groups: dict[str, list] = {}
    for mt, p in hits:
        groups.setdefault(os.path.dirname(p), []).append((mt, p))
    lines, new = [], sum(1 for mt, _ in hits if mt >= since.timestamp())
    for folder, items in groups.items():
        rel = os.path.relpath(folder, HOME)
        names = []
        for mt, p in items[:12]:
            tag = "[NEW] " if mt >= since.timestamp() else ""
            names.append(f"{tag}{datetime.fromtimestamp(mt):%H:%M} {os.path.basename(p)}")
        more = f" (+{len(items) - 12} more)" if len(items) > 12 else ""
        lines.append(f"- {rel}: " + "; ".join(names) + more)
    return lines[:150], new


def _aw_query(periods: list[tuple[datetime, datetime]], query: list[str]):
    body = json.dumps({"timeperiods": [f"{a.isoformat()}/{b.isoformat()}" for a, b in periods],
                       "query": query}).encode()
    req = urllib.request.Request(f"{AW_URL}/query/", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


AW_BASE = [
    'afk = flood(query_bucket(find_bucket("aw-watcher-afk_")));',
    'notafk = filter_keyvals(afk, "status", ["not-afk"]);',
    'win = flood(query_bucket(find_bucket("aw-watcher-window_")));',
    'win = filter_period_intersect(win, notafk);',
]


def collect_activity(d: date, since: datetime) -> dict | None:
    start, end = day_bounds(d)
    try:
        q = AW_BASE + ['apps = sort_by_duration(merge_events_by_keys(win, ["app"]));',
                       'titles = sort_by_duration(merge_events_by_keys(win, ["app", "title"]));',
                       'RETURN = {"apps": apps, "titles": titles, "active": sum_durations(notafk)};']
        late_start = max(since, start)
        res = _aw_query([(start, end), (late_start, max(late_start, min(end, now())))], q)
        hours = [(start + timedelta(hours=h), start + timedelta(hours=h + 1)) for h in range(24)]
        hres = _aw_query(hours, AW_BASE + ['apps = sort_by_duration(merge_events_by_keys(win, ["app"]));',
                                           'RETURN = {"apps": apps, "active": sum_durations(notafk)};'])
    except Exception as exc:
        return {"error": str(exc)}
    day = res[0]
    return {
        "active": day["active"],
        "late_active": res[1]["active"],
        "apps": [(e["data"].get("app", "?"), e["duration"]) for e in day["apps"]][:15],
        "titles": [(e["data"].get("app", "?"), e["data"].get("title", ""), e["duration"])
                   for e in day["titles"] if e["duration"] >= 60][:60],
        "hours": [(h, r["active"], [(e["data"].get("app", "?"), e["duration"]) for e in r["apps"][:2]])
                  for h, r in enumerate(hres) if r["active"] >= 120],
    }


def render_activity_for_prompt(a: dict | None) -> str:
    if not a or "error" in a:
        return f"ActivityWatch unavailable ({(a or {}).get('error', 'no data')})."
    out = [f"Active (not AFK) time: {fmt_dur(a['active'])}", "Top apps: " +
           ", ".join(f"{app} {fmt_dur(s)}" for app, s in a["apps"])]
    out.append("Hourly (active, top apps):")
    out += [f"- {h:02d}:00 {fmt_dur(act)}: " + ", ".join(f"{app} {fmt_dur(s)}" for app, s in apps)
            for h, act, apps in a["hours"]]
    out.append("Window titles (>= 1 min):")
    out += [f"- {fmt_dur(s)} {app}: {_short(title, 140)}" for app, title, s in a["titles"]]
    return "\n".join(out)


def render_activity_for_note(a: dict | None) -> str:
    if not a or "error" in a or not a.get("active"):
        return "_Belum ada data ActivityWatch untuk hari ini._"
    rows = ["| App | Durasi |", "|---|---|"] + [f"| {app} | {fmt_dur(s)} |" for app, s in a["apps"][:8]]
    timeline = " · ".join(f"{h:02d} {apps[0][0].replace('.exe', '')}" for h, _, apps in a["hours"] if apps)
    return "\n".join([f"Aktif di laptop: **{fmt_dur(a['active'])}**", "", *rows, "", f"Per jam: {timeline}"])


def build_digest(d: date, since: datetime) -> tuple[str, dict]:
    sessions, new_turns = collect_sessions(d, since)
    commits, new_commits = collect_git(d, since)
    files, new_files = collect_files(d, since)
    act = collect_activity(d, since)
    answer_chars = 1200
    sess_txt = render_sessions(sessions, since, answer_chars)
    while len(sess_txt) > MAX_DIGEST_CHARS and answer_chars > 150:
        answer_chars //= 2
        sess_txt = render_sessions(sessions, since, answer_chars)
    sess_txt = sess_txt[:MAX_DIGEST_CHARS]
    digest = "\n".join([
        f"# Digest {d.isoformat()} (items marked [NEW] happened at/after {since:%Y-%m-%d %H:%M})",
        "\n## Claude Code sessions", sess_txt or "(none)",
        "\n## Git commits", "\n".join(commits) or "(none)",
        "\n## Files changed (OneDrive Documents, Downloads, Desktop)", "\n".join(files) or "(none)",
        "\n## Laptop activity (ActivityWatch)", render_activity_for_prompt(act),
    ])
    stats = {"sessions": len(sessions), "new_turns": new_turns, "new_commits": new_commits,
             "new_files": new_files, "activity": act,
             "late_active": (act or {}).get("late_active", 0) if act and "error" not in act else 0}
    return digest, stats


# ----------------------------------------------------------------------------- vault helpers
def vault_index() -> str:
    rows = []
    for top in sorted(INDEX_TOP):
        base = VAULT / top
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.md")):
            try:
                if is_restricted(read_text(p)):
                    continue
            except OSError:
                continue
            rows.append(p.relative_to(VAULT).as_posix())
    return "\n".join(rows)


def daily_path(d: date) -> Path:
    return VAULT / "Daily" / f"{d.isoformat()}.md"


def new_daily_text(d: date) -> str:
    tpl = VAULT / "Templates" / "Template_Daily.md"
    base = read_text(tpl) if tpl.exists() else "---\ntype: daily\ndate: {{date}}\n---\n# {{date}}\n\n## Summary\n"
    return base.replace("{{date}}", d.isoformat())


def _split_sections(text: str) -> list[list[str]]:
    """Split into chunks: chunk 0 = before first '## ', then one chunk per '## ' heading."""
    chunks, cur = [], []
    for line in text.split("\n"):
        if line.startswith("## ") and cur is not None:
            chunks.append(cur)
            cur = [line]
        else:
            cur.append(line)
    chunks.append(cur)
    return chunks


def _strip_ai_block(lines: list[str]) -> list[str]:
    out, skip = [], False
    for ln in lines:
        s = ln.strip()
        if s == AI_START:
            skip = True
            continue
        if s == AI_END:
            skip = False
            continue
        if not skip:
            out.append(ln)
    return out


def update_daily_note(text: str, blocks: dict[str, str], tail_sections: dict[str, str],
                      head_sections: dict[str, str] | None = None) -> str:
    """Only sections named in blocks / tail_sections / head_sections change; everything else is kept as is."""
    head_sections = head_sections or {}
    nl = "\r\n" if "\r\n" in text else "\n"
    text = text.replace("\r\n", "\n")
    chunks = _split_sections(text)
    heading_to_key = {v: k for k, v in SECTION_HEADINGS.items()}
    seen = set()
    for i, ch in enumerate(chunks):
        head = ch[0].strip() if ch else ""
        if head in tail_sections or head in head_sections:
            chunks[i] = []                       # rebuilt below
            continue
        key = heading_to_key.get(head)
        if not key or key not in blocks:
            continue
        seen.add(key)
        body = _strip_ai_block(ch[1:])
        block = blocks.get(key, "").strip()
        if block:
            body = [ln for ln in body if not any(r.match(ln.strip()) for r in PLACEHOLDER_RES)]
        while body and not body[-1].strip():
            body.pop()
        new = [ch[0]] + body
        if block:
            new += [AI_START, block, AI_END]
        chunks[i] = new + [""]
    for key, heading in SECTION_HEADINGS.items():   # template heading missing: add it
        if key not in seen and blocks.get(key, "").strip():
            chunks.append([heading, AI_START, blocks[key].strip(), AI_END, ""])
    for heading, body in tail_sections.items():
        if body.strip():
            chunks.append([heading, AI_START, body.strip(), AI_END, ""])
    for heading, body in reversed(list(head_sections.items())):   # right after the title, before Summary
        if body.strip():
            if chunks and chunks[0] and chunks[0][-1].strip():
                chunks[0] = chunks[0] + [""]
            chunks.insert(1, [heading, AI_START, body.strip(), AI_END, ""])
    out = "\n".join("\n".join(c) for c in chunks if c).rstrip("\n") + "\n"   # her chunks stay byte-identical
    return out.replace("\n", nl)


def _bullets(items, fmt=lambda x: f"- {x}") -> str:
    return "\n".join(fmt(i) for i in items if i)


def render_blocks(plan: dict) -> dict[str, str]:
    loops = []
    for it in plan.get("open_loops", []):
        if isinstance(it, dict):
            due = f" (due {it['due']})" if it.get("due") else ""
            loops.append(f"- [ ] {it.get('text', '').strip()}{due}")
        elif it:
            loops.append(f"- [ ] {it}")
    proj = []
    for it in plan.get("projects_touched", []):
        if isinstance(it, dict):
            proj.append(f"- [[{it.get('note', '').strip()}]] {('- ' + it['what']) if it.get('what') else ''}".rstrip())
        elif it:
            proj.append(f"- [[{it}]]")
    return {
        "summary": _bullets(plan.get("summary", [])),
        "meetings": _bullets(plan.get("meetings", [])),
        "decisions": _bullets(plan.get("decisions", [])),
        "open_loops": "\n".join(loops),
        "projects_touched": "\n".join(proj),
        "knowledge": _bullets(plan.get("knowledge", [])),
        "top3": "\n".join(f"{i + 1}. {t}" for i, t in enumerate(plan.get("top3", [])[:3]) if t),
    }


def _safe_rel(rel: str) -> Path | None:
    rel = rel.strip().replace("\\", "/").lstrip("/")
    if not rel.endswith(".md") or ".." in rel.split("/"):
        return None
    p = (VAULT / rel).resolve()
    try:
        parts = p.relative_to(VAULT.resolve()).parts
    except ValueError:
        return None
    return p if parts and parts[0] in ROUTE_ALLOWED_TOP else None


def _insert_under_heading(text: str, heading: str, add: str) -> str:
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").rstrip("\n").split("\n")
    level = len(heading) - len(heading.lstrip("#"))
    idx = next((i for i, ln in enumerate(lines) if ln.strip() == heading.strip()), None)
    if idx is None:
        lines += ["", heading, *add.split("\n")]
    else:
        end = len(lines)
        for j in range(idx + 1, len(lines)):
            m = re.match(r"^(#+)\s", lines[j])
            if m and len(m.group(1)) <= level:
                end = j
                break
        while end > idx + 1 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = add.split("\n")
    return ("\n".join(lines) + "\n").replace("\n", nl)


def plan_vault_actions(actions: list, d: date) -> list[dict]:
    """Validate Claude's proposed actions; return the ones that are safe to apply (add-only)."""
    ok, new_count = [], 0
    for a in actions[:MAX_ACTIONS]:
        if not isinstance(a, dict):
            continue
        p = _safe_rel(str(a.get("file", "")))
        content = str(a.get("content", "")).strip()
        if not p or not content:
            ok.append({**a, "status": "skipped: path not allowed or empty"})
            continue
        mode = a.get("mode", "append")
        if p.exists():
            try:
                cur = read_text(p)
            except OSError as exc:
                ok.append({**a, "status": f"skipped: {exc}"})
                continue
            if is_restricted(cur):
                ok.append({**a, "status": "skipped: #airestricted"})
                continue
            add_lines = [ln for ln in content.split("\n") if ln.strip()]
            if all(ln.strip() in cur for ln in add_lines):
                ok.append({**a, "status": "skipped: already present"})
                continue
            heading = a.get("heading") or ("## Updates" if mode == "create" else "## Log")
            if not heading.startswith("#"):
                heading = "## " + heading
            ok.append({**a, "path": p, "mode": "append", "heading": heading, "content": content,
                       "status": "ok"})
        else:
            if new_count >= MAX_NEW_NOTES:
                ok.append({**a, "status": "skipped: too many new notes this run"})
                continue
            if not content.startswith("---"):
                ntype = {"Projects": "project", "People": "person", "Areas": "area", "Decisions": "decision",
                         "Meetings": "meeting", "Knowledge": "knowledge", "MOC": "moc", "Inbox": "inbox"}[
                    p.relative_to(VAULT.resolve()).parts[0]]
                content = f"---\ntype: {ntype}\ndate: {d.isoformat()}\nsource: \"[[{d.isoformat()}]]\"\n---\n\n{content}"
            new_count += 1
            ok.append({**a, "path": p, "mode": "create", "content": content, "status": "ok"})
    return ok


def apply_vault_actions(actions: list[dict], d: date) -> list[dict]:
    backup_root = STATE / "backups" / d.isoformat() / now().strftime("%H%M%S")
    for a in actions:
        if a.get("status") != "ok":
            continue
        p: Path = a["path"]
        try:
            if a["mode"] == "create":
                if p.exists():
                    a["status"] = "skipped: appeared meanwhile"
                    continue
                write_atomic(p, a["content"].rstrip("\n") + "\n")
            else:
                cur = read_text(p)
                bk = backup_root / p.relative_to(VAULT.resolve())
                bk.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, bk)
                write_atomic(p, _insert_under_heading(cur, a["heading"], a["content"]))
            a["status"] = "applied"
        except Exception as exc:
            a["status"] = f"failed: {exc}"
    return actions


def render_updates(actions: list[dict]) -> str:
    rows = []
    for a in actions:
        p = a.get("path")
        name = Path(p).stem if p else str(a.get("file", "?"))
        verb = {"create": "baru", "append": "tambah"}.get(a.get("mode"), a.get("mode", "?"))
        rows.append(f"- [[{name}]] ({verb}, {a.get('status')}): {_short(str(a.get('reason') or a.get('content', '')), 160)}")
    return "\n".join(rows)


# ----------------------------------------------------------------------------- claude
def run_claude(prompt: str, tools: list[str], strict_mcp: bool, model: str | None = None) -> str:
    cmd = [str(CLAUDE), "-p", "--output-format", "json",
           "--allowedTools", ",".join(tools),
           "--disallowedTools", "Bash,PowerShell,Write,Edit,NotebookEdit,WebFetch,WebSearch,Agent,Task"]
    if strict_mcp:
        cmd.append("--strict-mcp-config")
    if model:
        cmd += ["--model", model]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                       cwd=str(VAULT), timeout=CLAUDE_TIMEOUT, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"claude exit {r.returncode}: {(r.stderr or r.stdout)[-800:]}")
    out = json.loads(r.stdout)
    if out.get("is_error"):
        raise RuntimeError(f"claude error: {str(out.get('result'))[:800]}")
    return out.get("result", "")


def extract_json(text: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    raw = m.group(1) if m else text[text.find("{"): text.rfind("}") + 1]
    return json.loads(raw)


# ----------------------------------------------------------------------------- reminders
def load_reminders() -> list[dict]:
    return load_json(STATE / "reminders.json", [])


def merge_reminders(new: list, d: date) -> list[dict]:
    rems = load_reminders()
    keys = {r["id"] for r in rems} | {(r["due"], r["text"].lower().strip()) for r in rems}
    added = []
    for r in new:
        if not isinstance(r, dict) or not r.get("text") or not r.get("due"):
            continue
        try:
            due = date.fromisoformat(r["due"])
        except ValueError:
            continue
        if due < d:
            continue
        rid = r.get("id") or f"{due:%Y%m%d}-{re.sub(r'[^a-z0-9]+', '-', r['text'].lower())[:30]}"
        if rid in keys or (r["due"], r["text"].lower().strip()) in keys:
            continue
        item = {"id": rid, "text": r["text"].strip(), "due": due.isoformat(), "source": d.isoformat(),
                "evening_sent": False, "morning_sent": False, "calendar": False}
        rems.append(item)
        added.append(item)
        keys.add(rid)
    save_json(STATE / "reminders.json", rems)
    return added


def push_calendar(items: list[dict]) -> None:
    if not items:
        return
    payload = json.dumps([{"id": r["id"], "text": r["text"], "due": r["due"]} for r in items], ensure_ascii=False)
    prompt = f"{JOB_MARKER} calendar\n\n{CAL_PROMPT_FILE.read_text(encoding='utf-8')}\n\nREMINDERS:\n{payload}\n"
    tools = ["mcp__claude_ai_Google_Calendar__create_event", "mcp__claude_ai_Google_Calendar__search_events"]
    try:
        res = extract_json(run_claude(prompt, tools, strict_mcp=False, model="sonnet"))
    except Exception as exc:
        log(f"calendar step failed: {exc}")
        return
    done = set(res.get("created", [])) | set(res.get("skipped", []))
    rems = load_reminders()
    for r in rems:
        if r["id"] in done:
            r["calendar"] = True
    save_json(STATE / "reminders.json", rems)
    log(f"calendar: created={res.get('created')} skipped={res.get('skipped')} failed={res.get('failed')}")


# Toast look: own app identity ("Daily Recap" + icon instead of "Windows PowerShell"), a round
# coloured icon per kind, attribution line and real buttons (Open / Snooze / Dismiss).
APP_ID = "Lychnos.DailyRecap"
ICONS = STATE / "icons"
TOAST_KINDS = {  # kind: (gradient from, gradient to, Segoe Fluent Icons glyph, attribution)
    "recap":    ("#4F46E5", "#9333EA", "\uE708", "Evening recap"),
    "brief":    ("#F59E0B", "#EF4444", "\uE706", "Morning brief"),
    "reminder": ("#0EA5E9", "#14B8A6", "\uEA8F", "Reminder"),
    "alert":    ("#DC2626", "#F97316", "\uE7BA", "Needs attention"),
    "info":     ("#475569", "#64748B", "\uE946", "Daily Recap"),
    "app":      ("#4F46E5", "#0EA5E9", "\uE787", "Daily Recap"),
}


def _icon(kind: str) -> Path:
    """Render a 256px round gradient icon with a white glyph (cached in STATE/icons)."""
    out = ICONS / f"{kind}.png"
    if out.exists():
        return out
    from PIL import Image, ImageDraw, ImageFont
    c1, c2, glyph, _ = TOAST_KINDS[kind]
    n = 256
    a, b = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in (c1, c2)]
    grad = Image.new("RGB", (n, n))
    px = grad.load()
    for y in range(n):
        for x in range(n):
            t = (x + y) / (2 * n - 2)
            px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))
    big = 4 * n  # supersampled mask for a smooth edge
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask.resize((n, n), Image.LANCZOS))
    font = ImageFont.truetype("C:/Windows/Fonts/SegoeIcons.ttf", 118)
    d = ImageDraw.Draw(img)
    l, t_, r, b_ = d.textbbox((0, 0), glyph, font=font)
    d.text(((n - (r - l)) / 2 - l, (n - (b_ - t_)) / 2 - t_), glyph, font=font, fill="white")
    ICONS.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def _register_app() -> None:
    """Register the AppUserModelID so Windows shows 'Daily Recap' with its icon as the sender."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP_ID}") as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Daily Recap")
        winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(_icon("app")))
        winreg.SetValueEx(k, "IconBackgroundColor", 0, winreg.REG_SZ, "FF4F46E5")
        winreg.SetValueEx(k, "ShowInSettings", 0, winreg.REG_DWORD, 1)


def toast_xml(title: str, body: str, launch: str | None = None, sticky: bool = True,
              kind: str = "info", button: str = "Open note") -> str:
    def x(s: str) -> str:
        return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))
    kind = kind if kind in TOAST_KINDS else "info"
    attribution = TOAST_KINDS[kind][3]
    head = 'scenario="reminder"' if sticky else 'duration="long"'
    if launch:
        head += f' launch="{x(launch)}" activationType="protocol"'
    icon = _icon(kind).as_uri()
    actions = []
    if kind == "reminder" and sticky:
        actions.append('<input id="snoozeTime" type="selection" defaultInput="60">'
                       '<selection id="15" content="In 15 minutes"/><selection id="60" content="In 1 hour"/>'
                       '<selection id="240" content="In 4 hours"/><selection id="1440" content="Tomorrow"/></input>')
    if launch:
        actions.append(f'<action content="{x(button)}" arguments="{x(launch)}" activationType="protocol"/>')
    if kind == "reminder" and sticky:
        actions.append('<action content="Snooze" arguments="snooze" activationType="system" hint-inputId="snoozeTime"/>')
    actions.append('<action content="Dismiss" arguments="dismiss" activationType="system"/>')
    return (f'<toast {head}>'
            f'<visual><binding template="ToastGeneric">'
            f'<image placement="appLogoOverride" hint-crop="circle" src="{x(icon)}"/>'
            f'<text hint-maxLines="2">{x(title)}</text><text>{x(body)}</text>'
            f'<text placement="attribution">{x(attribution)}</text>'
            f'</binding></visual><actions>{"".join(actions)}</actions>'
            f'<audio src="ms-winsoundevent:Notification.{"Reminder" if sticky else "Default"}"/></toast>')


def toast(title: str, body: str, launch: str | None = None, sticky: bool = True,
          kind: str = "info", button: str = "Open note") -> None:
    try:
        _register_app()
        app = APP_ID
        xml = toast_xml(title, body, launch, sticky, kind, button)
    except Exception as exc:  # Pillow/registry trouble must never cost a notification
        log(f"toast styling failed ({exc}); plain toast")
        app = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
        e = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        xml = (f'<toast duration="long"><visual><binding template="ToastGeneric"><text>{e(title)}</text>'
               f'<text>{e(body)}</text></binding></visual></toast>')
    ps = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('{xml.replace("'", "''")}')
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{app}').Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""
    enc = base64.b64encode(ps.encode("utf-16-le")).decode()
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                       capture_output=True, timeout=60, creationflags=NO_WINDOW)
    if r.returncode != 0:
        log(f"toast failed: {r.stderr.decode(errors='replace')[:300]}")


# ----------------------------------------------------------------------------- standing rules
# %LOCALAPPDATA%\DailyRecap\rules.json: list of recurring reminders checked by `notify`.
#   {"id", "type": "weekly_pptx_check" | "daily_until", "from", "until" (YYYY-MM-DD), "hour",
#    "title", "body", "launch" (optional obsidian:// or file URI)}
#   weekly_pptx_check also: "weekday" (0=Mon), "week1_start", "pptx" -> fires only when the pptx has
#   fewer slides than the current week number. Placeholders: {n} week, {count} slides, {days} days left.
RULES_FILE = STATE / "rules.json"


def pptx_slide_count(path: str) -> int:
    import zipfile
    with zipfile.ZipFile(path) as z:
        return sum(1 for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))


def run_rules(t: datetime) -> None:
    rules = load_json(RULES_FILE, [])
    fired_p = STATE / "rules_fired.json"
    fired = load_json(fired_p, {})
    d = t.date()
    changed = False
    for r in rules:
        try:
            if not (date.fromisoformat(r["from"]) <= d <= date.fromisoformat(r["until"])):
                continue
            if fired.get(r["id"]) == d.isoformat() or t.hour < int(r.get("hour", 8)):
                continue
            until = date.fromisoformat(r["until"])
            left = (until - d).days
            fmt = {"days": left, "until": f"{until:%d %b}", "n": "", "count": "",
                   "days_text": "Due today" if left == 0 else f"{left} day{'s' if left != 1 else ''} left"}
            if r["type"] == "weekly_pptx_check":
                if d.weekday() != int(r["weekday"]):
                    continue
                n = (d - date.fromisoformat(r["week1_start"])).days // 7 + 1
                count = pptx_slide_count(r["pptx"]) if Path(r["pptx"]).exists() else 0
                fmt.update(n=n, count=count)
                if count >= n:
                    log(f"rule {r['id']}: week {n} already has a slide ({count}); no toast")
                    fired[r["id"]] = d.isoformat()
                    changed = True
                    continue
            elif r["type"] != "daily_until":
                continue
            toast(r["title"].format(**fmt), r["body"].format(**fmt), launch=r.get("launch"), kind="reminder")
            log(f"rule {r['id']}: toast sent")
            fired[r["id"]] = d.isoformat()
            changed = True
        except Exception as exc:
            log(f"rule {r.get('id')}: error {exc}")
    if changed:
        save_json(fired_p, fired)

def cmd_notify(_args) -> None:
    rems = load_reminders()
    t = now()
    changed = False
    for r in rems:
        due = date.fromisoformat(r["due"])
        eve = datetime.combine(due - timedelta(days=1), time(EVENING_HOUR), LOCAL_TZ)
        morn = datetime.combine(due, time(MORNING_HOUR), LOCAL_TZ)
        end = datetime.combine(due + timedelta(days=1), time(0), LOCAL_TZ)
        if not r["evening_sent"] and eve <= t < morn:
            toast("Tomorrow: " + r["text"], f"Due {due:%a %d %b}", kind="reminder")
            r["evening_sent"] = changed = True
        elif not r["morning_sent"] and morn <= t < end:
            toast("Today: " + r["text"], f"Due {due:%a %d %b}", kind="reminder")
            r["morning_sent"] = r["evening_sent"] = changed = True
        elif t >= end and not r["morning_sent"]:
            toast("Missed: " + r["text"], f"Was due {due:%a %d %b}", kind="alert")
            r["morning_sent"] = r["evening_sent"] = changed = True
    run_rules(t)
    # keep 60 days of history
    keep = [r for r in rems if date.fromisoformat(r["due"]) >= t.date() - timedelta(days=60)]
    if changed or len(keep) != len(rems):
        save_json(STATE / "reminders.json", keep)


# ----------------------------------------------------------------------------- main job
def process_day(d: date, since: datetime, dry: bool, calendar: bool, plan_file: str | None = None) -> None:
    digest, stats = build_digest(d, since)
    (STATE / "digests").mkdir(parents=True, exist_ok=True)
    (STATE / "digests" / f"{d.isoformat()}.md").write_text(digest, encoding="utf-8")
    log(f"{d}: sessions={stats['sessions']} new_turns={stats['new_turns']} new_commits={stats['new_commits']} "
        f"new_files={stats['new_files']} late_active={int(stats['late_active'])}s")

    note_p = daily_path(d)
    note = read_text(note_p) if note_p.exists() else new_daily_text(d)
    note_mtime = note_p.stat().st_mtime if note_p.exists() else None
    quiet = (stats["new_turns"] == 0 and stats["new_commits"] == 0 and stats["late_active"] < 600)
    since_is_midnight = since == day_bounds(d)[0]
    tail = {ACTIVITY_HEADING: render_activity_for_note(stats["activity"])}

    if quiet and not since_is_midnight and AI_START in note:
        log(f"{d}: nothing new since {since:%H:%M}; refreshing activity section only")
        if not dry:
            write_atomic(note_p, update_daily_note(note, {}, tail_sections=tail | {UPDATES_HEADING: _existing_tail(note, UPDATES_HEADING)}))
        return

    prompt = "\n\n".join([
        f"{JOB_MARKER} {d.isoformat()}",
        PROMPT_FILE.read_text(encoding="utf-8"),
        f"DATE: {d.isoformat()} ({d:%A})\nTODAY_NOW: {now():%Y-%m-%d %H:%M}\nNEW_SINCE: {since:%Y-%m-%d %H:%M}",
        "EXISTING DAILY NOTE (her Brain dump is the primary input; ignore text inside ai-recap markers, "
        "it is your own earlier output):\n<<<\n" + note + "\n>>>",
        "PENDING REMINDERS (do not repeat these):\n" + json.dumps(
            [{"id": r["id"], "text": r["text"], "due": r["due"]} for r in load_reminders()
             if date.fromisoformat(r["due"]) >= d], ensure_ascii=False),
        "VAULT INDEX (notes you may route to; paths relative to vault root):\n" + vault_index(),
        digest,
    ])
    if plan_file:                                  # approved preview: apply exactly that plan
        plan = load_json(Path(plan_file), None)
        if not isinstance(plan, dict):
            raise RuntimeError(f"cannot read plan {plan_file}")
    else:
        plan = extract_json(run_claude(prompt, ["Read", "Glob", "Grep"], strict_mcp=True))
        (STATE / "plans").mkdir(parents=True, exist_ok=True)
        save_json(STATE / "plans" / f"{d.isoformat()}-{now():%H%M%S}.json", plan)

    actions = plan_vault_actions(plan.get("vault_actions", []), d)
    blocks = render_blocks(plan)

    if dry:
        tail[UPDATES_HEADING] = render_updates(actions).replace("(tambah, ok)", "(tambah, WOULD APPLY)") \
            .replace("(baru, ok)", "(baru, WOULD CREATE)")
        preview = update_daily_note(note, blocks, tail)
        pv = STATE / "preview" / f"{d.isoformat()}.md"
        extra = ["", "---", "# DRY RUN: proposed vault changes (full text)"]
        for a in actions:
            extra += [f"\n## {a.get('file')} [{a.get('mode')}, {a.get('status')}] under {a.get('heading', '-')}",
                      str(a.get("content", ""))]
        extra += ["", "# DRY RUN: reminders", json.dumps(plan.get("reminders", []), ensure_ascii=False, indent=2)]
        write_atomic(pv, preview + "\n".join(extra) + "\n")
        log(f"{d}: dry run preview written to {pv}")
        toast(f"Recap preview for {d:%d %b} ready", "Preview only, not written to the vault yet.",
              launch=pv.as_uri(), sticky=False, kind="recap", button="Read preview")
        return

    actions = apply_vault_actions(actions, d)
    tail[UPDATES_HEADING] = render_updates([a for a in actions if a.get("status") == "applied"]) or "_Tidak ada._"
    # re-read right before writing: she may have edited the note during the run
    if note_p.exists() and note_mtime and note_p.stat().st_mtime != note_mtime:
        note = read_text(note_p)
    if note_p.exists():
        bk = STATE / "backups" / d.isoformat() / now().strftime("%H%M%S") / "Daily" / note_p.name
        bk.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(note_p, bk)
    write_atomic(note_p, update_daily_note(note, blocks, tail))
    added = merge_reminders(plan.get("reminders", []), d)
    n_applied = sum(a["status"] == "applied" for a in actions)
    toast(f"Recap for {d:%d %b} ready", f"Daily note filled · {n_applied} vault note{'s' if n_applied != 1 else ''} updated",
          launch=obsidian_uri(f"Daily/{d.isoformat()}"), sticky=False, kind="recap", button="Open recap")
    log(f"{d}: note written; actions applied={sum(a['status'] == 'applied' for a in actions)} "
        f"skipped={sum(a['status'] != 'applied' for a in actions)}; reminders added={len(added)}")
    if calendar:
        push_calendar([r for r in load_reminders() if not r.get("calendar")
                       and date.fromisoformat(r["due"]) >= now().date()])


def _existing_tail(note: str, heading: str) -> str:
    for ch in _split_sections(note.replace("\r\n", "\n")):
        if ch and ch[0].strip() == heading:
            return "\n".join(ln for ln in ch[1:] if ln.strip() not in (AI_START, AI_END)).strip()
    return ""



def obsidian_uri(rel_no_ext: str) -> str:
    from urllib.parse import quote
    return f"obsidian://open?vault={quote(VAULT.name)}&file={quote(rel_no_ext)}"


def cmd_brief(args) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    t = now()
    d = date.fromisoformat(args.date) if args.date else t.date()
    state = load_json(STATE / "state.json", {})
    done_key = "brief_dry_done" if args.dry_run else "brief_done"
    if not (args.force or args.date):
        if t.hour < MORNING_HOUR:
            return                                 # too early: the 07:00 trigger will run it
        if state.get(done_key) == d.isoformat():
            log(f"brief {d}: already done today")
            return
    notes = []
    for back in range(1, 4):                      # the last three daily notes before today
        pth = daily_path(d - timedelta(days=back))
        if pth.exists():
            txt = read_text(pth)
            if not is_restricted(txt):
                notes.append(f"--- Daily/{pth.name} ---\n{txt}")
    today_p = daily_path(d)
    today = read_text(today_p) if today_p.exists() else ""
    rems = [{"id": r["id"], "text": r["text"], "due": r["due"]} for r in load_reminders()
            if date.fromisoformat(r["due"]) >= d]
    prompt = "\n\n".join([
        f"{JOB_MARKER} brief {d.isoformat()}",
        BRIEF_PROMPT_FILE.read_text(encoding="utf-8"),
        f"TODAY: {d.isoformat()} ({d:%A}), now {t:%H:%M}",
        "RECENT DAILY NOTES (newest first):\n" + ("\n\n".join(notes) or "(none)"),
        "TODAY'S NOTE SO FAR:\n" + (today or "(not created yet)"),
        "PENDING REMINDERS:\n" + json.dumps(rems, ensure_ascii=False),
        "STANDING RECURRING REMINDERS (mention the ones that apply today):\n" + json.dumps(
            [{k: r.get(k) for k in ("id", "type", "from", "until", "weekday", "title", "body")}
             for r in load_json(RULES_FILE, [])], ensure_ascii=False),
        "VAULT INDEX:\n" + vault_index(),
    ])
    try:
        plan = extract_json(run_claude(prompt, BRIEF_TOOLS, strict_mcp=False))
    except Exception as exc:
        log(f"brief {d}: FAILED {exc}\n{traceback.format_exc()}")
        if not args.dry_run:
            toast("Morning brief failed", f"{str(exc)[:120]}. See the log in %LOCALAPPDATA%\\DailyRecap\\logs", kind="alert")
        return
    (STATE / "plans").mkdir(parents=True, exist_ok=True)
    save_json(STATE / "plans" / f"brief-{d.isoformat()}-{t:%H%M%S}.json", plan)
    body = str(plan.get("brief_md", "")).strip()
    ideas = [i for i in plan.get("ideas", []) if i][:3]
    if ideas:
        body += "\n\n**Yang bisa saya kerjakan hari ini:**\n" + "\n".join(f"- [ ] {i}" for i in ideas)
    body += f"\n\n_Dibuat {t:%H:%M} dari Calendar, Gmail, Drive dan vault._"
    if args.dry_run:
        pv = STATE / "preview" / f"brief-{d.isoformat()}.md"
        write_atomic(pv, f"{BRIEF_HEADING}\n{body}\n\n---\nTOAST: {plan.get('toast_title')} | {plan.get('toast_body')}\n"
                         f"REMINDERS: {json.dumps(plan.get('reminders', []), ensure_ascii=False)}\n")
        log(f"brief {d}: dry run preview written to {pv}")
        toast(str(plan.get("toast_title") or "Morning brief")[:80], "Morning brief preview ready.",
              launch=pv.as_uri(), sticky=False, kind="brief", button="Read preview")
        if not args.date:
            st = load_json(STATE / "state.json", {})
            st["brief_dry_done"] = d.isoformat()
            save_json(STATE / "state.json", st)
        return
    note = today or new_daily_text(d)
    if today_p.exists():
        bk = STATE / "backups" / d.isoformat() / t.strftime("%H%M%S") / "Daily" / today_p.name
        bk.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(today_p, bk)
    write_atomic(today_p, update_daily_note(note, {}, {}, head_sections={BRIEF_HEADING: body}))
    added = merge_reminders(plan.get("reminders", []), d)
    toast(str(plan.get("toast_title") or "Morning brief")[:80], str(plan.get("toast_body") or "")[:180],
          launch=obsidian_uri(f"Daily/{d.isoformat()}"), sticky=False, kind="brief", button="Open brief")
    state = load_json(STATE / "state.json", {})
    state["brief_done"] = d.isoformat()
    save_json(STATE / "state.json", state)
    log(f"brief {d}: written; reminders added={len(added)}")
    if added and not args.no_calendar:
        push_calendar(added)

def cmd_run(args) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    lock = STATE / "run.lock"
    if lock.exists() and (now().timestamp() - lock.stat().st_mtime) < 3 * 3600:
        log("another run is active (run.lock); exiting")
        return
    lock.write_text(str(os.getpid()))
    try:
        t = now()
        if args.date:
            d = date.fromisoformat(args.date)
            jobs = [(d, day_bounds(d)[0])]
        else:
            state = load_json(STATE / "state.json", {})
            due_at = datetime.combine(t.date() if t.hour >= RECAP_HOUR else t.date() - timedelta(days=1),
                                      time(RECAP_HOUR), LOCAL_TZ)
            key = "last_dry_run_end" if args.dry_run else "last_run_end"
            if not args.force and state.get(key) and datetime.fromisoformat(state[key]) >= due_at:
                log(f"recap up to date (last run {state[key][:16]}); nothing to catch up")
                return
            last = datetime.fromisoformat(state["last_run_end"]) if state.get("last_run_end") else None
            last_day = t.date() if t.hour >= RECAP_HOUR else t.date() - timedelta(days=1)
            first = last.date() if last else last_day
            jobs = []
            dd = first
            while dd <= last_day:
                jobs.append((dd, last if (last and dd == last.date()) else day_bounds(dd)[0]))
                dd += timedelta(days=1)
            jobs = jobs[-7:]                      # never back-fill more than a week
        for d, since in jobs:
            try:
                process_day(d, since, args.dry_run, calendar=not args.no_calendar, plan_file=args.plan)
            except Exception as exc:
                log(f"{d}: FAILED {exc}\n{traceback.format_exc()}")
                if not args.dry_run:
                    toast("Daily Recap failed", f"{d}: {str(exc)[:120]}. See the log in %LOCALAPPDATA%\\DailyRecap\\logs", kind="alert")
                return                            # state not advanced: the next scheduled run picks it up
            if not args.date:
                end = min(day_bounds(d)[1], t)
                st = load_json(STATE / "state.json", {})
                st["last_dry_run_end" if args.dry_run else "last_run_end"] = end.isoformat()
                save_json(STATE / "state.json", st)
    finally:
        lock.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--date")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--no-calendar", action="store_true")
    r.add_argument("--force", action="store_true", help="run even if the recap is already up to date")
    r.add_argument("--plan", help="with --date: apply this saved plan JSON (an approved preview) instead of asking Claude")
    c = sub.add_parser("collect")
    c.add_argument("--date", required=True)
    b = sub.add_parser("brief")
    b.add_argument("--date")
    b.add_argument("--dry-run", action="store_true")
    b.add_argument("--force", action="store_true")
    b.add_argument("--no-calendar", action="store_true")
    sub.add_parser("notify")
    tt = sub.add_parser("test-toast")
    tt.add_argument("--kind", default="all", choices=["all", "recap", "brief", "reminder"])
    args = ap.parse_args()
    if args.cmd == "run":
        cmd_run(args)
    elif args.cmd == "collect":
        d = date.fromisoformat(args.date)
        digest, stats = build_digest(d, day_bounds(d)[0])
        sys.stdout.reconfigure(encoding="utf-8")
        print(digest)
        print(f"\n<!-- stats: { {k: v for k, v in stats.items() if k != 'activity'} } -->")
    elif args.cmd == "brief":
        cmd_brief(args)
    elif args.cmd == "notify":
        cmd_notify(args)
    elif args.cmd == "test-toast":
        for k, (ti, bo) in {
            "recap": ("Recap for 13 Dec ready", "Daily note filled · 4 vault notes updated"),
            "brief": ("Thesis defense in 4 days", "Thu 17 Dec, 13.00 · H2O2 results still missing"),
            "reminder": ("Weekly report week 3: do you have material yet?", "Slide 3 is still empty · present Fri 18 Dec"),
        }.items():
            if args.kind in ("all", k):
                toast(ti, bo, launch=obsidian_uri("Daily/" + date.today().isoformat()), sticky=(k == "reminder"),
                      kind=k, button={"recap": "Open recap", "brief": "Open brief"}.get(k, "Open note"))


if __name__ == "__main__":
    main()
