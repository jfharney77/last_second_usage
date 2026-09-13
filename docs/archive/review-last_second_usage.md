# Architectural Review — `last_second_usage`

> Scope note: This is the only project under `/home/john/fable5` that this
> session could read. The harness restricts all file and shell access to the
> current working directory (`/home/john/fable5/last_second_usage`); both the
> main agent and spawned subagents are blocked from listing or reading sibling
> projects such as `context_window`, `d_website`, `slides2video`, etc. (verified
> — every `ls`/`find`/`Read` against those paths returns a hard "may only access
> the allowed working directory" error). Reviews of those projects could not be
> produced. See `SUMMARY.md` for details.

---

## 1. Purpose

`last_second_usage` solves a narrow, real problem for Claude Code subscribers.
Claude Code meters usage in **rolling 5-hour blocks**; any allotment unused when
a block resets is forfeited. This tool watches the active block and, in the
final minutes before it resets — and only if a large fraction of the allotment
is still unspent — feeds queued "ideas" to headless Claude Code (`claude -p`) so
the otherwise-wasted quota produces something useful. A companion FastAPI web
app browses the resulting run history.

It is essentially an **opportunistic batch scheduler** with a domain-specific
trigger: "time almost up AND budget remaining AND work queued."

## 2. Overall Architecture

Two cooperating but decoupled programs sharing a filesystem-as-database:

1. **`last_second.py`** — a single-file CLI (no third-party deps) with four
   subcommands: `status`, `check`, `watch`, `run-one`. It is the *producer*: it
   polls the usage window via `ccusage`, pops ideas from `ideas.txt`, runs each
   through `claude -p` inside a fresh `runs/<timestamp>-<slug>/` directory, and
   appends an audit line to `ideas_done.txt`.

2. **`webapp/app.py`** — a small FastAPI service (~160 lines) plus one static
   `index.html` SPA. It is a read-only *consumer*: it parses `ideas_done.txt`,
   walks `runs/`, and serves a dashboard of past runs, pending ideas, and the
   tail of `watch.log`.

The decoupling is the system's best architectural decision. There is **no
database, no message queue, no shared in-process state** — the on-disk artifacts
(`ideas.txt`, `ideas_done.txt`, `runs/`, `watch.log`) are the single source of
truth, and each program touches them independently. The CLI never needs the web
app and vice versa; either can be absent. For a personal utility this is exactly
the right amount of structure.

## 3. Key Components

**Tool resolution (`find_tool`)** — A small but thoughtful helper. Cron runs
with a minimal `PATH`, so `npx`/`claude` installed under nvm
(`~/.nvm/versions/node/*/bin`) would not be found. `find_tool` falls back to a
glob over nvm versions and picks the newest. This directly anticipates the
documented cron deployment and is the kind of detail that separates a script
that works on the author's interactive shell from one that survives unattended.

**Window measurement (`get_window`)** — Shells out to `ccusage blocks --json`,
finds the `isActive` block, computes `minutes_left` from `endTime`, and
estimates `percent` used against either a pinned `TOKEN_LIMIT` or the largest
completed historical block. Returns `(None, None, None)` when no block is active
— a clean "nothing at risk, nothing to do" sentinel.

**Idea queue (`pending_ideas`/`pop_idea`/`requeue_idea`/`mark_done`)** — A
text-file queue. `pop_idea` removes the first non-comment, non-blank line,
preserving comments. `requeue_idea` pushes an idea back to the very top when a
session limit aborts a run. `mark_done` appends a timestamped, status-tagged
audit line that the web app later parses.

**Run execution (`run_idea`)** — Creates the run dir, invokes `claude -p` with
the build-this-idea prompt and configurable flags, captures stdout to
`claude_output.md` and stderr to `claude_error.log`, and classifies the outcome
(`ok`, `exit-N`, `timeout`, `limit-requeued`). The session-limit detection via
`LIMIT_PATTERN` regex is what makes the requeue logic possible.

**Trigger loop (`cmd_check`)** — The core control logic: while time is below
threshold and usage below the cap and ideas remain, run the next idea, then
**re-measure the window** before deciding to continue. Re-measuring is correct —
each run consumes both time and budget, so the loop must not act on stale
numbers.

**Web layer** — `parse_done_file` (regex over the audit log), `detect_provider`
(presence of `claude_output.md` vs `copilot_output.md`), `list_run_files`
(recursive walk, skipping `__pycache__`), and four JSON endpoints plus a static
index. The SPA polls every 30s and renders runs, a detail pane, pending ideas,
and the log tail, with client-side provider/status filtering.

## 4. Data & Control Flow

```
ideas.txt ──pop──► cmd_check ──run_idea──► runs/<ts>-<slug>/claude_output.md
   ▲   │                │                          │
   │ requeue            │ mark_done                │
   └───┘                ▼                          ▼
                  ideas_done.txt ◄────────── (audit line)
                        │
   webapp: parse_done_file + walk runs/ ──► /api/* ──► index.html SPA
```

Control flow in `watch` mode: `cmd_watch` loops forever, calling `cmd_check`
every `CHECK_INTERVAL` seconds, swallowing exceptions so a transient `ccusage`
failure doesn't kill the watcher. `cmd_check` itself contains the inner
budget-draining loop. The web app is purely request-driven and stateless between
requests.

## 5. External Dependencies

- **`ccusage`** (via `npx -y ccusage@latest`) — the usage oracle. Pulling
  `@latest` on every invocation is convenient but means an upstream JSON-shape
  change could silently break `get_window` (it reads `blocks`, `isActive`,
  `endTime`, `totalTokens`, `isGap`). A pinned version would be safer for an
  unattended cron job.
- **`claude` CLI** — the worker. Invoked headless with `-p`.
- **`fastapi` + `uvicorn`** — web layer. Notably there is **no
  `requirements.txt`, `pyproject.toml`, or pinned versions** anywhere in the
  repo, so the web app's dependencies are undocumented and unreproducible.
- **Node/nvm** — implied by `npx`; handled gracefully by `find_tool`.

## 6. Code-Quality Observations (Positive)

- **Excellent docstrings.** The module docstring in `last_second.py` documents
  every env var, the trigger semantics, and even the WSL keep-awake guard
  rationale. This is well above typical script hygiene.
- **Security-conscious web layer.** `safe_run_dir` validates run names against
  `[A-Za-z0-9._-]+` (blocking path traversal), the server binds to `127.0.0.1`
  only, `read_text_capped` bounds response size at 200 KB, and `/api/log` clamps
  `lines` to `[1, 2000]`. Client-side, every interpolated value passes through
  `esc()` and transcripts render inside `<pre>` — so stored content from
  arbitrary idea runs cannot inject script. This is genuinely careful for a
  personal tool.
- **Sensible failure handling.** The watcher survives transient errors; the
  limit-requeue path avoids losing an idea when the plan caps out; the budget
  per idea is capped by *both* `IDEA_TIMEOUT` and the actual minutes remaining.
- **Forward design without over-building.** The `PROVIDER_OUTPUTS` map and
  provider badges anticipate a Copilot runner without implementing speculative
  machinery now.

## 7. Risks & Bugs

1. **README/code default mismatch (documentation bug).** The README states the
   trigger is `minutes_left <= 10` and the config table lists
   `THRESHOLD_MINUTES` default `10`, but the code default is `45`
   (`last_second.py:56`). The module docstring *also* says `45`. A user reading
   the README will mis-predict when the tool fires. Pick one and reconcile all
   three locations.

2. **Lost idea on timeout (behavioral bug).** In `run_idea`, a
   `TimeoutExpired` yields status `timeout`, the idea was already popped, and it
   is **not** requeued. So an idea that merely ran long is consumed and never
   retried, even though it may have produced nothing useful. Only
   `limit-requeued` requeues. Consider requeuing (or at least flagging) timeouts
   too, or making the policy explicit in docs.

3. **`percent == 0` when no history.** If there are no completed historical
   blocks and `TOKEN_LIMIT=auto`, `limit` is `0` and `percent` becomes `0.0`.
   The `percent >= MAX_USAGE_PERCENT` guard then never trips, so the tool will
   spend freely with no usage ceiling. On a brand-new account or fresh transcript
   dir this removes the safety cap silently. A guard ("if limit unknown, refuse
   to spend" or a warning) would be safer.

4. **`requeue_idea` ignores comment preservation.** `pop_idea` carefully
   preserves comment lines, but `requeue_idea` blindly prepends
   `idea + "\n" + existing`, placing the requeued idea *above* any leading
   comment header. Cosmetic, but inconsistent with the queue's stated contract.

5. **`@latest` dependency drift.** As noted, `ccusage@latest` is fetched every
   run; an upstream schema change breaks the trigger silently (the watcher would
   just log "check failed" forever and never spend quota — the failure mode is
   "does nothing," which is easy to miss).

6. **`/api/runs` cost.** `get_runs` calls `list_run_files` (a full `rglob`) for
   every run dir just to compute `file_count`, on every 30s poll. With many runs
   each containing a built mini-project, this is repeated full-tree walks. Fine
   today (35 dirs) but scales poorly.

7. **Error-log provider mismatch.** In `get_run`, the error field reads
   `claude_error.log` *or* `copilot_error.log` regardless of detected provider,
   so a future Copilot run with a stray `claude_error.log` would mis-attribute.
   Minor, and only relevant once the Copilot variant exists.

8. **No concurrency guard.** If both `watch` and a cron `check` run
   simultaneously (the README presents them as alternatives, but nothing
   prevents both), two processes could `pop_idea` and race on `ideas.txt`
   read-modify-write. A lockfile would make the two deployment modes safe to mix.

9. **`--dangerously-skip-permissions` is documented but unguarded.** This is by
   design and the README flags the risk, but runs execute in scratch dirs with
   *no* sandboxing of their own — an idea's generated code runs with the user's
   full privileges. Acceptable for a personal tool; worth a louder warning.

## 8. Prioritized Recommendations

**P1 — correctness & safety**
- Fix the README/docstring/code disagreement on `THRESHOLD_MINUTES` (10 vs 45).
  This is a one-line doc fix with outsized impact on user trust.
- Treat `limit == 0` (unknown allotment) as "do not spend," or require
  `TOKEN_LIMIT` to be set in that case. Closing the silent no-ceiling hole is
  the most important behavioral fix.
- Decide and document timeout policy; consider requeuing timeouts or recording
  them distinctly so long-but-valuable ideas aren't silently dropped.

**P2 — robustness for unattended operation**
- Pin `ccusage` to a known-good version (e.g. `ccusage@<x.y.z>`) and add a tiny
  schema sanity check so a breaking upstream change surfaces loudly instead of
  degrading to "never fires."
- Add a lockfile (`fcntl.flock` on a `runs/.lock` or `ideas.txt`) so `watch` and
  cron `check` can't race the queue.

**P3 — reproducibility & maintainability**
- Add a `requirements.txt`/`pyproject.toml` pinning `fastapi` and `uvicorn`
  (and noting the `ccusage`/`claude` external CLIs). Right now the web app's
  environment is undocumented.
- Add a handful of unit tests around the pure logic that's easy to get wrong and
  has no external deps: `slugify`, `parse_done_file`/`DONE_LINE`, `pop_idea`/
  `requeue_idea` round-trips, and `get_window`'s percent math (with `ccusage`
  output stubbed). These functions are already cleanly separable, so testing
  cost is low.

**P4 — polish & scale**
- Cache or precompute `file_count` (e.g. store it in the audit line at
  `mark_done` time) to avoid repeated `rglob` on every dashboard poll.
- Scope the error-log lookup in `get_run` to the detected provider.
- Make `requeue_idea` reuse the same comment-preserving write path as
  `pop_idea` for consistency.

## 9. Verdict

This is a tidy, well-documented, single-purpose personal utility that does one
clever thing and does it with noticeably more care than its size suggests —
cron-PATH resilience, a graceful "no active window" path, requeue-on-limit, a
hardened read-only dashboard, and thorough docstrings. The headline issues are
**documentation drift** (the 10-vs-45 trigger), a **silent loss of the usage
ceiling when allotment is unknown**, and the usual personal-project gaps:
**no dependency pinning and no tests**. None are hard to fix, and the clean
separation of pure functions makes the codebase very amenable to the suggested
hardening. Recommended next steps, in order: reconcile the trigger docs, close
the `limit == 0` spending hole, pin `ccusage`, and add a small test for the
queue and parsing logic.
</content>
</invoke>
