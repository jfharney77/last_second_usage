# Improvements

## [New capability] Ideas analytics dashboard — per-project, per-tag, and timeline views

### What was built

Three complementary additions that let operators see where effort is going.

**`cmd_stats()` — ASCII timeline (`last_second.py`)**

`python3 last_second.py stats` now prints a fourth section after the existing
status/category/project tables:

- **Completion timeline — last 14 days** — a per-day row showing `ok/total`
  counts and a Unicode spark-bar (green `█` for ok, amber `░` for other
  statuses), scaled so the busiest day fills 20 columns.  Today's row is bold.

**`GET /api/analytics/durations` — run-duration endpoint (`webapp/app.py`)**

New endpoint that scans all `runs/*.log` files and extracts per-idea run
durations from the `#N committed (status, Ns)` lines paired against the
matching `#N START: <idea>` lines.  Results are grouped by the `[Tag]` category
in the idea text and returned as:

```json
{
  "tags": ["Polish", "Integration", …],
  "avg_seconds": [214, 318, …],
  "counts": [42, 28, …]
}
```

Because actual token counts are not persisted, run duration is used as a proxy
for token cost — longer runs burn proportionally more tokens.  The endpoint
covers ideas from batch/masterloop log files; single-idea runs without a batch
log are not represented.

Two supporting helpers were also added to `webapp/app.py`:

- `parse_log_durations()` — pure function; scans `runs/*.log`, returns
  `{tag: {avg_seconds, count, total_seconds}}`.
- `_LOG_START_RE` / `_LOG_COMMITTED_RE` — module-level compiled regexes so
  repeated analytics calls don't re-compile.

Also fixed a missing `import json` at the top of `webapp/app.py` (used by the
existing `_load_notes()` but previously not imported).

**"Avg run duration by category" chart (`webapp/static/index.html`)**

A new horizontal bar chart is appended to the Historical analytics panel
beneath the existing "Runs by project" chart.  Categories are sorted
longest-first so the most expensive tags are at the top.  Tooltip shows
`Ns (~N.N min) · N runs` per bar.  Rendered with the same Chart.js setup as
the other analytics charts and gracefully skipped if the `/api/analytics/durations`
endpoint returns no data.

### What remains

- **Actual token counts**: `ccusage` exposes per-block totals but not
  per-idea totals.  Persisting `input_tokens + output_tokens` into a sidecar
  file at `run_idea()` time (e.g. `token_usage.json` in the run dir) would
  replace the duration proxy with real cost data.
- **Single-idea runs**: ideas run via plain `run-one` (without a batch log)
  are not included in the duration chart because there is no `*.log` file that
  pairs START/committed lines.  Adding the same `#1 START: …` / `#1 committed`
  pattern to `run_idea()` output would fill this gap.

---

## `--dry-run` flag for `run-one` [Dev ergo]

Added a `--dry-run` flag to `run-one` for safe pre-flight checks before spending
quota.

### Usage

```
python last_second.py run-one [claude|copilot] --dry-run
```

Prints which idea is next in the queue, the effective time budget, the rendered
prompt length, and an estimated input-token count — without popping the idea from
the queue or invoking any agent.

### What changed

**`last_second.py`**

- `_estimate_tokens(text)` — helper returning `max(1, len(text) // 4)` as a rough
  English-prose token count (4 chars/token heuristic).
- `cmd_run_one(provider_name, dry_run=False)` — new `dry_run` keyword. When set,
  peeks at the first pending idea (no queue mutation), formats the full prompt,
  computes the effective budget (respecting per-idea `[timeout=…]` caps), and
  prints a pre-flight summary. The existing non-dry-run path is unchanged.
- `main()` — parses `--dry-run` from positional args after `run-one` and passes
  it through; provider name is still the first non-flag argument.
- Docstring updated to document the new flag.

**`test_last_second.py`**

- `test_dry_run_prints_idea_and_token_estimate` — output sanity check.
- `test_dry_run_does_not_pop_idea` — queue-immutability invariant.
- `test_dry_run_empty_queue_exits` — graceful exit when nothing is pending.
- `test_dry_run_shows_time_budget` — budget line reflects `IDEA_TIMEOUT`.
- `test_dry_run_respects_idea_cap` — per-idea `[timeout=]` annotation is applied
  to the budget and the raw annotation is preserved in the queue file.
- `test_estimate_tokens_basic` / `test_estimate_tokens_minimum` — unit tests for
  the helper.

## GitHub Copilot quota monitoring (unified, two-provider tool)

Extended `last_second_usage` to monitor **GitHub Copilot** premium-request quota
alongside Claude Code, with a single shared idea queue and one dashboard showing
both services. Copilot support is **opt-in** (`COPILOT_ENABLED=1`); with it off,
behavior is byte-for-byte the same Claude-only tool as before.

### What changed

**`last_second.py`**

- Introduced a small **`Provider`** abstraction so the queue/retry/backoff
  machinery is shared and only the per-service specifics differ: how to read the
  window, the CLI invocation, the transcript filename (which is how a run dir is
  attributed), and the "limit hit" signature.
  - `CLAUDE_PROVIDER` — unchanged behavior (ccusage 5-hour block, `claude -p`,
    `claude_output.md`).
  - `COPILOT_PROVIDER` — monthly allowance, `copilot -p`, `copilot_output.md`.
  - `providers()` returns Claude always, plus Copilot when `COPILOT_ENABLED`.
- **Copilot usage source** (`get_copilot_window` / `parse_copilot_usage` /
  `_fetch_copilot_usage`): reads a JSON usage document from `COPILOT_USAGE_CMD`
  (a shell command printing JSON) or `COPILOT_USAGE_FILE`. Tolerant field
  parsing (`used`/`limit` or `percent`; `quota`/`entitlement`/`included` and
  `resetAt`/`reset` aliases). Follows the existing **safety contract**: any
  missing/malformed/unsizable reading degrades to `(None, None, None)` so the
  tool never spends on bad data.
- `cmd_check` now iterates every enabled provider via a generalized
  `process_provider()` (extracted from the old Claude-only check, logic
  preserved). `cmd_status` prints a window block per provider. Each provider has
  its **own backoff file** so a Copilot limit can't stall Claude (and vice
  versa). `run-one` takes an optional provider arg (`run-one copilot`).
- New env vars: `COPILOT_ENABLED`, `COPILOT_THRESHOLD_MINUTES` (default 1440 =
  24h before the monthly reset), `COPILOT_MAX_USAGE_PERCENT`,
  `COPILOT_USAGE_FILE`, `COPILOT_USAGE_CMD`, `COPILOT_BIN`, `COPILOT_FLAGS`.

**`webapp/app.py` + `static/index.html`**

- New `GET /api/quota` endpoint reuses `last_second.providers()` to report live
  per-provider window status (active, minutes left, percent, triggered),
  isolating per-provider failures so one misconfiguration can't blank the page.
- Dashboard gained a **"Quota — live window status"** panel rendering a card per
  provider (reset countdown, usage gauge, ACTIVE/idle/no-window badge). It polls
  on a slower cadence (120s) than the filesystem-backed run list since it hits
  the live ccusage/Copilot sources. The existing provider filter/badges already
  recognized `copilot`.

**Tests** — added Copilot coverage to `test_last_second.py`: usage parsing
(used/limit, explicit percent, alias spellings), the safety degradations
(missing reset, malformed JSON, no source), the `COPILOT_USAGE_CMD` path,
provider opt-in, and per-provider backoff isolation.

### How to use

```bash
# Claude only — unchanged default:
python3 last_second.py status

# Enable Copilot too. Provide a usage source:
export COPILOT_ENABLED=1
echo '{"used":270,"limit":300,"reset_at":"2026-07-01T00:00:00Z"}' > .copilot_usage.json
# ...or point at a live source that prints the same JSON:
#   export COPILOT_USAGE_CMD='gh api ... | jq ...'

python3 last_second.py status     # now shows both Claude and Copilot windows
python3 last_second.py watch       # watches both; runs queued ideas on whichever is near reset
python3 last_second.py run-one copilot   # force the next idea onto Copilot (testing)

python3 webapp/app.py              # dashboard at :8400 now has a live quota panel
```

### What remains / caveats

- **Copilot has no public per-user quota API** comparable to ccusage's local
  transcripts, so usage is sourced from a JSON document you supply
  (`COPILOT_USAGE_CMD`/`COPILOT_USAGE_FILE`) rather than scraped automatically.
  Wiring a real `gh api` (or scraped) source into `COPILOT_USAGE_CMD` is the one
  remaining integration step and is intentionally left pluggable.
- `COPILOT_BIN`/`COPILOT_FLAGS` default to the `copilot` CLI with
  `--allow-all-tools`; adjust to match your installed Copilot CLI's flags.
- The test suite is written but could not be executed in this environment
  (Python execution was blocked behind an approval gate). Run `python3 -m pytest`
  to validate.

## Live dashboard status banner

Added a persistent status banner between the page header and main content
(`webapp/static/index.html`) that surfaces at-a-glance provider state without
scrolling to the Quota panel.

### What it shows

- **Minutes left** in the current usage window (formatted as min / h / d)
- **Usage %** consumed in that window
- **Armed / Idle / No window** state badge per provider

### Behaviour

- Updates in sync with the existing 120-second quota poll (`loadQuota` /
  `renderQuota`).
- Calls the new `renderBanner(providers)` function on every quota refresh so the
  panel and banner stay consistent with no extra API round-trips.
- When **any provider is ARMED**, the banner background transitions to a subtle
  green tint (`#status-banner.armed`) so the trigger state is visible peripherally.
- The ARMED badge pulses (CSS `@keyframes pulse-armed`) to draw attention while
  the condition holds.
- A "updated HH:MM" timestamp at the right edge shows when the banner last
  refreshed.
- On load, shows "Loading status…" until the first quota fetch resolves.
- No backend changes required; the banner reuses the existing `/api/quota`
  endpoint.

## Dry-run planning preview (`plan` command)

