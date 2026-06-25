# Critique & Spec: last_second_usage — Cross-Process File Race

## Criticism

**`_FILE_LOCK` is a per-process in-memory lock; it provides no mutual exclusion when two `last_second.py` processes run simultaneously — a pattern the README explicitly documents and promotes.**

Every queue mutation (`pop_idea`, `requeue_idea`, `requeue_idea_bottom`, `pop_ready_idea`, `mark_done`, and the retry-state helpers) holds `_FILE_LOCK` (line 869), a `threading.RLock()`. Within a single process this correctly serializes the `ThreadPoolExecutor` workers spawned by `MAX_PARALLEL_IDEAS`. But across OS processes each invocation gets its own independent `RLock` object, so the lock provides no isolation at all.

The README actively promotes two patterns that produce simultaneous processes:

1. **watch + cron**: "Watch mode is simplest: keep `python3 last_second.py watch` in a terminal. Or cron it every 5 minutes." Running both at once (the cron fires while watch is sleeping) creates two live processes.
2. **watch + Discord bot**: `python3 last_second.py discord` is a long-lived bot that executes `!run` and `!check` commands, each of which calls `pop_idea` and `run_idea`, while a `watch` loop can be running in parallel.

Every file mutation is a non-atomic **read → mutate → write** sequence:

```python
# pop_idea (line 879) — two concurrent processes both read the same file before
# either one writes, then both remove "the first idea" from their copy and write back.
lines = IDEAS_FILE.read_text().splitlines()   # <-- both processes see the same lines
...
IDEAS_FILE.write_text(...)                    # <-- last writer wins; one idea is silently skipped
```

The failure modes are concrete:

- **Duplicate pops**: both processes dequeue the same idea; it runs twice and burns double quota.
- **Lost ideas**: the second writer overwrites the first writer's queue; an idea that was just requeued (retry/limit-requeue) disappears.
- **Corrupted `ideas_done.txt`**: `mark_done` (line 1574) opens the file in append mode inside `_FILE_LOCK`, which is fine for intra-process use — but two processes can interleave lines mid-line if they append simultaneously on the same OS file descriptor.
- **Corrupted retry state**: `.idea_retries.json` and `.idea_retry_backoff.json` are read-parse-mutate-write in `_FILE_LOCK` — again, no OS-level protection.

Two additional writes violate even the intra-process lock discipline:

- **`auto_generate_ideas` (line 1527–1531)**: reads then writes `IDEAS_FILE` outside `_FILE_LOCK`, so it races with any concurrent thread even in the single-process `MAX_PARALLEL_IDEAS` case.
- **`cmd_prioritize` (line 1295)**: writes `IDEAS_FILE` outside `_FILE_LOCK`.

**Specific evidence:**

- `_FILE_LOCK = threading.RLock()` (line 869) — Python stdlib, not OS-level
- `pop_idea` (line 879): `read_text()` then `write_text()` inside `_FILE_LOCK` — correct only for one process
- README: watch + cron documented together as equivalent options; Discord bot is a long-lived concurrent process
- `auto_generate_ideas` (line 1531): `IDEAS_FILE.write_text(...)` with no lock at all
- `cmd_prioritize` (line 1295): `IDEAS_FILE.write_text(...)` with no lock at all

---

## Spec

### Goal

Make all shared-file mutations safe under concurrent processes (watch + cron, watch + Discord bot, or any other multi-process usage), while also closing the two intra-process lock gaps.

### Approach

Wrap every shared-file mutation in an OS-level advisory lock using a `.lock` file beside each state file (or a single shared `.queue.lock`). Python's `fcntl.flock` on POSIX is sufficient and needs no dependencies; a portable fallback using an atomic `mkdir` lock directory works on both POSIX and Windows. The existing `_FILE_LOCK` threading lock remains as the first layer (fast path for the intra-process `ThreadPoolExecutor` workers); the OS-level lock becomes the second layer that the per-process threading lock nests inside.

### Specific Changes

**1. Add `_os_lock` context manager** (near line 869, after `_FILE_LOCK`)

```python
import contextlib, fcntl

_QUEUE_LOCK_FILE = BASE_DIR / ".queue.lock"

@contextlib.contextmanager
def _os_lock():
    """Advisory OS-level lock around shared state file mutations.

    Combines with _FILE_LOCK so the call site acquires both:
        with _FILE_LOCK, _os_lock():
            ...
    Uses a dedicated .queue.lock sentinel file so the lock fd is stable
    and never the file being mutated (avoids fd-reuse confusion on Linux).
    """
    fd = os.open(_QUEUE_LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
```

For Windows compatibility (WSL is POSIX so this is not strictly needed, but if desired): fall back to a try-mkdir lock directory approach when `fcntl` is unavailable.

**2. Update every mutation call site** to hold `_os_lock()` as the outermost guard:

| Function | Current | After |
|---|---|---|
| `pop_idea` (line 881) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `requeue_idea` (line 896) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `requeue_idea_bottom` (line 903) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `pop_ready_idea` (line 1051) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `_bump_retries` (line 957) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `clear_retries` (line 965) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `set_retry_backoff` (line 999) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `clear_retry_backoff` (line 1006) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `save_preset` (line 1327) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `delete_preset` (line 1339) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `load_preset` (line 1354) | `with _FILE_LOCK:` | `with _FILE_LOCK, _os_lock():` |
| `mark_done` (line 1574) | `with _FILE_LOCK, DONE_FILE.open(...)` | `with _FILE_LOCK, _os_lock(), DONE_FILE.open(...)` |

**3. Fix the two unlocked writes**

- `auto_generate_ideas` (line 1527): wrap the read-then-write in `with _FILE_LOCK, _os_lock():`
- `cmd_prioritize` (line 1290): wrap `IDEAS_FILE.write_text(...)` in `with _FILE_LOCK, _os_lock():`

**4. Back-off / timeout for lock acquisition**

`fcntl.LOCK_EX` blocks indefinitely. Add a non-blocking attempt first:

```python
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    log("Queue lock contended; waiting (another process is modifying the queue)...")
    fcntl.flock(fd, fcntl.LOCK_EX)   # block until the other process releases
```

Log contention but never give up — a blocked `pop_idea` is safer than a duplicate pop.

**5. No API or behavioral change**

All existing env vars, commands, and the `_FILE_LOCK` intra-process layer are unchanged. `_os_lock` is an implementation detail invisible to callers. The `.queue.lock` file is safe to `.gitignore`.

### Acceptance Criteria

1. Running `watch` in one terminal and `python3 last_second.py check` from a second terminal simultaneously does not result in the same idea being dequeued by both processes (verified by temporarily slowing `pop_idea` with a `time.sleep` before the write and running two concurrent `check` commands).
2. With `MAX_PARALLEL_IDEAS=3` and a queue of 3 ideas in a single process, each idea is popped exactly once (existing behavior, unchanged).
3. Two concurrent `mark_done` calls from different processes produce two distinct lines in `ideas_done.txt`, neither truncated nor interleaved mid-line.
4. A contended lock acquisition logs the "waiting" line and then succeeds — no crash, no silent data loss.
5. `auto_generate_ideas` called concurrently with `pop_idea` from the same process (via ThreadPoolExecutor) does not corrupt `ideas.txt`.
6. The `.queue.lock` file is created on first use and can be safely deleted while the tool is not running with no ill effect.
7. Existing tests pass without modification. New tests cover: (a) two concurrent `pop_idea` calls via threads return distinct ideas; (b) `auto_generate_ideas` is covered by `_FILE_LOCK` + `_os_lock`.
