# Improvement Spec — last_second_usage
**Date:** 2026-09-11

A watcher that spends leftover Claude Code quota: it reads the active 5-hour block via
`ccusage`, and when `minutes_left <= 10` and `usage < 95%` and ideas are pending, feeds
queued ideas to headless `claude -p`. Plus a large tail of generated artifacts — 232 Python
files, five idea lists, five critique specs, a deck.

## 1. Make the usage estimate honest, and fail closed

**Problem.** The plan's real limit is opaque, so the percentage is estimated against your
largest completed historical block. That estimate can be wrong in the direction that costs
you: if the true limit is higher than the historical max, `usage < 95%` reads as "plenty
left" and the tool fires. And if `ccusage` fails or returns something unexpected, the
current behavior on an unparseable response decides whether you burn a block by accident.

**Do.**
- Treat an unavailable or unparseable `ccusage` result as "do not run" — fail closed, log it,
  and surface it in `status`.
- Show the estimate's basis in `status`: which historical block it's anchored to, its date,
  and the confidence (how many blocks of history, spread between them).
- Add a hard floor: never launch when `minutes_left < 2`, and never launch more than N ideas
  per block regardless of the estimate.

**Done when.** Every launch decision is explainable from `status` output, and an unknown
usage state never launches.

## 2. Sandbox what the auto-launched agent is allowed to do

**Problem.** This tool runs `claude -p` unattended, on a timer, with queued prompts, while
nobody is watching. Whatever permission mode those runs inherit is the real blast radius —
and `.idea_retries.json` shows runs do fail and get retried, which means failures happen in
a mode nobody observes.

**Do.**
- Pin every launched run to an explicit working directory per idea, declared in the idea
  file — never the repo root, never `$HOME`.
- Pin the permission mode explicitly in the command rather than inheriting, and document
  exactly what an unattended run may touch.
- Require each idea to declare its target directory and a one-line goal; refuse to launch
  ideas that don't.

**Done when.** An unattended run cannot write outside its declared directory, and the
constraint is visible in `plan` output.

## 3. Consolidate the five idea lists into one queue with state

**Problem.** `ideas.txt`, `ideas_done.txt`, `ideas_tutorials.txt`, `ideas_triptris.txt`,
`ideas_C.txt`, plus `.idea_retries.json` and `watch.log`. Queue state is spread across five
text files and a JSON sidecar, so "what is pending, what failed, what shipped" needs
manual reconciliation — and the retry file is the only place failure is recorded.

**Do.**
- One store: `ideas/` with a file per idea carrying frontmatter (id, target directory, goal,
  status `pending|running|done|failed|parked`, attempts, last error, created, completed).
- `last_second.py list|add|park|retry` operates on it; `ideas_done.txt` becomes generated.
- Migrate the existing five files once with a script, then delete them.

**Done when.** `last_second.py status` reports queue state from one place with no manual
bookkeeping.

## 4. Report what the spent quota produced

**Problem.** The premise is "don't let quota expire." Nothing closes the loop on whether the
spent quota produced anything worth having. Without that, the tool optimizes a metric
(quota used) that isn't the goal (useful work).

**Do.**
- After each run, record: idea id, duration, tokens, files changed (`git diff --stat` in the
  target repo), exit status, and a one-line summary from the run's own output.
- Add `last_second.py report --last 30d`: ideas attempted, success rate, diff volume, and
  the ideas that consistently fail.
- Use that to auto-park ideas that have failed three times, rather than retrying forever.

**Done when.** You can answer "was last month's leftover quota worth spending" from one
command.

## 5. Clean up the repository sprawl

**Problem.** 232 Python files, 46 HTML files, and 32 JS files in a project whose core is
`last_second.py` plus `test_last_second.py`. Five critique specs, `IDEAS_SUGGESTIONS.md`,
`IMPROVEMENTS.md`, `SUMMARY.md`, `review-last_second_usage.md`, a `.pptx`, and a
`build_deck.py`. Most of that tail is output from ideas the tool itself ran, stored in the
tool's own repo.

**Do.**
- Move generated run outputs out of this repo entirely (into the target project, or a
  gitignored `runs/` directory) — the tool should not accumulate its own products.
- Triage the five critique specs plus the three summary/improvement documents into one
  `ROADMAP.md` and one `CHANGELOG.md`.
- Move `build_deck.py`, `POWERPOINT_SPEC.md`, and the `.pptx` under `deck/`.
- Gitignore `watch.log`, `.pytest_cache`.

**Done when.** The repo root is the tool: `last_second.py`, tests, `ideas/`, README,
ROADMAP, CHANGELOG.
