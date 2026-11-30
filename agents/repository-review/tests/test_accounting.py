import concurrent.futures
import copy
import sqlite3

import pytest

from repo_review.config import DEFAULT_LIMITS, Config
from repo_review.state import BudgetExhausted, RateWait, State
from repo_review.util import ReviewError


def make(state):
    run = state.submit("example/sample", "sample", "test", "config")
    job = {"id": "job", "category": "correctness"}
    return run, job


def test_concurrent_reservations_never_overrun_daily_cap(tmp_path):
    state = State(tmp_path / "review.sqlite")
    run, job = make(state)
    limits = {**DEFAULT_LIMITS, "daily_calls": 7, "rpm": 100, "concurrency": 100}
    quota = {"used": 0, "limit": 1000, "remaining": 1000}

    def reserve(_):
        try:
            return state.reserve(run, job, "nvidia/a:free", limits, quota)["id"]
        except BudgetExhausted:
            return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        ids = list(pool.map(reserve, range(30)))
    assert len(set(ids) - {None}) == 7
    assert len(state.calls()) == 7


def test_restart_never_refunds_unknown_or_failed_calls(tmp_path):
    path = tmp_path / "review.sqlite"
    state = State(path)
    run, job = make(state)
    limits = {**DEFAULT_LIMITS, "daily_calls": 1}
    call = state.reserve(
        run, job, "nvidia/a:free", limits, {"used": 0, "limit": 1000, "remaining": 1000}
    )
    assert call["status"] == "reserved"
    restarted = State(path)
    restarted.recover()
    assert restarted.calls()[0]["status"] == "unknown"
    with pytest.raises(BudgetExhausted):
        restarted.reserve(
            run, job, "nvidia/b:free", limits, {"used": 0, "limit": 1000, "remaining": 1000}
        )


def test_provider_50_tier_retains_fixed_20_percent_floor(tmp_path):
    state = State(tmp_path / "review.sqlite")
    run, job = make(state)
    limits = {**DEFAULT_LIMITS, "rpm": 100}
    for index in range(40):
        call = state.reserve(
            run, job, "nvidia/a:free", limits, {"used": index, "limit": 50, "remaining": 50 - index}
        )
        call["status"] = "completed"
        state.save_call(call)
    with pytest.raises(BudgetExhausted):
        state.reserve(run, job, "nvidia/a:free", limits, {"used": 40, "limit": 50, "remaining": 10})
    assert len(state.calls()) == 40


def test_rate_and_concurrency_are_shared_across_models_and_repos(tmp_path):
    state = State(tmp_path / "review.sqlite")
    run, job = make(state)
    quota = {"used": 0, "limit": 1000, "remaining": 1000}
    limits = {**DEFAULT_LIMITS, "rpm": 1}
    call = state.reserve(run, job, "nvidia/a:free", limits, quota)
    call["status"] = "completed"
    state.save_call(call)
    other = state.submit("example/other", "other", "test", "config")
    with pytest.raises(RateWait):
        state.reserve(other, job, "nvidia/b:free", limits, quota)


def test_verification_headroom_is_reserved_before_discovery(tmp_path):
    state = State(tmp_path / "review.sqlite")
    run, job = make(state)
    limits = {**DEFAULT_LIMITS, "run_calls": 3}
    quota = {"used": 0, "limit": 1000, "remaining": 1000}
    call = state.reserve(run, job, "nvidia/a:free", limits, quota, keep=2)
    call["status"] = "completed"
    state.save_call(call)
    with pytest.raises(BudgetExhausted):
        state.reserve(run, job, "nvidia/a:free", limits, quota, keep=2)
    assert state.reserve(run, job, "nvidia/a:free", limits, quota, keep=0)


def test_corruption_disables_state_instead_of_recreating_allowance(tmp_path):
    path = tmp_path / "bad.sqlite"
    path.write_bytes(b"not a database")
    with pytest.raises(ReviewError):
        State(path)
    assert path.read_bytes() == b"not a database"


def test_backup_is_consistent_and_preserves_calls(tmp_path):
    state = State(tmp_path / "review.sqlite")
    run, job = make(state)
    state.reserve(
        run, job, "nvidia/a:free", DEFAULT_LIMITS, {"used": 0, "limit": 1000, "remaining": 1000}
    )
    dest = tmp_path / "snapshot.sqlite"
    state.backup(dest)
    restored = State(dest)
    assert len(restored.calls()) == 1
    assert dest.stat().st_mode & 0o077 == 0
    with sqlite3.connect(dest) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_quota_metadata_must_be_present(tmp_path):
    state = State(tmp_path / "review.sqlite")
    with pytest.raises(ReviewError):
        state.record_quota({"limit": 1000})
    with pytest.raises(ReviewError):
        state.record_quota({"used": False, "limit": 1000, "remaining": 1000})


@pytest.mark.parametrize(
    "edit",
    [
        {"models": {"discovery": "paid/model", "verifier_a": "a:free", "verifier_b": "b:free"}},
        {"limits": {"daily_calls": 0}},
        {"limits": {"daily_calls": True}},
        {"limits": {"typo_daily_limit": 1}},
        {"typo_budget": 1},
        {
            "transport": {
                "kind": "openrouter",
                "base_url": "https://evil.example/api",
                "credential": {"kind": "environment"},
            }
        },
        {
            "transport": {
                "kind": "openrouter",
                "credential": {"kind": "file", "path": "x", "value": "secret"},
            }
        },
    ],
)
def test_invalid_configuration_fails_closed(config_data, edit):
    data = copy.deepcopy(config_data)
    data.update(edit)
    with pytest.raises(ReviewError):
        Config(data)


def test_missing_initialized_ledger_is_not_silently_reset(tmp_path):
    path = tmp_path / "review.sqlite"
    State(path)
    path.unlink()
    with pytest.raises(ReviewError, match="Ledger missing"):
        State(path)


def test_lagging_provider_counter_never_replenishes_completed_dispatches(tmp_path):
    state = State(tmp_path / "review.sqlite")
    run, job = make(state)
    limits = {**DEFAULT_LIMITS, "rpm": 100}
    quota = {"used": 0, "limit": 50, "remaining": 50}
    for _ in range(40):
        call = state.reserve(run, job, "nvidia/a:free", limits, quota)
        call["status"] = "completed"
        state.save_call(call)
    restarted = State(state.path)
    with pytest.raises(BudgetExhausted):
        restarted.reserve(run, job, "nvidia/a:free", limits, quota)
