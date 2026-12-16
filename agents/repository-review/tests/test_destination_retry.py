from unittest.mock import Mock

import pytest

from repo_review.storage import Results
from repo_review.util import ReviewError


def destination(app, monkeypatch, outcomes):
    app.config.storage.update(kind="git", repository="example/private-results")
    query = Mock(side_effect=outcomes)
    sleep = Mock()
    monkeypatch.setattr("repo_review.storage.github", query)
    monkeypatch.setattr("repo_review.storage.time.sleep", sleep)
    monkeypatch.setattr(
        "repo_review.storage.git", lambda *a, **k: "git@github.com:example/private-results.git"
    )
    return Results(app.config, app.state), query, sleep


def test_transient_visibility_error_is_retried_without_inference(app, monkeypatch):
    before = len(app.state.calls())
    results, query, sleep = destination(
        app, monkeypatch, [ReviewError("gh failed (exit 1)"), {"private": True}]
    )
    results.private()
    assert query.call_count == 2
    query.assert_called_with("example/private-results", timeout=20)
    sleep.assert_called_once_with(1)
    assert len(app.state.calls()) == before


def test_persistent_visibility_failure_is_bounded_and_stays_closed(app, monkeypatch):
    results, query, sleep = destination(app, monkeypatch, [ReviewError("gh failed")] * 3)
    with pytest.raises(ReviewError, match="gh failed"):
        results.private()
    assert query.call_count == 3
    assert [c.args for c in sleep.call_args_list] == [(1,), (2,)]


def test_authoritative_public_destination_is_never_retried_or_accepted(app, monkeypatch):
    results, query, sleep = destination(app, monkeypatch, [{"private": False}])
    with pytest.raises(ReviewError, match="not verified private"):
        results.private()
    assert query.call_count == 1
    sleep.assert_not_called()
