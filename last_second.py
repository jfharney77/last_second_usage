#!/usr/bin/env python3
"""Burn leftover Claude Code quota on queued ideas before the 5-hour window resets.

Claude Code subscriptions meter usage in rolling 5-hour blocks. This tool
watches the active block (via `ccusage`, which reads the local transcript
files) and, when the reset is close and usage is still under a threshold,
feeds ideas from ideas.txt to headless Claude Code (`claude -p`) so the
remaining allotment is not wasted.

A second provider, GitHub Copilot, can be monitored alongside Claude (opt-in
via COPILOT_ENABLED=1). Copilot meters "premium requests" against a monthly
allowance, so its usage is read from a small JSON document (printed by
COPILOT_USAGE_CMD or kept in COPILOT_USAGE_FILE) and ideas are run with the
`copilot` CLI when the monthly reset is near. Both services share one idea queue
and one dashboard. See the Copilot env vars below.

Commands:
    status            Window status for every provider + pending ideas.
    plan              Dry-run: preview which ideas would run now, run nothing.
    validate          Pre-check every pending idea with the input-validation
                      framework; report errors/warnings, run nothing.
    check             Single check; processes ideas while conditions hold.
    watch             Loop forever, running a check every CHECK_INTERVAL seconds.
    run-one [prov] [--dry-run]
                      Process the next idea now, ignoring conditions (testing).
                      prov = claude (default) or copilot.
                      --dry-run: print which idea would run and estimated token
                                 cost without actually invoking the agent.
    prioritize        Re-order ideas.txt by estimated impact/effort.
    presets <sub>     Save/re-load favorite queue combinations (see below).
    generate          Generate ideas now if the queue is low (normally auto-runs during check).
    stats             Print historical run analytics (success rate, category breakdown).
    archive [query]   Search historical runs by project, idea slug, and date (see below).
    bundle [dir ...]  (Re)build a run's artifacts.zip (prompt+outputs+logs) (see below).
    pause               Pause the queue; check/watch skip processing until resumed.
    resume              Resume the queue after a pause.
    notify-test         Send a test webhook/Slack/Discord notification (verify WEBHOOK_URL).
    datadog-test        Push a metrics snapshot to Datadog (verify DATADOG_API_KEY).
    copilot-usage       Validate/explain the Copilot usage source (setup doctor).
    discord             Run the Discord control bot (drive commands from a channel).
    list [--status S] [--all]   Show the ideas/ store (pending/running/failed/parked).
    add TEXT --dir PATH --goal TEXT   Queue an idea in the ideas/ store.
    park ID [--reason TEXT]     Take an idea out of rotation.
    retry ID [--dir PATH] [--goal TEXT]   Requeue a failed/parked idea (resets attempts).
    report [--last 30d] [--json]  What spent quota produced: success rate, diff
                        volume, consistently failing ideas.

Saved run presets (the `presets` command):
    presets list              List saved presets.
    presets save NAME         Snapshot the current queue as a named preset.
    presets show NAME         Print the ideas stored in a preset.
    presets load NAME         Append a preset's ideas to the queue.
    presets load NAME --replace   Replace the pending queue with the preset.
    presets delete NAME       Remove a preset.
  Presets are stored in .run_presets.json so a favorite combination of ideas
  can be re-run later without rebuilding the queue by hand.

Run archive search (the `archive` command):
    archive QUERY ...            Free-text search over the idea, slug, and project.
    archive --project NAME       Only runs for a project (substring match).
    archive --slug TEXT          Only runs whose run-dir slug contains TEXT.
    archive --date PREFIX        Only runs on a date prefix (e.g. 2026-06 or 2026-06-12).
    archive --status PREFIX      Only runs with a status prefix (ok, exit, timeout, limit).
    archive ... --limit N|--all  Cap (default 20) or show every match.
    archive ... --json           Emit matching records as JSON for scripting.
  Filters combine (AND) and read from ideas_done.txt; results are newest-first.

Trigger conditions (env-overridable):
    THRESHOLD_MINUTES  default 45   - minutes left in the block to activate
    MAX_USAGE_PERCENT  default 95   - skip if usage is already past this
    TOKEN_LIMIT        default auto - block token allotment; "auto" uses the
                                      largest completed historical block
    IDEA_TIMEOUT       default 540  - max seconds per idea run (also capped
                                      by the time remaining in the block). An
                                      individual idea may lower this with a
                                      trailing [timeout=SECONDS] annotation
                                      (e.g. "...  [timeout=90s]" / "5m" / "1h")
                                      so one slow job can't block the queue.
    MAX_PARALLEL_IDEAS default 1    - run up to this many independent ideas
                                      concurrently per check (1 = sequential)
    CHECK_INTERVAL     default 60   - watch-mode polling interval (seconds)
    CLAUDE_FLAGS       default "--permission-mode acceptEdits"
    CLAUDE_MODEL       default ""   - model for Claude runs (e.g. opus / sonnet /
                                      haiku, or a full id); empty = CLI default.
                                      The `--model <name>` CLI flag overrides it.
    COPILOT_MODEL      default ""   - model for Copilot runs; empty = CLI default

Idea input validation (pre-checks an idea before it is executed):
    VALIDATE_IDEAS     default 1    - 0 disables run-time enforcement entirely.
                                      When on, an idea that fails a blocking
                                      check is recorded "invalid" and dropped
                                      (never retried) instead of spending quota.
    IDEA_MIN_LENGTH    default 10   - reject ideas shorter than this many chars.
    IDEA_MAX_LENGTH    default 2000 - reject ideas longer than this many chars.
  The `validate` command pre-checks the whole queue offline without running.

Smart retry with exponential backoff:
    A failed idea is re-queued at the bottom but held out of rotation for an
    exponentially growing delay, so one flapping idea can't burn the window on
    instant retries while other ideas keep flowing. Timeouts always retry;
    ordinary nonzero exits retry when RETRY_ON_ERROR is on. After
    MAX_IDEA_RETRIES the idea is recorded as "<kind>-gaveup".
    RETRY_ON_ERROR       default 1    - retry ordinary nonzero-exit failures too
    RETRY_BACKOFF_BASE   default 300  - seconds before the 1st retry
    RETRY_BACKOFF_FACTOR default 2    - geometric growth per attempt
    RETRY_BACKOFF_MAX    default 3600 - cap on a single backoff (seconds)
    RETRY_BACKOFF_JITTER default 0.1  - +/- fraction of jitter on each backoff

Run-completion notifier (optional; off unless WEBHOOK_URL is set):
    WEBHOOK_URL        default ""   - POST a JSON payload here when a run finishes.
                                      A Slack incoming-webhook URL (contains
                                      "hooks.slack.com") is auto-detected and sent
                                      a Slack-shaped {"text": ...} message instead.
    WEBHOOK_NOTIFY_ON  default all  - comma list of statuses to notify on (prefix
                                      match, e.g. "ok,timeout-gaveup"), or "all".
    WEBHOOK_TIMEOUT    default 10   - POST timeout in seconds.
                                      A Discord webhook URL (contains
                                      "discord.com/api/webhooks") is auto-detected
                                      and sent a Discord {"content": ...} message.

Datadog metrics export (optional; off unless DATADOG_API_KEY is set):
    DATADOG_API_KEY       default ""  - enables pushing token/idea metrics to the
                                        Datadog metrics API when set.
    DATADOG_SITE          default datadoghq.com - region host (e.g. datadoghq.eu,
                                        us5.datadoghq.com).
    DATADOG_METRIC_PREFIX default last_second_usage - prefix for every metric name.
    DATADOG_TAGS          default ""  - comma list of extra "key:value" tags.
    DATADOG_TIMEOUT       default 10  - submission timeout in seconds.
  Metrics: <prefix>.run.completed (count), <prefix>.tokens.used,
  <prefix>.usage.percent, <prefix>.minutes_left, <prefix>.ideas.pending (gauges).

Desktop toast notifications (optional; on by default):
    DESKTOP_NOTIFY     default 1    - set to 0 to silence desktop toasts entirely.
                                      Fires once when an idea starts running and once
                                      when it finishes. Uses notify-send (Linux),
                                      PowerShell WinRT toast (WSL/Windows), or
                                      osascript (macOS), whichever is found first.

Screencast replay recording (optional; off by default):
    RECORD_REPLAY      default 0    - 1 streams each idea run and saves its output as
                                      a replay.cast (asciinema v2 format) inside the
                                      run directory. Play back with:
                                        asciinema play runs/<dir>/replay.cast
                                      No external tools required to record; asciinema
                                      is only needed for playback.

Per-run artifact bundler (optional; on by default):
    BUNDLE_ARTIFACTS     default 1    - 0 disables auto-bundling. When on, every
                                        finished run's prompt, transcript(s), error
                                        log(s), replay.cast, and a bundle_meta.json
                                        sidecar are zipped into <run>/artifacts.zip.
    BUNDLE_NAME          default artifacts.zip - archive filename inside the run dir.
    BUNDLE_INCLUDE_CAST  default 1    - 0 leaves the (large) replay.cast out of the zip.
  Bundling is best-effort: a failure is logged and never affects the run. The
  `bundle [dir ...]` command (re)builds the archive for existing run dirs on
  demand (--latest / --all / --missing), forced regardless of BUNDLE_ARTIFACTS.

Discord control bot (optional; off unless DISCORD_BOT_TOKEN is set; `discord` cmd):
    DISCORD_BOT_TOKEN     default ""  - bot token; enables the `discord` command.
                                        Needs the `discord.py` package installed.
    DISCORD_PREFIX        default "!" - command prefix listened for in channels.
    DISCORD_CHANNEL_ID    default ""  - restrict control to this channel id (empty=any).
    DISCORD_ALLOWED_USERS default ""  - comma list of user ids allowed (empty=any).

Copilot provider (all opt-in; ignored unless COPILOT_ENABLED is set):
    COPILOT_ENABLED            default 0    - 1 enables Copilot monitoring
    COPILOT_THRESHOLD_MINUTES  default 1440 - minutes before the monthly reset to
                                              start burning remaining requests
    COPILOT_MAX_USAGE_PERCENT  default =MAX_USAGE_PERCENT - skip if already past
    COPILOT_USAGE_FILE  default .copilot_usage.json - JSON usage doc to read
    COPILOT_USAGE_CMD   default ""   - shell cmd printing usage JSON (wins over file)
    COPILOT_BIN         default copilot - Copilot CLI used to run an idea
    COPILOT_FLAGS       default "--allow-all-tools"

Multi-provider fallback (optional; off unless FALLBACK_ENABLED is set):
    FALLBACK_ENABLED    default 0       - 1 enables retrying a rate-limited or
                                          server-errored (5xx) primary run on a
                                          second provider, attributing the run to
                                          whoever ultimately completes it.
    FALLBACK_PROVIDER   default gpt-4o  - fallback name. "copilot" reuses the
                                          Copilot provider; any other value builds
                                          a generic CLI provider (see FALLBACK_BIN).
    FALLBACK_BIN        default ""      - CLI invoked as `<bin> -p <prompt> <flags>`
                                          (e.g. a small GPT-4o/OpenAI wrapper).
    FALLBACK_FLAGS      default ""      - extra args appended to the fallback CLI.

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
import threading
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

BASE_DIR = Path(__file__).resolve().parent
IDEAS_FILE = BASE_DIR / "ideas.txt"
DONE_FILE = BASE_DIR / "ideas_done.txt"
# Run transcripts and artifacts. Gitignored; point RUNS_DIR outside the repo to keep
# the tool from accumulating its own products (see DEFERRED_ACTIONS.md).
RUNS_DIR = Path(os.path.expanduser(os.getenv("RUNS_DIR", str(BASE_DIR / "runs"))))
BACKOFF_FILE = BASE_DIR / ".limit_backoff"  # persists "wait until window reset" across checks (Claude)
COPILOT_BACKOFF_FILE = BASE_DIR / ".limit_backoff_copilot"  # same, for the Copilot provider
RETRIES_FILE = BASE_DIR / ".idea_retries.json"  # per-idea retry counts (timeout + error)
RETRY_BACKOFF_FILE = BASE_DIR / ".idea_retry_backoff.json"  # per-idea "don't retry until" timestamps
PRESETS_FILE = BASE_DIR / ".run_presets.json"  # named, saved snapshots of the idea queue
TOKEN_CACHE_FILE = BASE_DIR / ".token_cache.json"  # cached token limit + age
PAUSE_FILE = BASE_DIR / ".paused"  # when present, check skips processing
USAGE_STATE_FILE = BASE_DIR / ".usage_state.json"  # last ccusage fault (why the estimate is unknown)
BLOCK_LAUNCHES_FILE = BASE_DIR / ".block_launches.json"  # ideas launched in the current 5h block
IDEAS_DIR = Path(os.getenv("IDEAS_DIR", str(BASE_DIR / "ideas")))  # one-file-per-idea queue store
RUN_RECORDS_FILE = BASE_DIR / ".run_records.jsonl"  # per-run outcome records (what the quota produced)
SUGGESTIONS_FILE = Path(os.getenv("SUGGESTIONS_FILE", str(BASE_DIR.parent / "IDEAS_SUGGESTIONS.md")))

THRESHOLD_MINUTES = float(os.getenv("THRESHOLD_MINUTES", "45"))
MAX_USAGE_PERCENT = float(os.getenv("MAX_USAGE_PERCENT", "95"))
TOKEN_LIMIT = os.getenv("TOKEN_LIMIT", "auto")
IDEA_TIMEOUT = int(os.getenv("IDEA_TIMEOUT", "540"))
MAX_PARALLEL_IDEAS = max(1, int(os.getenv("MAX_PARALLEL_IDEAS", "1")))  # ideas run concurrently per check
MAX_IDEA_RETRIES = int(os.getenv("MAX_IDEA_RETRIES", "2"))  # retry requeues before giving up
# Smart retry with exponential backoff. A retryable failure (timeout, or an
# ordinary nonzero exit when RETRY_ON_ERROR is on) is requeued at the bottom but
# held back from re-running until a delay has passed, so a flapping idea doesn't
# burn the whole window on instant retries. The delay grows geometrically per
# attempt: delay = min(RETRY_BACKOFF_MAX, RETRY_BACKOFF_BASE * FACTOR**(attempt-1)),
# nudged by +/- RETRY_BACKOFF_JITTER to avoid thundering-herd alignment.
RETRY_ON_ERROR = os.getenv("RETRY_ON_ERROR", "1") not in ("0", "false", "False", "")
RETRY_BACKOFF_BASE = float(os.getenv("RETRY_BACKOFF_BASE", "300"))   # seconds before the 1st retry
RETRY_BACKOFF_FACTOR = float(os.getenv("RETRY_BACKOFF_FACTOR", "2"))  # geometric growth per attempt
RETRY_BACKOFF_MAX = float(os.getenv("RETRY_BACKOFF_MAX", "3600"))    # cap on a single backoff (seconds)
RETRY_BACKOFF_JITTER = float(os.getenv("RETRY_BACKOFF_JITTER", "0.1"))  # +/- fraction of jitter
REFILL_MINUTES = float(os.getenv("REFILL_MINUTES", "60"))  # auto-pull a suggestion when idle queue & <= this many min left
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "60"))
# Idea input validation. Each idea is pre-checked before it is handed to a
# provider so an obviously-unrunnable queue entry (empty, a stray template
# placeholder, control characters, or absurd lengths) is rejected up front
# rather than burning a quota window on a run that can't succeed. Enforcement
# happens at the single execution chokepoint (run_idea); set VALIDATE_IDEAS=0
# to disable it. The `validate` command pre-checks the whole queue offline.
VALIDATE_IDEAS = os.getenv("VALIDATE_IDEAS", "1").strip().lower() not in ("0", "", "false", "no")
IDEA_MIN_LENGTH = int(os.getenv("IDEA_MIN_LENGTH", "10"))   # shorter is unlikely to be actionable
IDEA_MAX_LENGTH = int(os.getenv("IDEA_MAX_LENGTH", "2000"))  # guards against a pasted blob/whole file
# How long an auto-derived TOKEN_LIMIT (the peak of completed blocks) may be
# reused before recomputing it across the full ccusage history. The peak is
# monotonic and only nudges up when a fresh block exceeds the prior record, so
# a few minutes of staleness is harmless and saves scanning ~30+ blocks each poll.
AUTO_LIMIT_TTL = int(os.getenv("AUTO_LIMIT_TTL", "600"))
CLAUDE_FLAGS = os.getenv("CLAUDE_FLAGS", "--permission-mode acceptEdits").split()
# Model to run ideas on. Empty (the default) lets the Claude Code CLI pick its
# configured default model; set e.g. CLAUDE_MODEL=opus / sonnet / haiku, or a
# full id like claude-opus-4-8, to pin it. The `--model <name>` CLI flag
# overrides this for a single invocation.
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "").strip()

# ---------- fail-closed launch gates ----------
# The percentage is an *estimate*: the plan's real limit is opaque, so usage is
# measured against the largest completed historical block (see estimate_basis).
# An estimate that is wrong in the optimistic direction costs a whole block, so
# every uncertainty resolves to "do not run":
#   * ccusage unavailable/unparseable  -> no window, no launch (see _fetch_blocks)
#   * allotment unsizable (percent None) -> no launch unless ALLOW_UNKNOWN_USAGE=1
#   * minutes_left below MIN_MINUTES_LEFT -> no launch (hard floor, below which a
#     run cannot finish and only leaks into the next block)
#   * MAX_IDEAS_PER_BLOCK launches already made in this block -> no launch,
#     whatever the estimate says
ALLOW_UNKNOWN_USAGE = os.getenv("ALLOW_UNKNOWN_USAGE", "0").strip().lower() not in ("0", "", "false", "no")
MIN_MINUTES_LEFT = float(os.getenv("MIN_MINUTES_LEFT", "2"))
MAX_IDEAS_PER_BLOCK = int(os.getenv("MAX_IDEAS_PER_BLOCK", "3"))

# ---------- unattended run sandbox ----------
# Runs are launched by a timer with nobody watching, so the blast radius is
# whatever directory and permission mode the run inherits. Neither is inherited:
# every idea must declare its own target directory ([dir=...]) and a one-line
# goal ([goal=...]); the run's cwd is pinned to that directory and the permission
# mode is written into the command line explicitly. An idea that declares no
# directory is refused rather than run somewhere arbitrary.
#
# What an unattended run may touch: its declared target directory (the process
# cwd) under UNATTENDED_PERMISSION_MODE, plus the run directory under runs/ that
# holds the transcript. It may not run in this repo, in $HOME, or at the
# filesystem root; resolve_target_dir refuses those.
REQUIRE_IDEA_TARGET = os.getenv("REQUIRE_IDEA_TARGET", "1").strip().lower() not in ("0", "", "false", "no")
UNATTENDED_PERMISSION_MODE = os.getenv("UNATTENDED_PERMISSION_MODE", "acceptEdits").strip() or "acceptEdits"
AUTO_PARK_AFTER = int(os.getenv("AUTO_PARK_AFTER", "3"))  # consecutive failures before an idea is parked
# Copilot (--allow-all-tools) and generic fallback CLIs have no permission mode
# this tool can pin, so their runs are not sandboxed. They stay off unless this
# is set explicitly; a closed "sandbox" gate is shown in status/plan otherwise.
ALLOW_UNSANDBOXED_PROVIDERS = os.getenv("ALLOW_UNSANDBOXED_PROVIDERS", "0").strip().lower() not in ("0", "", "false", "no")

# ---------- run-completion notifier (optional webhook / Slack) ----------
# When WEBHOOK_URL is set, every finished run POSTs a small JSON payload
# describing the run (idea, provider, status, run dir). A Slack incoming
# webhook URL (contains "hooks.slack.com") is auto-detected and sent the
# Slack-shaped {"text": ...} body instead of the raw payload. Notifying is
# best-effort: failures are logged and never interrupt a run. WEBHOOK_NOTIFY_ON
# is a comma list of statuses to notify on, or "all" (default); statuses are
# matched by prefix so "timeout" covers "timeout-requeued (1/2)" etc.
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip()
WEBHOOK_TIMEOUT = int(os.getenv("WEBHOOK_TIMEOUT", "10"))
WEBHOOK_NOTIFY_ON = os.getenv("WEBHOOK_NOTIFY_ON", "all").strip()
DESKTOP_NOTIFY = os.getenv("DESKTOP_NOTIFY", "1").strip().lower() not in ("0", "", "false", "no")
RECORD_REPLAY = os.getenv("RECORD_REPLAY", "0").strip().lower() not in ("0", "", "false", "no")

# ---------- per-run artifact bundler (optional; on by default) ----------
# When a run finishes, the run directory's artifacts — the rendered prompt, the
# provider transcript(s), any error log, the replay.cast (if recorded), plus a
# small bundle_meta.json describing the run — are collected into a single
# <run_dir>/artifacts.zip so a run can be archived, attached to a ticket, or
# handed off as one self-describing file. It is best-effort: any failure is
# logged and never changes a run's status or interrupts it. Set BUNDLE_ARTIFACTS=0
# to disable. BUNDLE_NAME renames the archive; BUNDLE_INCLUDE_CAST=0 leaves the
# (potentially large) replay.cast out of the bundle. The `bundle` command can
# (re)build the archive for any existing run directory on demand.
BUNDLE_ARTIFACTS = os.getenv("BUNDLE_ARTIFACTS", "1").strip().lower() not in ("0", "", "false", "no")
BUNDLE_NAME = os.getenv("BUNDLE_NAME", "artifacts.zip").strip() or "artifacts.zip"
BUNDLE_INCLUDE_CAST = os.getenv("BUNDLE_INCLUDE_CAST", "1").strip().lower() not in ("0", "", "false", "no")
PROMPT_FILENAME = "prompt.txt"          # rendered prompt captured into the run dir for the bundle
BUNDLE_META_FILENAME = "bundle_meta.json"  # run metadata sidecar written alongside the bundle

# ---------- Datadog metrics export (optional; off unless DATADOG_API_KEY set) ----------
# When a Datadog API key is configured, token-usage and run/idea metrics are
# pushed to the Datadog metrics API (POST /api/v1/series) so the queue can be
# graphed and alerted on alongside the rest of your monitoring. It is entirely
# opt-in and best-effort: every submission is wrapped so a network hiccup or a
# bad key only logs a line and never interrupts or fails a run. Metrics:
#   <prefix>.run.completed   count, tagged status:/provider:/ok:  (per finished run)
#   <prefix>.tokens.used     gauge, active block token count      (per check/status)
#   <prefix>.usage.percent   gauge, estimated % of allotment used
#   <prefix>.minutes_left    gauge, minutes left in the active block
#   <prefix>.ideas.pending   gauge, ideas waiting in the queue
# DATADOG_SITE selects the region (datadoghq.com, datadoghq.eu, us5.datadoghq.com…).
DATADOG_API_KEY = os.getenv("DATADOG_API_KEY", "").strip()
DATADOG_SITE = os.getenv("DATADOG_SITE", "datadoghq.com").strip() or "datadoghq.com"
DATADOG_METRIC_PREFIX = os.getenv("DATADOG_METRIC_PREFIX", "last_second_usage").strip() or "last_second_usage"
DATADOG_TIMEOUT = int(os.getenv("DATADOG_TIMEOUT", "10"))
# Extra tags applied to every metric, comma-separated "key:value" pairs.
DATADOG_TAGS = [t.strip() for t in os.getenv("DATADOG_TAGS", "").split(",") if t.strip()]

# ---------- Discord bot control (optional; off unless DISCORD_BOT_TOKEN set) ----------
# A small Discord bot lets you drive the same commands from a chat channel
# (status / plan / ideas / add / pause / resume / check / stats / run). It is
# opt-in and needs the `discord.py` package; without the token the `discord`
# command just prints setup help. A Discord *webhook* URL (containing
# "discord.com/api/webhooks") is also auto-detected by the run-completion
# notifier, so run results can post to the same channel without the bot.
DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
DISCORD_PREFIX = os.getenv("DISCORD_PREFIX", "!").strip() or "!"
# Optional allow-lists; empty means "no restriction on that dimension".
DISCORD_CHANNEL_ID = os.getenv("DISCORD_CHANNEL_ID", "").strip()
DISCORD_ALLOWED_USERS = [u.strip() for u in os.getenv("DISCORD_ALLOWED_USERS", "").split(",") if u.strip()]

# ---------- Copilot provider (optional second service) ----------
# GitHub Copilot meters "premium requests" against a *monthly* allowance rather
# than Claude's rolling 5-hour token block, and there is no stable local
# transcript to read the way ccusage does. So Copilot usage is sourced from a
# small JSON document — either printed by COPILOT_USAGE_CMD (e.g. a `gh api`
# wrapper) or kept in COPILOT_USAGE_FILE. Anything missing/malformed degrades to
# "no window / do nothing", exactly like the Claude path.
COPILOT_ENABLED = os.getenv("COPILOT_ENABLED", "0").strip().lower() not in ("0", "", "false", "no")
COPILOT_THRESHOLD_MINUTES = float(os.getenv("COPILOT_THRESHOLD_MINUTES", "1440"))  # default 24h before reset
COPILOT_MAX_USAGE_PERCENT = float(os.getenv("COPILOT_MAX_USAGE_PERCENT", str(MAX_USAGE_PERCENT)))
COPILOT_USAGE_FILE = Path(os.getenv("COPILOT_USAGE_FILE", str(BASE_DIR / ".copilot_usage.json")))
COPILOT_USAGE_CMD = os.getenv("COPILOT_USAGE_CMD", "").strip()  # optional shell cmd printing usage JSON
COPILOT_BIN = os.getenv("COPILOT_BIN", "copilot")  # GitHub Copilot CLI binary
COPILOT_FLAGS = os.getenv("COPILOT_FLAGS", "--allow-all-tools").split()
# Model for Copilot runs; empty uses the Copilot CLI default. The shared
# `--model` CLI flag overrides this too.
COPILOT_MODEL = os.getenv("COPILOT_MODEL", "").strip()

# ---------- multi-provider fallback (optional; off unless FALLBACK_ENABLED set) ----------
# A rate-limit or server (5xx) failure on the primary provider is transient and
# not the idea's fault, so the same idea is retried once on a fallback provider
# before the normal requeue/give-up handling, and the provider that ultimately
# completes it is logged. Opt-in and disabled by default, so single-provider
# behavior is unchanged. The fallback is only ever invoked to *run* an idea (its
# quota window is never polled), so any CLI that takes `-p <prompt>` works —
# point FALLBACK_BIN at e.g. a tiny GPT-4o/OpenAI wrapper. FALLBACK_PROVIDER=copilot
# reuses the already-configured Copilot provider instead.
FALLBACK_ENABLED = os.getenv("FALLBACK_ENABLED", "0").strip().lower() not in ("0", "", "false", "no")
FALLBACK_PROVIDER = os.getenv("FALLBACK_PROVIDER", "gpt-4o").strip() or "gpt-4o"
FALLBACK_BIN = os.getenv("FALLBACK_BIN", "").strip()
FALLBACK_FLAGS = os.getenv("FALLBACK_FLAGS", "").split()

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


IDEA_PROMPT_TARGETED = """\
You are doing opportunistic work on a queued idea while spare Claude Code
quota is available. Nobody is watching this run.

