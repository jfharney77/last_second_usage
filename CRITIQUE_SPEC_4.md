# Critique & Spec: last_second_usage — Silent No-Op Prioritization

## Criticism

**`prioritize` announces "Reordered ideas by estimated impact/effort" but silently produces an identity permutation for every idea in the real queue, because `score_idea` is calibrated to category tags that no actual idea uses.**

`score_idea` (line 1250) assigns scores by scanning idea text for a fixed set of English phrases:

```python
IMPACT_KEYWORDS = {"new capability": 3, "integration": 2, "ux": 1,
                   "robustness": 2, "performance": 2, "polish": 1,
                   "dev ergo": 1, "docs": 1, "new tutorial": 2}
EFFORT_KEYWORDS = {"web ui": 3, "dashboard": 3, "new tutorial": 3,
                   "new capability": 2, "integration": 2, "dev ergo": 1,
                   "polish": 1, "docs": 1, "ux": 1}
```

These phrases match bracket-style category annotations of the form `[New capability]`, `[UX]`, `[Polish]`, etc. But the actual queue files — `ideas.txt` and `ideas_B.txt` — use a completely different convention: a project-prefix tag such as `[two_streams]`, `[last_second_usage]`, followed by free-form imperative text:

```
[two_streams] Fix batch TTFT: use Ollama stream internally to capture first-token time, buffer tokens…
[two_streams] Add real multi-turn context: extend ChatRequest with history list…
[two_streams] Fix streaming error visibility: validate Ollama connection before returning StreamingResponse…
```

None of these idea lines contain the words "new capability", "integration", "ux", "robustness", "performance", "polish", "dev ergo", "docs", or "new tutorial". Every idea therefore scores **exactly 0.0**. Python's `list.sort` is stable, so sorting a list where every key is equal leaves the list in its original order — the queue is written back byte-for-byte identical to what was read.

`cmd_prioritize` (line 1290) then prints:

```
Reordered ideas by estimated impact/effort:
  1. [two_streams] Fix batch TTFT…
  2. [two_streams] Add real multi-turn context…
  ...
```

This is false: the order is unchanged. No error or warning is emitted. The user is told a meaningful prioritization happened when in fact nothing did.

**Three compounding problems:**

1. **Zero test coverage.** `score_idea`, `prioritize_ideas`, and `cmd_prioritize` have no tests in `test_last_second.py`. The silent-no-op case (all zeros) is not tested, nor is any case with real idea text from the queue.

2. **Plan output doesn't surface scores.** `plan_provider` shows `budget_s` per idea but not its score, so after running `prioritize` a user cannot verify whether scoring had any effect on ordering.

3. **Score range is too narrow to be useful even when it works.** The highest-scoring idea formula is `impact*2 - effort*1.5`: a `[New capability]` idea scores `3*2 - 2*1.5 = 3.0`; a `[Polish]` idea scores `1*2 - 1*1.5 = 0.5`. Two `[New capability]` ideas score identically; within a tag they remain in file order. The heuristic cannot distinguish ideas within the same category.

**Specific evidence:**

- `IMPACT_KEYWORDS` / `EFFORT_KEYWORDS` (lines 1225–1247): hardcoded English category phrases
- `ideas.txt` (lines 5–14): all ideas use `[project]` prefix, none contain scoring keywords
- `score_idea` (line 1253): `if kw in text` — substring match, case-insensitive after `.lower()`
- `prioritize_ideas` (line 1286): `body.sort(key=lambda ln: score_idea(...))` — stable sort on all-zero keys = identity
- `cmd_prioritize` (line 1296): unconditionally prints "Reordered ideas by estimated impact/effort" with no check whether any score was nonzero
- `test_last_second.py`: `grep score_idea` → zero results

---

## Spec

### Goal

Make `prioritize` produce a meaningful, verifiable ordering for the ideas actually in the queue. The scoring must handle the `[project] free-form text` format (the de facto queue convention), report when it finds no signal to act on, and be covered by tests.

### Approach

Extend `score_idea` to recognise both conventions — the existing category-tag format AND the project-prefix format — by extracting intent signals from the imperative verb at the start of the free-form description. Also add a "no-signal" warning to `cmd_prioritize` and expose scores in `plan` output.

### Specific Changes

**1. Add verb-based scoring to `score_idea` (line 1250)**

The imperative verb after `[project] ` is the strongest signal the tool has:

```python
VERB_IMPACT: dict[str, float] = {
    "add": 2.0, "build": 2.0, "implement": 2.0, "create": 2.0,
    "integrate": 2.0, "introduce": 2.0,
    "fix": 1.5, "correct": 1.5,
    "improve": 1.0, "enhance": 1.0, "refactor": 1.0,
    "document": 0.5, "clean": 0.5, "rename": 0.5,
}
VERB_EFFORT: dict[str, float] = {
    "build": 2.5, "implement": 2.5, "create": 2.5,
    "add": 1.5, "integrate": 2.0, "introduce": 2.0,
    "fix": 1.0, "correct": 1.0,
    "improve": 1.5, "enhance": 1.5, "refactor": 2.0,
    "document": 0.5, "clean": 0.5, "rename": 0.3,
}
```

Extract the leading verb with:

```python
# Match the first word of the free-form description,
# after an optional [project-tag] or [category-tag] prefix.
m = re.match(r"(?:\[.*?\]\s*)?(\w+)", text)
if m:
    verb = m.group(1).lower()
    impact += VERB_IMPACT.get(verb, 0.0)
    effort += VERB_EFFORT.get(verb, 0.0)
```

The existing `IMPACT_KEYWORDS` / `EFFORT_KEYWORDS` check (lines 1252–1255) is kept unchanged so ideas that do carry the old category tags continue to be scored by them.

**2. Warn in `cmd_prioritize` when all ideas score zero (line 1290)**

```python
scored = [(score_idea(ln.lower(), recent), ln) for ln in body if ln.strip()]
all_zero = all(s == 0.0 for s, _ in scored)
if all_zero and body:
    print("Warning: no scoring signal found in any idea "
          "(no category tags or recognised verbs). "
          "Run order is unchanged.")
    return
```

Return early so the file is not written and the misleading "Reordered…" message is not printed.

**3. Add `score` field to `plan_provider` (line 2482)**

```python
plan["would_run"].append({
    "idea": clean_idea,
    "budget_s": eff,
    "score": round(score_idea(clean_idea.lower(), set()), 2),
})
```

Update `cmd_plan` (line 2507) to print the score:

```
  1. [3.50] [two_streams] Add real multi-turn context… (budget 540s)
  2. [2.00] [two_streams] Fix batch TTFT… (budget 540s)
```

Score of `0.00` is shown as `[-]` to distinguish "no signal" from "scored and tied".

**4. New unit tests** (add to `test_last_second.py`)

```python
# score_idea recognises verb-based signals
def test_score_idea_verb_add_beats_rename():
    r_add = ls.score_idea("[two_streams] add endpoint for X", set())
    r_ren = ls.score_idea("[two_streams] rename variable in Y", set())
    assert r_add > r_ren > 0

# score_idea still scores old category tags
def test_score_idea_category_tag_new_capability():
    s = ls.score_idea("for the foo project: [New capability] build a widget", set())
    assert s > 0

# all-zero queue triggers the warning, does not write the file
def test_cmd_prioritize_warns_when_no_signal(state_files, capsys):
    state_files["IDEAS_FILE"].write_text("only vague text without signal\n")
    ls.cmd_prioritize()
    out = capsys.readouterr().out
    assert "no scoring signal" in out
    # File unchanged
    assert state_files["IDEAS_FILE"].read_text() == "only vague text without signal\n"

# non-trivial queue is actually reordered
def test_cmd_prioritize_reorders_by_verb(state_files, capsys):
    state_files["IDEAS_FILE"].write_text(
        "[foo] rename old variable\n"
        "[foo] add new endpoint\n"
        "[foo] build full dashboard\n"
    )
    ls.cmd_prioritize()
    ideas = ls.pending_ideas()
    # "build" > "add" > "rename" in impact/effort ratio
    assert ideas[0].startswith("[foo] build")
    assert ideas[-1].startswith("[foo] rename")
```

**5. No change to scoring formula or keyword lists**

The existing `impact * 2 - effort * 1.5` formula and both keyword dicts remain unchanged. The verb tables are additive — `score_idea` returns the sum of both sources, so category tags plus verb signals combine naturally.

### Acceptance Criteria

1. Running `python3 last_second.py prioritize` on the current `ideas.txt` (all `[two_streams]` prefix) produces a measurably different ordering than the original file (some `add`/`fix`/`build` ideas are promoted over `rename`/`clean` ideas).
2. When every idea in the queue has zero total score (no category tags, no recognised verb), `cmd_prioritize` prints a clear warning and does **not** write the file or print "Reordered ideas by estimated impact/effort".
3. `python3 last_second.py plan` shows a score column beside each "would run" idea; `[-]` appears when the score is 0.
4. All four new unit tests pass.
5. All existing tests pass without modification.
6. `score_idea` continues to score ideas with old-style category tags identically to today (backward-compatible).