Added a **`plan`** command that previews which queued ideas *would* run right
now — without executing anything or mutating any state. It answers "if a check
fired this instant, what would happen?" so you can sanity-check the queue,
thresholds, and window before committing real quota.

### What changed

**`last_second.py`**

- New **`plan_provider(provider)`** — a read-only twin of `process_provider`.
  It evaluates the same gates in the same order (paused queue, no active
  window, active limit-backoff, window not yet near reset, usage over the cap)
  and reports the first one that applies. When the provider *would* fire, it
  walks the current queue in order and estimates how many ideas fit before the
  window closes, sizing each idea's time budget exactly like the real loop
  (`min(IDEA_TIMEOUT, max(60, minutes_left*60))`). Ideas past the cutoff are
  reported as deferred ("window closes first").
- New **`cmd_plan()`** — prints a per-provider block: live window, the
  gate/verdict (`WOULD FIRE` / `BLOCKED` + reason), the ordered ideas that
  would run with their budgets, and any that would defer.
- Wired `plan` into `main()` and the module docstring; documented in README.

### Safety / non-mutation

The preview never pops, requeues, or marks ideas, never writes backoff/retry
state, and never invokes an idea CLI — it only reads the queue and the live
window (the same quota read `status` already performs). Existing behavior is
unchanged for every other command.

### Tests

Added six tests covering the blocked paths (no window, not near reset, paused),
the triggered path (lists ideas in order with budgets), the time-budget cutoff
(short window defers later ideas), and an explicit assertion that a dry run
leaves `ideas.txt` and the done log untouched.

> Note: the test suite (`pytest`) and a manual smoke run were written and
> reviewed but could not be executed in this session because Python invocation
> required interactive approval that wasn't granted. The new code mirrors the
> already-tested `process_provider` gating and performs no mutations; run
> `python3 -m pytest -q` to confirm.

## [Performance] Cache the auto TOKEN_LIMIT to avoid re-scanning ccusage history

### Problem

In `auto` mode, `get_window()` sizes the block allotment by scanning **every**
block ccusage returns (~30+ on an established install) and taking the peak
`totalTokens` of the completed ones — on every poll (`watch` runs this each
`CHECK_INTERVAL`, default 60s, plus every `status`/dashboard read). That peak is
monotonic: it only ever ratchets up when a freshly-completed block beats the
prior record, so re-deriving it from the full history each time is wasted work.

### Change

- Added `_cached_auto_limit()` — reuses the auto limit already persisted in
  `TOKEN_CACHE_FILE` when it is fresh (within `AUTO_LIMIT_TTL`, default 600s),
  instead of rescanning the block list. The auto branch of `get_window()` now
  consults it first and only falls back to the full `max(past)` scan on a cache
  miss (cold start, stale entry, or `AUTO_LIMIT_TTL<=0`).
- Tagged cache writes with `"limit_source": "auto" | "fixed"` so a cache written
  while `TOKEN_LIMIT` was pinned to a fixed value can never be reused as an auto
  limit. Only `auto`-sourced entries qualify for reuse.
- New env knob `AUTO_LIMIT_TTL` (seconds; `<=0` disables reuse entirely and
  preserves the original always-recompute behavior).

The active block's `totalTokens` (and therefore `percent`) is still read fresh
from ccusage on every call — only the *historical peak* is cached, so live usage
remains accurate; at worst a brand-new record block is reflected up to
`AUTO_LIMIT_TTL` late, which only nudges the denominator and self-heals.

### Tests

- `mock_ccusage` now redirects `TOKEN_CACHE_FILE` into a tmp dir so the new
  cross-call cache can't leak between tests.
- Added `test_auto_limit_reused_from_cache` (a fresh cache supplies the limit
  after the history is dropped) and `test_auto_limit_cache_disabled_recomputes`
  (`AUTO_LIMIT_TTL=0` falls back to recompute → percent `None`).

> Note: `python3 -m pytest -q` could not be executed in this session because
> Python invocation required interactive approval that wasn't granted. The
> change is additive and falls back to the original code path on any cache miss;
> run `python3 -m pytest -q` to confirm the suite (incl. the two new tests).

## [Integration] Webhook/Slack notifier — POST JSON on run completion

Added an opt-in run-completion notifier. When `WEBHOOK_URL` is set, every
finished run (in `run_idea`, right after `mark_done`) POSTs a small JSON
payload describing the run; the watcher and the queue are otherwise unchanged.

### What was added (`last_second.py`)

- Config: `WEBHOOK_URL` (empty = feature off), `WEBHOOK_NOTIFY_ON` (default
  `all`; comma list of statuses, prefix-matched), `WEBHOOK_TIMEOUT` (default 10s).
- `build_notification()` — builds the POST body. A generic webhook gets the full
  structured payload (`event`, `project`, `provider`, `idea`, `status`, `ok`,
  `run_dir`, ISO `timestamp`); a Slack incoming-webhook URL (contains
  `hooks.slack.com`) is auto-detected and gets a Slack-shaped `{"text": …}`
  message so it renders in a channel.
- `_should_notify()` — honors `WEBHOOK_NOTIFY_ON` so e.g. `ok,timeout-gaveup`
  only pings on successes and final timeouts (prefix match covers
  `timeout-requeued (1/2)` etc.).
- `notify_run_complete()` — fires the POST via stdlib `urllib.request` (no new
  deps). Best-effort: any failure is logged and swallowed, so a down webhook
  never interrupts or fails a run. Called once per finished run.
- `notify-test` subcommand — sends a sample notification to verify wiring.

### Docs

- README: new "Run-completion notifications" section + three rows in the env-var
  table; module docstring and command list updated.

### Tests

- Added 7 tests covering status filtering, generic vs Slack payload shape, the
  no-URL/disabled path, a successful POST (mocked `urlopen`), error swallowing,
  and the skip-on-filtered-status path. All HTTP is mocked — no real network.

> Note: `python3 -m pytest -q` could not be executed in this session because
> Python invocation required interactive approval that wasn't granted. The
> change is additive and a no-op unless `WEBHOOK_URL` is set; run the suite to
> confirm (incl. the 7 new `test_*notif*`/`test_*should_notify*` tests).

## [Polish] Historical run analytics — Token usage efficiency and success rate charts

Added a `stats` CLI subcommand and an interactive analytics panel in the
webapp dashboard that visualize the full `ideas_done.txt` history.

### `stats` command (`last_second.py`)

New **`cmd_stats()`** / **`parse_done_entries()`**:

- `parse_done_entries()` — shared parser for `ideas_done.txt`; returns a list
  of `{ts, status, idea, dir}` dicts. Same regex as `webapp/app.py`'s
  `DONE_LINE` so both consumers stay in sync.
- `cmd_stats()` — prints three sections to the terminal:
  1. **Headline** — total runs, successful count, overall success-rate %.
  2. **Status breakdown** — counts + ASCII fill bar per bucketed status
     (`ok`, `failed`, `timeout-requeued`, `timeout-gaveup`, `limit-requeued`).
  3. **Success rate by category** — top 10 `[Tag]` categories from idea text,
     each showing ok/total and a fill bar.
  4. **Top projects by run count** — top 10 projects from "For the X project"
     prefix, same format.
- Wired into `main()` and module docstring.

### Analytics panel (`webapp/app.py` + `static/index.html`)

New **`GET /api/analytics`** endpoint aggregates `ideas_done.txt` into:
- Status distribution (bucketed counts)
- Category breakdown (labels, total, ok)
- Top-12 project breakdown (labels, total, ok)
- Daily run series for the last 60 days (total + ok)
- Weekly success-rate series for the last 12 weeks (%)

New full-width **"Historical analytics"** panel at the bottom of the
dashboard, rendered with **Chart.js 4.4.4** (CDN):

| Chart | Type | What it shows |
|---|---|---|
| Daily runs — last 60 days | Stacked bar | ok vs other per day; quick spot of active periods |
| Weekly success rate | Area line | % of runs that completed successfully per week |
| Status distribution | Doughnut | Share of each bucket: ok/failed/timeout/limit-requeued |
| Success rate by category | Horizontal bar | Total vs ok per `[Tag]`; reveals which tags are risky |
| Runs by project (top 12) | Horizontal bar | Which projects get the most ideas run |

Five headline stat cards above the charts show: total runs, successful runs,
success rate %, runs today, and projects touched.

Charts are rendered on load, refresh every 120 s alongside the quota panel,
and gracefully degrade (empty stats div) if the endpoint is unavailable.

### Tests (`test_last_second.py`)

Added 7 tests:
- `test_parse_done_entries_empty` — missing file → empty list
- `test_parse_done_entries_basic` — parses ok/exit-1; skips comments/malformed
- `test_parse_done_entries_various_statuses` — all status variants present
- `test_cmd_stats_empty_file` — prints "No historical runs" message
- `test_cmd_stats_with_data` — output contains totals, categories, projects
- `test_cmd_stats_success_rate_calculation` — 3/4 ok prints "75"

### Usage

```bash
# Terminal
python3 last_second.py stats

# Webapp (run from last_second_usage/ dir)
python3 webapp/app.py
# Open http://localhost:8400 — scroll to "Historical analytics"
```

## [Polish] Colorized `status` output — ANSI colors for trigger state and usage bands

Enriched the `status` command with per-field ANSI coloring so a scan of
the terminal immediately reveals what state each provider is in.

### What changed (`last_second.py`)

**New color helpers**

- `_min_color(minutes, threshold)` — colorizes the minutes-left value: **red**
  when inside the trigger window (≤ threshold), **amber** approaching (≤ 2×
  threshold), **green** when safe.
- `_minutes_bar_code(minutes, threshold)` — returns the matching ANSI code
  for the time bar fill, matching the same three bands.
- `_bar` gained an optional `fill_code` parameter — when provided, the
  filled `#` characters are wrapped in that ANSI code, leaving the unfilled
  `-` characters plain. Callers that pass no `fill_code` get the original
  plain-text bar, so existing call sites are unaffected.

**`_status_for` (one provider block)**

- Provider header rendered bold + underlined for visual separation.
- "Resets in" value colorized via `_min_color`; bar fill colorized via
  `_minutes_bar_code`. The trigger threshold is shown in amber alongside the bar.