Goal: {goal}
Idea: {idea}

Work only inside {dir} — it is your working directory. Do not create, modify,
or delete anything outside it, and do not touch the tool that launched you.
Build a working first implementation, keep it self-contained, and finish with a
SUMMARY.md in that directory describing what you did and how to run it. If the
idea is too large to finish, deliver the most useful runnable slice and note in
SUMMARY.md what remains.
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


def _min_color(minutes: float, threshold: float) -> str:
    """Color minutes-left value: red in trigger zone, amber approaching, green safe."""
    if minutes <= threshold:
        code = "31"        # red — in the trigger window (fires now)
    elif minutes <= threshold * 2:
        code = "33"        # amber — approaching trigger
    else:
        code = "32"        # green — plenty of time
    return _c(f"{minutes:8.1f}", code)


def _bar(value: float, limit: float, width: int = 12, fill_code: str = "") -> str:
    """Tiny ASCII gauge of value against limit (clamped), with optional ANSI fill color."""
    frac = 0.0 if limit <= 0 else max(0.0, min(1.0, value / limit))
    filled = int(round(frac * width))
    fill = _c("#" * filled, fill_code) if (fill_code and filled) else "#" * filled
    return "[" + fill + "-" * (width - filled) + "]"


def _minutes_bar_code(minutes: float, threshold: float) -> str:
    """ANSI code for the minutes bar fill: green (plenty), amber (near), red (triggered)."""
    if minutes <= threshold:
        return "31"
    if minutes <= threshold * 2:
        return "33"
    return "32"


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


_USAGE_FAULT: "str | None" = None      # why the last ccusage read was unusable
_LAST_BASIS: "dict | None" = None      # what the last percentage estimate was anchored to


def _set_usage_fault(reason: "str | None") -> None:
    """Record (in memory and on disk) why the usage state is unknown.

    `status` reads this back so an operator can tell a genuinely idle window
    from a broken ccusage — the two look identical otherwise, and only one of
    them is safe to keep polling silently.
    """
    global _USAGE_FAULT
    _USAGE_FAULT = reason
    try:
        if reason is None:
            USAGE_STATE_FILE.unlink(missing_ok=True)
        else:
            USAGE_STATE_FILE.write_text(json.dumps({
                "fault": reason,
                "at": dt.datetime.now(dt.timezone.utc).isoformat(),
            }))
    except OSError:
        pass


