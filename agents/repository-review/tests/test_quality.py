import copy
import hashlib

import pytest

from repo_review import contracts, source
from repo_review.config import DEFAULT_LIMITS
from repo_review.context import SourceIndex
from repo_review.util import ReviewError, digest


def snapshot(contents):
    files = {}
    for path, content in contents.items():
        data = content.encode()
        files[path] = {
            "content": content,
            "content_sha256": digest(data),
            "blob_sha": hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest(),
        }
    manifest = {path: {"blob_sha": row["blob_sha"]} for path, row in files.items()}
    return {
        "repository": "example/product",
        "sha": "b" * 40,
        "collected_at": "2026-11-30T00:00:00+00:00",
        "manifest": manifest,
        "manifest_digest": digest(manifest),
        "files": files,
        "omitted": [],
    }


def test_categories_prioritize_product_and_relevant_ci_over_copied_tooling():
    snap = snapshot(
        {
            ".specify/scripts/bash/common.sh": "echo scaffold\n",
            ".github/workflows/conrad-governance.yml": "name: copied governance\n",
            ".github/workflows/ci.yml": "run: scripts/check.sh\n",
            "scripts/check.sh": "pytest\n",
            "pyproject.toml": '[project]\nname="product"\n',
            "src/product/processing.py": "def process(x):\n    return x\n",
            "src/product/llm.py": "def rank(items):\n    return items\n",
            "tests/test_processing.py": "from product.processing import process\n",
        }
    )
    bundles = source.build_bundles(snap, {**DEFAULT_LIMITS, "bundles_per_category": 1})
    assert len(bundles) == 9
    for bundle in bundles:
        assert not any(
            p.startswith((".specify/", ".github/conrad/")) or "conrad-governance" in p
            for p in bundle["subject_paths"]
        )
    llm = next(b for b in bundles if b["category"] == "llm_integration")
    assert llm["subject_paths"] == ["src/product/llm.py"]
    ci = next(b for b in bundles if b["category"] == "ci_health")
    assert ".github/workflows/ci.yml" in ci["subject_paths"]
    tests = next(b for b in bundles if b["category"] == "tests")
    assert any(
        e["path"] == "tests/test_processing.py" and e["role"] == "test" for e in tests["excerpts"]
    )


def test_static_context_follows_callers_to_retrieval_guard_and_reexported_contract():
    snap = snapshot(
        {
            "src/product/processing.py": (
                "from product.contracts import Quote\n"
                "def process(q: Quote):\n    return q.previous\n"
            ),
            "src/product/contracts/__init__.py": "from .models import Quote\n",
            "src/product/contracts/models.py": "class Quote:\n    previous: float | None\n",
            "src/product/retrieval.py": (
                "def fetch(q):\n    if q.previous is None:\n"
                '        q.error = "no previous"\n    return q\n'
            ),
            "src/product/pipeline.py": (
                "from product.processing import process\n"
                "from product.retrieval import fetch\ndef run(q):\n    return process(fetch(q))\n"
            ),
            "tests/test_processing.py": (
                "from product.processing import process\ndef test_missing():\n    assert True\n"
            ),
        }
    )
    idx = SourceIndex(snap)
    excerpts, gaps = idx.expand(idx.units("src/product/processing.py"), 32000)
    found = {e["path"]: e for e in excerpts}
    assert not gaps
    assert "src/product/retrieval.py" in found
    assert "no previous" in found["src/product/retrieval.py"]["text"]
    assert "src/product/contracts/models.py" in found
    assert "tests/test_processing.py" in found
    assert all(e["file_complete"] for e in excerpts)


def test_verification_keeps_full_enclosing_function_beyond_old_line_window():
    content = "def validate(value):\n" + "".join(f"    # context {n}\n" for n in range(800))
    content += '    if value < 0:\n        raise ValueError("negative")\n    return value\n'
    snap = snapshot({"src/product/large.py": content})
    excerpts, context = SourceIndex(snap).for_claims(
        [
            {
                "evidence": [
                    {
                        "kind": "source",
                        "path": "src/product/large.py",
                        "start_line": 803,
                        "end_line": 804,
                    }
                ]
            }
        ],
        32000,
    )
    assert any("def validate" in e["text"] and "raise ValueError" in e["text"] for e in excerpts)
    assert context["inventory"]["path_list_complete"]


