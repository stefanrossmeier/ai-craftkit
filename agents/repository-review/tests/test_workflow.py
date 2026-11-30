import copy
import json

import pytest

from repo_review import contracts, prompts
from repo_review.config import CATEGORIES, Config
from repo_review.util import ReviewError, read_json


def test_full_slice_has_separate_verifiers_and_provenance(app):
    submitted = app.request({"operation": "submit", "repository": "sample", "start_worker": False})
    run_id = submitted["run"]["id"]
    result = app.work()["runs"][0]
    assert result["status"] == "completed"
    assert result["call_count"] == 11
    finding = app.state.findings()[0]
    assert finding["github"]["number"] is None
    assert finding["review"]["validation_status"] == "source_supported"
    assert finding["review"]["last_checked_commit"] == "a" * 40
    assert len({v["call_id"] for v in finding["review"]["verification"]}) == 2
    assert {v["role"] for v in finding["review"]["verification"]} == {"verifier_a", "verifier_b"}
    assert "blob/" + "a" * 40 in finding["review"]["evidence"][0]["url"]
    assert finding["review"]["rule_provenance"]["origins"]
    path = app.results.root / "repositories/sample/runs" / run_id
    assert read_json(path / "report.json")["source_sha"] == "a" * 40
    assert set(read_json(path / "report.json")["coverage"]) == set(CATEGORIES)
    assert len(read_json(path / "calls.json")) == len(app.transport.calls)
    assert len(app.state.calls()) == len(app.transport.calls)
    assert app.config.state.joinpath("backups").exists()


def test_repeated_unchanged_sha_still_reviews_without_duplicate_findings(app):
    first = app.submit("sample")
    app.work()
    ident = app.state.findings()[0]["finding_id"]
    app.registry.disposition(ident, "deferred", "Wait until after pilot.")
    second = app.submit("sample")
    app.work()
    assert first["id"] != second["id"]
    assert len(app.transport.calls) == 22
    finding = app.state.findings()[0]
    assert len(app.state.findings()) == 1
    assert finding["finding_id"] == ident
    assert finding["review"]["occurrences"] == 2
    assert finding["review"]["workflow_status"] == "deferred"
    assert app.request({"operation": "pilot"})["completed_nights"] == 1
    assert not app.request({"operation": "pilot"})["observation_gate_met"]


def test_duplicate_roots_across_categories_are_verified_once(app):
    app.transport.duplicate = True
    app.submit("sample")
    app.work()
    assert len(app.state.findings()) == 1
    assert len(app.transport.calls) == 11


def test_disagreement_is_never_confirmed(app):
    app.transport.verdict_b = "UNCERTAIN"
    app.submit("sample")
    app.work()
    assert app.state.findings()[0]["review"]["validation_status"] == "needs_validation"


def test_invalid_json_has_one_bounded_repair_and_no_clean_result(app):
    app.transport.bad_output = True
    app.submit("sample")
    out = app.work()["runs"][0]
    assert out["status"] == "incomplete"
    assert len(app.state.calls()) == 18
    assert len(app.state.findings()) == 0
    assert all(j["status"] == "failed" for j in app.state.jobs(out["id"]))


def test_resume_reuses_completed_jobs_and_counts_failed_attempt(app):
    app.transport.failure_at = 3
    run = app.submit("sample")
    first = app.work()["runs"][0]
    assert first["status"] == "paused_retry"
    completed_ids = {j["id"] for j in app.state.jobs(run["id"]) if j["status"] == "completed"}
    second = app.work()["runs"][0]
    assert second["status"] == "completed"
    assert len(app.state.calls()) == 12
    for job_id in completed_ids:
        assert len([c for c in app.state.calls() if c["job_id"] == job_id]) == 1


def test_failed_push_retries_publication_without_inference(app, monkeypatch):
    app.submit("sample")
    original = app.results.sync
    monkeypatch.setattr(app.results, "sync", lambda: (_ for _ in ()).throw(ReviewError("offline")))
    assert app.work()["runs"][0]["status"] == "storage_sync_failed"
    count = len(app.transport.calls)
    monkeypatch.setattr(app.results, "sync", original)
    assert app.work()["runs"][0]["status"] == "completed"
    assert len(app.transport.calls) == count


def test_queue_is_idempotent_and_active_run_is_not_duplicated(app):
    first = app.submit("sample", trigger_id="nightly:2026-11-30")
    second = app.submit("sample", trigger_id="nightly:2026-11-30")
    third = app.submit("sample", trigger_id="manual:another")
    assert first["id"] == second["id"] == third["id"]


def test_two_claims_cannot_fake_two_votes_or_invent_source(candidate, pinned_source):
    bad = {
        "verdicts": [
            {
                "candidate_id": "x",
                "verdict": "CONFIRM",
                "reason": "a",
                "priority": "P2",
                "locations": candidate["locations"],
            }
        ]
        * 2
    }
    excerpts = [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}]
    with pytest.raises(ReviewError):
        contracts.grounded_verdicts(bad, pinned_source, excerpts, ["x"])
    candidate["locations"][0]["quote"] = "does_not_exist()"
    with pytest.raises(ReviewError):
        contracts.grounded_candidates(
            {"candidates": [candidate]},
            pinned_source,
            {"category": "correctness", "excerpts": excerpts},
        )