- Tokens / requests line bolded for scannability.
- Usage-percent bar: fill color is green/amber/red matching `_pct_color`
  breakpoints (< 60% / 60–85% / > 85%). Usage cap shown in amber next to bar.
- Trigger state: `● ACTIVE  firing now` (green bold) vs `○ idle  fires in ~N min`
  (dim) or `○ idle  usage cap reached` (amber).

**`cmd_status`**

- Added a short bold header `last_second_usage — quota monitor` with a dim
  horizontal rule above the provider blocks.
- Ideas count: green when there are queued ideas, amber when the queue is empty.
- Shows first 5 ideas with a dim bullet; remaining count displayed in dim text.
- Queue state: `▶ active` (green) / `■ PAUSED` (amber bold).

All coloring is auto-suppressed when stdout is not a TTY or `NO_COLOR` is set,
preserving the existing plain-text behavior for piped/cron use.

## Copilot usage-source doctor (`copilot-usage`)

The Copilot provider already existed end-to-end (window reading, status, plan,
run-one, webapp). The remaining gap was **setup debuggability**: because every
"absent window" cause — Copilot disabled, no source configured, a failing
command, an unreadable file, malformed JSON, or a document with no reset time —
all collapse to the same `status` line ("No active usage window"), a
misconfigured source looked identical to a correctly-idle one. There was no way
to validate a `COPILOT_USAGE_CMD` / `COPILOT_USAGE_FILE` setup short of waiting
for a real check and reading the log.

### What changed

**`last_second.py`**

- `copilot_diagnostics()` — new pure-inspection helper that returns a structured
  report (`enabled`, `source`, `source_detail`, `raw`, `minutes_left`,
  `percent`, `reset_at`, `would_trigger`, `ok`, `notes`). It reuses the existing
  `_fetch_copilot_usage` / `parse_copilot_usage` (no logic duplication) and
  classifies *why* a window is absent, computing the trigger decision exactly
  the way `process_provider` / `_status_for` do (`minutes_left <= threshold`
  and, when the allotment is sized, `percent < cap`). Runs nothing and mutates
  no state.
- `cmd_copilot_usage()` + new `copilot-usage` subcommand — renders the report
  with the project's existing color helpers (source, parsed reset/usage/trigger,
  actionable notes). **Exits non-zero** when the source is unusable so a setup
  script can gate on it, and prints an example usage JSON to copy.
- Module docstring help text lists the new command.

**Sample + ignores**

- Added `.copilot_usage.example.json`, a committed template of the minimal
  usage shape, referenced by both the doctor output and the README.
- `.gitignore` now ignores the live `.copilot_usage.json` and the
  `.limit_backoff_copilot` state file (the `.example.json` stays committed).

**Tests** — 7 new cases in `test_last_second.py` covering no-source, malformed
JSON, missing reset time, the happy path (`would_trigger` True), cap-blocks-
trigger, percent-unknown (cap disabled, time-only trigger), and an explained
`COPILOT_USAGE_CMD` failure. Existing behavior is untouched.

> Note: this environment's permission policy blocked running Python/pytest, so
> the new tests were written to the existing fixtures/conventions but not
> executed here — run `python -m pytest -q` to confirm.

## Discord bot integration — control runs from a chat channel

Added a Discord control surface so the queue can be driven from a phone or
shared channel instead of a terminal. Two complementary pieces, both opt-in and
both leaving the default Claude-only behavior untouched:

**Inbound — the `discord` command (control bot)**

- New `python3 last_second.py discord` runs a small `discord.py` bot that listens
  for prefixed commands and replies with the *exact* output of the matching CLI
  command. Supported: `!status`, `!plan`, `!ideas`, `!add <idea>`, `!pause`,
  `!resume`, `!check`, `!stats`, `!run [claude|copilot]`, `!help`.
- The command bodies are reused verbatim via `_capture_text()`, which captures a
  `cmd_*` function's stdout (color is already auto-disabled off a TTY, so replies
  are clean text). The dispatch lives in a pure, testable
  `handle_discord_command(name, arg)` — no gateway needed to unit-test it.
- Access control: `DISCORD_CHANNEL_ID` and `DISCORD_ALLOWED_USERS` (comma list)
  gate which channel/users may issue commands; empty means unrestricted. The
  prefix is configurable via `DISCORD_PREFIX` (default `!`).
- Robustness: long commands (`!check`, `!run`) run in a worker thread so the
  gateway heartbeat never stalls; a failing command replies with the error
  instead of crashing the bot; replies are chunked to Discord's 2000-char limit.
- Graceful degradation: no `DISCORD_BOT_TOKEN` prints step-by-step setup help and
  exits non-zero; a missing `discord.py` package prints the `pip install` hint.
  The package is **not** a hard dependency — importing `last_second` and every
  other command work without it.

**Outbound — Discord webhook auto-detection**

- `build_notification()` now recognizes a `discord.com/api/webhooks` URL and
  sends a Discord-shaped `{"content": …}` message (alongside the existing Slack
  and generic-webhook shapes), so run-completion pings can post to the same
  channel without running the bot. `notify-test` reports the detected kind.

**Docs** — README gains a "Discord control bot" section with the command table
and setup notes; the env-var table and module docstring list the new variables
and command.

**Tests** — 13 new cases in `test_last_second.py` covering the help/unknown
replies, `!ideas` (including comment exclusion and empty queue), `!add`
append-to-bottom and its usage hint, `!run` provider/empty-queue guards, the
channel/user authorization matrix, reply chunking under the 2000-char cap, and
the Discord webhook payload shape.

> Note: this environment's permission policy blocked running Python/pytest, so
> the new code and tests follow the existing fixtures/conventions but were not
> executed here — run `python -m pytest -q` to confirm.

## Parallel idea execution

Added optional concurrency so a single near-reset window can burn through
several independent ideas at once instead of strictly one-at-a-time. Controlled
by the new `MAX_PARALLEL_IDEAS` env var (default `1` = sequential, so existing
behavior is byte-for-byte unchanged).

### What changed

**`last_second.py`**

- New `MAX_PARALLEL_IDEAS` constant (`max(1, int(env))`, default `1`) plus an
  entry in the module docstring and README env-var table.
- `process_provider()` now pops a *batch* of up to `MAX_PARALLEL_IDEAS` ideas
  per loop iteration and runs them concurrently via a `ThreadPoolExecutor`
  (`subprocess.run` per idea releases the GIL, so threads give real wall-clock
  parallelism). The shared time budget, usage-cap gating, limit-requeue/backoff
  handling, and window re-check between batches are all preserved. With the
  default of `1`, each "batch" is a single idea and the path collapses to the
  original sequential loop (no thread pool used).
- Concurrency-safety for the shared state files: a module-level `_FILE_LOCK`
  (`threading.RLock`) now guards every queue/retry/done-log mutation
  (`pop_idea`, `requeue_idea`, `requeue_idea_bottom`, `bump_retry`,
  `clear_retry`, `mark_done`) so parallel `run_idea` workers can't clobber each
  other's writes.
- `run_idea()` now picks a collision-free run directory (appends `-2`, `-3`, …)
  when two concurrent runs share the same second-and-slug timestamp, instead of
  crashing on `FileExistsError`.
- `plan_provider()` (the `plan` dry-run) mirrors the new timing: it groups the
  queue into batches of `MAX_PARALLEL_IDEAS` and charges one budget's worth of
  wall-clock per batch, so the predicted cutoff matches what the real loop would
  do. At the default of `1` this is identical to the previous per-idea estimate.

### Behavior / compatibility

- Default unchanged: `MAX_PARALLEL_IDEAS=1` reproduces the exact prior
  sequential behavior, including all existing `plan`/queue tests.
- To run, e.g., three ideas at once near a reset: `MAX_PARALLEL_IDEAS=3`.

> Note: as with the prior entry, the environment's permission policy blocked
> running Python/pytest here, so the change was verified by inspection against
> the existing tests (default `MAX_PARALLEL_IDEAS=1` keeps `plan_provider`
> output identical). Run `python -m pytest -q` to confirm.

## [Robustness] Multi-provider fallback — retry a failed run on a second provider

When the primary provider (Claude) dies mid-run with a **rate limit** or a
**server-side (5xx / overloaded) error** — both transient and not the idea's
fault — the same idea is automatically retried once on a **fallback provider**
(e.g. a GPT-4o CLI wrapper, or the existing Copilot provider). The run is then
attributed to whichever provider ultimately completed it. Opt-in and **off by
default**, so single-provider behavior is byte-for-byte unchanged.

### What changed

**`last_second.py`**

- New opt-in config (module docstring + constants): `FALLBACK_ENABLED` (default
  `0`), `FALLBACK_PROVIDER` (default `gpt-4o`; the special value `copilot`
  reuses the already-configured Copilot provider), `FALLBACK_BIN` (a CLI invoked
  as `<bin> -p <prompt> <flags>`, e.g. a small GPT-4o/OpenAI wrapper), and
  `FALLBACK_FLAGS`.
