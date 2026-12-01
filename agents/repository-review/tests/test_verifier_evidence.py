import copy

import pytest

from repo_review import ci, contracts, prompts
from repo_review.util import ReviewError, canonical


def test_verifier_keeps_old_cited_ci_rows_beyond_recent_eight_and_budget():
    captured = {
        "inspected_sha": "a" * 40,
        "collected_at": "",
        "errors": [],
        "truncated": [],
        "evidence": {
            "runs": [{"id": i, "head_sha": "a" * 40, "name": "x" * 300} for i in range(12)]
        },
    }
    before = copy.deepcopy(captured)
    bounded = ci.model_context(captured, 700, required_ids={"run:11"})
    assert "run:11" in ci.references(bounded)
    assert "runs" in bounded["truncated"]
    assert len(bounded["evidence"]["runs"]) < 8
    assert captured == before
    contract = contracts.verification_contract([], bounded, candidate_ids=["C-one"], quality=True)
    allowed = contract["properties"]["verdicts"]["items"]["properties"]["ci_evidence_ids"]["items"][
        "enum"
    ]
    assert "run:11" in allowed


def test_single_claim_schema_rejects_duplicate_and_unrequested_verdicts(
    app, candidate, monkeypatch
):
    # Observe a real prepared/validated fixture result so this stays independent
    # of the schema's internal structure beyond the intended constraints.
    run = app.submit("sample")
    app.work()
    job = app.state.jobs(run["id"], "verification")[0]
    contract = job["contract"]
    verdict = {
        k: v
        for k, v in job["result"]["verdicts"][0].items()
        if k in contract["properties"]["verdicts"]["items"]["properties"]
    }
    contracts.validate({"verdicts": [verdict]}, contract)
    with pytest.raises(ReviewError):
        contracts.validate({"verdicts": [verdict, verdict]}, contract)
    with pytest.raises(ReviewError):
        contracts.validate({"verdicts": [{**verdict, "candidate_id": "C-not-supplied"}]}, contract)
    job["validation_error"] = "Verifier must return one verdict for every supplied candidate"
    repair = prompts.repair(job)
    assert job["candidate_ids"][0] in repair
    assert "EXACTLY ONE" in repair
    assert len(canonical({"role": "user", "content": repair})) < 2500


def test_resume_preserves_paired_prepared_jobs_when_prompt_tooling_changes(app, monkeypatch):
    from repo_review.engine import Engine

    run = app.submit("sample")
    app.work()
    saved = app.state.jobs(run["id"], "verification")
    candidate_ids = saved[0]["candidate_ids"]

    def must_not_rebuild(*args, **kwargs):
        raise AssertionError("Existing verifier jobs must be reused")

    monkeypatch.setattr(contracts, "verification_contract", must_not_rebuild)
    Engine(app.config, app.state, app.results, app.transport).prepare_verifiers(
        run,
        [{"id": candidate_id, "category": "correctness"} for candidate_id in candidate_ids],
        {},
        {},
    )
    assert app.state.jobs(run["id"], "verification") == saved