def test_inventory_distinguishes_omitted_lockfile_from_absent_file(pinned_source):
    snap = copy.deepcopy(pinned_source)
    snap["manifest"]["uv.lock"] = {"blob_sha": "c" * 40}
    snap["omitted"].append({"path": "uv.lock", "reason": "sensitive_or_generated_filename"})
    inventory = SourceIndex(snap).inventory({"src/delivery.py"})
    assert "uv.lock" in inventory["listed_paths"]
    assert inventory["content_omissions"][0]["path"] == "uv.lock"


def test_discovery_cannot_promote_support_only_policy_to_runtime_vulnerability(
    candidate, pinned_source
):
    snap = copy.deepcopy(pinned_source)
    snap["files"]["docs/policy.md"] = {**snap["files"]["src/delivery.py"]}
    candidate["locations"][0]["path"] = "docs/policy.md"
    bundle = {
        "category": "security",
        "quality_protocol": 2,
        "subject_paths": ["src/delivery.py"],
        "excerpts": [{"path": p, "start_line": 1, "end_line": 3} for p in snap["files"]],
    }
    with pytest.raises(ReviewError, match="primary review subject"):
        contracts.grounded_candidates({"candidates": [candidate]}, snap, bundle)


def verdict(candidate):
    return {
        "candidate_id": "claim",
        "verdict": "CONFIRM",
        "priority": "P2",
        "reason": "Claim reasoning",
        "locations": candidate["locations"],
        "ci_evidence_ids": [],
        "requirement_basis": "observable_behavior",
        "reachability": "ordinary_runtime",
        "claim_scope": "present_behavior",
        "assumptions": [],
        "requirement_locations": [],
        "counterevidence_locations": candidate["locations"],
    }


@pytest.mark.parametrize(
    "change,kind",
    [
        ({"assumptions": ["Assumes callers do not validate"]}, "defect"),
        ({"requirement_basis": "unsupported"}, "defect"),
        ({"requirement_basis": "maintenance_risk"}, "defect"),
        ({"requirement_basis": "explicit_contract"}, "defect"),
        ({"requirement_basis": "ci_state"}, "defect"),
        ({"counterevidence_locations": []}, "defect"),
        ({"reachability": "not_established"}, "defect"),
        ({"reachability": "trusted_operator_only"}, "security_vulnerability"),
        ({"claim_scope": "absence_of_control"}, "defect"),
    ],
)
def test_quality_gate_prevents_consensus_based_on_unproven_premises(
    candidate, pinned_source, change, kind
):
    vote = {**verdict(candidate), **change}
    excerpts = [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}]
    data = contracts.grounded_verdicts(
        {"verdicts": [vote]},
        pinned_source,
        excerpts,
        ["claim"],
        quality={"context_gaps": [], "inventory": {"path_list_complete": False}},
        kinds={"claim": kind},
    )
    result = data["verdicts"][0]
    assert result["verdict"] == "UNCERTAIN" and result["priority"] is None
    assert result["original_verdict"] == "CONFIRM" and result["quality_gate"]["failures"]


