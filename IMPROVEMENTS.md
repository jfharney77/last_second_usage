# Improvements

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
