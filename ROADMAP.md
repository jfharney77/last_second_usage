# Roadmap

Open work, triaged from the five critique specs, the architectural review,
and the September improvement spec. The source documents are kept in
`docs/archive/`. Items are ordered by what they risk: money first, then data,
then usefulness.

## P1: spending and safety

### Stop idea generation from billing the paid API
Source: `docs/archive/CRITIQUE_SPEC_3.md`. Status: open.

`generate_ideas_llm` calls the Anthropic Messages API with `ANTHROPIC_API_KEY`
whenever the suggestion pool drops below three unused ideas. That is metered
per-token billing, separate from the subscription quota this tool exists to
use, and it is not documented. It also hardcodes `claude-3-5-sonnet-20241022`
and feeds raw done-log lines as history.

- Add `LLM_IDEAS_ENABLED` (default `0`); never call the API unless it is `1`.
- Add `LLM_IDEAS_MODEL`, defaulting to `CLAUDE_MODEL`.
- Make `AUTO_GENERATION_MIN` an env var; pass `completed_ideas()` as history.
- Document all three in the README table; test that the default never calls the API.

### Size parallel batches by remaining usage headroom
Source: `docs/archive/CRITIQUE_SPEC_5.md`. Status: partly addressed.

Usage is measured before and after a concurrent batch, never during it, so
`MAX_PARALLEL_IDEAS=4` can carry usage past `MAX_USAGE_PERCENT`. Since
September a batch can no longer exceed `MAX_IDEAS_PER_BLOCK`, which bounds the
overshoot but does not size it. Remaining: estimate per-idea cost from run
records (`.run_records.jsonl` now has tokens per run) and cap the batch so
projected usage stays under the ceiling.

### Pin `ccusage`
Source: architectural review, P2. Status: open.

`npx -y ccusage@latest` follows upstream. A schema change now fails closed (no
launches, `status` shows the fault) instead of misreading usage, but it still
stops the tool until someone notices. Pin a known-good version.

## P2: queue integrity

### Cross-process locking
Source: `docs/archive/CRITIQUE_SPEC_2.md`, architectural review P2. Status: open.

`_FILE_LOCK` is a `threading.RLock`, so `watch`, a cron `check`, and the
Discord bot can pop the same idea at once. The `ideas/` store writes each file
atomically, which prevents truncated files but not double pops. Add an
`fcntl.flock` on a `.queue.lock` around pop, requeue, and `mark_done`.

### Recover ideas stuck in `running`
Source: September spec, item 3 follow-up. Status: open.

A crash between pop and `mark_done` leaves an idea `running` in `ideas/`.
`retry ID` fixes one by hand; `check` should reset `running` ideas whose run
started more than `IDEA_TIMEOUT` ago.

### Move the remaining `ideas.txt` writers onto the store
Source: September spec, item 3 follow-up. Status: open.

`prioritize`, `presets`, auto-generation, the Discord `add` command, and the
dashboard still write `ideas.txt`. Those lines are absorbed into `ideas/` on the
next read, so nothing is lost, but reordering with `prioritize` or the dashboard
drag-and-drop has no effect on the store's `order` field.

## P3: usefulness

### Route ideas to their project directory
Source: `docs/archive/CRITIQUE_SPEC.md`. Status: superseded in part.

Ideas used to run in empty scratch directories. Since September every idea
must declare `dir` and `goal` and runs in that directory, which is the
in-place outcome the critique asked for. Still open: most ideas are phrased
"For the X project: ...", so a `PROJECT_DIRS=name:/path,...` map could fill
`dir` automatically for new and parked ideas.

### Make `prioritize` actually reorder
Source: `docs/archive/CRITIQUE_SPEC_4.md`. Status: open.

`score_idea` only recognises category tags such as `[Polish]`. Ideas without
them score 0, the stable sort returns the same order, and the command still
reports "Reordered". Score imperative verbs too, and refuse to write when every
score is zero.

### Give migrated ideas a target
Status: open.

The 22 failed or parked ideas migrated from the old lists have no `dir` or
`goal`. `last_second.py list --status failed` and `--status parked` show them;
`retry ID --dir PATH --goal TEXT` puts one back in the queue.