- New `SERVER_ERROR_PATTERN` (5xx codes incl. Anthropic's `529 Overloaded`,
  plus "internal server error / overloaded / service unavailable / bad gateway /
  gateway timeout / api error") alongside the existing rate-limit `LIMIT_PATTERN`.
- New `fallback_provider(primary)` resolver: returns the configured fallback
  `Provider` (Copilot alias or a generic CLI provider built from `FALLBACK_*`),
  or `None` when disabled, unconfigured, or when it would just re-run the same
  provider that failed. Its quota-window fields are inert — a fallback is only
  ever invoked to *run* an idea, never polled for a window.
- `run_idea()` refactored: the subprocess execution + transcript writing is now
  a reusable `_execute_run()` returning `(raw_status, combined_output)`, and the
  unique-run-dir logic is `_make_run_dir()`. `run_idea()` orchestrates: on a
  fallback-eligible failure (`_is_fallback_failure()` — a rate limit or a 5xx),
  it runs the idea once on the fallback; if that succeeds it marks the idea
  `ok`, notifies, and **logs the completing provider + its run dir**. The run
  dir holds the fallback's own transcript (e.g. `gpt-4o_output.md`), so the
  webapp/run-dir provider attribution works automatically. A `_is_fallback`
  guard prevents recursion.
- If the fallback also fails (or none is configured), the original primary
  handling is preserved exactly — rate limits requeue, other exits stay
  terminal — so the failure path is unchanged when fallback can't help.

### Behavior / compatibility

- Default unchanged: with `FALLBACK_ENABLED=0`, `run_idea()` behaves exactly as
  before (only an internal refactor into `_execute_run`/`_make_run_dir`).
- The done-file status for a fallback-completed run stays exactly `ok`, so all
  existing analytics/webapp success-rate counters keep working untouched;
  provider attribution comes from the log line, the webhook notification's
  `provider` field, and the run dir's transcript filename.
- Enable with, e.g.: `FALLBACK_ENABLED=1 FALLBACK_PROVIDER=copilot`, or
  `FALLBACK_ENABLED=1 FALLBACK_BIN=./gpt4o-cli FALLBACK_FLAGS="--yes"`.

### Tests

- Added `test_last_second.py` coverage: `_is_fallback_failure` (limit + 5xx
  match, plain failures/timeouts excluded), `fallback_provider` (disabled by
  default, `copilot` alias, generic-CLI `build_cmd`, never re-runs the same
  provider), and three `run_idea` end-to-end cases (5xx → fallback completes and
  is attributed; disabled → no fallback; fallback also fails → primary requeue
  handling preserved).

> Note: as with the prior entries, the environment's permission policy blocked
> running Python/pytest here, so the change was verified by inspection. The
> fallback path is fully gated behind `FALLBACK_ENABLED` (default off), so the
> existing suite is unaffected. Run `python -m pytest -q` to confirm.

## [Integration] Saved run presets — re-run favorite idea combinations

Lets you snapshot a set of queued ideas under a name and re-load it later
without rebuilding the queue by hand (e.g. a recurring "weekly polish pass" or a
curated demo set). A new `presets` command and a small `.run_presets.json` store.

### What changed (`last_second.py`)

- New `PRESETS_FILE = BASE_DIR / ".run_presets.json"` constant (git-ignored),
  holding `{name: {"created": iso, "ideas": [...]}}`.
- Helpers, all under the existing `_FILE_LOCK` so they're consistent with the
  rest of the queue-state mutations:
  - `_load_presets()` / `_save_presets()` — JSON load with the same
    corruption tolerance as `_load_retries()` (a non-object/garbage payload
    degrades to `{}` rather than crashing).
  - `save_preset(name, ideas)` — snapshot, overwriting any existing name.
  - `load_preset(name, replace=False)` — append the preset's ideas below the
    current queue, or with `replace=True` swap out the pending ideas while
    preserving leading comments/blank lines. Reuses the same trailing-newline
    discipline as `requeue_idea_bottom`. Returns `None` for an unknown name.
  - `delete_preset(name)` — remove, returning whether it existed.
- `cmd_presets()` dispatches the `list | save | show | load [--replace] |
  delete` subcommands from `sys.argv`, with friendly errors and non-zero exits
  for missing names / unknown presets / empty-queue saves. `list` is the default
  when no subcommand is given.
- Wired into `main()` (`presets` → `cmd_presets`) and documented in the module
  docstring (command list + a dedicated subcommand block).

### Docs

- `README.md`: new "Saved run presets" section with the full command set, plus a
  one-line mention in the Usage block.
- `.gitignore`: ignore `.run_presets.json` alongside the other local state files.

### Behavior / compatibility

- Purely additive: no existing command, file format, or queue behavior changes.
  The queue is still plain `ideas.txt`; presets only read from / write to it via
  the existing `pending_ideas()` and the same newline/comment conventions.

### Tests (`test_last_second.py`)

- Added `PRESETS_FILE` to the `state_files` fixture and ten tests covering:
  save snapshots only pending ideas (comments excluded); append vs. `--replace`
  load (replace keeps comments, drops old ideas); unknown-name load returns
  `None`; delete idempotence; overwrite-on-save; corrupt-file recovery; and the
  `cmd_presets` save/list and load `--replace` paths (incl. the empty-queue
  `SystemExit`).

> Note: as with the prior entries, the environment's permission policy blocked
> running Python/pytest here, so the change was verified by inspection and
> `py_compile` could not be run either. The feature is additive and gated behind
> a new command, so the existing suite is unaffected. Run `python -m pytest -q`
> to confirm.

## [UX] Idea ranking panel — sortable queue view by impact, effort, and composite score

Replaced the flat "Pending ideas" list in the webapp dashboard with a **sortable
ranking table** that scores each queued idea across three dimensions and lets you
re-sort the view with a single click.

### What changed

**`webapp/app.py`**

- New `GET /api/ranking` endpoint that reads the pending queue (`ideas.txt`),
  builds the same "recent projects" set as `prioritize_ideas()`, and returns each
  idea with four computed fields:
  - `impact` — sum of matched `IMPACT_KEYWORDS` weights (new-capability > integration/robustness/performance > ux/polish/docs)
  - `effort` — sum of matched `EFFORT_KEYWORDS` weights (web-ui/dashboard > integration/new-capability > dev-ergo/polish/docs)
  - `composite` — `impact × 2 − effort × 1.5` minus a 1-point recency penalty for projects processed in the last 20 done entries (mirrors `score_idea` exactly)
  - `tag` and `project` parsed from the idea text for display
- Reuses `last_second.IMPACT_KEYWORDS` / `EFFORT_KEYWORDS` constants directly so
  the ranking and the `prioritize` CLI stay in sync with no duplication.

**`webapp/static/index.html`**

- "Pending ideas" panel replaced by **"Idea ranking — queue"** panel spanning the
  full side area.
- Four sort buttons: **Composite ↓** (default), **Impact ↓**, **Effort ↑
  (easiest first)**, **Queue order** (file order, as-is).
- Table columns: position `#`, idea (tag badge + project prefix + title),
  Impact, Effort, Score. Score cells are color-coded: green (≥3), amber (≥1),
  dim (0), red (<0).
- Panel is scrollable up to 420px; updates every 30s alongside the run list.
- `load()` no longer fetches `/api/pending` (the ranking endpoint covers the
  same data with richer output).

### Usage

```bash
python3 webapp/app.py   # http://localhost:8400
# "Idea ranking — queue" panel shows all pending ideas with scores.
# Click "Impact ↓" to lead with high-value ideas, or "Effort ↑" to find
# quick wins. "Composite ↓" balances both (default; matches `prioritize` order).
```

### What remains

- **Drag-to-reorder**: ideas can be re-sorted in the view but the file isn't
  mutated; a drag-and-drop that writes back to `ideas.txt` via a new
  `POST /api/reorder` endpoint is the natural next step (tracked as the
  "Queue drag-and-drop" queued idea).
- **Token-burn estimate**: the "token burn" sort option mentioned in the feature
  description would require historical per-tag token data that isn't yet persisted
  at run time. Effort is a reasonable proxy for now.

## [Integration] Run archive search — searchable history keyed by project, slug, and date

Added an `archive` command that turns the run history into a searchable index.
Every finished run is already logged to `ideas_done.txt` (`<ts> [status] <idea>
-> <run-dir>`) with its outputs under `runs/<date>-<time>-<slug>/`, but there was
no way to look a past run up short of grepping. `archive` makes that history
queryable along the three natural keys: **project**, **idea slug**, and **date**.

### What it does

- `build_archive_index()` enriches each `parse_done_entries()` row into a record
  with `date` (YYYY-MM-DD), `project` (parsed from the idea text), `tag`, `slug`
  (the run-dir name minus its `YYYYMMDD-HHMMSS-` prefix), and `exists` (whether
  the `runs/` dir is still on disk).
- `search_archive(records, ...)` applies AND filters: `project`/`slug`/`text` are
  case-insensitive substring matches; `date`/`status` are prefix matches (so
  `--date 2026-06` spans a month and `--status timeout` covers every timeout
  variant).
- `cmd_archive()` parses flags, sorts matches newest-first, and prints a colored
  date/status/project/slug line plus the full idea text per run. Runs whose
  output dir has been deleted are flagged `(run dir gone)`.

The project/tag regexes were lifted out of `cmd_stats` into module-level
`PROJECT_RE` / `IDEA_TAG_RE` so both commands classify entries identically.

### Usage

```bash
python3 last_second.py archive weather                # free text over idea/slug/project
python3 last_second.py archive --project triptris --status ok
python3 last_second.py archive --date 2026-06         # whole month (prefix)
python3 last_second.py archive --slug discord --json  # machine-readable output
python3 last_second.py archive --all                  # every match (default limit 20)
```

### Tests

Added 11 tests covering index enrichment, each filter (project/slug/date/status/
free-text), AND-combination, newest-first ordering, empty-archive and no-match
paths, `--json`, and `--limit` truncation. (The sandbox blocked invoking Python,
so the suite could not be executed here; tests follow the existing
`parse_done_entries`/`cmd_stats` patterns and rely only on already-tested
helpers.)

### What remains

- **Cross-link to run contents**: the archive matches on metadata only; grepping
  *inside* each run's `claude_output.md`/`SUMMARY.md` (à la the projects_landing
  "search inside README" idea) would let you find runs by what they produced.
- **Web dashboard surface**: the search is CLI-only; exposing it via a
  `/api/archive` endpoint in `webapp/app.py` is a natural follow-up.

## [Dev ergo] Meaningful exit code on `check`

`check` now exits **0** when at least one idea fired during the evaluation,
and **1** when no idea ran (conditions not met, queue empty, paused, or all
providers blocked). This lets cron jobs and shell scripts branch on the result:

```bash
# Run and take action only if something actually fired
python3 last_second.py check && notify-send "Ideas ran!"

# Cron: mail the log only on active runs  
0 * * * * python3 last_second.py check && mail -s "ideas ran" me@example.com < /dev/null
```

### What changed

**`last_second.py`** — one-line change in `main()`:

