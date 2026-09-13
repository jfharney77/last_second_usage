# Critique & Spec: last_second_usage — Silent Paid API Billing in Idea Generation

## Criticism

**`generate_ideas_llm` silently bills the Anthropic paid API (metered, per-token) via `ANTHROPIC_API_KEY`, using a hardcoded stale model that ignores every model-selection mechanism the rest of the tool provides — and the feature is completely absent from the README.**

The tool's core purpose is to burn *pre-paid Claude Code subscription quota* before it expires. But the idea-generation path (`generate_ideas_llm`, line 1456) reaches outside that system and calls the Anthropic Messages API directly, charging the user's API account at per-token rates. Four compounding problems make this a footgun:

**1. Silent out-of-band billing**

`generate_ideas_llm` (line 1462) reads `ANTHROPIC_API_KEY` from the environment and calls `anthropic.Anthropic(api_key=key)`. This is a metered, pay-per-token API call — an entirely different budget from the Claude Code subscription that `ccusage` tracks. Any user who has set `ANTHROPIC_API_KEY` for any other purpose (a side project, a script) will silently have money charged whenever their `IDEAS_SUGGESTIONS.md` pool falls below `AUTO_GENERATION_MIN = 3` unused suggestions (line 1453). `ANTHROPIC_API_KEY` does not appear anywhere in the README's configuration table, nor anywhere else in the README.

**2. Hardcoded stale model that ignores `CLAUDE_MODEL` / `--model`**

The call at line 1483 hard-codes `model="claude-3-5-sonnet-20241022"`. This is inconsistent with the rest of the tool, which went to considerable lengths (see commit `ec0c6bd`) to make every Claude invocation respect `CLAUDE_MODEL` and `--model`. The LLM generation path was never updated to honour these settings, so a user who sets `CLAUDE_MODEL=claude-opus-4-8` to run their ideas on the best model still gets idea generation on a model that is two generations old.

**3. No opt-out or tuning knob**

`AUTO_GENERATION_MIN = 3` (line 1453) is a bare constant with no env-var override. There is no `LLM_IDEAS_ENABLED`, `GENERATE_IDEAS_MODEL`, or `AUTO_GENERATION_MIN` knob. A user who wants deterministic suggestion-pool behaviour (i.e., no API calls, ever) cannot suppress the LLM path without setting `ANTHROPIC_API_KEY` to something invalid — a destructive workaround that would break other tools.

**4. Polluted LLM context from raw log lines**

`auto_generate_ideas` builds the `history` argument by reading ALL lines from `ideas_done.txt` verbatim (lines 1513–1514):

```python
done = [ln.strip() for ln in DONE_FILE.read_text().splitlines() if ln.strip()]
```

`ideas_done.txt` lines look like:
```
2026-06-22 10:30 [ok] For the triptris project: [Polish] Add callout -> 20260622-103000-slug
```

These are fed to the LLM as "recently completed ideas" — but they carry timestamps, status codes in `[brackets]`, and run-directory suffixes. The LLM must infer the actual idea text through this noise. The clean `completed_ideas()` extractor already exists (line 1546) and strips exactly this metadata, but `generate_ideas_llm` never uses it.

**Specific evidence**

- `generate_ideas_llm` (line 1456): `client.messages.create(model="claude-3-5-sonnet-20241022", max_tokens=1200, ...)`
- `ANTHROPIC_API_KEY` read at line 1462; absent from README's env-var table (lines 358–406)
- `AUTO_GENERATION_MIN = 3` (line 1453): no env-var override
- `history` built from raw `DONE_FILE` lines (lines 1513–1514) rather than from `completed_ideas()` (line 1546)
- `auto_generate_ideas` called on every `process_provider` invocation (line 2338), before the trigger gate; if the queue stays near-empty and the API succeeds, generation runs every `CHECK_INTERVAL` seconds
- The `generate` command is listed in the module docstring (line 36) but not in the README

---

## Spec

### Goal

Make LLM-based idea generation explicit, configurable, and consistent with the established model-selection pattern; eliminate silent cross-budget billing; clean up the context fed to the model.

### Approach

1. Introduce two new env vars: `LLM_IDEAS_ENABLED` (off by default) and `LLM_IDEAS_MODEL` (inherits `CLAUDE_MODEL`).
2. Keep the Anthropic SDK path for now but only activate it when `LLM_IDEAS_ENABLED=1`.
3. Replace the raw-lines history argument with the output of `completed_ideas()`.
4. Document the feature and both env vars in the README.

### Specific Changes

**1. New env vars** (near line 1453)

