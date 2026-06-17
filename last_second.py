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
    THRESHOLD_MINUTES  default 45   - minutes left in the block to activate
    MAX_USAGE_PERCENT  default 95   - skip if usage is already past this
    TOKEN_LIMIT        default auto - block token allotment; "auto" uses the
                                      largest completed historical block
    IDEA_TIMEOUT       default 540  - max seconds per idea run (also capped
                                      by the time remaining in the block)
    CHECK_INTERVAL     default 60   - watch-mode polling interval (seconds)
    CLAUDE_FLAGS       default "--permission-mode acceptEdits"

Keep-awake guard (WSL -> Windows host; no-op off WSL):
    KEEP_AWAKE              default 1   - 0 disables the guard entirely
    KEEP_AWAKE_LEAD_MINUTES default 30  - start holding the host awake this many
                                          minutes BEFORE the trigger. Set this >=
                                          your Windows sleep timeout, or the box
                                          can doze in the gap before the guard
                                          engages and no cron tick will run.
    KEEP_AWAKE_RENEW_SECONDS default 360 - duration of each keep-awake assertion;
                                          re-asserted every check so it self-heals
                                          (keep > the cron interval, default 300s).
"""

import base64
import datetime as dt
import glob
import json
import os
import random
import re
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
IDEAS_FILE = BASE_DIR / "ideas.txt"
DONE_FILE = BASE_DIR / "ideas_done.txt"
RUNS_DIR = BASE_DIR / "runs"
BACKOFF_FILE = BASE_DIR / ".limit_backoff"  # persists "wait until window reset" across checks
RETRIES_FILE = BASE_DIR / ".idea_retries.json"  # per-idea timeout retry counts
SUGGESTIONS_FILE = Path(os.getenv("SUGGESTIONS_FILE", str(BASE_DIR.parent / "IDEAS_SUGGESTIONS.md")))

THRESHOLD_MINUTES = float(os.getenv("THRESHOLD_MINUTES", "45"))
MAX_USAGE_PERCENT = float(os.getenv("MAX_USAGE_PERCENT", "95"))
TOKEN_LIMIT = os.getenv("TOKEN_LIMIT", "auto")
IDEA_TIMEOUT = int(os.getenv("IDEA_TIMEOUT", "540"))
MAX_IDEA_RETRIES = int(os.getenv("MAX_IDEA_RETRIES", "2"))  # timeout requeues before giving up
REFILL_MINUTES = float(os.getenv("REFILL_MINUTES", "60"))  # auto-pull a suggestion when idle queue & <= this many min left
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


# ---------- colorized output (auto-disabled when piped or NO_COLOR set) ----------

_COLOR = (os.getenv("NO_COLOR") is None) and sys.stdout.isatty()


def _c(text: str, *codes: str) -> str:
    """Wrap text in ANSI codes; no-op when color is disabled."""
    if not _COLOR or not codes:
        return text
    return "".join(f"\033[{code}m" for code in codes) + text + "\033[0m"


def _pct_color(percent: float) -> str:
    code = "32" if percent < 60 else ("33" if percent <= 85 else "31")  # green/amber/red
    return _c(f"{percent:5.1f}%", code)


def _bar(value: float, limit: float, width: int = 12) -> str:
    """Tiny ASCII gauge of value against limit (clamped)."""
    frac = 0.0 if limit <= 0 else max(0.0, min(1.0, value / limit))
    filled = int(round(frac * width))
    return "[" + "#" * filled + "-" * (width - filled) + "]"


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


def _fetch_blocks() -> "list | None":
    """Run `ccusage blocks --json` and return its blocks list.

    Returns None on ANY failure — tool missing, subprocess error, non-zero
    exit, empty/unparseable output, or an unexpected schema. The core safety
    property is "stop spending when the limit is hit", so every uncertainty
    here is resolved toward "no active window / do nothing" by the callers.
    """
    try:
        npx = find_tool("npx")
    except RuntimeError as e:
        log(f"ccusage unavailable: {e}")
        return None
    try:
        out = subprocess.run(
            [npx, "-y", "ccusage@latest", "blocks", "--json"],
            capture_output=True, text=True, timeout=120,
        )
    except (subprocess.SubprocessError, OSError) as e:
        log(f"ccusage call failed: {e}")
        return None
    if out.returncode != 0:
        log(f"ccusage exited {out.returncode}: {out.stderr.strip()[:200]}")
        return None
    if not (out.stdout or "").strip():
        log("ccusage produced no output; treating as no active window.")
        return None
    try:
        data = json.loads(out.stdout)
    except ValueError:
        log("ccusage output was not valid JSON; treating as no active window.")
        return None
    if not isinstance(data, dict):
        return None
    blocks = data.get("blocks", [])
    if not isinstance(blocks, list):
        return None
    return blocks


def get_window():
    """Return (minutes_left, percent_used, block) for the active 5h block.

    Returns (None, None, None) when there is no active block (no recent
    Claude Code activity) or when the ccusage payload is missing/malformed —
    in either case there is no quota we can safely act on, so callers do
    nothing rather than risk a spend on bad data.
    """
    blocks = _fetch_blocks()
    if blocks is None:
        return None, None, None

    active = next((b for b in blocks
                   if isinstance(b, dict) and b.get("isActive")), None)
    if active is None:
        return None, None, None

    try:
        end = dt.datetime.fromisoformat(str(active["endTime"]).replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        log("Active block has no usable endTime; treating as no active window.")
        return None, None, None
    minutes_left = (end - dt.datetime.now(dt.timezone.utc)).total_seconds() / 60

    active_tokens = active.get("totalTokens")
    if not isinstance(active_tokens, (int, float)) or isinstance(active_tokens, bool):
        log("Active block has no usable totalTokens; treating as no active window.")
        return None, None, None

    if TOKEN_LIMIT != "auto":
        try:
            limit = float(TOKEN_LIMIT)
        except ValueError:
            limit = 0
    else:
        past = [b["totalTokens"] for b in blocks
                if isinstance(b, dict) and not b.get("isActive") and not b.get("isGap")
                and isinstance(b.get("totalTokens"), (int, float))
                and not isinstance(b.get("totalTokens"), bool)]
        limit = max(past) if past else 0
    # percent is None when the allotment can't be sized (no completed block and
    # TOKEN_LIMIT=auto) — callers must treat that as "unknown", not "0% used".
    percent = (active_tokens / limit * 100) if limit else None
    return minutes_left, percent, active


# ---------- limit backoff ----------

def get_backoff() -> "dt.datetime | None":
    """Time (UTC) to wait until before trying again, or None if no backoff."""
    if not BACKOFF_FILE.exists():
        return None
    try:
        return dt.datetime.fromisoformat(BACKOFF_FILE.read_text().strip())
    except (ValueError, OSError):
        # Corrupt/empty/unreadable backoff file: fall back to "no backoff" so
        # a garbled timestamp can never silently pin us off forever — but the
        # caller still re-evaluates live conditions before any spend.
        return None


def set_backoff(until: dt.datetime) -> None:
    BACKOFF_FILE.write_text(until.isoformat())


def clear_backoff() -> None:
    BACKOFF_FILE.unlink(missing_ok=True)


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


def requeue_idea(idea: str) -> None:
    """Put an idea back at the top of the queue (it never really ran)."""
    existing = IDEAS_FILE.read_text() if IDEAS_FILE.exists() else ""
    IDEAS_FILE.write_text(idea + "\n" + existing)


def requeue_idea_bottom(idea: str) -> None:
    """Put an idea back at the bottom so it doesn't block the rest of the queue."""
    existing = IDEAS_FILE.read_text() if IDEAS_FILE.exists() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    IDEAS_FILE.write_text(existing + idea + "\n")


