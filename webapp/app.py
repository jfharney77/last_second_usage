#!/usr/bin/env python3
"""Web frontend for last_second_usage: browse past idea runs (Claude / Copilot).

Reads the existing on-disk state — runs/, ideas_done.txt, ideas.txt,
watch.log — and serves a small dashboard. No database; the filesystem is
the source of truth.

Run:  python3 webapp/app.py   (serves on http://localhost:8400)
"""

import collections
import datetime as dt
import difflib
import json
import os
import re
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))  # so we can reuse last_second's provider logic
RUNS_DIR = Path(os.path.expanduser(os.getenv("RUNS_DIR", str(BASE_DIR / "runs"))))
DONE_FILE = BASE_DIR / "ideas_done.txt"
IDEAS_FILE = BASE_DIR / "ideas.txt"
WATCH_LOG = BASE_DIR / "watch.log"
STATIC_DIR = Path(__file__).resolve().parent / "static"
NOTES_FILE = BASE_DIR / ".run_notes.json"

# Each provider's runner writes its transcript under a distinct name; that's
# how a run directory is attributed. claude_output.md exists today; the
# planned Copilot variant should write copilot_output.md.
PROVIDER_OUTPUTS = {"claude": "claude_output.md", "copilot": "copilot_output.md"}

DONE_LINE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}) \[(?P<status>[^\]]+)\] (?P<idea>.*) -> (?P<dir>\S+)$"
)

app = FastAPI(title="last_second_usage dashboard")


def parse_done_file() -> dict[str, dict]:
    """Map run-dir name -> {idea, status, finished_at} from ideas_done.txt."""
    entries: dict[str, dict] = {}
    if not DONE_FILE.exists():
        return entries
    for line in DONE_FILE.read_text().splitlines():
        m = DONE_LINE.match(line.strip())
        if m:
            entries[m["dir"]] = {
                "idea": m["idea"],
                "status": m["status"],
                "finished_at": m["ts"],
            }
    return entries


def detect_provider(run_dir: Path) -> str:
    for provider, output_name in PROVIDER_OUTPUTS.items():
        if (run_dir / output_name).exists():
            return provider
    return "unknown"


def list_run_files(run_dir: Path) -> list[dict]:
    files = []
    for p in sorted(run_dir.rglob("*")):
        if p.is_dir() or "__pycache__" in p.parts:
            continue
        rel = p.relative_to(run_dir)
        files.append({"path": str(rel), "size": p.stat().st_size})
    return files


@app.get("/api/runs")
def get_runs():
    done = parse_done_file()
    runs = []
    if RUNS_DIR.exists():
        for run_dir in sorted(RUNS_DIR.iterdir(), reverse=True):
            if not run_dir.is_dir():
                continue
            meta = done.get(run_dir.name, {})
            ts_match = re.match(r"(\d{8})-(\d{6})", run_dir.name)
            started_at = None
            if ts_match:
                started_at = dt.datetime.strptime(
                    ts_match[1] + ts_match[2], "%Y%m%d%H%M%S"
                ).isoformat(sep=" ", timespec="minutes")
            runs.append({
                "name": run_dir.name,
                "started_at": started_at,
                "idea": meta.get("idea") or run_dir.name[16:].replace("-", " ").strip(),
                "status": meta.get("status", "unknown"),
                "provider": detect_provider(run_dir),
                "has_summary": (run_dir / "SUMMARY.md").exists(),
                "file_count": len(list_run_files(run_dir)),
            })
    return {"runs": runs}


