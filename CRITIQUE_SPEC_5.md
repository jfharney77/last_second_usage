# Critique & Spec 5

## Criticism

**The usage ceiling (`MAX_USAGE_PERCENT`, default 95%) is enforced only at batch boundaries, but `MAX_PARALLEL_IDEAS` ideas run concurrently within a batch — so once `MAX_PARALLEL_IDEAS > 1`, a single batch dispatched at, say, 80% can blow straight through the 95% guardrail to 100%+, because usage isn't re-measured until the whole concurrent batch has already finished. The tool's core safety property is checked at the wrong granularity for its own concurrency feature.**

The run loop checks usage, then pops and runs a *batch* concurrently, then re-checks (`last_second.py:2360-2398`):

```python
# (usage threshold checked here; break if already past)
batch = []
for _ in range(MAX_PARALLEL_IDEAS):
    idea = pop_ready_idea()
    ...
    batch.append(idea)
...
budget = min(IDEA_TIMEOUT, max(60, int(minutes_left * 60)))
if len(batch) == 1:
    statuses = [run_idea(provider, batch[0], budget)]
else:
    with ThreadPoolExecutor(max_workers=len(batch)) as pool:
        statuses = list(pool.map(lambda i: run_idea(provider, i, budget), batch))
...
minutes_left, percent, active = provider.get_window()   # usage re-measured ONLY here
```

The gate that protects the ceiling runs *before* the batch; the next measurement runs *after* the entire concurrent batch completes. Nothing samples usage while up to `MAX_PARALLEL_IDEAS` `claude -p` runs are simultaneously consuming the same 5-hour window.

`MAX_USAGE_PERCENT` exists precisely to *stop* before the allotment is exhausted — the README frames it as "skip if usage is already past this," i.e. leave headroom (e.g. so real interactive work later in the window isn't starved). With concurrency that guarantee breaks:

| Setup | Behavior |
|-------|----------|
| `MAX_PARALLEL_IDEAS=1` (default) | One idea per check; overshoot bounded to one idea — acceptable |
| `MAX_PARALLEL_IDEAS=4`, usage at 80% when batch dispatched | 4 ideas run at once; each can add several % ; usage isn't checked again until all 4 finish — final usage can land well past 95%, even at 100% |

So the very feature added for throughput (parallel ideas) silently defeats the spend ceiling that is the tool's reason for being careful. And because the check is `percent < MAX_USAGE_PERCENT` evaluated once per batch, the overshoot scales with `MAX_PARALLEL_IDEAS`: the more parallelism configured, the further past the ceiling a batch can run. The tool can consume the entire remaining allowance it was supposed to cap — the opposite of "only if you haven't already used most of your allotment."

---

## Spec

### Goal

Honor `MAX_USAGE_PERCENT` as a real ceiling regardless of `MAX_PARALLEL_IDEAS`: a batch must not knowingly push usage past the cap, and overshoot must be bounded and small.

### Approach

Size each batch against the *remaining headroom* to the cap rather than always launching `MAX_PARALLEL_IDEAS`, and sample usage mid-batch so a fast-rising window halts further dispatch. Keep parallelism for throughput when there's ample headroom; shrink it as the cap approaches.

### Specific Changes

**1. `last_second.py` — headroom-aware batch sizing.** Before popping a batch, compute remaining headroom `MAX_USAGE_PERCENT - percent` and an estimate of per-idea cost (a rolling average of recent per-idea usage deltas, persisted alongside the other `.json` state). Cap the batch to `min(MAX_PARALLEL_IDEAS, floor(headroom / est_per_idea_pct))`, and never dispatch a parallel batch when headroom is below one estimated idea's cost (fall back to a single idea or stop).

**2. `last_second.py` — mid-batch usage sampling.** While a parallel batch runs, poll `provider.get_window()` on an interval; if usage crosses `MAX_USAGE_PERCENT`, stop scheduling any further batches (in-flight ideas finish, but no new batch starts) and set the backoff, rather than waiting for the whole batch to complete before noticing.

**3. `last_second.py` — conservative default + warning.** Document that `MAX_PARALLEL_IDEAS > 1` widens worst-case overshoot, and log the projected post-batch usage (`percent + batch_size * est_per_idea_pct`) before dispatch so the operator can see the risk.

**4. Telemetry.** Emit a gauge for "max usage observed" vs `MAX_USAGE_PERCENT` so overshoot is visible after the fact.

### Acceptance Criteria

1. With `MAX_PARALLEL_IDEAS=4` and usage at 80% with a per-idea cost estimate of ~8%, the next batch is sized to ≤2 ideas (not 4), keeping projected usage ≤ ~96%, and a subsequent batch is not dispatched once the cap is crossed.
2. When remaining headroom is below one estimated idea's cost, no parallel batch is dispatched.
3. Mid-batch, if usage crosses `MAX_USAGE_PERCENT`, no new batch starts and backoff is set.
4. `MAX_PARALLEL_IDEAS=1` behavior is unchanged.
5. A test simulating a usage window that rises with each concurrent idea asserts final usage never exceeds the cap by more than one estimated idea's cost.