def _load_retries() -> dict:
    if not RETRIES_FILE.exists():
        return {}
    try:
        data = json.loads(RETRIES_FILE.read_text())
    except (ValueError, OSError):
        return {}
    # A non-object payload (corruption, a hand-edit gone wrong) would break the
    # .get()/.pop() callers; recover to an empty counter instead.
    return data if isinstance(data, dict) else {}


def bump_retry(idea: str) -> int:
    """Increment and return the timeout-retry count for an idea."""
    counts = _load_retries()
    counts[idea] = counts.get(idea, 0) + 1
    RETRIES_FILE.write_text(json.dumps(counts))
    return counts[idea]


def clear_retry(idea: str) -> None:
    counts = _load_retries()
    if counts.pop(idea, None) is not None:
        RETRIES_FILE.write_text(json.dumps(counts))


# ---------- suggestion auto-refill ----------

def parse_suggestions() -> list[str]:
    """Parse IDEAS_SUGGESTIONS.md into one-line ideas, each prefixed by its project."""
    if not SUGGESTIONS_FILE.exists():
        return []
    ideas, project = [], None
    for ln in SUGGESTIONS_FILE.read_text().splitlines():
        m = re.match(r"^## (.+)$", ln)
        if m and "Table of Contents" not in ln:
            project = m.group(1).strip()
            continue
        mi = re.match(r"^\d+\.\s+(\*\*.+)$", ln.strip())
        if mi and project:
            clean = mi.group(1).replace("**", "").strip()
            ideas.append(f"For the {project} project: {clean}")
    return ideas


