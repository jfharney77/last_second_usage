# last_second_usage

Don't let leftover Claude Code quota expire. Claude Code meters subscription
usage in rolling **5-hour blocks**; when a block resets, unused allotment is
gone. This tool watches the active block and, in the final minutes before the
reset, feeds queued ideas to headless Claude Code (`claude -p`) — but only if
you haven't already used most of your allotment.

**Trigger:** `minutes_left <= 45` (`THRESHOLD_MINUTES`) **and** `usage < 95%` **and** ideas pending, subject to the safety gates below.

## How it measures usage

- Window timing + token counts come from [`ccusage`](https://github.com/ryoppippi/ccusage)
  (run via `npx`, no install needed) — it reads your local Claude Code
  transcript files in `~/.claude/projects/`.
- Your plan's real limit is opaque, so the percent is estimated against your
  **largest completed historical block** (33 blocks of history available).
  Set `TOKEN_LIMIT=<number>` to pin it explicitly.

## Safety: when it launches, and what a run may touch

Every launch goes through one decision (`launch_decision`) whose gates are
printed by `status` and `plan`, in order. The first closed gate is the reason:

| Gate | Closed when |
|---|---|
| `sandbox` | the provider cannot be pinned to a permission mode (Copilot, generic fallback CLIs) and `ALLOW_UNSANDBOXED_PROVIDERS` is not `1` |
| `usage-source` | `ccusage` is missing, fails, exits non-zero, prints nothing, prints non-JSON, or prints JSON without a `blocks` list. **Fail closed**: `status` prints `Usage state UNKNOWN` with the reason |
| `usage-known` | the allotment cannot be sized (no completed block to anchor the estimate), unless `ALLOW_UNKNOWN_USAGE=1` |
| `hard-floor` | fewer than `MIN_MINUTES_LEFT` (default 2) minutes remain |
| `trigger` | more than `THRESHOLD_MINUTES` remain |
| `usage-cap` | estimated usage is at or above `MAX_USAGE_PERCENT` |
| `block-budget` | `MAX_IDEAS_PER_BLOCK` (default 3) ideas were already launched in this block |

`status` also shows the estimate's basis: the largest completed block it is
anchored to, that block's date, how many completed blocks of history exist,
the spread between the smallest and largest, and a confidence label.

**Sandbox.** Each idea must declare a target directory and a one-line goal,
either as frontmatter in `ideas/` or inline as `[dir=/path/to/project]
[goal=...]`. An idea without both is refused, never run somewhere arbitrary.
The directory must exist and may not be `/`, `$HOME` itself, or anywhere inside
this repo. A run's process cwd is that directory and its command line always
carries `--permission-mode $UNATTENDED_PERMISSION_MODE` (default `acceptEdits`);
any `--permission-mode`, `--add-dir`, or `--dangerously-skip-permissions` in
`CLAUDE_FLAGS` is dropped.

What an unattended run may touch: under `acceptEdits`, Claude Code auto-accepts
file edits inside its working directory (the declared target) and nothing else;
the transcript is written by this tool into `runs/<run>/`. Tools that need
approval (e.g. shell commands) are denied in headless mode **unless your own
Claude Code settings already allow them** (`~/.claude/settings.json`
`permissions.allow`, or `--allowedTools` in `CLAUDE_FLAGS`). An allowed Bash
rule can write outside the directory, so keep such rules out of the settings a
headless run inherits.

## The idea queue (`ideas/`)

Each idea is one file in `ideas/` with frontmatter: `id`, `dir`, `goal`,
`status` (`pending|running|done|failed|parked`), `attempts` (consecutive
failures), `last_error`, `created`, `completed`, `order`. Below the idea text,
a `## History` section holds that idea's lines from the run log.
`ideas_done.txt` is generated from these files; do not edit it by hand.
`ideas.txt` is now an inbox: lines appended there (by the dashboard, presets, or
auto-generation) move into `ideas/` on the next read.

```bash
python3 last_second.py list                       # pending/running/failed/parked (--all, --status S)
python3 last_second.py add "Add a --json flag" --dir ~/fable5/tool --goal "machine-readable output"
python3 last_second.py park 0042 --reason "needs a design first"
python3 last_second.py retry 0042 --dir ~/fable5/tool --goal "..."   # back to pending, attempts reset
```

An idea that fails `AUTO_PARK_AFTER` (default 3) times in a row is parked
instead of retried again. The store was created from the old lists by
`scripts/migrate_ideas.py`, which checks that `ideas_done.txt` regenerates byte
for byte.

## What the quota produced (`report`)

Every run appends a record to `.run_records.jsonl`: idea id, provider, status,
duration, tokens (the active block's token growth split across a batch), the
diff it left in its target repo (`git diff --shortstat` against the pre-run
HEAD, plus new untracked files), and a one-line summary from its own output.

```bash
python3 last_second.py report --last 30d          # runs, success rate, diff volume, failing ideas
python3 last_second.py report --last 2w --json
```

For periods before records existed, `report` falls back to `ideas_done.txt`
and shows attempts and success rate only.

## Usage

```bash
cd last_second_usage

python3 last_second.py status            # window status (all providers) + pending ideas
python3 last_second.py plan              # dry-run: preview which ideas would run, run nothing
python3 last_second.py validate          # pre-check every pending idea (errors/warnings); run nothing
python3 last_second.py check             # evaluate once; run ideas if triggered
python3 last_second.py watch             # poll every 60s (leave running in a terminal)
python3 last_second.py run-one           # force-run the next idea on Claude now (testing)
python3 last_second.py run-one copilot   # force-run the next idea on Copilot now
python3 last_second.py copilot-usage     # validate/explain the Copilot usage source (setup doctor)
python3 last_second.py notify-test       # send a test webhook/Slack/Discord notification
python3 last_second.py discord           # run the Discord control bot (commands from a channel)
python3 last_second.py presets list      # manage saved queue presets (see below)
python3 last_second.py stats             # historical run analytics (success rate, categories)
python3 last_second.py archive <query>   # search historical runs by project, slug, date (see below)
```

## Command cookbook

Compact recipes for the most common `run` and `check` workflows.

### Safely drain quota before a reset

```bash
# See if a check would fire right now — no runs, no side-effects:
python3 last_second.py plan

# Fire once; exit 0 if ideas ran, 1 if nothing triggered:
python3 last_second.py check

# Keep it running in a terminal (polls every 60 s):
python3 last_second.py watch
```

### Tune the trigger window

```bash
# Activate when 30 min remain (default 45) and usage is under 90%:
THRESHOLD_MINUTES=30 MAX_USAGE_PERCENT=90 python3 last_second.py check

# Fire earlier (60 min) to leave headroom for slow ideas:
THRESHOLD_MINUTES=60 python3 last_second.py watch
```

### Force-run ideas for testing

```bash
# Run the next queued idea immediately, ignoring thresholds:
python3 last_second.py run-one

# Same but on the Copilot provider:
python3 last_second.py run-one copilot

# Run a different permission mode (the mode is always pinned on the command
# line; --dangerously-skip-permissions and --add-dir in CLAUDE_FLAGS are dropped):
UNATTENDED_PERMISSION_MODE=plan python3 last_second.py run-one

# Pin the model for this run (works on any command; overrides CLAUDE_MODEL):
python3 last_second.py run-one --model sonnet
python3 last_second.py --model opus watch
```

### Choose which model implements the ideas

Runs use the Claude Code CLI's default model unless you pin one — set it
persistently with `CLAUDE_MODEL`, or per-invocation with the `--model` flag:

```bash
# Persistent default for all runs (e.g. in your shell profile or cron line):
CLAUDE_MODEL=sonnet python3 last_second.py watch

# One-off override (accepted by any command, including check / run-one / watch):
python3 last_second.py check --model haiku
python3 last_second.py run-one copilot --model gpt-5   # value form
python3 last_second.py run-one --model=opus            # equals form
```

### Validate and inspect the queue

```bash
# Pre-check every pending idea — report errors/warnings, run nothing:
python3 last_second.py validate

# See the queue with impact/effort scores and estimated run order:
python3 last_second.py plan

# Check which ideas are in retry backoff (skipped this check):
python3 last_second.py status
```

### Integrate with cron or shell scripts

```bash
# Cron: check every 5 minutes, append to log:
*/5 * * * * cd /home/john/fable5/last_second_usage && python3 last_second.py check >> watch.log 2>&1

# Only notify when something actually ran (exit code 0):
python3 last_second.py check && notify-send "last_second_usage: ideas ran"

# Chain two projects — second only fires if first ran ideas:
python3 last_second.py check && (cd ../other_project && python3 last_second.py check)
```

### Two providers (Claude + Copilot)

```bash
# Enable Copilot monitoring alongside Claude:
export COPILOT_ENABLED=1
echo '{"used":270,"limit":300,"reset_at":"2026-07-01T00:00:00Z"}' > .copilot_usage.json

# Check both providers at once:
python3 last_second.py check

# Or watch both:
python3 last_second.py watch

# If Copilot looks misconfigured, run the setup doctor:
COPILOT_ENABLED=1 python3 last_second.py copilot-usage
```

### Run multiple ideas in parallel

```bash
# Run up to 3 ideas concurrently when the window is near reset:
MAX_PARALLEL_IDEAS=3 python3 last_second.py check

# Preview what a parallel check would schedule (dry-run):
MAX_PARALLEL_IDEAS=3 python3 last_second.py plan
```

## Run archive search

Every finished run is logged to `ideas_done.txt` and its outputs land in a
`runs/<date>-<time>-<slug>/` directory. The `archive` command makes that history
searchable — keyed by **project**, **idea slug**, and **date** — so you can find
"that triptris run from last week" without grepping by hand.

```bash
python3 last_second.py archive weather                 # free-text over idea/slug/project
python3 last_second.py archive --project last_second_usage
python3 last_second.py archive --slug discord          # match the run-dir slug
python3 last_second.py archive --date 2026-06          # a whole month (prefix match)
python3 last_second.py archive --date 2026-06-14       # a single day
python3 last_second.py archive --status timeout        # status prefix (ok/exit/timeout/limit)
python3 last_second.py archive --project triptris --status ok   # filters AND together
python3 last_second.py archive --all                   # show every match (default limit 20)
python3 last_second.py archive --status ok --json      # machine-readable records for scripting
```

Results are newest-first. Each match shows its date, status, project, and slug,
followed by the full idea text; runs whose `runs/` directory has since been
deleted are flagged `(run dir gone)`.

## Saved run presets

Presets let you save a favorite combination of queued ideas under a name and
re-load it later without rebuilding the queue by hand — handy for a recurring
"weekly polish pass" or a curated demo set.

```bash
python3 last_second.py presets save weekly        # snapshot the current queue as "weekly"
python3 last_second.py presets list               # list saved presets (name, idea count, date)
python3 last_second.py presets show weekly         # print the ideas stored in a preset
python3 last_second.py presets load weekly         # append the preset's ideas to the queue
python3 last_second.py presets load weekly --replace  # replace pending ideas (comments kept)
python3 last_second.py presets delete weekly       # remove a preset
```

Presets are stored in `.run_presets.json` (git-ignored). `save` snapshots the
current pending ideas; `load` appends them below the existing queue by default,
or with `--replace` swaps out the pending ideas while preserving leading
comments. Saving under an existing name overwrites it.

## Run-completion notifications (webhook / Slack, opt-in)

Set `WEBHOOK_URL` and every finished run POSTs a small JSON payload describing
the run, so you find out when an idea completes without watching the terminal:

```json
{
  "event": "run_complete",
  "project": "last_second_usage",
  "provider": "claude",
  "idea": "For the … project: …",
  "status": "ok",
  "ok": true,
  "run_dir": "20260622-101500-some-idea",
  "timestamp": "2026-06-22T10:20:00+00:00"
}
```

A **Slack incoming-webhook** URL (one containing `hooks.slack.com`) is
auto-detected and sent a Slack-shaped `{"text": …}` message instead, so it
renders as a channel post. A **Discord webhook** URL (one containing
`discord.com/api/webhooks`) is likewise auto-detected and sent a Discord
`{"content": …}` message. Notifying is best-effort — a failed/unreachable
webhook is logged and never interrupts or fails a run.

```bash
export WEBHOOK_URL="https://hooks.slack.com/services/XXX/YYY/ZZZ"
python3 last_second.py notify-test       # verify it's wired up
```

Use `WEBHOOK_NOTIFY_ON` to filter by status (comma list, prefix-matched), e.g.
`WEBHOOK_NOTIFY_ON=ok,timeout-gaveup` to only ping on successes and final
timeouts; the default `all` notifies on every completion.

## Datadog metrics export (opt-in)

Set `DATADOG_API_KEY` and the tool pushes token-usage and run metrics to the
[Datadog metrics API](https://docs.datadoghq.com/api/latest/metrics/) so the
queue can be graphed and alerted on alongside the rest of your monitoring:

| Metric | Type | Emitted | Tags |
| --- | --- | --- | --- |
| `last_second_usage.run.completed` | count | per finished run | `provider`, `status` (ok/timeout/limit/error), `ok` |
| `last_second_usage.tokens.used` | gauge | per check / `status` | `provider` |
| `last_second_usage.usage.percent` | gauge | per check / `status` | `provider` |
| `last_second_usage.minutes_left` | gauge | per check / `status` | `provider` |
| `last_second_usage.ideas.pending` | gauge | per check / `status` | `provider` |

Every metric is also tagged `project:<dir>` plus anything in `DATADOG_TAGS`. The
metric name prefix is configurable with `DATADOG_METRIC_PREFIX`. Pick the region
host with `DATADOG_SITE` (`datadoghq.com`, `datadoghq.eu`, `us5.datadoghq.com`,
…). Export is best-effort — a bad key or network hiccup is logged and never
interrupts or fails a run.

```bash
export DATADOG_API_KEY="<your-api-key>"
export DATADOG_SITE="datadoghq.com"           # optional; this is the default
python3 last_second.py datadog-test           # push a snapshot to verify wiring
```

## Discord control bot (opt-in)

Beyond one-way notifications, you can **drive runs from a Discord channel**. The
`discord` command runs a small bot that listens for prefixed commands and replies
with the same output the CLI produces:

```bash
pip install discord.py                       # one-time dependency
export DISCORD_BOT_TOKEN="<your bot token>"  # from the Discord developer portal
python3 last_second.py discord               # connects and waits for commands
```

In any allowed channel:

| Command | Action |
|---------|--------|
| `!status` | Window status for every provider + pending ideas |
| `!plan` | Dry-run: which ideas would run right now |
| `!ideas` | List the pending idea queue |
| `!add <idea>` | Append an idea to the bottom of the queue |
| `!pause` / `!resume` | Hold / release the queue |
| `!check` | Run one trigger evaluation now |
| `!stats` | Historical run analytics |
| `!run [claude\|copilot]` | Force-run the next idea now |
| `!help` | List the commands |

Setup notes:

- Create a bot at the [Discord developer portal](https://discord.com/developers/applications),
  enable the **Message Content Intent**, and invite it with **Send Messages**.
- `DISCORD_PREFIX` changes the `!` prefix. `DISCORD_CHANNEL_ID` restricts control
  to a single channel, and `DISCORD_ALLOWED_USERS` (comma-separated ids) restricts
  who may issue commands — both default to unrestricted, so set at least one if the
  bot lives in a shared server.
- Long commands (`!check`, `!run`) execute in a worker thread so the bot stays
  responsive, and replies are chunked to fit Discord's 2000-char message limit.

## GitHub Copilot (second provider, opt-in)

The same "don't waste it" idea applies to **GitHub Copilot premium requests**,
which meter against a *monthly* allowance. Enable it with `COPILOT_ENABLED=1` and
both services are watched together, share one idea queue, and appear on one
dashboard.

Copilot has no local transcript like ccusage, so usage is read from a small JSON
document — either printed by `COPILOT_USAGE_CMD` or kept in `COPILOT_USAGE_FILE`
(default `.copilot_usage.json`). Minimal shape:

```json
{ "used": 270, "limit": 300, "reset_at": "2026-07-01T00:00:00Z" }
```

`percent`/`percent_used` is accepted in place of `used`+`limit`; `quota`,
`entitlement`, `included` are accepted aliases for `limit`; `resetAt`/`reset`/
`quota_reset_date` for `reset_at`. Anything missing or malformed degrades to
"no Copilot window / do nothing", exactly like the Claude path — it never spends
on a bad reading.

When `minutes_left <= COPILOT_THRESHOLD_MINUTES` (default 24h before reset) and
usage is under `COPILOT_MAX_USAGE_PERCENT`, queued ideas run via the `copilot`
CLI (`COPILOT_BIN`, default `copilot`) and their transcript is saved to
`copilot_output.md` — which is how the dashboard attributes the run.

Point `COPILOT_USAGE_CMD` at whatever exposes your real numbers, e.g. a
`gh api` wrapper that prints the JSON above; the tool just consumes its stdout.
A ready-to-copy template lives in [`.copilot_usage.example.json`](.copilot_usage.example.json).

Because `status` collapses every "no window" cause to a single line, use the
**`copilot-usage`** doctor to validate setup. It reports which source is in use,
what it parsed (reset time, usage %, trigger decision), and prints actionable
notes — distinguishing "not configured" from "command failed", "bad JSON", or
"no reset time". It exits non-zero when the source is unusable, so a setup
script can gate on it:

```bash
COPILOT_ENABLED=1 python3 last_second.py copilot-usage
```

## Web dashboard

```bash
python3 webapp/app.py    # http://localhost:8400
```

Browse past runs (filter by provider/status), view each run's SUMMARY.md,
transcript, error log, and produced files, plus the pending idea queue and
watch-log tail. It reads the filesystem directly — no database. Provider is
detected per run dir: `claude_output.md` → claude, `copilot_output.md` →
copilot (for the planned Copilot variant).

Add ideas by appending lines to `ideas.txt` (top idea runs first). Each run:

1. Pops the next idea from `ideas.txt`
2. Creates `runs/<timestamp>-<slug>/` and runs `claude -p` there with a
   build-this-idea prompt (asks for a `SUMMARY.md` in each run)
3. Saves the transcript to `claude_output.md` and logs the result to
   `ideas_done.txt`. If the run fails because the plan's session limit was
   hit, the idea is put back at the top of `ideas.txt` (logged as
   `limit-requeued`) and processing stops until the window resets.
4. Re-checks the window and keeps going until the reset passes, usage hits
   95%, or the queue is empty

## Configuration (env vars)

| Var | Default | Meaning |
|---|---|---|
| `THRESHOLD_MINUTES` | `45` | Activate when ≤ this many minutes remain |
| `MAX_USAGE_PERCENT` | `95` | Don't spend if usage is already ≥ this (an unsized allotment blocks launches; see `ALLOW_UNKNOWN_USAGE`) |
| `TOKEN_LIMIT` | `auto` | Block allotment; `auto` = largest past block |
| `AUTO_LIMIT_TTL` | `600` | Seconds to reuse the cached auto TOKEN_LIMIT before rescanning ccusage history; `0` = always recompute |
| `IDEA_TIMEOUT` | `540` | Max seconds per idea (also capped by time left) |
| `MAX_PARALLEL_IDEAS` | `1` | Run up to this many independent ideas concurrently per check (`1` = sequential) |
| `MAX_IDEA_RETRIES` | `2` | Times a failed idea (timeout, or error when `RETRY_ON_ERROR`) is re-queued before giving up |
| `RETRY_ON_ERROR` | `1` | Auto-retry ideas that fail with an ordinary nonzero exit (not just timeouts); `0` marks them done immediately |
| `RETRY_BACKOFF_BASE` | `300` | Seconds to hold a failed idea out of rotation before its 1st retry (grows exponentially per attempt) |
| `RETRY_BACKOFF_FACTOR` | `2` | Geometric growth of the backoff delay per attempt |
| `RETRY_BACKOFF_MAX` | `3600` | Cap on a single retry backoff delay (seconds) |
| `RETRY_BACKOFF_JITTER` | `0.1` | ± fraction of random jitter applied to each backoff to avoid retry alignment |
| `REFILL_MINUTES` | `60` | When the queue is empty and ≤ this many min remain, auto-pull a random idea from `IDEAS_SUGGESTIONS.md` |
| `SUGGESTIONS_FILE` | `../IDEAS_SUGGESTIONS.md` | Source of suggestions for auto-refill |
| `CHECK_INTERVAL` | `60` | Watch-mode poll interval (seconds) |
| `VALIDATE_IDEAS` | `1` | Pre-check each idea before running it; a malformed idea is recorded `invalid` and dropped (never retried). `0` disables enforcement |
| `IDEA_MIN_LENGTH` | `10` | Reject ideas shorter than this many characters |
| `IDEA_MAX_LENGTH` | `2000` | Reject ideas longer than this many characters |
| `CLAUDE_FLAGS` | `--permission-mode acceptEdits` | Extra flags for `claude -p` (`--permission-mode`, `--add-dir`, `--dangerously-skip-permissions` are dropped) |
| `UNATTENDED_PERMISSION_MODE` | `acceptEdits` | Permission mode written into every `claude -p` command line |
| `REQUIRE_IDEA_TARGET` | `1` | Refuse ideas without a declared target directory and goal |
| `ALLOW_UNSANDBOXED_PROVIDERS` | `0` | `1` lets Copilot and fallback CLIs launch even though their runs cannot be pinned |
| `ALLOW_UNKNOWN_USAGE` | `0` | `1` lets a run launch when the allotment cannot be sized |
| `MIN_MINUTES_LEFT` | `2` | Hard floor: never launch with fewer minutes left |
| `MAX_IDEAS_PER_BLOCK` | `3` | Never launch more ideas than this per 5-hour block |
| `AUTO_PARK_AFTER` | `3` | Park an idea after this many consecutive failed attempts (`0` disables) |
| `RUNS_DIR` | `runs/` | Where run transcripts and artifacts go; set a path outside the repo to keep outputs out of it |
| `IDEAS_DIR` | `ideas/` | The idea store; when the directory is absent the legacy `ideas.txt` queue is used |
| `CLAUDE_MODEL` | _(empty)_ | Model for Claude runs (`opus` / `sonnet` / `haiku`, or a full id like `claude-opus-4-8`); empty uses the CLI default. The `--model` flag overrides it |
| `COPILOT_MODEL` | _(empty)_ | Model for Copilot runs; empty uses the Copilot CLI default |
| `COPILOT_ENABLED` | `0` | `1` also monitors GitHub Copilot |
| `COPILOT_THRESHOLD_MINUTES` | `1440` | Activate when ≤ this many minutes remain before Copilot's monthly reset |
| `COPILOT_MAX_USAGE_PERCENT` | `=MAX_USAGE_PERCENT` | Don't spend Copilot quota past this |
| `COPILOT_USAGE_FILE` | `.copilot_usage.json` | JSON usage doc to read |
| `COPILOT_USAGE_CMD` | _(empty)_ | Shell cmd printing usage JSON (wins over the file) |
| `COPILOT_BIN` | `copilot` | Copilot CLI used to run an idea |
| `COPILOT_FLAGS` | `--allow-all-tools` | Extra flags for `copilot -p` |
| `FALLBACK_ENABLED` | `0` | `1` retries a rate-limited / 5xx primary run on a fallback provider |
| `FALLBACK_PROVIDER` | `gpt-4o` | Fallback name; `copilot` reuses the Copilot provider, else a generic CLI (see `FALLBACK_BIN`) |
| `FALLBACK_BIN` | _(empty)_ | CLI invoked as `<bin> -p <prompt> <flags>` (e.g. a GPT-4o/OpenAI wrapper) |
| `FALLBACK_FLAGS` | _(empty)_ | Extra flags appended to the fallback CLI |
| `DESKTOP_NOTIFY` | `1` | `0` suppresses desktop toast notifications (start + completion) on Linux/WSL/macOS |
| `WEBHOOK_URL` | _(empty)_ | POST a JSON run-completion payload here; a `hooks.slack.com` / `discord.com/api/webhooks` URL gets a Slack / Discord message instead |
| `WEBHOOK_NOTIFY_ON` | `all` | Statuses to notify on (comma list, prefix-matched) or `all` |
| `WEBHOOK_TIMEOUT` | `10` | Webhook POST timeout (seconds) |
| `DISCORD_BOT_TOKEN` | _(empty)_ | Bot token; enables the `discord` control command (needs `discord.py`) |
| `DISCORD_PREFIX` | `!` | Command prefix the bot listens for |
| `DISCORD_CHANNEL_ID` | _(empty)_ | Restrict control to this channel id (empty = any) |
| `DISCORD_ALLOWED_USERS` | _(empty)_ | Comma list of user ids allowed to issue commands (empty = any) |
| `DATADOG_API_KEY` | _(empty)_ | Enables pushing token/idea metrics to the Datadog metrics API when set |
| `DATADOG_SITE` | `datadoghq.com` | Datadog region host (e.g. `datadoghq.eu`, `us5.datadoghq.com`) |
| `DATADOG_METRIC_PREFIX` | `last_second_usage` | Prefix for every exported metric name |
| `DATADOG_TAGS` | _(empty)_ | Comma list of extra `key:value` tags applied to every metric |
| `DATADOG_TIMEOUT` | `10` | Datadog submission timeout (seconds) |

Unattended runs cannot be given `--dangerously-skip-permissions`; see
"Safety" above for what a run may touch and how to change the pinned mode.

## Run it automatically

Watch mode is simplest: keep `python3 last_second.py watch` in a terminal
(or tmux). Or cron it every 5 minutes:

```cron
*/5 * * * * cd /home/john/fable5/last_second_usage && /usr/bin/python3 last_second.py check >> watch.log 2>&1
```
