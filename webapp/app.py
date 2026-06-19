#!/usr/bin/env python3
"""Web frontend for last_second_usage: browse past idea runs (Claude / Copilot).

Reads the existing on-disk state — runs/, ideas_done.txt, ideas.txt,
watch.log — and serves a small dashboard. No database; the filesystem is
the source of truth.

Run:  python3 webapp/app.py   (serves on http://localhost:8400)
"""

import datetime as dt
import os
import re
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))  # so we can reuse last_second's provider logic
RUNS_DIR = BASE_DIR / "runs"
DONE_FILE = BASE_DIR / "ideas_done.txt"
IDEAS_FILE = BASE_DIR / "ideas.txt"
WATCH_LOG = BASE_DIR / "watch.log"
STATIC_DIR = Path(__file__).resolve().parent / "static"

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


@app.get("/api/log")
def get_log(lines: int = 100):
    if not WATCH_LOG.exists():
        return {"lines": []}
    return {"lines": WATCH_LOG.read_text().splitlines()[-max(1, min(lines, 2000)):]}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8400")))