def completed_ideas() -> set[str]:
    """Idea texts already finished (ok or gave up) per ideas_done.txt — never re-suggest these.

    Note: 'limit-requeued' is intentionally excluded; those never actually ran.
    """
    if not DONE_FILE.exists():
        return set()
    done = set()
    for ln in DONE_FILE.read_text().splitlines():
        if "[ok]" in ln or "[timeout-gaveup]" in ln:
            m = re.search(r"\]\s+(.+?)\s+->\s+\S+$", ln)
            if m:
                done.add(m.group(1).strip())
    return done


def refill_from_suggestions() -> str | None:
    """Append one random *unused* suggestion to the (empty) idea queue. Returns it, or None."""
    exclude = completed_ideas() | set(pending_ideas())
    pool = [s for s in parse_suggestions() if s not in exclude]
    if not pool:
        return None
    idea = random.choice(pool)
    requeue_idea_bottom(idea)
    return idea


def mark_done(idea: str, status: str, run_dir: Path) -> None:
    with DONE_FILE.open("a") as f:
        f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M} [{status}] {idea} -> {run_dir.name}\n")


# ---------- running an idea ----------

def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "idea"


LIMIT_PATTERN = re.compile(r"hit your session limit|usage limit reached", re.I)


def run_idea(idea: str, time_budget_s: int) -> str:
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
        if result.returncode != 0 and LIMIT_PATTERN.search(result.stdout + result.stderr):
            status = "limit-requeued"
        else:
            status = "ok" if result.returncode == 0 else f"exit-{result.returncode}"
    except subprocess.TimeoutExpired as e:
        (run_dir / "claude_output.md").write_text(
            (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""))
        status = "timeout"

    if status == "limit-requeued":
        requeue_idea(idea)  # not the idea's fault; retry as soon as the window allows
    elif status == "timeout":
        attempt = bump_retry(idea)
        if attempt <= MAX_IDEA_RETRIES:
            requeue_idea_bottom(idea)
            status = f"timeout-requeued ({attempt}/{MAX_IDEA_RETRIES})"
        else:
            clear_retry(idea)
            status = "timeout-gaveup"
    elif status == "ok":
        clear_retry(idea)
    mark_done(idea, status, run_dir)
    log(f"Idea finished with status: {status}")
    return status


