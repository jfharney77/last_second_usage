---
id: 0034-for-the-context-window-project-robustnes
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-16T14:07:00
completed: 2026-06-16T14:07:00
order: 34
---
For the context_window project: [Robustness] Validate state.json schema and gracefully handle malformed messages — `load_state` only checks for a top-level `"messages"` key, then blindly calls `message_text`/`count_tokens` on each entry, so a message missing `content`, a non-list `tool_calls`, or a non-dict entry can crash the loop mid-parse and corrupt the in-memory `_state`. Add a Pydantic model (or explicit validation pass) returning a clear per-message 400 error, plus a pytest suite covering empty messages, missing `context_window_tokens` (currently defaults silently to 128k), and the `tiktoken`-unavailable whitespace fallback path.

## History
000043 2026-06-16 14:07 [ok] For the context_window project: [Robustness] Validate state.json schema and gracefully handle malformed messages — `load_state` only checks for a top-level `"messages"` key, then blindly calls `message_text`/`count_tokens` on each entry, so a message missing `content`, a non-list `tool_calls`, or a non-dict entry can crash the loop mid-parse and corrupt the in-memory `_state`. Add a Pydantic model (or explicit validation pass) returning a clear per-message 400 error, plus a pytest suite covering empty messages, missing `context_window_tokens` (currently defaults silently to 128k), and the `tiktoken`-unavailable whitespace fallback path. -> in-place-direct
