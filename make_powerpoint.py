#!/usr/bin/env python3
"""Generate the last_second_usage explainer deck from POWERPOINT_SPEC.md.

~9 slides, 16:9, dark developer-tool theme. Each slide carries speaker notes so
slides2video (or a presenter) can narrate it. Run: ``python3 make_powerpoint.py``
→ writes ``last_second_usage.pptx``.
"""
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

# --- Theme ------------------------------------------------------------------
BG       = RGBColor(0x0D, 0x11, 0x17)  # GitHub-dark canvas
PANEL    = RGBColor(0x16, 0x1B, 0x22)
TITLE_FG = RGBColor(0xF0, 0xF6, 0xFC)
BODY_FG  = RGBColor(0xC9, 0xD1, 0xD9)
MUTED    = RGBColor(0x8B, 0x94, 0x9E)
AMBER    = RGBColor(0xF5, 0x9E, 0x0B)  # urgency / the expiring tail
BLUE     = RGBColor(0x58, 0xA6, 0xFF)
GREEN    = RGBColor(0x3F, 0xB9, 0x50)
RED      = RGBColor(0xF8, 0x51, 0x49)
MONO     = "Consolas"
SANS     = "Calibri"

EMU_W, EMU_H = Inches(13.333), Inches(7.5)

prs = Presentation()
prs.slide_width = EMU_W
prs.slide_height = EMU_H
BLANK = prs.slide_layouts[6]


def slide():
    s = prs.slides.add_slide(BLANK)
    bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, EMU_W, EMU_H)
    bg.fill.solid(); bg.fill.fore_color.rgb = BG
    bg.line.fill.background()
    bg.shadow.inherit = False
    # send to back
    s.shapes._spTree.remove(bg._element)
    s.shapes._spTree.insert(2, bg._element)
    return s


def box(s, x, y, w, h):
    tb = s.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    return tb, tf


def para(tf, text, *, size=18, color=BODY_FG, bold=False, font=SANS,
         align=PP_ALIGN.LEFT, space_after=8, bullet=False, level=0, first=False):
    p = tf.paragraphs[0] if first and not tf.paragraphs[0].runs else tf.add_paragraph()
    p.alignment = align
    p.level = level
    p.space_after = Pt(space_after)
    prefix = "•  " if bullet else ""
    r = p.add_run()
    r.text = prefix + text
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.name = font
    r.font.color.rgb = color
    return p


def accent_bar(s):
    bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(1.18), Inches(0.18), Inches(0.62))
    bar.fill.solid(); bar.fill.fore_color.rgb = AMBER
    bar.line.fill.background(); bar.shadow.inherit = False


def header(s, kicker, title):
    accent_bar(s)
    _, ktf = box(s, Inches(0.55), Inches(0.55), Inches(11), Inches(0.5))
    para(ktf, kicker.upper(), size=13, color=AMBER, bold=True, font=SANS, first=True, space_after=0)
    _, ttf = box(s, Inches(0.5), Inches(1.05), Inches(12.3), Inches(0.95))
    para(ttf, title, size=34, color=TITLE_FG, bold=True, first=True, space_after=0)


def footer(s, n):
    _, ftf = box(s, Inches(0.5), Inches(7.0), Inches(12.3), Inches(0.4))
    p = ftf.paragraphs[0]
    r = p.add_run(); r.text = "last_second_usage"
    r.font.size = Pt(10); r.font.color.rgb = MUTED; r.font.name = SANS
    r2 = p.add_run(); r2.text = f"      ·      {n} / 9"
    r2.font.size = Pt(10); r2.font.color.rgb = MUTED; r2.font.name = SANS


def notes(s, text):
    s.notes_slide.notes_text_frame.text = text


def code_panel(s, x, y, w, h, lines, *, title=None):
    panel = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    panel.fill.solid(); panel.fill.fore_color.rgb = PANEL
    panel.line.color.rgb = RGBColor(0x30, 0x36, 0x3D); panel.line.width = Pt(1)
    panel.shadow.inherit = False
    tf = panel.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.25); tf.margin_top = Inches(0.18)
    tf.margin_right = Inches(0.2); tf.margin_bottom = Inches(0.15)
    if title:
        p = tf.paragraphs[0]
        r = p.add_run(); r.text = title
        r.font.size = Pt(12); r.font.bold = True; r.font.name = SANS; r.font.color.rgb = MUTED
        p.space_after = Pt(6)
        start_fresh = False
    else:
        start_fresh = True
    for i, (txt, col) in enumerate(lines):
        p = tf.paragraphs[0] if (start_fresh and i == 0) else tf.add_paragraph()
        r = p.add_run(); r.text = txt
        r.font.size = Pt(14); r.font.name = MONO; r.font.color.rgb = col
        p.space_after = Pt(3)
    return panel


