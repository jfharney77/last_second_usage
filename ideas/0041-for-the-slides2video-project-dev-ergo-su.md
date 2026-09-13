---
id: 0041-for-the-slides2video-project-dev-ergo-su
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-17T14:55:00
completed: 2026-06-17T14:55:00
order: 41
---
For the slides2video project: [Dev ergo] Surface `/api/health` as a `--check` step in `start.sh` — The README documents `GET /api/health` as a config/model check, but `start.sh` launches both servers blind; an unreachable Ollama only surfaces mid-job. Have `start.sh` curl `/api/health` once the backend is up and print a one-line PASS/WARN summary (Ollama URL, models present, TTS engine).

## History
000052 2026-06-17 14:55 [ok] For the slides2video project: [Dev ergo] Surface `/api/health` as a `--check` step in `start.sh` — The README documents `GET /api/health` as a config/model check, but `start.sh` launches both servers blind; an unreachable Ollama only surfaces mid-job. Have `start.sh` curl `/api/health` once the backend is up and print a one-line PASS/WARN summary (Ollama URL, models present, TTS engine). -> in-place-direct