```python
AUTO_GENERATION_MIN = int(os.getenv("AUTO_GENERATION_MIN", "3"))
LLM_IDEAS_ENABLED = os.getenv("LLM_IDEAS_ENABLED", "0").strip() == "1"
LLM_IDEAS_MODEL = os.getenv("LLM_IDEAS_MODEL", CLAUDE_MODEL or "claude-sonnet-4-6").strip()
```

`LLM_IDEAS_ENABLED` defaults to `0` (off), so the LLM path is strictly opt-in. `LLM_IDEAS_MODEL` inherits `CLAUDE_MODEL` so a user who sets that once gets consistent model selection everywhere. Both can be overridden independently.

**2. Gate `generate_ideas_llm` on `LLM_IDEAS_ENABLED`** (line 1508 in `auto_generate_ideas`)

```python
if len(suggestions) < AUTO_GENERATION_MIN:
    if LLM_IDEAS_ENABLED:
        projects = ...
        llm_ideas = generate_ideas_llm(projects, done, count=AUTO_GENERATION_MIN)
        ...
    # else: fall through to suggestions (possibly empty — no LLM call)
```

When `LLM_IDEAS_ENABLED=0` and suggestions are exhausted, log a one-time notice: `"LLM idea generation is available (set LLM_IDEAS_ENABLED=1 + ANTHROPIC_API_KEY to enable); skipping."` but never error.

**3. Pass `LLM_IDEAS_MODEL` to the API call** (line 1483)

```python
resp = client.messages.create(
    model=LLM_IDEAS_MODEL,
    max_tokens=1200,
    messages=[{"role": "user", "content": prompt}],
)
```

Remove the hardcoded `"claude-3-5-sonnet-20241022"`.

**4. Replace raw-lines history with `completed_ideas()`** (lines 1513–1514 in `auto_generate_ideas`)

```python
# Before (raw log lines with timestamps and status codes):
done = [ln.strip() for ln in DONE_FILE.read_text().splitlines() if ln.strip()]

# After (clean idea text only):
done = sorted(completed_ideas())
```

Pass `done` to `generate_ideas_llm` as before; the LLM receives clean idea text instead of metadata-laden log lines.

**5. README additions** (Configuration table, after `SUGGESTIONS_FILE`)

| Var | Default | Meaning |
|---|---|---|
| `AUTO_GENERATION_MIN` | `3` | Generate new ideas when fewer than this many are pending |
| `LLM_IDEAS_ENABLED` | `0` | `1` enables LLM-based idea generation via the Anthropic API (requires `ANTHROPIC_API_KEY`; bills your API account, not your Claude Code subscription) |
| `LLM_IDEAS_MODEL` | `=$CLAUDE_MODEL or claude-sonnet-4-6` | Model used for LLM idea generation; inherits `CLAUDE_MODEL` if set |

Add a short paragraph under a new "LLM idea generation (opt-in)" heading explaining the two billing budgets and that this feature is off by default.

**6. No change to the deterministic `suggestions`-pool path**

The existing `refill_from_suggestions` (single random suggestion) and the `suggestions[:AUTO_GENERATION_MIN]` path in `auto_generate_ideas` are unchanged; they remain the default behaviour when `LLM_IDEAS_ENABLED=0`.

### Acceptance Criteria

1. With `LLM_IDEAS_ENABLED` unset (default), `auto_generate_ideas` never calls `generate_ideas_llm`, even if `ANTHROPIC_API_KEY` is present in the environment.
2. With `LLM_IDEAS_ENABLED=1`, `LLM_IDEAS_MODEL=claude-haiku-4-5-20251001`, the API call uses that model, not `"claude-3-5-sonnet-20241022"`.
3. `LLM_IDEAS_MODEL` defaults to `CLAUDE_MODEL` when `CLAUDE_MODEL` is set, so a user who pins a model gets consistent model selection throughout.
4. The `history` passed to `generate_ideas_llm` contains clean idea text (no timestamps, no status brackets, no run-dir suffixes).
5. `AUTO_GENERATION_MIN` is readable from the env var; the `validate` command reports the active value.
6. When suggestions are exhausted and `LLM_IDEAS_ENABLED=0`, a log line informs the user how to enable LLM generation instead of silently producing an empty result.
7. All three new env vars appear in the README configuration table.
8. New unit tests cover: (a) `LLM_IDEAS_ENABLED=0` never invokes `generate_ideas_llm`; (b) `generate_ideas_llm` is called with `LLM_IDEAS_MODEL` not the old hardcoded id; (c) `auto_generate_ideas` passes clean idea text from `completed_ideas()` rather than raw log lines.
