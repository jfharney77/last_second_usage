# Deferred actions

Steps from `IMPROVEMENT_SPEC_2026-09-11.md` that delete, move, or overwrite
existing data, or that need a live run to verify. None of them were done
automatically. Each one lists what to check first.

## 1. Delete the legacy idea lists (spec item 3)

The spec says to delete the old files after migrating. They are still in place.

Check first:
```bash
cd /home/john/fable5/last_second_usage
python3 scripts/migrate_ideas.py --verify-only   # must print "Round trip OK"
python3 last_second.py list --all | head         # store looks right
grep -vc '^\s*\(#\|$\)' ideas_B.txt ideas_C.txt ideas_D.txt ideas_triptris.txt ideas_tutorials.txt  # all 0
```
Then:
```bash
git rm ideas_B.txt ideas_C.txt ideas_D.txt ideas_triptris.txt ideas_tutorials.txt
git commit -m "Remove legacy idea lists (migrated to ideas/)"
```
Keep `ideas.txt` (now an inbox other tools append to) and `ideas_done.txt`
(generated from `ideas/`). `.idea_retries.json` is gitignored and untracked;
its two counts are now `attempts` in `ideas/`. Retry backoff still writes it
during live retries, so leave it, or `rm` it only while nothing is running.

## 2. Move run outputs out of the repo (spec item 5)

`runs/` holds 805 run directories, 8.6 MB: 227 of the 233 Python files on
disk, 45 of 46 HTML files, and all 29 JS files. It is gitignored, so git does not carry them, but they still sit
inside the tool's directory. `RUNS_DIR` can now point elsewhere.

Check first: no `watch`, `check`, or dashboard process running
(`pgrep -af last_second`), and enough space at the destination
(`du -sh runs`).
```bash
mkdir -p ~/last_second_runs
rsync -a runs/ ~/last_second_runs/          # copy first
diff -rq runs ~/last_second_runs && echo same
export RUNS_DIR=~/last_second_runs          # add to shell profile / cron line / dashboard env
python3 last_second.py archive --limit 3    # archive search still finds runs
# only after confirming the above:
rm -rf runs
```

## 3. Delete `watch.log` or rotate it

It is gitignored (and untracked). 126 KB. Nothing requires removing it.

## 4. Give migrated ideas a target, or leave them parked

22 ideas came across as `failed` (16) or `parked` (6) with no `dir` or `goal`.
None will run until given both.
```bash
python3 last_second.py list --status failed
python3 last_second.py list --status parked
python3 last_second.py retry 0023 --dir /home/john/fable5/<project> --goal "<one line>"
```

## 5. Check the first unattended run under the new rules

The launch gates and sandbox were tested only against mocked `ccusage` output
and a mocked `claude` binary. No real run was started.

Check first: an idea with a real `dir` and `goal` is pending, and `plan` shows it
under "Would run" with the directory and `--permission-mode acceptEdits`.
```bash
python3 last_second.py status     # every gate listed with pass/STOP
python3 last_second.py plan
python3 last_second.py run-one    # spends quota: runs the next idea now
python3 last_second.py report --last 1d
```
After the run, confirm nothing changed outside the declared directory
(`git -C <dir> status`, and `git status` in this repo).

## 6. Review inherited Claude Code permissions

`--permission-mode acceptEdits` limits auto-accepted edits to the working
directory, but headless runs also inherit `permissions.allow` rules from
`~/.claude/settings.json`. An allowed `Bash` rule lets a run write anywhere.
Check before relying on the sandbox:
```bash
grep -n -A20 '"allow"' ~/.claude/settings.json
```
If that shows broad Bash rules, either narrow them or add a restriction to
`CLAUDE_FLAGS` (for example `--disallowedTools Bash`) after checking your
installed `claude --help` for the exact flag name.

## 7. Paid API calls from idea generation

Not part of this spec, but found while triaging: `generate_ideas_llm` calls
the Anthropic API with `ANTHROPIC_API_KEY` (metered billing) when fewer than
three unused suggestions remain. It is listed as P1 in `ROADMAP.md`. Until it
is fixed, check whether the key is set in the environment that runs `watch` or
cron:
```bash
env | grep -c ANTHROPIC_API_KEY
```
