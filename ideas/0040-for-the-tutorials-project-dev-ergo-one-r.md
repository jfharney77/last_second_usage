---
id: 0040-for-the-tutorials-project-dev-ergo-one-r
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-17T14:55:00
completed: 2026-06-17T14:55:00
order: 40
---
For the tutorials project: [Dev ergo] One root `run.sh <tutorial-number>` — Every tutorial repeats the same six-line backend+frontend boot, a lot of ceremony for beginners. Add a single `run.sh` at the repo root that takes a tutorial number, sets up the venv if missing, and starts both servers — collapsing the manual two-terminal dance into `./run.sh 1`.

## History
000051 2026-06-17 14:55 [ok] For the tutorials project: [Dev ergo] One root `run.sh <tutorial-number>` — Every tutorial repeats the same six-line backend+frontend boot, a lot of ceremony for beginners. Add a single `run.sh` at the repo root that takes a tutorial number, sets up the venv if missing, and starts both servers — collapsing the manual two-terminal dance into `./run.sh 1`. -> in-place-direct