def usage_fault() -> dict:
    """The last recorded ccusage fault as {fault, at}, or {} when healthy."""
    if _USAGE_FAULT is not None:
        return {"fault": _USAGE_FAULT}
    try:
        data = json.loads(USAGE_STATE_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def _completed_token_totals(blocks: list) -> list:
    """totalTokens of every completed, non-gap block with a usable number."""
    return [float(b["totalTokens"]) for b in blocks
            if isinstance(b, dict) and not b.get("isActive") and not b.get("isGap")
            and isinstance(b.get("totalTokens"), (int, float))
            and not isinstance(b.get("totalTokens"), bool)]


def estimate_basis(blocks: list) -> dict:
    """Describe what the usage percentage is estimated against.

    The plan's true token limit is not published, so the denominator is the
    largest completed block ever observed. That is a floor, not the limit: if
    the real allotment is bigger, the percentage over-reads and the tool looks
    more used-up than it is; if history is thin or wildly uneven, the anchor is
    close to meaningless. Both facts belong in `status`, so they are returned
    here rather than hidden inside get_window.
    """
    basis = {"anchor_tokens": None, "anchor_date": None, "history": 0,
             "min_tokens": None, "max_tokens": None, "spread": None,
             "confidence": "none"}
    anchor = None
    for b in blocks:
        if not isinstance(b, dict) or b.get("isActive") or b.get("isGap"):
            continue
        tokens = b.get("totalTokens")
        if not isinstance(tokens, (int, float)) or isinstance(tokens, bool):
            continue
        if anchor is None or tokens > anchor[0]:
            anchor = (float(tokens), b.get("startTime") or b.get("endTime"))
    totals = _completed_token_totals(blocks)
    basis["history"] = len(totals)
    if not totals or anchor is None:
        return basis
    basis["anchor_tokens"] = anchor[0]
    basis["anchor_date"] = anchor[1]
    basis["min_tokens"] = min(totals)
    basis["max_tokens"] = max(totals)
    # Spread: how far the smallest completed block sits below the anchor. A wide
    # spread means blocks are not comparable and the anchor is a weak proxy.
    basis["spread"] = (1 - (min(totals) / max(totals))) if max(totals) else None
    if len(totals) < 3:
        basis["confidence"] = "low (too little history)"
    elif basis["spread"] is not None and basis["spread"] > 0.5:
        basis["confidence"] = "low (blocks vary widely)"
    elif len(totals) < 10:
        basis["confidence"] = "medium"
    else:
        basis["confidence"] = "high"
    return basis


def last_estimate_basis() -> dict:
    """The basis computed by the most recent get_window call (or a cached one)."""
    if _LAST_BASIS is not None:
        return _LAST_BASIS
    cache = get_token_cache()
    return cache.get("basis", {}) if isinstance(cache.get("basis"), dict) else {}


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
        _set_usage_fault(f"ccusage unavailable: {e}")
        return None
    try:
        out = subprocess.run(
            [npx, "-y", "ccusage@latest", "blocks", "--json"],
            capture_output=True, text=True, timeout=120,
        )
    except (subprocess.SubprocessError, OSError) as e:
        log(f"ccusage call failed: {e}")
        _set_usage_fault(f"ccusage call failed: {e}")
        return None
    if out.returncode != 0:
        log(f"ccusage exited {out.returncode}: {out.stderr.strip()[:200]}")
        _set_usage_fault(f"ccusage exited {out.returncode}")
        return None
    if not (out.stdout or "").strip():
        log("ccusage produced no output; treating as no active window.")
        _set_usage_fault("ccusage produced no output")
        return None
    try:
        data = json.loads(out.stdout)
    except ValueError:
        log("ccusage output was not valid JSON; treating as no active window.")
        _set_usage_fault("ccusage output was not valid JSON")
        return None
    if not isinstance(data, dict):
        _set_usage_fault("ccusage payload was not an object")
        return None
    if "blocks" not in data:
        # A payload without the key is a schema we do not understand, not an
        # idle account ({"blocks": []} is what an idle account looks like).
        _set_usage_fault("ccusage payload has no 'blocks' key")
        return None
    blocks = data["blocks"]
    if not isinstance(blocks, list):
        _set_usage_fault("ccusage payload has no usable 'blocks' list")
        return None
    _set_usage_fault(None)
    return blocks


def _cached_auto_limit() -> "float | None":
    """Return a recently-cached auto TOKEN_LIMIT, or None if absent/stale.

    The auto limit is the peak ``totalTokens`` across completed blocks — a
    value that only ever ratchets upward as new blocks finish. Re-deriving it
    by scanning every block on each poll is wasteful, so within AUTO_LIMIT_TTL
    we reuse the value persisted to TOKEN_CACHE_FILE. Only caches written in
    auto mode qualify, so a stale fixed TOKEN_LIMIT can never leak through.
    """
    if AUTO_LIMIT_TTL <= 0:
        return None
    try:
        data = json.loads(TOKEN_CACHE_FILE.read_text())
    except (ValueError, OSError):
        return None
    if data.get("limit_source") != "auto":
        return None
    cached_at = _parse_iso(data.get("cached_at"))
    if not cached_at:
        return None
    age = (dt.datetime.now(dt.timezone.utc) - cached_at).total_seconds()
    if age > AUTO_LIMIT_TTL:
        return None
    limit = data.get("limit")
    if isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > 0:
        return float(limit)
    return None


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

    global _LAST_BASIS
    _LAST_BASIS = estimate_basis(blocks)

    active = next((b for b in blocks
                   if isinstance(b, dict) and b.get("isActive")), None)
    if active is None:
        return None, None, None

    try:
        end = dt.datetime.fromisoformat(str(active["endTime"]).replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        log("Active block has no usable endTime; treating as no active window.")
        _set_usage_fault("active block has no usable endTime")
        return None, None, None
    minutes_left = (end - dt.datetime.now(dt.timezone.utc)).total_seconds() / 60

    active_tokens = active.get("totalTokens")
    if not isinstance(active_tokens, (int, float)) or isinstance(active_tokens, bool):
        log("Active block has no usable totalTokens; treating as no active window.")
        _set_usage_fault("active block has no usable totalTokens")
        return None, None, None

    if TOKEN_LIMIT != "auto":
        try:
            limit = float(TOKEN_LIMIT)
        except ValueError:
            limit = 0
    else:
        limit = _cached_auto_limit()
        if limit is None:
            past = [b["totalTokens"] for b in blocks
                    if isinstance(b, dict) and not b.get("isActive") and not b.get("isGap")
                    and isinstance(b.get("totalTokens"), (int, float))
                    and not isinstance(b.get("totalTokens"), bool)]
            limit = max(past) if past else 0
    # percent is None when the allotment can't be sized (no completed block and
    # TOKEN_LIMIT=auto) — callers must treat that as "unknown", not "0% used".
    percent = (active_tokens / limit * 100) if limit else None

    # Persist the computed limit so the dashboard can show it without re-running ccusage.
    if limit:
        try:
            TOKEN_CACHE_FILE.write_text(json.dumps({
                "limit": limit,
                "limit_source": "auto" if TOKEN_LIMIT == "auto" else "fixed",
                "active_tokens": active_tokens,
                "percent": percent,
                "cached_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "end_time": active.get("endTime"),
                "basis": _LAST_BASIS,
            }))
        except OSError:
            pass

    return minutes_left, percent, active


def get_token_cache() -> dict:
    """Return the last cached token-limit value, percent, and age."""
    if not TOKEN_CACHE_FILE.exists():
        return {}
    try:
        data = json.loads(TOKEN_CACHE_FILE.read_text())
        cached_at = _parse_iso(data.get("cached_at"))
        if cached_at:
            age_seconds = (dt.datetime.now(dt.timezone.utc) - cached_at).total_seconds()
            data["age_seconds"] = age_seconds
            data["age_text"] = f"{age_seconds:.0f}s ago" if age_seconds < 120 else f"{age_seconds/60:.1f}m ago"
        return data
    except (ValueError, OSError):
        return {}


# ---------- Pause / resume queue ----------

def is_paused() -> bool:
    return PAUSE_FILE.exists()


def _pause_info() -> dict:
    """Return the pause metadata dict, or {} when absent or not JSON (legacy plain-text file)."""
    if not PAUSE_FILE.exists():
        return {}
    try:
        data = json.loads(PAUSE_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def _pause_duration_str(paused_at_iso: str) -> str:
    """Format a human-readable duration since the pause was set."""
    try:
        paused_at = dt.datetime.fromisoformat(paused_at_iso)
        seconds = (dt.datetime.now(dt.timezone.utc) - paused_at).total_seconds()
        if seconds < 120:
            return f"{int(seconds)}s"
        if seconds < 3600:
            return f"{int(seconds / 60)}m"
        return f"{seconds / 3600:.1f}h"
    except (ValueError, TypeError):
        return ""


def cmd_pause() -> None:
    reason = " ".join(sys.argv[2:]).strip() if len(sys.argv) > 2 else ""
    already = is_paused()
    info: dict = {"paused_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    if reason:
        info["reason"] = reason
    PAUSE_FILE.write_text(json.dumps(info))
    ideas = pending_ideas()
    count_note = f" ({len(ideas)} idea(s) waiting)" if ideas else " (queue is currently empty)"
    if already:
        print(f"Queue already paused; pause timestamp reset.{count_note}")
    else:
        reason_note = f"  Reason: {reason}" if reason else ""
        print(f"Queue paused.{count_note}  Run `resume` to continue.{reason_note}")


def cmd_resume() -> None:
    info = _pause_info()
    if PAUSE_FILE.exists():
        PAUSE_FILE.unlink()
        duration = _pause_duration_str(info.get("paused_at", ""))
        dur_note = f" (was paused for {duration})" if duration else ""
        ideas = pending_ideas()
        count_note = f"  {len(ideas)} idea(s) now pending." if ideas else "  Queue is empty — add ideas to ideas.txt."
        print(f"Queue resumed.{dur_note}{count_note}")
    else:
        print("Queue was not paused.")


# ---------- Copilot usage window ----------

def _parse_iso(value) -> "dt.datetime | None":
    """Parse an ISO-8601 string (with a trailing Z) to an aware UTC datetime."""
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def _fetch_copilot_usage() -> "dict | None":
    """Load the raw Copilot usage document, or None on ANY problem.

    Source precedence: COPILOT_USAGE_CMD (shell command printing JSON) over
    COPILOT_USAGE_FILE. Mirrors `_fetch_blocks`: every uncertainty resolves to
    "no usable data" so the caller never spends on a bad reading.
    """
    text = None
    if COPILOT_USAGE_CMD:
        try:
            out = subprocess.run(
                COPILOT_USAGE_CMD, shell=True,
                capture_output=True, text=True, timeout=60,
            )
        except (subprocess.SubprocessError, OSError) as e:
            log(f"Copilot usage command failed: {e}")
            return None
        if out.returncode != 0:
            log(f"Copilot usage command exited {out.returncode}: {out.stderr.strip()[:200]}")
            return None
        text = out.stdout
    elif COPILOT_USAGE_FILE.exists():
        try:
            text = COPILOT_USAGE_FILE.read_text()
        except OSError as e:
            log(f"Copilot usage file unreadable: {e}")
            return None
    else:
        return None  # no source configured; Copilot simply has no window

    if not (text or "").strip():
        return None
    try:
        data = json.loads(text)
    except ValueError:
        log("Copilot usage was not valid JSON; treating as no window.")
        return None
    return data if isinstance(data, dict) else None


def parse_copilot_usage(data: dict) -> "tuple | None":
    """Normalize a Copilot usage dict to (percent_used, reset_at) or None.

    Tolerates a few field spellings so it can sit on top of `gh api` output or a
    hand-maintained file. percent is None when the allowance can't be sized
    (only a reset time is known) — treated as "unknown", never "0% used".

      reset:   reset_at | resetAt | reset | quota_reset_date   (required)
      percent: percent | percent_used | percentUsed            (preferred)
      else:    used / (limit | quota | entitlement | included)
    """
    reset_raw = next((data[k] for k in
                      ("reset_at", "resetAt", "reset", "quota_reset_date")
                      if data.get(k)), None)
    if reset_raw is None:
        return None
    reset_at = _parse_iso(reset_raw)
    if reset_at is None:
        return None

    def _num(value) -> "float | None":
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    percent = next((_num(data[k]) for k in ("percent", "percent_used", "percentUsed")
                    if _num(data.get(k)) is not None), None)
    if percent is None:
        used = _num(data.get("used"))
        limit = next((_num(data[k]) for k in ("limit", "quota", "entitlement", "included")
                      if _num(data.get(k)) is not None), None)
        if used is not None and limit:
            percent = used / limit * 100
    return percent, reset_at


def get_copilot_window():
    """Return (minutes_left, percent_used, meta) for the Copilot allowance.

    Returns (None, None, None) when no usage source is configured or the
    document is missing/malformed — there is then no Copilot quota to act on.
    The returned meta carries a normalized ISO `reset_at` plus the raw fields
    so status/backoff code can reuse them.
    """
    data = _fetch_copilot_usage()
    if data is None:
        return None, None, None
    parsed = parse_copilot_usage(data)
    if parsed is None:
        log("Copilot usage has no usable reset time; treating as no window.")
        return None, None, None
    percent, reset_at = parsed
    minutes_left = (reset_at - dt.datetime.now(dt.timezone.utc)).total_seconds() / 60
    meta = dict(data)
    meta["reset_at"] = reset_at.isoformat()
    return minutes_left, percent, meta


# Shape printed by `copilot-usage` to help operators stand up a source file.
COPILOT_USAGE_SAMPLE = {
    "reset_at": "2026-07-01T00:00:00Z",
    "used": 120,
    "limit": 300,
}


def copilot_diagnostics() -> dict:
    """Inspect the configured Copilot usage source and explain what monitoring
    would do with it — without running an idea or spending anything.

    Returns a structured report so both `cmd_copilot_usage` and the tests can
    reason about setup health. The point is to distinguish the several ways a
    Copilot window can read as "absent": disabled, no source configured, a
    failing/empty command, unreadable file, malformed JSON, or a document with
    no usable reset time. `status` collapses all of these to one line; this does
    not.
    """
    report = {
        "enabled": COPILOT_ENABLED,
        "source": "none",
        "source_detail": None,
        "raw": None,
        "minutes_left": None,
        "percent": None,
        "reset_at": None,
        "would_trigger": False,
        "ok": False,
        "notes": [],
    }
    notes = report["notes"]

    if not COPILOT_ENABLED:
        notes.append("COPILOT_ENABLED is off; Copilot is not monitored. Set COPILOT_ENABLED=1 to enable.")

    if COPILOT_USAGE_CMD:
        report["source"] = "cmd"
        report["source_detail"] = COPILOT_USAGE_CMD
    elif COPILOT_USAGE_FILE.exists():
        report["source"] = "file"
        report["source_detail"] = str(COPILOT_USAGE_FILE)
    else:
        report["source"] = "none"
        report["source_detail"] = str(COPILOT_USAGE_FILE)
        notes.append(
            f"No usage source: set COPILOT_USAGE_CMD (a shell command printing usage JSON, "
            f"e.g. a `gh api` wrapper) or create {COPILOT_USAGE_FILE}.")
        return report

    data = _fetch_copilot_usage()
    if data is None:
        if report["source"] == "cmd":
            notes.append("COPILOT_USAGE_CMD produced no usable JSON (command failed, exited "
                         "non-zero, or printed non-JSON). See the log line above for the cause.")
        else:
            notes.append(f"{COPILOT_USAGE_FILE} could not be read as a JSON object.")
        return report
    report["raw"] = data

    parsed = parse_copilot_usage(data)
    if parsed is None:
        notes.append("Usage document has no usable reset time. Provide one of "
                     "reset_at / resetAt / reset / quota_reset_date as an ISO-8601 timestamp.")
        return report

    percent, reset_at = parsed
    minutes_left = (reset_at - dt.datetime.now(dt.timezone.utc)).total_seconds() / 60
    report["reset_at"] = reset_at.isoformat()
    report["minutes_left"] = minutes_left
    report["percent"] = percent
    report["ok"] = True

    thr = COPILOT_THRESHOLD_MINUTES
    cap = COPILOT_MAX_USAGE_PERCENT
    if percent is None:
        notes.append("Allotment size unknown (no percent and no used/limit pair); the usage cap "
                     "is disabled, so triggering depends only on the reset time.")
        report["would_trigger"] = minutes_left <= thr
    else:
        report["would_trigger"] = minutes_left <= thr and percent < cap
        if minutes_left <= thr and percent >= cap:
            notes.append(f"Within the trigger window but usage {percent:.1f}% >= {cap:g}% cap; "
                         "monitoring would hold off to avoid overspending.")
    if minutes_left < 0:
        notes.append("Reset time is in the past; refresh the usage source so the window is current.")
    return report


# ---------- limit backoff ----------

def get_backoff(path: "Path | None" = None) -> "dt.datetime | None":
    """Time (UTC) to wait until before trying again, or None if no backoff."""
    path = path or BACKOFF_FILE
    if not path.exists():
        return None
    try:
        return dt.datetime.fromisoformat(path.read_text().strip())
    except (ValueError, OSError):
        # Corrupt/empty/unreadable backoff file: fall back to "no backoff" so
        # a garbled timestamp can never silently pin us off forever — but the
        # caller still re-evaluates live conditions before any spend.
        return None


def set_backoff(until: dt.datetime, path: "Path | None" = None) -> None:
    (path or BACKOFF_FILE).write_text(until.isoformat())


def clear_backoff(path: "Path | None" = None) -> None:
    (path or BACKOFF_FILE).unlink(missing_ok=True)


# ---------- per-block launch budget ----------

def _block_key(active: "dict | None") -> str:
    """A stable identity for the active 5h block (its id, else its end time)."""
    if not isinstance(active, dict):
        return ""
    for key in ("id", "startTime", "endTime"):
        value = active.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def block_launch_count(active: "dict | None") -> int:
    """How many ideas have already been launched inside this block."""
    key = _block_key(active)
    if not key:
        return 0
    try:
        data = json.loads(BLOCK_LAUNCHES_FILE.read_text())
    except (ValueError, OSError):
        return 0
    if not isinstance(data, dict) or data.get("block") != key:
        return 0  # a new block resets the count
    count = data.get("count")
    return count if isinstance(count, int) and not isinstance(count, bool) else 0


def note_block_launch(active: "dict | None") -> int:
    """Record one launch against this block; returns the new count."""
    key = _block_key(active)
    if not key:
        return 0
    count = block_launch_count(active) + 1
    with _FILE_LOCK:
        try:
            BLOCK_LAUNCHES_FILE.write_text(json.dumps({"block": key, "count": count}))
        except OSError:
            pass
    return count


# ---------- the launch gate ----------

def launch_decision(provider: "Provider", minutes_left, percent, active) -> dict:
    """The one place that decides whether an idea may be launched right now.

    Returns {"allow", "reason", "gates"} where `gates` lists every check with
    its outcome, so `status` and `plan` can explain a decision rather than just
    state it. Gates are evaluated in order and the first failure is the reason.

    Every gate is closed on uncertainty: no window, an unsized allotment, a
    window too short to finish a run, and an exhausted per-block budget all mean
    "do not run". Only ALLOW_UNKNOWN_USAGE=1 opens the usage gate on an unknown
    estimate, and it is off by default.
    """
    gates = []

    def gate(name, ok, detail):
        gates.append({"name": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    if not gate("sandbox", provider.name == "claude" or ALLOW_UNSANDBOXED_PROVIDERS,
                (f"--permission-mode {UNATTENDED_PERMISSION_MODE}, cwd pinned per idea"
                 if provider.name == "claude" else
                 "unsandboxed provider allowed by ALLOW_UNSANDBOXED_PROVIDERS=1"
                 if ALLOW_UNSANDBOXED_PROVIDERS else
                 "no pinnable permission mode (set ALLOW_UNSANDBOXED_PROVIDERS=1)")):
        return {"allow": False, "gates": gates,
                "reason": f"{provider.name} runs cannot be sandboxed; refusing "
                          f"(set ALLOW_UNSANDBOXED_PROVIDERS=1 to override)"}

    # The ccusage fault belongs to the Claude window; other providers read their
    # own usage source and report a missing window without it.
    fault = usage_fault().get("fault") if provider.name == "claude" else None
    if not gate("usage-source", active is not None,
                fault or ("active block readable" if active is not None
                          else "no active usage window")):
        return {"allow": False, "gates": gates,
                "reason": (f"usage state unknown ({fault}); failing closed"
                           if fault else "no active usage window")}

    if not gate("usage-known", percent is not None or ALLOW_UNKNOWN_USAGE,
                ("allotment unsizable (no completed block to anchor the estimate)"
                 if percent is None else f"{percent:.1f}% of the estimated allotment")):
        return {"allow": False, "gates": gates,
                "reason": "usage estimate unavailable; failing closed "
                          "(set ALLOW_UNKNOWN_USAGE=1 to override)"}

    if not gate("hard-floor", minutes_left >= MIN_MINUTES_LEFT,
                f"{minutes_left:.1f} min left (floor {MIN_MINUTES_LEFT:g} min)"):
        return {"allow": False, "gates": gates,
                "reason": f"only {minutes_left:.1f} min left, below the "
                          f"{MIN_MINUTES_LEFT:g} min hard floor"}

    if not gate("trigger", minutes_left <= provider.threshold_minutes,
                f"{minutes_left:.1f} min left (trigger <= {provider.threshold_minutes:g} min)"):
        return {"allow": False, "gates": gates,
                "reason": f"window not near reset: {minutes_left:.0f} min left "
                          f"> {provider.threshold_minutes:g} min trigger"}

    if not gate("usage-cap",
                percent is None or percent < provider.max_usage_percent,
                ("usage unknown (override in effect)" if percent is None
                 else f"{percent:.1f}% vs {provider.max_usage_percent:g}% cap")):
        return {"allow": False, "gates": gates,
                "reason": f"usage {percent:.1f}% >= {provider.max_usage_percent:g}% cap"}

    launched = block_launch_count(active)
    if not gate("block-budget", launched < MAX_IDEAS_PER_BLOCK,
                f"{launched}/{MAX_IDEAS_PER_BLOCK} ideas launched in this block"):
        return {"allow": False, "gates": gates,
                "reason": f"per-block launch budget spent "
                          f"({launched}/{MAX_IDEAS_PER_BLOCK} ideas this block)"}

    return {"allow": True, "gates": gates, "reason": "all launch gates pass"}


# ---------- idea queue ----------

# Serializes mutations of the shared state files (queue, retry counts, done log)
# so concurrent run_idea workers under MAX_PARALLEL_IDEAS don't lose writes.
_FILE_LOCK = threading.RLock()


def pending_ideas() -> list[str]:
    if store_enabled():
        return [i.queue_line() for i in _pending_store_ideas()]
    if not IDEAS_FILE.exists():
        return []
    return [ln.strip() for ln in IDEAS_FILE.read_text().splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def pop_idea() -> str | None:
    """Remove and return the first pending idea, preserving comments."""
    if store_enabled():
        return _store_pop(skip_backed_off=False)
    with _FILE_LOCK:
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
    if store_enabled():
        return _store_requeue(idea, top=True)
    with _FILE_LOCK:
        existing = IDEAS_FILE.read_text() if IDEAS_FILE.exists() else ""
        IDEAS_FILE.write_text(idea + "\n" + existing)


def requeue_idea_bottom(idea: str) -> None:
    """Put an idea back at the bottom so it doesn't block the rest of the queue."""
    if store_enabled():
        return _store_requeue(idea, top=False)
    with _FILE_LOCK:
        existing = IDEAS_FILE.read_text() if IDEAS_FILE.exists() else ""
        if existing and not existing.endswith("\n"):
            existing += "\n"
        IDEAS_FILE.write_text(existing + idea + "\n")


# ---------- per-idea max runtime ----------

# An idea may cap its own run with a trailing [timeout=SECONDS] annotation so one
# slow job can't hog the window the rest of the queue is waiting on. The value is
# a positive integer with an optional s/m/h suffix (bare = seconds). The token is
# metadata: it is stripped before the text is sent to the provider, used for the
# run-dir slug, or shown in notifications, but the *raw* line stays the queue
# identity (so a retry requeue keeps the cap). `timeout`, `max`, and `maxtime`
# are accepted spellings.
_IDEA_TIMEOUT_RE = re.compile(
    r"\[\s*(?:timeout|max(?:time)?)\s*=\s*(\d+)\s*([smh]?)\s*\]", re.IGNORECASE)
_IDEA_TIMEOUT_UNITS = {"": 1, "s": 1, "m": 60, "h": 3600}


def parse_idea_runtime(idea: str) -> "tuple[str, int | None]":
    """Split a per-idea max-runtime annotation off an idea line.

    Returns (clean_idea, cap_seconds) where clean_idea is the text with the
    annotation removed (and surrounding whitespace tidied) and cap_seconds is the
    parsed positive cap, or None when no usable annotation is present. A malformed
    or non-positive value yields no cap (and is flagged separately by the
    `timeout` input validator) — the bad token is still stripped so it never
    reaches the model.
    """
    m = _IDEA_TIMEOUT_RE.search(idea)
    if not m:
        return idea, None
    seconds = int(m.group(1)) * _IDEA_TIMEOUT_UNITS[m.group(2).lower()]
    clean = (idea[:m.start()] + idea[m.end():])
    clean = re.sub(r"\s{2,}", " ", clean).strip()
    return clean, (seconds if seconds > 0 else None)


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
    with _FILE_LOCK:
        counts = _load_retries()
        counts[idea] = counts.get(idea, 0) + 1
        RETRIES_FILE.write_text(json.dumps(counts))
        return counts[idea]


def clear_retry(idea: str) -> None:
    with _FILE_LOCK:
        counts = _load_retries()
        if counts.pop(idea, None) is not None:
            RETRIES_FILE.write_text(json.dumps(counts))
        clear_retry_backoff(idea)


# ---------- per-idea retry backoff ----------
# Distinct from the window-level limit backoff (BACKOFF_FILE): this holds an
# individual failing idea out of the run rotation for an exponentially growing
# delay, while letting other ideas keep flowing.

def _retry_delay(attempt: int) -> float:
    """Seconds to wait before a given retry attempt (1-based), exponentially
    growing, capped, and jittered so retries don't all realign on one tick."""
    raw = RETRY_BACKOFF_BASE * (RETRY_BACKOFF_FACTOR ** max(0, attempt - 1))
    delay = min(RETRY_BACKOFF_MAX, raw)
    if RETRY_BACKOFF_JITTER:
        delay *= 1 + random.uniform(-RETRY_BACKOFF_JITTER, RETRY_BACKOFF_JITTER)
    return max(0.0, delay)


def _load_retry_backoff() -> dict:
    if not RETRY_BACKOFF_FILE.exists():
        return {}
    try:
        data = json.loads(RETRY_BACKOFF_FILE.read_text())
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def set_retry_backoff(idea: str, until: dt.datetime) -> None:
    """Record that `idea` must not be retried before `until` (UTC)."""
    with _FILE_LOCK:
        data = _load_retry_backoff()
        data[idea] = until.isoformat()
        RETRY_BACKOFF_FILE.write_text(json.dumps(data))


def clear_retry_backoff(idea: str) -> None:
    with _FILE_LOCK:
        data = _load_retry_backoff()
        if data.pop(idea, None) is not None:
            RETRY_BACKOFF_FILE.write_text(json.dumps(data))


def retry_ready_at(idea: str) -> "dt.datetime | None":
    """Earliest time `idea` may run again, or None if it is not backed off."""
    raw = _load_retry_backoff().get(idea)
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        # A garbled timestamp must never pin an idea off forever.
        return None


def idea_in_backoff(idea: str, now: "dt.datetime | None" = None) -> bool:
    """Whether `idea` is currently held back by retry backoff."""
    ready = retry_ready_at(idea)
    if ready is None:
        return False
    return (now or dt.datetime.now(dt.timezone.utc)) < ready


def schedule_retry(idea: str) -> "tuple[int, dt.datetime | None]":
    """Record one more failed attempt for `idea` and, if it has retries left,
    requeue it at the bottom behind an exponential backoff. Returns
    (attempt, ready_at) where ready_at is None once retries are exhausted."""
    attempt = bump_retry(idea)
    if attempt > MAX_IDEA_RETRIES:
        clear_retry(idea)  # also clears any pending backoff
        return attempt, None
    ready_at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=_retry_delay(attempt))
    set_retry_backoff(idea, ready_at)
    requeue_idea_bottom(idea)
    return attempt, ready_at


def pop_ready_idea(now: "dt.datetime | None" = None) -> "str | None":
    """Pop the first pending idea that is not currently in retry backoff,
    preserving comments and the relative order of backed-off ideas. Returns None
    when the queue is empty or every pending idea is still backed off."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if store_enabled():
        return _store_pop(skip_backed_off=True, now=now)
    with _FILE_LOCK:
        if not IDEAS_FILE.exists():
            return None
        backoff = _load_retry_backoff()  # read once; the queue scan can be long

        def _backed_off(idea: str) -> bool:
            raw = backoff.get(idea)
            if not raw:
                return False
            try:
                return now < dt.datetime.fromisoformat(raw)
            except (ValueError, TypeError):
                return False  # garbled timestamp never pins an idea off

        lines = IDEAS_FILE.read_text().splitlines()
        for i, ln in enumerate(lines):
            stripped = ln.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if _backed_off(stripped):
                continue
            del lines[i]
            IDEAS_FILE.write_text("\n".join(lines) + ("\n" if lines else ""))
            return stripped
        return None


# ---------- declared target directory and goal ----------

# An unattended run must not choose its own workspace. Each idea declares one
# with a trailing [dir=PATH] annotation (aliases: cwd=, target=) and a one-line
# purpose with [goal=TEXT]; the ideas/ store carries the same two fields as
# frontmatter. Like [timeout=...] these are metadata: stripped from the text
# handed to the provider, kept on the raw queue line so a requeue preserves them.
_IDEA_TARGET_RE = re.compile(r"\[\s*(?:dir|cwd|target)\s*=\s*([^\]]+?)\s*\]", re.IGNORECASE)
_IDEA_GOAL_RE = re.compile(r"\[\s*goal\s*=\s*([^\]]+?)\s*\]", re.IGNORECASE)


def parse_idea_target(idea: str) -> "tuple[str, str | None, str | None]":
    """Split an idea line into (clean_text, raw_dir, goal). Missing parts are None."""
    raw_dir = goal = None
    m = _IDEA_TARGET_RE.search(idea)
    if m:
        raw_dir = m.group(1).strip()
    g = _IDEA_GOAL_RE.search(idea)
    if g:
        goal = g.group(1).strip()
    clean = _IDEA_ID_RE.sub("", _IDEA_GOAL_RE.sub("", _IDEA_TARGET_RE.sub("", idea)))
    return re.sub(r"\s{2,}", " ", clean).strip(), raw_dir, goal


def resolve_target_dir(raw: "str | None") -> "tuple[Path | None, str | None]":
    """Resolve a declared directory to a safe, existing absolute path.

    Returns (path, None) when the directory may host an unattended run, or
    (None, reason) when it may not. Refused: nothing declared, a path that does
    not exist or is not a directory, the filesystem root, the home directory
    itself, and anywhere inside this tool's own repo — an unattended agent must
    never be pointed at the thing that launches it.
    """
    if not raw:
        return None, "no target directory declared"
    try:
        path = Path(os.path.expanduser(raw)).resolve()
    except (OSError, RuntimeError, ValueError) as e:
        return None, f"unusable target directory {raw!r}: {e}"
    if not path.is_dir():
        return None, f"target directory does not exist: {path}"
    if path == Path(path.anchor):
        return None, "target directory may not be the filesystem root"
    if path == Path.home().resolve():
        return None, "target directory may not be the home directory itself"
    if path == BASE_DIR or BASE_DIR in path.parents:
        return None, f"target directory may not be inside this tool's repo: {path}"
    return path, None


def idea_target(idea: str) -> dict:
    """The full launch context for one idea line: text, directory, goal, error."""
    clean, raw_dir, goal = parse_idea_target(idea)
    path, error = resolve_target_dir(raw_dir)
    if path is not None and not goal:
        error = "no goal declared (add [goal=...])"
    return {"idea": clean, "raw_dir": raw_dir, "dir": path, "goal": goal,
            "error": error, "permission_mode": UNATTENDED_PERMISSION_MODE}


# ---------- ideas/ store (one file per idea, with state) ----------
#
# The queue used to be spread over several ideas*.txt files, a done log and a
# retry sidecar, so "what is pending, what failed, what shipped" needed manual
# reconciliation. When IDEAS_DIR exists it is the single source of truth:
#
#   ideas/0007-build-a-thing.md
#   ---
#   id: 0007-build-a-thing
#   dir: /home/me/projects/thing
#   goal: a CLI that builds the thing
#   status: pending            (pending | running | done | failed | parked)
#   attempts: 0                (consecutive failed attempts; reset by success or `retry`)
#   last_error:
#   created: 2026-09-12T10:00:00
#   completed:
#   order: 7                   (queue position among pending ideas)
#   ---
#   Build the thing.
#
#   ## History
#   000123 2026-09-12 10:05 [exit-1] Build the thing. -> 20260912-100001-build-the-thing
#
# History lines are the exact done-log lines, numbered globally, so
# ideas_done.txt is *generated* from the store (render_done_log) and a migration
# round-trips byte for byte. Without IDEAS_DIR the legacy ideas.txt queue is
# used unchanged. With it, ideas.txt becomes an inbox: lines that other tools
# (the dashboard, presets, auto-generation) append there are absorbed into the
# store on the next read.

IDEA_STATUSES = ("pending", "running", "done", "failed", "parked")
IDEA_FIELDS = ("id", "dir", "goal", "status", "attempts", "last_error",
               "created", "completed", "order")
_IDEA_ID_RE = re.compile(r"\[\s*id\s*=\s*([A-Za-z0-9._-]+)\s*\]")
_HISTORY_HEADER = "## History"
_DONE_LINE_RE = re.compile(r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}) \[(?P<status>[^\]]+)\] (?P<rest>.*)$")
_DONE_TAIL_RE = re.compile(r"^(?P<idea>.*) -> (?P<dir>\S+)(?: \([^)]*\))?$")

# Outcomes that say nothing about whether the idea itself works.
_NOT_AN_ATTEMPT = ("limit-requeued", "no-target", "invalid")


@dataclass
class Idea:
    id: str
    text: str
    dir: str = ""
    goal: str = ""
    status: str = "pending"
    attempts: int = 0
    last_error: str = ""
    created: str = ""
    completed: str = ""
    order: float = 0
    history: "list | None" = None      # [(seq, raw done-log line)]

    @property
    def path(self) -> Path:
        return IDEAS_DIR / f"{self.id}.md"

    def queue_line(self) -> str:
        """The idea as a queue line: text plus the metadata annotations the
        runner understands. [id=...] ties the line back to this file."""
        parts = [self.text]
        if self.dir:
            parts.append(f"[dir={_annot(self.dir)}]")
        if self.goal:
            parts.append(f"[goal={_annot(self.goal)}]")
        parts.append(f"[id={self.id}]")
        return " ".join(parts)


def _annot(value: str) -> str:
    """A value safe inside a [key=value] annotation (no brackets, one line)."""
    return " ".join(str(value).replace("[", "(").replace("]", ")").split())


def _one_line(value) -> str:
    return " ".join(str(value if value is not None else "").split())


def store_enabled() -> bool:
    return IDEAS_DIR.is_dir()


def format_idea(idea: Idea) -> str:
    lines = ["---"]
    for key in IDEA_FIELDS:
        value = getattr(idea, key)
        if key == "order" and float(value).is_integer():
            value = int(value)
        lines.append(f"{key}: {_one_line(value)}".rstrip())
    lines += ["---", idea.text, ""]
    if idea.history:
        lines.append(_HISTORY_HEADER)
        lines += [f"{seq:06d} {raw}" for seq, raw in idea.history]
    return "\n".join(lines) + "\n"


def parse_idea_file(text: str, fallback_id: str = "") -> "Idea | None":
    """Parse one ideas/*.md file; None when it has no frontmatter."""
    if not text.startswith("---\n"):
        return None
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        return None
    meta = {}
    for ln in head.splitlines():
        key, _, value = ln.partition(":")
        meta[key.strip()] = value.strip()
    body, _, hist = body.partition("\n" + _HISTORY_HEADER + "\n")
    history = []
    for ln in hist.splitlines():
        seq, _, raw = ln.partition(" ")
        if seq.isdigit():
            history.append((int(seq), raw))
    try:
        attempts = int(meta.get("attempts") or 0)
    except ValueError:
        attempts = 0
    try:
        order = float(meta.get("order") or 0)
    except ValueError:
        order = 0
    status = meta.get("status") or "pending"
    return Idea(id=meta.get("id") or fallback_id, text=body.strip(),
                dir=meta.get("dir", ""), goal=meta.get("goal", ""),
                status=status if status in IDEA_STATUSES else "parked",
                attempts=attempts, last_error=meta.get("last_error", ""),
                created=meta.get("created", ""), completed=meta.get("completed", ""),
                order=order, history=history)


def load_ideas() -> "list[Idea]":
    """Every idea in the store, in id order."""
    if not store_enabled():
        return []
    out = []
    for path in sorted(IDEAS_DIR.glob("*.md")):
        try:
            idea = parse_idea_file(path.read_text(), fallback_id=path.stem)
        except OSError:
            continue
        if idea is not None:
            out.append(idea)
    return out


def save_idea(idea: Idea) -> None:
    """Write one idea atomically (a crash mid-write never truncates a file)."""
    IDEAS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = idea.path.with_suffix(".md.tmp")
    tmp.write_text(format_idea(idea))
    tmp.replace(idea.path)


def get_idea(idea_id: str) -> "Idea | None":
    path = IDEAS_DIR / f"{idea_id}.md"
    if not path.is_file():
        matches = [p for p in IDEAS_DIR.glob(f"{idea_id}*.md")] if store_enabled() else []
        if len(matches) != 1:
            return None
        path = matches[0]
    try:
        return parse_idea_file(path.read_text(), fallback_id=path.stem)
    except OSError:
        return None


def _next_idea_number(ideas: "list[Idea]") -> int:
    nums = [int(i.id.split("-", 1)[0]) for i in ideas if i.id.split("-", 1)[0].isdigit()]
    return (max(nums) + 1) if nums else 1


def new_idea(text: str, dir: str = "", goal: str = "", *, ideas: "list | None" = None,
             status: str = "pending", created: str = "") -> Idea:
    """Build (not save) a new idea with the next free id, at the queue bottom.
    Inline [dir=] / [goal=] annotations in `text` fill missing fields."""
    ideas = load_ideas() if ideas is None else ideas
    # [timeout=...] stays in the text (the runner strips it per run); the
    # sandbox declaration moves into frontmatter.
    clean, raw_dir, raw_goal = parse_idea_target(text)
    num = _next_idea_number(ideas)
    orders = [i.order for i in ideas if i.status == "pending"]
    return Idea(id=f"{num:04d}-{slugify(parse_idea_runtime(clean)[0])}", text=clean,
                dir=dir or raw_dir or "", goal=goal or raw_goal or "",
                status=status, created=created or dt.datetime.now().isoformat(timespec="seconds"),
                order=(max(orders) + 1) if orders else num, history=[])


def idea_id_of(line: str) -> "str | None":
    m = _IDEA_ID_RE.search(line or "")
    return m.group(1) if m else None


def absorb_inbox() -> "list[Idea]":
    """Move idea lines appended to ideas.txt into the store (comments kept)."""
    if not store_enabled() or not IDEAS_FILE.exists():
        return []
    with _FILE_LOCK:
        lines = IDEAS_FILE.read_text().splitlines()
        keep, fresh = [], []
        for ln in lines:
            stripped = ln.strip()
            if stripped and not stripped.startswith("#"):
                fresh.append(stripped)
            else:
                keep.append(ln)
        if not fresh:
            return []
        ideas = load_ideas()
        added = []
        for line in fresh:
            existing = get_idea(idea_id_of(line)) if idea_id_of(line) else None
            if existing is not None:            # a store line pasted back: requeue it
                existing.status = "pending"
                save_idea(existing)
                continue
            idea = new_idea(line, ideas=ideas)
            save_idea(idea)
            ideas.append(idea)
            added.append(idea)
        IDEAS_FILE.write_text("\n".join(keep) + ("\n" if keep else ""))
        return added


def _pending_store_ideas() -> "list[Idea]":
    absorb_inbox()
    return sorted((i for i in load_ideas() if i.status == "pending"),
                  key=lambda i: (i.order, i.id))


def _find_for_line(line: str, ideas: "list[Idea] | None" = None) -> "Idea | None":
    """The store idea a queue line (or its cleaned text) refers to."""
    idea_id = idea_id_of(line)
    if idea_id:
        return get_idea(idea_id)
    ideas = load_ideas() if ideas is None else ideas
    text = parse_idea_target(parse_idea_runtime(line)[0])[0]
    rank = {"running": 0, "pending": 1, "failed": 2, "parked": 3, "done": 4}
    matches = sorted((i for i in ideas if parse_idea_runtime(i.text)[0] == text),
                     key=lambda i: rank.get(i.status, 9))
    return matches[0] if matches else None


def _store_requeue(line: str, top: bool) -> None:
    with _FILE_LOCK:
        ideas = load_ideas()
        idea = _find_for_line(line, ideas)
        if idea is None:
            idea = new_idea(line, ideas=ideas)
        orders = [i.order for i in ideas if i.status == "pending" and i.id != idea.id]
        idea.status = "pending"
        if orders:
            idea.order = (min(orders) - 1) if top else (max(orders) + 1)
        save_idea(idea)


def _store_pop(skip_backed_off: bool, now: "dt.datetime | None" = None) -> "str | None":
    now = now or dt.datetime.now(dt.timezone.utc)
    with _FILE_LOCK:
        for idea in _pending_store_ideas():
            line = idea.queue_line()
            if skip_backed_off and idea_in_backoff(line, now):
                continue
            idea.status = "running"
            save_idea(idea)
            return line
        return None


def render_done_log(ideas: "list[Idea] | None" = None) -> str:
    """ideas_done.txt, regenerated from the store's history lines."""
    ideas = load_ideas() if ideas is None else ideas
    entries = sorted((seq, raw) for i in ideas for seq, raw in (i.history or []))
    return "".join(raw + "\n" for _seq, raw in entries)


def _store_mark_done(idea_text: str, status: str, done_line: str, error: "str | None",
                     queue_line: "str | None") -> None:
    ideas = load_ideas()
    idea = _find_for_line(queue_line or idea_text, ideas)
    if idea is None:
        idea = new_idea(idea_text, ideas=ideas, status="running")
        ideas.append(idea)
    seq = max((s for i in ideas for s, _ in (i.history or [])), default=0) + 1
    idea.history = (idea.history or []) + [(seq, done_line)]
    now = dt.datetime.now().isoformat(timespec="seconds")
    if status == "ok":
        idea.status, idea.attempts, idea.last_error, idea.completed = "done", 0, "", now
    elif status == "no-target":
        idea.status, idea.last_error = "parked", error or "no target directory/goal declared"
    elif status == "limit-requeued":
        idea.status = "pending"
    else:
        if status not in _NOT_AN_ATTEMPT:
            idea.attempts += 1
        idea.last_error = error or status
        if "-requeued" not in status:
            idea.status, idea.completed = "failed", now
        # Improvement 4: an idea that keeps failing stops consuming quota.
        if AUTO_PARK_AFTER > 0 and idea.attempts >= AUTO_PARK_AFTER:
            idea.status = "parked"
            idea.last_error = f"auto-parked after {idea.attempts} failed attempts (last: {status})"
    save_idea(idea)
    for i, existing in enumerate(ideas):
        if existing.id == idea.id:
            ideas[i] = idea
    DONE_FILE.write_text(render_done_log(ideas))


def store_counts(ideas: "list[Idea] | None" = None) -> dict:
    ideas = load_ideas() if ideas is None else ideas
    counts = {s: 0 for s in IDEA_STATUSES}
    for i in ideas:
        counts[i.status] = counts.get(i.status, 0) + 1
    return counts


# ---------- ideas/ store commands: list | add | park | retry ----------

def cmd_list(argv: list) -> int:
    if not store_enabled():
        print(f"No ideas store at {IDEAS_DIR}. Run scripts/migrate_ideas.py first "
              f"(the legacy queue is ideas.txt).")
        return 1
    absorb_inbox()
    want = _pop_flag_value(argv, "--status")
    show_all = "--all" in argv
    ideas = load_ideas()
    if want:
        ideas = [i for i in ideas if i.status == want]
    elif not show_all:
        ideas = [i for i in ideas if i.status != "done"]
    ideas.sort(key=lambda i: (IDEA_STATUSES.index(i.status), i.order, i.id))
    counts = store_counts()
    print("  ".join(f"{s}: {counts[s]}" for s in IDEA_STATUSES))
    for i in ideas:
        target = i.dir or _c("no dir", "31")
        err = f"  ({i.last_error})" if i.last_error and i.status in ("failed", "parked") else ""
        print(f"  {i.status:<8} {i.id:<40.40} attempts={i.attempts}  {target}{err}")
        print(f"           {i.text[:100]}")
    if not want and not show_all and counts["done"]:
        print(_c(f"  ({counts['done']} done idea(s) hidden; --all to show)", "2"))
    return 0


def cmd_add(argv: list) -> int:
    dir_ = _pop_flag_value(argv, "--dir")
    goal = _pop_flag_value(argv, "--goal")
    text = " ".join(a for a in argv).strip()
    if not text:
        print('usage: add "idea text" --dir /path/to/project --goal "one-line goal"')
        return 2
    if not store_enabled():
        print(f"No ideas store at {IDEAS_DIR}. Run scripts/migrate_ideas.py first.")
        return 1
    with _FILE_LOCK:
        idea = new_idea(text, dir=dir_ or "", goal=goal or "")
        path, error = resolve_target_dir(idea.dir)
        if path is not None:
            idea.dir = str(path)
        if error or not idea.goal:
            print(f"Refusing to queue: {error or 'no goal declared (--goal)'}.")
            return 1
        save_idea(idea)
    print(f"Queued {idea.id}")
    return 0


def cmd_park(argv: list) -> int:
    reason = _pop_flag_value(argv, "--reason") or "parked by hand"
    if not argv:
        print("usage: park IDEA_ID [--reason TEXT]")
        return 2
    idea = get_idea(argv[0]) if store_enabled() else None
    if idea is None:
        print(f"No idea {argv[0]!r} in {IDEAS_DIR}")
        return 1
    idea.status, idea.last_error = "parked", reason
    save_idea(idea)
    print(f"Parked {idea.id}")
    return 0


def cmd_retry(argv: list) -> int:
    dir_ = _pop_flag_value(argv, "--dir")
    goal = _pop_flag_value(argv, "--goal")
    if not argv:
        print("usage: retry IDEA_ID [--dir PATH] [--goal TEXT]")
        return 2
    idea = get_idea(argv[0]) if store_enabled() else None
    if idea is None:
        print(f"No idea {argv[0]!r} in {IDEAS_DIR}")
        return 1
    if dir_ is not None:
        path, error = resolve_target_dir(dir_)
        if error:
            print(f"Refusing: {error}")
            return 1
        idea.dir = str(path)
    if goal is not None:
        idea.goal = goal
    with _FILE_LOCK:
        pending = [i.order for i in load_ideas() if i.status == "pending" and i.id != idea.id]
        idea.status, idea.attempts, idea.last_error = "pending", 0, ""
        idea.order = (max(pending) + 1) if pending else idea.order
        clear_retry(idea.queue_line())
        save_idea(idea)
    note = "" if idea.dir and idea.goal else "  (still needs --dir and --goal before it can run)"
    print(f"Requeued {idea.id}{note}")
    return 0


# ---------- input validation framework ----------
# A small, extensible set of pre-flight checks run against an idea string before
# it is executed. Each validator is a pure function taking the idea text and
# returning an error message (str) when the check fails, or None when it passes;
# validators are registered with a severity. "error" blocks the run (the idea is
# recorded "invalid" and dropped, never retried); "warning" is logged but the
# run still proceeds. Add a new rule by writing a `_v_*` function and listing it
# in _IDEA_VALIDATORS — nothing else needs to change.

# A run never actually happens for a rejected idea, so there is no run directory.
# The done-log / notifier only ever read run_dir.name, so a sentinel path keeps
# those code paths unchanged.
_VALIDATION_RUNDIR = BASE_DIR / "(rejected)"
_NO_TARGET_RUNDIR = BASE_DIR / "(refused)"  # placeholder run dir for a refused idea


@dataclass
class ValidationResult:
    """Outcome of validating one idea: any blocking errors and non-blocking
    warnings, each already prefixed with the rule name that produced it."""
    idea: str
    errors: list[str]
    warnings: list[str]

    @property
    def ok(self) -> bool:
        return not self.errors

    def __bool__(self) -> bool:
        return self.ok


def _v_nonempty(idea: str) -> "str | None":
    return "empty or whitespace-only" if not idea.strip() else None


def _v_min_length(idea: str) -> "str | None":
    n = len(idea.strip())
    if 0 < n < IDEA_MIN_LENGTH:
        return f"too short ({n} chars < IDEA_MIN_LENGTH={IDEA_MIN_LENGTH})"
    return None


def _v_max_length(idea: str) -> "str | None":
    n = len(idea)
    if n > IDEA_MAX_LENGTH:
        return f"too long ({n} chars > IDEA_MAX_LENGTH={IDEA_MAX_LENGTH})"
    return None


def _v_control_chars(idea: str) -> "str | None":
    # Queue entries are single stripped lines; any control char (besides a tab)
    # is almost certainly a copy-paste artifact or an encoding mishap.
    bad = sorted({c for c in idea if ord(c) < 32 and c != "\t"} |
                 {c for c in idea if ord(c) == 0x7F})
    if bad:
        shown = ", ".join(f"0x{ord(c):02x}" for c in bad)
        return f"contains control/non-printable characters ({shown})"
    return None


def _v_has_letters(idea: str) -> "str | None":
    return None if any(c.isalpha() for c in idea) else "no alphabetic characters"


def _v_placeholder(idea: str) -> "str | None":
    # An unfilled template marker means the idea text is incomplete and would
    # send a literal "<thing>"/"{{thing}}" to the model.
    if re.search(r"<[A-Za-z][A-Za-z0-9 _/.-]{0,60}>", idea):
        return "contains an unfilled <placeholder>"
    if re.search(r"\{\{.*?\}\}", idea):
        return "contains an unfilled {{placeholder}}"
    return None


def _v_todo_marker(idea: str) -> "str | None":
    # A bare TODO/FIXME/TBD/XXX is a hint the entry is a note, not a real idea —
    # but plenty of legitimate ideas mention them, so only warn.
    m = re.search(r"\b(TODO|FIXME|TBD|XXX)\b", idea)
    return f"mentions a '{m.group(1)}' marker" if m else None


def _v_timeout_annotation(idea: str) -> "str | None":
    # The per-idea max-runtime annotation must parse to a positive duration. A
    # token that looks like one but doesn't (e.g. [timeout=5x], [timeout=]) would
    # be silently stripped and ignored, so warn rather than let the cap vanish.
    loose = re.search(r"\[\s*(?:timeout|max(?:time)?)\s*=([^\]]*)\]", idea, re.IGNORECASE)
    if loose and not _IDEA_TIMEOUT_RE.search(idea):
        return (f"malformed timeout annotation '{loose.group(0).strip()}'; "
                f"expected [timeout=SECONDS] (bare seconds or a 30s/5m/1h suffix)")
    return None


# (name, severity, fn). Order here is the order issues are reported.
_IDEA_VALIDATORS = [
    ("nonempty", "error", _v_nonempty),
    ("min_length", "error", _v_min_length),
    ("max_length", "error", _v_max_length),
    ("control_chars", "error", _v_control_chars),
    ("has_letters", "error", _v_has_letters),
    ("placeholder", "error", _v_placeholder),
    ("todo_marker", "warning", _v_todo_marker),
    ("timeout", "warning", _v_timeout_annotation),
]


def validate_idea(idea: str) -> ValidationResult:
    """Run every registered validator against `idea`, collecting blocking errors
    and non-blocking warnings. A validator that itself raises is downgraded to a
    warning so a bug in a check can never wedge the queue."""
    errors: list[str] = []
    warnings: list[str] = []
    # Content checks run against the text the model will actually see (annotation
    # stripped); the `timeout` check inspects the raw line to catch a malformed
    # annotation before it's discarded.
    clean, _ = parse_idea_runtime(idea)
    for name, severity, fn in _IDEA_VALIDATORS:
        try:
            msg = fn(idea if name == "timeout" else clean)
        except Exception as e:  # a broken check must not block real ideas
            warnings.append(f"{name}: validator crashed ({e})")
            continue
        if msg:
            (errors if severity == "error" else warnings).append(f"{name}: {msg}")
    return ValidationResult(idea, errors, warnings)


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


# ---------- smart idea prioritization ----------

IMPACT_KEYWORDS = {
    "new capability": 3,
    "integration": 2,
    "ux": 1,
    "robustness": 2,
    "performance": 2,
    "polish": 1,
    "dev ergo": 1,
    "docs": 1,
    "new tutorial": 2,
}

EFFORT_KEYWORDS = {
    "web ui": 3,
    "dashboard": 3,
    "new tutorial": 3,
    "new capability": 2,
    "integration": 2,
    "dev ergo": 1,
    "polish": 1,
    "docs": 1,
    "ux": 1,
}


def score_idea(idea: str, recent: set[str]) -> float:
    """Score an idea by estimated impact/effort. Higher is better (more impact, less effort)."""
    text = idea.lower()
    impact = sum(score for kw, score in IMPACT_KEYWORDS.items() if kw in text)
    effort = sum(score for kw, score in EFFORT_KEYWORDS.items() if kw in text)
    # Reward impact; penalize effort.
    score = impact * 2 - effort * 1.5
    # Slightly penalize projects that have been processed recently to spread work.
    for project in re.findall(r"for the (\S+) project", text):
        if project in recent:
            score -= 1
    return score


def prioritize_ideas() -> list[str]:
    """Re-order pending ideas by impact/effort heuristic, keeping comments at the top."""
    if not IDEAS_FILE.exists():
        return []

    # Recent projects from the last few done lines to avoid clustering.
    recent: set[str] = set()
    if DONE_FILE.exists():
        done_lines = [ln.strip() for ln in DONE_FILE.read_text().splitlines() if ln.strip()]
        for ln in done_lines[-20:]:
            m = re.search(r"For the (\S+) project", ln)
            if m:
                recent.add(m.group(1).lower())

    lines = IDEAS_FILE.read_text().splitlines()
    header = []
    body = []
    for ln in lines:
        if not ln.strip() or ln.strip().startswith("#"):
            header.append(ln)
        else:
            body.append(ln)
    body.sort(key=lambda ln: score_idea(ln.lower(), recent), reverse=True)
    return header + body


def cmd_prioritize() -> None:
    ordered = prioritize_ideas()
    if not ordered:
        print("No ideas to prioritize.")
        return
    IDEAS_FILE.write_text("\n".join(ordered) + ("\n" if ordered else ""))
    print("Reordered ideas by estimated impact/effort:")
    for i, ln in enumerate([l for l in ordered if l.strip() and not l.strip().startswith("#")][:5], 1):
        print(f"  {i}. {ln}")
    print("  ...")


# ---------- saved run presets ----------
#
# A preset is a named snapshot of a set of ideas — a "favorite combination"
# the user can re-load into the queue later without rebuilding it by hand.
# Presets are stored in PRESETS_FILE as {name: {"created": iso, "ideas": [...]}}
# and shared with the same _FILE_LOCK as the rest of the queue state.


def _load_presets() -> dict:
    if not PRESETS_FILE.exists():
        return {}
    try:
        data = json.loads(PRESETS_FILE.read_text())
    except (ValueError, OSError):
        return {}
    # Tolerate hand-edits/corruption: a non-object payload would break callers.
    return data if isinstance(data, dict) else {}


def _save_presets(presets: dict) -> None:
    PRESETS_FILE.write_text(json.dumps(presets, indent=2) + "\n")


def save_preset(name: str, ideas: list[str]) -> int:
    """Store `ideas` under `name`, overwriting any existing preset. Returns the count saved."""
    with _FILE_LOCK:
        presets = _load_presets()
        presets[name] = {
            "created": dt.datetime.now().isoformat(timespec="seconds"),
            "ideas": ideas,
        }
        _save_presets(presets)
        return len(ideas)


def delete_preset(name: str) -> bool:
    """Remove a preset. Returns True if it existed."""
    with _FILE_LOCK:
        presets = _load_presets()
        if name not in presets:
            return False
        del presets[name]
        _save_presets(presets)
        return True


def load_preset(name: str, replace: bool = False) -> list[str] | None:
    """Push a preset's ideas onto the queue. Returns the ideas added, or None if no such preset.

    By default the preset's ideas are appended below the current queue; with
    `replace=True` the pending queue is cleared first (comments are preserved).
    """
    with _FILE_LOCK:
        presets = _load_presets()
        entry = presets.get(name)
        if entry is None:
            return None
        ideas = [i for i in entry.get("ideas", []) if i.strip()]

        if replace:
            # Keep leading comments/blank lines, drop existing pending ideas.
            existing_lines = IDEAS_FILE.read_text().splitlines() if IDEAS_FILE.exists() else []
            kept = [ln for ln in existing_lines
                    if not ln.strip() or ln.strip().startswith("#")]
            body = "\n".join(kept)
            if body and not body.endswith("\n"):
                body += "\n"
        else:
            body = IDEAS_FILE.read_text() if IDEAS_FILE.exists() else ""
            if body and not body.endswith("\n"):
                body += "\n"

        IDEAS_FILE.write_text(body + "".join(idea + "\n" for idea in ideas))
        return ideas


_PRESETS_USAGE = (
    "Usage: presets <list | save NAME | show NAME | load NAME [--replace] | delete NAME>"
)


def cmd_presets() -> None:
    """Manage saved queue presets (favorite combinations of ideas)."""
    args = sys.argv[2:]
    sub = args[0] if args else "list"

    if sub == "list":
        presets = _load_presets()
        if not presets:
            print("No saved presets. Create one with: presets save <name>")
            return
        print(f"Saved presets ({len(presets)}):")
        for name in sorted(presets):
            entry = presets[name]
            count = len(entry.get("ideas", []))
            created = entry.get("created", "?")
            print(f"  {name:<24} {count:>3} idea(s)   saved {created}")
        return

    if sub in ("save", "show", "load", "delete") and len(args) < 2:
        print(f"{sub}: a preset name is required.\n{_PRESETS_USAGE}")
        sys.exit(2)

    if sub == "save":
        name = args[1]
        ideas = pending_ideas()
        if not ideas:
            print("Queue is empty — nothing to save.")
            sys.exit(1)
        count = save_preset(name, ideas)
        print(f"Saved preset '{name}' with {count} idea(s) from the current queue.")
        return

    if sub == "show":
        name = args[1]
        entry = _load_presets().get(name)
        if entry is None:
            print(f"No preset named '{name}'.")
            sys.exit(1)
        ideas = entry.get("ideas", [])
        print(f"Preset '{name}' — {len(ideas)} idea(s), saved {entry.get('created', '?')}:")
        for i, idea in enumerate(ideas, 1):
            print(f"  {i}. {idea}")
        return

    if sub == "load":
        name = args[1]
        replace = "--replace" in args[2:]
        added = load_preset(name, replace=replace)
        if added is None:
            print(f"No preset named '{name}'.")
            sys.exit(1)
        verb = "Replaced queue with" if replace else "Appended"
        print(f"{verb} {len(added)} idea(s) from preset '{name}'.")
        return

    if sub == "delete":
        name = args[1]
        if delete_preset(name):
            print(f"Deleted preset '{name}'.")
        else:
            print(f"No preset named '{name}'.")
            sys.exit(1)
        return

    print(f"Unknown presets subcommand: {sub}\n{_PRESETS_USAGE}")
    sys.exit(2)


# ---------- idea auto-generation ----------

AUTO_GENERATION_MIN = 3


def generate_ideas_llm(projects: list[str], history: list[str], count: int = 5) -> list[str]:
    """Ask an LLM for new ideas when the queue runs low. Falls back to suggestions if no key."""
    try:
        import anthropic
    except ImportError:
        return []
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return []

    client = anthropic.Anthropic(api_key=key)
    prompt = f"""\
You are maintaining a backlog of small-to-medium improvement ideas for a collection of side projects.

Active projects:
{chr(10).join(f"- {p}" for p in projects)}

Recently completed ideas (avoid duplicating these):
{chr(10).join(f"- {h[:200]}" for h in history[-30:])}

Suggest {count} new ideas. Format each exactly as:
For the <project> project: [<tag>] < concise title > — < one-sentence description >

Use one of these tags: [New capability], [UX], [Polish], [Dev ergo], [Robustness], [Performance], [Integration], [Docs].
Only suggest projects from the list above. Keep each idea a single line."""
    try:
        resp = client.messages.create(
            model="claude-3-5-sonnet-20241022",
            max_tokens=1200,
            messages=[{"role": "user", "content": prompt}],
        )
        text = next((b.text for b in resp.content if b.type == "text"), "")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("For the ")]
        return lines[:count]
    except Exception as e:
        log(f"LLM idea generation failed: {e}")
        return []


def auto_generate_ideas() -> list[str]:
    """When the queue is low, generate new ideas via LLM or unused suggestions.

    Returns the ideas that were appended (may be empty).
    """
    pending = pending_ideas()
    if len(pending) >= AUTO_GENERATION_MIN:
        return []

    exclude = completed_ideas() | set(pending)
    suggestions = [s for s in parse_suggestions() if s not in exclude]
    generated = []

    if len(suggestions) < AUTO_GENERATION_MIN:
        # LLM fallback
        projects = sorted({re.search(r"For the (\S+) project", s).group(1)
                           for s in (suggestions + list(completed_ideas())) if re.search(r"For the (\S+) project", s)})
        done = []
        if DONE_FILE.exists():
            done = [ln.strip() for ln in DONE_FILE.read_text().splitlines() if ln.strip()]
        llm_ideas = generate_ideas_llm(projects, done, count=AUTO_GENERATION_MIN)
        for idea in llm_ideas:
            if idea not in exclude:
                generated.append(idea)
                exclude.add(idea)
    else:
        # Use unused suggestions as a cheaper, deterministic source.
        for idea in suggestions[:AUTO_GENERATION_MIN]:
            if idea not in exclude:
                generated.append(idea)
                exclude.add(idea)

    if generated:
        existing = IDEAS_FILE.read_text() if IDEAS_FILE.exists() else ""
        if existing and not existing.endswith("\n"):
            existing += "\n"
        IDEAS_FILE.write_text(existing + "\n".join(generated) + "\n")
        log(f"Auto-generated {len(generated)} idea(s): {generated[0][:80]}...")
    return generated


def cmd_generate() -> None:
    generated = auto_generate_ideas()
    if generated:
        print("Generated ideas:")
        for idea in generated:
            print(f"  - {idea}")
    else:
        print("Queue has enough ideas; no generation needed.")


def completed_ideas() -> set[str]:
    """Idea texts already finished (ok or gave up) per ideas_done.txt — never re-suggest these.

    Note: 'limit-requeued' is intentionally excluded; those never actually ran.
    """
    if not DONE_FILE.exists():
        return set()
    done = set()
    for ln in DONE_FILE.read_text().splitlines():
        if "[ok]" in ln or "[timeout-gaveup]" in ln:
            m = re.search(r"\]\s+(.+)\s+->\s", ln)  # greedy: idea is everything before the last ' -> '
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


def mark_done(idea: str, status: str, run_dir: Path, error: "str | None" = None,
              queue_line: "str | None" = None) -> None:
    """Record an outcome. With the ideas/ store this also moves the idea to its
    new state and regenerates ideas_done.txt; otherwise it appends to the log.
    `queue_line` is the raw queue line (it carries the store id)."""
    with _FILE_LOCK:
        if store_enabled():
            idea = parse_idea_target(idea)[0]  # the store keeps metadata in frontmatter
        line = f"{dt.datetime.now():%Y-%m-%d %H:%M} [{status}] {idea} -> {run_dir.name}"
        if store_enabled():
            _store_mark_done(idea, status, line, error, queue_line)
            return
        with DONE_FILE.open("a") as f:
            f.write(line + "\n")


# ---------- run records: what the spent quota produced ----------
#
# One JSON line per finished run in RUN_RECORDS_FILE: idea id, provider, status,
# duration, tokens, the diff the run left in its target repo, and a one-line
# summary taken from the run's own output. Token counts are not in `claude -p`
# text output, so process_provider attributes the active block's totalTokens
# delta across the runs of a batch afterwards, as a {"patch": ...} line.
# `report` reads these back to answer "was the quota worth spending".

_RUN_RECORD_LOCK = threading.Lock()
_SESSION_RUNS: list = []   # run ids recorded by this process, in order
_SHORTSTAT_RE = re.compile(r"(\d+) files? changed(?:, (\d+) insertions?\(\+\))?(?:, (\d+) deletions?\(-\))?")
_OK_STATUSES = ("ok",)
_NEVER_LAUNCHED = ("no-target", "invalid", "limit-requeued")


def _in_git_repo(path: "Path | None") -> bool:
    if not path:
        return False
    path = Path(path)
    return any((p / ".git").exists() for p in (path, *path.parents))


def _git(args: list, cwd) -> "str | None":
    try:
        out = subprocess.run(["git", "-C", str(cwd), *args],
                             capture_output=True, text=True, timeout=30)
    except (subprocess.SubprocessError, OSError):
        return None
    return out.stdout if out.returncode == 0 else None


def _git_snapshot(target_dir) -> "str | None":
    """HEAD of the target repo before a run, or None when it is not a repo."""
    if not _in_git_repo(target_dir):
        return None
    head = _git(["rev-parse", "HEAD"], target_dir)
    return head.strip() if head else None


def _git_diff_stat(target_dir, before: "str | None") -> dict:
    """Files/lines the run changed in its target repo: everything since the
    pre-run HEAD (committed or not) plus new untracked files."""
    stat = {"files_changed": None, "insertions": None, "deletions": None, "untracked": None}
    if not before or not _in_git_repo(target_dir):
        return stat
    short = _git(["diff", "--shortstat", before], target_dir)
    if short is None:
        return stat
    m = _SHORTSTAT_RE.search(short)
    stat["files_changed"] = int(m.group(1)) if m else 0
    stat["insertions"] = int(m.group(2) or 0) if m else 0
    stat["deletions"] = int(m.group(3) or 0) if m else 0
    untracked = _git(["ls-files", "--others", "--exclude-standard"], target_dir)
    stat["untracked"] = len([ln for ln in (untracked or "").splitlines() if ln.strip()])
    return stat


def summarize_output(output: str, limit: int = 200) -> str:
    """A one-line summary from a run's own output: its last meaningful line."""
    for ln in reversed((output or "").splitlines()):
        text = ln.strip().strip("#*->`|").strip()
        if len(text) >= 8:
            return text[:limit]
    return ""


def record_run(queue_line: str, provider_name: str, status: str, run_dir: Path,
               duration_s: float, target: "dict | None", output: str,
               git_before: "str | None") -> dict:
    """Append one run record (never raises: bookkeeping must not fail a run)."""
    target = target or {}
    idea_id = idea_id_of(queue_line) or slugify(parse_idea_target(parse_idea_runtime(queue_line)[0])[0])
    rec = {
        "run": run_dir.name,
        "idea_id": idea_id,
        "idea": target.get("idea") or parse_idea_target(parse_idea_runtime(queue_line)[0])[0],
        "provider": provider_name,
        "status": status,
        "ok": status in _OK_STATUSES,
        "finished_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "duration_s": round(duration_s, 1),
        "tokens": None,
        "dir": str(target["dir"]) if target.get("dir") else None,
        **_git_diff_stat(target.get("dir"), git_before),
        "summary": summarize_output(output),
    }
    try:
        with _RUN_RECORD_LOCK:
            with RUN_RECORDS_FILE.open("a") as f:
                f.write(json.dumps(rec) + "\n")
            _SESSION_RUNS.append(rec["run"])
    except OSError as e:
        log(f"Could not write run record: {e}")
    return rec


def attribute_tokens(run_ids: list, tokens_delta) -> None:
    """Split a block's token growth evenly over the runs that caused it."""
    if not run_ids or not isinstance(tokens_delta, (int, float)) or tokens_delta < 0:
        return
    share = tokens_delta / len(run_ids)
    try:
        with _RUN_RECORD_LOCK, RUN_RECORDS_FILE.open("a") as f:
            for run in run_ids:
                f.write(json.dumps({"patch": run, "tokens": round(share),
                                    "tokens_basis": f"block delta / {len(run_ids)} run(s)"}) + "\n")
    except OSError:
        pass


def load_run_records() -> list:
    """All run records with their patches applied, oldest first."""
    try:
        lines = RUN_RECORDS_FILE.read_text().splitlines()
    except OSError:
        return []
    by_run, order = {}, []
    for ln in lines:
        try:
            item = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        if "patch" in item:
            if item["patch"] in by_run:
                by_run[item["patch"]].update({k: v for k, v in item.items() if k != "patch"})
            continue
        if "run" in item:
            by_run[item["run"]] = item
            order.append(item["run"])
    return [by_run[r] for r in dict.fromkeys(order)]


def parse_period(spec: str) -> dt.timedelta:
    """'30d', '12h', '2w' -> timedelta. Raises ValueError on anything else."""
    m = re.fullmatch(r"\s*(\d+)\s*([hdw])\s*", spec or "")
    if not m:
        raise ValueError(f"bad period {spec!r} (use e.g. 30d, 12h, 2w)")
    n = int(m.group(1))
    return {"h": dt.timedelta(hours=n), "d": dt.timedelta(days=n), "w": dt.timedelta(weeks=n)}[m.group(2)]


def build_report(period: dt.timedelta, now: "dt.datetime | None" = None) -> dict:
    """Aggregate run records inside `period` into the numbers `report` prints."""
    now = now or dt.datetime.now(dt.timezone.utc)
    since = now - period
    runs, source = [], "records"
    for rec in load_run_records():
        at = _parse_iso(rec.get("finished_at"))
        if at is not None and at >= since and rec.get("status") not in _NEVER_LAUNCHED:
            runs.append(rec)
    if not runs:
        # Before run records existed only the done log was kept: it answers
        # attempts and success, not diff volume or tokens.
        source = "done-log"
        try:
            done_lines = DONE_FILE.read_text().splitlines()
        except OSError:
            done_lines = []
        for raw in done_lines:
            m = _DONE_LINE_RE.match(raw.strip())
            if not m:
                continue
            try:
                at = dt.datetime.strptime(m["ts"], "%Y-%m-%d %H:%M").astimezone(dt.timezone.utc)
            except ValueError:
                continue
            tail = _DONE_TAIL_RE.match(m["rest"])
            text = (tail["idea"] if tail else m["rest"]).strip()
            status = m["status"]
            if at >= since and status not in _NEVER_LAUNCHED:
                runs.append({"idea_id": text[:60], "idea": text,
                             "status": status, "ok": status in _OK_STATUSES})
    per_idea: dict = {}
    for rec in runs:
        agg = per_idea.setdefault(rec.get("idea_id"), {
            "idea_id": rec.get("idea_id"), "idea": rec.get("idea"),
            "runs": 0, "ok": 0, "failed": 0, "files_changed": 0, "last_status": None})
        agg["runs"] += 1
        agg["ok" if rec.get("ok") else "failed"] += 1
        agg["files_changed"] += rec.get("files_changed") or 0
        agg["last_status"] = rec.get("status")

    def total(key):
        vals = [r.get(key) for r in runs if isinstance(r.get(key), (int, float))]
        return sum(vals) if vals else None

    ok = sum(1 for r in runs if r.get("ok"))
    productive = sum(1 for r in runs if r.get("ok") and ((r.get("files_changed") or 0)
                                                         + (r.get("untracked") or 0)) > 0)
    failing = sorted((a for a in per_idea.values() if a["failed"] >= 2 and a["ok"] == 0),
                     key=lambda a: -a["failed"])
    return {
        "since": since.isoformat(timespec="seconds"),
        "source": source,
        "runs": len(runs),
        "ideas_attempted": len(per_idea),
        "ok": ok,
        "success_rate": (ok / len(runs)) if runs else None,
        "productive_runs": productive,
        "duration_s": total("duration_s"),
        "tokens": total("tokens"),
        "files_changed": total("files_changed"),
        "insertions": total("insertions"),
        "deletions": total("deletions"),
        "untracked": total("untracked"),
        "consistently_failing": failing,
        "top_ideas": sorted((a for a in per_idea.values() if a["files_changed"]),
                            key=lambda a: -a["files_changed"])[:5],
        "parked": [{"id": i.id, "reason": i.last_error} for i in load_ideas() if i.status == "parked"],
    }


def cmd_report(argv: list) -> int:
    spec = _pop_flag_value(argv, "--last") or "30d"
    try:
        period = parse_period(spec)
    except ValueError as e:
        print(e)
        return 2
    rep = build_report(period)
    if "--json" in argv:
        print(json.dumps(rep, indent=2, default=str))
        return 0
    print(_c(f"last_second_usage — what the last {spec} of spare quota produced", "1"))
    if not rep["runs"]:
        print(f"  No runs since {rep['since']}.")
        return 0
    if rep["source"] == "done-log":
        print(_c(f"  (No run records in this period; counts come from {DONE_FILE.name}, "
                 f"which has no diff or token data.)", "33"))
    fmt = lambda v, suffix="": "unknown" if v is None else f"{v:,.0f}{suffix}"
    print(f"  Runs launched    : {rep['runs']} across {rep['ideas_attempted']} idea(s)")
    print(f"  Success rate     : {rep['success_rate'] * 100:.0f}% ({rep['ok']} ok)")
    if rep["source"] == "records":
        print(f"  Productive runs  : {rep['productive_runs']} ok run(s) left a diff in their target repo")
        print(f"  Diff volume      : {fmt(rep['files_changed'])} file(s), +{fmt(rep['insertions'])} "
              f"-{fmt(rep['deletions'])}, {fmt(rep['untracked'])} new untracked")
        minutes = None if rep["duration_s"] is None else rep["duration_s"] / 60
        print(f"  Time / tokens    : {fmt(minutes, ' min')}, {fmt(rep['tokens'])} tokens")
    if rep["top_ideas"]:
        print("  Most output      :")
        for a in rep["top_ideas"]:
            print(f"    {a['files_changed']:>4} files  {a['idea_id']}")
    if rep["consistently_failing"]:
        print(_c("  Consistently failing (0 successes, 2+ failures):", "31"))
        for a in rep["consistently_failing"]:
            print(f"    {a['failed']}x {a['idea_id']}  last: {a['last_status']}")
    if rep["parked"]:
        print(f"  Parked ideas     : {len(rep['parked'])} (see `list --status parked`)")
    return 0


def _should_notify(status: str) -> bool:
    """Whether a run with this status matches WEBHOOK_NOTIFY_ON (prefix match)."""
    spec = WEBHOOK_NOTIFY_ON.lower()
    if not spec or spec == "all":
        return True
    return any(status.lower().startswith(w.strip()) for w in spec.split(",") if w.strip())


def build_notification(provider_name: str, idea: str, status: str,
                       run_dir: Path, url: str) -> "tuple[bytes, dict]":
    """Build the POST body + headers for one finished run.

    A generic webhook receives the full structured payload; a Slack incoming
    webhook (URL contains "hooks.slack.com") receives a Slack-shaped
    {"text": ...} summary so the message renders in a channel.
    """
    succeeded = status == "ok"
    payload = {
        "event": "run_complete",
        "project": BASE_DIR.name,
        "provider": provider_name,
        "idea": idea,
        "status": status,
        "ok": succeeded,
        "run_dir": run_dir.name,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    if "hooks.slack.com" in url:
        icon = ":white_check_mark:" if succeeded else ":warning:"
        text = (f"{icon} *last_second_usage* run finished — `{status}`\n"
                f"*Provider:* {provider_name}   *Run:* `{run_dir.name}`\n"
                f"*Idea:* {idea}")
        body = json.dumps({"text": text}).encode()
    elif "discord.com/api/webhooks" in url or "discordapp.com/api/webhooks" in url:
        icon = "✅" if succeeded else "⚠️"
        text = (f"{icon} **last_second_usage** run finished — `{status}`\n"
                f"**Provider:** {provider_name}   **Run:** `{run_dir.name}`\n"
                f"**Idea:** {idea}")
        # Discord caps message content at 2000 chars.
        body = json.dumps({"content": text[:2000]}).encode()
    else:
        body = json.dumps(payload).encode()
    return body, {"Content-Type": "application/json"}


def notify_run_complete(provider_name: str, idea: str, status: str, run_dir: Path) -> bool:
    """POST a run-completion notification if a webhook is configured and the
    status matches WEBHOOK_NOTIFY_ON. Best-effort: never raises, returns whether
    a notification was actually sent."""
    if not WEBHOOK_URL or not _should_notify(status):
        return False
    try:
        body, headers = build_notification(provider_name, idea, status, run_dir, WEBHOOK_URL)
        req = urllib.request.Request(WEBHOOK_URL, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=WEBHOOK_TIMEOUT) as resp:
            log(f"[{provider_name}] Notified webhook ({resp.status}) for status {status}.")
        return True
    except Exception as e:
        log(f"[{provider_name}] Webhook notification failed: {e}")
        return False


# ---------- Datadog metrics export ----------

def _dd_tags(extra: "list | None" = None) -> list:
    """Tags applied to every metric: project + any DATADOG_TAGS + call-site tags."""
    tags = [f"project:{BASE_DIR.name}"] + list(DATADOG_TAGS)
    if extra:
        tags += [t for t in extra if t]
    return tags


def _dd_point(metric: str, value: float, kind: str = "gauge",
              tags: "list | None" = None, ts: "int | None" = None) -> dict:
    """Build one Datadog v1 `series` entry. `metric` is auto-prefixed."""
    return {
        "metric": f"{DATADOG_METRIC_PREFIX}.{metric}",
        "points": [[ts if ts is not None else int(time.time()), value]],
        "type": kind,
        "tags": _dd_tags(tags),
    }


def dd_submit(series: list) -> bool:
    """POST a batch of metric series to Datadog. Best-effort: never raises;
    returns whether the submission was accepted (2xx). No-op (False) unless a
    DATADOG_API_KEY is configured."""
    if not DATADOG_API_KEY or not series:
        return False
    url = f"https://api.{DATADOG_SITE}/api/v1/series"
    body = json.dumps({"series": series}).encode()
    headers = {"Content-Type": "application/json", "DD-API-KEY": DATADOG_API_KEY}
    try:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=DATADOG_TIMEOUT) as resp:
            ok = 200 <= resp.status < 300
            log(f"Datadog: submitted {len(series)} metric(s) ({resp.status}).")
            return ok
    except Exception as e:
        log(f"Datadog metric submission failed: {e}")
        return False


def dd_emit_run(provider_name: str, status: str) -> bool:
    """Emit a per-run count metric when a run finishes. Status is normalized to a
    coarse bucket tag (ok/timeout/limit/error) to keep tag cardinality bounded."""
    if not DATADOG_API_KEY:
        return False
    low = status.lower()
    if low == "ok":
        bucket = "ok"
    elif low.startswith("timeout"):
        bucket = "timeout"
    elif low.startswith("limit"):
        bucket = "limit"
    else:
        bucket = "error"
    tags = [f"provider:{provider_name}", f"status:{bucket}", f"ok:{str(bucket == 'ok').lower()}"]
    return dd_submit([_dd_point("run.completed", 1, "count", tags)])


def dd_emit_window(provider_name: str, minutes_left: "float | None",
                   percent: "float | None", active_tokens: "float | None",
                   pending: "int | None" = None) -> bool:
    """Emit gauge metrics describing the live window: token usage, percent of the
    estimated allotment, minutes left, and ideas pending. Skips any value that is
    unavailable (None) so a partial window still reports what it can."""
    if not DATADOG_API_KEY:
        return False
    tags = [f"provider:{provider_name}"]
    series = []
    if isinstance(active_tokens, (int, float)) and not isinstance(active_tokens, bool):
        series.append(_dd_point("tokens.used", float(active_tokens), "gauge", tags))
    if isinstance(percent, (int, float)) and not isinstance(percent, bool):
        series.append(_dd_point("usage.percent", float(percent), "gauge", tags))
    if isinstance(minutes_left, (int, float)) and not isinstance(minutes_left, bool):
        series.append(_dd_point("minutes_left", float(minutes_left), "gauge", tags))
    if isinstance(pending, int):
        series.append(_dd_point("ideas.pending", float(pending), "gauge", tags))
    return dd_submit(series)


def _is_wsl() -> bool:
    """Return True when running inside WSL (Windows Subsystem for Linux)."""
    try:
        return "microsoft" in Path("/proc/sys/kernel/osrelease").read_text().lower()
    except OSError:
        return False


def notify_desktop(summary: str, body: str = "") -> None:
    """Fire a desktop toast notification. Best-effort: failures are logged silently.

    Discovery order: notify-send (Linux), PowerShell WinRT toast (WSL/Windows),
    osascript (macOS). Set DESKTOP_NOTIFY=0 to disable entirely.
    """
    if not DESKTOP_NOTIFY:
        return
    # Sanitize for safe shell embedding (single-quotes in the summary/body).
    safe_s = summary.replace('"', "'").replace("\n", " ")[:80]
    safe_b = body.replace('"', "'").replace("\n", " ")[:160]
    try:
        if shutil.which("notify-send"):
            subprocess.run(
                ["notify-send", "--app-name=last_second_usage",
                 "--expire-time=8000", safe_s, safe_b],
                capture_output=True, timeout=5,
            )
        elif _is_wsl() and shutil.which("powershell.exe"):
            # WSL2 -> Windows toast via WinRT. No external modules needed.
            ps = (
                "[Windows.UI.Notifications.ToastNotificationManager,"
                " Windows.UI.Notifications, ContentType = WindowsRuntime] > $null; "
                "$t = [Windows.UI.Notifications.ToastTemplateType]::ToastText02; "
                "$x = [Windows.UI.Notifications.ToastNotificationManager]"
                "::GetTemplateContent($t); "
                f'$x.GetElementsByTagName("text")[0].AppendChild('
                f'$x.CreateTextNode("{safe_s}")) > $null; '
                f'$x.GetElementsByTagName("text")[1].AppendChild('
                f'$x.CreateTextNode("{safe_b}")) > $null; '
                "$n = [Windows.UI.Notifications.ToastNotification]::new($x); "
                '[Windows.UI.Notifications.ToastNotificationManager]'
                '::CreateToastNotifier("last_second_usage").Show($n);'
            )
            subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                capture_output=True, timeout=15,
            )
        elif shutil.which("osascript"):
            subprocess.run(
                ["osascript", "-e",
                 f'display notification "{safe_b}" with title "{safe_s}"'],
                capture_output=True, timeout=5,
            )
    except Exception as e:
        log(f"Desktop notification failed: {e}")


# ---------- running an idea ----------

def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "idea"


LIMIT_PATTERN = re.compile(r"hit your session limit|usage limit reached", re.I)
# Transient server-side failures (5xx / overloaded). Like a rate limit, these are
# not the idea's fault and so are eligible to be retried on a fallback provider.
SERVER_ERROR_PATTERN = re.compile(
    r"\b(500|502|503|504|520|521|522|523|524|529)\b|"
    r"internal server error|server error|overloaded|service unavailable|"
    r"bad gateway|gateway time-?out|api error",
    re.I)
COPILOT_LIMIT_PATTERN = re.compile(
    r"quota exceeded|premium request|usage limit|rate limit|insufficient quota", re.I)


@dataclass
class Provider:
    """A monitored service: how to read its window and how to run an idea on it.

    The two providers share the entire queue/retry/backoff machinery; only the
    quota source, the CLI invocation, the transcript filename (which is also how
    webapp attributes a run dir), and the "limit hit" signature differ.
    """
    name: str                                       # "claude" / "copilot"
    label: str                                      # human label for status output
    output_name: str                                # transcript file written per run
    error_name: str                                 # stderr file written on failure
    limit_pattern: "re.Pattern"                     # marks a quota-limit failure
    threshold_minutes: float                        # fire when <= this many min remain
    max_usage_percent: float                        # skip if usage already >= this
    backoff_file: Path                              # per-provider limit backoff
    get_window: Callable[[], tuple]                 # () -> (minutes_left, percent, meta)
    build_cmd: Callable[..., list]                  # (idea, target) -> argv for the run
    reset_of: Callable[[dict], "dt.datetime | None"]  # (meta) -> window reset time


# Flags that would widen an unattended run past its pinned directory and mode.
_UNSANDBOXING_FLAGS = ("--dangerously-skip-permissions", "--allow-dangerously-skip-permissions")


def pinned_claude_flags(flags: "list | None" = None) -> list:
    """CLAUDE_FLAGS with the permission mode pinned explicitly, exactly once.

    An unattended run must never inherit whatever permission mode happens to be
    configured elsewhere, so any --permission-mode in CLAUDE_FLAGS is dropped and
    UNATTENDED_PERMISSION_MODE is written into the command line here. Flags
    that would widen the run past its declared directory (--add-dir,
    --dangerously-skip-permissions) are dropped for the same reason.
    """
    out, skip, skip_many = [], False, False
    for flag in (CLAUDE_FLAGS if flags is None else flags):
        if skip:
            skip = False
            continue
        if skip_many and not flag.startswith("-"):
            continue  # a directory argument of a dropped --add-dir
        skip_many = False
        if flag in ("--permission-mode",):
            skip = True
            continue
        if flag in ("--add-dir",):
            skip_many = True  # --add-dir takes one or more directories
            continue
        if flag.startswith(("--permission-mode=", "--add-dir=")) or flag in _UNSANDBOXING_FLAGS:
            continue
        out.append(flag)
    return ["--permission-mode", UNATTENDED_PERMISSION_MODE, *out]


def build_idea_prompt(idea: str, target: "dict | None" = None) -> str:
    """The prompt text for one run: the plain prompt, or the sandboxed variant
    naming the declared directory and goal when the idea carries them."""
    if not target or not target.get("dir"):
        return IDEA_PROMPT.format(idea=idea)
    return IDEA_PROMPT_TARGETED.format(
        idea=idea, goal=target.get("goal") or idea, dir=target["dir"])


def _model_args(model: str) -> list:
    """`--model <name>` when a model is pinned, else nothing (CLI default)."""
    return ["--model", model] if model else []


CLAUDE_PROVIDER = Provider(
    name="claude", label="Claude Code",
    output_name="claude_output.md", error_name="claude_error.log",
    limit_pattern=LIMIT_PATTERN,
    threshold_minutes=THRESHOLD_MINUTES, max_usage_percent=MAX_USAGE_PERCENT,
    backoff_file=BACKOFF_FILE,
    get_window=lambda: get_window(),
    build_cmd=lambda idea, target=None: [
        find_tool("claude"), "-p", build_idea_prompt(idea, target),
        *_model_args(CLAUDE_MODEL), *pinned_claude_flags()],
    reset_of=lambda meta: _parse_iso(meta.get("endTime")),
)

COPILOT_PROVIDER = Provider(
    name="copilot", label="GitHub Copilot",
    output_name="copilot_output.md", error_name="copilot_error.log",
    limit_pattern=COPILOT_LIMIT_PATTERN,
    threshold_minutes=COPILOT_THRESHOLD_MINUTES, max_usage_percent=COPILOT_MAX_USAGE_PERCENT,
    backoff_file=COPILOT_BACKOFF_FILE,
    get_window=lambda: get_copilot_window(),
    build_cmd=lambda idea, target=None: [
        find_tool(COPILOT_BIN), "-p", build_idea_prompt(idea, target),
        *_model_args(COPILOT_MODEL), *COPILOT_FLAGS],
    reset_of=lambda meta: _parse_iso(meta.get("reset_at")),
)


def providers() -> "list[Provider]":
    """Enabled providers, in evaluation order. Claude is always on; Copilot is
    opt-in (COPILOT_ENABLED) so the default behavior is unchanged."""
    provs = [CLAUDE_PROVIDER]
    if COPILOT_ENABLED:
        provs.append(COPILOT_PROVIDER)
    return provs


def provider_by_name(name: str) -> Provider:
    for p in (CLAUDE_PROVIDER, COPILOT_PROVIDER):
        if p.name == name:
            return p
    raise SystemExit(f"unknown provider: {name!r} (expected 'claude' or 'copilot')")


def fallback_provider(primary: "Provider") -> "Provider | None":
    """The provider to retry an idea on when `primary` fails with a rate limit or
    a server (5xx) error, or None when fallback is disabled / unconfigured / would
    just re-run the same provider.

    FALLBACK_PROVIDER="copilot" reuses the Copilot provider; any other value builds
    a generic CLI provider from FALLBACK_BIN/FALLBACK_FLAGS. The window/threshold
    fields are inert here — a fallback is only ever invoked to run an idea, never
    polled for a quota window.
    """
    if not FALLBACK_ENABLED:
        return None
    if FALLBACK_PROVIDER == "copilot":
        fb = COPILOT_PROVIDER
    elif FALLBACK_BIN:
        name = FALLBACK_PROVIDER
        fb = Provider(
            name=name, label=f"Fallback ({name})",
            output_name=f"{slugify(name)}_output.md", error_name=f"{slugify(name)}_error.log",
            limit_pattern=re.compile(f"{LIMIT_PATTERN.pattern}|{COPILOT_LIMIT_PATTERN.pattern}", re.I),
            threshold_minutes=THRESHOLD_MINUTES, max_usage_percent=MAX_USAGE_PERCENT,
            backoff_file=BASE_DIR / f".limit_backoff_{slugify(name)}",
            get_window=lambda: (None, None, None),
            build_cmd=lambda idea, target=None: [
                find_tool(FALLBACK_BIN), "-p", build_idea_prompt(idea, target),
                *FALLBACK_FLAGS],
            reset_of=lambda meta: None,
        )
    else:
        return None
    return None if fb.name == primary.name else fb


def _make_run_dir(idea: str) -> Path:
    """Create and return a unique run directory for one idea."""
    base = RUNS_DIR / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{slugify(idea)}"
    # Under MAX_PARALLEL_IDEAS>1 two runs can share a second (and slug); keep dirs unique.
    run_dir, suffix = base, 1
    while True:
        try:
            run_dir.mkdir(parents=True)
            return run_dir
        except FileExistsError:
            suffix += 1
            run_dir = base.with_name(f"{base.name}-{suffix}")


def _write_cast_file(path: Path, idea: str, start_wall: float,
                      events: "list[tuple[float, str]]") -> None:
    """Write an asciinema v2 .cast file from (elapsed_seconds, text) events.

    Format spec: first line is a JSON header; each subsequent line is a JSON
    array [elapsed, "o", text]. No external tools needed to write; playback
    requires `asciinema play <file>`.
    """
    try:
        header = json.dumps({
            "version": 2, "width": 220, "height": 50,
            "timestamp": int(start_wall),
            "title": idea[:200],
        })
        lines = [header]
        for elapsed, text in events:
            lines.append(json.dumps([round(elapsed, 6), "o", text]))
        path.write_text("\n".join(lines) + "\n")
    except OSError as e:
        log(f"Failed to write cast file {path}: {e}")


def _execute_run_standard(provider: Provider, idea: str, run_dir: Path,
                           time_budget_s: int, target: "dict | None" = None) -> "tuple[str, str]":
    """Core subprocess.run-based runner. No recording — used directly when
    RECORD_REPLAY is off and as the fallback inside _execute_run_recorded.

    The process cwd is the idea's declared target directory when it has one, so
    an unattended run works where the idea said it should; the transcript is
    still written into run_dir. Without a declared directory the cwd falls back
    to the (empty) run dir — run_idea normally refuses such an idea first."""
    cmd = provider.build_cmd(idea, target)
    cwd = (target or {}).get("dir") or run_dir
    try:
        result = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True,
            timeout=time_budget_s,
        )
        (run_dir / provider.output_name).write_text(result.stdout)
        combined = result.stdout + (result.stderr or "")
        if result.returncode != 0:
            (run_dir / provider.error_name).write_text(result.stderr)
        if result.returncode != 0 and provider.limit_pattern.search(combined):
            return "limit-requeued", combined
        return ("ok" if result.returncode == 0 else f"exit-{result.returncode}"), combined
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        (run_dir / provider.output_name).write_text(out)
        return "timeout", out


def _execute_run_recorded(provider: Provider, idea: str, run_dir: Path,
                           time_budget_s: int, target: "dict | None" = None) -> "tuple[str, str]":
    """Like _execute_run_standard but streams subprocess output to a replay.cast file.

    Uses two reader threads (one per stream) so stdout and stderr are drained
    concurrently without blocking the main thread. Falls back to
    _execute_run_standard on any unexpected error so a recording failure never
    kills a run and never recurses back into itself.
    """
    cmd = provider.build_cmd(idea, target)
    cwd = (target or {}).get("dir") or run_dir
    start_wall = time.time()
    start_mono = time.monotonic()
    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    cast_events: list[tuple[float, str]] = []
    cast_lock = threading.Lock()

    def _drain(stream, chunks: list, record: bool) -> None:
        for chunk in iter(lambda: stream.read(512), ""):
            chunks.append(chunk)
            if record and chunk:
                with cast_lock:
                    cast_events.append((time.monotonic() - start_mono, chunk))

    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True,
        )
        t_out = threading.Thread(target=_drain, args=(proc.stdout, stdout_chunks, True), daemon=True)
        t_err = threading.Thread(target=_drain, args=(proc.stderr, stderr_chunks, False), daemon=True)
        t_out.start()
        t_err.start()

        timed_out = False
        try:
            proc.wait(timeout=time_budget_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
        finally:
            t_out.join(timeout=10)
            t_err.join(timeout=10)

        stdout_out = "".join(stdout_chunks)
        stderr_out = "".join(stderr_chunks)
        _write_cast_file(run_dir / "replay.cast", idea, start_wall, cast_events)
        (run_dir / provider.output_name).write_text(stdout_out)

        if timed_out:
            return "timeout", stdout_out

        combined = stdout_out + stderr_out
        if proc.returncode != 0:
            (run_dir / provider.error_name).write_text(stderr_out)
        if proc.returncode != 0 and provider.limit_pattern.search(combined):
            return "limit-requeued", combined
        return ("ok" if proc.returncode == 0 else f"exit-{proc.returncode}"), combined

    except Exception as e:
        log(f"[{provider.name}] Replay recording error ({e}); falling back to standard run.")
        # Call _execute_run_standard directly to avoid re-entering this function.
        return _execute_run_standard(provider, idea, run_dir, time_budget_s, target)


def _execute_run(provider: Provider, idea: str, run_dir: Path, time_budget_s: int,
                 target: "dict | None" = None) -> "tuple[str, str]":
    """Run one idea on one provider in run_dir; write its transcript (and stderr on
    failure). Returns (raw_status, combined_output) where raw_status is one of
    'ok', 'limit-requeued', 'timeout', or 'exit-N' — requeue/retry/fallback
    bookkeeping is the caller's job.

    When RECORD_REPLAY is enabled, delegates to _execute_run_recorded which streams
    output and saves a replay.cast (asciinema v2) alongside the transcript.
    """
    if RECORD_REPLAY:
        return _execute_run_recorded(provider, idea, run_dir, time_budget_s, target)
    return _execute_run_standard(provider, idea, run_dir, time_budget_s, target)


def bundle_run_artifacts(run_dir: Path, idea: str, provider: "Provider | None",
                         status: str, *, force: bool = False) -> "Path | None":
    """Collect a finished run's artifacts into a single <run_dir>/<BUNDLE_NAME>.

    Captures the rendered prompt (the run dir is otherwise the only record of the
    output, never the prompt) and a bundle_meta.json sidecar, then zips every
    regular file in the directory — transcript(s), error log(s), replay.cast,
    prompt, metadata — into one archive. The bundle itself and, when
    BUNDLE_INCLUDE_CAST is off, replay.cast are excluded.

    Best-effort by design: returns the bundle path on success or None when
    bundling is disabled (and not `force`d), the run dir is missing, or anything
    goes wrong — every failure is logged, never raised, so a bundling problem can
    neither fail nor interrupt a run.
    """
    if not (BUNDLE_ARTIFACTS or force):
        return None
    if not run_dir.is_dir():
        return None
    tag = f"[{provider.name}] " if provider is not None else ""
    try:
        # The prompt is never otherwise persisted; capture the exact rendered text
        # so the bundle is self-describing without the surrounding tooling.
        (run_dir / PROMPT_FILENAME).write_text(IDEA_PROMPT.format(idea=idea))
        meta = {
            "idea": idea,
            "provider": provider.name if provider is not None else None,
            "status": status,
            "run_dir": run_dir.name,
            "bundled_at": dt.datetime.now().isoformat(timespec="seconds"),
        }
        (run_dir / BUNDLE_META_FILENAME).write_text(json.dumps(meta, indent=2) + "\n")

        bundle_path = run_dir / BUNDLE_NAME
        members = sorted(
            p for p in run_dir.iterdir()
            if p.is_file() and p.name != BUNDLE_NAME
            and (BUNDLE_INCLUDE_CAST or p.name != "replay.cast")
        )
        with zipfile.ZipFile(bundle_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in members:
                zf.write(p, arcname=p.name)
        log(f"{tag}Bundled {len(members)} artifact(s) -> {run_dir.name}/{BUNDLE_NAME}")
        return bundle_path
    except Exception as e:
        log(f"{tag}Artifact bundling failed ({e}); continuing.")
        return None


def _is_fallback_failure(status: str, combined: str) -> bool:
    """Whether a run outcome warrants trying the fallback provider: a rate limit
    or a server-side (5xx / overloaded) error. Timeouts and ordinary nonzero
    exits are the idea's own problem and stay on the normal path."""
    if status.startswith("limit"):
        return True
    return status.startswith("exit-") and bool(SERVER_ERROR_PATTERN.search(combined))


def run_idea(provider: Provider, idea: str, time_budget_s: int, _is_fallback: bool = False) -> str:
    # Pre-flight input validation: reject an unrunnable idea before spending any
    # of the quota window on it. Warnings are logged but don't block; errors mark
    # the idea "invalid" and drop it (no run dir, no retry). A fallback re-run
    # skips this — the same text already passed on the primary attempt.
    if VALIDATE_IDEAS and not _is_fallback:
        result = validate_idea(idea)
        for w in result.warnings:
            log(f"[{provider.name}] Idea validation warning: {w}")
        if not result.ok:
            log(f"[{provider.name}] Idea rejected by input validation: "
                f"{'; '.join(result.errors)}")
            clear_retry(idea)  # never retry an idea that can't pass validation
            mark_done(idea, "invalid", _VALIDATION_RUNDIR, error="; ".join(result.errors),
                      queue_line=idea)
            notify_run_complete(provider.name, idea, "invalid", _VALIDATION_RUNDIR)
            dd_emit_run(provider.name, "invalid")
            notify_desktop("last_second_usage: idea invalid", idea[:120])
            return "invalid"

    # Per-idea max runtime: an idea may cap its own run below the window budget
    # via a trailing [timeout=SECONDS] annotation so one slow job doesn't block
    # the rest of the queue. The annotation is metadata — strip it from the text
    # handed to the provider, the run-dir slug, and notifications, but keep the
    # raw line as the queue/retry identity.
    clean_idea, idea_cap = parse_idea_runtime(idea)
    effective_budget = min(time_budget_s, idea_cap) if idea_cap else time_budget_s

    # Sandbox declaration. An unattended run is pinned to the directory the idea
    # declares and to an explicit permission mode; an idea that declares neither
    # is refused outright rather than run in whatever directory is handy.
    target = idea_target(clean_idea)
    clean_idea = target["idea"]
    if REQUIRE_IDEA_TARGET and target["error"]:
        log(f"[{provider.name}] Idea refused — {target['error']}. "
            f"Declare one with [dir=/path/to/project] [goal=...] "
            f"or add it to {IDEAS_DIR.name}/ with dir/goal frontmatter.")
        clear_retry(idea)  # a missing declaration is not a transient failure
        mark_done(clean_idea, "no-target", _NO_TARGET_RUNDIR, error=target["error"],
                  queue_line=idea)
        notify_run_complete(provider.name, clean_idea, "no-target", _NO_TARGET_RUNDIR)
        dd_emit_run(provider.name, "no-target")
        notify_desktop("last_second_usage: idea refused (no target dir)", clean_idea[:120])
        return "no-target"

    run_dir = _make_run_dir(clean_idea)
    cap_note = (f", capped at {idea_cap}s by idea"
                if idea_cap is not None and idea_cap < time_budget_s else "")
    where = target["dir"] or run_dir
    log(f"[{provider.name}] Running idea in {run_dir.name} "
        f"(budget {effective_budget}s{cap_note}, cwd {where}, "
        f"permission-mode {target['permission_mode']}): {clean_idea}")
    notify_desktop("last_second_usage: running idea", clean_idea[:120])
    started = time.monotonic()
    git_before = _git_snapshot(target["dir"])
    status, combined = _execute_run(provider, clean_idea, run_dir, effective_budget, target)

    # Multi-provider fallback: a rate-limit or server (5xx) failure on the primary
    # is transient and not the idea's fault. Retry once on the configured fallback
    # before the normal requeue/give-up handling, attributing the run to whoever
    # ultimately completes it. _is_fallback guards against infinite recursion.
    if not _is_fallback and _is_fallback_failure(status, combined):
        fb = fallback_provider(provider)
        if fb is not None and not ALLOW_UNSANDBOXED_PROVIDERS:
            log(f"[{provider.name}] Not retrying on fallback '{fb.name}': it cannot be "
                f"sandboxed (set ALLOW_UNSANDBOXED_PROVIDERS=1 to allow).")
            fb = None
        if fb is not None:
            log(f"[{provider.name}] Run failed ({status}); retrying idea on fallback '{fb.name}'.")
            fb_dir = _make_run_dir(clean_idea)
            fb_status, fb_combined = _execute_run(fb, clean_idea, fb_dir,
                                                  effective_budget, target)
            if fb_status == "ok":
                clear_retry(idea)
                mark_done(clean_idea, "ok", fb_dir, queue_line=idea)
                record_run(idea, fb.name, "ok", fb_dir, time.monotonic() - started,
                           target, fb_combined, git_before)
                bundle_run_artifacts(fb_dir, clean_idea, fb, "ok")
                notify_run_complete(fb.name, clean_idea, "ok", fb_dir)
                dd_emit_run(fb.name, "ok")
                notify_desktop("last_second_usage: idea ok (via fallback)", clean_idea[:120])
                log(f"[{fb.name}] Idea completed by fallback provider "
                    f"after [{provider.name}] failed ({status}) -> {fb_dir.name}")
                return "ok"
            log(f"[{fb.name}] Fallback also failed ({fb_status}); "
                f"falling back to primary handling for [{provider.name}] {status}.")

    # Decide whether this outcome is a candidate for smart retry. Timeouts always
    # are; ordinary nonzero exits are only when RETRY_ON_ERROR is on (rate-limit
    # requeues and the "ok" path are handled separately).
    if status == "limit-requeued":
        requeue_idea(idea)  # not the idea's fault; retry as soon as the window allows
    elif status == "timeout" or (RETRY_ON_ERROR and status.startswith("exit-")):
        kind = "timeout" if status == "timeout" else "error"
        attempt, ready_at = schedule_retry(idea)
        if ready_at is not None:
            wait = max(0, int((ready_at - dt.datetime.now(dt.timezone.utc)).total_seconds()))
            status = f"{kind}-requeued ({attempt}/{MAX_IDEA_RETRIES}, backoff {wait}s)"
            log(f"[{provider.name}] {kind} on idea; retry {attempt}/{MAX_IDEA_RETRIES} "
                f"backing off ~{wait}s (ready {ready_at.astimezone():%H:%M:%S}).")
        else:
            status = f"{kind}-gaveup"
    elif status == "ok":
        clear_retry(idea)
    mark_done(clean_idea, status, run_dir, queue_line=idea)
    record_run(idea, provider.name, status, run_dir, time.monotonic() - started,
               target, combined, git_before)
    bundle_run_artifacts(run_dir, clean_idea, provider, status)
    notify_run_complete(provider.name, clean_idea, status, run_dir)
    dd_emit_run(provider.name, status)
    notify_desktop(f"last_second_usage: idea {status}", clean_idea[:120])
    log(f"[{provider.name}] Idea finished with status: {status}")
    return status


# ---------- commands ----------

def _status_for(provider: Provider) -> None:
    """Print one provider's window block for `cmd_status`."""
    minutes_left, percent, active = provider.get_window()
    print(_c(f"  {provider.label} ({provider.name})", "1", "4"))
    if active is None:
        fault = usage_fault().get("fault")
        if fault:
            # A broken usage source and a genuinely idle window look identical
            # from here, and only one of them is safe. Say which this is.
            print("    " + _c(f"Usage state UNKNOWN: {fault}", "31", "1"))
            print("    " + _c("Failing closed — nothing will launch until this reads cleanly.", "31"))
        else:
            print("    " + _c("No active usage window.", "2"))
        return

    thr = provider.threshold_minutes
    min_code = _minutes_bar_code(minutes_left, thr)
    min_bar = _bar(minutes_left, thr * 4, fill_code=min_code)  # 4× threshold = "full" bar
    print(f"    Resets in     : {_min_color(minutes_left, thr)} min  {min_bar}"
          f"  (trigger ≤ {_c(f'{thr:g}', '33')} min)")

    if provider.name == "claude":
        tokens = active.get("totalTokens")
        if isinstance(tokens, (int, float)):
            print(f"    Tokens used   : {_c(f'{int(tokens):,}', '1')}")
    else:
        used = active.get("used")
        quota_limit = next((active[k] for k in ("limit", "quota", "entitlement", "included")
                            if isinstance(active.get(k), (int, float))), None)
        if isinstance(used, (int, float)) and quota_limit:
            req_pct = used / quota_limit * 100
            req_bar = _bar(used, quota_limit, fill_code=("31" if req_pct >= 85 else ("33" if req_pct >= 60 else "32")))
            print(f"    Requests used : {_c(f'{int(used):,}', '1')} / {int(quota_limit):,}  {req_bar}")

    if percent is None:
        print(f"    Usage         : {_c('unknown', '31', '1')} (allotment not sized)")
    else:
        usage_bar = _bar(percent, 100, fill_code=("31" if percent >= 85 else ("33" if percent >= 60 else "32")))
        print(f"    Usage         : {_pct_color(percent)} of allotment  {usage_bar}"
              f"  (cap < {_c(f'{provider.max_usage_percent:g}%', '33')})")

    if provider.name == "claude":
        basis = last_estimate_basis()
        if basis.get("anchor_tokens"):
            when = str(basis.get("anchor_date") or "")[:10] or "unknown date"
            print(f"    Estimated vs  : largest completed block "
                  f"{_c(f'{int(basis['anchor_tokens']):,}', '1')} tokens ({when})")
            spread = basis.get("spread")
            spread_note = f", spread {spread * 100:.0f}%" if spread is not None else ""
            print(f"    Estimate basis: {basis['history']} completed block(s){spread_note}"
                  f" — confidence {_c(basis.get('confidence', 'unknown'), '2')}")
        else:
            print("    Estimate basis: " + _c("no completed block to anchor an estimate", "31"))
        launched = block_launch_count(active)
        print(f"    Launched      : {launched}/{MAX_IDEAS_PER_BLOCK} idea(s) this block "
              f"(hard floor {MIN_MINUTES_LEFT:g} min left)")

    decision = launch_decision(provider, minutes_left, percent, active)
    if decision["allow"]:
        state, state_note = _c("● ACTIVE", "32", "1"), _c("firing now", "32")
    else:
        state, state_note = _c("○ idle", "2"), _c(decision["reason"], "2")
    print(f"    Trigger       : {state}  {state_note}")
    # Every gate, so a decision is explainable without reading the source.
    for g in decision["gates"]:
        mark = _c("pass", "32") if g["ok"] else _c("STOP", "31", "1")
        print(f"      {g['name']:<13} {mark}  {_c(g['detail'], '2')}")
    print(f"    Sandbox       : cwd pinned per idea, --permission-mode "
          f"{_c(UNATTENDED_PERMISSION_MODE, '1')}"
          + ("" if REQUIRE_IDEA_TARGET else _c("  (declaration NOT required!)", "31")))


def cmd_status() -> None:
    print(_c("last_second_usage — quota monitor", "1"))
    print(_c("─" * 44, "2"))
    for provider in providers():
        _status_for(provider)
        print()
    ideas = pending_ideas()
    count = len(ideas)
    if store_enabled():
        counts = store_counts()
        print(f"  Idea store     : {IDEAS_DIR.name}/  " + "  ".join(
            f"{s} {_c(str(counts[s]), '1')}" for s in IDEA_STATUSES))
        undeclared = sum(1 for i in load_ideas() if i.status == "pending" and not (i.dir and i.goal))
        if undeclared:
            print("    " + _c(f"{undeclared} pending idea(s) lack dir/goal and will be refused", "33"))
    badge_code = "32" if count >= 3 else ("33" if count >= 1 else "31")
    badge = _c(f"[{count}]", badge_code, "1")
    queue_bar = _bar(min(count, 10), 10, fill_code=badge_code)
    print(f"  Pending ideas  : {badge} {queue_bar}")
    for idea in ideas[:5]:
        print("    " + _c("·", "2") + " " + idea)
    if len(ideas) > 5:
        print("    " + _c(f"… and {len(ideas) - 5} more", "2"))
    paused = is_paused()
    if paused:
        info = _pause_info()
        dur = _pause_duration_str(info.get("paused_at", ""))
        dur_note = f" for {dur}" if dur else ""
        reason = info.get("reason", "")
        reason_note = f"  reason: {reason}" if reason else ""
        queue_state = _c("■ PAUSED", "33", "1") + _c(f"{dur_note}{reason_note}", "33")
    else:
        queue_state = _c("▶ active", "32")
    print(f"  Queue          : {queue_state}")


def cmd_copilot_usage() -> None:
    """Validate and explain the Copilot usage source (a setup 'doctor').

    `status` shows one Copilot line; when it reads "No active usage window" you
    cannot tell a correctly-idle window from a broken source. This command
    reports which source is used, what it parsed, the trigger decision, and
    actionable notes — and exits non-zero when the source is unusable so it can
    gate a setup script.
    """
    d = copilot_diagnostics()
    print(_c("Copilot usage source check", "1"))
    print(_c("─" * 44, "2"))

    enabled = _c("on", "32") if d["enabled"] else _c("off", "33")
    print(f"  Monitoring : {enabled} (COPILOT_ENABLED)")
    src = d["source"]
    src_str = _c("none configured", "31") if src == "none" else _c(src, "36")
    print(f"  Source     : {src_str}")
    if src == "cmd":
        print("    command: " + _c(d["source_detail"], "2"))
    elif src == "file":
        print("    file: " + _c(d["source_detail"], "2"))
    elif d["source_detail"]:
        print("    would look for file: " + _c(d["source_detail"], "2"))

    if d["ok"]:
        thr = COPILOT_THRESHOLD_MINUTES
        print(f"  Resets in  : {_min_color(d['minutes_left'], thr)} min  "
              f"(trigger ≤ {_c(f'{thr:g}', '33')} min)")
        print(f"  Reset at   : {_c(str(d['reset_at']), '2')}")
        if d["percent"] is None:
            print(f"  Usage      : {_c('unknown', '2')} (allotment not sized; cap disabled)")
        else:
            print(f"  Usage      : {_pct_color(d['percent'])} of allotment "
                  f"(cap < {_c(f'{COPILOT_MAX_USAGE_PERCENT:g}%', '33')})")
        if d["would_trigger"]:
            print("  Trigger    : " + _c("● would fire now", "32", "1"))
        else:
            print("  Trigger    : " + _c("○ idle", "2"))

    for note in d["notes"]:
        print("  " + _c("! ", "33") + note)

    if not d["ok"]:
        sample = json.dumps(COPILOT_USAGE_SAMPLE, indent=2)
        print()
        print(_c("  Example usage JSON:", "2"))
        for line in sample.splitlines():
            print("    " + _c(line, "2"))
        sys.exit(1)


def process_provider(provider: Provider) -> bool:
    """One trigger evaluation for a single provider. Processes ideas from the
    shared queue while that provider's conditions hold. Generalized from the
    original Claude-only check; the Claude path is unchanged when run alone."""
    if is_paused():
        log(f"[{provider.name}] Queue is paused; skipping processing.")
        return False

    minutes_left, percent, active = provider.get_window()
    if active is None:
        fault = usage_fault().get("fault")
        if fault:
            log(f"[{provider.name}] Usage state unknown ({fault}); failing closed — "
                f"nothing will run until ccusage is readable again.")
            return False
        log(f"[{provider.name}] No active window; nothing to do.")
        clear_backoff(provider.backoff_file)  # old window ended; any prior limit no longer applies
        return False
    pct_str = "usage unknown" if percent is None else f"{percent:.1f}% used"
    pending_count = len(pending_ideas())
    log(f"[{provider.name}] {minutes_left:.1f} min left, {pct_str}, "
        f"{pending_count} idea(s) pending")
    dd_emit_window(provider.name, minutes_left, percent,
                   active.get("totalTokens"), pending_count)

    backoff = get_backoff(provider.backoff_file)
    now = dt.datetime.now(dt.timezone.utc)
    if backoff is not None and now < backoff:
        log(f"[{provider.name}] Usage limit hit earlier; backing off until window resets "
            f"(~{(backoff - now).total_seconds() / 60:.0f} min).")
        return False
    if backoff is not None:
        clear_backoff(provider.backoff_file)  # window has reset; resume normally

    # Auto-generate ideas when the queue is low (separate from the near-reset refill).
    auto_generated = auto_generate_ideas()
    if auto_generated:
        log(f"[{provider.name}] Auto-generated {len(auto_generated)} new idea(s) because the queue is low.")

    # Auto-refill: if the queue is idle but the refresh is near (and quota remains),
    # pull a random suggestion so the about-to-expire allotment isn't wasted.
    if (not pending_ideas()
            and minutes_left <= REFILL_MINUTES
            and (percent is None or percent < provider.max_usage_percent)):
        idea = refill_from_suggestions()
        if idea:
            log(f"[{provider.name}] Queue empty with {minutes_left:.0f} min left "
                f"(<= {REFILL_MINUTES:g}); auto-refilled from suggestions: {idea[:80]}...")
        else:
            log(f"[{provider.name}] Queue empty and refresh near, but no suggestions to refill.")

    did_work = False
    while True:
        decision = launch_decision(provider, minutes_left, percent, active)
        if not decision["allow"]:
            # Only the "not near reset yet" gate is routine; every other closed
            # gate is worth a line in the log so a silent no-op is explainable.
            if decision["gates"][-1]["name"] != "trigger":
                log(f"[{provider.name}] Not launching: {decision['reason']}")
            break

        # Pop a batch of independent ideas to run concurrently. MAX_PARALLEL_IDEAS=1
        # collapses to the original one-at-a-time behavior.
        batch = []
        # Never pop more ideas than the per-block launch budget has left.
        room = max(1, min(MAX_PARALLEL_IDEAS, MAX_IDEAS_PER_BLOCK - block_launch_count(active)))
        for _ in range(room):
            idea = pop_ready_idea()
            if idea is None:
                break
            batch.append(idea)
        if not batch:
            # Either the queue is empty, or every pending idea is still serving a
            # retry backoff. Distinguish so the logs aren't misleading.
            if pending_ideas():
                log(f"[{provider.name}] All pending ideas are in retry backoff; "
                    f"nothing ready to run this check.")
            else:
                log(f"[{provider.name}] Idea queue is empty.")
            break

        budget = min(IDEA_TIMEOUT, max(60, int(minutes_left * 60)))
        runs_before, tokens_before, block_before = (
            len(_SESSION_RUNS), active.get("totalTokens"), _block_key(active))
        if len(batch) == 1:
            statuses = [run_idea(provider, batch[0], budget)]
        else:
            log(f"[{provider.name}] Running {len(batch)} ideas concurrently "
                f"(MAX_PARALLEL_IDEAS={MAX_PARALLEL_IDEAS}).")
            with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                # Preserve batch order in the returned statuses for stable logging.
                statuses = list(pool.map(
                    lambda i: run_idea(provider, i, budget), batch))
        did_work = True
        for st in statuses:
            if st != "no-target":  # a refused idea never reached the provider
                note_block_launch(active)

        if any(s == "limit-requeued" for s in statuses):
            reset_at = provider.reset_of(active) or now
            set_backoff(reset_at, provider.backoff_file)
            log(f"[{provider.name}] Usage limit hit; idea re-queued. Backing off until the "
                f"window resets at {reset_at.astimezone():%H:%M} (no retries until then).")
            break
        minutes_left, percent, active = provider.get_window()
        if (active is not None and _block_key(active) == block_before
                and isinstance(tokens_before, (int, float))
                and isinstance(active.get("totalTokens"), (int, float))):
            attribute_tokens(_SESSION_RUNS[runs_before:],
                             active["totalTokens"] - tokens_before)
        if active is None:
            break
    return did_work


def plan_provider(provider: Provider) -> dict:
    """Dry-run a single provider: decide what `process_provider` WOULD do now,
    without running any idea or mutating any state (queue, retries, backoff,
    done log, token cache writes aside).

    Returns a dict describing the live window, the gate that applies, and — when
    the provider would fire — the ordered slice of the current queue that would
    actually run before the window closes or the queue empties. Idea durations
    are estimated exactly the way the real loop sizes each run's budget, so the
    cutoff matches what a real check would do given uninterrupted runs.
    """
    plan = {"provider": provider.name, "label": provider.label,
            "would_run": [], "skipped": [], "reason": None, "blocked": False}

    if is_paused():
        plan["reason"] = "queue paused"
        plan["blocked"] = True
        return plan

    minutes_left, percent, active = provider.get_window()
    plan["minutes_left"] = minutes_left
    plan["percent"] = percent
    plan["basis"] = last_estimate_basis()
    plan["permission_mode"] = UNATTENDED_PERMISSION_MODE
    if active is None:
        fault = usage_fault().get("fault")
        plan["reason"] = (f"usage state unknown ({fault}); failing closed"
                          if fault else "no active usage window")
        plan["blocked"] = True
        plan["gates"] = launch_decision(provider, minutes_left, percent, active)["gates"]
        return plan

    backoff = get_backoff(provider.backoff_file)
    now = dt.datetime.now(dt.timezone.utc)
    if backoff is not None and now < backoff:
        plan["reason"] = (f"limit backoff active until {backoff.astimezone():%H:%M} "
                          f"(~{(backoff - now).total_seconds() / 60:.0f} min)")
        plan["blocked"] = True
        return plan

    decision = launch_decision(provider, minutes_left, percent, active)
    plan["gates"] = decision["gates"]
    if not decision["allow"]:
        plan["reason"] = decision["reason"]
        plan["blocked"] = True
        return plan

    # Triggered. Walk the queue the way process_provider would, estimating how
    # many ideas fit before the window closes. Time-budget sizing mirrors the
    # real loop: budget = min(IDEA_TIMEOUT, max(60, minutes_left*60)). Ideas run
    # MAX_PARALLEL_IDEAS at a time, so a batch consumes one budget's worth of
    # wall-clock no matter how many ideas it holds.
    plan["reason"] = "triggered: would process the queue"
    sim_minutes = minutes_left
    # Ideas still serving a retry backoff would be skipped by pop_ready_idea, so
    # the dry-run reflects that rather than promising a run that won't happen.
    ideas = []
    for idea in pending_ideas():
        target = idea_target(parse_idea_runtime(idea)[0])
        if REQUIRE_IDEA_TARGET and target["error"]:
            # Refused before it can run, so the dry run says so rather than
            # promising a launch that process_provider would reject.
            plan["skipped"].append({"idea": target["idea"],
                                    "why": f"refused: {target['error']}"})
            continue
        if idea_in_backoff(idea, now):
            ready = retry_ready_at(idea)
            plan["skipped"].append({"idea": idea,
                                    "why": f"retry backoff until {ready.astimezone():%H:%M:%S}"})
        else:
            ideas.append(idea)
    if not ideas:
        plan["reason"] = "triggered, but no ideas are ready to run"
    batches = [ideas[i:i + MAX_PARALLEL_IDEAS]
               for i in range(0, len(ideas), MAX_PARALLEL_IDEAS)]
    for batch in batches:
        if sim_minutes <= 0:
            for idea in batch:
                plan["skipped"].append({"idea": idea_target(parse_idea_runtime(idea)[0])["idea"],
                                        "why": "window would close first"})
            continue
        budget_s = min(IDEA_TIMEOUT, max(60, int(sim_minutes * 60)))
        batch_cost = 0
        for idea in batch:
            clean_idea, cap = parse_idea_runtime(idea)
            target = idea_target(clean_idea)
            eff = min(budget_s, cap) if cap else budget_s
            plan["would_run"].append({
                "idea": target["idea"], "budget_s": eff,
                "dir": str(target["dir"]) if target["dir"] else None,
                "goal": target["goal"],
                "permission_mode": target["permission_mode"]})
            batch_cost = max(batch_cost, eff)
        # A parallel batch costs one budget of wall-clock — the slowest member.
        sim_minutes -= batch_cost / 60
    return plan


def cmd_plan() -> None:
    """Dry-run preview: show which ideas would run now, without executing any."""
    print(_c("Dry-run plan (no ideas will be executed)", "1"))
    print()
    any_would_run = False
    for provider in providers():
        plan = plan_provider(provider)
        print(_c(f"{plan['label']} ({plan['provider']})", "1"))
        ml = plan.get("minutes_left")
        pct = plan.get("percent")
        if ml is not None:
            pct_str = "unknown" if pct is None else f"{pct:.1f}%"
            print(f"  Window        : {ml:.1f} min left, {pct_str} used")
        state = _c("BLOCKED", "33") if plan["blocked"] else _c("WOULD FIRE", "32", "1")
        print(f"  Status        : {state} — {plan['reason']}")
        for g in plan.get("gates", []):
            mark = _c("pass", "32") if g["ok"] else _c("STOP", "31", "1")
            print(f"    {g['name']:<13}: {mark}  {_c(g['detail'], '2')}")
        if plan["would_run"]:
            any_would_run = True
            print(f"  Sandbox       : cwd pinned per idea, "
                  f"--permission-mode {plan.get('permission_mode')} "
                  f"(nothing inherited)")
            print(f"  Would run     : {len(plan['would_run'])} idea(s)")
            for i, item in enumerate(plan["would_run"], 1):
                print(f"    {i}. ({item['budget_s']}s budget) {item['idea']}")
                print(f"       dir : {item.get('dir') or _c('none declared', '31')}")
                print(f"       goal: {item.get('goal') or _c('none declared', '31')}")
        if plan["skipped"]:
            print(f"  Would defer   : {len(plan['skipped'])} idea(s)")
            for item in plan["skipped"]:
                print(f"    - {item['idea']} — {_c(item['why'], '2')}")
        print()
    if not any_would_run:
        print("No ideas would run right now.")


def cmd_validate() -> bool:
    """Pre-check every pending idea with the input-validation framework without
    running anything. Prints per-idea errors/warnings and a summary. Returns
    True when no idea has a blocking error (suitable as an exit code)."""
    ideas = pending_ideas()
    print(_c("Idea input validation (no ideas will be executed)", "1"))
    if not VALIDATE_IDEAS:
        print(_c("  NOTE: VALIDATE_IDEAS=0 — enforcement is disabled at run time; "
                 "this is a preview only.", "33"))
    print()
    if not ideas:
        print("Queue is empty; nothing to validate.")
        return True

    n_bad = n_warn = 0
    for i, idea in enumerate(ideas, 1):
        result = validate_idea(idea)
        if result.ok and not result.warnings:
            mark = _c("OK   ", "32")
        elif result.ok:
            mark = _c("WARN ", "33")
            n_warn += 1
        else:
            mark = _c("ERROR", "31", "1")
            n_bad += 1
        _, cap = parse_idea_runtime(idea)
        cap_note = _c(f"  [max {cap}s]", "36") if cap else ""
        print(f"  {mark} {i:>2}. {idea[:100]}{cap_note}")
        for e in result.errors:
            print(f"          {_c('✗', '31')} {e}")
        for w in result.warnings:
            print(f"          {_c('!', '33')} {w}")

    print()
    n_ok = len(ideas) - n_bad - n_warn
    print(f"{len(ideas)} idea(s): {_c(str(n_ok) + ' clean', '32')}, "
          f"{_c(str(n_warn) + ' with warnings', '33')}, "
          f"{_c(str(n_bad) + ' invalid', '31')}.")
    if n_bad:
        print(_c(f"  {n_bad} idea(s) would be rejected at run time and recorded "
                 f"'invalid' (set VALIDATE_IDEAS=0 to run them anyway).", "31"))
    return n_bad == 0


def cmd_check() -> bool:
    """One trigger evaluation across every enabled provider."""
    did_work = False
    for provider in providers():
        if process_provider(provider):
            did_work = True
    return did_work


def cmd_watch() -> None:
    names = ", ".join(p.name for p in providers())
    log(f"Watching usage windows (every {CHECK_INTERVAL}s; providers: {names}). Ctrl+C to stop.")
    while True:
        try:
            cmd_check()
        except Exception as e:  # keep the watcher alive through transient failures
            log(f"check failed: {e}")
        time.sleep(CHECK_INTERVAL)


# Pulled out of cmd_stats so the archive search can classify entries the same way.
PROJECT_RE = re.compile(r"[Ff]or the (\S+) project")
IDEA_TAG_RE = re.compile(r"\[([A-Za-z][A-Za-z\s/]+?)\]")


def parse_done_entries() -> list[dict]:
    """Return all parsed entries from ideas_done.txt as dicts with ts/status/idea/dir."""
    if not DONE_FILE.exists():
        return []
    pattern = re.compile(
        r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}) \[(?P<status>[^\]]+)\] (?P<idea>.*) -> (?P<dir>\S+)$"
    )
    entries = []
    for ln in DONE_FILE.read_text().splitlines():
        m = pattern.match(ln.strip())
        if m:
            entries.append(m.groupdict())
    return entries


def cmd_stats() -> None:
    """Print a summary of historical run analytics from ideas_done.txt."""
    from collections import Counter, defaultdict
    entries = parse_done_entries()
    if not entries:
        print("No historical runs found in ideas_done.txt.")
        return

    total = len(entries)
    status_counts: dict[str, int] = Counter()
    cat_total: dict[str, int] = Counter()
    cat_ok: dict[str, int] = Counter()
    proj_total: dict[str, int] = Counter()
    proj_ok: dict[str, int] = Counter()
    tag_re = IDEA_TAG_RE
    proj_re = PROJECT_RE

    for e in entries:
        s = e["status"]
        bucket = ("ok" if s == "ok"
                  else "failed" if s.startswith("exit-")
                  else "timeout-gaveup" if s == "timeout-gaveup"
                  else "timeout-requeued" if s.startswith("timeout")
                  else "limit-requeued" if s.startswith("limit")
                  else "other")
        status_counts[bucket] += 1
        m = tag_re.search(e["idea"])
        tag = m.group(1).strip() if m else "untagged"
        cat_total[tag] += 1
        if e["status"] == "ok":
            cat_ok[tag] += 1
        m2 = proj_re.search(e["idea"])
        proj = m2.group(1) if m2 else "misc"
        proj_total[proj] += 1
        if e["status"] == "ok":
            proj_ok[proj] += 1

    ok_count = status_counts.get("ok", 0)
    rate = ok_count / total * 100 if total else 0.0

    print(_c("Historical run analytics", "1"))
    print()
    print(f"  Total runs      : {_c(str(total), '1')}")
    print(f"  Successful      : {_c(str(ok_count), '32')}  ({_pct_color(rate)} success rate)")
    print()
    print(_c("  Status breakdown", "1"))
    for status, count in sorted(status_counts.items(), key=lambda x: -x[1]):
        bar = _bar(count, total, width=10)
        pct = count / total * 100
        code = "32" if status == "ok" else ("31" if status in ("failed", "timeout-gaveup") else "33")
        print(f"    {_c(status, code):<30} {count:4d}  {bar}  {pct:.0f}%")
    print()
    print(_c("  Success rate by category", "1"))
    for tag, t in sorted(cat_total.items(), key=lambda x: -x[1])[:10]:
        ok = cat_ok.get(tag, 0)
        r = ok / t * 100 if t else 0.0
        bar = _bar(ok, t, width=10)
        print(f"    {tag:<25}  {ok:3d}/{t:3d}  {bar}  {r:.0f}%")
    print()
    print(_c("  Top projects by run count", "1"))
    for proj, t in proj_total.most_common(10):
        ok = proj_ok.get(proj, 0)
        r = ok / t * 100 if t else 0.0
        bar = _bar(ok, t, width=10)
        print(f"    {proj:<25}  {ok:3d}/{t:3d}  {bar}  {r:.0f}%")

    # Timeline — last 14 days
    import datetime as _dt
    from collections import defaultdict as _dd
    daily_total: dict[str, int] = _dd(int)
    daily_ok: dict[str, int] = _dd(int)
    for e in entries:
        day = e["ts"][:10]
        daily_total[day] += 1
        if e["status"] == "ok":
            daily_ok[day] += 1
    today = _dt.date.today()
    days14 = [(today - _dt.timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    max_t = max((daily_total.get(d, 0) for d in days14), default=1) or 1
    print()
    print(_c("  Completion timeline — last 14 days", "1"))
    print(f"    {'Date':<12}  {'ok/total':>10}  Chart (each █ ≈ 1 run)")
    for d in days14:
        t = daily_total.get(d, 0)
        ok = daily_ok.get(d, 0)
        bar_len = max(0, min(20, round(t / max_t * 20))) if max_t else 0
        ok_len = max(0, min(bar_len, round(ok / max_t * 20))) if max_t else 0
        other_len = bar_len - ok_len
        bar_str = _c("█" * ok_len, "32") + _c("░" * other_len, "33")
        suffix = " ◀ today" if d == today.isoformat() else ""
        lbl = _c(d, "1") if d == today.isoformat() else d
        print(f"    {lbl:<12}  {ok:3d}/{t:<5d}  {bar_str}{_c(suffix, '33')}")


def build_archive_index() -> list[dict]:
    """Enrich ideas_done.txt entries into searchable run records keyed by
    project, idea slug, and date.

    Each record carries the raw fields plus: date (YYYY-MM-DD), project, tag,
    slug (taken from the run-dir name), and whether the run dir still exists on
    disk. The run-dir name is "YYYYMMDD-HHMMSS-slug[-N]", so the slug is the
    remainder after the date/time prefix."""
    records = []
    for e in parse_done_entries():
        idea, dir_name = e["idea"], e["dir"]
        m = PROJECT_RE.search(idea)
        project = m.group(1) if m else "misc"
        m2 = IDEA_TAG_RE.search(idea)
        tag = m2.group(1).strip() if m2 else "untagged"
        parts = dir_name.split("-", 2)
        slug = parts[2] if len(parts) == 3 else dir_name
        records.append({
            "ts": e["ts"],
            "date": e["ts"][:10],
            "status": e["status"],
            "idea": idea,
            "project": project,
            "tag": tag,
            "dir": dir_name,
            "slug": slug,
            "exists": (RUNS_DIR / dir_name).is_dir(),
        })
    return records


def search_archive(records: list[dict], *, project: "str | None" = None,
                   slug: "str | None" = None, date: "str | None" = None,
                   status: "str | None" = None, text: "str | None" = None) -> list[dict]:
    """Filter archive records. project/slug/text are case-insensitive substring
    matches; date and status are case-insensitive prefix matches (so date="2026-06"
    matches a whole month and status="timeout" matches every timeout variant)."""
    def match(r: dict) -> bool:
        if project and project.lower() not in r["project"].lower():
            return False
        if slug and slug.lower() not in r["slug"].lower():
            return False
        if date and not r["date"].startswith(date):
            return False
        if status and not r["status"].lower().startswith(status.lower()):
            return False
        if text:
            hay = f"{r['idea']} {r['slug']} {r['project']}".lower()
            if text.lower() not in hay:
                return False
        return True
    return [r for r in records if match(r)]


_ARCHIVE_USAGE = (
    "Usage: archive [QUERY ...] [--project NAME] [--slug TEXT] [--date PREFIX]\n"
    "               [--status PREFIX] [--limit N | --all] [--json]\n"
    "  Search historical runs (from ideas_done.txt) keyed by project, idea slug,\n"
    "  and date. QUERY is free text matched against the idea, slug, and project.\n"
    "  --date takes a prefix, e.g. 2026-06 (a month) or 2026-06-12 (a day).\n"
    "  --status takes a prefix, e.g. ok, exit, timeout, limit.\n"
    "  Results are newest-first; default limit is 20 (--all shows everything)."
)


def cmd_archive() -> None:
    """Search the archive of historical runs by project, idea slug, and date."""
    args = sys.argv[2:]
    if args and args[0] in ("-h", "--help"):
        print(_ARCHIVE_USAGE)
        return

    filt: dict[str, "str | None"] = {"project": None, "slug": None,
                                     "date": None, "status": None}
    as_json = False
    limit = 20
    query_parts: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--project", "--slug", "--date", "--status"):
            i += 1
            if i >= len(args):
                print(f"{a}: a value is required.\n{_ARCHIVE_USAGE}")
                sys.exit(2)
            filt[a[2:]] = args[i]
        elif a == "--limit":
            i += 1
            if i >= len(args) or not args[i].isdigit():
                print(f"--limit: a non-negative number is required.\n{_ARCHIVE_USAGE}")
                sys.exit(2)
            limit = int(args[i])
        elif a == "--all":
            limit = 0
        elif a == "--json":
            as_json = True
        elif a.startswith("--"):
            print(f"Unknown option: {a}\n{_ARCHIVE_USAGE}")
            sys.exit(2)
        else:
            query_parts.append(a)
        i += 1

    text = " ".join(query_parts) or None
    records = build_archive_index()
    results = search_archive(records, text=text, **filt)
    results.sort(key=lambda r: r["ts"], reverse=True)
    shown = results if limit == 0 else results[:limit]

    if as_json:
        print(json.dumps(shown, indent=2))
        return

    if not records:
        print("No historical runs found in ideas_done.txt.")
        return
    if not results:
        print("No runs match the given filters.")
        return

    total = len(results)
    header = f"Run archive — {total} match" + ("" if total == 1 else "es")
    if len(shown) < total:
        header += f", showing {len(shown)}"
    print(_c(header, "1"))
    print()
    for r in shown:
        code = ("32" if r["status"] == "ok"
                else "31" if r["status"].startswith(("exit-", "timeout-gaveup"))
                else "33")
        missing = "" if r["exists"] else _c(" (run dir gone)", "2")
        print(f"  {_c(r['date'], '36')}  {_c(r['status'], code):<22} "
              f"{_c(r['project'], '1')}  {r['slug']}{missing}")
        print(f"      {r['idea']}")
    if len(shown) < total:
        print()
        print(_c(f"  … {total - len(shown)} more. Narrow with filters "
                 "or raise --limit (or --all).", "2"))


_BUNDLE_USAGE = (
    "Usage: bundle [DIR ...] [--latest] [--all] [--missing]\n"
    "  (Re)build the per-run artifact bundle (<run>/" + BUNDLE_NAME + ") for one or\n"
    "  more run directories. Each bundle zips the run's prompt, transcript(s),\n"
    "  error log(s), replay.cast, and a bundle_meta.json sidecar.\n\n"
    "  DIR ...     One or more run-dir names (or paths) under runs/.\n"
    "  --latest    Bundle the most recently modified run directory.\n"
    "  --all       Bundle every run directory under runs/.\n"
    "  --missing   With --all, only run dirs that have no bundle yet.\n\n"
    "  Idea text and status are recovered from ideas_done.txt when available\n"
    "  (else an existing bundle_meta.json, else left unknown). Bundling here is\n"
    "  forced, so it runs even when BUNDLE_ARTIFACTS=0."
)


def _bundle_context(run_dir: Path, index: dict) -> "tuple[str, str]":
    """Recover (idea, status) for a run dir to stamp into its bundle metadata,
    preferring ideas_done.txt, then a prior bundle_meta.json, then unknowns."""
    rec = index.get(run_dir.name)
    if rec:
        return rec["idea"], rec["status"]
    meta_path = run_dir / BUNDLE_META_FILENAME
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text())
            return meta.get("idea") or "(unknown)", meta.get("status") or "unknown"
        except (OSError, ValueError):
            pass
    return "(unknown)", "unknown"


def cmd_bundle() -> None:
    """(Re)build the artifact bundle for one or more existing run directories."""
    args = sys.argv[2:]
    if args and args[0] in ("-h", "--help"):
        print(_BUNDLE_USAGE)
        return

    names: list[str] = []
    latest = want_all = only_missing = False
    for a in args:
        if a == "--latest":
            latest = True
        elif a == "--all":
            want_all = True
        elif a == "--missing":
            only_missing = True
        elif a.startswith("--"):
            print(f"Unknown option: {a}\n{_BUNDLE_USAGE}")
            sys.exit(2)
        else:
            names.append(a)

    if not (names or latest or want_all):
        print(_BUNDLE_USAGE)
        sys.exit(2)

    if not RUNS_DIR.is_dir():
        print("No runs directory yet; nothing to bundle.")
        return
    all_dirs = sorted((p for p in RUNS_DIR.iterdir() if p.is_dir()), key=lambda p: p.name)

    targets: list[Path] = []
    if want_all:
        targets.extend(all_dirs)
    if latest:
        recent = max(all_dirs, key=lambda p: p.stat().st_mtime, default=None)
        if recent is not None:
            targets.append(recent)
    for n in names:
        # Accept a bare run-dir name or a path (absolute or relative to cwd/runs).
        cand = Path(n)
        run_dir = cand if cand.is_dir() else RUNS_DIR / Path(n).name
        if not run_dir.is_dir():
            print(_c(f"  skip {n}: not a run directory", "33"))
            continue
        targets.append(run_dir)

    # De-dupe while preserving order, then optionally drop already-bundled dirs.
    seen: set[str] = set()
    ordered = [d for d in targets if not (d.name in seen or seen.add(d.name))]
    if only_missing:
        ordered = [d for d in ordered if not (d / BUNDLE_NAME).exists()]

    if not ordered:
        print("Nothing to bundle.")
        return

    index = {r["dir"]: r for r in build_archive_index()}
    built = 0
    for run_dir in ordered:
        idea, status = _bundle_context(run_dir, index)
        if bundle_run_artifacts(run_dir, idea, None, status, force=True) is not None:
            built += 1
    print(_c(f"Bundled {built}/{len(ordered)} run director"
             f"{'y' if len(ordered) == 1 else 'ies'}.", "1"))


def cmd_notify_test() -> None:
    """Send a test run-completion notification to verify webhook wiring."""
    if not WEBHOOK_URL:
        print("WEBHOOK_URL is not set; nothing to notify. "
              "Set WEBHOOK_URL to a webhook or Slack incoming-webhook URL.")
        sys.exit(1)
    if "hooks.slack.com" in WEBHOOK_URL:
        kind = "Slack"
    elif "discord.com/api/webhooks" in WEBHOOK_URL or "discordapp.com/api/webhooks" in WEBHOOK_URL:
        kind = "Discord webhook"
    else:
        kind = "generic webhook"
    print(f"Sending test notification to {kind}: {WEBHOOK_URL}")
    sent = notify_run_complete("claude", "Test notification from last_second_usage",
                               "ok", RUNS_DIR / "test-run")
    if sent:
        print("Test notification sent.")
    else:
        print("Test notification was not sent (see log above).")
        sys.exit(1)


def cmd_datadog_test() -> None:
    """Push a snapshot of the current metrics to Datadog to verify wiring."""
    if not DATADOG_API_KEY:
        print("DATADOG_API_KEY is not set; nothing to export. "
              "Set DATADOG_API_KEY (and optionally DATADOG_SITE) to enable Datadog metrics.")
        sys.exit(1)
    print(f"Exporting metrics to Datadog (site={DATADOG_SITE}, "
          f"prefix={DATADOG_METRIC_PREFIX})...")
    # Report whatever the live Claude window shows, plus a sample run count, so a
    # successful test puts every metric name on the dashboard at least once.
    minutes_left, percent, active = get_window()
    active_tokens = active.get("totalTokens") if isinstance(active, dict) else None
    sent_window = dd_emit_window("claude", minutes_left, percent,
                                 active_tokens, len(pending_ideas()))
    sent_run = dd_emit_run("claude", "ok")
    if sent_window or sent_run:
        print("Test metrics submitted. Look for "
              f"`{DATADOG_METRIC_PREFIX}.*` in Datadog Metrics Explorer "
              "(may take ~1 min to appear).")
    else:
        print("No metrics were accepted (see log above). Check the API key/site.")
        sys.exit(1)


def _estimate_tokens(text: str) -> int:
    """Rough input-token estimate: ~4 characters per token (English prose heuristic)."""
    return max(1, len(text) // 4)


def cmd_run_one(provider_name: str = "claude", dry_run: bool = False) -> None:
    provider = provider_by_name(provider_name)
    if dry_run:
        ideas = pending_ideas()
        idea = ideas[0] if ideas else None
        if idea is None:
            print("No pending ideas in ideas.txt")
            sys.exit(1)
        clean_idea, idea_cap = parse_idea_runtime(idea)
        prompt = IDEA_PROMPT.format(idea=clean_idea)
        est_tokens = _estimate_tokens(prompt)
        budget = min(IDEA_TIMEOUT, idea_cap) if idea_cap else IDEA_TIMEOUT
        cap_note = f"  {_c(f'[idea cap: {idea_cap}s]', '36')}" if idea_cap else ""
        print(_c("Dry-run: run-one (no idea will be executed)", "1"))
        print()
        print(f"  Provider      : {_c(provider.label, '36')} ({provider.name})")
        print(f"  Idea          : {clean_idea}")
        print(f"  Time budget   : {budget}s{cap_note}")
        print(f"  Prompt length : {len(prompt):,} chars")
        print(f"  Est. input    : ~{est_tokens:,} tokens (prompt only; ≈ 4 chars/token)")
        return
    idea = pop_idea()
    if idea is None:
        print("No pending ideas in ideas.txt")
        sys.exit(1)
    run_idea(provider, idea, IDEA_TIMEOUT)


# ---------- Discord bot control ----------

DISCORD_HELP_LINES = [
    "**last_second_usage — Discord control**",
    f"`{DISCORD_PREFIX}status`   window status for every provider + pending ideas",
    f"`{DISCORD_PREFIX}plan`     dry-run: which ideas would run now",
    f"`{DISCORD_PREFIX}ideas`    list the pending idea queue",
    f"`{DISCORD_PREFIX}add <idea>`  append an idea to the bottom of the queue",
    f"`{DISCORD_PREFIX}pause` / `{DISCORD_PREFIX}resume`  hold / release the queue",
    f"`{DISCORD_PREFIX}check`    run one trigger evaluation now",
    f"`{DISCORD_PREFIX}stats`    historical run analytics",
    f"`{DISCORD_PREFIX}run [claude|copilot]`  force-run the next idea now",
    f"`{DISCORD_PREFIX}help`     this message",
]


def _capture_text(func, *args, **kwargs) -> str:
    """Run a cmd_* function and capture what it prints to stdout as a string.

    Color is already auto-disabled when stdout is not a TTY, so captured text is
    plain. Lets the Discord bot reuse the exact CLI command bodies verbatim."""
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        func(*args, **kwargs)
    return buf.getvalue().rstrip() or "(no output)"


def handle_discord_command(name: str, arg: str = "") -> str:
    """Map a parsed Discord command (name + remaining text) to a reply string.

    Pure and side-effect-bounded to the same operations the CLI exposes, so it is
    unit-testable without a live gateway connection. Unknown commands return a
    hint rather than raising."""
    name = name.lower().lstrip(DISCORD_PREFIX)
    arg = arg.strip()
    if name in ("status", "s"):
        return _capture_text(cmd_status)
    if name == "plan":
        return _capture_text(cmd_plan)
    if name in ("ideas", "queue", "q"):
        ideas = pending_ideas()
        if not ideas:
            return "Idea queue is empty."
        listed = "\n".join(f"{i}. {idea}" for i, idea in enumerate(ideas, 1))
        return f"Pending ideas ({len(ideas)}):\n{listed}"
    if name == "add":
        if not arg:
            return f"Usage: `{DISCORD_PREFIX}add <idea text>`"
        requeue_idea_bottom(arg)
        return f"Added to the bottom of the queue:\n{arg}"
    if name == "pause":
        return _capture_text(cmd_pause)
    if name == "resume":
        return _capture_text(cmd_resume)
    if name == "stats":
        return _capture_text(cmd_stats)
    if name == "check":
        out = _capture_text(cmd_check)
        return out if out and out != "(no output)" else "Check complete (nothing fired)."
    if name in ("run", "run-one"):
        provider = arg or "claude"
        if provider not in ("claude", "copilot"):
            return f"Unknown provider {provider!r}; use `claude` or `copilot`."
        if not pending_ideas():
            return "No pending ideas in the queue."
        out = _capture_text(cmd_run_one, provider)
        return f"Run started on {provider}.\n{out}" if out != "(no output)" else f"Run started on {provider}."
    if name in ("help", "?", "commands"):
        return "\n".join(DISCORD_HELP_LINES)
    return f"Unknown command {name!r}. Try `{DISCORD_PREFIX}help`."


def _discord_authorized(channel_id: str, user_id: str) -> bool:
    """Whether a message from this channel/user is allowed to control runs.

    Empty allow-lists mean "unrestricted on that dimension"; configuring either
    DISCORD_CHANNEL_ID or DISCORD_ALLOWED_USERS narrows access accordingly."""
    if DISCORD_CHANNEL_ID and str(channel_id) != DISCORD_CHANNEL_ID:
        return False
    if DISCORD_ALLOWED_USERS and str(user_id) not in DISCORD_ALLOWED_USERS:
        return False
    return True


def _discord_chunks(text: str, limit: int = 1900) -> "list[str]":
    """Split a reply into Discord-safe code-block chunks (2000-char hard cap)."""
    chunks = []
    for i in range(0, max(len(text), 1), limit):
        chunks.append("```\n" + text[i:i + limit] + "\n```")
    return chunks


def cmd_discord() -> None:
    """Run the Discord control bot (blocks until interrupted).

    Listens for `<prefix>command` messages in allowed channels and replies with
    the output of the matching CLI command. Long-running commands (check / run)
    execute in a worker thread so the gateway heartbeat is never blocked."""
    if not DISCORD_BOT_TOKEN:
        print("DISCORD_BOT_TOKEN is not set. To control runs from Discord:\n"
              "  1. Create a bot at https://discord.com/developers/applications\n"
              "     and enable the 'Message Content Intent' under its Bot settings.\n"
              "  2. Invite it to your server with the 'Send Messages' permission.\n"
              "  3. export DISCORD_BOT_TOKEN=<token>   (optionally DISCORD_CHANNEL_ID,\n"
              "     DISCORD_ALLOWED_USERS, DISCORD_PREFIX) and re-run `discord`.\n"
              f"  Commands use the `{DISCORD_PREFIX}` prefix; send `{DISCORD_PREFIX}help` once connected.")
        sys.exit(1)
    try:
        import discord
    except ImportError:
        print("The Discord bot needs the 'discord.py' package, which is not installed.\n"
              "  Install it with:  pip install discord.py\n"
              "(A Discord *webhook* URL in WEBHOOK_URL works without this package — it\n"
              " posts run-completion messages but cannot accept commands.)")
        sys.exit(1)

    import asyncio

    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)

    @client.event
    async def on_ready():
        log(f"Discord bot connected as {client.user}. Prefix: {DISCORD_PREFIX!r}. "
            f"Send {DISCORD_PREFIX}help in an allowed channel.")

    @client.event
    async def on_message(message):
        if message.author == client.user or message.author.bot:
            return
        content = (message.content or "").strip()
        if not content.startswith(DISCORD_PREFIX):
            return
        if not _discord_authorized(message.channel.id, message.author.id):
            return
        body = content[len(DISCORD_PREFIX):].strip()
        if not body:
            return
        parts = body.split(maxsplit=1)
        name, arg = parts[0], (parts[1] if len(parts) > 1 else "")
        loop = asyncio.get_running_loop()
        try:
            reply = await loop.run_in_executor(None, handle_discord_command, name, arg)
        except Exception as e:  # never let one bad command kill the bot
            reply = f"Command failed: {e}"
        for chunk in _discord_chunks(reply):
            await message.channel.send(chunk)

    log("Starting Discord bot. Ctrl+C to stop.")
    client.run(DISCORD_BOT_TOKEN)


def _pop_flag_value(argv: list, flag: str) -> "str | None":
    """Remove `--flag value` or `--flag=value` from argv (in place), return value."""
    for i, a in enumerate(argv):
        if a == flag:
            if i + 1 < len(argv):
                val = argv[i + 1]
                del argv[i:i + 2]
                return val
            del argv[i]
            return None
        if a.startswith(flag + "="):
            val = a.split("=", 1)[1]
            del argv[i]
            return val
    return None


def main() -> None:
    global CLAUDE_MODEL, COPILOT_MODEL
    # A `--model <name>` flag anywhere in the args pins the model for this run
    # (both providers), overriding CLAUDE_MODEL/COPILOT_MODEL. Strip it before the
    # positional command parsing below ever sees it.
    _rest = sys.argv[1:]
    _model = _pop_flag_value(_rest, "--model")
    if _model is not None:
        CLAUDE_MODEL = _model
        COPILOT_MODEL = _model
        sys.argv = [sys.argv[0], *_rest]

    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        cmd_status()
    elif cmd == "check":
        sys.exit(0 if cmd_check() else 1)
    elif cmd == "watch":
        cmd_watch()
    elif cmd == "run-one":
        _args = sys.argv[2:]
        _dry = "--dry-run" in _args
        _pos = [a for a in _args if not a.startswith("--")]
        cmd_run_one(_pos[0] if _pos else "claude", dry_run=_dry)
    elif cmd == "pause":
        cmd_pause()
    elif cmd == "resume":
        cmd_resume()
    elif cmd == "prioritize":
        cmd_prioritize()
    elif cmd == "generate":
        cmd_generate()
    elif cmd == "stats":
        cmd_stats()
    elif cmd == "archive":
        cmd_archive()
    elif cmd == "bundle":
        cmd_bundle()
    elif cmd == "plan":
        cmd_plan()
    elif cmd == "validate":
        sys.exit(0 if cmd_validate() else 1)
    elif cmd == "notify-test":
        cmd_notify_test()
    elif cmd == "datadog-test":
        cmd_datadog_test()
    elif cmd == "copilot-usage":
        cmd_copilot_usage()
    elif cmd == "discord":
        cmd_discord()
    elif cmd == "presets":
        cmd_presets()
    elif cmd == "list":
        sys.exit(cmd_list(sys.argv[2:]))
    elif cmd == "add":
        sys.exit(cmd_add(sys.argv[2:]))
    elif cmd == "park":
        sys.exit(cmd_park(sys.argv[2:]))
    elif cmd == "retry":
        sys.exit(cmd_retry(sys.argv[2:]))
    elif cmd == "report":
        sys.exit(cmd_report(sys.argv[2:]))
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