# ---------- commands ----------

def cmd_status() -> None:
    minutes_left, percent, active = get_window()
    ideas = pending_ideas()
    if active is None:
        print("No active usage window (no recent Claude Code activity).")
    else:
        print(f"Window resets in : {minutes_left:6.1f} min  "
              f"{_bar(minutes_left, THRESHOLD_MINUTES)}")
        print(f"Tokens used      : {active['totalTokens']:,}")
        if percent is None:
            print("Usage estimate   : unknown (no completed block to size the "
                  "allotment; set TOKEN_LIMIT to enable the usage cap)")
            triggered = minutes_left <= THRESHOLD_MINUTES
        else:
            print(f"Usage estimate   : {_pct_color(percent)} of allotment "
                  f"({'auto' if TOKEN_LIMIT == 'auto' else TOKEN_LIMIT} limit)")
            triggered = minutes_left <= THRESHOLD_MINUTES and percent < MAX_USAGE_PERCENT
        state = _c("ACTIVE", "32", "1") if triggered else _c("idle", "2")
        print(f"Trigger          : {state} "
              f"(fires at <= {THRESHOLD_MINUTES:g} min left and < {MAX_USAGE_PERCENT:g}% used)")
    print(f"Pending ideas    : {len(ideas)}")
    for idea in ideas[:5]:
        print(f"  - {idea}")


def cmd_check() -> bool:
    """One trigger evaluation. Processes ideas while conditions hold."""
    minutes_left, percent, active = get_window()
    if active is None:
        log("No active window; nothing to do.")
        clear_backoff()  # old block ended; any prior limit no longer applies
        return False
    pct_str = "usage unknown" if percent is None else f"{percent:.1f}% used"
    log(f"{minutes_left:.1f} min left, {pct_str}, "
        f"{len(pending_ideas())} idea(s) pending")
    if percent is None:
        log("Cannot size the allotment (no completed block); usage cap disabled. "
            "Set TOKEN_LIMIT to enforce MAX_USAGE_PERCENT.")

    backoff = get_backoff()
    now = dt.datetime.now(dt.timezone.utc)
    if backoff is not None and now < backoff:
        log(f"Usage limit hit earlier; backing off until window resets "
            f"(~{(backoff - now).total_seconds() / 60:.0f} min).")
        return False
    if backoff is not None:
        clear_backoff()  # window has reset; resume normally

    # Auto-refill: if the queue is idle but the refresh is near (and quota remains),
    # pull a random suggestion so the about-to-expire allotment isn't wasted.
    if (not pending_ideas()
            and minutes_left <= REFILL_MINUTES
            and (percent is None or percent < MAX_USAGE_PERCENT)):
        idea = refill_from_suggestions()
        if idea:
            log(f"Queue empty with {minutes_left:.0f} min left (<= {REFILL_MINUTES:g}); "
                f"auto-refilled from suggestions: {idea[:80]}...")
        else:
            log("Queue empty and refresh near, but no suggestions available to refill.")

    did_work = False
    while True:
        if minutes_left > THRESHOLD_MINUTES:
            break
        if percent is not None and percent >= MAX_USAGE_PERCENT:
            log(f"Usage {percent:.1f}% >= {MAX_USAGE_PERCENT:g}% - not spending more.")
            break
        idea = pop_idea()
        if idea is None:
            log("Idea queue is empty.")
            break
        budget = min(IDEA_TIMEOUT, max(60, int(minutes_left * 60)))
        status = run_idea(idea, budget)
        did_work = True
        if status == "limit-requeued":
            reset_at = dt.datetime.fromisoformat(active["endTime"].replace("Z", "+00:00"))
            set_backoff(reset_at)
            log(f"Session limit hit; idea re-queued. Backing off until the window "
                f"resets at {reset_at.astimezone():%H:%M} (no retries until then).")
            break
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
