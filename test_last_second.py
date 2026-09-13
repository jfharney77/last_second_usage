"""Tests for last_second.py — focused on the safety-critical paths.

The core invariant under test: nothing here should ever cause a spend on bad
data. A malformed/empty/missing ccusage payload, an unsizable allotment, or a
corrupted state file must all degrade to "no active window / do nothing"
rather than crashing or proceeding.

All `ccusage` (npx) calls are mocked — no real subprocess ever runs.
"""

import datetime as dt
import json
import types
from pathlib import Path

import pytest

import last_second as ls


# ---------- helpers / fixtures ----------

def _proc(stdout="", stderr="", returncode=0):
    """A stand-in for subprocess.run's CompletedProcess."""
    return types.SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)


def _blocks_payload(blocks):
    return json.dumps({"blocks": blocks})


def _active_block(total_tokens, minutes_left=30):
    end = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=minutes_left)
    return {"isActive": True, "isGap": False,
            "endTime": end.isoformat().replace("+00:00", "Z"),
            "totalTokens": total_tokens}


def _past_block(total_tokens, is_gap=False):
    return {"isActive": False, "isGap": is_gap, "totalTokens": total_tokens}


def _decl(idea, target_dir, goal="ship it"):
    """An idea line carrying the sandbox declaration run_idea now requires."""
    return f"{idea} [dir={target_dir}] [goal={goal}]"


@pytest.fixture(autouse=True)
def _isolate_state(monkeypatch, tmp_path):
    """Keep the state files added for the launch gate and the ideas/ store out of
    the real repo, for every test (they are written as a side effect of a window
    read or a launch, not only by the tests that assert on them)."""
    monkeypatch.setattr(ls, "USAGE_STATE_FILE", tmp_path / ".usage_state.json")
    monkeypatch.setattr(ls, "BLOCK_LAUNCHES_FILE", tmp_path / ".block_launches.json")
    monkeypatch.setattr(ls, "RUN_RECORDS_FILE", tmp_path / ".run_records.jsonl")
    monkeypatch.setattr(ls, "IDEAS_DIR", tmp_path / "ideas")
    monkeypatch.setattr(ls, "_USAGE_FAULT", None)
    monkeypatch.setattr(ls, "_LAST_BASIS", None)


@pytest.fixture
def mock_ccusage(monkeypatch, tmp_path):
    """Return a setter that wires get_window to a canned ccusage result.

    Pass a payload string (or raise/exit kwargs) to control what the mocked
    `ccusage` call produces. find_tool is stubbed so no PATH lookup happens.
    TOKEN_CACHE_FILE is redirected into a temp dir so the auto-limit cache one
    test writes can't leak into the next.
    """
    monkeypatch.setattr(ls, "find_tool", lambda name: name)
    monkeypatch.setattr(ls, "TOKEN_CACHE_FILE", tmp_path / ".token_cache.json")

    def _set(stdout="", stderr="", returncode=0, raises=None):
        def fake_run(*args, **kwargs):
            if raises is not None:
                raise raises
            return _proc(stdout=stdout, stderr=stderr, returncode=returncode)
        monkeypatch.setattr(ls.subprocess, "run", fake_run)

    return _set


@pytest.fixture
def state_files(monkeypatch, tmp_path):
    """Redirect every on-disk state file into a temp dir."""
    paths = {
        "BACKOFF_FILE": tmp_path / ".limit_backoff",
        "RETRIES_FILE": tmp_path / ".idea_retries.json",
        "RETRY_BACKOFF_FILE": tmp_path / ".idea_retry_backoff.json",
        "IDEAS_FILE": tmp_path / "ideas.txt",
        "DONE_FILE": tmp_path / "ideas_done.txt",
        "SUGGESTIONS_FILE": tmp_path / "IDEAS_SUGGESTIONS.md",
        "PRESETS_FILE": tmp_path / ".run_presets.json",
    }
    for name, p in paths.items():
        monkeypatch.setattr(ls, name, p)
    return paths


# ---------- get_window ----------

def test_zero_history_auto_limit_percent_none(mock_ccusage, monkeypatch):
    """auto TOKEN_LIMIT with no completed block -> percent is None (unknown)."""
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    mock_ccusage(stdout=_blocks_payload([_active_block(5000)]))
    minutes_left, percent, active = ls.get_window()
    assert active is not None
    assert percent is None  # cannot size the allotment
    assert minutes_left > 0


def test_auto_limit_reused_from_cache(mock_ccusage, monkeypatch):
    """A fresh auto-mode cache supplies the limit without scanning history."""
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    monkeypatch.setattr(ls, "AUTO_LIMIT_TTL", 600)
    # First call has a completed block (10000) -> caches limit=10000.
    mock_ccusage(stdout=_blocks_payload([_past_block(10000), _active_block(2500)]))
    _, percent1, _ = ls.get_window()
    assert percent1 == pytest.approx(25.0)
    # Second call drops the history; without the cache the limit would be
    # unsizable (percent None), but the fresh cache keeps it at 10000.
    mock_ccusage(stdout=_blocks_payload([_active_block(5000)]))
    _, percent2, _ = ls.get_window()
    assert percent2 == pytest.approx(50.0)


def test_auto_limit_cache_disabled_recomputes(mock_ccusage, monkeypatch):
    """AUTO_LIMIT_TTL<=0 disables reuse, so a lost history yields percent None."""
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    monkeypatch.setattr(ls, "AUTO_LIMIT_TTL", 0)
    mock_ccusage(stdout=_blocks_payload([_past_block(10000), _active_block(2500)]))
    ls.get_window()
    mock_ccusage(stdout=_blocks_payload([_active_block(5000)]))
    _, percent, _ = ls.get_window()
    assert percent is None


def test_malformed_json_does_nothing(mock_ccusage):
    mock_ccusage(stdout="{ this is not valid json")
    assert ls.get_window() == (None, None, None)


def test_partial_schema_missing_blocks_key(mock_ccusage):
    mock_ccusage(stdout=json.dumps({"unexpected": True}))
    assert ls.get_window() == (None, None, None)


def test_blocks_not_a_list(mock_ccusage):
    mock_ccusage(stdout=json.dumps({"blocks": "nope"}))
    assert ls.get_window() == (None, None, None)


def test_no_active_block(mock_ccusage):
    mock_ccusage(stdout=_blocks_payload([_past_block(1000), _past_block(0, is_gap=True)]))
    assert ls.get_window() == (None, None, None)


def test_empty_output_does_nothing(mock_ccusage):
    mock_ccusage(stdout="   \n")
    assert ls.get_window() == (None, None, None)


def test_nonzero_exit_does_nothing(mock_ccusage):
    mock_ccusage(stdout="", stderr="boom", returncode=1)
    assert ls.get_window() == (None, None, None)


def test_subprocess_error_does_nothing(mock_ccusage):
    mock_ccusage(raises=OSError("npx blew up"))
    assert ls.get_window() == (None, None, None)


def test_tool_missing_does_nothing(monkeypatch):
    def boom(name):
        raise RuntimeError("'npx' not found")
    monkeypatch.setattr(ls, "find_tool", boom)
    assert ls.get_window() == (None, None, None)


def test_active_block_bad_endtime(mock_ccusage):
    bad = {"isActive": True, "isGap": False, "endTime": "not-a-date", "totalTokens": 10}
    mock_ccusage(stdout=_blocks_payload([bad]))
    assert ls.get_window() == (None, None, None)


def test_active_block_missing_tokens(mock_ccusage):
    end = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=20)).isoformat()
    bad = {"isActive": True, "isGap": False, "endTime": end}  # no totalTokens
    mock_ccusage(stdout=_blocks_payload([bad]))
    assert ls.get_window() == (None, None, None)


def test_usage_exactly_at_threshold_boundary(mock_ccusage, monkeypatch):
    """Usage sized to land precisely on MAX_USAGE_PERCENT (95%)."""
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    monkeypatch.setattr(ls, "MAX_USAGE_PERCENT", 95.0)
    blocks = [_past_block(1000), _active_block(950)]
    mock_ccusage(stdout=_blocks_payload(blocks))
    minutes_left, percent, active = ls.get_window()
    assert percent == pytest.approx(95.0)
    # The check loop guards with `percent >= MAX_USAGE_PERCENT`, so a value
    # exactly on the boundary must NOT spend.
    assert percent >= ls.MAX_USAGE_PERCENT


def test_explicit_token_limit(mock_ccusage, monkeypatch):
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "2000")
    mock_ccusage(stdout=_blocks_payload([_active_block(500)]))
    _, percent, _ = ls.get_window()
    assert percent == pytest.approx(25.0)


# ---------- copilot usage window ----------
#
# The Copilot provider shares the safety contract: any missing/malformed usage
# reading must degrade to (None, None, None) so no spend happens on bad data.

def _iso_in(minutes):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=minutes)).isoformat()


@pytest.fixture
def copilot_file(monkeypatch, tmp_path):
    """Point the Copilot provider at a temp usage file and disable the cmd source."""
    path = tmp_path / ".copilot_usage.json"
    monkeypatch.setattr(ls, "COPILOT_USAGE_FILE", path)
    monkeypatch.setattr(ls, "COPILOT_USAGE_CMD", "")
    return path


def test_copilot_no_source_no_window(copilot_file):
    # File absent and no command configured -> simply no window, no crash.
    assert ls.get_copilot_window() == (None, None, None)


def test_copilot_used_limit_percent(copilot_file):
    copilot_file.write_text(json.dumps({"used": 270, "limit": 300, "reset_at": _iso_in(600)}))
    minutes_left, percent, meta = ls.get_copilot_window()
    assert percent == pytest.approx(90.0)
    assert 0 < minutes_left <= 600
    assert meta["used"] == 270


def test_copilot_explicit_percent_wins(copilot_file):
    copilot_file.write_text(json.dumps({"percent": 42.5, "reset_at": _iso_in(120)}))
    _, percent, _ = ls.get_copilot_window()
    assert percent == pytest.approx(42.5)


def test_copilot_reset_only_percent_unknown(copilot_file):
    # Reset time present but no usage numbers -> percent unknown, not 0%.
    copilot_file.write_text(json.dumps({"reset_at": _iso_in(30)}))
    minutes_left, percent, meta = ls.get_copilot_window()
    assert percent is None
    assert meta is not None and minutes_left is not None


def test_copilot_missing_reset_no_window(copilot_file):
    copilot_file.write_text(json.dumps({"used": 10, "limit": 100}))  # no reset time
    assert ls.get_copilot_window() == (None, None, None)


def test_copilot_malformed_json_no_window(copilot_file):
    copilot_file.write_text("{ not json")
    assert ls.get_copilot_window() == (None, None, None)


def test_copilot_alt_field_spellings(copilot_file):
    # quota (not limit) + resetAt (not reset_at) must still parse.
    copilot_file.write_text(json.dumps({"used": 50, "quota": 200, "resetAt": _iso_in(45)}))
    _, percent, _ = ls.get_copilot_window()
    assert percent == pytest.approx(25.0)


def test_copilot_usage_cmd_source(monkeypatch):
    monkeypatch.setattr(ls, "COPILOT_USAGE_CMD", "doesnt-matter")
    monkeypatch.setattr(ls, "find_tool", lambda name: name)
    payload = json.dumps({"percent": 88, "reset_at": _iso_in(10)})

    def fake_run(*args, **kwargs):
        return _proc(stdout=payload, returncode=0)
    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    _, percent, _ = ls.get_copilot_window()
    assert percent == pytest.approx(88.0)


def test_copilot_provider_opt_in(monkeypatch):
    monkeypatch.setattr(ls, "COPILOT_ENABLED", False)
    assert [p.name for p in ls.providers()] == ["claude"]
    monkeypatch.setattr(ls, "COPILOT_ENABLED", True)
    assert [p.name for p in ls.providers()] == ["claude", "copilot"]


# ---------- copilot setup diagnostics (`copilot-usage`) ----------
#
# The diagnostics must distinguish the several ways a window reads as "absent"
# so a misconfigured source is debuggable instead of silently idle.

def test_copilot_diag_no_source(copilot_file):
    # File absent, no command -> not ok, source "none", actionable note.
    d = ls.copilot_diagnostics()
    assert d["ok"] is False
    assert d["source"] == "none"
    assert any("usage source" in n for n in d["notes"])


def test_copilot_diag_malformed_json(copilot_file):
    copilot_file.write_text("{ not json")
    d = ls.copilot_diagnostics()
    assert d["ok"] is False
    assert d["source"] == "file"
    assert d["raw"] is None


def test_copilot_diag_missing_reset(copilot_file):
    copilot_file.write_text(json.dumps({"used": 10, "limit": 100}))
    d = ls.copilot_diagnostics()
    assert d["ok"] is False
    assert d["raw"] is not None  # the doc was read, it just lacks a reset time
    assert any("reset time" in n for n in d["notes"])


def test_copilot_diag_ok_would_trigger(copilot_file, monkeypatch):
    monkeypatch.setattr(ls, "COPILOT_THRESHOLD_MINUTES", 60.0)
    monkeypatch.setattr(ls, "COPILOT_MAX_USAGE_PERCENT", 95.0)
    copilot_file.write_text(json.dumps({"used": 100, "limit": 300, "reset_at": _iso_in(30)}))
    d = ls.copilot_diagnostics()
    assert d["ok"] is True
    assert d["percent"] == pytest.approx(100 / 300 * 100)
    assert d["would_trigger"] is True


def test_copilot_diag_cap_blocks_trigger(copilot_file, monkeypatch):
    # In the trigger window but over the usage cap -> would NOT fire, with a note.
    monkeypatch.setattr(ls, "COPILOT_THRESHOLD_MINUTES", 60.0)
    monkeypatch.setattr(ls, "COPILOT_MAX_USAGE_PERCENT", 90.0)
    copilot_file.write_text(json.dumps({"percent": 96, "reset_at": _iso_in(20)}))
    d = ls.copilot_diagnostics()
    assert d["ok"] is True
    assert d["would_trigger"] is False
    assert any("cap" in n for n in d["notes"])