```python
# before
elif cmd == "check":
    cmd_check()

# after
elif cmd == "check":
    sys.exit(0 if cmd_check() else 1)
```

`cmd_check()` already returned a `bool` (`did_work`) — the exit code just
surfaces that value to the shell. No other behavior changes; `watch` mode calls
`cmd_check()` directly and is unaffected.

## [Polish] Desktop notification when a run fires

Fires a system toast notification when an idea starts running and again when it
completes, so the trigger is visible without watching the terminal.

### What changed (`last_second.py`)

- New **`DESKTOP_NOTIFY`** constant (default `1`; set to `0` to suppress all
  toasts) near the other notifier config vars. Documented in the module docstring.
- **`_is_wsl()`** — reads `/proc/sys/kernel/osrelease` to detect WSL; safe
  `OSError` fallback returns `False`.
- **`notify_desktop(summary, body="")`** — best-effort toast dispatcher:
  1. **`notify-send`** (native Linux desktops) — `--app-name=last_second_usage`,
     8-second expiry.
  2. **PowerShell WinRT toast** (WSL → Windows) — uses the built-in
     `Windows.UI.Notifications` WinRT API via `powershell.exe`, no extra packages
     required. Triggered only when `_is_wsl()` and `powershell.exe` is on PATH.
  3. **`osascript`** (macOS) — `display notification` with title.
  - Falls back silently if no tool is found. Exceptions are caught and logged
    (same best-effort contract as `notify_run_complete`).
  - Double-quotes in summary/body are replaced with single-quotes before
    embedding in shell strings, preventing injection.
- **`run_idea()`** — two new `notify_desktop` calls:
  - On start (right after the "Running idea" log): `"last_second_usage: running
    idea"` + truncated idea text, so you see the trigger fire immediately.
  - On completion (after `mark_done`/`notify_run_complete`): `"last_second_usage:
    idea <status>"` + truncated idea text.
  - Also fires on fallback-provider success (between `notify_run_complete` and
    the `return "ok"`), indicating the fallback completed the work.

### Tests (`test_last_second.py`)

Added 5 tests:
- `test_notify_desktop_disabled` — `DESKTOP_NOTIFY=False` → no subprocess.
- `test_notify_desktop_uses_notify_send` — `notify-send` first when available.
- `test_notify_desktop_uses_powershell_on_wsl` — PowerShell path on WSL.
- `test_notify_desktop_swallows_errors` — `OSError` from subprocess never raises.
- `test_notify_desktop_sanitizes_quotes` — double-quotes → single-quotes in PS script.

### What remains

- **`notify-test` extension**: the existing `notify-test` command only covers
  webhook notifications; a parallel `--desktop` flag could fire a test toast for
  quick setup verification.
- **Custom urgency / icon**: `notify-send` supports `--urgency` and `--icon`;
  these could be exposed as `DESKTOP_NOTIFY_URGENCY` / `DESKTOP_NOTIFY_ICON` env
  vars if operators want finer control.

## [Docs] Single env-var reference table in README

Consolidated every supported env var into one reference table in the
"Configuration (env vars)" section of `README.md`. Two previously undocumented
vars were added:

| Var | Where used |
|---|---|
| `AUTO_LIMIT_TTL` | Seconds to reuse the cached auto TOKEN_LIMIT before rescanning ccusage history (default 600; 0 = always recompute). Placed adjacent to `TOKEN_LIMIT`. |
| `DESKTOP_NOTIFY` | `0` suppresses desktop toast notifications on start/completion. Placed adjacent to the other notifier vars. |

All other vars (`THRESHOLD_MINUTES`, `MAX_USAGE_PERCENT`, `TOKEN_LIMIT`,
`IDEA_TIMEOUT`, `MAX_PARALLEL_IDEAS`, `MAX_IDEA_RETRIES`, `REFILL_MINUTES`,
`SUGGESTIONS_FILE`, `CHECK_INTERVAL`, `CLAUDE_FLAGS`, and all Copilot /
fallback / webhook / Discord vars) were already present and were verified
against `last_second.py` `os.getenv` calls — defaults and descriptions match
the source.

## [UX] Pause/resume queue — timestamped, contextual feedback

The `pause` and `resume` commands existed as minimal sentinels (create/delete a
`.paused` file, print a one-liner). This enhancement makes them more informative:

### What changed (`last_second.py`)

- **`.paused` file** now stores JSON `{"paused_at": "<ISO UTC>", "reason": "<optional>"}` instead of the plain string `"paused"`. `is_paused()` still just checks `exists()` so the guard in `process_provider` / `plan_provider` is unchanged.

- **`_pause_info() -> dict`** — reads and parses the JSON metadata; returns `{}` gracefully for any missing/malformed/legacy-plain-text file (backward-compatible with files written by earlier versions).

- **`_pause_duration_str(iso) -> str`** — formats elapsed time since pause as `Ns`, `Nm`, or `N.Nh`.

- **`cmd_pause()`** — enhanced:
  - Accepts an optional reason from the CLI: `python3 last_second.py pause "maintenance window"` stores the reason in the JSON.
  - Reports how many ideas are currently waiting: `Queue paused. (5 idea(s) waiting)  Run \`resume\` to continue.`
  - Detects if already paused and resets the timestamp instead: `Queue already paused; pause timestamp reset. (5 idea(s) waiting)`.

- **`cmd_resume()`** — enhanced:
  - Shows how long the queue was paused: `Queue resumed. (was paused for 23m)`.
  - Shows pending ideas: `3 idea(s) now pending.` or `Queue is empty — add ideas to ideas.txt.`.
  - Gracefully handles "resume when not paused": `Queue was not paused.`

- **`cmd_status()`** — Queue line extended when paused:
  - `■ PAUSED for 23m  reason: maintenance window` — duration and reason (when set) shown inline.

### Usage

```bash
# Pause with an optional reason
python3 last_second.py pause
# → Queue paused. (3 idea(s) waiting)  Run `resume` to continue.

python3 last_second.py pause "waiting for credits to refill"
# → Queue paused. (3 idea(s) waiting)  Run `resume` to continue.  Reason: waiting for credits to refill

# Resume — shows how long it was paused
python3 last_second.py resume
# → Queue resumed. (was paused for 7m)  3 idea(s) now pending.

# Status shows duration and reason
python3 last_second.py status
# →   Queue          : ■ PAUSED for 7m  reason: waiting for credits to refill
```

### Tests (`test_last_second.py`)

Added 12 tests:
- `test_is_paused_false_when_no_file` / `test_is_paused_true_when_file_exists`
- `test_pause_info_empty_when_absent` / `test_pause_info_returns_dict`
- `test_pause_info_tolerates_legacy_plain_text` — old plain-text `.paused` file → `{}`
- `test_cmd_pause_writes_json_and_reports_count` — JSON written, count shown
- `test_cmd_pause_with_reason` — reason stored + printed
- `test_cmd_pause_already_paused_resets_timestamp` — "already paused" message, fresh timestamp
- `test_cmd_resume_reports_duration_and_count` — duration + pending count in output
- `test_cmd_resume_when_not_paused` — graceful "was not paused" message
- `test_cmd_resume_tolerates_legacy_pause_file` — resumes cleanly from old format
- `test_process_provider_skips_when_paused` — end-to-end: provider returns False, queue untouched

---

## [Integration] Metrics export to Datadog

Push token-usage and run/idea metrics to the Datadog metrics API so the queue
can be graphed and alerted on alongside the rest of your monitoring. Entirely
opt-in (off unless `DATADOG_API_KEY` is set) and best-effort: every submission is
wrapped so a bad key or a network hiccup only logs a line and never interrupts or
fails a run — same discipline as the existing webhook notifier.

### What it does

When `DATADOG_API_KEY` is set, metrics are POSTed to the Datadog v1 series
endpoint (`https://api.<DATADOG_SITE>/api/v1/series`, header `DD-API-KEY`):

| Metric | Type | Emitted | Tags |
| --- | --- | --- | --- |
| `last_second_usage.run.completed` | count | per finished run (incl. fallback success) | `provider`, `status` (ok/timeout/limit/error), `ok` |
| `last_second_usage.tokens.used` | gauge | per check (`process_provider`) | `provider` |
| `last_second_usage.usage.percent` | gauge | per check | `provider` |
| `last_second_usage.minutes_left` | gauge | per check | `provider` |
| `last_second_usage.ideas.pending` | gauge | per check | `provider` |

Every metric is also tagged `project:<dir>` plus anything in `DATADOG_TAGS`. Run
status is bucketed (ok/timeout/limit/error) before tagging so tag cardinality
stays bounded. Gauges skip any value that's `None`, so a partial window (e.g.
unknown percent) still reports what it can.

### How to use

```bash
export DATADOG_API_KEY="<your-api-key>"
export DATADOG_SITE="datadoghq.com"      # optional; or datadoghq.eu / us5.datadoghq.com / …
python3 last_second.py datadog-test       # push a snapshot to verify wiring
```

The metric name prefix (`DATADOG_METRIC_PREFIX`), submission timeout
(`DATADOG_TIMEOUT`), and extra tags (`DATADOG_TAGS`) are all env-configurable.

### Implementation

- New env block (`last_second.py` ~L199–216): `DATADOG_API_KEY`, `DATADOG_SITE`,
  `DATADOG_METRIC_PREFIX`, `DATADOG_TIMEOUT`, `DATADOG_TAGS`.
- New helpers: `_dd_tags`, `_dd_point`, `dd_submit` (the best-effort POST),
  `dd_emit_run` (per-run count), `dd_emit_window` (gauges).
- Hooks: `run_idea` (normal + fallback-success paths) calls `dd_emit_run`;
  `process_provider` calls `dd_emit_window` right after it computes the live
  window. Both sit next to the existing `notify_*` calls.
- New `datadog-test` CLI command + dispatch entry; docs added to the module
  docstring help, the README prose section, and the README env-var table.

Uses only the stdlib (`urllib.request`, `json`, `time`) — no new dependency, no
`datadog`/`datadogpy` package required.

### Verification note

