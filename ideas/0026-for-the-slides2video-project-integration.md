---
id: 0026-for-the-slides2video-project-integration
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-15T18:15:00
completed: 2026-06-16T09:17:00
order: 26
---
For the slides2video project: [Integration] Structured export bundle (SRT captions + WebVTT + script JSON) — The pipeline already produces per-slide narration text exposed on `GET /api/jobs/{id}`. Add `GET /api/jobs/{id}/captions.srt` (and `.vtt`) generated from per-slide narration timed against each slide's audio duration, plus a `script.json` download. Makes the output uploadable to YouTube/LMS platforms with real subtitles and lets downstream tools consume narration without re-transcribing.

## History
000033 2026-06-15 18:15 [limit-requeued] For the slides2video project: [Integration] Structured export bundle (SRT captions + WebVTT + script JSON) — The pipeline already produces per-slide narration text exposed on `GET /api/jobs/{id}`. Add `GET /api/jobs/{id}/captions.srt` (and `.vtt`) generated from per-slide narration timed against each slide's audio duration, plus a `script.json` download. Makes the output uploadable to YouTube/LMS platforms with real subtitles and lets downstream tools consume narration without re-transcribing. -> 20260615-181504-for-the-slides2video-project-integration
000034 2026-06-16 09:17 [ok] For the slides2video project: [Integration] Structured export bundle (SRT captions + WebVTT + script JSON) — The pipeline already produces per-slide narration text exposed on `GET /api/jobs/{id}`. Add `GET /api/jobs/{id}/captions.srt` (and `.vtt`) generated from per-slide narration timed against each slide's audio duration, plus a `script.json` download. Makes the output uploadable to YouTube/LMS platforms with real subtitles and lets downstream tools consume narration without re-transcribing. -> 20260616-091504-for-the-slides2video-project-integration
