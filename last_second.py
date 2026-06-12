#!/usr/bin/env python3
"""Burn leftover Claude Code quota on queued ideas before the 5-hour window resets.

Claude Code subscriptions meter usage in rolling 5-hour blocks. This tool
watches the active block (via `ccusage`, which reads the local transcript
files) and, when the reset is close and usage is still under a threshold,
feeds ideas from ideas.txt to headless Claude Code (`claude -p`) so the
remaining allotment is not wasted.

Commands:
    status   Show window status: minutes left, percent used, pending ideas.
    check    Single check; processes ideas while the trigger conditions hold.
    watch    Loop forever, running a check every CHECK_INTERVAL seconds.
    run-one  Process the next idea immediately, ignoring conditions (testing).

Trigger conditions (env-overridable):
    THRESHOLD_MINUTES  default 10   - minutes left in the block to activate
    MAX_USAGE_PERCENT  default 95   - skip if usage is already past this
    TOKEN_LIMIT        default auto - block token allotment; "auto" uses the
                                      largest completed historical block
    IDEA_TIMEOUT       default 540  - max seconds per idea run (also capped
                                      by the time remaining in the block)
    CHECK_INTERVAL     default 60   - watch-mode polling interval (seconds)
    CLAUDE_FLAGS       default "--permission-mode acceptEdits"
"""

import datetime as dt
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
IDEAS_FILE = BASE_DIR / "ideas.txt"
DONE_FILE = BASE_DIR / "ideas_done.txt"
RUNS_DIR = BASE_DIR / "runs"

THRESHOLD_MINUTES = float(os.getenv("THRESHOLD_MINUTES", "10"))
MAX_USAGE_PERCENT = float(os.getenv("MAX_USAGE_PERCENT", "95"))
TOKEN_LIMIT = os.getenv("TOKEN_LIMIT", "auto")
IDEA_TIMEOUT = int(os.getenv("IDEA_TIMEOUT", "540"))
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "60"))
CLAUDE_FLAGS = os.getenv("CLAUDE_FLAGS", "--permission-mode acceptEdits").split()

IDEA_PROMPT = """\
You are doing opportunistic work on a queued idea while spare Claude Code
quota is available. Work autonomously in the current (empty) directory.

Idea: {idea}

Build a working first implementation of this idea here. Create whatever
files are needed, keep it self-contained, and finish with a SUMMARY.md
describing what you built and how to run it. If the idea is too large to
finish, deliver the most useful runnable slice of it and note in SUMMARY.md
what remains.
"""


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


# ---------- usage window ----------

def find_tool(name: str) -> str:
    """Resolve a CLI that may live in an nvm dir not on cron's minimal PATH."""
    found = shutil.which(name)
    if found:
        return found
    candidates = sorted(glob.glob(os.path.expanduser(f"~/.nvm/versions/node/*/bin/{name}")))
    if candidates:
        return candidates[-1]  # newest node version
    raise RuntimeError(f"'{name}' not found on PATH or in ~/.nvm/versions/node/*/bin")


def get_window():
    """Return (minutes_left, percent_used, block) for the active 5h block.

    Returns (None, None, None) when there is no active block (no recent
    Claude Code activity) — in that case there is no quota at risk of
    expiring, so there is nothing to do.
    """
    out = subprocess.run(
        [find_tool("npx"), "-y", "ccusage@latest", "blocks", "--json"],
        capture_output=True, text=True, timeout=120,
    )
    if out.returncode != 0:
        raise RuntimeError(f"ccusage failed: {out.stderr.strip()[:300]}")
    blocks = json.loads(out.stdout).get("blocks", [])

    active = next((b for b in blocks if b.get("isActive")), None)
    if active is None:
        return None, None, None

    end = dt.datetime.fromisoformat(active["endTime"].replace("Z", "+00:00"))
    minutes_left = (end - dt.datetime.now(dt.timezone.utc)).total_seconds() / 60

    if TOKEN_LIMIT != "auto":
        limit = float(TOKEN_LIMIT)
    else:
        past = [b["totalTokens"] for b in blocks
                if not b.get("isActive") and not b.get("isGap")]
        limit = max(past) if past else 0
    percent = (active["totalTokens"] / limit * 100) if limit else 0.0
    return minutes_left, percent, active


# ---------- idea queue ----------