def test_quality_gate_can_support_a_concrete_fully_cited_behavior(candidate, pinned_source):
    data = contracts.grounded_verdicts(
        {"verdicts": [verdict(candidate)]},
        pinned_source,
        [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
        ["claim"],
        quality={"inventory": {"path_list_complete": True}},
        kinds={"claim": "defect"},
    )
    assert data["verdicts"][0]["verdict"] == "CONFIRM"
    assert data["verdicts"][0]["quality_gate"]["passed"]
    assert data["verdicts"][0]["counterevidence"][0]["quote"] == "    send()"


def test_overviews_contain_findings_votes_evidence_budget_and_working_latest_links(app):
    run = app.submit("sample")
    app.work()
    folder = app.results.root / "repositories/sample"
    body = (folder / "runs" / run["id"] / "overview.md").read_text()
    latest = (folder / "overview.md").read_text()
    assert "1 provisionally supported" in body and "Retry resends a delivered message" in body
    assert "Suggested action: Check the marker first." in body
    assert "verifier_a: CONFIRM" in body and "Guard/caller/test inspected:" in body
    assert "11 attempted model calls" in body and "0 retries/repairs" in body
    assert "blob/" + "a" * 40 in body and "../../findings/" in body
    assert "](findings/" in latest and "](runs/" + run["id"] + "/calls.json)" in latest
    assert "repositories/sample/overview.md" in (app.results.root / "index.md").read_text()
    assert (folder / "runs" / run["id"] / "overview.md").stat().st_mode & 0o077 == 0
    count = len(app.state.calls())
    app.results.export(app.state.run(run["id"]))
    assert len(app.state.calls()) == count


def test_overview_does_not_rank_legacy_model_consensus(app):
    from repo_review.overview import render

    run = app.submit("sample")
    app.work()
    with app.state.connection() as db:
        event = app.state.decode(db.execute("select document from events").fetchone())
    for vote in event["verification"]:
        vote.pop("quality_gate", None)
    body = render(
        app.state.run(run["id"]), [event], app.state.calls(run["id"]), [], app.state.accounting()
    )
    assert "0 provisionally supported" in body
    assert "Unresolved or legacy candidates" in body
    assert "retained as legacy/unresolved" in body


def test_gateway_counterevidence_prioritizes_product_callers_over_large_dev_scripts():
    snap = snapshot(
        {
            "src/product/gateway.py": "def request(messages):\n    return messages\n",
            "scripts/aaa_eval.py": "from product.gateway import request\n"
            + "# evaluation\n" * 1800,
            "src/product/llm.py": (
                "from product.gateway import request\ndef rank(x):\n    return request(x)\n"
            ),
            "src/product/experiments/aaa_probe.py": "from product.gateway import request\n"
            + "# probe\n" * 1800,
        }
    )
    excerpts, _ = SourceIndex(snap).expand(SourceIndex(snap).units("src/product/gateway.py"), 6000)
    assert any(e["path"] == "src/product/llm.py" for e in excerpts)
    paths = [e["path"] for e in excerpts]
    for position, path in enumerate(paths):
        if path.startswith("scripts/"):
            assert paths.index("src/product/llm.py") < position


def test_overview_status_returns_a_direct_reference_after_publication(app):
    run = app.submit("sample")
    assert "overview" not in app.summary(run)
    app.work()
    response = app.request({"operation": "status", "run_id": run["id"]})
    assert response["runs"][0]["overview"]["path"].endswith("/runs/" + run["id"] + "/overview.md")


def test_cancelled_queue_entry_gets_an_overview_without_any_model_calls(app):
    run = app.submit("sample")
    app.request({"operation": "cancel", "run_id": run["id"], "reason": "Cancel queued acceptance"})
    result = app.work()["runs"][0]
    assert result["status"] == "cancelled"
    assert app.state.calls() == []
    body = (app.results.root / "repositories/sample/runs" / run["id"] / "overview.md").read_text()
    assert "cancelled" in body and "0 attempted model calls" in body
    assert "0 provisionally supported" in body


def test_verifier_reasoning_is_capability_gated_bounded_and_not_a_second_request(
    config_data, monkeypatch
):
    from repo_review.config import Config
    from repo_review.transport import OpenRouter

    transport = OpenRouter(Config(config_data))
    model = config_data["models"]["verifier_b"]
    transport.catalog = {
        model: {"supported_parameters": ["reasoning"], "reasoning": {"supports_max_tokens": True}}
    }
    bodies = []

    def request(path, body, **kwargs):
        bodies.append(body)
        return {
            "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
            "usage": {"cost": 0},
            "id": "request",
            "model": model,
        }

    monkeypatch.setattr(transport, "_request", request)
    result = transport.complete(model, [], {"properties": {"verdicts": {}}})
    assert result["inference_parameters"]["reasoning"]["max_tokens"] == 1500
    assert "messages" not in result["inference_parameters"]
    assert "Authorization" not in result["inference_parameters"]
    assert len(bodies) == 1
    assert bodies[0]["reasoning"] == {"enabled": True, "max_tokens": 1500, "exclude": True}
    transport.complete(model, [], {"properties": {"candidates": {}}})
    assert bodies[-1]["reasoning"] == {"enabled": True, "max_tokens": 1500, "exclude": True}
    assert len(bodies) == 2
    transport.complete(model, [], {"properties": {"ok": {}}}, smoke=True)
    assert bodies[-1]["reasoning"] == {"enabled": False}
    transport.catalog[model]["reasoning"] = {}
    transport.complete(model, [], {"properties": {"verdicts": {}}})
    assert bodies[-1]["reasoning"] == {"enabled": False}


def test_verifier_reasoning_can_be_disabled_without_changing_the_model(config_data):
    from repo_review.config import Config

    config_data["limits"]["verifier_reasoning_tokens"] = 0
    config_data["limits"]["discovery_reasoning_tokens"] = 0
    assert Config(config_data).limits["verifier_reasoning_tokens"] == 0
    assert Config(config_data).limits["discovery_reasoning_tokens"] == 0


def test_direct_tests_and_contracts_precede_broad_filename_matches():
    snap = snapshot(
        {
            "src/product/pipeline.py": (
                "from product.contracts import Quote\ndef run(q):\n    return q\n"
            ),
            "src/product/contracts.py": "class Quote:\n    value: int\n",
            "tests/aaa_pipeline_display.py": "# broad filename match\n" * 300,
            "tests/zzz_actual.py": (
                "from product.pipeline import run\ndef test_run():\n    assert run(1)==1\n"
            ),
        }
    )
    idx = SourceIndex(snap)
    bundle = next(
        b
        for b in source.build_bundles(
            snap, {**DEFAULT_LIMITS, "bundles_per_category": 1}, index=idx
        )
        if b["category"] == "tests"
    )
    paths = [e["path"] for e in bundle["excerpts"]]
    assert paths.index("tests/zzz_actual.py") < paths.index("tests/aaa_pipeline_display.py")
    assert paths.index("src/product/contracts.py") < paths.index("tests/aaa_pipeline_display.py")
    assert bundle["test_subject_paths"] == ["tests/zzz_actual.py"]


def test_tests_category_can_anchor_a_gap_in_a_direct_test_only(candidate, pinned_source):
    snap = copy.deepcopy(pinned_source)
    for name in ("tests/test_direct.py", "tests/test_unrelated.py"):
        snap["files"][name] = copy.deepcopy(snap["files"]["src/delivery.py"])
    bundle = {
        "quality_protocol": 2,
        "category": "tests",
        "subject_paths": ["src/delivery.py"],
        "test_subject_paths": ["tests/test_direct.py"],
        "excerpts": [{"path": p, "start_line": 1, "end_line": 3} for p in snap["files"]],
    }
    c = copy.deepcopy(candidate)
    c["kind"] = "test_gap"
    c["locations"][0]["path"] = "tests/test_direct.py"
    contracts.grounded_candidates({"candidates": [c]}, snap, bundle)
    c["locations"][0]["path"] = "tests/test_unrelated.py"
    with pytest.raises(ReviewError, match="primary review subject"):
        contracts.grounded_candidates({"candidates": [c]}, snap, bundle)
    c["locations"][0]["path"] = "tests/test_direct.py"
    c["kind"] = "defect"
    with pytest.raises(ReviewError, match="primary review subject"):
        contracts.grounded_candidates({"candidates": [c]}, snap, bundle)


@pytest.mark.parametrize("complete", [True, False])
def test_local_absence_uses_complete_enclosing_scope_not_unrelated_inventory(
    candidate, pinned_source, complete
):
    v = {
        **verdict(candidate),
        "claim_scope": "absence_of_control",
        "absence_scope": "local_source",
        "absence_scope_locations": candidate["locations"],
    }
    ex = [{"path": "src/delivery.py", "start_line": 1 if complete else 2, "end_line": 3}]
    contracts.grounded_verdicts(
        {"verdicts": [v]},
        pinned_source,
        ex,
        ["claim"],
        quality={
            "inventory": {"path_list_complete": False},
            "context_gaps": [{"path": "docs/unrelated.md"}],
        },
        kinds={"claim": "defect"},
    )
    assert v["verdict"] == ("CONFIRM" if complete else "UNCERTAIN")


def test_local_scope_does_not_establish_missing_repository_tests(candidate, pinned_source):
    v = {
        **verdict(candidate),
        "claim_scope": "missing_test_or_policy",
        "absence_scope": "local_source",
        "absence_scope_locations": candidate["locations"],
    }
    contracts.grounded_verdicts(
        {"verdicts": [v]},
        pinned_source,
        [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
        ["claim"],
        quality={"inventory": {"path_list_complete": False}},
        kinds={"claim": "test_gap"},
    )
    assert v["verdict"] == "UNCERTAIN"


def test_rejection_with_an_unproven_premise_is_not_decisive(candidate, pinned_source):
    v = {
        **verdict(candidate),
        "verdict": "REJECT",
        "assumptions": ["HTTP timeout is total elapsed time"],
    }
    contracts.grounded_verdicts(
        {"verdicts": [v]},
        pinned_source,
        [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
        ["claim"],
        quality={"inventory": {"path_list_complete": True}},
        kinds={"claim": "defect"},
    )
    assert v["verdict"] == "UNCERTAIN" and v["original_verdict"] == "REJECT"


def test_missing_decisive_citations_can_be_repaired_instead_of_silent_downgrade(
    candidate, pinned_source
):
    v = {**verdict(candidate), "counterevidence_locations": []}
    with pytest.raises(ReviewError, match="decisive verdict requires cited"):
        contracts.grounded_verdicts(
            {"verdicts": [v]},
            pinned_source,
            [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
            ["claim"],
            quality={"contract_revision": 3},
            kinds={"claim": "debt"},
        )


def test_httpx_fact_context_is_supplied_to_both_reviews_and_attributed(pinned_source):
    import json

    from repo_review import prompts

    snap = snapshot({"src/product/net.py": "import httpx\nhttpx.Client(timeout=25)\n"})
    b = next(
        b for b in source.build_bundles(snap, DEFAULT_LIMITS) if b["category"] == "reliability"
    )
    finder = json.loads(prompts.discovery(b, snap, None, 1)[1]["content"])
    verifier = json.loads(
        prompts.verification([], b["excerpts"], snap, None, "verifier_b")[1]["content"]
    )
    assert finder["library_context"] == verifier["library_context"]
    facts = finder["library_context"][0]
    assert facts["source_url"] == "https://www.python-httpx.org/advanced/timeouts/"
    assert any("not a total elapsed-time deadline" in f for f in facts["facts"])


def test_scoped_repair_can_complete_with_zero_findings_without_weakening_admission(app):
    import json

    original = app.transport.complete

    def complete(model, messages, contract, **kwargs):
        result = original(model, messages, contract, **kwargs)
        if "candidates" in contract["properties"]:
            context = json.loads(messages[1]["content"])
            if context["bundle"]["category"] == "tests":
                if len(messages) == 3:
                    c = copy.deepcopy(app.transport.candidate)
                    c["locations"][0]["path"] = "tests/not_supplied.py"
                    result["text"] = json.dumps(
                        {"candidates": [c], "coverage_notes": "Unvalidated output"}
                    )
                else:
                    assert "candidates: []" in messages[-1]["content"]
                    assert "src/delivery.py" in messages[-1]["content"]
                    result["text"] = json.dumps(
                        {"candidates": [], "coverage_notes": "No supported in-scope gap"}
                    )
        return result

    app.transport.complete = complete
    run = app.submit("sample")
    result = app.work()["runs"][0]
    assert result["status"] == "completed"
    job = next(j for j in app.state.jobs(run["id"]) if j["category"] == "tests")
    assert job["attempts"] == 2 and job["status"] == "completed"
    assert len(app.state.calls(run["id"])) == 12


def test_schema_error_guides_repair_without_echoing_model_values():
    c = {"type": "object", "properties": {"state": {"enum": ["ok"]}}}
    with pytest.raises(ReviewError) as exc:
        contracts.validate({"state": "private-untrusted-value"}, c)
    assert "/state (enum)" in str(exc.value)
    assert "private-untrusted-value" not in str(exc.value)


def test_http_deadline_bounds_the_whole_response_and_retains_ambiguity(config_data, monkeypatch):
    import signal
    import time

    from repo_review.config import Config
    from repo_review.transport import OpenRouter, ProviderFailure

    transport = OpenRouter(Config(config_data))
    monkeypatch.setattr("repo_review.transport.credential", lambda _: "fixture-only")
    posts = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            for _ in range(20):
                time.sleep(0.01)  # repeated progress must not replenish the overall deadline
            return b"{}"

    class Opener:
        def open(self, request, **kwargs):
            posts.append(request)
            return Response()

    transport.opener = Opener()
    previous = signal.getsignal(signal.SIGALRM)
    with pytest.raises(ProviderFailure) as exc:
        transport._request("/chat/completions", {"model": "fixture"}, timeout=0.03)
    assert exc.value.ambiguous and len(posts) == 1
    assert signal.getitimer(signal.ITIMER_REAL)[0] == 0
    assert signal.getsignal(signal.SIGALRM) == previous