def test_copilot_diag_percent_unknown_triggers_on_time(copilot_file, monkeypatch):
    # No usage numbers: cap disabled, so the reset time alone decides.
    monkeypatch.setattr(ls, "COPILOT_THRESHOLD_MINUTES", 60.0)
    copilot_file.write_text(json.dumps({"reset_at": _iso_in(30)}))
    d = ls.copilot_diagnostics()
    assert d["ok"] is True
    assert d["percent"] is None
    assert d["would_trigger"] is True


def test_copilot_diag_cmd_failure_explained(monkeypatch):
    monkeypatch.setattr(ls, "COPILOT_USAGE_CMD", "doesnt-matter")
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda *a, **k: _proc(stdout="", returncode=1))
    d = ls.copilot_diagnostics()
    assert d["ok"] is False
    assert d["source"] == "cmd"
    assert any("COPILOT_USAGE_CMD" in n for n in d["notes"])


# ---------- per-provider backoff isolation ----------

def test_provider_backoff_files_are_isolated(tmp_path, monkeypatch):
    claude_bo = tmp_path / ".limit_backoff"
    copilot_bo = tmp_path / ".limit_backoff_copilot"
    until = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=3)
    ls.set_backoff(until, copilot_bo)
    assert ls.get_backoff(copilot_bo) == until
    assert ls.get_backoff(claude_bo) is None  # Copilot's limit must not block Claude
    ls.clear_backoff(copilot_bo)
    assert ls.get_backoff(copilot_bo) is None


# ---------- backoff get/set/clear ----------

def test_backoff_round_trip(state_files):
    assert ls.get_backoff() is None  # nothing set yet
    until = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=2)
    ls.set_backoff(until)
    got = ls.get_backoff()
    assert got == until
    ls.clear_backoff()
    assert ls.get_backoff() is None


def test_backoff_clear_when_absent_is_safe(state_files):
    ls.clear_backoff()  # must not raise even though file does not exist
    assert ls.get_backoff() is None


def test_backoff_corrupt_file_recovers(state_files):
    state_files["BACKOFF_FILE"].write_text("not a timestamp !!!")
    assert ls.get_backoff() is None  # garbage -> no backoff, never crashes


def test_backoff_empty_file_recovers(state_files):
    state_files["BACKOFF_FILE"].write_text("")
    assert ls.get_backoff() is None


# ---------- retry counter ----------

def test_retry_bump_and_clear(state_files):
    assert ls.bump_retry("idea A") == 1
    assert ls.bump_retry("idea A") == 2
    assert ls.bump_retry("idea B") == 1
    ls.clear_retry("idea A")
    # B unaffected by clearing A
    assert ls.bump_retry("idea B") == 2
    ls.clear_retry("missing")  # no-op, no raise


def test_retry_corrupt_file_recovers(state_files):
    state_files["RETRIES_FILE"].write_text("{ broken json")
    # Recovers to an empty counter, so the next bump starts at 1.
    assert ls.bump_retry("idea A") == 1
    # And the file is now valid JSON again.
    assert json.loads(state_files["RETRIES_FILE"].read_text()) == {"idea A": 1}


def test_retry_non_dict_payload_recovers(state_files):
    state_files["RETRIES_FILE"].write_text(json.dumps([1, 2, 3]))
    assert ls.bump_retry("idea A") == 1
    ls.clear_retry("idea A")  # must not raise on recovered counter


# ---------- smart retry with exponential backoff ----------

def test_retry_delay_grows_and_caps(monkeypatch):
    monkeypatch.setattr(ls, "RETRY_BACKOFF_BASE", 100.0)
    monkeypatch.setattr(ls, "RETRY_BACKOFF_FACTOR", 2.0)
    monkeypatch.setattr(ls, "RETRY_BACKOFF_MAX", 500.0)
    monkeypatch.setattr(ls, "RETRY_BACKOFF_JITTER", 0.0)  # deterministic
    assert ls._retry_delay(1) == 100.0   # base
    assert ls._retry_delay(2) == 200.0   # x2
    assert ls._retry_delay(3) == 400.0   # x4
    assert ls._retry_delay(4) == 500.0   # capped (would be 800)


def test_retry_delay_jitter_stays_in_band(monkeypatch):
    monkeypatch.setattr(ls, "RETRY_BACKOFF_BASE", 100.0)
    monkeypatch.setattr(ls, "RETRY_BACKOFF_FACTOR", 1.0)
    monkeypatch.setattr(ls, "RETRY_BACKOFF_MAX", 1e9)
    monkeypatch.setattr(ls, "RETRY_BACKOFF_JITTER", 0.1)
    for _ in range(50):
        assert 90.0 <= ls._retry_delay(1) <= 110.0


def test_retry_backoff_round_trip(state_files):
    idea = "flaky idea"
    assert ls.retry_ready_at(idea) is None
    assert not ls.idea_in_backoff(idea)
    until = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=120)
    ls.set_retry_backoff(idea, until)
    assert ls.idea_in_backoff(idea)
    assert ls.retry_ready_at(idea) == until
    ls.clear_retry_backoff(idea)
    assert ls.retry_ready_at(idea) is None


def test_retry_backoff_corrupt_recovers(state_files):
    state_files["RETRY_BACKOFF_FILE"].write_text("{ not json")
    assert ls.retry_ready_at("x") is None          # never crashes
    assert not ls.idea_in_backoff("x")


def test_schedule_retry_requeues_with_backoff(state_files, monkeypatch):
    monkeypatch.setattr(ls, "MAX_IDEA_RETRIES", 2)
    monkeypatch.setattr(ls, "RETRY_BACKOFF_JITTER", 0.0)
    monkeypatch.setattr(ls, "RETRY_BACKOFF_BASE", 60.0)
    state_files["IDEAS_FILE"].write_text("")
    idea = "do a thing"

    attempt, ready_at = ls.schedule_retry(idea)
    assert attempt == 1 and ready_at is not None
    assert idea in ls.pending_ideas()              # requeued at bottom
    assert ls.idea_in_backoff(idea)                # and held back

    attempt, ready_at = ls.schedule_retry(idea)
    assert attempt == 2 and ready_at is not None

    # Third failure exhausts retries: not requeued, all state cleared.
    state_files["IDEAS_FILE"].write_text("")
    attempt, ready_at = ls.schedule_retry(idea)
    assert attempt == 3 and ready_at is None
    assert idea not in ls.pending_ideas()
    assert ls.retry_ready_at(idea) is None


def test_pop_ready_idea_skips_backed_off(state_files):
    state_files["IDEAS_FILE"].write_text("idea A\nidea B\nidea C\n")
    future = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
    ls.set_retry_backoff("idea A", future)
    # A is still cooling down, so B is served first; A stays queued.
    assert ls.pop_ready_idea() == "idea B"
    assert "idea A" in ls.pending_ideas()
    assert ls.pop_ready_idea() == "idea C"
    # Only the backed-off idea remains -> nothing ready.
    assert ls.pop_ready_idea() is None
    assert ls.pending_ideas() == ["idea A"]


def test_pop_ready_idea_serves_after_backoff_expires(state_files):
    state_files["IDEAS_FILE"].write_text("idea A\n")
    past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=1)
    ls.set_retry_backoff("idea A", past)  # already elapsed
    assert ls.pop_ready_idea() == "idea A"


def test_run_idea_retries_error_with_backoff(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "FALLBACK_ENABLED", False)
    monkeypatch.setattr(ls, "RETRY_ON_ERROR", True)
    monkeypatch.setattr(ls, "MAX_IDEA_RETRIES", 2)
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda cmd, **kw: _proc(stdout="SyntaxError: nope", returncode=1))
    status = ls.run_idea(ls.CLAUDE_PROVIDER, "buggy idea", 30)

    assert status.startswith("error-requeued (1/2")
    assert "buggy idea" in ls.pending_ideas()           # requeued for another try
    assert ls.idea_in_backoff("buggy idea")             # behind a backoff
    done = (run_idea_env / "ideas_done.txt").read_text()
    assert "error-requeued" in done


def test_run_idea_error_gives_up_after_max_retries(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "FALLBACK_ENABLED", False)
    monkeypatch.setattr(ls, "RETRY_ON_ERROR", True)
    monkeypatch.setattr(ls, "MAX_IDEA_RETRIES", 2)
    monkeypatch.setattr(ls, "RETRY_BACKOFF_BASE", 0.0)
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda cmd, **kw: _proc(stdout="boom", returncode=1))

    statuses = []
    for _ in range(3):
        (run_idea_env / "ideas.txt").write_text("")  # caller pops before each run
        statuses.append(ls.run_idea(ls.CLAUDE_PROVIDER, "doomed idea", 30))

    assert statuses[0].startswith("error-requeued (1/2")
    assert statuses[1].startswith("error-requeued (2/2")
    assert statuses[2] == "error-gaveup"
    assert "doomed idea" not in ls.pending_ideas()      # not requeued after give-up
    assert ls.retry_ready_at("doomed idea") is None     # state cleared


# ---------- completed_ideas parsing ----------

def test_completed_ideas_includes_ok_and_gaveup_only(state_files):
    state_files["DONE_FILE"].write_text(
        "2026-06-12 01:18 [ok] First done idea -> 20260612-aaa\n"
        "2026-06-12 02:00 [timeout-gaveup] Gave up idea -> 20260612-bbb\n"
        "2026-06-12 03:00 [limit-requeued] Never ran idea -> 20260612-ccc\n"
        "2026-06-12 04:00 [exit-1] Failed idea -> 20260612-ddd\n"
        "2026-06-12 05:00 [timeout-requeued (1/2)] Retrying idea -> 20260612-eee\n"
    )
    done = ls.completed_ideas()
    assert done == {"First done idea", "Gave up idea"}


def test_completed_ideas_no_file(state_files):
    assert ls.completed_ideas() == set()


# ---------- refill_from_suggestions exclusion ----------

def _write_suggestions(path):
    path.write_text(
        "## Table of Contents\n"
        "## Alpha\n"
        "1. **Build a thing**\n"
        "2. **Make another thing**\n"
        "\n"
        "## Beta\n"
        "1. **Third thing**\n"
    )


def test_parse_suggestions_format(state_files):
    _write_suggestions(state_files["SUGGESTIONS_FILE"])
    assert ls.parse_suggestions() == [
        "For the Alpha project: Build a thing",
        "For the Alpha project: Make another thing",
        "For the Beta project: Third thing",
    ]


def test_refill_excludes_completed_and_pending(state_files):
    _write_suggestions(state_files["SUGGESTIONS_FILE"])
    # One suggestion already completed...
    state_files["DONE_FILE"].write_text(
        "2026-06-12 01:18 [ok] For the Alpha project: Build a thing -> run-aaa\n"
    )
    # ...another already pending in the queue.
    state_files["IDEAS_FILE"].write_text(
        "For the Alpha project: Make another thing\n"
    )
    picked = ls.refill_from_suggestions()
    # Only the Beta suggestion remains eligible, so it must be the pick.
    assert picked == "For the Beta project: Third thing"
    # And it was appended to the queue.
    assert "For the Beta project: Third thing" in ls.pending_ideas()


def test_refill_returns_none_when_all_excluded(state_files):
    _write_suggestions(state_files["SUGGESTIONS_FILE"])
    # Mark every suggestion completed.
    state_files["DONE_FILE"].write_text(
        "2026-06-12 01:18 [ok] For the Alpha project: Build a thing -> r1\n"
        "2026-06-12 01:19 [ok] For the Alpha project: Make another thing -> r2\n"
        "2026-06-12 01:20 [ok] For the Beta project: Third thing -> r3\n"
    )
    assert ls.refill_from_suggestions() is None


def test_refill_no_suggestions_file(state_files):
    assert ls.refill_from_suggestions() is None


# ---------- dry-run plan ----------
#
# plan_provider must mirror process_provider's gating but never mutate state or
# execute an idea: the queue file is unchanged after a plan, regardless of
# outcome.

def _plan_claude(mock_ccusage, state_files, monkeypatch, blocks, ideas=None,
                 target_dir=None):
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    monkeypatch.setattr(ls, "THRESHOLD_MINUTES", 45.0)
    monkeypatch.setattr(ls.CLAUDE_PROVIDER, "threshold_minutes", 45.0)
    if ideas is not None:
        if target_dir is not None:
            ideas = [_decl(i, target_dir) for i in ideas]
        state_files["IDEAS_FILE"].write_text("\n".join(ideas) + "\n")
    mock_ccusage(stdout=_blocks_payload(blocks))
    return ls.plan_provider(ls.CLAUDE_PROVIDER)


def test_plan_no_window_blocked(mock_ccusage, state_files, monkeypatch):
    plan = _plan_claude(mock_ccusage, state_files, monkeypatch,
                        [_past_block(1000)])  # no active block
    assert plan["blocked"] is True
    assert plan["would_run"] == []
    assert "no active" in plan["reason"]


def test_plan_window_not_near_reset_blocked(mock_ccusage, state_files, monkeypatch):
    blocks = [_past_block(1000), _active_block(100, minutes_left=120)]
    plan = _plan_claude(mock_ccusage, state_files, monkeypatch, blocks,
                        ideas=["idea one"])
    assert plan["blocked"] is True
    assert plan["would_run"] == []


