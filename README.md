# last_second_usage

Don't let leftover Claude Code quota expire. Claude Code meters subscription
usage in rolling **5-hour blocks**; when a block resets, unused allotment is
gone. This tool watches the active block and, in the final minutes before the
reset, feeds queued ideas to headless Claude Code (`claude -p`) — but only if
you haven't already used most of your allotment.

**Trigger:** `minutes_left <= 10` **and** `usage < 95%` **and** ideas pending.

## How it measures usage

- Window timing + token counts come from [`ccusage`](https://github.com/ryoppippi/ccusage)
  (run via `npx`, no install needed) — it reads your local Claude Code
  transcript files in `~/.claude/projects/`.
- Your plan's real limit is opaque, so the percent is estimated against your
  **largest completed historical block** (33 blocks of history available).
  Set `TOKEN_LIMIT=<number>` to pin it explicitly.

## Usage

```bash
cd last_second_usage

python3 last_second.py status    # window status + pending ideas
python3 last_second.py check     # evaluate once; run ideas if triggered
python3 last_second.py watch     # poll every 60s (leave running in a terminal)
python3 last_second.py run-one   # force-run the next idea now (testing)
```

Add ideas by appending lines to `ideas.txt` (top idea runs first). Each run:

1. Pops the next idea from `ideas.txt`
2. Creates `runs/<timestamp>-<slug>/` and runs `claude -p` there with a
   build-this-idea prompt (asks for a `SUMMARY.md` in each run)
3. Saves the transcript to `claude_output.md` and logs the result to
   `ideas_done.txt`
4. Re-checks the window and keeps going until the reset passes, usage hits
   95%, or the queue is empty

## Configuration (env vars)

| Var | Default | Meaning |
|---|---|---|
| `THRESHOLD_MINUTES` | `10` | Activate when ≤ this many minutes remain |
| `MAX_USAGE_PERCENT` | `95` | Don't spend if usage is already ≥ this |
| `TOKEN_LIMIT` | `auto` | Block allotment; `auto` = largest past block |
| `IDEA_TIMEOUT` | `540` | Max seconds per idea (also capped by time left) |
| `CHECK_INTERVAL` | `60` | Watch-mode poll interval (seconds) |
| `CLAUDE_FLAGS` | `--permission-mode acceptEdits` | Extra flags for `claude -p` |

For fully autonomous runs (letting ideas execute shell commands without
prompts) set `CLAUDE_FLAGS="--dangerously-skip-permissions"` — runs happen in
fresh scratch dirs under `runs/`, but understand the risk before enabling it.

## Run it automatically

Watch mode is simplest: keep `python3 last_second.py watch` in a terminal
(or tmux). Or cron it every 5 minutes:

```cron
*/5 * * * * cd /home/john/fable5/last_second_usage && /usr/bin/python3 last_second.py check >> watch.log 2>&1
```