# ============================================================ Slide 1 — Title
s = slide()
# big amber rule
rule = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.9), Inches(2.7), Inches(2.4), Inches(0.12))
rule.fill.solid(); rule.fill.fore_color.rgb = AMBER
rule.line.fill.background(); rule.shadow.inherit = False
_, tf = box(s, Inches(0.85), Inches(2.95), Inches(11.6), Inches(2.2))
para(tf, "last_second_usage", size=54, color=TITLE_FG, bold=True, font=MONO, first=True, space_after=10)
para(tf, "Don't let leftover Claude Code quota expire.", size=26, color=AMBER, bold=False, space_after=0)
_, stf = box(s, Inches(0.9), Inches(5.2), Inches(11), Inches(0.8))
para(stf, "Automatically reclaim the unused tail of every 5-hour usage block — safely.",
     size=18, color=MUTED, first=True)
notes(s, "last_second_usage: a small watcher that keeps leftover Claude Code quota "
         "from going to waste. Claude meters usage in rolling 5-hour blocks, and "
         "anything you don't use is gone at reset. This tool spends only that "
         "about-to-expire tail, and only when it's safe. About six minutes, aimed "
         "at Claude Code power users.")
footer(s, 1)

# ====================================================== Slide 2 — The problem
s = slide()
header(s, "The problem", "Quota resets on a clock — unused allotment evaporates")
_, tf = box(s, Inches(0.6), Inches(2.05), Inches(7.2), Inches(3.8))
para(tf, "Claude Code meters subscription usage in rolling 5-hour blocks.",
     size=20, color=BODY_FG, bullet=True, first=True)
para(tf, "When a block resets, whatever you didn't spend is simply gone.", size=20, color=BODY_FG, bullet=True)
para(tf, "Heavy-then-idle days leave a large tail unused right before reset.", size=20, color=BODY_FG, bullet=True)
para(tf, "Watching the clock and manually firing work at the last minute is busywork.",
     size=20, color=MUTED, bullet=True)
# mini block bar
bx, by, bw, bh = Inches(8.1), Inches(2.5), Inches(4.5), Inches(0.7)
bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, bx, by, bw, bh)
bar.fill.solid(); bar.fill.fore_color.rgb = PANEL; bar.line.color.rgb = MUTED; bar.shadow.inherit = False
used = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, bx, by, Inches(2.7), bh)
used.fill.solid(); used.fill.fore_color.rgb = BLUE; used.line.fill.background(); used.shadow.inherit = False
waste = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, bx + Inches(2.7), by, Inches(1.8), bh)
waste.fill.solid(); waste.fill.fore_color.rgb = RED; waste.line.fill.background(); waste.shadow.inherit = False
_, ltf = box(s, bx, by + Inches(0.8), bw, Inches(0.9))
p = ltf.paragraphs[0]
for txt, col in [("■ used   ", BLUE), ("■ wasted at reset", RED)]:
    r = p.add_run(); r.text = txt; r.font.size = Pt(13); r.font.color.rgb = col; r.font.name = SANS
notes(s, "Claude Code measures usage in five-hour blocks. The moment a block "
         "resets, any allotment you didn't use is lost — it doesn't roll over. If "
         "you front-load a block and then go idle, that red tail on the right is "
         "pure waste. You could babysit the clock and fire off work manually, but "
         "that's exactly the chore this tool removes.")
footer(s, 2)

# ====================================================== Slide 3 — What it is
s = slide()
header(s, "What it is", "A watcher that drains the tail into headless Claude Code")
_, tf = box(s, Inches(0.6), Inches(2.05), Inches(12), Inches(3.6))
para(tf, "A small Python tool (last_second.py) that polls the active usage block.",
     size=20, color=BODY_FG, bullet=True, first=True)
para(tf, "In the final minutes before a reset, it feeds queued ideas to headless "
         "Claude Code via  claude -p.", size=20, color=BODY_FG, bullet=True)