def safe_run_dir(name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise HTTPException(400, "bad run name")
    run_dir = RUNS_DIR / name
    if not run_dir.is_dir():
        raise HTTPException(404, "run not found")
    return run_dir


def read_text_capped(path: Path, cap: int = 200_000) -> str | None:
    if not path.exists():
        return None
    text = path.read_text(errors="replace")
    return text[:cap] + "\n…[truncated]" if len(text) > cap else text


@app.get("/api/runs/{name}")
def get_run(name: str):
    run_dir = safe_run_dir(name)
    provider = detect_provider(run_dir)
    output_name = PROVIDER_OUTPUTS.get(provider, "claude_output.md")
    meta = parse_done_file().get(name, {})
    return {
        "name": name,
        "idea": meta.get("idea"),
        "status": meta.get("status", "unknown"),
        "finished_at": meta.get("finished_at"),
        "provider": provider,
        "note": _load_notes().get(name, ""),
        "summary": read_text_capped(run_dir / "SUMMARY.md"),
        "output": read_text_capped(run_dir / output_name),
        "error": read_text_capped(run_dir / "claude_error.log")
        or read_text_capped(run_dir / "copilot_error.log"),
        "files": list_run_files(run_dir),
    }


@app.get("/api/pending")
def get_pending():
    ideas = []
    if IDEAS_FILE.exists():
        ideas = [ln.strip() for ln in IDEAS_FILE.read_text().splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]
    return {"ideas": ideas}


class ReorderPayload(BaseModel):
    ideas: list[str]


@app.put("/api/pending")
def reorder_pending(payload: ReorderPayload):
    """Rewrite ideas.txt with a new ordering, preserving leading comment/blank lines."""
    for idea in payload.ideas:
        if "\n" in idea or "\r" in idea:
            raise HTTPException(400, "idea text must not contain newlines")
        if idea.strip().startswith("#"):
            raise HTTPException(400, "idea text must not start with #")
    # Collect leading comment/blank header lines from the current file
    header: list[str] = []
    if IDEAS_FILE.exists():
        for line in IDEAS_FILE.read_text().splitlines():
            if line.strip() == "" or line.strip().startswith("#"):
                header.append(line)
            else:
                break
    lines = header + list(payload.ideas)
    IDEAS_FILE.write_text("\n".join(lines) + "\n")
    return {"ok": True, "count": len(payload.ideas)}


@app.get("/api/quota")
def get_quota():
    """Live per-provider window status (Claude + Copilot), reusing last_second.

    Each provider is read independently; a failure or missing source for one
    surfaces as active=false rather than failing the whole response, so a
    Copilot misconfiguration never hides Claude's status.
    """
    import last_second as ls  # imported lazily so the dashboard loads even if it's busy

    providers = []
    for p in ls.providers():
        entry = {
            "name": p.name,
            "label": p.label,
            "threshold_minutes": p.threshold_minutes,
            "max_usage_percent": p.max_usage_percent,
            "active": False,
            "minutes_left": None,
            "percent": None,
            "triggered": False,
        }
        try:
            minutes_left, percent, meta = p.get_window()
        except Exception as e:  # never let one provider break the dashboard
            entry["error"] = str(e)
            providers.append(entry)
            continue
        if meta is not None:
            entry["active"] = True
            entry["minutes_left"] = round(minutes_left, 1) if minutes_left is not None else None
            entry["percent"] = round(percent, 1) if percent is not None else None
            entry["triggered"] = (
                minutes_left is not None
                and minutes_left <= p.threshold_minutes
                and (percent is None or percent < p.max_usage_percent)
            )
        providers.append(entry)
    return {"providers": providers}


@app.get("/api/analytics")
def get_analytics():
    """Aggregate ideas_done.txt into charts-ready analytics."""
    import collections
    import re as _re

    tag_re = _re.compile(r'\[([A-Za-z][A-Za-z\s/]+?)\]')
    proj_re = _re.compile(r'[Ff]or the (\S+) project')

    entries = []
    if DONE_FILE.exists():
        for line in DONE_FILE.read_text().splitlines():
            m = DONE_LINE.match(line.strip())
            if m:
                entries.append(m.groupdict())

    def bucket(status: str) -> str:
        if status == "ok":
            return "ok"
        if status.startswith("exit-"):
            return "failed"
        if status.startswith("timeout-gaveup"):
            return "timeout-gaveup"
        if status.startswith("timeout"):
            return "timeout-requeued"
        if status.startswith("limit"):
            return "limit-requeued"
        return "other"

    # Status distribution
    status_counts: dict[str, int] = collections.Counter()
    for e in entries:
        status_counts[bucket(e["status"])] += 1

    # Category breakdown (parse first [Tag] from idea text)
    cat_total: dict[str, int] = collections.Counter()
    cat_ok: dict[str, int] = collections.Counter()
    for e in entries:
        m = tag_re.search(e["idea"])
        tag = m.group(1).strip() if m else "untagged"
        cat_total[tag] += 1
        if e["status"] == "ok":
            cat_ok[tag] += 1

    # Project breakdown (top 12)
    proj_total: dict[str, int] = collections.Counter()
    proj_ok: dict[str, int] = collections.Counter()
    for e in entries:
        m = proj_re.search(e["idea"])
        proj = m.group(1) if m else "misc"
        proj_total[proj] += 1
        if e["status"] == "ok":
            proj_ok[proj] += 1
    top_projects = [k for k, _ in proj_total.most_common(12)]

    # Daily runs for last 60 days
    daily_total: dict[str, int] = collections.defaultdict(int)
    daily_ok: dict[str, int] = collections.defaultdict(int)
    for e in entries:
        day = e["ts"][:10]
        daily_total[day] += 1
        if e["status"] == "ok":
            daily_ok[day] += 1

    today = dt.date.today()
    days = [(today - dt.timedelta(days=i)).isoformat() for i in range(59, -1, -1)]

    # Success rate per week (last 12 weeks) for the trend sparkline
    weekly_ok: dict[str, int] = collections.defaultdict(int)
    weekly_total: dict[str, int] = collections.defaultdict(int)
    for e in entries:
        try:
            d = dt.date.fromisoformat(e["ts"][:10])
        except ValueError:
            continue
        week = (d - dt.timedelta(days=d.weekday())).isoformat()  # Monday of that week
        weekly_total[week] += 1
        if e["status"] == "ok":
            weekly_ok[week] += 1
    weeks = [(today - dt.timedelta(weeks=i)).isoformat() for i in range(11, -1, -1)]
    # Align to Monday
    weeks = [(dt.date.fromisoformat(w) - dt.timedelta(days=dt.date.fromisoformat(w).weekday())).isoformat()
             for w in weeks]
    weeks = sorted(set(weeks))[-12:]

    return {
        "total": len(entries),
        "status_counts": dict(status_counts),
        "categories": {
            "labels": list(cat_total.keys()),
            "total": [cat_total[k] for k in cat_total],
            "ok": [cat_ok.get(k, 0) for k in cat_total],
        },
        "projects": {
            "labels": top_projects,
            "total": [proj_total[k] for k in top_projects],
            "ok": [proj_ok.get(k, 0) for k in top_projects],
        },
        "daily": {
            "dates": days,
            "total": [daily_total.get(d, 0) for d in days],
            "ok": [daily_ok.get(d, 0) for d in days],
        },
        "weekly": {
            "dates": weeks,
            "total": [weekly_total.get(w, 0) for w in weeks],
            "ok": [weekly_ok.get(w, 0) for w in weeks],
            "rate": [
                round(weekly_ok.get(w, 0) / weekly_total[w] * 100, 1)
                if weekly_total.get(w) else None
                for w in weeks
            ],
        },
    }


_LOG_START_RE = re.compile(
    r'^\[(\d{2}:\d{2}:\d{2})\] #(\d+) \[[^\]]+\] START: (.+)$'
)
_LOG_COMMITTED_RE = re.compile(
    r'^\[(\d{2}:\d{2}:\d{2})\] #(\d+) committed \(\w[^,]*, (\d+)s\)$'
)
_LOG_TAG_RE = re.compile(r'\[([A-Za-z][A-Za-z\s/]+?)\]')


def parse_log_durations() -> dict[str, dict]:
    """Scan runs/*.log to extract per-tag average run durations (seconds).

    Each log file pairs '#N START: <idea>' lines with '#N committed (ok, Ns)'
    lines.  Duration is only recorded for committed runs (any status) so
    failed/timeout entries are included — they still consumed real quota time.
    Returns {tag: {avg_seconds, count, total_seconds}}.
    """
    tag_times: dict[str, list[int]] = collections.defaultdict(list)

    if not RUNS_DIR.exists():
        return {}

    for log_file in sorted(RUNS_DIR.glob("*.log")):
        try:
            lines = log_file.read_text(errors="replace").splitlines()
        except OSError:
            continue

        ideas: dict[str, str] = {}
        for line in lines:
            m = _LOG_START_RE.match(line.strip())
            if m:
                ideas[m.group(2)] = m.group(3)

        for line in lines:
            m = _LOG_COMMITTED_RE.match(line.strip())
            if m:
                num, secs_str = m.group(2), m.group(3)
                idea = ideas.get(num, "")
                if not idea:
                    continue
                secs = int(secs_str)
                tm = _LOG_TAG_RE.search(idea)
                tag = tm.group(1).strip() if tm else "untagged"
                tag_times[tag].append(secs)

    result: dict[str, dict] = {}
    for tag, times in tag_times.items():
        result[tag] = {
            "avg_seconds": round(sum(times) / len(times)),
            "count": len(times),
            "total_seconds": sum(times),
        }
    return result


@app.get("/api/analytics/durations")
def get_analytics_durations():
    """Per-tag average run duration from log files — proxy for token cost.

    Longer runs burn more tokens; grouping by [Tag] shows which categories
    tend to be expensive vs quick.  Only covers ideas recorded in *.log files
    (batch / masterloop runs); single-idea runs without a batch log are not
    represented.
    """
    raw = parse_log_durations()
    items = sorted(raw.items(), key=lambda x: -x[1]["count"])[:14]
    return {
        "tags": [t for t, _ in items],
        "avg_seconds": [v["avg_seconds"] for _, v in items],
        "counts": [v["count"] for _, v in items],
    }


@app.get("/api/ranking")
def get_ranking():
    """Return pending ideas with per-idea impact, effort, and composite scores.

    Scores mirror last_second.prioritize_ideas() exactly so the ranking panel
    reflects what the auto-prioritize command would produce.
    """
    import last_second as ls
    import re as _re

    ideas = []
    if IDEAS_FILE.exists():
        ideas = [ln.strip() for ln in IDEAS_FILE.read_text().splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]

    # Build the same "recent projects" set that prioritize_ideas uses.
    recent: set[str] = set()
    if DONE_FILE.exists():
        done_lines = [ln.strip() for ln in DONE_FILE.read_text().splitlines() if ln.strip()]
        for ln in done_lines[-20:]:
            m = _re.search(r"For the (\S+) project", ln)
            if m:
                recent.add(m.group(1).lower())

    def _score_parts(idea: str) -> dict:
        text = idea.lower()
        impact = sum(v for kw, v in ls.IMPACT_KEYWORDS.items() if kw in text)
        effort = sum(v for kw, v in ls.EFFORT_KEYWORDS.items() if kw in text)
        composite = impact * 2 - effort * 1.5
        for proj in _re.findall(r"for the (\S+) project", text):
            if proj in recent:
                composite -= 1
        tag_m = _re.search(r'\[([A-Za-z][A-Za-z /]+?)\]', idea)
        proj_m = _re.search(r'[Ff]or the (\S+) project', idea)
        return {
            "idea": idea,
            "impact": impact,
            "effort": effort,
            "composite": round(composite, 2),
            "tag": tag_m.group(1).strip() if tag_m else "",
            "project": proj_m.group(1) if proj_m else "",
        }

    return {"ideas": [_score_parts(i) for i in ideas]}


@app.get("/api/log")
def get_log(lines: int = 100):
    if not WATCH_LOG.exists():
        return {"lines": []}
    return {"lines": WATCH_LOG.read_text().splitlines()[-max(1, min(lines, 2000)):]}


@app.get("/api/token-cache")
def get_token_cache():
    """Return the cached Claude token limit + age without re-running ccusage."""
    import last_second as ls
    return ls.get_token_cache()


@app.get("/api/runs/{name}/diff")
def get_run_diff(name: str):
    """Git-style unified diff of this run vs the previous run (same provider/idea if possible)."""
    run_dir = safe_run_dir(name)
    meta = parse_done_file().get(name, {})
    provider = detect_provider(run_dir)
    idea = meta.get("idea", "")

    def find_previous():
        if not RUNS_DIR.exists():
            return None
        candidates = []
        for p in RUNS_DIR.iterdir():
            if not p.is_dir() or p.name == name or p.name == "summary.json":
                continue
            m = parse_done_file().get(p.name, {})
            candidates.append((p, m))
        # Prefer same provider, then same idea, then most recent.
        candidates.sort(key=lambda x: x[0].name, reverse=True)
        for p, m in candidates:
            if detect_provider(p) == provider and m.get("idea") == idea:
                return p
        for p, m in candidates:
            if detect_provider(p) == provider:
                return p
        return candidates[0][0] if candidates else None

    prev_dir = find_previous()
    if prev_dir is None:
        return {"diff": "No previous run available to diff against.", "against": None}

    files = sorted({p.relative_to(run_dir) for p in run_dir.rglob("*")
                    if p.is_file() and "__pycache__" not in p.parts})
    prev_files = sorted({p.relative_to(prev_dir) for p in prev_dir.rglob("*")
                         if p.is_file() and "__pycache__" not in p.parts})
    all_files = sorted(set(files) | set(prev_files))

    hunks = []
    for rel in all_files:
        a_path = run_dir / rel
        b_path = prev_dir / rel
        a_text = a_path.read_text(errors="replace") if a_path.exists() else ""
        b_text = b_path.read_text(errors="replace") if b_path.exists() else ""
        if a_text == b_text:
            continue
        a_lines = a_text.splitlines()
        b_lines = b_text.splitlines()
        diff = list(difflib.unified_diff(
            b_lines, a_lines,
            fromfile=f"{prev_dir.name}/{rel}",
            tofile=f"{run_dir.name}/{rel}",
            lineterm="",
        ))
        if diff:
            hunks.append("\n".join(diff))

    if not hunks:
        return {"diff": "No file changes between runs.", "against": prev_dir.name}
    return {"diff": "\n\n".join(hunks), "against": prev_dir.name}


@app.get("/api/notes")
def get_all_notes():
    """Return all run notes as {run_name: note_text}."""
    return {"notes": _load_notes()}


def _load_notes() -> dict[str, str]:
    if not NOTES_FILE.exists():
        return {}
    try:
        data = json.loads(NOTES_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def _save_notes(notes: dict[str, str]) -> None:
    NOTES_FILE.write_text(json.dumps(notes, indent=2) + "\n")


class NotePayload(BaseModel):
    note: str


@app.get("/api/runs/{name}/notes")
def get_run_notes(name: str):
    safe_run_dir(name)
    notes = _load_notes()
    return {"note": notes.get(name, "")}


@app.put("/api/runs/{name}/notes")
def put_run_notes(name: str, payload: NotePayload):
    safe_run_dir(name)
    if len(payload.note) > 4000:
        raise HTTPException(400, "note too long (max 4000 chars)")
    notes = _load_notes()
    if payload.note.strip():
        notes[name] = payload.note
    else:
        notes.pop(name, None)
    _save_notes(notes)
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8400")))
