import copy

import pytest

from repo_review.context import SourceIndex
from repo_review.engine import Engine
from repo_review.util import ReviewError, canonical


def test_serialized_overhead_trims_supporting_context_and_keeps_citations(
    app, candidate, pinned_source, monkeypatch
):
    run = app.submit("sample")
    claim = {
        **candidate,
        "id": "C-test",
        "category": "ci_health",
        "evidence": [
            {"kind": "source", **candidate["locations"][0]},
        ],
    }
    primary = SourceIndex(pinned_source).excerpt("src/delivery.py")
    support = {
        **primary,
        "path": "docs/large-policy.json",
        "role": "reference",
        "context_only": True,
        "text": "x" * 55000,
    }
    context = {"inventory": {}, "context_gaps": []}
    monkeypatch.setattr(
        SourceIndex, "for_claims", lambda *args: ([primary, support], copy.deepcopy(context))
    )
    engine = Engine(app.config, app.state, app.results, app.transport)
    captured = {
        "inspected_sha": pinned_source["sha"],
        "collected_at": "",
        "errors": [],
        "truncated": [],
        "evidence": {},
        "observations": [],
    }
    engine.prepare_verifiers(run, [claim], pinned_source, captured)
    jobs = app.state.jobs(run["id"], "verification")
    assert len(jobs) == 2
    for job in jobs:
        assert len(canonical(job["messages"])) <= app.config.limits["input_chars"] - 2500
        assert job["excerpts"] == [primary]
        assert (
            job["review_context"]["context_gaps"][-1]["reason"]
            == "serialized_verification_input_bound"
        )
        assert "docs/large-policy.json" not in canonical(job["contract"])
    engine.prepare_verifiers(run, [claim], pinned_source, captured)
    assert len(app.state.jobs(run["id"])) == 2
    assert app.state.calls(run["id"]) == []


def test_cited_evidence_is_never_trimmed(app, candidate, pinned_source, monkeypatch):
    run = app.submit("sample")
    claim = {
        **candidate,
        "id": "C-test",
        "category": "correctness",
        "evidence": [{"kind": "source", **candidate["locations"][0]}],
    }
    primary = SourceIndex(pinned_source).excerpt("src/delivery.py")
    primary["text"] = "x" * 64000
    monkeypatch.setattr(SourceIndex, "for_claims", lambda *args: ([primary], {"context_gaps": []}))
    with pytest.raises(ReviewError, match="Candidate verification context"):
        Engine(app.config, app.state, app.results, app.transport).prepare_verifiers(
            run, [claim], pinned_source, {}
        )
    assert app.state.jobs(run["id"]) == []


def test_recovery_reuses_discovery_and_preserves_ledger(app, monkeypatch):
    original = Engine.prepare_verifiers

    def fail(*args):
        raise ReviewError("Candidate verification context exceeds input bound")

    monkeypatch.setattr(Engine, "prepare_verifiers", fail)
    run = app.submit("sample")
    app.work()
    before = copy.deepcopy(app.state.calls(run["id"]))
    assert app.state.run(run["id"])["status"] == "failed"
    monkeypatch.setattr(Engine, "prepare_verifiers", original)
    app.request({"operation": "resume", "run_id": run["id"], "start_worker": False})
    app.work()
    recovered = app.state.run(run["id"])
    assert recovered["status"] == "completed"
    after = app.state.calls(run["id"])
    assert after[: len(before)] == before
    assert len(after) == len(before) + 2
    assert recovered["recoveries"][0]["preserved_calls"] == len(before)
    assert recovered["errors"][0]["message"] == "Candidate verification context exceeds input bound"


def test_arbitrary_failed_run_cannot_resume(app):
    run = app.submit("sample")
    run.update(status="failed", errors=[{"kind": "review_error", "message": "unrelated"}])
    app.state.save_run(run)
    with pytest.raises(ReviewError, match="Only paused"):
        app.request({"operation": "resume", "run_id": run["id"], "start_worker": False})
