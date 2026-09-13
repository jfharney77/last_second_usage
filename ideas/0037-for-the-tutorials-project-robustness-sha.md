---
id: 0037-for-the-tutorials-project-robustness-sha
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-16T14:22:00
completed: 2026-06-17T14:55:00
order: 37
---
For the tutorials project: [Robustness] Shared "is it actually runnable?" verification harness per tutorial — The #1 quality risk is a tutorial that won't start for a beginner (stale pinned dep, a frontend endpoint that 404s, tutorials 5/6 shipping intentionally empty scaffolds). Add a lightweight per-tutorial smoke test that installs each backend's `requirements.txt`, boots `uvicorn`, hits `/` plus the documented endpoints with a sample payload, and asserts 200s — explicitly skipping the empty Devin/vibe scaffolds — so docs and code can't silently drift.

## History
000046 2026-06-16 14:22 [limit-requeued] For the tutorials project: [Robustness] Shared "is it actually runnable?" verification harness per tutorial — The #1 quality risk is a tutorial that won't start for a beginner (stale pinned dep, a frontend endpoint that 404s, tutorials 5/6 shipping intentionally empty scaffolds). Add a lightweight per-tutorial smoke test that installs each backend's `requirements.txt`, boots `uvicorn`, hits `/` plus the documented endpoints with a sample payload, and asserts 200s — explicitly skipping the empty Devin/vibe scaffolds — so docs and code can't silently drift. -> 20260616-142001-for-the-tutorials-project-robustness-sha
000050 2026-06-17 14:55 [ok] For the tutorials project: [Robustness] Shared "is it actually runnable?" verification harness per tutorial — The #1 quality risk is a tutorial that won't start for a beginner (stale pinned dep, a frontend endpoint that 404s, tutorials 5/6 shipping intentionally empty scaffolds). Add a lightweight per-tutorial smoke test that installs each backend's `requirements.txt`, boots `uvicorn`, hits `/` plus the documented endpoints with a sample payload, and asserts 200s — explicitly skipping the empty Devin/vibe scaffolds — so docs and code can't silently drift. -> in-place-direct