def test_verifier_is_blind_to_confidence_other_votes_and_private_history(candidate, pinned_source):
    candidate.update(
        id="x",
        confidence="High",
        priority="P0",
        previous_private_report="NEVER SEND",
        verification=[{"vote": "CONFIRM"}],
    )
    text = json.dumps(prompts.verification([candidate], [], pinned_source, None, "verifier_b"))
    assert "NEVER SEND" not in text
    assert "previous_private_report" not in text
    assert "verification" not in json.loads(json.loads(text)[1]["content"])
    assert "priority" not in json.loads(json.loads(text)[1]["content"])["claims"][0]


def test_disposition_survives_new_observation_and_regression_reopens(app):
    app.submit("sample")
    app.work()
    ident = app.state.findings()[0]["finding_id"]
    app.request(
        {
            "operation": "disposition",
            "finding_id": ident,
            "state": "resolved",
            "reason": "Operator resolved; test recurrence.",
        }
    )
    app.submit("sample")
    app.work()
    found = app.request({"operation": "finding", "finding_id": ident})
    assert found["review"]["workflow_status"] == "open"
    assert found["issue"]["state_reason"] == "reopened"
    assert app.request({"operation": "findings", "query": "retry"})["total"] == 1


def test_registry_restore_from_files_retains_identity(app, config_data, tmp_path):
    app.submit("sample")
    app.work()
    ident = app.state.findings()[0]["finding_id"]
    data = copy.deepcopy(config_data)
    data["state_dir"] = str(tmp_path / "restored")
    from repo_review.application import Application

    restored = Application(Config(data), transport=app.transport)
    restored.results.prepare()
    assert restored.state.findings()[0]["finding_id"] == ident
    contracts.validate(restored.state.findings()[0], contracts.schema("finding"))


def test_recheck_does_not_upload_private_report(app):
    app.submit("sample")
    app.work()
    found = app.state.findings()[0]
    with app.state.transaction() as db:
        found["issue"]["body"] = "PRIVATE_FINDING_DO_NOT_UPLOAD"
        db.execute(
            "UPDATE findings SET document=? WHERE id=?", (json.dumps(found), found["finding_id"])
        )
    app.request({"operation": "recheck", "finding_id": found["finding_id"], "start_worker": False})
    app.work()
    assert all(
        "PRIVATE_FINDING_DO_NOT_UPLOAD" not in json.dumps(c["messages"])
        for c in app.transport.calls
    )


def test_config_change_cannot_mutate_inflight_request_identity(app):
    run = app.submit("sample")
    app.config.fingerprint = "changed"
    with pytest.raises(ReviewError):
        app.work()
    assert app.state.calls() == []
    assert app.state.run(run["id"])["status"] == "queued"


def test_smoke_is_counted_and_does_not_count_as_pilot_night(app):
    app.submit("sample", mode="smoke")
    assert app.work()["runs"][0]["status"] == "completed"
    assert len(app.state.calls()) == 3
    assert app.request({"operation": "pilot"})["completed_nights"] == 0


def test_disabled_repositories_and_unknown_operations_do_not_dispatch(app):
    for request in [
        {"operation": "submit", "repository": "unconfigured"},
        {"operation": "shell", "command": "touch bad"},
        {"operation": "submit", "repository": "sample", "model": "paid/model"},
    ]:
        with pytest.raises(ReviewError):
            app.request(request)
    assert app.transport.calls == []


def test_submit_wakes_service_without_waiting_for_review(app, monkeypatch):
    app.config.data["worker_service"] = "repo-review-worker.service"
    commands = []
    monkeypatch.setattr(
        "repo_review.application.command", lambda args, **kwargs: commands.append(args)
    )
    app.request({"operation": "submit", "repository": "sample"})
    assert commands == [
        ["systemctl", "--user", "start", "--no-block", "repo-review-worker.service"]
    ]


def test_cancel_preserves_calls_and_permits_new_configuration_slice(app):
    run = app.submit("sample")
    out = app.request(
        {"operation": "cancel", "run_id": run["id"], "reason": "Change model config."}
    )
    assert out["run"]["status"] == "cancelled"
    assert app.submit("sample")["id"] != run["id"]
    assert app.state.calls() == []


def test_registry_requires_distinct_recorded_verifier_invocations(app):
    run = app.submit("sample")
    app.work()
    finding = app.state.findings()[0]
    candidate = next(
        j["result"]["candidates"][0]
        for j in app.state.jobs(run["id"])
        if j.get("result", {}).get("candidates")
    )
    votes = copy.deepcopy(finding["review"]["verification"])
    votes[1]["call_id"] = votes[0]["call_id"]
    with pytest.raises(ReviewError):
        app.registry.observe(candidate, app.state.run(run["id"]), votes, {})


def test_restart_finishes_terminal_export_without_repeating_inference(app):
    run = app.submit("sample")
    app.work()
    completed = app.state.run(run["id"])
    completed["storage_status"] = "exported"
    app.state.save_run(completed)
    calls = len(app.state.calls())
    result = app.work()["runs"][0]
    assert result["status"] == "completed" and result["storage_status"] == "persisted"
    assert len(app.state.calls()) == calls


def test_source_review_does_not_convert_unsupported_p0_to_p1(app):
    run = app.submit("sample")
    app.work()
    finding = app.state.findings()[0]
    candidate = next(
        j["result"]["candidates"][0]
        for j in app.state.jobs(run["id"])
        if j.get("result", {}).get("candidates")
    )
    candidate["id"] = "severity-case"
    votes = copy.deepcopy(finding["review"]["verification"])
    for vote in votes:
        vote["priority"] = "P0"
    app.registry.observe(candidate, app.state.run(run["id"]), votes, {})
    assert app.state.findings()[0]["review"]["priority"] is None