def test_plan_paused_blocked(mock_ccusage, state_files, monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    ls.PAUSE_FILE.write_text("paused")
    blocks = [_past_block(1000), _active_block(100, minutes_left=10)]
    plan = _plan_claude(mock_ccusage, state_files, monkeypatch, blocks,
                        ideas=["idea one"])
    assert plan["blocked"] is True
    assert "paused" in plan["reason"]


def test_plan_triggered_lists_ideas(mock_ccusage, state_files, monkeypatch, tmp_path):
    # Near reset, low usage -> fires; both ideas fit in 30 min.
    blocks = [_past_block(1000), _active_block(100, minutes_left=30)]
    plan = _plan_claude(mock_ccusage, state_files, monkeypatch, blocks,
                        ideas=["idea one", "idea two"], target_dir=tmp_path)
    assert plan["blocked"] is False
    runs = [r["idea"] for r in plan["would_run"]]
    assert runs == ["idea one", "idea two"]
    assert all(r["budget_s"] > 0 for r in plan["would_run"])


def test_plan_defers_when_window_too_short(mock_ccusage, state_files, monkeypatch, tmp_path):
    # Very little time left: the first idea consumes the remaining minute, the
    # rest defer. The hard floor is lowered here so this test keeps measuring
    # the budget walk rather than the floor (which has its own tests).
    monkeypatch.setattr(ls, "IDEA_TIMEOUT", 540)
    monkeypatch.setattr(ls, "MIN_MINUTES_LEFT", 0.5)
    blocks = [_past_block(1000), _active_block(100, minutes_left=1)]
    plan = _plan_claude(mock_ccusage, state_files, monkeypatch, blocks,
                        ideas=["idea one", "idea two", "idea three"],
                        target_dir=tmp_path)
    assert len(plan["would_run"]) == 1
    assert plan["would_run"][0]["idea"] == "idea one"
    assert [s["idea"] for s in plan["skipped"]] == ["idea two", "idea three"]


def test_plan_does_not_mutate_queue(mock_ccusage, state_files, monkeypatch):
    blocks = [_past_block(1000), _active_block(100, minutes_left=30)]
    before = "idea one\nidea two\n"
    state_files["IDEAS_FILE"].write_text(before)
    mock_ccusage(stdout=_blocks_payload(blocks))
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    ls.plan_provider(ls.CLAUDE_PROVIDER)
    # Queue, done log untouched by a dry run.
    assert state_files["IDEAS_FILE"].read_text() == before
    assert not state_files["DONE_FILE"].exists()


# ---------- run-completion webhook notifier ----------

def test_should_notify_all_default(monkeypatch):
    monkeypatch.setattr(ls, "WEBHOOK_NOTIFY_ON", "all")
    assert ls._should_notify("ok")
    assert ls._should_notify("timeout-gaveup")


def test_should_notify_prefix_filter(monkeypatch):
    monkeypatch.setattr(ls, "WEBHOOK_NOTIFY_ON", "ok,timeout")
    assert ls._should_notify("ok")
    assert ls._should_notify("timeout-requeued (1/2)")  # prefix match
    assert not ls._should_notify("exit-1")


def test_build_notification_generic_payload(tmp_path):
    body, headers = ls.build_notification(
        "claude", "do a thing", "ok", tmp_path / "20260622-run", "https://example.com/hook")
    assert headers["Content-Type"] == "application/json"
    data = json.loads(body)
    assert data["event"] == "run_complete"
    assert data["provider"] == "claude"
    assert data["idea"] == "do a thing"
    assert data["status"] == "ok"
    assert data["ok"] is True
    assert data["run_dir"] == "20260622-run"


def test_build_notification_slack_shape(tmp_path):
    body, _ = ls.build_notification(
        "copilot", "fix bug", "exit-1", tmp_path / "run-x",
        "https://hooks.slack.com/services/XXX")
    data = json.loads(body)
    assert set(data.keys()) == {"text"}
    assert "exit-1" in data["text"]
    assert "fix bug" in data["text"]


def test_notify_disabled_when_no_url(monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "WEBHOOK_URL", "")
    assert ls.notify_run_complete("claude", "idea", "ok", tmp_path / "run") is False


def test_notify_posts_and_survives_errors(monkeypatch, tmp_path):
    posted = {}

    class FakeResp:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        posted["url"] = req.full_url
        posted["body"] = req.data
        return FakeResp()

    monkeypatch.setattr(ls, "WEBHOOK_URL", "https://example.com/hook")
    monkeypatch.setattr(ls, "WEBHOOK_NOTIFY_ON", "all")
    monkeypatch.setattr(ls.urllib.request, "urlopen", fake_urlopen)
    assert ls.notify_run_complete("claude", "idea", "ok", tmp_path / "run") is True
    assert posted["url"] == "https://example.com/hook"
    assert json.loads(posted["body"])["status"] == "ok"

    def boom(req, timeout=None):
        raise ls.urllib.error.URLError("network down")

    monkeypatch.setattr(ls.urllib.request, "urlopen", boom)
    # Failure is swallowed: returns False, never raises.
    assert ls.notify_run_complete("claude", "idea", "ok", tmp_path / "run") is False


def test_notify_skipped_for_unmatched_status(monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "WEBHOOK_URL", "https://example.com/hook")
    monkeypatch.setattr(ls, "WEBHOOK_NOTIFY_ON", "ok")

    def fail(*a, **k):
        raise AssertionError("urlopen should not be called for filtered status")

    monkeypatch.setattr(ls.urllib.request, "urlopen", fail)
    assert ls.notify_run_complete("claude", "idea", "exit-1", tmp_path / "run") is False


# ---------- desktop notifications ----------

def test_notify_desktop_disabled(monkeypatch):
    """DESKTOP_NOTIFY=False means no subprocess is spawned."""
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    calls = []
    monkeypatch.setattr(ls.subprocess, "run", lambda *a, **k: calls.append(a))
    ls.notify_desktop("summary", "body")
    assert calls == []


def test_notify_desktop_uses_notify_send(monkeypatch):
    """notify-send is preferred when available."""
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", True)
    monkeypatch.setattr(ls.shutil, "which", lambda x: "/usr/bin/" + x if x == "notify-send" else None)
    captured = {}

    def fake_run(cmd, **kw):
        captured["cmd"] = cmd
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    ls.notify_desktop("Test title", "Test body")
    assert captured["cmd"][0] == "notify-send"
    assert "Test title" in captured["cmd"]


def test_notify_desktop_uses_powershell_on_wsl(monkeypatch):
    """On WSL (no notify-send), falls back to powershell.exe."""
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", True)
    monkeypatch.setattr(ls.shutil, "which",
                        lambda x: "/usr/bin/powershell.exe" if x == "powershell.exe" else None)
    monkeypatch.setattr(ls, "_is_wsl", lambda: True)
    captured = {}

    def fake_run(cmd, **kw):
        captured["cmd"] = cmd
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    ls.notify_desktop("Running idea", "some idea text")
    assert captured["cmd"][0] == "powershell.exe"
    assert "Running idea" in captured["cmd"][-1]


def test_notify_desktop_swallows_errors(monkeypatch):
    """subprocess failures are caught and never propagate."""
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", True)
    monkeypatch.setattr(ls.shutil, "which", lambda x: "/usr/bin/" + x if x == "notify-send" else None)

    def _raise(*a, **k):
        raise OSError("no daemon")

    monkeypatch.setattr(ls.subprocess, "run", _raise)
    ls.notify_desktop("title", "body")  # must not raise


def test_notify_desktop_sanitizes_quotes(monkeypatch):
    """Double-quotes in summary/body are replaced with single-quotes."""
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", True)
    monkeypatch.setattr(ls.shutil, "which",
                        lambda x: "/usr/bin/powershell.exe" if x == "powershell.exe" else None)
    monkeypatch.setattr(ls, "_is_wsl", lambda: True)
    captured = {}

    def fake_run(cmd, **kw):
        captured["cmd"] = cmd
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    ls.notify_desktop('idea "quoted"', 'body with "quotes"')
    ps_cmd = captured["cmd"][-1]
    assert '"quoted"' not in ps_cmd   # double-quotes were sanitized
    assert "'quoted'" in ps_cmd


# ---------- multi-provider fallback ----------

def test_is_fallback_failure_matches_limit_and_5xx():
    # Rate limit -> retry on fallback.
    assert ls._is_fallback_failure("limit-requeued", "hit your session limit")
    # Server-side error in a nonzero exit -> retry on fallback.
    assert ls._is_fallback_failure("exit-1", "API error 529: Overloaded")
    assert ls._is_fallback_failure("exit-2", "500 Internal Server Error")
    # Plain failures / timeouts are the idea's own problem -> no fallback.
    assert not ls._is_fallback_failure("exit-1", "SyntaxError: bad code")
    assert not ls._is_fallback_failure("timeout", "")
    assert not ls._is_fallback_failure("ok", "")


def test_fallback_provider_disabled_by_default(monkeypatch):
    monkeypatch.setattr(ls, "FALLBACK_ENABLED", False)
    assert ls.fallback_provider(ls.CLAUDE_PROVIDER) is None


def test_fallback_provider_copilot_alias(monkeypatch):
    monkeypatch.setattr(ls, "FALLBACK_ENABLED", True)
    monkeypatch.setattr(ls, "FALLBACK_PROVIDER", "copilot")
    fb = ls.fallback_provider(ls.CLAUDE_PROVIDER)
    assert fb is ls.COPILOT_PROVIDER
    # Never falls back to the same provider that just failed.
    assert ls.fallback_provider(ls.COPILOT_PROVIDER) is None


def test_fallback_provider_generic_cli(monkeypatch):
    monkeypatch.setattr(ls, "FALLBACK_ENABLED", True)
    monkeypatch.setattr(ls, "FALLBACK_PROVIDER", "gpt-4o")
    monkeypatch.setattr(ls, "FALLBACK_BIN", "my-gpt")
    monkeypatch.setattr(ls, "FALLBACK_FLAGS", ["--yes"])
    monkeypatch.setattr(ls, "find_tool", lambda name: f"/bin/{name}")
    fb = ls.fallback_provider(ls.CLAUDE_PROVIDER)
    assert fb is not None and fb.name == "gpt-4o"
    assert fb.build_cmd("do X") == ["/bin/my-gpt", "-p", ls.IDEA_PROMPT.format(idea="do X"), "--yes"]
    # Generic fallback needs a binary; without one it is unconfigured.
    monkeypatch.setattr(ls, "FALLBACK_BIN", "")
    assert ls.fallback_provider(ls.CLAUDE_PROVIDER) is None


@pytest.fixture
def run_idea_env(monkeypatch, tmp_path):
    """Wire run_idea's on-disk state into a temp dir and stub tool lookup."""
    monkeypatch.setattr(ls, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(ls, "DONE_FILE", tmp_path / "ideas_done.txt")
    monkeypatch.setattr(ls, "IDEAS_FILE", tmp_path / "ideas.txt")
    monkeypatch.setattr(ls, "RETRIES_FILE", tmp_path / ".idea_retries.json")
    monkeypatch.setattr(ls, "RETRY_BACKOFF_FILE", tmp_path / ".idea_retry_backoff.json")
    monkeypatch.setattr(ls, "WEBHOOK_URL", "")  # no real notifications
    monkeypatch.setattr(ls, "find_tool", lambda name: name)
    (tmp_path / "project").mkdir(exist_ok=True)  # a declarable target directory
    # These tests exercise queue/retry/budget behavior with bare idea lines that
    # predate the sandbox declaration. Enforcement has its own tests below
    # (test_run_idea_refuses_*), which use the real default.
    monkeypatch.setattr(ls, "REQUIRE_IDEA_TARGET", False)
    return tmp_path


def test_run_idea_falls_back_on_server_error(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "FALLBACK_ENABLED", True)
    monkeypatch.setattr(ls, "ALLOW_UNSANDBOXED_PROVIDERS", True)
    monkeypatch.setattr(ls, "FALLBACK_PROVIDER", "copilot")

    def fake_run(cmd, **kwargs):
        if "claude" in cmd[0]:                       # primary fails with a 5xx
            return _proc(stdout="API error 529 Overloaded", returncode=1)
        return _proc(stdout="done", returncode=0)    # fallback succeeds

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    status = ls.run_idea(ls.CLAUDE_PROVIDER, "ship a feature", 30)

    assert status == "ok"
    done = (run_idea_env / "ideas_done.txt").read_text()
    assert "[ok]" in done
    # The completing run dir holds the fallback (copilot) transcript, attributing it.
    last_dir = done.strip().split("-> ")[-1].strip()
    assert (run_idea_env / "runs" / last_dir / ls.COPILOT_PROVIDER.output_name).exists()


def test_run_idea_no_fallback_when_disabled(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "FALLBACK_ENABLED", False)
    monkeypatch.setattr(ls, "RETRY_ON_ERROR", False)  # isolate: no error retry here
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)  # notify-send would pollute `calls`
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd[0])
        return _proc(stdout="API error 500", returncode=1)

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    status = ls.run_idea(ls.CLAUDE_PROVIDER, "ship a feature", 30)

    assert status == "exit-1"                 # normal handling, no fallback
    assert all("claude" in c for c in calls)  # fallback provider never invoked


def test_run_idea_fallback_failure_keeps_primary_handling(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "FALLBACK_ENABLED", True)
    monkeypatch.setattr(ls, "FALLBACK_PROVIDER", "copilot")

    def fake_run(cmd, **kwargs):
        if "claude" in cmd[0]:  # primary hits a rate limit -> requeue path
            return _proc(stdout="hit your session limit", returncode=1)
        return _proc(stdout="boom", returncode=1)  # fallback also fails

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    requeued = []
    monkeypatch.setattr(ls, "requeue_idea", lambda idea: requeued.append(idea))
    status = ls.run_idea(ls.CLAUDE_PROVIDER, "ship a feature", 30)

    assert status == "limit-requeued"      # primary handling preserved
    assert requeued == ["ship a feature"]  # idea requeued for next window


