---
id: 0032-for-the-sim-digrading-project-integratio
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-16T14:07:00
completed: 2026-06-16T14:07:00
order: 32
---
For the sim_digrading project: [Integration] Export MAST runs as the context_window state.json format — Each run already writes `runs/<timestamp>-<company>.json` with injections and all intermediate outputs. Add an exporter that re-emits each run in the `context_window` state.json schema (system/human/ai/tool messages, model, context_window_tokens), so a degraded multi-agent run can be loaded directly into the Context Visualizer to *see* where information-withholding shrank a message or premature-termination truncated it.

## History
000041 2026-06-16 14:07 [ok] For the sim_digrading project: [Integration] Export MAST runs as the context_window state.json format — Each run already writes `runs/<timestamp>-<company>.json` with injections and all intermediate outputs. Add an exporter that re-emits each run in the `context_window` state.json schema (system/human/ai/tool messages, model, context_window_tokens), so a degraded multi-agent run can be loaded directly into the Context Visualizer to *see* where information-withholding shrank a message or premature-termination truncated it. -> in-place-direct