Python execution required interactive approval that wasn't granted in this
session, so `py_compile`/`pytest` could not be auto-run here. The changes are
additive and isolated (no existing function signatures or behavior changed; all
new code is gated behind `DATADOG_API_KEY`), and no existing test references the
command list or help text. Run `python3 -m pytest test_last_second.py -q` and
`python3 last_second.py datadog-test` to confirm locally.

## Smart retry with exponential backoff

Auto-retry failed ideas, but space the retries out so one flapping idea can't
burn the whole near-reset window on instant re-runs.

### What changed (behavior)

Before, only **timeouts** were retried, and they were re-queued at the bottom
with *no delay* — they could be re-attempted on the very next check. An ordinary
nonzero exit (`exit-N`) was marked done and **never** retried, so a transient
failure (a flaky tool, a momentary network blip) permanently lost the idea.

Now a failed idea is re-queued at the bottom **and held out of the run rotation
for an exponentially growing delay**:

- **Timeouts** always retry (as before, now with backoff).
- **Ordinary nonzero exits** retry too, when `RETRY_ON_ERROR` is on (default).
- Each attempt's delay is `min(RETRY_BACKOFF_MAX, RETRY_BACKOFF_BASE *
  RETRY_BACKOFF_FACTOR**(attempt-1))`, nudged by ± `RETRY_BACKOFF_JITTER` so
  many failing ideas don't all re-align on one tick.
- After `MAX_IDEA_RETRIES` the idea is recorded as `timeout-gaveup` /
  `error-gaveup` and dropped, exactly like the old timeout give-up path.

While an idea is "cooling down", **other ideas keep flowing** — the run loop
simply skips backed-off ideas and picks the next ready one. The `plan` dry-run
mirrors this, listing cooling-down ideas under *skipped* with their ready time.

This is distinct from the existing **limit backoff** (window-level: "wait until
the quota window resets") and the **multi-provider fallback** (try a 5xx/limit
failure on a second provider). Those still run first; smart retry is the
fallback for failures that are the idea's own (timeouts, plain errors).

### Configuration (env vars, all optional)

| Variable | Default | Meaning |
| --- | --- | --- |
| `RETRY_ON_ERROR` | `1` | Retry ordinary nonzero-exit failures (not just timeouts); `0` marks them done immediately (old behavior) |
| `RETRY_BACKOFF_BASE` | `300` | Seconds before the 1st retry |
| `RETRY_BACKOFF_FACTOR` | `2` | Geometric growth per attempt |
| `RETRY_BACKOFF_MAX` | `3600` | Cap on a single backoff delay (seconds) |
| `RETRY_BACKOFF_JITTER` | `0.1` | ± fraction of random jitter per backoff |

`MAX_IDEA_RETRIES` (default `2`) now bounds both timeout and error retries.

### Implementation

- New state file `.idea_retry_backoff.json` (`last_second.py` ~L166): maps idea
  → "don't retry until" ISO timestamp. Kept separate from `.idea_retries.json`
  (the per-idea count) so the existing count format/tests are untouched. Added
  to `.gitignore`.
- New config block (~L177–189): `RETRY_ON_ERROR`, `RETRY_BACKOFF_BASE/_FACTOR/
  _MAX/_JITTER`.
- New helpers next to the retry counter: `_retry_delay` (exponential + jitter +
  cap), `_load_retry_backoff`, `set_retry_backoff`, `clear_retry_backoff`,
  `retry_ready_at`, `idea_in_backoff`, `schedule_retry` (the orchestrator:
  bump count → give up or set backoff + requeue bottom), and `pop_ready_idea`
  (pops the first pending idea **not** currently in backoff). `clear_retry` now
  also clears any pending backoff for the idea.
- `run_idea`: the timeout branch and (when `RETRY_ON_ERROR`) the `exit-N` branch
  both route through `schedule_retry`; status strings become
  `<kind>-requeued (n/N, backoff Ns)` or `<kind>-gaveup`.
- `process_provider`: the batch loop pops via `pop_ready_idea` and logs
  "all pending ideas are in retry backoff" when the queue is non-empty but
  nothing is ready.
- `plan_provider`: backed-off ideas are moved to `skipped` with a "retry
  backoff until HH:MM:SS" reason so the dry-run matches reality.

All stdlib (`random`, `datetime`, `json`) — no new dependency.

### Tests

Added to `test_last_second.py` (and wired `RETRY_BACKOFF_FILE` into the
`state_files` / `run_idea_env` fixtures): `_retry_delay` growth + cap,
jitter band, backoff round-trip + corrupt-file recovery, `schedule_retry`
requeue-then-give-up, `pop_ready_idea` skipping/expiry, and two `run_idea`
end-to-end cases (error retried with backoff; gives up after max retries and
clears state). One existing test (`test_run_idea_no_fallback_when_disabled`)
now pins `RETRY_ON_ERROR=False` to keep asserting the raw `exit-1` status in
isolation.

### Verification note

As with prior entries, Python execution required interactive approval that
wasn't granted in this session, so `pytest` could not be auto-run here. The new
helpers are pure/isolated and the one behavioral change (retrying `exit-N`) is
gated behind `RETRY_ON_ERROR` and covered by the updated/added tests. Run
`python3 -m pytest test_last_second.py -q` to confirm locally.

## [Polish] Idea execution replay video — Record screencast of each idea run

Records a timestamped terminal screencast of each idea run, saved as an
**asciinema v2 `.cast` file** inside the run directory, so any completed run can
be replayed to see exactly what the agent printed and when.

### How to use

```bash
# Enable recording for future runs:
export RECORD_REPLAY=1
python3 last_second.py run-one        # run_dir/replay.cast is written

# Play back (requires asciinema):
asciinema play runs/20260622-143201-my-idea/replay.cast

# Or inspect the raw cast file — it is plain JSON-lines:
head -3 runs/20260622-143201-my-idea/replay.cast
```

Off by default (`RECORD_REPLAY=0`); existing behavior is byte-for-byte
unchanged when the flag is not set.

### What changed (`last_second.py`)

- **`RECORD_REPLAY`** constant (env var, default `0`) — single on/off switch.
- **`_write_cast_file(path, idea, start_wall, events)`** — writes an asciinema
  v2 `.cast` file from a list of `(elapsed_seconds, text_chunk)` pairs. The
  header records `version`, `width` (220), `height` (50), `timestamp`, and
  `title` (the idea text). No external tools required to write — pure Python
  using `json` and `pathlib`. Failures are caught and logged; they never abort a
  run.
- **`_execute_run_standard`** — extracted from the old `_execute_run`; the raw
  `subprocess.run`-based path with no recording. Called directly by `_execute_run`
  when `RECORD_REPLAY` is off and used as the safe fallback inside
  `_execute_run_recorded` (avoids potential infinite recursion if recording itself
  fails).
- **`_execute_run_recorded`** — streaming variant. Launches the idea CLI via
  `subprocess.Popen`, drains `stdout` and `stderr` concurrently on two daemon
  threads (prevents any pipe-buffer deadlock), timestamps each 512-byte chunk
  with `time.monotonic()`, and writes `replay.cast` after the process exits.
  Timeout handling mirrors the standard path (kills the process and returns
  `"timeout"`). On any unexpected exception (e.g. `Popen` not available),
  falls back to `_execute_run_standard` so the run still completes.
- **`_execute_run`** — now a one-line dispatcher: routes to `_execute_run_recorded`
  when `RECORD_REPLAY` is true, `_execute_run_standard` otherwise.

### Implementation notes

- **No new dependencies** — asciinema v2 format is plain JSON-lines; recording
  uses only `subprocess.Popen`, `threading.Thread`, and `json` from the stdlib.
- **Playback tool is optional** — `asciinema play` is needed to replay, but not
  to record. The `.cast` file is a valid text artifact even without it.
- **Thread safety** — `cast_events` is guarded by a `threading.Lock`; the two
  drain threads share no other mutable state.
- **Existing behavior** — with `RECORD_REPLAY=0` (the default), `_execute_run`
  calls `_execute_run_standard` directly and `_execute_run_recorded` /
  `_write_cast_file` are never invoked. All existing tests pass unchanged.

### Tests (`test_last_second.py`)

Added 6 tests (after the existing `run_idea` / fallback tests):

| Test | What it covers |
|---|---|
| `test_write_cast_file_valid_asciinema_format` | Header + event lines are valid asciinema v2 JSON |
| `test_write_cast_file_tolerates_empty_events` | Empty event list produces a one-line header only |
| `test_execute_run_recorded_creates_cast_on_success` | Happy path: `replay.cast` + transcript both written |
| `test_execute_run_recorded_returns_timeout` | Timeout writes cast and returns `"timeout"` |
| `test_execute_run_recorded_detects_limit_hit` | Limit-hit text in stdout routes to `"limit-requeued"` |
| `test_execute_run_bypasses_recording_when_disabled` | `RECORD_REPLAY=False` → `subprocess.Popen` never called |
| `test_execute_run_recorded_fallback_on_popen_error` | `Popen` failure falls back to `_execute_run_standard` gracefully |

### What remains

- **Stderr interleaving**: stderr is currently captured separately and not
  included in the cast stream (only stdout is recorded). Merging the two streams
  for playback would require a PTY (to get interleaved ordering) and is left for
  a future pass.
- **Webapp cast viewer**: the run-detail panel in the webapp could embed an
  `<asciinema-player>` web component to play the cast in-browser without leaving
  the dashboard.



## [Robustness] Input validation framework — Pre-check idea inputs before execution

Each idea pulled from the queue is now pre-checked by a small, extensible
validation framework *before* it is handed to a provider, so an obviously
unrunnable queue entry no longer burns a quota window on a run that can't
succeed. Enforcement lives at the single execution chokepoint (`run_idea`), so
both `check`/`watch` and `run-one` benefit, and a new offline `validate` command
audits the whole queue without running anything.

### The framework (`last_second.py`)

- **`validate_idea(idea) -> ValidationResult`** runs every registered validator
  and collects blocking **errors** and non-blocking **warnings**, each prefixed
  with the rule name. `ValidationResult.ok` / `bool(result)` is true iff there
  are no errors.
- **Validators are pluggable.** Each is a pure `_v_*(idea) -> str | None`
  function (message on failure, `None` on pass) registered in `_IDEA_VALIDATORS`
  as `(name, severity, fn)`. Adding a rule is a one-line append; nothing else
  changes. A validator that itself raises is downgraded to a warning so a bug in
  a check can never wedge the queue.
- **Built-in rules:**

  | Rule | Severity | Rejects |
  |---|---|---|
  | `nonempty` | error | empty / whitespace-only entries |
  | `min_length` | error | shorter than `IDEA_MIN_LENGTH` (default 10) |
  | `max_length` | error | longer than `IDEA_MAX_LENGTH` (default 2000) — a pasted blob |
  | `control_chars` | error | control / non-printable chars (copy-paste artifacts) |
  | `has_letters` | error | no alphabetic characters at all |
  | `placeholder` | error | unfilled `<placeholder>` / `{{placeholder}}` template markers |
  | `todo_marker` | warning | a bare TODO/FIXME/TBD/XXX (legitimate ideas mention these, so warn only) |

### Enforcement (`run_idea`)

When `VALIDATE_IDEAS` is on (the default), an idea with any blocking error is
logged, recorded as **`invalid`** in `ideas_done.txt`, and **dropped** — its
retry state is cleared so it is never re-run, and no run directory is created
(the done-log/notifier only read `run_dir.name`, so a `(rejected)` sentinel
path keeps those paths unchanged). Warnings are logged but the run proceeds.
A fallback re-run skips validation since the text already passed on the primary
attempt. `VALIDATE_IDEAS=0` disables enforcement entirely.

### New `validate` command

`python last_second.py validate` pre-checks every pending idea and prints a
per-idea OK/WARN/ERROR report plus a summary, runs nothing, and exits non-zero
if any idea would be rejected — handy as a pre-commit / CI gate on `ideas.txt`.

### Config (env-overridable)

- `VALIDATE_IDEAS` (default 1) — disable run-time enforcement with 0.
- `IDEA_MIN_LENGTH` (default 10), `IDEA_MAX_LENGTH` (default 2000).

### Tests (`test_last_second.py`)

Added a validation section: `validate_idea` acceptance, a parametrized table of
rejected inputs (empty, too-short, too-long, no-letters, both placeholder
styles, control chars), the TODO warn-but-pass case, env-driven length tuning,
the validator-crash-downgrades-to-warning safety net, `run_idea` dropping an
invalid idea without invoking the provider (and not requeueing it),
`VALIDATE_IDEAS=0` letting it run anyway, and `cmd_validate`'s exit status.

### Verification note

Command execution (python/pytest) was not permitted in this session, so the
added and existing tests were **not** run here. The change is additive and
guarded (`VALIDATE_IDEAS` defaults on but only acts on genuinely malformed
entries; existing behavior for well-formed ideas is unchanged), and was
reviewed by hand. Run `pytest -q` to confirm.

### What remains

- **Semantic / duplicate checks**: rules here are structural. A future validator
  could warn when an idea duplicates one already in `completed_ideas()`, or score
  vagueness, but those are advisory (warning) rather than blocking by nature.
- **Plan integration**: `plan`/`cmd_plan` could surface a "would be rejected"
  marker inline alongside the dry-run, reusing `validate_idea`.

## [UX] Queue drag-and-drop — Reorder queued ideas with drag handles

Lets operators reorder `ideas.txt` directly from the webapp dashboard without
touching the file, by drag-and-dropping rows in the "Idea ranking — queue" panel.

### What changed

**`webapp/app.py`**

- New Pydantic model `ReorderPayload` and a `PUT /api/pending` endpoint.
  Accepts `{"ideas": [...]}`, validates that no entry contains newlines or starts
  with `#`, preserves the leading comment/blank-line header from the existing file
  (so the `# One idea per line…` comments are never lost), then writes the new
  ordering atomically via `Path.write_text`. Returns `{"ok": true, "count": N}`.