# ---------- input validation framework ----------

def test_validate_idea_accepts_a_normal_idea():
    r = ls.validate_idea("Add a dark mode toggle to the settings page")
    assert r.ok and bool(r) and not r.errors and not r.warnings


@pytest.mark.parametrize("idea, rule", [
    ("", "nonempty"),
    ("   ", "nonempty"),
    ("hi", "min_length"),
    ("x" * 5000, "max_length"),
    ("12345 67890 !!!", "has_letters"),
    ("Build a <component> for the dashboard", "placeholder"),
    ("Refactor the auth module {{name}}", "placeholder"),
    ("Add a logger\x07 to the app", "control_chars"),
])
def test_validate_idea_rejects_bad_inputs(idea, rule):
    r = ls.validate_idea(idea)
    assert not r.ok
    assert any(e.startswith(rule) for e in r.errors), r.errors


def test_validate_idea_warns_but_passes_on_todo_marker():
    r = ls.validate_idea("Add a TODO scanner to the linter")
    assert r.ok                                  # TODO is only a warning
    assert any(w.startswith("todo_marker") for w in r.warnings)


def test_validate_idea_respects_length_env(monkeypatch):
    monkeypatch.setattr(ls, "IDEA_MIN_LENGTH", 3)
    assert ls.validate_idea("fix bug").ok        # would fail at the default 10


def test_validator_crash_is_downgraded_to_warning(monkeypatch):
    def boom(idea):
        raise RuntimeError("kaboom")
    monkeypatch.setattr(ls, "_IDEA_VALIDATORS",
                        ls._IDEA_VALIDATORS + [("boom", "error", boom)])
    r = ls.validate_idea("a perfectly good idea here")
    assert r.ok                                  # a broken check never blocks
    assert any("boom" in w for w in r.warnings)


def test_validate_idea_warns_on_malformed_timeout():
    r = ls.validate_idea("Refactor the parser module [timeout=5x]")
    assert r.ok                                       # only a warning, never blocks
    assert any(w.startswith("timeout") for w in r.warnings), r.warnings


def test_validate_idea_accepts_well_formed_timeout():
    r = ls.validate_idea("Refactor the parser module thoroughly [timeout=2m]")
    assert r.ok and not r.warnings                    # valid annotation is silent


# ---------- per-idea max runtime ----------

@pytest.mark.parametrize("idea, clean, cap", [
    ("plain idea with no cap", "plain idea with no cap", None),
    ("do the thing [timeout=90]", "do the thing", 90),
    ("do the thing [timeout=90s]", "do the thing", 90),
    ("do the thing [timeout=5m]", "do the thing", 300),
    ("do the thing [timeout=1h]", "do the thing", 3600),
    ("UPPER [TIMEOUT=30S]", "UPPER", 30),
    ("alt spelling [maxtime=45]", "alt spelling", 45),
    ("mid [timeout=10] sentence", "mid sentence", 10),    # whitespace tidied
    ("bad value [timeout=5x] kept text", "bad value [timeout=5x] kept text", None),
    ("zero is no cap [timeout=0]", "zero is no cap", None),
])
def test_parse_idea_runtime(idea, clean, cap):
    assert ls.parse_idea_runtime(idea) == (clean, cap)


def test_run_idea_caps_budget_and_strips_annotation(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["timeout"] = kwargs.get("timeout")
        return _proc(stdout="done", returncode=0)

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    status = ls.run_idea(ls.CLAUDE_PROVIDER, "ship a feature [timeout=60]", 600)

    assert status == "ok"
    assert seen["timeout"] == 60                       # idea cap beat the 600s budget
    prompt = " ".join(seen["cmd"])
    assert "ship a feature" in prompt
    assert "[timeout=60]" not in prompt                # annotation never reaches the model


def test_run_idea_keeps_window_budget_when_idea_cap_is_higher(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    monkeypatch.setattr(ls, "VALIDATE_IDEAS", False)  # exercising budget logic, not validation
    seen = {}
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda cmd, **kw: seen.update(timeout=kw.get("timeout"))
                        or _proc(stdout="done", returncode=0))
    ls.run_idea(ls.CLAUDE_PROVIDER, "small job [timeout=999]", 120)
    assert seen["timeout"] == 120                      # window is the tighter bound


def test_run_idea_requeues_raw_line_preserving_cap(run_idea_env, monkeypatch):
    # A timed-out idea must be requeued with its annotation intact so the cap
    # still applies on the retry.
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    monkeypatch.setattr(ls, "MAX_IDEA_RETRIES", 2)
    monkeypatch.setattr(ls, "VALIDATE_IDEAS", False)  # exercising requeue logic, not validation

    def fake_run(cmd, **kwargs):
        raise ls.subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    status = ls.run_idea(ls.CLAUDE_PROVIDER, "slow job [timeout=5]", 600)

    assert status.startswith("timeout-requeued")
    assert "slow job [timeout=5]" in ls.pending_ideas()  # raw line, cap preserved


def test_run_idea_rejects_invalid_without_running(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "VALIDATE_IDEAS", True)
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)  # don't shell out to notify-send
    calls = []
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or _proc(stdout="", returncode=0))

    status = ls.run_idea(ls.CLAUDE_PROVIDER, "x", 30)  # too short -> invalid

    assert status == "invalid"
    assert calls == []                                 # provider never invoked
    done = (run_idea_env / "ideas_done.txt").read_text()
    assert "[invalid]" in done
    assert "x" not in ls.pending_ideas()               # dropped, not requeued
    assert ls.retry_ready_at("x") is None              # no retry scheduled


def test_run_idea_invalid_disabled_runs_anyway(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "VALIDATE_IDEAS", False)
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda cmd, **kw: _proc(stdout="ok", returncode=0))
    status = ls.run_idea(ls.CLAUDE_PROVIDER, "x", 30)  # would be invalid if enforced
    assert status == "ok"


def test_cmd_validate_exit_status(state_files):
    state_files["IDEAS_FILE"].write_text(
        "Add a proper status dashboard view\n"
        "x\n"                                          # too short -> invalid
    )
    assert ls.cmd_validate() is False                  # one invalid idea

    state_files["IDEAS_FILE"].write_text("Add a proper status dashboard view\n")
    assert ls.cmd_validate() is True


# ---------- analytics / stats ----------

def _write_done(path, lines):
    path.write_text("\n".join(lines) + "\n")


def test_parse_done_entries_empty(monkeypatch, tmp_path):
    """No done file -> empty list."""
    monkeypatch.setattr(ls, "DONE_FILE", tmp_path / "ideas_done.txt")
    assert ls.parse_done_entries() == []


def test_parse_done_entries_basic(monkeypatch, tmp_path):
    done = tmp_path / "ideas_done.txt"
    _write_done(done, [
        "2026-06-12 01:18 [ok] Write a Python CLI -> 20260612-011626-slug",
        "2026-06-12 16:55 [exit-1] Build a Flask app -> 20260612-165512-slug2",
        "# this is a comment that should be skipped",
        "malformed line without proper format",
    ])
    monkeypatch.setattr(ls, "DONE_FILE", done)
    entries = ls.parse_done_entries()
    assert len(entries) == 2
    assert entries[0]["status"] == "ok"
    assert entries[0]["idea"] == "Write a Python CLI"
    assert entries[1]["status"] == "exit-1"


def test_parse_done_entries_various_statuses(monkeypatch, tmp_path):
    done = tmp_path / "ideas_done.txt"
    _write_done(done, [
        "2026-06-14 02:19 [ok] idea A -> dirA",
        "2026-06-14 02:24 [exit-1] idea B -> dirB",
        "2026-06-14 02:25 [timeout] idea C -> dirC",
        "2026-06-14 02:28 [limit-requeued] idea D -> dirD",
        "2026-06-14 02:29 [timeout-gaveup] idea E -> dirE",
        "2026-06-14 02:31 [timeout-requeued (1/2)] idea F -> dirF",
    ])
    monkeypatch.setattr(ls, "DONE_FILE", done)
    entries = ls.parse_done_entries()
    assert len(entries) == 6
    statuses = [e["status"] for e in entries]
    assert "ok" in statuses
    assert "exit-1" in statuses
    assert "timeout-gaveup" in statuses


def test_cmd_stats_empty_file(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ls, "DONE_FILE", tmp_path / "ideas_done.txt")
    ls.cmd_stats()
    out = capsys.readouterr().out
    assert "No historical runs" in out


def test_cmd_stats_with_data(monkeypatch, tmp_path, capsys):
    done = tmp_path / "ideas_done.txt"
    _write_done(done, [
        "2026-06-14 02:19 [ok] For the last_second_usage project: [Polish] Add charts -> dirA",
        "2026-06-14 02:24 [ok] For the last_second_usage project: [UX] Better status -> dirB",
        "2026-06-14 02:25 [exit-1] For the stock-agents project: [New capability] Alerts -> dirC",
        "2026-06-14 02:28 [limit-requeued] For the slides2video project: [Integration] Upload -> dirD",
    ])
    monkeypatch.setattr(ls, "DONE_FILE", done)
    ls.cmd_stats()
    out = capsys.readouterr().out
    assert "Total runs" in out
    assert "4" in out        # 4 total
    assert "2" in out        # 2 ok
    assert "Success rate" in out
    assert "Polish" in out   # category appears
    assert "last_second_usage" in out  # project appears


def test_cmd_stats_success_rate_calculation(monkeypatch, tmp_path, capsys):
    done = tmp_path / "ideas_done.txt"
    # 3 ok out of 4 total = 75%
    _write_done(done, [
        "2026-06-14 02:19 [ok] For the x project: [UX] idea1 -> d1",
        "2026-06-14 02:20 [ok] For the x project: [UX] idea2 -> d2",
        "2026-06-14 02:21 [ok] For the x project: [UX] idea3 -> d3",
        "2026-06-14 02:22 [exit-1] For the x project: [UX] idea4 -> d4",
    ])
    monkeypatch.setattr(ls, "DONE_FILE", done)
    ls.cmd_stats()
    out = capsys.readouterr().out
    assert "75" in out  # 75% success rate


# ---------- run archive search ----------

_ARCHIVE_DONE = [
    "2026-06-12 01:18 [ok] For the last_second_usage project: [UX] Idea ranking -> 20260612-011626-idea-ranking",
    "2026-06-13 09:40 [exit-1] For the stock-agents project: [Polish] Confidence gauge -> 20260613-094000-confidence-gauge",
    "2026-06-14 02:24 [ok] For the last_second_usage project: [Integration] Discord bot -> 20260614-022400-discord-bot",
    "2026-07-01 12:00 [timeout-gaveup] For the triptris project: [New capability] Weather alerts -> 20260701-120000-weather-alerts",
]


def _archive_index(monkeypatch, tmp_path, lines=None):
    done = tmp_path / "ideas_done.txt"
    _write_done(done, lines if lines is not None else _ARCHIVE_DONE)
    monkeypatch.setattr(ls, "DONE_FILE", done)
    # Point RUNS_DIR somewhere with no run dirs so "exists" is deterministically False.
    monkeypatch.setattr(ls, "RUNS_DIR", tmp_path / "runs")
    return ls.build_archive_index()


def test_build_archive_index_enriches_records(monkeypatch, tmp_path):
    records = _archive_index(monkeypatch, tmp_path)
    assert len(records) == 4
    r = records[0]
    assert r["date"] == "2026-06-12"
    assert r["project"] == "last_second_usage"
    assert r["tag"] == "UX"
    assert r["slug"] == "idea-ranking"      # date/time prefix stripped from run dir
    assert r["status"] == "ok"
    assert r["exists"] is False             # no run dir on disk


def test_search_archive_by_project(monkeypatch, tmp_path):
    records = _archive_index(monkeypatch, tmp_path)
    hits = ls.search_archive(records, project="last_second")
    assert len(hits) == 2
    assert {h["project"] for h in hits} == {"last_second_usage"}


def test_search_archive_by_date_prefix(monkeypatch, tmp_path):
    records = _archive_index(monkeypatch, tmp_path)
    assert len(ls.search_archive(records, date="2026-06")) == 3   # whole month
    assert len(ls.search_archive(records, date="2026-06-14")) == 1  # one day
    assert len(ls.search_archive(records, date="2026-07")) == 1


def test_search_archive_by_slug_and_status(monkeypatch, tmp_path):
    records = _archive_index(monkeypatch, tmp_path)
    assert len(ls.search_archive(records, slug="discord")) == 1
    assert len(ls.search_archive(records, status="timeout")) == 1   # prefix match
    assert len(ls.search_archive(records, status="ok")) == 2


def test_search_archive_free_text_and_combined(monkeypatch, tmp_path):
    records = _archive_index(monkeypatch, tmp_path)
    # Free text matches across idea/slug/project.
    assert len(ls.search_archive(records, text="weather")) == 1
    # Combined filters AND together.
    combined = ls.search_archive(records, project="last_second_usage", status="ok")
    assert len(combined) == 2
    none = ls.search_archive(records, project="stock-agents", status="ok")
    assert none == []


def test_cmd_archive_filters_and_newest_first(monkeypatch, tmp_path, capsys):
    _archive_index(monkeypatch, tmp_path)
    monkeypatch.setattr(ls.sys, "argv", ["prog", "archive", "--project", "last_second_usage"])
    ls.cmd_archive()
    out = capsys.readouterr().out
    assert "2 matches" in out
    # Newest-first ordering: the 06-14 run is printed before the 06-12 run.
    assert out.index("2026-06-14") < out.index("2026-06-12")


def test_cmd_archive_no_match(monkeypatch, tmp_path, capsys):
    _archive_index(monkeypatch, tmp_path)
    monkeypatch.setattr(ls.sys, "argv", ["prog", "archive", "--project", "nonexistent"])
    ls.cmd_archive()
    assert "No runs match" in capsys.readouterr().out


