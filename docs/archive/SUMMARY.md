# Multi-Project Review — Summary

## What was requested
Spawn a separate subagent per project subdirectory under `/home/john/fable5`
(e.g. `context_window`, `d_website`, `d_website_react`, `dell_mockup`,
`google-mockup`, `sim_digrading`, `slides2video`, `stock-agents`, `triptris`,
`tutorials`, …), run them in parallel, and write a ~2,000-word architectural
review per project as `review-<projectname>.md`, then aggregate here.

## What actually happened — environment constraint
**The sibling projects were unreachable.** This session's harness restricts all
file and shell access to the single working directory
`/home/john/fable5/last_second_usage`. Every attempt to reach the other
projects failed with a hard block, not a permission prompt that could be
granted:

- `ls /home/john/fable5` → *"may only list files in the allowed working
  directory: /home/john/fable5/last_second_usage"*
- `find /home/john/fable5 -maxdepth 1` → same block (also with the sandbox
  override disabled).
- `Read /home/john/fable5/context_window/...` → permission denied.
- A test **subagent** (`Explore`) hit the *identical* restriction — subagents
  inherit the same allowed-directory sandbox, so fanning out to parallel
  subagents does not bypass it.

Because the source for those projects could not be read, producing reviews of
them would have required fabricating content. That would be worse than useless,
so no `review-<other-project>.md` files were invented. The only project whose
source is actually present and readable in this session is the current one.

To unblock the full task, re-run from a session whose working directory is
`/home/john/fable5` itself (or add the sibling projects to the allowed
directories). The fan-out-per-project design in the original request is sound;
it just needs access.

## Reports produced
- **`review-last_second_usage.md`** — full ~2,000-word architectural review of
  the one accessible project (the `last_second.py` CLI + `webapp/` FastAPI
  dashboard).

## Top findings (from the one reviewable project)

`last_second_usage` is a tidy, well-documented personal utility that burns
about-to-expire Claude Code 5-hour-block quota by feeding queued ideas to
headless `claude -p`, with a read-only FastAPI dashboard over the run history.
It is decoupled cleanly around the filesystem-as-database, and is more careful
than its size implies (cron-PATH resilience, requeue-on-limit, a hardened
read-only web layer, thorough docstrings). The notable issues:

1. **Documentation drift on the trigger threshold (P1).** README and its config
   table say `THRESHOLD_MINUTES` defaults to `10`; the code and module docstring
   say `45`. Users will mis-predict when the tool fires.
2. **Silent loss of the usage ceiling (P1).** With `TOKEN_LIMIT=auto` and no
   completed historical block, `limit` is `0`, `percent` becomes `0.0`, and the
   `MAX_USAGE_PERCENT` guard never trips — the tool will spend with no cap on a
   fresh account.
3. **Ideas dropped on timeout (P2).** A `timeout` run is consumed but never
   requeued (only `limit-requeued` is); long-but-unfinished ideas vanish.
4. **Unpinned `ccusage@latest` dependency (P2).** An upstream JSON-shape change
   silently degrades the watcher to "never fires."
5. **No dependency manifest and no tests (P3).** `fastapi`/`uvicorn` are
   unpinned/undocumented; the cleanly separable pure functions (`slugify`,
   `parse_done_file`, `pop_idea`/`requeue_idea`, window math) are easy and
   cheap to unit-test but currently untested.
6. **Queue race / `/api/runs` cost (P3–P4).** No lockfile guards concurrent
   `watch` + cron `check` against `ideas.txt`; the dashboard re-walks every run
   directory on each 30s poll just to count files.

See `review-last_second_usage.md` for the full architecture breakdown, data/
control-flow diagram, dependency analysis, and prioritized recommendations.
</content>