**`webapp/static/index.html`**

- The "Idea ranking — queue" panel gains drag-and-drop when the **Queue order**
  sort is active:
  - Each row becomes `draggable="true"` and the rank-number cell shows a `⠿`
    drag handle (cursor: grab).
  - HTML5 DnD events (`dragstart`, `dragover`, `drop`, `dragend`) reorder the
    in-memory `rankingData` array and re-render immediately, giving instant
    visual feedback before anything is saved.
  - A **Save order** button appears only in queue-order mode; it calls
    `PUT /api/pending` with the current `rankingData` ordering. The button shows
    "Saving…" while the request is in flight, then "Saved ✓" on success (resets
    after 1.5 s) or "Error — retry" on failure.
  - The 30-second background `loadRanking` poll skips the refresh when
    `queueModified` is true, so an unsaved drag is never silently overwritten.
  - Switching to any other sort (Composite, Impact, Effort) hides the Save
    button and resets the modified flag.
- New CSS: `.drag-handle`, `.dragging` (opacity dimming), `.drag-over` (accent
  top-border drop indicator), `#save-order-btn`.

### Usage

```bash
python3 webapp/app.py   # http://localhost:8400
# In the "Idea ranking — queue" panel, click "Queue order".
# Drag rows to reorder.  Click "Save order" to write ideas.txt.
```

### What remains

- **Undo**: once saved, the old order is gone. A simple client-side undo stack
  (or a server-side backup of the previous file) would let operators recover from
  accidental reorders.
- **Drag-scroll**: when the queue is long and the panel scrolls, dragging past
  the visible area doesn't auto-scroll — a known limitation of the native HTML5
  DnD API that requires a custom scroll-on-edge helper to fix.

## [Integration] Per-run artifact bundler — Zip prompts, outputs, and logs after a run

Each run already leaves a directory under `runs/<timestamp-slug>/` holding the
provider transcript (`claude_output.md`), an error log on failure, and an
optional `replay.cast`. What it never captured was the *prompt* that produced
the output, and the artifacts were scattered as loose files — awkward to archive,
attach to a ticket, or hand off. This change collects everything a finished run
produced into one self-describing `runs/<dir>/artifacts.zip`.

### What changed

**`last_second.py`**

- **`bundle_run_artifacts(run_dir, idea, provider, status, *, force=False)`** —
  the core bundler. It:
  - writes `prompt.txt` (the exact rendered `IDEA_PROMPT.format(idea=…)`, which
    was previously never persisted anywhere) and a `bundle_meta.json` sidecar
    (`idea`, `provider`, `status`, `run_dir`, `bundled_at`) into the run dir, then
  - zips every regular file in the directory — transcript(s), error log(s),
    `replay.cast`, `prompt.txt`, `bundle_meta.json` — into `artifacts.zip`
    (`ZIP_DEFLATED`), excluding the archive itself.
  - Is **best-effort**: disabled, a missing run dir, or *any* exception returns
    `None` after logging — it can never fail or interrupt a run.
- **Auto-bundle on completion** — `run_idea` calls the bundler right after
  `mark_done` on both the normal completion path and the multi-provider fallback
  success path, so every recorded run gets a bundle attributed to the provider
  that actually completed it. The validation-reject path (sentinel run dir) is
  skipped because the dir doesn't exist.
- **`bundle` command** (`cmd_bundle`) — (re)builds the archive for existing run
  directories on demand: `bundle <dir>…`, `bundle --latest`, `bundle --all`, and
  `--missing` (with `--all`, skip dirs that already have a bundle). Idea/status
  are recovered from `ideas_done.txt`, falling back to an existing
  `bundle_meta.json`, then to unknowns. Manual bundling is `force`d so it works
  even when auto-bundling is disabled — handy for back-filling the ~350 existing
  run dirs.
- **Config** (env-overridable, documented in the module docstring):
  - `BUNDLE_ARTIFACTS` (default `1`) — set `0` to disable auto-bundling.
  - `BUNDLE_NAME` (default `artifacts.zip`) — archive filename.
  - `BUNDLE_INCLUDE_CAST` (default `1`) — `0` leaves the (potentially large)
    `replay.cast` out of the zip.

**`test_last_second.py`** — 8 new tests: artifact collection (prompt + meta +
all loose files present, zip excludes itself), the disable switch and `force`
override, cast exclusion, missing-dir safety, error-swallowing (a raising
`zipfile.ZipFile` returns `None`), the `run_idea` integration path, and the
`bundle` command (named dir, and `--all --missing`).

### Usage

```bash
# Auto: every finished run now drops runs/<dir>/artifacts.zip (on by default).

# Re-bundle specific runs, or back-fill on demand:
python3 last_second.py bundle 20260622-000126-loop-context_window-008
python3 last_second.py bundle --latest
python3 last_second.py bundle --all --missing   # back-fill anything un-bundled

# Inspect a bundle:
unzip -l runs/<dir>/artifacts.zip
#   prompt.txt  claude_output.md  claude_error.log  replay.cast  bundle_meta.json

# Disable / tune:
BUNDLE_ARTIFACTS=0 python3 last_second.py check        # off
BUNDLE_INCLUDE_CAST=0 python3 last_second.py check     # omit replay.cast
```

### What remains

- **No cross-run index**: each bundle is standalone. A top-level manifest (e.g.
  `runs/bundles.jsonl`) summarizing every bundle would make bulk archival /
  upload easier.
- **No external upload**: the bundle stays local. A natural follow-on is an
  optional "ship the zip to S3/GCS/an artifact store" hook reusing the existing
  best-effort notifier pattern.
- The failed *primary* run dir in a fallback-success case is left un-bundled
  (only the completing fallback dir is bundled); `bundle --all` can sweep it up
  if those failure artifacts are wanted.


## [Performance] Idea-level timeouts — Per-idea max runtime so one slow job can't block the queue

### Problem

Every run was bounded by a single global `IDEA_TIMEOUT` (default 540s), capped
further only by the time left in the quota window. One idea that legitimately
needs a long leash forced *that* ceiling on the whole queue, and there was no way
to say "this particular idea should be cut off after 90s" — a slow/hung job sat
on the window other queued ideas were waiting for.

### What was built

