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


@pytest.fixture
def mock_ccusage(monkeypatch):
    """Return a setter that wires get_window to a canned ccusage result.

    Pass a payload string (or raise/exit kwargs) to control what the mocked
    `ccusage` call produces. find_tool is stubbed so no PATH lookup happens.
    """
    monkeypatch.setattr(ls, "find_tool", lambda name: name)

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
        "IDEAS_FILE": tmp_path / "ideas.txt",
        "DONE_FILE": tmp_path / "ideas_done.txt",
        "SUGGESTIONS_FILE": tmp_path / "IDEAS_SUGGESTIONS.md",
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