def pending_ideas() -> list[str]:
    if not IDEAS_FILE.exists():
        return []
    return [ln.strip() for ln in IDEAS_FILE.read_text().splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def pop_idea() -> str | None:
    """Remove and return the first pending idea, preserving comments."""
    if not IDEAS_FILE.exists():
        return None
    lines = IDEAS_FILE.read_text().splitlines()
    for i, ln in enumerate(lines):
        if ln.strip() and not ln.strip().startswith("#"):
            idea = ln.strip()
            del lines[i]
            IDEAS_FILE.write_text("\n".join(lines) + ("\n" if lines else ""))
            return idea
    return None


def mark_done(idea: str, status: str, run_dir: Path) -> None:
    with DONE_FILE.open("a") as f:
        f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M} [{status}] {idea} -> {run_dir.name}\n")


# ---------- running an idea ----------

def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "idea"


def run_idea(idea: str, time_budget_s: int) -> bool:
    run_dir = RUNS_DIR / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{slugify(idea)}"
    run_dir.mkdir(parents=True)
    log(f"Running idea in {run_dir.name} (budget {time_budget_s}s): {idea}")

    cmd = [find_tool("claude"), "-p", IDEA_PROMPT.format(idea=idea), *CLAUDE_FLAGS]
    try:
        result = subprocess.run(
            cmd, cwd=run_dir, capture_output=True, text=True,
            timeout=time_budget_s,
        )
        (run_dir / "claude_output.md").write_text(result.stdout)
        if result.returncode != 0:
            (run_dir / "claude_error.log").write_text(result.stderr)
        status = "ok" if result.returncode == 0 else f"exit-{result.returncode}"
    except subprocess.TimeoutExpired as e:
        (run_dir / "claude_output.md").write_text(
            (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""))
        status = "timeout"

    mark_done(idea, status, run_dir)
    log(f"Idea finished with status: {status}")
    return status == "ok"


# ---------- commands ----------

def cmd_status() -> None:
    minutes_left, percent, active = get_window()
    ideas = pending_ideas()
    if active is None:
        print("No active usage window (no recent Claude Code activity).")
    else:
        print(f"Window resets in : {minutes_left:6.1f} min")
        print(f"Tokens used      : {active['totalTokens']:,}")
        print(f"Usage estimate   : {percent:5.1f}% of allotment "
              f"({'auto' if TOKEN_LIMIT == 'auto' else TOKEN_LIMIT} limit)")
        triggered = minutes_left <= THRESHOLD_MINUTES and percent < MAX_USAGE_PERCENT
        print(f"Trigger          : {'ACTIVE' if triggered else 'idle'} "
              f"(fires at <= {THRESHOLD_MINUTES:g} min left and < {MAX_USAGE_PERCENT:g}% used)")
    print(f"Pending ideas    : {len(ideas)}")
    for idea in ideas[:5]:
        print(f"  - {idea}")


def cmd_check() -> bool:
    """One trigger evaluation. Processes ideas while conditions hold."""
    minutes_left, percent, active = get_window()
    if active is None:
        log("No active window; nothing to do.")
        return False
    log(f"{minutes_left:.1f} min left, {percent:.1f}% used, "
        f"{len(pending_ideas())} idea(s) pending")

    did_work = False
    while True:
        if minutes_left > THRESHOLD_MINUTES:
            break
        if percent >= MAX_USAGE_PERCENT:
            log(f"Usage {percent:.1f}% >= {MAX_USAGE_PERCENT:g}% - not spending more.")
            break
        idea = pop_idea()
        if idea is None:
            log("Idea queue is empty.")
            break
        budget = min(IDEA_TIMEOUT, max(60, int(minutes_left * 60)))
        run_idea(idea, budget)
        did_work = True
        minutes_left, percent, active = get_window()
        if active is None:
            break
    return did_work


def cmd_watch() -> None:
    log(f"Watching usage window (every {CHECK_INTERVAL}s; trigger at "
        f"<= {THRESHOLD_MINUTES:g} min left and < {MAX_USAGE_PERCENT:g}% used). Ctrl+C to stop.")
    while True:
        try:
            cmd_check()
        except Exception as e:  # keep the watcher alive through transient failures
            log(f"check failed: {e}")
        time.sleep(CHECK_INTERVAL)


def cmd_run_one() -> None:
    idea = pop_idea()
    if idea is None:
        print("No pending ideas in ideas.txt")
        sys.exit(1)
    run_idea(idea, IDEA_TIMEOUT)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        cmd_status()
    elif cmd == "check":
        cmd_check()
    elif cmd == "watch":
        cmd_watch()
    elif cmd == "run-one":
        cmd_run_one()
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
