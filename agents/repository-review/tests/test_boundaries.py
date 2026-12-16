import copy
import json
from pathlib import Path

import pytest

from repo_review import ci, contracts, source
from repo_review.config import DEFAULT_LIMITS, Config
from repo_review.registry import match
from repo_review.transport import NoRedirect, OpenRouter, credential
from repo_review.util import ReviewError, command, git


def test_publication_refuses_public_result_repository(app, monkeypatch):
    app.config.storage.update(kind="git", repository="example/results")
    monkeypatch.setattr("repo_review.storage.github", lambda *_, **kw: {"private": False})
    with pytest.raises(ReviewError):
        app.results.private()
    assert app.state.calls() == []


def test_git_reads_do_not_execute_source_or_follow_symlink(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    (repo / "evil.py").write_text('from pathlib import Path\nPath("EXECUTED").touch()\n')
    (repo / "public.py").write_text("x = 1\n")
    (repo / ".env").write_text("secret=yes\n")
    (repo / "link.py").symlink_to("/etc/passwd")
    (repo / "credentials.json").write_text("never send\n")
    git(repo, "add", ".")
    git(
        repo,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-m",
        "fixture",
    )
    sha = git(repo, "rev-parse", "HEAD")
    snap = source.snapshot_local(repo, sha, "example/sample", DEFAULT_LIMITS)
    assert "evil.py" in snap["files"]
    assert not (repo / "EXECUTED").exists()
    assert {".env", "link.py", "credentials.json"} <= {o["path"] for o in snap["omitted"]}
    assert not git(repo, "status", "--porcelain")


def test_exact_source_location_and_excerpt_scope_are_enforced(candidate, pinned_source):
    candidate["locations"][0]["end_line"] = 99
    with pytest.raises(ReviewError):
        contracts.grounded_candidates(
            {"candidates": [candidate]},
            pinned_source,
            {
                "category": "correctness",
                "excerpts": [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
            },
        )


def test_ci_missing_permissions_are_missing_evidence_not_green(monkeypatch):
    monkeypatch.setattr(ci, "github", lambda *_: (_ for _ in ()).throw(ReviewError("unavailable")))
    result = ci.collect("example/sample", "a" * 40, DEFAULT_LIMITS)
    assert {e["kind"] for e in result["errors"]} == {
        "runs",
        "checks",
        "statuses",
        "rules",
        "workflows",
    }
    assert all(value == [] for value in result["evidence"].values())


def test_ci_run_refs_cannot_invent_provenance(candidate, pinned_source):
    candidate["ci_evidence_ids"] = ["run:42"]
    bundle = {
        "category": "ci_health",
        "excerpts": [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
    }
    with pytest.raises(ReviewError):
        contracts.grounded_candidates({"candidates": [candidate]}, pinned_source, bundle)
    data = {
        "collected_at": "2026-11-30T00:00:00+00:00",
        "digest": "d" * 64,
        "evidence": {
            "runs": [
                {
                    "id": 42,
                    "head_sha": "b" * 40,
                    "run_attempt": 2,
                    "status": "completed",
                    "conclusion": "failure",
                    "event": "push",
                    "html_url": "https://github.com/example/sample/actions/runs/42",
                }
            ]
        },
    }
    result = contracts.grounded_candidates({"candidates": [candidate]}, pinned_source, bundle, data)
    observed = result["candidates"][0]["evidence"][-1]
    assert observed["head_sha"] == "b" * 40
    assert observed["inspected_sha"] == "a" * 40
    assert observed["run_attempt"] == 2


def test_provider_catalog_must_verify_zero_pricing(config_data, monkeypatch):
    transport = OpenRouter(Config(config_data))

    def catalog(*_):
        return {
            "data": [
                {"id": m, "pricing": {"prompt": "0.01", "completion": "0"}}
                for m in set(config_data["models"].values())
            ]
        }

    monkeypatch.setattr(transport, "_request", catalog)
    with pytest.raises(ReviewError):
        transport.preflight()


def test_transport_has_no_redirect_or_paid_fallback_and_handles_capabilities(
    config_data, monkeypatch
):
    transport = OpenRouter(Config(config_data))
    model = config_data["models"]["verifier_b"]
    transport.catalog = {model: {"supported_parameters": ["reasoning", "max_tokens"]}}
    captured = []

    def request(path, body, **kwargs):
        captured.append((path, body))
        return {
            "choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}],
            "id": "receipt",
            "model": model,
            "usage": {},
        }

    monkeypatch.setattr(transport, "_request", request)
    transport.complete(model, [{"role": "user", "content": "hi"}], {"type": "object"})
    body = captured[0][1]
    assert "response_format" not in body
    assert body["provider"]["allow_fallbacks"] is False
    assert "models" not in body and "tools" not in body
    assert NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.example") is None


def test_credential_reference_does_not_execute_shell(tmp_path):
    path = tmp_path / "env"
    path.write_text("OPENROUTER_API_KEY=sk-or-valid-reference\nOTHER=$(touch BAD)\n")
    assert credential({"kind": "env_file", "path": str(path)}) == "sk-or-valid-reference"
    assert not Path("BAD").exists()


def test_unrelated_same_symbol_does_not_merge(candidate, pinned_source):
    bundle = {
        "category": "correctness",
        "excerpts": [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
    }
    c = contracts.grounded_candidates(
        {"candidates": [copy.deepcopy(candidate)]}, pinned_source, bundle
    )["candidates"][0]
    previous = {"finding_id": "old", "review": copy.deepcopy(c)}
    previous["review"]["evidence"][0].update(path="unrelated/module.py", blob_sha="f" * 40)
    assert match(c, [previous])[0] is None


def test_line_move_and_rewording_match_root(candidate, pinned_source):
    bundle = {
        "category": "correctness",
        "excerpts": [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
    }
    c = contracts.grounded_candidates(
        {"candidates": [copy.deepcopy(candidate)]}, pinned_source, bundle
    )["candidates"][0]
    previous = {"finding_id": "old", "review": copy.deepcopy(c)}
    previous["review"]["evidence"][0]["start_line"] = 99
    c["root_cause"] = "duplicated delivery after acknowledgement retries"
    c["title"] = "A differently worded title"
    assert match(c, [previous])[0] == "old"


def test_ci_facts_keep_current_history_and_stale_states_distinct():
    evidence = {
        "runs": [
            {
                "id": 1,
                "name": "old",
                "head_sha": "b" * 40,
                "conclusion": "success",
                "status": "completed",
            },
            {
                "id": 2,
                "name": "current",
                "head_sha": "a" * 40,
                "conclusion": "failure",
                "status": "completed",
            },
            {
                "id": 3,
                "name": "waiting",
                "head_sha": "a" * 40,
                "conclusion": None,
                "status": "queued",
                "created_at": "2026-11-29T00:00:00Z",
            },
        ],
        "checks": [],
        "statuses": [],
        "workflows": [],
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {"required_status_checks": [{"context": "required"}]},
            }
        ],
    }
    data = {
        "inspected_sha": "a" * 40,
        "collected_at": "2026-11-30T00:00:00+00:00",
        "errors": [],
        "truncated": [],
        "evidence": evidence,
    }
    observed = ci.assess(data, DEFAULT_LIMITS)
    failures = [o for o in observed if o["kind"] == "failed_check"]
    assert [o["id"] for o in failures] == [2] and failures[0]["current_sha"]
    assert [o["id"] for o in observed if o["kind"] == "stale_unfinished_check"] == [3]
    assert any(o["kind"] == "required_check_not_observed" for o in observed)
    data["truncated"] = ["checks"]
    assert not any(
        o["kind"] == "required_check_not_observed" for o in ci.assess(data, DEFAULT_LIMITS)
    )


def test_pinned_artifact_tampering_is_detected_before_resume(app):
    app.transport.failure_at = 1
    run = app.submit("sample")
    app.work()
    path = app.results.root / "repositories/sample/runs" / run["id"] / "evidence/source.json"
    data = json.loads(path.read_text())
    data["files"]["src/delivery.py"]["content"] = "tampered\n"
    path.write_text(json.dumps(data))
    out = app.work()["runs"][0]
    assert out["status"] == "failed"
    assert len(app.transport.calls) == 1


def test_source_number_prefix_preserves_offsets_without_becoming_quote():
    from repo_review.prompts import numbered

    rows = numbered(
        [{"path": "x.py", "start_line": 181, "end_line": 182, "text": "guard()\nsend()"}]
    )
    assert rows[0]["text"] == "181 | guard()\n182 | send()"


def test_evidence_is_extracted_from_git_text_not_model_requoting(candidate, pinned_source):
    c = copy.deepcopy(candidate)
    c["locations"][0].pop("quote", None)
    c["locations"][0]["symbol"] = "delivery.deliver"
    output = contracts.grounded_candidates(
        {"candidates": [c]},
        pinned_source,
        {
            "category": "correctness",
            "excerpts": [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
        },
    )
    e = output["candidates"][0]["evidence"][0]
    assert e["quote"] == "    send()"
    assert e["symbol_match"] == "terminal_only"
    assert e["content_sha256"] == pinned_source["files"]["src/delivery.py"]["content_sha256"]


def test_conflicting_result_push_preserves_remote_and_conflict(app, tmp_path, monkeypatch):
    remote = tmp_path / "remote.git"
    remote.mkdir()
    git(remote, "init", "--bare", "-b", "main")
    a = tmp_path / "a"
    b = tmp_path / "b"
    command(["git", "clone", str(remote), str(a)])
    for p in [a]:
        git(p, "config", "user.name", "Fixture")
        git(p, "config", "user.email", "fixture@example.invalid")
    (a / "reviews").mkdir()
    (a / "reviews/record.txt").write_text("base\n")
    git(a, "add", ".")
    git(a, "commit", "-m", "base")
    git(a, "push", "origin", "main")
    command(["git", "clone", str(remote), str(b)])
    git(b, "config", "user.name", "Fixture")
    git(b, "config", "user.email", "fixture@example.invalid")
    (b / "reviews/record.txt").write_text("remote change\n")
    git(b, "add", ".")
    git(b, "commit", "-m", "remote")
    git(b, "push", "origin", "main")
    remote_head = git(remote, "rev-parse", "HEAD")
    (a / "reviews/record.txt").write_text("owned change\n")
    app.config.storage.update(
        kind="git",
        repository="example/results",
        branch="main",
        author_name="Fixture",
        author_email="fixture@example.invalid",
    )
    app.results.path = a
    app.results.root = a / "reviews"
    monkeypatch.setattr(app.results, "private", lambda: None)
    with pytest.raises(ReviewError):
        app.results.sync()
    assert git(remote, "rev-parse", "HEAD") == remote_head
    assert (a / ".git/rebase-merge").exists()
    assert app.state.calls() == []


def test_typed_ci_refs_preserve_kind_and_do_not_mutate_capture(candidate, pinned_source):
    from repo_review.util import digest

    data = {
        "inspected_sha": pinned_source["sha"],
        "collected_at": pinned_source["collected_at"],
        "errors": [],
        "truncated": [],
        "evidence": {
            "runs": [{"id": 42}],
            "jobs": [{"id": 43, "run_id": 42}],
            "checks": [{"id": 44}],
        },
    }
    data["digest"] = digest(data)
    original = copy.deepcopy(data)
    context = ci.model_context(data)
    assert data == original
    ci.verify_capture(data)
    candidate["ci_evidence_ids"] = ["job:43", "check:44"]
    bundle = {
        "category": "ci_health",
        "excerpts": [{"path": "src/delivery.py", "start_line": 1, "end_line": 3}],
    }
    grounded = contracts.grounded_candidates(
        {"candidates": [candidate]}, pinned_source, bundle, data
    )
    evidence = grounded["candidates"][0]["evidence"]
    assert evidence[-2]["kind"] == "ci_job" and evidence[-2]["run_id"] == 42
    assert evidence[-1]["kind"] == "ci_check" and evidence[-1]["run_id"] is None
    assert (
        "job:43"
        in contracts.discovery_contract(2, context)["properties"]["candidates"]["items"][
            "properties"
        ]["ci_evidence_ids"]["items"]["enum"]
    )
    data["evidence"]["runs"][0]["id"] = 99
    with pytest.raises(ReviewError):
        ci.verify_capture(data)


def test_source_range_can_span_adjacent_excerpts_but_not_gaps(pinned_source):
    location = {"path": "src/delivery.py", "start_line": 1, "end_line": 3, "symbol": "invented"}
    excerpts = [
        {"path": location["path"], "start_line": 1, "end_line": 2},
        {"path": location["path"], "start_line": 2, "end_line": 3},
    ]
    evidence = source.evidence(location, pinned_source, excerpts)
    assert evidence["quote"] == pinned_source["files"][location["path"]]["content"].rstrip("\n")
    assert evidence["symbol"] == "" and evidence["symbol_match"] == "unverified"
    assert evidence["declared_symbol"] == "invented"
    excerpts[0]["end_line"] = 1
    excerpts[1]["start_line"] = 3
    with pytest.raises(ReviewError):
        source.evidence(location, pinned_source, excerpts)


@pytest.mark.parametrize("fee", ["input_cache_read", "input_cache_write", "request"])
def test_free_catalog_rejects_any_additional_positive_fee(config_data, monkeypatch, fee):
    transport = OpenRouter(Config(config_data))
    data = {
        "data": [
            {"id": model, "pricing": {"prompt": "0", "completion": "0", fee: "0.01"}}
            for model in set(config_data["models"].values())
        ]
    }
    monkeypatch.setattr(transport, "_request", lambda *_: data)
    with pytest.raises(ReviewError):
        transport.preflight()


def test_ci_only_verdict_requires_real_typed_evidence(pinned_source):
    from repo_review.util import digest

    captured = {
        "collected_at": pinned_source["collected_at"],
        "evidence": {
            "jobs": [
                {"id": 42, "run_id": 40, "head_sha": pinned_source["sha"], "conclusion": "failure"}
            ]
        },
    }
    captured["digest"] = digest(captured)
    verdict = {
        "candidate_id": "x",
        "verdict": "CONFIRM",
        "priority": "P2",
        "reason": "Captured failure",
        "locations": [],
        "ci_evidence_ids": ["job:42"],
    }
    context = {"evidence": captured["evidence"]}
    contract = contracts.verification_contract([], context)
    data = contracts.validate({"verdicts": [verdict]}, contract)
    result = contracts.grounded_verdicts(data, pinned_source, [], ["x"], captured)
    assert result["verdicts"][0]["evidence"][0]["kind"] == "ci_job"
    assert result["verdicts"][0]["evidence"][0]["run_id"] == 40
    verdict["ci_evidence_ids"] = ["run:42"]
    with pytest.raises(ReviewError):
        contracts.grounded_verdicts({"verdicts": [verdict]}, pinned_source, [], ["x"], captured)


def test_verifier_schema_never_treats_ci_json_paths_as_source(candidate):
    contract = contracts.verification_contract([{"path": "src/delivery.py"}])
    value = {
        "verdicts": [
            {
                "candidate_id": "x",
                "verdict": "CONFIRM",
                "priority": "P2",
                "reason": "Claim",
                "ci_evidence_ids": [],
                "locations": [{**candidate["locations"][0], "path": "ci.evidence.runs[0]"}],
            }
        ]
    }
    with pytest.raises(ReviewError):
        contracts.validate(value, contract)