para(tf, "It only acts if you have NOT already used most of your allotment.", size=20, color=AMBER, bullet=True, bold=True)
para(tf, "Filesystem-as-database: ideas in text files, every run archived under runs/.",
     size=20, color=BODY_FG, bullet=True)
code_panel(s, Inches(0.6), Inches(5.45), Inches(8.6), Inches(1.0),
           [("$ python3 last_second.py watch    # poll every 60s, fire when it's time", GREEN)])
notes(s, "So what is it? A small Python program, last_second dot py, that watches "
         "the block you're currently in. In the last few minutes before reset it "
         "hands queued 'ideas' to Claude Code running headless — claude dash p — so "
         "the leftover quota gets spent on useful work. The key guard: it only does "
         "this if you haven't already burned most of your allotment. State lives in "
         "plain files: ideas in text files, each run archived under a runs directory.")
footer(s, 3)

# ====================================================== Slide 4 — The trigger + timeline
s = slide()
header(s, "The trigger", "Three conditions, all required")
_, tf = box(s, Inches(0.6), Inches(1.95), Inches(12), Inches(1.4))
p = tf.paragraphs[0]
for txt, col in [("minutes_left ≤ 10", AMBER), ("   AND   ", MUTED),
                 ("usage < 95%", GREEN), ("   AND   ", MUTED), ("ideas pending", BLUE)]:
    r = p.add_run(); r.text = txt; r.font.size = Pt(24); r.font.bold = True
    r.font.name = MONO; r.font.color.rgb = col
para(tf, "Miss any one and it does nothing — no runs, no side effects.", size=16, color=MUTED, space_after=0)
# timeline of a 5-hour block
tlx, tly, tlw, tlh = Inches(0.8), Inches(4.2), Inches(11.6), Inches(0.8)
track = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, tlx, tly, tlw, tlh)
track.fill.solid(); track.fill.fore_color.rgb = PANEL; track.line.color.rgb = RGBColor(0x30,0x36,0x3D); track.shadow.inherit = False
# usage fill (~70%)
fill = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, tlx, tly, Inches(8.7), tlh)
fill.fill.solid(); fill.fill.fore_color.rgb = BLUE; fill.line.fill.background(); fill.shadow.inherit = False
# trigger window (last slice) highlighted amber
tww = Inches(1.4)
tw = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, tlx + tlw - tww, tly, tww, tlh)
tw.fill.solid(); tw.fill.fore_color.rgb = AMBER; tw.line.fill.background(); tw.shadow.inherit = False
# reset line
reset = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, tlx + tlw, tly - Inches(0.15), Inches(0.04), tlh + Inches(0.3))
reset.fill.solid(); reset.fill.fore_color.rgb = RED; reset.line.fill.background(); reset.shadow.inherit = False
# labels
_, l1 = box(s, tlx, tly - Inches(0.45), Inches(3), Inches(0.4))
para(l1, "block start (0:00)", size=12, color=MUTED, first=True, space_after=0)
_, l2 = box(s, tlx + tlw - Inches(3.2), tly - Inches(0.45), Inches(3.2), Inches(0.4))
para(l2, "reset (5:00)", size=12, color=RED, first=True, space_after=0, align=PP_ALIGN.RIGHT)
_, l3 = box(s, tlx + tlw - tww - Inches(1.0), tly + tlh + Inches(0.12), Inches(3.4), Inches(0.5))
para(l3, "trigger window — last 10 min", size=13, color=AMBER, bold=True, first=True, space_after=0)
_, l4 = box(s, tlx + Inches(2.5), tly + tlh + Inches(0.12), Inches(4), Inches(0.5))
para(l4, "usage so far (must be < 95%)", size=13, color=BLUE, first=True, space_after=0)
notes(s, "It fires only when three things are true at once: ten minutes or fewer "
         "remain in the block; you've used less than ninety-five percent of your "
         "allotment; and there's at least one idea queued. Miss any one and it does "
         "nothing. On the timeline: the blue is what you've used, the amber slice on "
         "the right is the trigger window in the last ten minutes, and the red line "
         "is the reset. The tool acts inside that amber window — and only if the blue "
         "hasn't already filled the bar. The window length is tunable with "
         "THRESHOLD_MINUTES.")
footer(s, 4)

