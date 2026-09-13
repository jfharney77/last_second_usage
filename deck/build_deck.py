#!/usr/bin/env python3
"""Build the last_second_usage explainer deck (POWERPOINT_SPEC.md).

9 slides · 16:9 · dark developer-tool theme · speaker notes on every slide.
Run:  python3 build_deck.py  →  last_second_usage.pptx
"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.enum.shapes import MSO_SHAPE

# ---------------------------------------------------------------------------
# Theme
# ---------------------------------------------------------------------------
BG      = RGBColor(0x0D, 0x11, 0x17)   # GitHub-dark canvas
PANEL   = RGBColor(0x16, 0x1B, 0x22)   # slightly lighter surface
BORDER  = RGBColor(0x30, 0x36, 0x3D)
FG      = RGBColor(0xF0, 0xF6, 0xFC)   # near-white heading
BODY    = RGBColor(0xC9, 0xD1, 0xD9)   # body text
MUTED   = RGBColor(0x8B, 0x94, 0x9E)   # secondary / captions
AMBER   = RGBColor(0xF5, 0x9E, 0x0B)   # urgency / trigger
BLUE    = RGBColor(0x58, 0xA6, 0xFF)   # used / neutral accent
GREEN   = RGBColor(0x3F, 0xB9, 0x50)   # success / go
RED     = RGBColor(0xF8, 0x51, 0x49)   # waste / warning
MONO    = "Consolas"
SANS    = "Calibri"

W = Inches(13.333)   # 16:9 at 96 dpi logical
H = Inches(7.5)
TOTAL  = 9           # slide count for footer

prs = Presentation()
prs.slide_width  = W
prs.slide_height = H
BLANK = prs.slide_layouts[6]   # completely blank layout


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def new_slide():
    """Add a blank slide with a full-bleed dark background."""
    s = prs.slides.add_slide(BLANK)
    bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, W, H)
    bg.fill.solid()
    bg.fill.fore_color.rgb = BG
    bg.line.fill.background()
    bg.shadow.inherit = False
    # push to z-index 0 (behind everything)
    s.shapes._spTree.remove(bg._element)
    s.shapes._spTree.insert(2, bg._element)
    return s


def textbox(s, x, y, w, h):
    tb = s.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    return tb, tf


def run(tf, text, *, size=18, color=BODY, bold=False, italic=False,
        font=SANS, align=PP_ALIGN.LEFT, space_after=8,
        bullet=False, first=False):
    """Append a paragraph to *tf* and return it."""
    p = tf.paragraphs[0] if (first and not tf.paragraphs[0].runs) \
        else tf.add_paragraph()
    p.alignment = align
    p.space_after = Pt(space_after)
    r = p.add_run()
    r.text = ("•  " if bullet else "") + text
    r.font.size  = Pt(size)
    r.font.bold  = bold
    r.font.italic = italic
    r.font.name  = font
    r.font.color.rgb = color
    return p


def rect(s, x, y, w, h, fill, *, line_color=None, line_w=None, radius=False):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    sh = s.shapes.add_shape(shape_type, x, y, w, h)
    sh.fill.solid()
    sh.fill.fore_color.rgb = fill
    if line_color:
        sh.line.color.rgb = line_color
        if line_w:
            sh.line.width = Pt(line_w)
    else:
        sh.line.fill.background()
    sh.shadow.inherit = False
    return sh


# ---------------------------------------------------------------------------
# Composite components
# ---------------------------------------------------------------------------

def accent_bar(s):
    """Thin amber bar on the left edge, aligned with the title."""
    rect(s, 0, Inches(1.18), Inches(0.18), Inches(0.62), AMBER)


def slide_header(s, kicker, title):
    accent_bar(s)
    _, ktf = textbox(s, Inches(0.55), Inches(0.52), Inches(11), Inches(0.48))
    run(ktf, kicker.upper(), size=13, color=AMBER, bold=True, first=True, space_after=0)
    _, ttf = textbox(s, Inches(0.50), Inches(1.02), Inches(12.4), Inches(1.0))
    run(ttf, title, size=34, color=FG, bold=True, first=True, space_after=0)


def slide_footer(s, n):
    _, ftf = textbox(s, Inches(0.5), Inches(7.02), Inches(12.3), Inches(0.38))
    p = ftf.paragraphs[0]
    r1 = p.add_run(); r1.text = "last_second_usage"
    r1.font.size = Pt(10); r1.font.color.rgb = MUTED; r1.font.name = SANS
    r2 = p.add_run(); r2.text = f"      ·      {n} / {TOTAL}"
    r2.font.size = Pt(10); r2.font.color.rgb = MUTED; r2.font.name = SANS


def set_notes(s, text):
    s.notes_slide.notes_text_frame.text = text


def code_box(s, x, y, w, h, lines, *, title=None):
    """Render a dark code panel.  *lines* is [(text, color), …]."""
    panel = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    panel.fill.solid(); panel.fill.fore_color.rgb = PANEL
    panel.line.color.rgb = BORDER; panel.line.width = Pt(1)
    panel.shadow.inherit = False
    tf = panel.text_frame
    tf.word_wrap = False
    tf.margin_left  = Inches(0.22); tf.margin_right  = Inches(0.18)
    tf.margin_top   = Inches(0.16); tf.margin_bottom = Inches(0.12)
    first = True
    if title:
        p = tf.paragraphs[0]
        r = p.add_run(); r.text = title
        r.font.size = Pt(11); r.font.bold = True
        r.font.name = SANS; r.font.color.rgb = MUTED
        p.space_after = Pt(5)
        first = False
    for i, (txt, col) in enumerate(lines):
        p = tf.paragraphs[0] if (first and i == 0) else tf.add_paragraph()
        r = p.add_run(); r.text = txt
        r.font.size = Pt(13); r.font.name = MONO; r.font.color.rgb = col
        p.space_after = Pt(2)
    return panel


# ---------------------------------------------------------------------------
# Slide 1 — Title
# ---------------------------------------------------------------------------
s = new_slide()
rule = rect(s, Inches(0.88), Inches(2.68), Inches(2.6), Inches(0.11), AMBER)
_, tf = textbox(s, Inches(0.85), Inches(2.9), Inches(11.7), Inches(2.3))
run(tf, "last_second_usage", size=54, color=FG, bold=True, font=MONO, first=True, space_after=8)
run(tf, "Don't let leftover Claude Code quota expire.", size=26, color=AMBER, space_after=0)
_, stf = textbox(s, Inches(0.90), Inches(5.25), Inches(11), Inches(0.75))
run(stf, "Automatically reclaim the unused tail of every 5-hour usage block — safely.",
    size=18, color=MUTED, first=True)
set_notes(s,
    "last_second_usage: a small watcher that keeps leftover Claude Code quota from going to waste. "
    "Claude Code meters subscription usage in rolling 5-hour blocks; when a block resets, anything "
    "you didn't spend is simply gone. This tool acts only in that final window, and only when it is "
    "safe to do so. About six minutes; aimed at Claude Code power users.")
slide_footer(s, 1)

# ---------------------------------------------------------------------------
# Slide 2 — The Problem
# ---------------------------------------------------------------------------
s = new_slide()
slide_header(s, "The problem", "Quota resets on a clock — unused allotment evaporates")
_, tf = textbox(s, Inches(0.6), Inches(2.05), Inches(7.3), Inches(3.9))
run(tf, "Claude Code meters subscription usage in rolling 5-hour blocks.",
    size=20, color=BODY, bullet=True, first=True)
run(tf, "When a block resets, whatever you didn't spend is simply gone.",
    size=20, color=BODY, bullet=True)
run(tf, "Heavy-then-idle days leave a large tail unused right before reset.",
    size=20, color=BODY, bullet=True)
run(tf, "Babysitting the clock to fire work manually is tedious busywork.",
    size=20, color=MUTED, bullet=True)

# Usage bar diagram
bx, by, bw, bh = Inches(8.0), Inches(2.45), Inches(4.8), Inches(0.72)
rect(s, bx, by, bw, bh, PANEL, line_color=MUTED)                          # track
rect(s, bx, by, Inches(2.9), bh, BLUE)                                    # used
rect(s, bx + Inches(2.9), by, Inches(1.9), bh, RED)                       # wasted
# legend
_, ltf = textbox(s, bx, by + Inches(0.82), bw, Inches(0.85))
p = ltf.paragraphs[0]
for txt, col in [("■  used (60%)", BLUE), ("     ■  wasted at reset (40%)", RED)]:
    r = p.add_run(); r.text = txt
    r.font.size = Pt(13); r.font.color.rgb = col; r.font.name = SANS
# axis labels
_, l1 = textbox(s, bx, by - Inches(0.38), Inches(2.5), Inches(0.35))
run(l1, "block start (0:00)", size=11, color=MUTED, first=True, space_after=0)
_, l2 = textbox(s, bx + bw - Inches(2.3), by - Inches(0.38), Inches(2.3), Inches(0.35))
run(l2, "reset (5:00)", size=11, color=RED, first=True, space_after=0, align=PP_ALIGN.RIGHT)

set_notes(s,
    "Claude Code measures usage in five-hour blocks. The moment a block resets, any allotment you "
    "didn't use is lost — it does not roll over. If you front-load a block and then go idle, that "
    "red section on the right is pure waste. You could babysit the clock and fire off work manually, "
    "but that's exactly the chore this tool removes.")
slide_footer(s, 2)

# ---------------------------------------------------------------------------
# Slide 3 — What It Is
# ---------------------------------------------------------------------------
s = new_slide()
slide_header(s, "What it is", "A watcher that drains the tail into headless Claude Code")
_, tf = textbox(s, Inches(0.6), Inches(2.05), Inches(12.1), Inches(3.6))
run(tf, "A small Python tool (last_second.py) that polls the active usage block.",
    size=20, color=BODY, bullet=True, first=True)
run(tf, "In the final minutes before reset, it feeds queued ideas to headless Claude Code "
        "via  claude -p.",
    size=20, color=BODY, bullet=True)
run(tf, "It only acts if you have NOT already used most of your allotment.",
    size=20, color=AMBER, bold=True, bullet=True)
run(tf, "Filesystem-as-database: ideas in text files, every run archived under runs/.",
    size=20, color=BODY, bullet=True)
code_box(s, Inches(0.6), Inches(5.5), Inches(9.2), Inches(0.92),
         [("$ python3 last_second.py watch    # poll every 60s, fire when it's time", GREEN)])

set_notes(s,
    "So what is it? A small Python program — last_second dot py — that watches the usage block you "
    "are currently in. In the last few minutes before reset it hands queued 'ideas' to Claude Code "
    "running headless — claude dash p — so the leftover quota gets spent on useful work. The key "
    "guard: it only does this if you haven't already burned most of your allotment. State lives in "
    "plain files: ideas in text files, each run archived under a runs directory.")
slide_footer(s, 3)

# ---------------------------------------------------------------------------
# Slide 4 — The Trigger  (+ timeline diagram)
# ---------------------------------------------------------------------------
s = new_slide()
slide_header(s, "The trigger", "Three conditions must all be true")

# Trigger formula
_, tf = textbox(s, Inches(0.6), Inches(1.95), Inches(12.1), Inches(1.5))
p = tf.paragraphs[0]
for txt, col in [("minutes_left ≤ 10", AMBER), ("   AND   ", MUTED),
                 ("usage < 95%", GREEN), ("   AND   ", MUTED), ("ideas pending", BLUE)]:
    r = p.add_run(); r.text = txt
    r.font.size = Pt(24); r.font.bold = True
    r.font.name = MONO; r.font.color.rgb = col
run(tf, "Miss any one condition and it does nothing — no runs, no side effects.",
    size=16, color=MUTED, space_after=0)

# Timeline
tlx, tly, tlw, tlh = Inches(0.8), Inches(4.15), Inches(11.6), Inches(0.82)
rect(s, tlx, tly, tlw, tlh, PANEL, line_color=BORDER)          # track
rect(s, tlx, tly, Inches(8.6), tlh, BLUE)                      # usage fill (~74%)
tww = Inches(1.45)
rect(s, tlx + tlw - tww, tly, tww, tlh, AMBER)                 # trigger window
# reset tick
rect(s, tlx + tlw, tly - Inches(0.16), Inches(0.04), tlh + Inches(0.32), RED)
# labels
_, ll = textbox(s, tlx, tly - Inches(0.44), Inches(3.0), Inches(0.4))
run(ll, "block start (0:00)", size=11, color=MUTED, first=True, space_after=0)
_, lr = textbox(s, tlx + tlw - Inches(2.8), tly - Inches(0.44), Inches(2.8), Inches(0.4))
run(lr, "reset (5:00)", size=11, color=RED, first=True, space_after=0, align=PP_ALIGN.RIGHT)
_, lw = textbox(s, tlx + tlw - tww - Inches(0.9), tly + tlh + Inches(0.1), Inches(3.4), Inches(0.5))
run(lw, "trigger window — last 10 min", size=13, color=AMBER, bold=True, first=True, space_after=0)
_, lu = textbox(s, tlx + Inches(2.2), tly + tlh + Inches(0.1), Inches(4.2), Inches(0.5))
run(lu, "usage so far (must be < 95%)", size=13, color=BLUE, first=True, space_after=0)

set_notes(s,
    "It fires only when three things are true at once: ten minutes or fewer remain in the block; "
    "you have used less than ninety-five percent of your allotment; and there is at least one idea "
    "queued. Miss any one and it does nothing. On the timeline: the blue section is what you have "
    "used, the amber slice on the right is the trigger window in the last ten minutes, and the red "
    "line is the reset. The tool acts only inside that amber window — and only when the blue "
    "has not already filled the bar. The window width is configurable with THRESHOLD_MINUTES.")
slide_footer(s, 4)

# ---------------------------------------------------------------------------
# Slide 5 — How It Measures Usage
# ---------------------------------------------------------------------------
s = new_slide()
slide_header(s, "How it measures usage",
             "ccusage for timing + tokens, estimated against your history")
_, tf = textbox(s, Inches(0.6), Inches(2.05), Inches(12.1), Inches(3.3))
run(tf, "Window timing and token counts come from ccusage (run via npx — no install needed).",
    size=20, color=BODY, bullet=True, first=True)
run(tf, "ccusage reads your local Claude Code transcripts in  ~/.claude/projects/.",
    size=20, color=BODY, bullet=True)
run(tf, "Your plan's real ceiling is opaque, so percent is estimated against your "
        "largest completed historical block (33 blocks of history available).",
    size=20, color=BODY, bullet=True)
run(tf, "Pin it explicitly:  TOKEN_LIMIT=<number>  for a deterministic, hard cap.",
    size=20, color=AMBER, bullet=True)

code_box(s, Inches(0.6), Inches(5.45), Inches(9.7), Inches(0.92),
         [("$ python3 last_second.py status   # window timing + % used + pending ideas", GREEN)])

set_notes(s,
    "How does it know where you are in the block? It shells out to ccusage, run through npx so "
    "there's nothing to install. ccusage reads your local Claude Code transcript files under "
    "dot-claude slash projects to get window timing and token counts. Because your plan's true "
    "limit isn't exposed, the percentage is estimated against the largest completed block in your "
    "history. If you want a hard, predictable cap, set TOKEN_LIMIT to a specific number. The "
    "status command shows all of this at a glance — reset countdown, tokens used, and whether "
    "the trigger would fire right now.")
slide_footer(s, 5)

# ---------------------------------------------------------------------------
# Slide 6 — The Idea Queue
# ---------------------------------------------------------------------------
s = new_slide()
slide_header(s, "The idea queue", "Plain text in, archived runs out")
_, tf = textbox(s, Inches(0.6), Inches(2.05), Inches(6.7), Inches(3.7))
run(tf, "ideas.txt holds the work queue — one idea per line, top of file first.",
    size=20, color=BODY, bullet=True, first=True)
run(tf, "Lines starting with # are ignored (headers / notes).",
    size=20, color=BODY, bullet=True)
run(tf, "When an idea runs, it moves to ideas_done.txt.",
    size=20, color=GREEN, bullet=True)
run(tf, "Each run is archived under runs/ with its full output and transcript.",
    size=20, color=BODY, bullet=True)
run(tf, "Multiple ideas.txt files (ideas_B.txt etc.) extend the queue.",
    size=20, color=MUTED, bullet=True)

code_box(s, Inches(7.55), Inches(2.05), Inches(5.25), Inches(2.5),
         [("# ideas.txt", MUTED),
          ("Add retry/backoff to the API client", BODY),
          ("Write unit tests for window math", BODY),
          ("Draft the README quickstart", BODY)],
         title="the queue")
code_box(s, Inches(7.55), Inches(4.72), Inches(5.25), Inches(1.3),
         [("✓ Add retry/backoff …  → ideas_done.txt", GREEN)],
         title="after a run")

set_notes(s,
    "The queue is deliberately boring: a text file, ideas dot txt, one idea per line, processed "
    "top-down. Lines that start with a hash are ignored, so you can keep headers and notes inline. "
    "When an idea is run, it's moved into ideas_done dot txt, and the full run output is archived "
    "under the runs directory. Plain files mean you can edit the queue with any editor and diff the "
    "history in git. Additional idea files like ideas_B.txt are automatically merged into the queue.")
slide_footer(s, 6)

# ---------------------------------------------------------------------------
# Slide 7 — Why It's Safe
# ---------------------------------------------------------------------------
s = new_slide()
slide_header(s, "Why it's safe", "It spends only the leftover tail — never floods")
_, tf = textbox(s, Inches(0.6), Inches(2.05), Inches(12.1), Inches(3.85))
run(tf, "The 95% usage cap means it backs off if you've already had a heavy block.",
    size=20, color=BODY, bullet=True, first=True)
run(tf, "It acts only in the final minutes — it cannot run your whole day for you.",
    size=20, color=BODY, bullet=True)
run(tf, "Every trigger requires a pending idea YOU queued — no invented work.",
    size=20, color=BODY, bullet=True)
run(tf, "plan / validate let you preview and pre-check with zero side effects.",
    size=20, color=BLUE, bullet=True)
run(tf, "On a fresh account, pin TOKEN_LIMIT — otherwise the % cap has nothing to bind against.",
    size=20, color=AMBER, bullet=True)
run(tf, "Result: you reclaim waste without risking an over-spend.",
    size=20, color=GREEN, bold=True, bullet=True)

set_notes(s,
    "Safety is the whole point. The ninety-five percent cap means that if you've already used most "
    "of the block, it stands down — it won't pile on. It only acts in the last few minutes, so it "
    "can't quietly run your entire day. Every run needs an idea you queued yourself, so it never "
    "invents work. The plan and validate commands let you preview exactly what would happen and "
    "pre-check each idea with no side effects. One caveat: on a fresh account with no block history "
    "the percent cap can't bind — pin TOKEN_LIMIT to a number you know. Net result: you recover "
    "the waste without ever risking an over-spend.")
slide_footer(s, 7)

# ---------------------------------------------------------------------------
# Slide 8 — Demo / Run
# ---------------------------------------------------------------------------
s = new_slide()
slide_header(s, "Demo / run", "A near-reset dispatch")
code_box(s, Inches(0.6), Inches(2.0), Inches(12.1), Inches(3.82),
         [("$ python3 last_second.py watch", GREEN),
          ("[18:52]  block 4:51 elapsed · 9 min left · usage 71% · 3 ideas pending", BODY),
          ("[18:52]  trigger: minutes_left≤10 ✓   usage<95% ✓   ideas>0 ✓", AMBER),
          ('[18:52]  dispatch → claude -p  "Add retry/backoff to the API client"', BLUE),
          ("[18:57]  ✓ done (4m51s) · archived runs/20260625-1852-add-retry/ · → ideas_done.txt",
           GREEN),
          ("[18:57]  9 min left · 2 ideas pending · watching…", MUTED)],
         title="terminal")
_, tf = textbox(s, Inches(0.6), Inches(6.02), Inches(12.1), Inches(0.65))
run(tf, "Illustrative trace — leave  watch  running in a terminal and it dispatches as the "
        "reset approaches.",
    size=14, color=MUTED, first=True)

set_notes(s,
    "Here's what a real dispatch looks like. You leave watch running in a terminal. It polls every "
    "minute. When the block gets down to nine minutes left, usage at seventy-one percent, and three "
    "ideas queued, all three trigger conditions are met. It hands the top idea to claude dash p, "
    "the run finishes in about five minutes, gets archived under runs with a timestamp, and the idea "
    "moves to the done file. Then it keeps watching — two ideas still pending — ready for the next "
    "window. That's the entire loop.")
slide_footer(s, 8)

# ---------------------------------------------------------------------------
# Slide 9 — Closing / Get Started
# ---------------------------------------------------------------------------
s = new_slide()
slide_header(s, "Get started", "Setup, env knobs, and caveats")

# Left column — setup + knobs
_, tf = textbox(s, Inches(0.6), Inches(2.02), Inches(6.5), Inches(4.0))
run(tf, "Setup", size=18, color=AMBER, bold=True, first=True, space_after=4)
run(tf, "Queue ideas in ideas.txt, then run  last_second.py watch  — or wire check into cron.",
    size=17, color=BODY, bullet=True)
run(tf, "Env knobs", size=18, color=AMBER, bold=True, space_after=4)
run(tf, "TOKEN_LIMIT — pin your usage ceiling",
    size=15, color=BODY, bullet=True)
run(tf, "THRESHOLD_MINUTES — widen the trigger window (default 45)",
    size=15, color=BODY, bullet=True)
run(tf, "MAX_USAGE_PERCENT — change the safety cap (default 95%)",
    size=15, color=BODY, bullet=True)
run(tf, "CLAUDE_MODEL / --model — pick the model that runs ideas",
    size=15, color=BODY, bullet=True)
run(tf, "MAX_PARALLEL_IDEAS — run ideas concurrently (default 1)",
    size=15, color=BODY, bullet=True)

# Right column — caveats + full docs
_, tf2 = textbox(s, Inches(7.4), Inches(2.02), Inches(5.5), Inches(4.0))
run(tf2, "Caveats", size=18, color=AMBER, bold=True, first=True, space_after=4)
run(tf2, "Fresh account with no block history: pin TOKEN_LIMIT — otherwise the % cap can't bind.",
    size=15, color=BODY, bullet=True)
run(tf2, "ccusage JSON-shape changes can silently stall the watcher — keep npx current.",
    size=15, color=BODY, bullet=True)
run(tf2, "Ideas run real commands; review what you queue.",
    size=15, color=BODY, bullet=True)
run(tf2, "Full docs", size=18, color=AMBER, bold=True, space_after=4)
run(tf2, "README.md", size=17, color=BLUE, bullet=True, font=MONO)
run(tf2, "python3 last_second.py --help", size=14, color=MUTED, bullet=True, font=MONO)

set_notes(s,
    "To get started: drop a few ideas into ideas dot txt and run watch — or wire the check command "
    "into cron so it's always on. A handful of environment knobs tune it: TOKEN_LIMIT pins your "
    "ceiling, THRESHOLD_MINUTES widens the trigger window, MAX_USAGE_PERCENT changes the safety "
    "cap, and CLAUDE_MODEL or the model flag pick which model runs the ideas. You can even run "
    "multiple ideas in parallel with MAX_PARALLEL_IDEAS. Two caveats worth knowing: on a fresh "
    "account with no block history, pin TOKEN_LIMIT or the percent cap has nothing to bind against; "
    "and since ideas run real commands, review what you queue. Everything else is in the README. "
    "Thanks for your time.")
slide_footer(s, 9)

# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------
OUT = "last_second_usage.pptx"
prs.save(OUT)
print(f"wrote {OUT} — {len(prs.slides._sldIdLst)} slides")
