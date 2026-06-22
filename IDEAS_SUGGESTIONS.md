# IDEAS_SUGGESTIONS.md

Fresh improvement ideas for `context_window` and `slides2video`.

> **Status check 2026-06-21:** All un-implemented ideas were moved up to the
> root `/home/john/fable5/IDEAS_SUGGESTIONS.md`. The items left below were
> verified as **already implemented** in the codebase and are kept here only as
> a record.

---

## context_window — already implemented

- **[New capability] Message search with token-range filter** — Implemented in
  `frontend/src/components/MessageTimeline.jsx` (keyword search plus `minTok`/
  `maxTok` token-count range inputs).

- **[New capability] Context "replay speed" control** — Implemented via
  `ReplayControls.jsx` / `TimelineScrubber.jsx` and the `replaySpeed` state in
  `App.jsx` (speed multiplier + scrub bar over `/api/replay/<step>`).

- **[UX] Context "budget remaining" countdown** — Implemented in
  `LiveMonitor.jsx` (live gauges showing `pct_used`, `free_tokens`, and an ETA
  countdown derived from the current fill rate).

---

## slides2video — already implemented

- **[Integration] PDF deck import** — Implemented; `backend/main.py` accepts a
  PDF and renders each page via PyMuPDF through the existing narration path.
