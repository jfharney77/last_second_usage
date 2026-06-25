# Critique & Spec: last_second_usage

## Criticism

**Ideas that name a target project run in empty scratch directories with no access to that project's codebase, producing isolated prototypes that require manual integration rather than actual contributions.**

Every idea execution creates a fresh empty directory under `runs/<timestamp>-<slug>/` (see `_make_run_dir`, line 1893) and runs `claude -p` with `cwd=run_dir` (line 1936). The `IDEA_PROMPT` (line 361) even announces "the current (empty) directory" as the workspace. Meanwhile, all ideas follow the convention "For the <project> project: …" — the project name is already parsed throughout the code (for scoring at line 1258, for logging at line 1274, for de-duplication at line 1510) — but it is never used to route execution to the actual project directory.

The consequence: when Claude runs an idea like "For the triptris project: [Polish] Cost-savings callout in the plan summary", it has no knowledge of `App.jsx`, the costs table structure, or any existing code. It produces a standalone prototype in `runs/20260622-.../` that the user must manually reconcile with the real codebase — defeating the stated goal of burning quota productively.

The `ideas_done.txt` history makes the gap concrete: 27 entries carry `-> in-place-direct` (these are high-quality runs executed directly inside the target project via an ad-hoc workflow outside `last_second.py`), while the remaining runs land in timestamped scratch dirs. The tool itself has no mechanism to produce the in-place-direct outcome.

**Specific evidence:**
- `IDEA_PROMPT` (line 361): `"Work autonomously in the current (empty) directory."`
- `_execute_run_standard` (line 1936): `subprocess.run(cmd, cwd=run_dir, ...)`  — `run_dir` is always a new, empty directory
- `CLAUDE_PROVIDER.build_cmd` (line 1827): no `--workspace` or path argument passed to `claude -p`
- Zero occurrences of `PROJECT_DIRS`, `project_dir`, `workspace`, or `--cwd` in `last_second.py`
- Project name parsing already exists (`re.search(r"For the (\S+) project", ...)`) but its return value is only used for scoring and deduplication, never for execution routing

---

## Spec

### Goal
Allow ideas that name a specific project to run with `cwd` set to that project's actual directory, giving Claude access to the existing codebase so changes are made in-place (the `in-place-direct` outcome that already represents the tool's best runs).

### Approach
Add an optional `PROJECT_DIRS` configuration: a mapping from project name (as it appears in idea text) to an absolute path. When a resolved path exists, `run_idea` runs the provider inside it; when no mapping is found, fall back to the current scratch-dir behavior unchanged.

### Specific Changes

**1. New env var: `PROJECT_DIRS`**

```
PROJECT_DIRS=triptris:/home/john/fable5/triptris,slides2video:/home/john/fable5/slides2video
```

Parse on startup into a `dict[str, Path]` (case-insensitive key match). A missing or malformed entry is logged and skipped; never blocks a run.

**2. New helper: `resolve_project_dir(idea: str) -> Path | None`** (near `_make_run_dir`)

```python
def resolve_project_dir(idea: str) -> "Path | None":
    if not _PROJECT_DIRS:
        return None
    m = re.search(r"For the (\S+) project", idea, re.I)
    if not m:
        return None
    name = m.group(1).lower()
    path = _PROJECT_DIRS.get(name)
    if path and path.is_dir():
        return path
    return None
```

**3. Update `run_idea` (line 2090): choose `cwd` before creating a run dir**

```python
project_dir = resolve_project_dir(clean_idea)
if project_dir:
    run_dir = project_dir
    run_dir_label = "in-place-direct"   # matches existing done-log convention
else:
    run_dir = _make_run_dir(clean_idea)
    run_dir_label = run_dir.name
```

Pass `run_dir` to `_execute_run` unchanged (already takes a `Path`). For in-place runs the output transcript is written into the project dir — not ideal for archiving — so write it to a temp subdir inside the project (e.g., `.last_second_run/`) and remove it after bundling, or write it to `RUNS_DIR` as a sibling.

Simplest approach: for in-place runs, still create a `runs/<timestamp>-<slug>/` dir for logs/transcript, but pass `cwd=project_dir` to the subprocess instead of `cwd=run_dir`. The output transcript in the run dir records what happened; the actual file changes land in the project.

**4. Updated `IDEA_PROMPT` (line 361)**

Add a conditional second paragraph when a project dir is passed:

```python
IDEA_PROMPT_WITH_PROJECT = IDEA_PROMPT + """\

You are working directly inside the existing project repository at the
current directory. Read existing files before making changes. Keep your
work consistent with the existing code style, test conventions, and
build system. Write your SUMMARY.md to the project root.
"""
```

Select the right template in `Provider.build_cmd` based on whether the resolved dir was found (pass as a flag or second closure argument).

**5. `status` and `plan` output**

When `PROJECT_DIRS` is set, `cmd_status` prints the configured project→path mapping so the user can verify routing before a run.

**6. README addition**

Document `PROJECT_DIRS` under Configuration, with the example mapping format and a note that un-mapped ideas still run in scratch dirs (backward-compatible default).

### Acceptance Criteria

1. `PROJECT_DIRS=triptris:/home/john/fable5/triptris python3 last_second.py run-one` executes `claude -p` with `cwd=/home/john/fable5/triptris` when the next idea starts with "For the triptris project:".
2. A `plan` dry-run shows `cwd: in-place (/home/john/fable5/triptris)` for routed ideas and `cwd: scratch` for unrouted ones.
3. When `PROJECT_DIRS` is unset (the default), behavior is identical to today.
4. A malformed or non-existent path in `PROJECT_DIRS` logs a warning and falls back to scratch-dir mode — no crash, no silent wrong behavior.
5. `ideas_done.txt` entries for in-place runs carry `-> in-place-direct` (matching the existing convention already present in the history).
6. Existing tests pass without modification. New unit tests cover `resolve_project_dir` (match, no-match, missing path, `PROJECT_DIRS` unset).