def test_cmd_archive_empty_archive(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ls, "DONE_FILE", tmp_path / "ideas_done.txt")
    monkeypatch.setattr(ls, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(ls.sys, "argv", ["prog", "archive"])
    ls.cmd_archive()
    assert "No historical runs" in capsys.readouterr().out


def test_cmd_archive_json_output(monkeypatch, tmp_path, capsys):
    _archive_index(monkeypatch, tmp_path)
    monkeypatch.setattr(ls.sys, "argv",
                        ["prog", "archive", "--status", "ok", "--json"])
    ls.cmd_archive()
    out = capsys.readouterr().out
    data = json.loads(out)
    assert len(data) == 2
    assert all(r["status"] == "ok" for r in data)


def test_cmd_archive_limit(monkeypatch, tmp_path, capsys):
    _archive_index(monkeypatch, tmp_path)
    monkeypatch.setattr(ls.sys, "argv", ["prog", "archive", "--limit", "1"])
    ls.cmd_archive()
    out = capsys.readouterr().out
    assert "showing 1" in out
    assert "more" in out  # truncation hint


# ---------- Discord control bot ----------

def test_discord_help_lists_commands():
    out = ls.handle_discord_command("help")
    assert "status" in out and "ideas" in out and "add" in out


def test_discord_unknown_command_hints():
    out = ls.handle_discord_command("frobnicate")
    assert "Unknown command" in out and "help" in out


def test_discord_ideas_lists_queue(state_files):
    state_files["IDEAS_FILE"].write_text("first idea\n# a comment\nsecond idea\n")
    out = ls.handle_discord_command("ideas")
    assert "first idea" in out and "second idea" in out
    assert "a comment" not in out  # comments are not pending ideas


def test_discord_ideas_empty(state_files):
    out = ls.handle_discord_command("ideas")
    assert "empty" in out.lower()


def test_discord_add_appends_to_bottom(state_files):
    state_files["IDEAS_FILE"].write_text("existing\n")
    out = ls.handle_discord_command("add", "brand new idea")
    assert "Added" in out
    assert ls.pending_ideas() == ["existing", "brand new idea"]


def test_discord_add_without_text_shows_usage(state_files):
    out = ls.handle_discord_command("add", "")
    assert "Usage" in out


def test_discord_run_unknown_provider():
    out = ls.handle_discord_command("run", "gpt")
    assert "Unknown provider" in out


def test_discord_run_empty_queue(state_files):
    out = ls.handle_discord_command("run")
    assert "No pending ideas" in out


def test_discord_authorized_no_restrictions(monkeypatch):
    monkeypatch.setattr(ls, "DISCORD_CHANNEL_ID", "")
    monkeypatch.setattr(ls, "DISCORD_ALLOWED_USERS", [])
    assert ls._discord_authorized(1, 2) is True


def test_discord_authorized_channel_filter(monkeypatch):
    monkeypatch.setattr(ls, "DISCORD_CHANNEL_ID", "100")
    monkeypatch.setattr(ls, "DISCORD_ALLOWED_USERS", [])
    assert ls._discord_authorized(100, 5) is True
    assert ls._discord_authorized(999, 5) is False


def test_discord_authorized_user_filter(monkeypatch):
    monkeypatch.setattr(ls, "DISCORD_CHANNEL_ID", "")
    monkeypatch.setattr(ls, "DISCORD_ALLOWED_USERS", ["7", "8"])
    assert ls._discord_authorized(1, 7) is True
    assert ls._discord_authorized(1, 9) is False


def test_discord_chunks_respect_limit():
    chunks = ls._discord_chunks("x" * 4000)
    assert len(chunks) == 3  # 1900 + 1900 + 200
    assert all(len(c) <= 2000 for c in chunks)


def test_discord_webhook_notification_shape():
    body, headers = ls.build_notification(
        "claude", "an idea", "ok", ls.RUNS_DIR / "run-x",
        "https://discord.com/api/webhooks/123/abc")
    payload = json.loads(body)
    assert "content" in payload
    assert "an idea" in payload["content"]
    assert "claude" in payload["content"]
    assert headers["Content-Type"] == "application/json"


# ---------- saved run presets ----------

def test_save_preset_snapshots_pending_ideas(state_files):
    state_files["IDEAS_FILE"].write_text(
        "# header comment\n\nFor the A project: First\nFor the B project: Second\n"
    )
    count = ls.save_preset("fave", ls.pending_ideas())
    assert count == 2
    stored = json.loads(state_files["PRESETS_FILE"].read_text())
    assert list(stored) == ["fave"]
    assert stored["fave"]["ideas"] == [
        "For the A project: First",
        "For the B project: Second",
    ]
    assert "created" in stored["fave"]


def test_load_preset_appends_below_existing_queue(state_files):
    state_files["IDEAS_FILE"].write_text("# keep me\nExisting idea\n")
    ls.save_preset("p", ["Preset one", "Preset two"])
    added = ls.load_preset("p")
    assert added == ["Preset one", "Preset two"]
    text = state_files["IDEAS_FILE"].read_text()
    assert text == "# keep me\nExisting idea\nPreset one\nPreset two\n"
    assert ls.pending_ideas() == ["Existing idea", "Preset one", "Preset two"]


def test_load_preset_replace_clears_pending_but_keeps_comments(state_files):
    state_files["IDEAS_FILE"].write_text("# header\nOld idea A\nOld idea B\n")
    ls.save_preset("p", ["Fresh idea"])
    added = ls.load_preset("p", replace=True)
    assert added == ["Fresh idea"]
    assert ls.pending_ideas() == ["Fresh idea"]
    assert "# header" in state_files["IDEAS_FILE"].read_text()
    assert "Old idea A" not in state_files["IDEAS_FILE"].read_text()


def test_load_missing_preset_returns_none(state_files):
    assert ls.load_preset("nope") is None


def test_delete_preset(state_files):
    ls.save_preset("p", ["x"])
    assert ls.delete_preset("p") is True
    assert ls.delete_preset("p") is False
    assert json.loads(state_files["PRESETS_FILE"].read_text()) == {}


def test_save_preset_overwrites(state_files):
    ls.save_preset("p", ["old"])
    ls.save_preset("p", ["new1", "new2"])
    stored = json.loads(state_files["PRESETS_FILE"].read_text())
    assert stored["p"]["ideas"] == ["new1", "new2"]


def test_load_presets_corrupt_file_recovers(state_files):
    state_files["PRESETS_FILE"].write_text("{ not json")
    assert ls._load_presets() == {}


def test_cmd_presets_save_and_list(state_files, monkeypatch, capsys):
    state_files["IDEAS_FILE"].write_text("Idea one\nIdea two\n")
    monkeypatch.setattr(ls.sys, "argv", ["last_second.py", "presets", "save", "weekly"])
    ls.cmd_presets()
    monkeypatch.setattr(ls.sys, "argv", ["last_second.py", "presets", "list"])
    ls.cmd_presets()
    out = capsys.readouterr().out
    assert "Saved preset 'weekly' with 2 idea(s)" in out
    assert "weekly" in out


def test_cmd_presets_save_empty_queue_exits(state_files, monkeypatch):
    state_files["IDEAS_FILE"].write_text("# only comments\n")
    monkeypatch.setattr(ls.sys, "argv", ["last_second.py", "presets", "save", "x"])
    with pytest.raises(SystemExit):
        ls.cmd_presets()


def test_cmd_presets_load_replace_flag(state_files, monkeypatch, capsys):
    state_files["IDEAS_FILE"].write_text("Old\n")
    ls.save_preset("p", ["A", "B"])
    monkeypatch.setattr(ls.sys, "argv", ["last_second.py", "presets", "load", "p", "--replace"])
    ls.cmd_presets()
    out = capsys.readouterr().out
    assert "Replaced queue with 2 idea(s)" in out


# ---------- pause / resume queue ----------

def test_is_paused_false_when_no_file(state_files, monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    assert ls.is_paused() is False


def test_is_paused_true_when_file_exists(state_files, monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    ls.PAUSE_FILE.write_text('{"paused_at":"2026-01-01T00:00:00+00:00"}')
    assert ls.is_paused() is True


def test_pause_info_empty_when_absent(monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    assert ls._pause_info() == {}


def test_pause_info_returns_dict(monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    ls.PAUSE_FILE.write_text('{"paused_at":"2026-01-01T00:00:00+00:00","reason":"maintenance"}')
    info = ls._pause_info()
    assert info["reason"] == "maintenance"
    assert "paused_at" in info


def test_pause_info_tolerates_legacy_plain_text(monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    ls.PAUSE_FILE.write_text("paused")  # old format written by earlier version
    assert ls._pause_info() == {}


def test_cmd_pause_writes_json_and_reports_count(state_files, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    monkeypatch.setattr(ls.sys, "argv", ["last_second.py", "pause"])
    state_files["IDEAS_FILE"].write_text("Idea one\nIdea two\n")
    ls.cmd_pause()
    out = capsys.readouterr().out
    assert "Queue paused" in out
    assert "2 idea(s) waiting" in out
    assert tmp_path.joinpath(".paused").exists()
    data = json.loads(tmp_path.joinpath(".paused").read_text())
    assert "paused_at" in data


def test_cmd_pause_with_reason(state_files, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    monkeypatch.setattr(ls.sys, "argv", ["last_second.py", "pause", "maintenance", "window"])
    state_files["IDEAS_FILE"].write_text("Idea one\n")
    ls.cmd_pause()
    out = capsys.readouterr().out
    assert "Reason: maintenance window" in out
    data = json.loads(tmp_path.joinpath(".paused").read_text())
    assert data["reason"] == "maintenance window"


def test_cmd_pause_already_paused_resets_timestamp(state_files, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    monkeypatch.setattr(ls.sys, "argv", ["last_second.py", "pause"])
    ls.PAUSE_FILE.write_text('{"paused_at":"2020-01-01T00:00:00+00:00"}')
    state_files["IDEAS_FILE"].write_text("Idea\n")
    ls.cmd_pause()
    out = capsys.readouterr().out
    assert "already paused" in out
    data = json.loads(tmp_path.joinpath(".paused").read_text())
    # timestamp should be refreshed (not 2020)
    assert "2020" not in data["paused_at"]


def test_cmd_resume_reports_duration_and_count(state_files, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    # Write a pause timestamp 5 minutes in the past
    past = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).isoformat()
    ls.PAUSE_FILE.write_text(json.dumps({"paused_at": past}))
    state_files["IDEAS_FILE"].write_text("Idea A\nIdea B\nIdea C\n")
    ls.cmd_resume()
    out = capsys.readouterr().out
    assert "Queue resumed" in out
    assert "was paused for" in out
    assert "3 idea(s) now pending" in out
    assert not tmp_path.joinpath(".paused").exists()


def test_cmd_resume_when_not_paused(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    ls.cmd_resume()
    out = capsys.readouterr().out
    assert "was not paused" in out


def test_cmd_resume_tolerates_legacy_pause_file(state_files, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    ls.PAUSE_FILE.write_text("paused")  # old plain-text format
    state_files["IDEAS_FILE"].write_text("")
    ls.cmd_resume()
    out = capsys.readouterr().out
    assert "Queue resumed" in out


def test_process_provider_skips_when_paused(mock_ccusage, state_files, monkeypatch, tmp_path):
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    ls.PAUSE_FILE.write_text('{"paused_at":"2026-01-01T00:00:00+00:00"}')
    blocks = [_past_block(1000), _active_block(100, minutes_left=10)]
    mock_ccusage(stdout=_blocks_payload(blocks))
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    state_files["IDEAS_FILE"].write_text("Some idea\n")
    result = ls.process_provider(ls.CLAUDE_PROVIDER)
    assert result is False
    # Queue must be untouched
    assert state_files["IDEAS_FILE"].read_text() == "Some idea\n"
    assert ls.pending_ideas() == ["Some idea"]


# ---------- replay recording (_write_cast_file / _execute_run_recorded) ----------

import io as _io
import subprocess as _subprocess


class _FakePopen:
    """Minimal subprocess.Popen stand-in for testing _execute_run_recorded."""
    def __init__(self, stdout="", stderr="", returncode=0, do_timeout=False):
        self.stdout = _io.StringIO(stdout)
        self.stderr = _io.StringIO(stderr)
        self.returncode = None if do_timeout else returncode
        self._do_timeout = do_timeout

    def wait(self, timeout=None):
        if self._do_timeout:
            raise _subprocess.TimeoutExpired(cmd=[], timeout=timeout or 1)
        self.returncode = self.returncode if self.returncode is not None else 0
        return self.returncode

    def kill(self):
        self.returncode = -9


def test_write_cast_file_valid_asciinema_format(tmp_path):
    """_write_cast_file produces a well-formed asciinema v2 cast."""
    path = tmp_path / "test.cast"
    events = [(0.0, "hello "), (1.5, "world\n")]
    ls._write_cast_file(path, "my idea", start_wall=1718000000.0, events=events)

    lines = path.read_text().splitlines()
    header = json.loads(lines[0])
    assert header["version"] == 2
    assert header["width"] == 220
    assert header["height"] == 50
    assert header["timestamp"] == 1718000000
    assert "my idea" in header["title"]

    ev0 = json.loads(lines[1])
    assert ev0 == [0.0, "o", "hello "]
    ev1 = json.loads(lines[2])
    assert ev1[0] == pytest.approx(1.5, abs=1e-4)
    assert ev1[1] == "o"
    assert ev1[2] == "world\n"


def test_write_cast_file_tolerates_empty_events(tmp_path):
    """A cast with no events writes a valid single-line header."""
    path = tmp_path / "empty.cast"
    ls._write_cast_file(path, "empty idea", start_wall=0.0, events=[])
    lines = [l for l in path.read_text().splitlines() if l]
    assert len(lines) == 1
    header = json.loads(lines[0])
    assert header["version"] == 2


def test_execute_run_recorded_creates_cast_on_success(run_idea_env, monkeypatch):
    """A successful recorded run writes replay.cast alongside the transcript."""
    monkeypatch.setattr(ls, "RECORD_REPLAY", True)

    def fake_popen(cmd, **kwargs):
        return _FakePopen(stdout="great output\n", stderr="", returncode=0)

    monkeypatch.setattr(ls.subprocess, "Popen", fake_popen)
    run_dir = ls._make_run_dir("test idea")
    status, combined = ls._execute_run(ls.CLAUDE_PROVIDER, "test idea", run_dir, 30)

    assert status == "ok"
    assert (run_dir / "replay.cast").exists()
    cast_lines = (run_dir / "replay.cast").read_text().splitlines()
    header = json.loads(cast_lines[0])
    assert header["version"] == 2
    assert "test idea" in header["title"]
    # Transcript still written alongside cast
    assert (run_dir / ls.CLAUDE_PROVIDER.output_name).exists()


def test_execute_run_recorded_returns_timeout(run_idea_env, monkeypatch):
    """A timed-out recorded run returns 'timeout' and still writes a cast."""
    monkeypatch.setattr(ls, "RECORD_REPLAY", True)

    def fake_popen(cmd, **kwargs):
        return _FakePopen(stdout="partial\n", do_timeout=True)

    monkeypatch.setattr(ls.subprocess, "Popen", fake_popen)
    run_dir = ls._make_run_dir("slow idea")
    status, _ = ls._execute_run(ls.CLAUDE_PROVIDER, "slow idea", run_dir, 1)

    assert status == "timeout"
    assert (run_dir / "replay.cast").exists()


def test_execute_run_recorded_detects_limit_hit(run_idea_env, monkeypatch):
    """A limit-hit failure in recording mode routes to 'limit-requeued'."""
    monkeypatch.setattr(ls, "RECORD_REPLAY", True)

    def fake_popen(cmd, **kwargs):
        return _FakePopen(
            stdout="hit your session limit", stderr="", returncode=1)

    monkeypatch.setattr(ls.subprocess, "Popen", fake_popen)
    run_dir = ls._make_run_dir("limit idea")
    status, _ = ls._execute_run(ls.CLAUDE_PROVIDER, "limit idea", run_dir, 30)

    assert status == "limit-requeued"


def test_execute_run_bypasses_recording_when_disabled(run_idea_env, monkeypatch):
    """With RECORD_REPLAY=False, _execute_run uses subprocess.run, not Popen."""
    monkeypatch.setattr(ls, "RECORD_REPLAY", False)
    popen_called = []

    def fake_popen(*args, **kwargs):
        popen_called.append(True)
        return _FakePopen()

    monkeypatch.setattr(ls.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda *a, **kw: _proc(stdout="done", returncode=0))

    run_dir = ls._make_run_dir("normal idea")
    status, _ = ls._execute_run(ls.CLAUDE_PROVIDER, "normal idea", run_dir, 30)

    assert status == "ok"
    assert not popen_called  # Popen never invoked when recording is off


def test_execute_run_recorded_fallback_on_popen_error(run_idea_env, monkeypatch):
    """If Popen raises, _execute_run_recorded falls back to _execute_run gracefully."""
    monkeypatch.setattr(ls, "RECORD_REPLAY", True)

    def bad_popen(cmd, **kwargs):
        raise OSError("fake Popen failure")

    monkeypatch.setattr(ls.subprocess, "Popen", bad_popen)
    # The fallback _execute_run uses subprocess.run
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda *a, **kw: _proc(stdout="recovered", returncode=0))

    run_dir = ls._make_run_dir("risky idea")
    status, _ = ls._execute_run(ls.CLAUDE_PROVIDER, "risky idea", run_dir, 30)

    assert status == "ok"  # fallback succeeded


# ---------- per-run artifact bundler (bundle_run_artifacts / cmd_bundle) ----------

def _seed_run_dir(tmp_path, name="20260622-000000-demo-idea", *, cast=False):
    """Create a fake completed run directory with the usual artifacts."""
    run_dir = tmp_path / "runs" / name
    run_dir.mkdir(parents=True)
    (run_dir / ls.CLAUDE_PROVIDER.output_name).write_text("# transcript\n")
    (run_dir / ls.CLAUDE_PROVIDER.error_name).write_text("a warning\n")
    if cast:
        (run_dir / "replay.cast").write_text('{"version":2}\n')
    return run_dir


def _zip_names(path):
    import zipfile
    with zipfile.ZipFile(path) as zf:
        return set(zf.namelist())


def test_bundle_collects_prompt_outputs_and_logs(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "BUNDLE_ARTIFACTS", True)
    run_dir = _seed_run_dir(run_idea_env, cast=True)

    out = ls.bundle_run_artifacts(run_dir, "demo idea", ls.CLAUDE_PROVIDER, "ok")

    assert out == run_dir / ls.BUNDLE_NAME
    assert out.exists()
    # The prompt (never otherwise persisted) and a metadata sidecar are captured.
    assert "demo idea" in (run_dir / ls.PROMPT_FILENAME).read_text()
    meta = json.loads((run_dir / ls.BUNDLE_META_FILENAME).read_text())
    assert meta["idea"] == "demo idea" and meta["status"] == "ok"
    assert meta["provider"] == "claude" and meta["run_dir"] == run_dir.name
    # Everything but the zip itself is inside the archive.
    names = _zip_names(out)
    assert {ls.CLAUDE_PROVIDER.output_name, ls.CLAUDE_PROVIDER.error_name,
            "replay.cast", ls.PROMPT_FILENAME, ls.BUNDLE_META_FILENAME} <= names
    assert ls.BUNDLE_NAME not in names


def test_bundle_disabled_is_noop(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "BUNDLE_ARTIFACTS", False)
    run_dir = _seed_run_dir(run_idea_env)

    assert ls.bundle_run_artifacts(run_dir, "demo idea", ls.CLAUDE_PROVIDER, "ok") is None
    assert not (run_dir / ls.BUNDLE_NAME).exists()
    # force=True overrides the disable switch (used by the `bundle` command).
    assert ls.bundle_run_artifacts(run_dir, "demo idea", ls.CLAUDE_PROVIDER, "ok",
                                   force=True) is not None


def test_bundle_can_exclude_cast(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "BUNDLE_ARTIFACTS", True)
    monkeypatch.setattr(ls, "BUNDLE_INCLUDE_CAST", False)
    run_dir = _seed_run_dir(run_idea_env, cast=True)

    out = ls.bundle_run_artifacts(run_dir, "demo idea", ls.CLAUDE_PROVIDER, "ok")
    assert "replay.cast" not in _zip_names(out)


def test_bundle_missing_dir_is_safe(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "BUNDLE_ARTIFACTS", True)
    gone = run_idea_env / "runs" / "does-not-exist"
    assert ls.bundle_run_artifacts(gone, "x", ls.CLAUDE_PROVIDER, "ok", force=True) is None


def test_bundle_error_never_raises(run_idea_env, monkeypatch):
    """A failure inside bundling is swallowed (logged) so a run is never harmed."""
    monkeypatch.setattr(ls, "BUNDLE_ARTIFACTS", True)
    run_dir = _seed_run_dir(run_idea_env)

    def boom(*a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr(ls.zipfile, "ZipFile", boom)
    assert ls.bundle_run_artifacts(run_dir, "demo idea", ls.CLAUDE_PROVIDER, "ok") is None


def test_run_idea_bundles_completed_run(run_idea_env, monkeypatch):
    """run_idea wires bundling into the normal completion path."""
    monkeypatch.setattr(ls, "BUNDLE_ARTIFACTS", True)
    monkeypatch.setattr(ls, "VALIDATE_IDEAS", False)
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda *a, **kw: _proc(stdout="built it", returncode=0))

    status = ls.run_idea(ls.CLAUDE_PROVIDER, "build a thing", 30)
    assert status == "ok"

    done = (run_idea_env / "ideas_done.txt").read_text()
    last_dir = done.strip().split("-> ")[-1].strip()
    bundle = run_idea_env / "runs" / last_dir / ls.BUNDLE_NAME
    assert bundle.exists()
    assert ls.PROMPT_FILENAME in _zip_names(bundle)


def test_cmd_bundle_rebuilds_named_dir(run_idea_env, monkeypatch, capsys):
    monkeypatch.setattr(ls, "BUNDLE_ARTIFACTS", False)  # forced anyway by the command
    run_dir = _seed_run_dir(run_idea_env)
    monkeypatch.setattr(ls.sys, "argv", ["last_second.py", "bundle", run_dir.name])

    ls.cmd_bundle()
    out = capsys.readouterr().out
    assert "Bundled 1/1" in out
    assert (run_dir / ls.BUNDLE_NAME).exists()


def test_cmd_bundle_all_and_missing(run_idea_env, monkeypatch, capsys):
    monkeypatch.setattr(ls, "BUNDLE_ARTIFACTS", True)
    a = _seed_run_dir(run_idea_env, name="20260622-000001-aaa")
    _seed_run_dir(run_idea_env, name="20260622-000002-bbb")
    # Pre-bundle one so --missing skips it.
    ls.bundle_run_artifacts(a, "idea a", ls.CLAUDE_PROVIDER, "ok", force=True)

    monkeypatch.setattr(ls.sys, "argv", ["last_second.py", "bundle", "--all", "--missing"])
    ls.cmd_bundle()
    out = capsys.readouterr().out
    assert "Bundled 1/1" in out  # only the un-bundled dir


# ---------- run-one --dry-run ----------

def test_dry_run_prints_idea_and_token_estimate(state_files, capsys):
    state_files["IDEAS_FILE"].write_text("Do something cool\n")
    ls.cmd_run_one("claude", dry_run=True)
    out = capsys.readouterr().out
    assert "Dry-run" in out
    assert "Do something cool" in out
    assert "Est. input" in out
    assert "tokens" in out


def test_dry_run_does_not_pop_idea(state_files, capsys):
    state_files["IDEAS_FILE"].write_text("Do something cool\n")
    ls.cmd_run_one("claude", dry_run=True)
    assert state_files["IDEAS_FILE"].read_text() == "Do something cool\n"


def test_dry_run_empty_queue_exits(state_files, capsys, monkeypatch):
    state_files["IDEAS_FILE"].write_text("")
    with pytest.raises(SystemExit):
        ls.cmd_run_one("claude", dry_run=True)


def test_dry_run_shows_time_budget(state_files, capsys, monkeypatch):
    monkeypatch.setattr(ls, "IDEA_TIMEOUT", 540)
    state_files["IDEAS_FILE"].write_text("Build a widget\n")
    ls.cmd_run_one("claude", dry_run=True)
    out = capsys.readouterr().out
    assert "540s" in out


def test_dry_run_respects_idea_cap(state_files, capsys, monkeypatch):
    monkeypatch.setattr(ls, "IDEA_TIMEOUT", 540)
    state_files["IDEAS_FILE"].write_text("Build a widget [timeout=60s]\n")
    ls.cmd_run_one("claude", dry_run=True)
    out = capsys.readouterr().out
    # Effective budget is capped to 60s; raw idea cap note present.
    assert "60s" in out
    # Queue is unmodified (annotation still present in the file).
    assert "[timeout=60s]" in state_files["IDEAS_FILE"].read_text()


def test_estimate_tokens_basic():
    text = "a" * 400
    assert ls._estimate_tokens(text) == 100


def test_estimate_tokens_minimum():
    assert ls._estimate_tokens("") == 1


# ---------- model selection (CLAUDE_MODEL / COPILOT_MODEL / --model) ----------

def test_model_args_empty_is_no_flag():
    assert ls._model_args("") == []


def test_model_args_pins_model():
    assert ls._model_args("opus") == ["--model", "opus"]


def test_claude_build_cmd_omits_model_by_default(monkeypatch):
    monkeypatch.setattr(ls, "find_tool", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(ls, "CLAUDE_MODEL", "")
    cmd = ls.CLAUDE_PROVIDER.build_cmd("do a thing")
    assert "--model" not in cmd


def test_claude_build_cmd_injects_pinned_model(monkeypatch):
    monkeypatch.setattr(ls, "find_tool", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(ls, "CLAUDE_MODEL", "sonnet")
    cmd = ls.CLAUDE_PROVIDER.build_cmd("do a thing")
    assert cmd[cmd.index("--model") + 1] == "sonnet"


def test_copilot_build_cmd_injects_pinned_model(monkeypatch):
    # The copilot CLI may not be installed, so stub the tool lookup.
    monkeypatch.setattr(ls, "find_tool", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(ls, "COPILOT_MODEL", "gpt-5")
    cmd = ls.COPILOT_PROVIDER.build_cmd("do a thing")
    assert cmd[cmd.index("--model") + 1] == "gpt-5"


def test_pop_flag_value_space_form():
    argv = ["run-one", "--model", "opus", "copilot"]
    assert ls._pop_flag_value(argv, "--model") == "opus"
    assert argv == ["run-one", "copilot"]  # provider positional preserved


def test_pop_flag_value_equals_form():
    argv = ["check", "--model=haiku"]
    assert ls._pop_flag_value(argv, "--model") == "haiku"
    assert argv == ["check"]


def test_pop_flag_value_absent():
    argv = ["watch"]
    assert ls._pop_flag_value(argv, "--model") is None
    assert argv == ["watch"]


def test_pop_flag_value_trailing_without_value():
    argv = ["status", "--model"]
    assert ls._pop_flag_value(argv, "--model") is None
    assert argv == ["status"]


# ---------- fail-closed launch gate (improvement 1) ----------
#
# The rule under test: an unavailable, empty, or unparseable ccusage result, or
# an allotment that cannot be sized, must mean DO NOT RUN. These tests drive the
# whole decision — process_provider — not just the parser, so a future refactor
# that re-opens the gate somewhere downstream still fails here.

def _no_launch_env(monkeypatch, state_files, tmp_path):
    """Wire process_provider so that a launch, if one happened, would be visible."""
    launched = []
    monkeypatch.setattr(ls, "run_idea",
                        lambda prov, idea, budget: launched.append(idea) or "ok")
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    monkeypatch.setattr(ls, "REFILL_MINUTES", 0.0)
    state_files["IDEAS_FILE"].write_text(f"do the thing [dir={tmp_path}] [goal=g]\n")
    return launched


@pytest.mark.parametrize("kwargs, fault_fragment", [
    ({"stdout": "{ this is not valid json"}, "not valid JSON"),
    ({"stdout": ""}, "no output"),
    ({"stdout": json.dumps({"unexpected": True})}, "blocks"),
    ({"stdout": json.dumps({"blocks": "nope"})}, "blocks"),
    ({"stdout": "", "returncode": 2, "stderr": "boom"}, "exited 2"),
    ({"raises": OSError("npx exploded")}, "call failed"),
])
def test_unusable_ccusage_never_launches(mock_ccusage, state_files, monkeypatch,
                                         tmp_path, kwargs, fault_fragment):
    launched = _no_launch_env(monkeypatch, state_files, tmp_path)
    mock_ccusage(**kwargs)

    assert ls.process_provider(ls.CLAUDE_PROVIDER) is False
    assert launched == []                                  # nothing was run
    assert fault_fragment in ls.usage_fault()["fault"]      # and status can say why
    assert ls.pending_ideas()                              # queue untouched


def test_missing_ccusage_binary_never_launches(state_files, monkeypatch, tmp_path):
    launched = _no_launch_env(monkeypatch, state_files, tmp_path)
    monkeypatch.setattr(ls, "USAGE_STATE_FILE", tmp_path / ".usage_state.json")

    def no_tool(name):
        raise RuntimeError(f"'{name}' not found on PATH")

    monkeypatch.setattr(ls, "find_tool", no_tool)
    assert ls.process_provider(ls.CLAUDE_PROVIDER) is False
    assert launched == []
    assert "unavailable" in ls.usage_fault()["fault"]


def test_unsizable_allotment_never_launches(mock_ccusage, state_files, monkeypatch, tmp_path):
    """No completed block -> percent is None -> unknown usage -> fail closed."""
    launched = _no_launch_env(monkeypatch, state_files, tmp_path)
    mock_ccusage(stdout=_blocks_payload([_active_block(5000, minutes_left=10)]))

    assert ls.process_provider(ls.CLAUDE_PROVIDER) is False
    assert launched == []
    decision = ls.launch_decision(ls.CLAUDE_PROVIDER, 10.0, None,
                                  {"id": "b", "totalTokens": 5000})
    assert decision["allow"] is False
    assert "failing closed" in decision["reason"]


def test_unknown_usage_override_is_opt_in(monkeypatch):
    monkeypatch.setattr(ls, "ALLOW_UNKNOWN_USAGE", True)
    decision = ls.launch_decision(ls.CLAUDE_PROVIDER, 10.0, None, {"id": "b"})
    assert decision["allow"] is True                      # only with the override on


def test_hard_floor_blocks_a_nearly_closed_window(mock_ccusage, state_files,
                                                  monkeypatch, tmp_path):
    launched = _no_launch_env(monkeypatch, state_files, tmp_path)
    monkeypatch.setattr(ls, "MIN_MINUTES_LEFT", 2.0)
    mock_ccusage(stdout=_blocks_payload(
        [_past_block(10000), _active_block(100, minutes_left=1)]))

    assert ls.process_provider(ls.CLAUDE_PROVIDER) is False
    assert launched == []


def test_per_block_launch_budget_is_capped(monkeypatch, tmp_path):
    active = {"id": "block-1", "totalTokens": 10}
    monkeypatch.setattr(ls, "MAX_IDEAS_PER_BLOCK", 2)
    for _ in range(2):
        assert ls.launch_decision(ls.CLAUDE_PROVIDER, 10.0, 10.0, active)["allow"]
        ls.note_block_launch(active)
    decision = ls.launch_decision(ls.CLAUDE_PROVIDER, 10.0, 10.0, active)
    assert decision["allow"] is False
    assert "per-block launch budget" in decision["reason"]
    # A new block starts the budget over.
    assert ls.launch_decision(ls.CLAUDE_PROVIDER, 10.0, 10.0,
                              {"id": "block-2"})["allow"] is True


def test_every_gate_is_reported_for_explainability(monkeypatch):
    decision = ls.launch_decision(ls.CLAUDE_PROVIDER, 10.0, 10.0, {"id": "b"})
    names = [g["name"] for g in decision["gates"]]
    assert names == ["sandbox", "usage-source", "usage-known", "hard-floor",
                     "trigger", "usage-cap", "block-budget"]
    assert all(g["detail"] for g in decision["gates"])


def test_estimate_basis_reports_anchor_and_confidence():
    blocks = [_past_block(1000), _past_block(9000), _past_block(8000),
              _active_block(500)]
    basis = ls.estimate_basis(blocks)
    assert basis["anchor_tokens"] == 9000
    assert basis["history"] == 3
    assert basis["spread"] > 0.5
    assert basis["confidence"].startswith("low")


def test_estimate_basis_without_history_is_empty():
    basis = ls.estimate_basis([_active_block(500)])
    assert basis["anchor_tokens"] is None
    assert basis["confidence"] == "none"


def test_status_surfaces_the_usage_fault(mock_ccusage, monkeypatch, capsys):
    monkeypatch.setattr(ls, "COPILOT_ENABLED", False)
    mock_ccusage(stdout="not json at all")
    ls.cmd_status()
    out = capsys.readouterr().out
    assert "UNKNOWN" in out
    assert "Failing closed" in out


# ---------- unattended run sandbox (improvement 2) ----------

def test_target_declaration_is_required_by_default():
    assert ls.REQUIRE_IDEA_TARGET is True


def test_run_idea_refuses_an_idea_without_a_directory(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "REQUIRE_IDEA_TARGET", True)   # the real default
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    calls = []
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or _proc(stdout="", returncode=0))

    status = ls.run_idea(ls.CLAUDE_PROVIDER, "do something useful somewhere", 30)

    assert status == "no-target"
    assert calls == []                                     # the agent never started
    assert "[no-target]" in (run_idea_env / "ideas_done.txt").read_text()
    assert ls.retry_ready_at("do something useful somewhere") is None  # not retried


def test_run_idea_refuses_an_idea_without_a_goal(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "REQUIRE_IDEA_TARGET", True)
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    calls = []
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or _proc(stdout="", returncode=0))
    idea = f"do something useful [dir={run_idea_env / 'project'}]"

    assert ls.run_idea(ls.CLAUDE_PROVIDER, idea, 30) == "no-target"
    assert calls == []


@pytest.mark.parametrize("raw, fragment", [
    (None, "no target directory declared"),
    ("", "no target directory declared"),
    ("/definitely/not/here", "does not exist"),
    ("/", "filesystem root"),
])
def test_resolve_target_dir_refusals(raw, fragment):
    path, error = ls.resolve_target_dir(raw)
    assert path is None
    assert fragment in error


def test_resolve_target_dir_refuses_home_and_own_repo(tmp_path, monkeypatch):
    path, error = ls.resolve_target_dir(str(Path.home()))
    assert path is None and "home directory" in error
    # Pointing an unattended agent at the tool that launches it is never allowed.
    monkeypatch.setattr(ls, "BASE_DIR", tmp_path)
    (tmp_path / "inside").mkdir()
    path, error = ls.resolve_target_dir(str(tmp_path / "inside"))
    assert path is None and "inside this tool's repo" in error


def test_resolve_target_dir_accepts_a_real_project(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    path, error = ls.resolve_target_dir(str(project))
    assert error is None
    assert path == project.resolve()


@pytest.mark.parametrize("line, clean, has_dir, goal", [
    ("ship it [dir=/tmp] [goal=make x]", "ship it", True, "make x"),
    ("ship it [cwd=/tmp]", "ship it", True, None),
    ("ship it", "ship it", False, None),
])
def test_parse_idea_target(line, clean, has_dir, goal):
    text, raw_dir, parsed_goal = ls.parse_idea_target(line)
    assert text == clean
    assert (raw_dir is not None) == has_dir
    assert parsed_goal == goal


def test_run_pins_cwd_and_permission_mode(run_idea_env, monkeypatch):
    """A launched run works in the declared directory, under an explicit mode."""
    monkeypatch.setattr(ls, "REQUIRE_IDEA_TARGET", True)
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    monkeypatch.setattr(ls, "CLAUDE_FLAGS", ["--permission-mode", "bypassPermissions"])
    monkeypatch.setattr(ls, "UNATTENDED_PERMISSION_MODE", "acceptEdits")
    project = run_idea_env / "project"
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"], seen["cwd"] = cmd, kwargs.get("cwd")
        return _proc(stdout="built it", returncode=0)

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    idea = _decl("build a thing", project, goal="a thing that builds")

    assert ls.run_idea(ls.CLAUDE_PROVIDER, idea, 30) == "ok"
    assert seen["cwd"] == project.resolve()               # never the repo, never $HOME
    # The mode is written into the command line, not inherited, and the
    # configured-but-riskier mode from CLAUDE_FLAGS is dropped.
    assert seen["cmd"].count("--permission-mode") == 1
    assert seen["cmd"][seen["cmd"].index("--permission-mode") + 1] == "acceptEdits"
    assert "bypassPermissions" not in seen["cmd"]
    prompt = " ".join(seen["cmd"])
    assert str(project.resolve()) in prompt               # the constraint is in the prompt
    assert "a thing that builds" in prompt
    assert "[dir=" not in prompt and "[goal=" not in prompt


def test_pinned_claude_flags_strips_inherited_modes(monkeypatch):
    monkeypatch.setattr(ls, "UNATTENDED_PERMISSION_MODE", "acceptEdits")
    flags = ls.pinned_claude_flags(["--permission-mode=bypassPermissions", "--verbose",
                                    "--permission-mode", "plan"])
    assert flags == ["--permission-mode", "acceptEdits", "--verbose"]


def test_plan_shows_the_sandbox_constraint(mock_ccusage, state_files, monkeypatch,
                                           tmp_path, capsys):
    monkeypatch.setattr(ls, "COPILOT_ENABLED", False)
    monkeypatch.setattr(ls, "REQUIRE_IDEA_TARGET", True)
    project = tmp_path / "proj"
    project.mkdir()
    state_files["IDEAS_FILE"].write_text(
        _decl("ship a feature", project, goal="ship the feature") + "\n"
        + "an idea with no declaration\n")
    mock_ccusage(stdout=_blocks_payload(
        [_past_block(10000), _active_block(100, minutes_left=30)]))
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")

    plan = ls.plan_provider(ls.CLAUDE_PROVIDER)
    assert [r["idea"] for r in plan["would_run"]] == ["ship a feature"]
    assert plan["would_run"][0]["dir"] == str(project.resolve())
    assert plan["would_run"][0]["permission_mode"] == ls.UNATTENDED_PERMISSION_MODE
    assert plan["skipped"][0]["idea"] == "an idea with no declaration"
    assert "refused" in plan["skipped"][0]["why"]

    ls.cmd_plan()
    out = capsys.readouterr().out
    assert "--permission-mode" in out
    assert str(project.resolve()) in out


def test_fallback_is_refused_unless_unsandboxed_runs_are_allowed(run_idea_env, monkeypatch):
    """Copilot cannot be pinned to a permission mode, so it is not a silent fallback."""
    monkeypatch.setattr(ls, "FALLBACK_ENABLED", True)
    monkeypatch.setattr(ls, "FALLBACK_PROVIDER", "copilot")
    monkeypatch.setattr(ls, "ALLOW_UNSANDBOXED_PROVIDERS", False)
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd[0])
        return _proc(stdout="API error 529 Overloaded", returncode=1)

    monkeypatch.setattr(ls.subprocess, "run", fake_run)
    ls.run_idea(ls.CLAUDE_PROVIDER, "ship a feature", 30)
    assert "claude" in calls
    assert not any("copilot" in c for c in calls)         # copilot never started


def test_unsandboxed_provider_gate_is_closed_by_default(monkeypatch):
    monkeypatch.setattr(ls, "ALLOW_UNSANDBOXED_PROVIDERS", False)
    decision = ls.launch_decision(ls.COPILOT_PROVIDER, 10.0, 10.0, {"id": "b"})
    assert decision["allow"] is False
    assert decision["gates"][0]["name"] == "sandbox"
    assert "cannot be sandboxed" in decision["reason"]
    monkeypatch.setattr(ls, "ALLOW_UNSANDBOXED_PROVIDERS", True)
    monkeypatch.setattr(ls.COPILOT_PROVIDER, "threshold_minutes", 45.0)
    assert ls.launch_decision(ls.COPILOT_PROVIDER, 10.0, 10.0, {"id": "b"})["allow"] is True


def test_pinned_claude_flags_drops_widening_flags(monkeypatch):
    monkeypatch.setattr(ls, "UNATTENDED_PERMISSION_MODE", "acceptEdits")
    flags = ls.pinned_claude_flags(["--dangerously-skip-permissions", "--add-dir", "/", "/etc",
                                    "--verbose", "--add-dir=/home", "--output-format", "text"])
    assert flags == ["--permission-mode", "acceptEdits", "--verbose", "--output-format", "text"]


def test_parallel_batch_never_exceeds_the_block_budget(mock_ccusage, state_files,
                                                      monkeypatch, tmp_path):
    launched = []
    monkeypatch.setattr(ls, "run_idea",
                        lambda prov, idea, budget: launched.append(idea) or "ok")
    monkeypatch.setattr(ls, "TOKEN_LIMIT", "auto")
    monkeypatch.setattr(ls, "PAUSE_FILE", tmp_path / ".paused")
    monkeypatch.setattr(ls, "REFILL_MINUTES", 0.0)
    monkeypatch.setattr(ls, "AUTO_GENERATE_IDEAS", False, raising=False)
    monkeypatch.setattr(ls, "MAX_PARALLEL_IDEAS", 5)
    monkeypatch.setattr(ls, "MAX_IDEAS_PER_BLOCK", 2)
    monkeypatch.setattr(ls.CLAUDE_PROVIDER, "threshold_minutes", 45.0)
    state_files["IDEAS_FILE"].write_text(
        "".join(_decl(f"idea {i}", tmp_path) + "\n" for i in range(6)))
    mock_ccusage(stdout=_blocks_payload(
        [_past_block(100000), _active_block(100, minutes_left=30)]))

    ls.process_provider(ls.CLAUDE_PROVIDER)
    assert len(launched) == 2


# ---------- ideas/ store (improvement 3) ----------

@pytest.fixture
def store(monkeypatch, tmp_path, state_files):
    """An enabled, empty ideas/ store with every state file in tmp."""
    ideas_dir = tmp_path / "ideas"
    ideas_dir.mkdir()
    monkeypatch.setattr(ls, "IDEAS_DIR", ideas_dir)
    monkeypatch.setattr(ls, "RUNS_DIR", tmp_path / "runs")
    project = tmp_path / "project"
    project.mkdir()
    return types.SimpleNamespace(dir=ideas_dir, project=project, files=state_files)


def test_store_file_roundtrips_through_format_and_parse(store):
    idea = ls.Idea(id="0001-x", text="Build x [timeout=5m]", dir=str(store.project),
                   goal="make x", status="failed", attempts=2, last_error="exit-1",
                   created="2026-09-01T10:00:00", order=3,
                   history=[(7, "2026-09-01 10:00 [exit-1] Build x -> run-1")])
    parsed = ls.parse_idea_file(ls.format_idea(idea))
    assert parsed == idea


def test_store_queue_pop_requeue_and_done(store):
    for n in ("one", "two"):
        ls.save_idea(ls.new_idea(f"idea {n}", dir=str(store.project), goal="g"))
    lines = ls.pending_ideas()
    assert [ls.parse_idea_target(line)[0] for line in lines] == ["idea one", "idea two"]
    assert all("[id=" in line and "[dir=" in line for line in lines)

    popped = ls.pop_ready_idea()
    assert ls.get_idea(ls.idea_id_of(popped)).status == "running"
    assert len(ls.pending_ideas()) == 1

    ls.requeue_idea_bottom(popped)
    assert ls.parse_idea_target(ls.pending_ideas()[-1])[0] == "idea one"

    popped = ls.pop_ready_idea()
    ls.mark_done("idea two", "ok", Path("run-2"), queue_line=popped)
    done = ls.get_idea(ls.idea_id_of(popped))
    assert done.status == "done" and done.completed
    # ideas_done.txt is generated from the store.
    assert store.files["DONE_FILE"].read_text().strip().endswith("[ok] idea two -> run-2")


def test_store_absorbs_lines_appended_to_ideas_txt(store):
    store.files["IDEAS_FILE"].write_text(
        f"# comment stays\nnew idea from the dashboard [dir={store.project}] [goal=g]\n")
    lines = ls.pending_ideas()
    assert len(lines) == 1
    idea = ls.get_idea(ls.idea_id_of(lines[0]))
    assert idea.dir == str(store.project) and idea.goal == "g"
    assert store.files["IDEAS_FILE"].read_text() == "# comment stays\n"


def test_store_auto_parks_after_repeated_failures(store, monkeypatch):
    monkeypatch.setattr(ls, "AUTO_PARK_AFTER", 3)
    ls.save_idea(ls.new_idea("flaky idea", dir=str(store.project), goal="g"))
    # The statuses run_idea records for a retried error; retries stay pending.
    statuses = ["error-requeued (1/5, backoff 1s)", "error-requeued (2/5, backoff 1s)",
                "error-requeued (3/5, backoff 1s)"]
    for attempt, status in enumerate(statuses):
        line = ls.pop_ready_idea()
        assert line is not None, f"attempt {attempt} found nothing to run"
        ls.requeue_idea_bottom(line)                       # what schedule_retry does
        ls.mark_done("flaky idea", status, Path(f"run-{attempt}"), queue_line=line)
    idea = ls.load_ideas()[0]
    assert idea.status == "parked"
    assert "auto-parked after 3" in idea.last_error
    assert ls.pending_ideas() == []                        # it stops consuming quota


def test_store_refused_idea_is_parked_not_lost(store, monkeypatch):
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    monkeypatch.setattr(ls, "WEBHOOK_URL", "")
    monkeypatch.setattr(ls, "REQUIRE_IDEA_TARGET", True)
    ls.save_idea(ls.new_idea("an idea with no directory at all"))
    line = ls.pop_ready_idea()
    assert ls.run_idea(ls.CLAUDE_PROVIDER, line, 30) == "no-target"
    idea = ls.load_ideas()[0]
    assert idea.status == "parked"
    assert "no target directory" in idea.last_error


def test_store_commands_add_park_retry_list(store, capsys):
    assert ls.cmd_add(["ship it", "--dir", str(store.project), "--goal", "ship"]) == 0
    assert ls.cmd_add(["no dir here", "--goal", "x"]) == 1      # refused at the door
    idea = ls.load_ideas()[0]
    assert ls.cmd_park([idea.id, "--reason", "later"]) == 0
    assert ls.get_idea(idea.id).status == "parked"
    assert ls.cmd_retry([idea.id]) == 0
    again = ls.get_idea(idea.id)
    assert again.status == "pending" and again.attempts == 0 and again.last_error == ""
    assert ls.cmd_list([]) == 0
    out = capsys.readouterr().out
    assert "pending: 1" in out and idea.id in out


def test_status_reports_queue_state_from_the_store(store, mock_ccusage, monkeypatch, capsys):
    monkeypatch.setattr(ls, "COPILOT_ENABLED", False)
    ls.save_idea(ls.new_idea("declared", dir=str(store.project), goal="g"))
    ls.save_idea(ls.new_idea("undeclared idea"))
    parked = ls.new_idea("parked idea", status="parked")
    ls.save_idea(parked)
    mock_ccusage(stdout=_blocks_payload([]))
    ls.cmd_status()
    out = capsys.readouterr().out
    assert "Idea store" in out
    assert "pending 2" in out and "parked 1" in out
    assert "1 pending idea(s) lack dir/goal" in out


def _load_migrator():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "migrate_ideas", Path(__file__).parent / "scripts" / "migrate_ideas.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migration_round_trips_and_preserves_originals(tmp_path, monkeypatch):
    src = tmp_path / "legacy"
    src.mkdir()
    done = ("2026-06-12 01:18 [ok] Write a CSV tool -> 20260612-011626-write\n"
            "2026-06-12 16:55 [exit-1] Build a timer -> 20260612-165512-build\n"
            "2026-06-12 16:56 [exit-1] Build a timer -> 20260612-165601-build\n"
            "2026-06-13 02:53 [ok] no arrow on this legacy line\n"
            "2026-06-13 02:53 [ok] Build a timer -> 20260613-x (sonnet)\n"
            "2026-06-14 01:00 [limit-requeued] Big review -> 20260614-big\n")
    files = {
        "ideas.txt": "# header\nqueued one [dir=/tmp] [goal=g]\n",
        "ideas_C.txt": "\n", "ideas_tutorials.txt": "queued two\n",
        "ideas_done.txt": done,
        ".idea_retries.json": json.dumps({"Only in retries": 2}),
    }
    for name, body in files.items():
        (src / name).write_text(body)
    before = {p.name: p.read_bytes() for p in src.iterdir()}
    monkeypatch.setattr(ls, "IDEAS_DIR", tmp_path / "unused")

    mig = _load_migrator()
    out = tmp_path / "ideas"
    assert mig.main(["--src", str(src), "--out", str(out)]) == 0
    assert {p.name: p.read_bytes() for p in src.iterdir() if p.is_file()} == before

    monkeypatch.setattr(ls, "IDEAS_DIR", out)
    by_text = {i.text: i for i in ls.load_ideas()}
    assert ls.render_done_log() == done                       # byte-for-byte
    assert by_text["Write a CSV tool"].status == "done"
    assert by_text["Build a timer"].status == "done"
    assert len(by_text["Build a timer"].history) == 3
    assert by_text["Big review"].status == "parked"
    assert by_text["Only in retries"].attempts == 2
    assert by_text["queued one"].status == "pending"
    assert by_text["queued one"].dir == "/tmp"
    assert by_text["queued two"].status == "pending"
    # A second run refuses to overwrite; verify-only still passes.
    assert mig.main(["--src", str(src), "--out", str(out)]) == 1
    assert mig.main(["--src", str(src), "--out", str(out), "--verify-only"]) == 0


# ---------- run records and report (improvement 4) ----------

def test_run_idea_records_duration_diff_and_summary(run_idea_env, monkeypatch):
    monkeypatch.setattr(ls, "REQUIRE_IDEA_TARGET", True)
    monkeypatch.setattr(ls, "DESKTOP_NOTIFY", False)
    project = run_idea_env / "project"
    monkeypatch.setattr(ls, "_git_snapshot", lambda d: "abc123")
    monkeypatch.setattr(ls, "_in_git_repo", lambda d: True)

    def fake_git(args, cwd):
        if args[0] == "diff":
            return " 3 files changed, 40 insertions(+), 2 deletions(-)\n"
        return "new_file.py\n"

    monkeypatch.setattr(ls, "_git", fake_git)
    monkeypatch.setattr(ls.subprocess, "run",
                        lambda cmd, **kw: _proc(stdout="Working...\nAdded a CLI with tests.\n"))
    assert ls.run_idea(ls.CLAUDE_PROVIDER, _decl("build a cli", project), 30) == "ok"

    (rec,) = ls.load_run_records()
    assert rec["status"] == "ok" and rec["ok"] is True
    assert rec["files_changed"] == 3 and rec["insertions"] == 40 and rec["deletions"] == 2
    assert rec["untracked"] == 1
    assert rec["summary"] == "Added a CLI with tests."
    assert rec["dir"] == str(project.resolve())
    assert rec["duration_s"] >= 0


def test_token_patches_merge_into_records(monkeypatch):
    for run in ("r1", "r2"):
        ls.record_run(f"idea {run}", "claude", "ok", Path(run), 1.0, None, "", None)
    ls.attribute_tokens(["r1", "r2"], 1000)
    records = {r["run"]: r for r in ls.load_run_records()}
    assert records["r1"]["tokens"] == 500 and records["r2"]["tokens"] == 500


def test_report_summarizes_the_period(monkeypatch, capsys):
    now = dt.datetime.now(dt.timezone.utc)
    rows = [
        {"run": "a", "idea_id": "0001-good", "status": "ok", "ok": True, "files_changed": 4,
         "insertions": 10, "deletions": 1, "untracked": 0, "duration_s": 60, "tokens": 100},
        {"run": "b", "idea_id": "0002-bad", "status": "exit-1", "ok": False, "duration_s": 30},
        {"run": "c", "idea_id": "0002-bad", "status": "timeout-gaveup", "ok": False, "duration_s": 30},
        {"run": "d", "idea_id": "0003-refused", "status": "no-target", "ok": False},
    ]
    old = {"run": "z", "idea_id": "0009-old", "status": "ok", "ok": True,
           "finished_at": (now - dt.timedelta(days=90)).isoformat()}
    with ls.RUN_RECORDS_FILE.open("w") as f:
        for row in rows:
            f.write(json.dumps({**row, "finished_at": now.isoformat()}) + "\n")
        f.write(json.dumps(old) + "\n")

    rep = ls.build_report(ls.parse_period("30d"))
    assert rep["runs"] == 3                        # refused + out-of-window excluded
    assert rep["ideas_attempted"] == 2
    assert rep["success_rate"] == pytest.approx(1 / 3)
    assert rep["productive_runs"] == 1
    assert rep["files_changed"] == 4
    assert [a["idea_id"] for a in rep["consistently_failing"]] == ["0002-bad"]

    assert ls.cmd_report(["--last", "30d"]) == 0
    out = capsys.readouterr().out
    assert "Success rate" in out and "0002-bad" in out
    assert ls.cmd_report(["--last", "soon"]) == 2


def test_parse_period():
    assert ls.parse_period("30d") == dt.timedelta(days=30)
    assert ls.parse_period("12h") == dt.timedelta(hours=12)
    assert ls.parse_period("2w") == dt.timedelta(weeks=2)
    with pytest.raises(ValueError):
        ls.parse_period("30")


def test_report_falls_back_to_the_done_log(state_files):
    today = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    state_files["DONE_FILE"].write_text(
        f"{today} [ok] shipped thing -> run-a\n"
        f"{today} [exit-1] broken thing -> run-b\n"
        f"{today} [exit-1] broken thing\n"
        f"{today} [limit-requeued] never ran -> run-c\n")
    rep = ls.build_report(ls.parse_period("7d"))
    assert rep["source"] == "done-log"
    assert rep["runs"] == 3 and rep["ok"] == 1
    assert [a["idea"] for a in rep["consistently_failing"]] == ["broken thing"]