An idea can now declare its own maximum runtime inline, as a trailing
annotation, and the runner caps that idea's budget at `min(window_budget,
idea_cap)`. The annotation is *metadata*: it is stripped before the text reaches
the provider, the run-dir slug, the done log, and notifications — but the raw
queue line stays the retry identity, so a requeued idea keeps its cap.

Syntax (case-insensitive, accepts `timeout` / `max` / `maxtime`):

```
Refactor the slow parser path  [timeout=90]     # 90 seconds
Sweep the test suite           [timeout=5m]      # 5 minutes
Big migration dry-run          [timeout=1h]      # 1 hour
```

Bare numbers are seconds; an `s` / `m` / `h` suffix scales them. A non-positive
or malformed value (`[timeout=0]`, `[timeout=5x]`) yields *no* cap and is still
stripped from the prompt; `cmd_validate` flags a malformed annotation as a
non-blocking warning so it doesn't silently vanish.

### Implementation (`last_second.py`)

- **`parse_idea_runtime(idea) -> (clean_idea, cap_seconds | None)`** — new helper
  near the queue code. One regex (`_IDEA_TIMEOUT_RE`) extracts the annotation;
  the unit table `_IDEA_TIMEOUT_UNITS` scales `s`/`m`/`h`. Returns the tidied
  idea text plus the parsed positive cap (or `None`).
- **`run_idea`** — parses the cap up front, computes `effective_budget =
  min(time_budget_s, cap)`, runs the provider with the *clean* idea and the
  capped budget, and logs `"...budget Ns, capped at Ns by idea..."`. Identity
  operations (`requeue_idea`, `schedule_retry`, `clear_retry`) still use the raw
  line; user-facing ones (`mark_done`, `bundle_run_artifacts`,
  `notify_run_complete`, desktop notify, run-dir slug) use the clean text. The
  fallback-provider path inherits the same clean text and capped budget.
- **`validate_idea`** — now strips the annotation before running the content
  validators (so a cap can't trip `min_length`/etc.) and adds a `timeout`
  warning rule (`_v_timeout_annotation`) for a malformed annotation.
- **`plan_provider` / `cmd_plan`** — the dry-run simulation now applies each
  idea's cap to its displayed budget and charges a parallel batch the *slowest*
  member's effective budget, so `plan` reflects what a real run would do.
- **`cmd_validate`** — prints a cyan `[max Ns]` note beside any idea that carries
  a cap.
- Header docstring updated to document the annotation under `IDEA_TIMEOUT`.

### Tests (`test_last_second.py`)

- `test_parse_idea_runtime` — parametrized over bare/`s`/`m`/`h`, uppercase, the
  `maxtime` spelling, mid-line annotations (whitespace tidied), malformed values
  (left intact, no cap), and `[timeout=0]` (no cap).
- `test_run_idea_caps_budget_and_strips_annotation` — a `[timeout=60]` idea with
  a 600s window passes `timeout=60` to the subprocess and the annotation never
  appears in the rendered prompt.
- `test_run_idea_keeps_window_budget_when_idea_cap_is_higher` — the window stays
  the tighter bound when the idea asks for more.
- `test_run_idea_requeues_raw_line_preserving_cap` — a timed-out idea is requeued
  with its annotation intact.
- `test_validate_idea_warns_on_malformed_timeout` /
  `test_validate_idea_accepts_well_formed_timeout`.

### Usage

```bash
# Cap a single idea at 90 seconds, regardless of the global IDEA_TIMEOUT:
echo "Optimize the slow report query  [timeout=90s]" >> ideas.txt

# Preview how caps change the plan (no runs):
python3 last_second.py plan
python3 last_second.py validate    # shows "[max 90s]" next to capped ideas
```

### What remains

- **Note**: the automated test suite was not executed in this environment
  (Python execution required interactive approval that wasn't available); the new
  tests were written to match existing fixtures/conventions and the change was
  verified by reading. Run `python3 -m pytest -q` to confirm.
- The annotation is the only way to set a per-idea cap; a column in the web
  queue UI (alongside the drag-and-drop reorder) could make it discoverable.
- Caps are absolute seconds, not a fraction of the remaining window; a
  `[timeout=50%]`-style relative cap could be a future addition.

## [Polish] Run notes panel — Attach operator notes to completed runs

Adds a lightweight "Notes" panel to the run detail view in the webapp so operators
can annotate completed runs with context ("deployed", "needs follow-up",
"superseded by X") and retrieve that context later.

### What changed

**`webapp/app.py`**

- New `NOTES_FILE = BASE_DIR / ".run_notes.json"` constant — a flat JSON object
  mapping `run_dir_name → note_text`, stored beside the other local state files.
- `_load_notes()` / `_save_notes()` helpers with the same corruption-tolerance
  (non-object payload → `{}`) used by `_load_presets()`.
- `GET /api/notes` — returns all notes as `{notes: {name: text, …}}` so the
  dashboard can show note indicators on page load without fetching each run.
- `GET /api/runs/{name}/notes` — returns `{note: text}` for a single run.
- `PUT /api/runs/{name}/notes` — saves or clears a note (clearing when the
  payload is blank). Validates the run dir exists via `safe_run_dir`, and rejects
  notes over 4000 chars. Returns `{ok: true}`.
- `GET /api/runs/{name}` — extended to include the `note` field directly, so the
  detail panel renders the current note without an extra round-trip.

**`webapp/static/index.html`**

- `runNotes` module-level dict tracks notes for all loaded runs, populated on
  page load (from `/api/notes`) and updated whenever a detail panel opens or a
  save completes.
- Run list items show a `📝` indicator badge when a note exists for that run,
  so annotated runs are visible without opening them.
- `load()` now fetches `/api/notes` in parallel with `/api/runs` and the log so
  indicators appear immediately on page load (with a `.catch(() => ({}))` fallback
  so a missing endpoint never breaks the dashboard).
- `loadDetail()` inserts a **Notes** section before Summary — a `<textarea>`
  pre-filled with the existing note and a **Save note** button. The textarea
  grows with content (resizable, max-height 200px) and its border highlights
  amber on focus, consistent with the existing accent colour.
- `saveNote(name)` — `PUT`s to `/api/runs/{name}/notes`, updates `runNotes`,
  re-renders the run list (to sync the indicator), and shows "Saved ✓" /
  "Error saving note" feedback, then resets the button after 1.5s.

### Usage

```bash
python3 webapp/app.py   # http://localhost:8400
# Select any run.  The "Notes" section appears at the top of the detail panel.
# Type a note and click "Save note".  A 📝 indicator appears in the run list.
# Notes persist in .run_notes.json across page reloads.
```

### What remains

- **Search by note text**: notes are write-only for now; a text search across
  notes (or surfacing them in the archive command) would let operators find runs
  by their annotation.
- **Export / backup**: notes live in `.run_notes.json` only; backing them up
  alongside `artifacts.zip` via the bundler would make them portable.
- **Character limit UI hint**: the 4000-char server limit is enforced silently;
  a client-side counter would make it visible before hitting the API.

## [Docs] Command cookbook — compact examples for `run` and `check` workflows

Added a **"Command cookbook"** section to `README.md` between the Usage command
list and the existing "Run archive search" section. It contains eight compact,
scenario-labelled recipe blocks:

| Recipe | Covers |
|---|---|
| Safely drain quota before a reset | `plan` dry-run, `check`, `watch` |
| Tune the trigger window | `THRESHOLD_MINUTES` / `MAX_USAGE_PERCENT` overrides |
| Force-run ideas for testing | `run-one`, `run-one copilot`, `--dangerously-skip-permissions` |
| Validate and inspect the queue | `validate`, `plan`, `status` |
| Integrate with cron or shell scripts | cron entry, exit-code branching, chaining projects |
| Two providers (Claude + Copilot) | `COPILOT_ENABLED`, `check`, `watch`, `copilot-usage` |
| Run multiple ideas in parallel | `MAX_PARALLEL_IDEAS` with `check` and `plan` |

Each recipe is 3–5 lines of shell; comments explain the what, not the how.
No code changes — purely documentation.

## `ideas.txt` line count badge in status output

`cmd_status` now displays a colored badge showing how many actionable ideas remain in
`ideas.txt` (excluding comment and blank lines) alongside a small depth bar.

### What changed

**`last_second.py`** — `cmd_status` (line ~2210):

- Replaced the plain `"N queued"` count with a `[N]` badge rendered via `_c()` and a
  12-character `_bar()` depth gauge (full = 10 ideas), both using the same three-tier
  color coding (`"32"` green ≥3, `"33"` amber 1–2, `"31"` red = 0) so operators can
  read queue health at a glance without counting rows.
- `pending_ideas()` (the existing helper that already strips comments/blanks) is the
  sole source of truth — no new parsing logic.

---

## [Docs] PowerPoint explainer deck (`build_deck.py`)

Added `build_deck.py`, a self-contained python-pptx script that generates
`last_second_usage.pptx` — a 9-slide, 16:9 developer-dark-theme deck for
presenting the project to Claude Code power users (~6 min talk).

Slide outline follows `POWERPOINT_SPEC.md` exactly:

| # | Slide | Key visual |
|---|---|---|
| 1 | Title | Large monospace title + amber rule |
| 2 | The problem | Bullet list + used/wasted bar diagram |
| 3 | What it is | Bullet list + watch command panel |
| 4 | The trigger | Three-condition formula + annotated 5-hour timeline |
| 5 | How it measures usage | ccusage explanation + status command panel |
| 6 | The idea queue | Bullet list + before/after code panels |
| 7 | Why it's safe | Safety properties + green result statement |
| 8 | Demo / run | Illustrative terminal trace code panel |
| 9 | Get started | Two-column setup/knobs/caveats + README link |

Every slide carries speaker notes (compatible with `slides2video`). Theme uses
GitHub-dark colors (BG `#0D1117`, AMBER `#F59E0B`, BLUE `#58A6FF`, GREEN
`#3FB950`) with Consolas for code and Calibri for body text.

Run:  `python3 build_deck.py`  →  writes `last_second_usage.pptx`.
