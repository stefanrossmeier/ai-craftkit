import copy
import json

import pytest

from repo_review import contracts, prompts
from repo_review.util import ReviewError


def test_primary_scope_precedes_rules_and_supporting_context(pinned_source, candidate):
    bundle = {
        "category": "reliability",
        "quality_protocol": 2,
        "subject_paths": ["src/storage.py"],
        "excerpts": [
            {
                "path": "src/delivery.py",
                "start_line": 1,
                "end_line": 3,
                "text": pinned_source["files"]["src/delivery.py"]["content"],
                "context_only": True,
            }
        ],
    }
    messages = prompts.discovery(bundle, pinned_source, {}, 1)
    assert messages[0]["content"].startswith('PRIMARY REVIEW SUBJECTS: ["src/storage.py"]')
    assert "candidates: []" in messages[0]["content"]
    assert "src/delivery.py" not in messages[0]["content"]
    # Prompt changes do not admit the context-only claim that failed in production.
    with pytest.raises(ReviewError, match="primary review subject"):
        contracts.grounded_candidates({"candidates": [candidate]}, pinned_source, bundle)


def test_test_gap_exception_is_explicit_only_for_tests_category(pinned_source):
    bundle = {
        "category": "tests",
        "quality_protocol": 2,
        "subject_paths": ["src/app.py"],
        "test_subject_paths": ["tests/test_app.py"],
        "excerpts": [],
    }
    content = prompts.discovery(bundle, pinned_source, {}, 1)[0]["content"]
    assert 'test subjects: ["tests/test_app.py"]' in content


def test_discovery_schema_excludes_context_citations_without_limiting_verifiers(candidate):
    excerpts = [{"path": "src/delivery.py"}, {"path": "src/helper.py"}]
    contract = contracts.discovery_contract(
        1, excerpts=excerpts, citation_paths=["src/delivery.py"]
    )
    output = {"candidates": [copy.deepcopy(candidate)], "coverage_notes": "Reviewed delivery."}
    contracts.parse(json.dumps(output), contract)
    output["candidates"][0]["locations"][0]["path"] = "src/helper.py"
    with pytest.raises(ReviewError, match="enum"):
        contracts.parse(json.dumps(output), contract)
    verifier = contracts.verification_contract(excerpts)
    properties = verifier["properties"]["verdicts"]["items"]["properties"]
    assert properties["counterevidence_locations"]["items"]["properties"]["path"]["enum"] == [
        "src/delivery.py",
        "src/helper.py",
    ]


def test_worker_limits_discovery_citations_to_assigned_subjects(app):
    run = app.submit("sample")
    app.work()
    for job in app.state.jobs(run["id"], "discovery"):
        bundle = job["bundle"]
        allowed = bundle["subject_paths"]
        if job["category"] == "tests":
            allowed = allowed + bundle.get("test_subject_paths", [])
        prop = job["contract"]["properties"]["candidates"]["items"]["properties"]
        assert prop["locations"]["items"]["properties"]["path"]["enum"] == sorted(set(allowed))
