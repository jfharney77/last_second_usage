#!/usr/bin/env python3
"""One-time migration of the legacy idea lists into the ideas/ store.

Reads (never modifies):
    ideas.txt, ideas_B.txt, ideas_C.txt, ideas_D.txt, ideas_triptris.txt,
    ideas_tutorials.txt   pending queue lines
    ideas_done.txt        run history (one line per outcome)
    .idea_retries.json    failure counts for ideas not otherwise recorded

Writes one file per idea into the output directory (default: ideas/), then
verifies the round trip:
    * the store regenerates ideas_done.txt byte for byte
    * every pending line in the legacy lists is a pending idea in the store

    python3 scripts/migrate_ideas.py                 # write ideas/ and verify
    python3 scripts/migrate_ideas.py --out /tmp/x    # write somewhere else
    python3 scripts/migrate_ideas.py --verify-only   # check an existing store

The legacy files are left in place. Deleting them is a separate, manual step
(see DEFERRED_ACTIONS.md) once `last_second.py status` and `list` look right.
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import last_second as ls  # noqa: E402

QUEUE_FILES = ["ideas.txt", "ideas_B.txt", "ideas_C.txt", "ideas_D.txt",
               "ideas_triptris.txt", "ideas_tutorials.txt"]
DONE_FILE = "ideas_done.txt"
RETRIES_FILE = ".idea_retries.json"


def queue_lines(src: Path) -> list:
    out = []
    for name in QUEUE_FILES:
        path = src / name
        if path.exists():
            out += [ln.strip() for ln in path.read_text().splitlines()
                    if ln.strip() and not ln.strip().startswith("#")]
    return out


def split_done_line(raw: str) -> "tuple[str | None, str | None, str]":
    """(timestamp, status, idea text) for one done-log line; text is the whole
    line when it does not follow the usual `TS [status] idea -> dir` shape."""
    m = ls._DONE_LINE_RE.match(raw)
    if not m:
        return None, None, raw.strip()
    rest = m.group("rest")
    tail = ls._DONE_TAIL_RE.match(rest)
    return m.group("ts"), m.group("status"), (tail.group("idea") if tail else rest).strip()


def _iso(ts: "str | None") -> str:
    if not ts:
        return ""
    try:
        return dt.datetime.strptime(ts, "%Y-%m-%d %H:%M").isoformat(timespec="seconds")
    except ValueError:
        return ""


def build_store(src: Path) -> list:
    ideas, by_text = [], {}

    def idea_for(text: str, created: str) -> "ls.Idea":
        key = ls.parse_idea_target(text)[0]
        if key not in by_text:
            idea = ls.new_idea(text, ideas=ideas, created=created or "migrated")
            ideas.append(idea)
            by_text[key] = idea
        return by_text[key]

    done_path = src / DONE_FILE
    raw_lines = done_path.read_text().splitlines() if done_path.exists() else []
    for seq, raw in enumerate(raw_lines, 1):
        ts, status, text = split_done_line(raw)
        idea = idea_for(text, _iso(ts))
        idea.history.append((seq, raw))
        if status is None:
            continue
        if status == "ok":
            idea.status, idea.attempts, idea.last_error, idea.completed = "done", 0, "", _iso(ts)
        elif status in ("limit-requeued", "no-target") or "-requeued" in status:
            idea.status, idea.last_error = "parked", f"migrated: last run {status}; not in any queue file"
        else:
            if status not in ls._NOT_AN_ATTEMPT:
                idea.attempts += 1
            idea.status, idea.last_error, idea.completed = "failed", status, _iso(ts)

    try:
        retries = json.loads((src / RETRIES_FILE).read_text())
    except (OSError, ValueError):
        retries = {}
    for text, count in (retries.items() if isinstance(retries, dict) else []):
        if not isinstance(count, int):
            continue
        idea = idea_for(text, "")
        if idea.status != "done":
            idea.attempts = max(idea.attempts, count)
            if not idea.history:
                idea.status = "parked"
                idea.last_error = f"migrated from {RETRIES_FILE}: {count} failed attempt(s)"

    for line in queue_lines(src):
        idea = idea_for(line, "")
        idea.status, idea.last_error = "pending", ""

    # Queue order: pending ideas keep their file order, after everything else.
    for n, idea in enumerate(i for i in ideas if i.status == "pending"):
        idea.order = len(ideas) + n
    return ideas


def verify(src: Path, out: Path) -> list:
    """Problems with the store at `out` relative to the legacy files in `src`."""
    ls.IDEAS_DIR = out
    problems = []
    stored = ls.load_ideas()
    done_path = src / DONE_FILE
    original = done_path.read_text() if done_path.exists() else ""
    if not original.endswith("\n") and original:
        original += "\n"
    rendered = ls.render_done_log(stored)
    if rendered != original:
        problems.append(f"{DONE_FILE}: regenerated log differs "
                        f"({len(rendered.splitlines())} vs {len(original.splitlines())} lines)")
    pending_texts = {ls.parse_idea_target(i.text)[0] for i in stored if i.status == "pending"}
    for line in queue_lines(src):
        if ls.parse_idea_target(line)[0] not in pending_texts:
            problems.append(f"pending line missing from store: {line[:80]}")
    ids = [i.id for i in stored]
    if len(ids) != len(set(ids)):
        problems.append("duplicate idea ids")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=ROOT, help="directory holding the legacy files")
    ap.add_argument("--out", type=Path, default=None, help="store directory to write (default SRC/ideas)")
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args(argv)
    src = args.src.resolve()
    out = (args.out or src / "ideas").resolve()

    if not args.verify_only:
        if out.exists() and any(out.glob("*.md")):
            print(f"{out} already holds ideas; refusing to overwrite. Use --verify-only.")
            return 1
        ideas = build_store(src)
        ls.IDEAS_DIR = out
        out.mkdir(parents=True, exist_ok=True)
        for idea in ideas:
            ls.save_idea(idea)
        counts = ls.store_counts(ideas)
        print(f"Wrote {len(ideas)} idea(s) to {out}: "
              + ", ".join(f"{k} {v}" for k, v in counts.items()))

    problems = verify(src, out)
    if problems:
        print("Round trip FAILED:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"Round trip OK: {DONE_FILE} regenerates byte for byte; all pending lines present. "
          f"Legacy files untouched.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