# ====================================================== Slide 5 — Measuring usage
s = slide()
header(s, "How it measures usage", "ccusage for timing + tokens, estimated against your history")
_, tf = box(s, Inches(0.6), Inches(2.05), Inches(12), Inches(3.2))
para(tf, "Window timing and token counts come from ccusage (run via npx — no install).",
     size=20, color=BODY_FG, bullet=True, first=True)
para(tf, "ccusage reads your local Claude Code transcripts in  ~/.claude/projects/.",
     size=20, color=BODY_FG, bullet=True)
para(tf, "Your plan's real ceiling is opaque, so percent is estimated against your "
         "largest completed historical block.", size=20, color=BODY_FG, bullet=True)
para(tf, "Pin it explicitly with  TOKEN_LIMIT=<number>  for a deterministic cap.",
     size=20, color=AMBER, bullet=True)
code_panel(s, Inches(0.6), Inches(5.4), Inches(9.4), Inches(1.0),
           [("$ python3 last_second.py status   # window timing + % used + pending ideas", GREEN)])
notes(s, "How does it know where you are in the block? It shells out to ccusage, run "
         "through npx so there's nothing to install. ccusage reads your local Claude "
         "Code transcript files under dot-claude slash projects to get window timing "
         "and token counts. Because your plan's true limit isn't exposed, the percent "
         "is estimated against the largest completed block in your history. If you "
         "want a hard, predictable cap, set TOKEN_LIMIT to a specific number. The "
         "status command shows all of this at a glance.")
footer(s, 5)

# ====================================================== Slide 6 — The idea queue
s = slide()
header(s, "The idea queue", "Plain text in, archived runs out")
_, tf = box(s, Inches(0.6), Inches(2.05), Inches(6.6), Inches(3.6))
para(tf, "ideas.txt holds the work queue — one idea per line, top of file first.",
     size=20, color=BODY_FG, bullet=True, first=True)
para(tf, "Lines starting with # are ignored (headers / notes).", size=20, color=BODY_FG, bullet=True)
para(tf, "When an idea runs, it moves to ideas_done.txt.", size=20, color=GREEN, bullet=True)
para(tf, "Each run is archived under runs/ with its full output.", size=20, color=BODY_FG, bullet=True)
code_panel(s, Inches(7.5), Inches(2.05), Inches(5.3), Inches(2.4),
           [("# ideas.txt", MUTED),
            ("Add retry/backoff to the API client", BODY_FG),
            ("Write unit tests for window math", BODY_FG),
            ("Draft the README quickstart", BODY_FG)],
           title="the queue")
code_panel(s, Inches(7.5), Inches(4.7), Inches(5.3), Inches(1.4),
           [("✓ Add retry/backoff …  → ideas_done.txt", GREEN)],
           title="after a run")
notes(s, "The queue is deliberately boring: a text file, ideas dot txt, one idea per "
         "line, processed top-down. Lines that start with a hash are ignored, so you "
         "can keep headers and notes inline. When an idea is run, it's moved into "
         "ideas underscore done dot txt, and the full run output is archived under the "
         "runs directory. Plain files mean you can edit the queue with any editor and "
         "diff the history in git.")
footer(s, 6)

# ====================================================== Slide 7 — Why it's safe
s = slide()
header(s, "Why it's safe", "It spends only the leftover tail — never floods")
_, tf = box(s, Inches(0.6), Inches(2.05), Inches(12), Inches(3.6))
para(tf, "The 95% usage cap means it backs off if you've already had a heavy block.",
     size=20, color=BODY_FG, bullet=True, first=True)
para(tf, "It acts only in the final minutes — it can't run your whole day for you.",
     size=20, color=BODY_FG, bullet=True)
para(tf, "Every trigger requires a pending idea YOU queued — no invented work.",
     size=20, color=BODY_FG, bullet=True)
para(tf, "plan / validate let you preview and pre-check with zero side effects.",
     size=20, color=BLUE, bullet=True)
para(tf, "Result: you reclaim waste without risking an over-spend.", size=20, color=GREEN, bullet=True, bold=True)
notes(s, "Safety is the whole point. The ninety-five percent cap means that if you've "
         "already used most of the block, it stands down — it won't pile on. It only "
         "acts in the last few minutes, so it can't quietly run your entire day. Every "
         "run needs an idea you queued yourself, so it never invents work. And the plan "
         "and validate commands let you preview exactly what would happen, and pre-check "
         "each idea, with no side effects. Net result: you recover the waste without "
         "ever risking an over-spend.")
