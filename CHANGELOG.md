# Changelog

Built from the git history, `IMPROVEMENTS.md`, and the June review documents
(now in `docs/archive/`). Dates are commit dates.

## 2026-09-13

### Safety
- Fail closed on usage: a missing, failing, empty, non-JSON, or schema-less
  `ccusage` result blocks every launch and shows as `Usage state UNKNOWN` in
  `status`. An allotment that cannot be sized also blocks, unless
  `ALLOW_UNKNOWN_USAGE=1`.
- One launch decision with named gates (`sandbox`, `usage-source`,
  `usage-known`, `hard-floor`, `trigger`, `usage-cap`, `block-budget`), printed
  by `status` and `plan`.
- `status` shows what the usage estimate is anchored to: the largest completed
  block, its date, blocks of history, spread, and a confidence label.
- Hard floor `MIN_MINUTES_LEFT=2` and per-block cap `MAX_IDEAS_PER_BLOCK=3`;
  parallel batches never exceed the cap.
- Every idea must declare a target directory and goal. Runs use that directory
  as cwd and carry an explicit `--permission-mode`. `--add-dir` and
  `--dangerously-skip-permissions` are dropped from `CLAUDE_FLAGS`. Copilot and
  fallback CLIs, which cannot be pinned, are refused unless
  `ALLOW_UNSANDBOXED_PROVIDERS=1`.

### Queue
- `ideas/` store: one file per idea with id, dir, goal, status, attempts,
  last error, created, completed. `ideas_done.txt` is generated from it and
  `ideas.txt` is an inbox.
- New commands: `list`, `add`, `park`, `retry`.
- `scripts/migrate_ideas.py` moved 481 ideas out of the old lists; the done log
  regenerates byte for byte.

### Reporting
- Each run records duration, tokens, the diff left in its target repo, and a
  one-line summary in `.run_records.jsonl`.
- `report --last 30d`: runs, success rate, diff volume, consistently failing ideas.
- Ideas are parked after `AUTO_PARK_AFTER=3` consecutive failures.

### Repository
- Planning documents consolidated into `ROADMAP.md` and this file; originals in
  `docs/archive/`. Deck sources moved to `deck/`.

## 2026-06-25
- PowerPoint explainer deck (`deck/`).
- Four critique specs written (see `ROADMAP.md` for what they asked for).

## 2026-06-24
- Model selection for idea runs: `CLAUDE_MODEL`, `COPILOT_MODEL`, `--model`.

## 2026-06-23
- `completed_ideas()` matches done-log lines with a `-> dest (model)` suffix.

## 2026-06-22
Features, each described in `docs/archive/IMPROVEMENTS.md`:
- Ideas analytics dashboard; historical run analytics; live dashboard status banner.
- `--dry-run` for `run-one`; `plan` dry-run preview; meaningful exit code on `check`.
- GitHub Copilot quota monitoring and its `copilot-usage` doctor.
- Parallel idea execution; per-idea timeouts; smart retry with exponential backoff.
- Multi-provider fallback; input validation framework.
- Webhook/Slack notifier; Discord bot; Datadog metrics export; desktop notifications.
- Saved run presets; run archive search; per-run artifact bundler; replay recording.
- Pause/resume queue; idea ranking panel; queue drag-and-drop; run notes panel.
- Cached auto `TOKEN_LIMIT`; colorized `status`; `ideas.txt` count badge.
- README env-var table and command cookbook.
- Fixed seven test regressions from the batch.

## 2026-06-20
- Smart idea prioritization, auto-generation, run diff viewer, token cache inspector.
- Pause/resume queue (first version).

## 2026-06-19
- Opt-in GitHub Copilot quota monitoring as a second provider.

## 2026-06-17
- Hardened `ccusage` parsing; first test suite.

## 2026-06-16
- Web dashboard (`webapp/`).
- Completed ideas excluded from auto-refill.
- Architectural review (`docs/archive/review-last_second_usage.md`,
  `docs/archive/SUMMARY.md`). Its findings: README trigger threshold drift,
  no usage ceiling on an unsized allotment, timeouts dropping ideas, unpinned
  `ccusage`, no lockfile, no tests. The ceiling, timeouts, tests, and threshold
  drift are fixed; the rest are in `ROADMAP.md`.

## 2026-06-12
- Initial commit: quota watcher feeding queued ideas to `claude -p`.
