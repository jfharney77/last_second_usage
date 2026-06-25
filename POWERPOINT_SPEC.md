# PowerPoint Spec — last_second_usage

A spec for a slide deck that explains the last_second_usage project.

## Goal & audience
~9 slides / ~6 min for Claude Code power users. Explain the "use it or lose it" quota problem and
how this tool reclaims it automatically and safely.

## Build notes
16:9; **python-pptx** or hand-author. `slides2video` can narrate it. Source: `README.md`, `SUMMARY.md`.

## Slide outline
1. **Title** — "last_second_usage — don't let leftover Claude Code quota expire."
2. **The problem** — Claude Code meters usage in rolling **5-hour blocks**; unused allotment is
   gone when a block resets.
3. **What it is** — A watcher that, in the final minutes before a reset, feeds queued ideas to
   headless Claude Code (`claude -p`) — but only if you haven't already used most of your allotment.
4. **The trigger** — fires when `minutes_left <= 10` **and** `usage < 95%` **and** ideas are pending.
5. **How it measures usage** — window timing + token counts via `ccusage` (run with `npx`, reads
   `~/.claude/projects/` transcripts); percent estimated against your largest historical block, or
   pinned with `TOKEN_LIMIT`.
6. **The idea queue** — `ideas*.txt` lists feed work; completed items move to `ideas_done.txt`.
7. **Why safe** — never floods: it only spends the *leftover* tail of a block, gated by the 95% cap.
8. **Demo / run** — `last_second.py` watching a live block; show a near-reset dispatch.
9. **Closing** — setup, env knobs (`TOKEN_LIMIT`), caveats; link `README.md`.

## Assets to capture
A timeline diagram of a 5-hour block with the trigger window highlighted; a screenshot of a
near-reset dispatch and the `ideas_done.txt` result.