footer(s, 7)

# ====================================================== Slide 8 — Demo / run
s = slide()
header(s, "Demo / run", "A near-reset dispatch")
code_panel(s, Inches(0.6), Inches(2.05), Inches(12.1), Inches(3.7),
           [("$ python3 last_second.py watch", GREEN),
            ("[18:52]  block 4:51 elapsed · 9 min left · usage 71% · 3 ideas pending", BODY_FG),
            ("[18:52]  trigger: minutes_left≤10 ✓  usage<95% ✓  ideas>0 ✓", AMBER),
            ("[18:52]  dispatch → claude -p  \"Add retry/backoff to the API client\"", BLUE),
            ("[18:57]  ✓ done (4m51s) · archived runs/20260625-1852/ · → ideas_done.txt", GREEN),
            ("[18:57]  9 min left · 2 ideas pending · watching…", MUTED)],
           title="terminal")
_, tf = box(s, Inches(0.6), Inches(5.95), Inches(12), Inches(0.7))
para(tf, "Illustrative trace — leave  watch  running and it dispatches as the reset approaches.",
     size=14, color=MUTED, first=True)
notes(s, "Here's what a real dispatch looks like. You leave watch running in a "
         "terminal. It polls every minute. When the block gets down to nine minutes "
         "left, usage at seventy-one percent, and three ideas queued, all three "
         "trigger conditions are met. It hands the top idea to claude dash p, the run "
         "finishes in about five minutes, gets archived under runs with a timestamp, "
         "and the idea moves to the done file. Then it keeps watching for the next "
         "window. That's the entire loop.")
footer(s, 8)

# ====================================================== Slide 9 — Closing
s = slide()
header(s, "Get started", "Setup, knobs, and caveats")
_, tf = box(s, Inches(0.6), Inches(2.0), Inches(6.5), Inches(3.8))
para(tf, "Setup", size=18, color=AMBER, bold=True, first=True, space_after=4)
para(tf, "Queue ideas in ideas.txt, then run  last_second.py watch  (or wire check into cron).",
     size=17, color=BODY_FG, bullet=True)
para(tf, "Env knobs", size=18, color=AMBER, bold=True, space_after=4)
para(tf, "TOKEN_LIMIT — pin your usage ceiling", size=16, color=BODY_FG, bullet=True)
para(tf, "THRESHOLD_MINUTES — widen the trigger window (default 45)", size=16, color=BODY_FG, bullet=True)
para(tf, "MAX_USAGE_PERCENT — change the safety cap", size=16, color=BODY_FG, bullet=True)
para(tf, "CLAUDE_MODEL / --model — pick the model that runs ideas", size=16, color=BODY_FG, bullet=True)
_, tf2 = box(s, Inches(7.4), Inches(2.0), Inches(5.4), Inches(3.8))
para(tf2, "Caveats", size=18, color=AMBER, bold=True, first=True, space_after=4)
para(tf2, "On a fresh account with no block history, pin TOKEN_LIMIT — otherwise the % cap can't bind.",
     size=16, color=BODY_FG, bullet=True)
para(tf2, "ccusage shape changes can stall the watcher — keep it current.", size=16, color=BODY_FG, bullet=True)
para(tf2, "Ideas run real commands; review what you queue.", size=16, color=BODY_FG, bullet=True)
para(tf2, "Full docs", size=18, color=AMBER, bold=True, space_after=4)
para(tf2, "README.md", size=17, color=BLUE, bullet=True, font=MONO)
notes(s, "To get started: drop a few ideas into ideas dot txt and run watch — or wire "
         "the check command into cron so it's always on. A handful of environment "
         "knobs tune it: TOKEN_LIMIT pins your ceiling, THRESHOLD_MINUTES widens the "
         "trigger window, MAX_USAGE_PERCENT changes the safety cap, and CLAUDE_MODEL "
         "or the model flag pick which model runs the ideas. Two caveats worth "
         "knowing: on a brand-new account with no block history, pin TOKEN_LIMIT or "
         "the percent cap has nothing to bind against; and since ideas run real "
         "commands, review what you queue. Everything's in the README. Thanks!")
footer(s, 9)

prs.save("last_second_usage.pptx")
print("wrote last_second_usage.pptx —", len(prs.slides._sldIdLst), "slides")
