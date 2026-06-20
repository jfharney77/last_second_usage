# IDEAS_SUGGESTIONS.md

Fresh improvement ideas for `context_window` and `slides2video` that have not
appeared in `ideas.txt` or `ideas_done.txt`.

---

## context_window

1. **[Integration] GitHub Gist export** — Add a one-click "Share via Gist"
   button that POSTs the state.json (or a sanitised summary) to the GitHub
   Gist API and copies the URL to the clipboard, enabling easy sharing without
   manual file uploads.

2. **[New capability] System-prompt diff viewer** — When two state files are
   loaded for comparison, show a side-by-side diff of their system prompts
   (highlighted word-level changes) so prompt-engineering iterations are
   auditable and the token cost of each added instruction is visible.

5. **[Robustness] Offline tokenizer fallback selector** — Let the user choose
   the whitespace-split fallback multiplier (default 1.3 words→tokens) via a
   settings panel so estimates stay calibrated for non-English conversations
   or code-heavy transcripts when tiktoken is unavailable.

6. **[Integration] Notion page export** — Add an "Export to Notion" button
   that creates a new Notion page via the public API containing a summary
   table (role, tokens, preview) and the full context bar screenshot, making
   it easy to document an agent run in a shared workspace.

8. **[New capability] Saved filter presets** — Let the user save named filter
   combinations (e.g. "show only tool calls over 500 tokens") as presets in
   localStorage so frequently-used views can be recalled with one click rather
   than re-configured each session.

9. **[UX] Message search with token-range filter** — Add a search box that
   filters the timeline by keyword AND an optional min/max token count range,
   so the user can find all assistant messages over 2 000 tokens that mention
   a specific function name.

10. **[Integration] Prometheus metrics endpoint** — Expose a `/metrics`
    endpoint in Prometheus text format (total_tokens, messages_by_role,
    context_fill_pct) so teams running the visualizer as a sidecar can scrape
    context stats into Grafana without custom instrumentation.

12. **[New capability] Context "replay speed" control** — When using the
    conversation replay mode, add a 1×/2×/5× speed multiplier and a scrub bar
    so the user can fast-forward through bulk tool outputs and slow down at
    interesting divergence points.

13. **[UX] Pinned comparison baseline** — Let the user pin any loaded state
    as a "baseline" and then load a second state; all token counts in the
    timeline show a ±diff against the baseline so regressions from a prompt
    change are immediately quantified.

15. **[Robustness] State-file size pre-check** — Before parsing, check file
    size and warn the user if it exceeds a configurable threshold (default
    10 MB) with an estimated parse time, preventing the UI from silently
    freezing on very large transcripts.

16. **[Integration] Linear / Jira ticket export** — Add a "File as bug" button
    on any message that opens a pre-filled Linear or Jira ticket containing
    the message text, its token count, and the context fill at that point —
    useful for logging runaway-context regressions in a sprint board.

17. **[Polish] Timestamp-aware timeline** — When messages carry a created_at
    field, display a real-time axis alongside the token axis so the user can
    see both how long and how many tokens each turn consumed, correlating
    slow Ollama responses with context spikes.

19. **[UX] Context "budget remaining" countdown** — Alongside the existing
    fill bar, show a large prominent "N tokens left" counter that ticks down
    as messages arrive in Live Monitor mode, styled like a fuel gauge (green →
    amber → red) so urgency is felt without reading numbers.

20. **[Integration] Slack export** — Add a "Share to Slack" button that
    formats the key stats (model, pct_used, top-3 heaviest messages) as a
    Slack Block Kit message and POSTs it to an incoming webhook URL stored
    in localStorage, enabling quick sharing of context health with a team
    channel.

---

## slides2video

1. **[Robustness] Audio clipping detector** — After TTS synthesis, run a
   quick amplitude scan on each clip; flag slides where the peak level is
   within 1 dB of 0 dBFS (potential clipping) with a "⚠ Audio may clip"
   badge and suggest lowering voice speed or switching engine.

4. **[New capability] Auto-generated quiz slide** — After all narrations are
   written, use the LLM to generate a 3-question multiple-choice quiz slide
   (inserted as the final slide) that tests comprehension of the deck's key
   points, with an answer key in the speaker notes.

5. **[Integration] PDF deck import** — Accept a PDF as input by rendering each
   page to a PNG via `pdf2image` / `poppler`, feeding the images through the
   existing vision-narration path so Keynote or LibreOffice decks can be
   converted without re-saving as PowerPoint.

6. **[Robustness] Network-retry with exponential back-off for Ollama calls** —
   Wrap every `requests.post` to the Ollama endpoint in a retry loop with
   jittered exponential back-off (max 5 attempts, cap 30 s) and surface a
   per-slide "LLM timeout — used cached narration" badge in the UI.

7. **[Polish] Video chapter overlay** — When chapters are generated, burn a
   semi-transparent chapter-title card (slide title + slide number) into the
   first 2 seconds of each clip using an ffmpeg `drawtext` filter so the
   chapter label is visible even in players that don't support chapter metadata.

9. **[UX] Slide colour-theme picker** — Let the user choose from a palette of
   background/text colour themes (dark, light, brand blue, sepia) applied as
   a full-bleed overlay before PNG rendering, so a washed-out PPTX template
   looks polished in the output video without editing the source file.

10. **[Integration] Google Drive auto-save** — After the video is built, offer
    a "Save to Google Drive" button that uploads the MP4 (and optionally the
    VTT captions) to a user-specified folder via the Drive API, removing the
    manual download-and-upload step for teams that store assets in Drive.

11. **[Robustness] Slide render timeout guard** — If `slide_renderer` takes
    longer than a configurable `RENDER_TIMEOUT_SECONDS` (default 30 s) on a
    single slide, cancel the subprocess, substitute a plain-white PNG with the
    slide title as text, and mark the slide with a "Render timed out" badge so
    one bad slide never stalls the whole pipeline.

15. **[Integration] Vimeo direct upload** — After the video is built, add a
    "Upload to Vimeo" button that authenticates via the Vimeo OAuth flow,
    uploads the MP4, sets the title to the deck filename, and copies the
    resulting Vimeo URL to the clipboard — mirroring the existing YouTube
    upload capability but targeting Vimeo's privacy-friendly audience.

16. **[Robustness] Slide image quality validator** — After rendering each PNG,
    run a quick sharpness score (Laplacian variance) and flag slides below a
    threshold with a "⚠ Blurry slide — check source" badge in the thumbnail
    strip, catching renders that went wrong (blank slides, all-white exports,
    text-less images) before TTS wastes time on them.

17. **[Polish] Narration auto-split for long slides** — When a slide's TTS
    audio would exceed `MAX_SLIDE_SECONDS`, automatically break the narration
    at the nearest sentence boundary, treat each half as a sub-clip held on
    the same PNG, and stitch them together so long narrations display properly
    instead of being flagged and left to the user to edit manually.
